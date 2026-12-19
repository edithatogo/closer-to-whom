"""Source-bound, explicitly limited access/equity/resource/resilience comparisons."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Sequence
from typing import Any

import numpy as np
import polars as pl
from numpy.typing import NDArray

from closer_to_whom.national_routes import KeyedRoutes, keyed_routes
from closer_to_whom.optimisation import ParetoPoint, pareto_frontier

OBJECTIVES = (
    "access_weighted_mean_minutes",
    "equity_worst_quintile_mean_minutes",
    "resource_round_trip_vehicle_cost_nzd",
    "resilience_worst_removal_delta_mean_minutes",
)
FRONTIER_SCOPES = {
    "assignment_rule": "nearest_time_then_lexicographic_facility_id",
    "vehicle_resource_scope": "one_modelled_round_trip_per_expected_course_not_total_treatment_cost",
    "resource_completeness": "partial_vehicle_resource_scenario_only",
    "decision_completeness": "total_resource_cost_and_operational_feasibility_unknown",
    "resilience_scope": "hypothetical_single_selected_site_removal_with_same_matrix_rerouting",
    "equity_scope": "worst_known_NZDep_quintile_mean_ecological_unknowns_reported_separately",
}
UNESTIMATED_RESOURCES = [
    "facility",
    "provider_staffing",
    "patient_time",
    "whanau_time",
    "other_transport",
]
HISTORICAL_OPTIMISATION_CONTENT_SHA256 = (
    "338502a356bfe9d2f8e889c31aa53f00f1821a4bc701870f4dc290459eae4d59"
)


def _deprivation(inputs: KeyedRoutes) -> tuple[np.ndarray, np.ndarray]:
    required = {"deprivation_quintile", "deprivation_status"}
    if not required <= set(inputs.demand.columns):
        raise ValueError("Frontier requires deprivation values and explicit source status")
    groups = inputs.demand["deprivation_quintile"].to_list()
    statuses = inputs.demand["deprivation_status"].to_list()
    known = np.asarray([value == "matched_nzdep2023_sa2_code" for value in statuses], dtype=bool)
    for group, status, observed in zip(groups, statuses, known, strict=True):
        if observed:
            if isinstance(group, bool) or group not in (1, 2, 3, 4, 5):
                raise ValueError("Known deprivation must identify quintile 1 to 5")
        elif group is not None or not isinstance(status, str) or not status.startswith("unknown"):
            raise ValueError("Unknown deprivation must remain null with an explicit unknown status")
    array = np.asarray([value if value is not None else 0 for value in groups], dtype=int)
    if any(float(inputs.weights[array == group].sum()) <= 0 for group in range(1, 6)):
        raise ValueError("All five deprivation quintiles need positive weight for this frontier")
    return array, known


def _networks(
    candidates: Sequence[dict[str, Any]], facilities: tuple[str, ...]
) -> list[tuple[tuple[str, ...], list[str]]]:
    networks: dict[tuple[str, ...], set[str]] = {}
    labels: dict[str, tuple[str, ...]] = {}
    for row in candidates:
        ids = row.get("selected_facility_ids")
        label = row.get("label")
        if not isinstance(label, str) or not label:
            raise ValueError("Every candidate requires a label")
        if not isinstance(ids, list) or not ids or any(not isinstance(item, str) for item in ids):
            raise ValueError("Candidate sites must be a non-empty list of identifiers")
        if len(set(ids)) != len(ids) or not set(ids) <= set(facilities):
            raise ValueError("Candidate sites must be distinct members of the route universe")
        selected = tuple(sorted(ids))
        if label in labels and labels[label] != selected:
            raise ValueError("Candidate label identifies more than one site set")
        labels[label] = selected
        networks.setdefault(selected, set()).add(label)
    if not networks:
        raise ValueError("At least one candidate network is required")
    return [(sites, sorted(names)) for sites, names in sorted(networks.items())]


def _configuration(
    inputs: KeyedRoutes,
    quintiles: np.ndarray,
    sites: tuple[str, ...],
    labels: list[str],
    vehicle_rate: float,
) -> dict[str, Any]:
    indices: NDArray[np.intp] = np.asarray(
        [inputs.facility_ids.index(site) for site in sites], dtype=np.intp
    )
    minutes = inputs.values["one_way_minutes"]
    kilometres = inputs.values["one_way_km"]
    assignments = indices[np.argmin(minutes[:, indices], axis=1)]
    served = minutes[np.arange(len(inputs.weights)), assignments]
    distance = kilometres[np.arange(len(inputs.weights)), assignments]
    total = float(inputs.weights.sum())
    mean = float(np.dot(served, inputs.weights) / total)
    groups = [
        {
            "quintile": group,
            "expected_courses": float(inputs.weights[quintiles == group].sum()),
            "weighted_mean_minutes": float(
                np.average(served[quintiles == group], weights=inputs.weights[quintiles == group])
            ),
        }
        for group in range(1, 6)
    ]
    removals: list[dict[str, Any]] = []
    if len(sites) > 1:
        for removed in indices:
            remaining = indices[indices != removed]
            after = float(np.dot(minutes[:, remaining].min(axis=1), inputs.weights) / total)
            removals.append(
                {
                    "removed_facility_id": inputs.facility_ids[int(removed)],
                    "weighted_mean_after_minutes": after,
                    "delta_weighted_mean_minutes": max(0.0, after - mean),
                }
            )
    return {
        "configuration_id": "network-" + hashlib.sha256("\n".join(sites).encode()).hexdigest()[:16],
        "selected_facility_ids": list(sites),
        "source_labels": labels,
        "site_count": len(sites),
        "status": "eligible" if removals else "excluded_no_destination_after_only_site_removal",
        OBJECTIVES[0]: mean,
        OBJECTIVES[1]: max(row["weighted_mean_minutes"] for row in groups),
        OBJECTIVES[2]: float(np.dot(distance * 2.0, inputs.weights) * vehicle_rate),
        OBJECTIVES[3]: max(row["delta_weighted_mean_minutes"] for row in removals)
        if removals
        else None,
        "deprivation_quintiles": groups,
        "site_removals": removals,
    }


def build_policy_frontier(
    demand: pl.DataFrame,
    routes: pl.DataFrame,
    candidates: Sequence[dict[str, Any]],
    *,
    vehicle_rate: float,
) -> dict[str, Any]:
    """Compare complete candidate networks without filling missing evidence with zeroes."""
    if isinstance(vehicle_rate, bool) or not math.isfinite(vehicle_rate) or vehicle_rate <= 0:
        raise ValueError("Vehicle rate must be a positive finite source-backed scenario")
    if "route_is_approximation" not in routes.columns:
        raise ValueError("Source-bound frontier requires explicit route qualification flags")
    inputs = keyed_routes(demand, routes, value_columns=("one_way_minutes", "one_way_km"))
    quintiles, known = _deprivation(inputs)
    rows = [
        _configuration(inputs, quintiles, sites, labels, vehicle_rate)
        for sites, labels in _networks(candidates, inputs.facility_ids)
    ]
    points = tuple(
        ParetoPoint(row["configuration_id"], tuple(row[name] for name in OBJECTIVES))
        for row in rows
        if row["status"] == "eligible"
    )
    if not points:
        raise ValueError("No candidate has a defined single-site-removal resilience objective")
    kept = {point.label for point in pareto_frontier(points, minimise=(True,) * len(OBJECTIVES))}
    return {
        "schema_version": "1.0.0",
        "status": "materialized_source_bound_multiobjective_frontier",
        "objective_directions": dict.fromkeys(OBJECTIVES, "minimise"),
        "candidate_count": len(rows),
        "eligible_candidate_count": len(points),
        "input_candidate_count": len(candidates),
        "candidate_facility_count": len(inputs.facility_ids),
        "candidate_facility_ids": list(inputs.facility_ids),
        "candidates": rows,
        "frontier_ids": sorted(kept),
        "dominated_ids": sorted(point.label for point in points if point.label not in kept),
        "expected_courses": float(inputs.weights.sum()),
        "known_deprivation_expected_courses": float(inputs.weights[known].sum()),
        "unknown_deprivation_expected_courses": float(inputs.weights[~known].sum()),
        "unknown_deprivation_cell_count": int((~known).sum()),
        "vehicle_rate_nzd_per_km": vehicle_rate,
        **FRONTIER_SCOPES,
        "unestimated_resource_components": list(UNESTIMATED_RESOURCES),
        "dominance_absolute_tolerance": 1e-12,
        "global_multiobjective_optimality_claimed": False,
        "observed_capacity": "unknown",
        "operational_recommendation": False,
        "claim_boundary": (
            "Non-dominated only within the evaluated candidate networks. Deprivation is ecological; "
            "vehicle costs are a resource scenario and removals are hypothetical. Unknown capability, "
            "capacity, reimbursement and total treatment cost are not estimated. This is not a policy "
            "or operational recommendation."
        ),
    }


def _number(value: object, description: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(f"{description} must be a finite non-negative number")
    return float(value)


def _validate_configuration(row: dict[str, Any], known_weight: float) -> tuple[float, ...] | None:
    sites = row.get("selected_facility_ids")
    if (
        not isinstance(sites, list)
        or not sites
        or any(not isinstance(site, str) or not site for site in sites)
    ):
        raise ValueError("Frontier site identities must be non-empty strings")
    if sites != sorted(set(sites)) or row.get("site_count") != len(sites):
        raise ValueError("Frontier site count or canonical identity is inconsistent")
    expected_id = "network-" + hashlib.sha256("\n".join(sites).encode()).hexdigest()[:16]
    if row.get("configuration_id") != expected_id:
        raise ValueError("Frontier configuration identity does not match its canonical site set")
    values = tuple(_number(row.get(name), name) for name in OBJECTIVES[:3])
    groups = row.get("deprivation_quintiles")
    if (
        not isinstance(groups, list)
        or len(groups) != 5
        or any(not isinstance(group, dict) for group in groups)
    ):
        raise ValueError("Frontier requires all five explicit quintile summaries")
    if [group.get("quintile") for group in groups] != list(range(1, 6)):
        raise ValueError("Frontier quintile identities must be 1 to 5")
    group_weights = [_number(group.get("expected_courses"), "Quintile weight") for group in groups]
    group_means = [_number(group.get("weighted_mean_minutes"), "Quintile mean") for group in groups]
    if not all(weight > 0 for weight in group_weights) or not math.isclose(
        sum(group_weights), known_weight, rel_tol=1e-12, abs_tol=1e-10
    ):
        raise ValueError("Quintile weights do not conserve known deprivation demand")
    if not math.isclose(max(group_means), values[1], rel_tol=1e-12, abs_tol=1e-10):
        raise ValueError("Equity objective does not match the worst recorded quintile")
    removal = _validate_removals(row, sites, values[0])
    return None if removal is None else (*values, removal)


def _validate_removals(row: dict[str, Any], sites: list[str], baseline: float) -> float | None:
    removals = row.get("site_removals")
    if len(sites) == 1:
        if (
            row.get("status") != "excluded_no_destination_after_only_site_removal"
            or row.get(OBJECTIVES[3]) is not None
            or removals != []
        ):
            raise ValueError("Single-site exclusions must retain null resilience")
        return None
    if (
        row.get("status") != "eligible"
        or not isinstance(removals, list)
        or len(removals) != len(sites)
    ):
        raise ValueError("Eligible candidates require one removal scenario per selected site")
    if (
        any(not isinstance(item, dict) for item in removals)
        or [item.get("removed_facility_id") for item in removals] != sites
    ):
        raise ValueError("Removal scenario identities must match the candidate sites")
    deltas = []
    for item in removals:
        after = _number(item.get("weighted_mean_after_minutes"), "Post-removal mean")
        delta = _number(item.get("delta_weighted_mean_minutes"), "Removal delta")
        if not math.isclose(after - baseline, delta, rel_tol=1e-12, abs_tol=1e-10):
            raise ValueError("Removal delta does not match its baseline and post-removal means")
        deltas.append(delta)
    objective = _number(row.get(OBJECTIVES[3]), "Resilience objective")
    if not math.isclose(objective, max(deltas), rel_tol=1e-12, abs_tol=1e-10):
        raise ValueError("Resilience objective does not match the worst removal")
    return objective


def _validate_candidates(rows: Any, known_weight: float) -> list[ParetoPoint]:
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Frontier candidates must be non-empty records")
    ids = [row.get("configuration_id") for row in rows]
    if any(not isinstance(value, str) or not value for value in ids) or len(set(ids)) != len(ids):
        raise ValueError("Frontier configuration identities must be unique")
    points = []
    for row in rows:
        values = _validate_configuration(row, known_weight)
        if values is not None:
            points.append(ParetoPoint(row["configuration_id"], values))
    return points


def _validate_metadata(report: dict[str, Any]) -> None:
    """Reject invalid rates, invented evidence counts, or altered dominance semantics."""
    if (
        report.get("schema_version") != "1.0.0"
        or report.get("dominance_absolute_tolerance") != 1e-12
    ):
        raise ValueError("Frontier schema or dominance tolerance is unsupported")
    if _number(report.get("vehicle_rate_nzd_per_km"), "Vehicle rate") <= 0:
        raise ValueError("Vehicle rate must be positive")
    counts = (
        "candidate_count",
        "eligible_candidate_count",
        "input_candidate_count",
        "candidate_facility_count",
        "unknown_deprivation_cell_count",
    )
    for name in counts:
        value = report.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"Frontier {name} must be a non-negative integer")
    facilities = report.get("candidate_facility_ids")
    if (
        not isinstance(facilities, list)
        or not facilities
        or any(not isinstance(site, str) or not site for site in facilities)
        or facilities != sorted(set(facilities))
        or report["candidate_facility_count"] != len(facilities)
    ):
        raise ValueError("Frontier facility universe must have canonical identities and count")
    labels = []
    for row in report["candidates"]:
        names = row.get("source_labels")
        if (
            not isinstance(names, list)
            or not names
            or any(not isinstance(name, str) or not name for name in names)
            or names != sorted(set(names))
            or not set(row["selected_facility_ids"]) <= set(facilities)
        ):
            raise ValueError("Frontier candidates lack unique source labels or known sites")
        labels.extend(names)
    if len(set(labels)) != len(labels) or report["input_candidate_count"] < len(labels):
        raise ValueError("Frontier source labels and input candidate count do not reconcile")
    if (
        report["unknown_deprivation_cell_count"] == 0
        and report["unknown_deprivation_expected_courses"] > 0
    ):
        raise ValueError("Positive unknown demand cannot have zero unknown cells")


def validate_policy_frontier(report: dict[str, Any]) -> None:
    """Validate new report membership, complete dimensions and retained dominance."""
    if report.get("status") != "materialized_source_bound_multiobjective_frontier":
        raise ValueError("Missing source-bound frontier status")
    if report.get("objective_directions") != dict.fromkeys(OBJECTIVES, "minimise"):
        raise ValueError("Frontier objective dimensions or directions differ")
    if (
        report.get("operational_recommendation") is not False
        or report.get("global_multiobjective_optimality_claimed") is not False
        or report.get("observed_capacity") != "unknown"
    ):
        raise ValueError("Frontier exceeds its finite candidate-set claim boundary")
    if (
        any(report.get(name) != value for name, value in FRONTIER_SCOPES.items())
        or report.get("unestimated_resource_components") != UNESTIMATED_RESOURCES
    ):
        raise ValueError(
            "Frontier must retain its incomplete resource, ecological and hypothetical scopes"
        )
    boundary = report.get("claim_boundary")
    if not isinstance(boundary, str) or "not a policy" not in boundary.lower():
        raise ValueError("Frontier requires an explicit non-recommendation claim boundary")
    known = _number(report.get("known_deprivation_expected_courses"), "Known deprivation weight")
    unknown = _number(
        report.get("unknown_deprivation_expected_courses"), "Unknown deprivation weight"
    )
    total = _number(report.get("expected_courses"), "Total demand")
    if total <= 0 or not math.isclose(known + unknown, total, rel_tol=1e-12, abs_tol=1e-10):
        raise ValueError("Known and unknown deprivation weights must conserve total demand")
    rows = report.get("candidates")
    points = _validate_candidates(rows, known)
    _validate_metadata(report)
    kept = sorted(
        point.label for point in pareto_frontier(tuple(points), minimise=(True,) * len(OBJECTIVES))
    )
    dominated = sorted(point.label for point in points if point.label not in kept)
    if not kept or report.get("frontier_ids") != kept or report.get("dominated_ids") != dominated:
        raise ValueError("Frontier membership does not match dominance of all eligible candidates")
    if report.get("candidate_count") != len(report["candidates"]) or report.get(
        "eligible_candidate_count"
    ) != len(points):
        raise ValueError("Frontier candidate counts are inconsistent")


def validate_source_bound_frontier_report(
    report: dict[str, Any], *, allow_historical: bool = False
) -> str:
    """Validate current evidence bindings or recognise the exact historical proxy report.

    Historical recognition records an unmet modern contract; it does not qualify the
    old proxy frontier as an access/equity/resource/resilience comparison.
    """
    if report.get("schema_version") == "1.0.0" and allow_historical:
        digest = hashlib.sha256(
            json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest()
        if digest == HISTORICAL_OPTIMISATION_CONTENT_SHA256:
            return "historical_v1_proxy_frontier_only"
        raise ValueError("Unrecognised historical optimisation report; current schema is required")
    frontier = report.get("source_bound_frontier")
    if report.get("schema_version") != "1.1.0" or not isinstance(frontier, dict):
        raise ValueError("Optimisation report requires schema 1.1.0 and its source-bound frontier")
    validate_policy_frontier(frontier)
    outer = report.get("source_inputs", {})
    nested = frontier.get("source_inputs", {})
    mapping = {
        "aggregate_demand": "demand_cells_sha256",
        "baseline_osrm_routes": "route_matrix_sha256",
        "travel_cost_parameters": "travel_cost_parameters_sha256",
        "scenario_summary": "scenario_summary_sha256",
    }
    if not isinstance(outer, dict) or not isinstance(nested, dict):
        raise TypeError("Source-bound frontier requires explicit source input hashes")
    if set(nested) != {*mapping, "core_receipt"} or any(
        not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None
        for digest in nested.values()
    ):
        raise ValueError("Source-bound frontier must bind all five input hashes")
    if any(nested[key] != outer.get(value) for key, value in mapping.items()):
        raise ValueError("Source-bound frontier input hashes differ from its parent report")
    if frontier.get("parameter_ids") != ["K01"] or frontier.get("source_ids") != [
        "candidate.nzdep2023",
        "candidate.ird-kilometre-rates",
    ]:
        raise ValueError("Source-bound frontier lacks its deprivation and vehicle-rate sources")
    return "current_v1_1_source_bound_partial_resource_frontier"
