"""Verify synthetic scientific methods against registered independent references.

Run from the repository root with ``python -m scripts.check_scientific_oracles``.
The runner reads fixtures and production methods; it never materialises national reports.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import itertools
import json
import math
import os
import platform
import subprocess
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from closer_to_whom.assignment import assign_services
from closer_to_whom.cost_ledgers import CostComponent, summarize_cost_components
from closer_to_whom.costs import calculate_course_burden
from closer_to_whom.demand import allocate_to_routing_points, calibrate_to_total
from closer_to_whom.mcda import normalise_matrix, stochastic_acceptability, weighted_sum
from closer_to_whom.metrics import compare_to_baseline, weighted_mean, weighted_quantile
from closer_to_whom.models import CostRates, Scenario
from closer_to_whom.optimisation import (
    greedy_p_median,
    maximal_coverage,
    solve_location_allocation,
)
from closer_to_whom.optimisation_highs import solve_p_median_milp
from closer_to_whom.robust_optimisation import robust_p_median_oracle
from closer_to_whom.voi import (
    core_voi,
    evppi_discrete_groups,
    evppi_quantile_bins,
    evsi_from_posterior_net_benefit,
    population_value,
    research_value,
)
from scripts.materialize_national_analysis import _configuration_metrics
from scripts.materialize_national_demand_cells import build_demand_cells

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FIXTURES = ROOT / "tests/fixtures/scientific-oracles"
SOURCE_FILES = (
    "src/closer_to_whom/assignment.py",
    "src/closer_to_whom/cost_ledgers.py",
    "src/closer_to_whom/costs.py",
    "src/closer_to_whom/demand.py",
    "src/closer_to_whom/mcda.py",
    "src/closer_to_whom/metrics.py",
    "src/closer_to_whom/models.py",
    "src/closer_to_whom/optimisation.py",
    "src/closer_to_whom/optimisation_highs.py",
    "src/closer_to_whom/robust_optimisation.py",
    "src/closer_to_whom/voi.py",
    "scripts/materialize_national_analysis.py",
    "scripts/materialize_national_demand_cells.py",
    "scripts/check_scientific_oracles.py",
    "uv.lock",
)
CLAIM_BOUNDARY = (
    "Independent numerical correctness on registered synthetic aggregate fixtures only. "
    "This does not establish national scientific replay, empirical uncertainty, capability, "
    "capacity, clinical safety, operational feasibility, or a policy recommendation."
)


def sha256(path: Path) -> str:
    """Hash exact file bytes without loading large evidence artifacts into memory."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _expect(actual: Any, expected: Any, label: str) -> None:
    """Compare structures, with explicit tolerances only for floating-point values."""
    if isinstance(actual, np.ndarray):
        actual = actual.tolist()
    if isinstance(actual, tuple):
        actual = list(actual)
    if isinstance(expected, dict):
        _require(isinstance(actual, dict) and actual.keys() == expected.keys(), f"{label}: keys")
        for key, value in expected.items():
            _expect(actual[key], value, f"{label}/{key}")
    elif isinstance(expected, list):
        _require(isinstance(actual, list) and len(actual) == len(expected), f"{label}: shape")
        for index, value in enumerate(expected):
            _expect(actual[index], value, f"{label}/{index}")
    elif isinstance(expected, float):
        _require(
            isinstance(actual, (int, float))
            and math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-10),
            f"{label}: expected {expected!r}, received {actual!r}",
        )
    else:
        _require(actual == expected, f"{label}: expected {expected!r}, received {actual!r}")


def _reject(action: Callable[[], object], label: str) -> None:
    try:
        action()
    except ValueError:
        return
    raise ValueError(f"{label}: invalid scientific input was accepted")


def load_registered_fixtures(directory: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Reject fixture or immutable evidence-receipt drift before checking arithmetic."""
    registry_path = directory / "registry.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    _require(registry["classification"] == "synthetic", "Registry must identify synthetic data")
    fixtures = {}
    identities = {}
    for row in registry["fixtures"]:
        name = row["path"]
        _require(Path(name).name == name and name.endswith(".json"), "Invalid fixture path")
        _require(name not in identities, "Repeated fixture registration")
        path = directory / name
        fingerprint = sha256(path)
        _expect(fingerprint, row["sha256"], f"fixture hash {name}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        _require(payload["classification"] == "synthetic", f"{name}: synthetic label missing")
        fixtures[Path(name).stem] = payload
        identities[name] = fingerprint
    _require(
        set(fixtures) == {"aggregate", "costs", "decisions", "seeded-reference"},
        "The complete registered oracle fixture set is required",
    )
    evidence = []
    for row in registry["related_evidence_receipts"]:
        path = ROOT / row["path"]
        _require(path.resolve().is_relative_to(ROOT), "Evidence path outside repository")
        _expect(sha256(path), row["sha256"], f"evidence receipt {row['path']}")
        evidence.append(row)
    return fixtures, {
        "registry_sha256": sha256(registry_path),
        "fixture_sha256": identities,
        "related_evidence_receipts": evidence,
    }


def aggregate_frames(fixture: dict[str, Any]) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Construct one explicit keyed route table, without a route-generation model."""
    demand = pl.DataFrame(fixture["demand"])
    facilities = pl.DataFrame(fixture["facilities"])
    routes = pl.DataFrame(
        [
            {
                "demand_cell_id": origin,
                "facility_id": site,
                "one_way_minutes": fixture["minutes"][i][j],
                "one_way_km": fixture["kilometres"][i][j],
            }
            for i, origin in enumerate(demand["demand_cell_id"])
            for j, site in enumerate(facilities["facility_id"])
        ]
    )
    return demand, facilities, routes


def scenario(rule: str) -> Scenario:
    """Use an explicitly synthetic exploratory scenario with no capability assertion."""
    return Scenario(
        scenario_id="synthetic_oracle",
        name="Synthetic correctness fixture",
        kind="infrastructure_exploratory",
        assignment_rule=rule,
        allowed_delivery_modes=frozenset({"iv_hospital"}),
        allowed_formulations=frozenset({"trastuzumab_iv"}),
        central_facility_id="site-c" if rule == "central_only" else None,
    )


def check_demand_conservation(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["aggregate"]
    calibrated = calibrate_to_total(
        pl.DataFrame(data["areas"]), target_expected_courses=data["calibration_total"]
    )
    _expect(calibrated["expected_courses"].to_list(), data["calibrated_courses"], "calibration")
    allocated = allocate_to_routing_points(calibrated, pl.DataFrame(data["routing_points"]))
    observed = dict(zip(allocated["routing_point_id"], allocated["expected_courses"], strict=True))
    _expect(observed, data["allocated_courses"], "fractional routing allocation")
    _expect(math.fsum(observed.values()), data["calibration_total"], "national total")
    area_totals = allocated.group_by("geography_code").agg(pl.col("expected_courses").sum())
    _expect(
        dict(zip(area_totals["geography_code"], area_totals["expected_courses"], strict=True)),
        dict(zip(data["areas"]["geography_code"], data["calibrated_courses"], strict=True)),
        "area conservation",
    )
    return {"total_expected_courses": math.fsum(observed.values()), "routing_points": observed}


def national_allocation_frames(data: dict[str, Any]) -> list[pl.DataFrame]:
    """Create source-shaped but explicitly invented national-allocation inputs."""
    codes = data["areas"]["geography_code"]
    allocation = data["national_allocation"]
    return [
        pl.DataFrame(
            {
                "geography_code": codes,
                "population_2025": allocation["population"],
                "female_population_2023": allocation["female_population"],
            }
        ),
        pl.DataFrame(
            {
                "geography_code": codes,
                "routing_point_id": [f"{code}-centroid" for code in codes],
                "latitude": [-40.0, -41.0, -42.0, -43.0],
                "longitude": [174.0, 175.0, 176.0, 177.0],
                "routing_point_method": ["synthetic_fixture"] * 4,
            }
        ),
        pl.DataFrame(
            {
                "geography_code": codes,
                "urban_rural_name": ["synthetic_urban", "synthetic_rural", None, None],
                "rurality_status": ["synthetic_known", "synthetic_known", "unknown", "unknown"],
            }
        ),
        pl.DataFrame(
            {
                "geography_code": codes,
                "deprivation_decile": [2, 9, None, None],
                "deprivation_status": ["synthetic_known", "synthetic_known", "unknown", "unknown"],
            }
        ),
    ]


def check_national_demand(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["aggregate"]
    reference = data["national_allocation"]
    result, audit = build_demand_cells(
        *national_allocation_frames(data),
        annual_expected_courses=reference["annual_expected_courses"],
    )
    _expect(result["expected_courses"].to_list(), reference["expected_courses"], "SA2 weights")
    _expect(audit["national_female_share_fallback"], reference["fallback_female_share"], "fallback")
    _expect(result["geography_code"].to_list(), ["A", "B", "C", "Z"], "SA2 references")
    _expect(result["deprivation_quintile"].to_list(), [1, 5, None, None], "unknown deprivation")
    _expect(audit["female_population_fallback_rows"], 1, "female fallback count")
    _expect(audit["zero_expected_course_rows"], 1, "zero-demand preservation")
    return {"expected_courses": result["expected_courses"].to_list(), "audit": audit}


def check_assignments(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["aggregate"]
    demand, facilities, routes = aggregate_frames(data)
    observed = {}
    for rule, expected in data["assignments"].items():
        for permutation in (False, True):
            assigned = assign_services(
                demand.reverse() if permutation else demand,
                facilities.reverse() if permutation else facilities,
                routes.reverse() if permutation else routes,
                scenario(rule),
            )
            mapping = dict(zip(assigned["demand_cell_id"], assigned["facility_id"], strict=True))
            _expect(mapping, expected, f"{rule} keyed assignment")
            _expect(assigned.height, demand.height, f"{rule} exactly one assignment")
            retained = assigned.join(demand, on="demand_cell_id", validate="1:1")
            _expect(retained["expected_courses"].sum(), 24.0, f"{rule} assigned demand mass")
        observed[rule] = mapping
    return observed


def check_referential_integrity(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["aggregate"]
    areas = pl.DataFrame(data["areas"])
    points = pl.DataFrame(data["routing_points"])
    demand, facilities, routes = aggregate_frames(data)
    rejected = []

    def reject(label: str, action: Callable[[], object]) -> None:
        _reject(action, label)
        rejected.append(label)

    reject("missing area origins", lambda: allocate_to_routing_points(areas, points.head(5)))
    reject("orphan area origin", lambda: allocate_to_routing_points(areas.head(3), points))
    reject(
        "duplicate demand geography",
        lambda: allocate_to_routing_points(pl.concat([areas, areas.head(1)]), points),
    )
    reject(
        "repeated routing point",
        lambda: allocate_to_routing_points(
            areas, points.with_columns(pl.lit("same-id").alias("routing_point_id"))
        ),
    )
    for value in (-1.0, float("inf"), float("nan"), None):
        reject(
            f"invalid routing weight {value}",
            lambda value=value: allocate_to_routing_points(
                areas, points.with_columns(pl.lit(value, dtype=pl.Float64).alias("weight"))
            ),
        )
    for rule in data["assignments"]:
        reject(
            f"missing demand assignment {rule}",
            lambda rule=rule: assign_services(
                demand, facilities, routes.filter(pl.col("demand_cell_id") != "Z"), scenario(rule)
            ),
        )
    reject(
        "duplicate demand identity",
        lambda: assign_services(
            pl.concat([demand, demand.head(1)]), facilities, routes, scenario("nearest_eligible")
        ),
    )
    reject(
        "duplicate facility identity",
        lambda: assign_services(
            demand,
            pl.concat([facilities, facilities.head(1)]),
            routes,
            scenario("nearest_eligible"),
        ),
    )
    for key in ("demand_cell_id", "facility_id"):
        reject(
            f"null route reference {key}",
            lambda key=key: assign_services(
                demand,
                facilities,
                routes.with_columns(pl.lit(None, dtype=pl.String).alias(key)),
                scenario("nearest_eligible"),
            ),
        )
    reject(
        "repeated route pair",
        lambda: assign_services(
            demand, facilities, pl.concat([routes, routes.head(1)]), scenario("central_only")
        ),
    )
    reject(
        "orphan route origin",
        lambda: assign_services(demand.head(3), facilities, routes, scenario("nearest_eligible")),
    )
    reject(
        "orphan route facility",
        lambda: assign_services(demand, facilities.head(2), routes, scenario("nearest_eligible")),
    )
    frames = national_allocation_frames(data)
    for index in range(4):
        duplicated = frames.copy()
        duplicated[index] = pl.concat([frames[index], frames[index].head(1)])
        reject(
            f"duplicate national geography table {index}",
            lambda duplicated=duplicated: build_demand_cells(
                *duplicated, annual_expected_courses=27.0
            ),
        )
    return {"rejected_counterexamples": rejected}


def check_weighted_summaries(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["aggregate"]["distribution"]
    frame = pl.DataFrame({key: data[key] for key in ("value", "expected_courses")}).reverse()
    expanded = sorted(data["expanded_values"])
    empirical_mean = math.fsum(expanded) / len(expanded)
    _expect(empirical_mean, data["mean"], "hand mean")
    _expect(frame.select(weighted_mean("value")).item(), empirical_mean, "weighted mean")
    quantiles = {}
    for value, expected in data["quantiles"].items():
        quantile = float(value)
        reference = expanded[max(0, math.ceil(quantile * len(expanded)) - 1)]
        _expect(reference, expected, f"hand quantile {value}")
        quantiles[value] = weighted_quantile(frame, "value", quantile)
        _expect(quantiles[value], reference, f"weighted quantile {value}")
    for invalid in (-1.0, float("inf"), float("nan"), None):
        _reject(
            lambda invalid=invalid: weighted_quantile(
                frame.with_columns(pl.lit(invalid, dtype=pl.Float64).alias("expected_courses")),
                "value",
                0.5,
            ),
            f"invalid distribution weight {invalid}",
        )
    return {"mean": empirical_mean, "weighted_quantiles": quantiles}


def check_baseline_conservation(fixtures: dict[str, Any]) -> dict[str, Any]:
    del fixtures
    results = pl.DataFrame(
        {
            "scenario_id": ["base", "base", "new", "new"],
            "pathway_id": ["synthetic"] * 4,
            "demand_cell_id": ["A", "B", "A", "B"],
            "course_travel_minutes": [10.0, 30.0, 5.0, 35.0],
            "expected_courses": [1.0, 3.0, 1.0, 3.0],
        }
    )
    compared = compare_to_baseline(results.reverse(), baseline_scenario_id="base")
    new = compared.filter(pl.col("scenario_id") == "new").sort("demand_cell_id")
    _expect(new["difference"].to_list(), [-5.0, 5.0], "paired changes")
    _expect(new.select(weighted_mean("difference")).item(), 2.5, "weighted paired change")
    incomplete = results.filter(
        ~((pl.col("scenario_id") == "base") & (pl.col("demand_cell_id") == "B"))
    )
    _reject(
        lambda: compare_to_baseline(incomplete, baseline_scenario_id="base"),
        "missing matched baseline",
    )
    return {"changes": [-5.0, 5.0], "weighted_mean_change": 2.5}


def check_course_costs(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["costs"]
    rates = CostRates.model_validate(data["rates"])
    burden = calculate_course_burden(**data["journey"], rates=rates)
    _expect(asdict(burden), data["expected"], "course components")
    no_transfer = calculate_course_burden(
        **{**data["journey"], "nta_eligible_share": 0.0}, rates=rates
    )
    _expect(no_transfer.societal_cost_nzd, 150.0, "reimbursement is a transfer")
    _expect(no_transfer.patient_whanau_cost_nzd, 108.0, "household reimbursement incidence")
    _expect(
        burden.patient_whanau_cost_nzd + burden.payer_cost_nzd + burden.provider_cost_nzd,
        150.0,
        "complete synthetic perspective reconciliation below reimbursement cap",
    )
    return asdict(burden)


def check_cost_accounting(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["costs"]["ledger_reference"]
    expense = CostComponent(
        component_id="gross_expense",
        accounting_type="financial_expense",
        amount_nzd=data["gross_financial_expense"],
    )
    credit = CostComponent(
        component_id="recipient_credit",
        accounting_type="transfer",
        amount_nzd=-data["reimbursement"],
    )
    recipient = summarize_cost_components((expense, credit))
    _expect(recipient.total_nzd, data["recipient_net_balance"], "signed excess reimbursement")
    _expect(recipient.status, "complete", "declared financial components complete")
    _expect(
        recipient.total_nzd + data["reimbursement"],
        data["gross_financial_expense"],
        "recipient and payer transfer cancellation",
    )
    vehicle = CostComponent(
        component_id="vehicle", accounting_type="resource_cost", amount_nzd=data["resource_vehicle"]
    )
    provider = CostComponent(
        component_id="provider",
        accounting_type="resource_cost",
        amount_nzd=data["resource_provider"],
    )
    resources = summarize_cost_components((vehicle, provider, expense, credit), resource_only=True)
    _expect(
        resources.total_nzd, data["declared_resource_total"], "resource subset without double count"
    )
    _expect(
        resources.excluded_component_ids, ["gross_expense", "recipient_credit"], "excluded views"
    )
    unknown = CostComponent(
        component_id="provider", accounting_type="resource_cost", amount_nzd=None
    )
    partial = summarize_cost_components((vehicle, unknown, credit), resource_only=True)
    _expect(partial.known_subtotal_nzd, data["resource_vehicle"], "known resource subtotal")
    _expect(partial.total_nzd, None, "incomplete resource total")
    _expect(partial.status, "incomplete", "unknown resource status")
    _expect(partial.missing_component_ids, ["provider"], "unknown resource identities")
    wholly_unknown = summarize_cost_components((unknown,), resource_only=True)
    _expect(wholly_unknown.known_subtotal_nzd, None, "unknown is not a zero subtotal")
    zero = CostComponent(component_id="known_zero", accounting_type="resource_cost", amount_nzd=0.0)
    _expect(summarize_cost_components((zero,)).total_nzd, 0.0, "known zero")
    _reject(lambda: summarize_cost_components((vehicle, vehicle)), "duplicate resource component")
    return {
        "recipient_net_balance": recipient.total_nzd,
        "declared_resource_total": resources.total_nzd,
        "incomplete_resource_subtotal": partial.known_subtotal_nzd,
        "incomplete_resource_total": partial.total_nzd,
    }


def assignment_objective(
    matrix: list[list[float]],
    weights: list[float],
    assignment: tuple[int, ...],
    objective: str,
    threshold: float,
) -> float:
    """Evaluate a complete assignment with scalar arithmetic, without a production helper."""
    costs = [matrix[index][site] for index, site in enumerate(assignment)]
    if objective == "p_median":
        return math.fsum(cost * weight for cost, weight in zip(costs, weights, strict=True))
    if objective == "p_center":
        return max(cost for cost, weight in zip(costs, weights, strict=True) if weight > 0)
    return math.fsum(
        weight for cost, weight in zip(costs, weights, strict=True) if cost <= threshold
    )


def independent_assignment_optimum(
    matrix: list[list[float]],
    weights: list[float],
    site_count: int,
    objective: str,
    threshold: float,
) -> float:
    """Enumerate complete assignments, independently of production facility-subset enumeration."""
    objectives = [
        assignment_objective(matrix, weights, assignment, objective, threshold)
        for assignment in itertools.product(range(len(matrix[0])), repeat=len(matrix))
        if len(set(assignment)) <= site_count
    ]
    return max(objectives) if objective == "maximal_coverage" else min(objectives)


def _check_solution(
    matrix: list[list[float]],
    weights: list[float],
    selected: tuple[int, ...],
    assignment: tuple[int, ...],
    objective_value: float,
    site_count: int,
    objective: str,
    threshold: float,
    expected: float,
) -> None:
    _require(len(selected) == len(set(selected)) == site_count, "Selected-site count mismatch")
    _require(all(0 <= site < len(matrix[0]) for site in selected), "Unknown selected facility")
    _require(len(assignment) == len(matrix), "Exactly one assignment per aggregate origin required")
    _require(set(assignment) <= set(selected), "Assignment to unopened facility")
    _expect(
        assignment_objective(matrix, weights, assignment, objective, threshold),
        objective_value,
        "objective recalculated from returned assignments",
    )
    _expect(objective_value, expected, "independent assignment optimum")


def check_optimisation(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["aggregate"]
    reference = fixtures["decisions"]["optimisation"]
    matrix, weights = data["minutes"], data["demand"]["expected_courses"]
    threshold = reference["coverage_threshold"]
    results = []
    for objective in ("p_median", "p_center", "maximal_coverage"):
        for count in reference["site_counts"]:
            expected = independent_assignment_optimum(matrix, weights, count, objective, threshold)
            _expect(expected, reference["expected"][objective][str(count)], "hand optimum")
            if objective == "maximal_coverage":
                solution = maximal_coverage(
                    np.asarray(matrix), np.asarray(weights), site_count=count, threshold=threshold
                )
            else:
                solution = solve_location_allocation(
                    np.asarray(matrix), np.asarray(weights), site_count=count, objective=objective
                )
            _check_solution(
                matrix,
                weights,
                solution.selected_indices,
                solution.assignment_indices,
                solution.objective_value,
                count,
                objective,
                threshold,
                expected,
            )
            results.append({"objective": objective, "sites": count, "value": expected})
            if objective == "p_median":
                milp = solve_p_median_milp(np.asarray(matrix), np.asarray(weights), count)
                _require(milp.optimal, "Small exact MILP did not prove optimality")
                _check_solution(
                    matrix,
                    weights,
                    milp.selected_indices,
                    milp.assignments,
                    milp.objective,
                    count,
                    objective,
                    threshold,
                    expected,
                )
    trap = reference["greedy_trap"]
    exact = independent_assignment_optimum(
        trap["costs"], trap["weights"], trap["site_count"], "p_median", threshold
    )
    greedy = greedy_p_median(
        np.asarray(trap["costs"]), np.asarray(trap["weights"]), site_count=trap["site_count"]
    )
    _expect(exact, trap["exact_objective"], "greedy counterexample exact value")
    _expect(greedy.objective_value, trap["greedy_objective"], "greedy counterexample heuristic")
    _require(not greedy.optimal, "Heuristic must not claim exact optimality")
    return {"exact_solutions": results, "greedy_gap": greedy.objective_value - exact}


def check_national_summary(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["aggregate"]
    result = _configuration_metrics(
        "synthetic",
        (0, 2),
        np.asarray(data["minutes"]),
        np.asarray(data["kilometres"]),
        np.asarray(data["demand"]["expected_courses"]),
        data["facilities"]["facility_id"],
        vehicle_rate=0.5,
    )
    # Assignments [site-c,site-a,site-c,site-a] select km [1,2,4,2000], not independent km minima.
    expected = {
        "configuration_id": "synthetic",
        "candidate_site_count": 2,
        "candidate_facility_ids": ["site-a", "site-c"],
        "weighted_mean_one_way_minutes": 44.0 / 24.0,
        "weighted_median_one_way_minutes": 1.0,
        "weighted_p90_one_way_minutes": 4.0,
        "weighted_p95_one_way_minutes": 4.0,
        "maximum_one_way_minutes": 4.0,
        "weighted_mean_one_way_km": 2.5,
        "expected_annual_round_trip_km": 120.0,
        "vehicle_resource_cost_nzd": 60.0,
        "share_expected_courses_within_60_minutes": 1.0,
        "_assignment": [2, 0, 2, 0],
    }
    _expect(result, expected, "national report dimensions and keyed route costs")
    return {key: value for key, value in expected.items() if not key.startswith("_")}


def check_robust_optimisation(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["decisions"]["optimisation"]["robust"]
    result = robust_p_median_oracle(
        np.asarray(data["costs"]),
        np.asarray(data["weights"]),
        1,
        np.asarray(data["probabilities"]),
    )
    observed = [asdict(row) for row in result]
    _expect(observed, data["one_site_rows"], "robust hand-calculated table")
    return {
        "rows": [{**row, "selected_indices": list(row["selected_indices"])} for row in observed]
    }


def check_mcda(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["decisions"]["mcda"]
    result = weighted_sum(
        np.asarray(data["matrix"]),
        np.asarray(data["weights"]),
        minimise=np.asarray(data["minimise"]),
    )
    _expect(result.normalised_matrix, data["normalised"], "mixed criterion directions and constant")
    _expect(result.scores, data["scores"], "hand-calculated weighted scores")
    _expect(result.ranking, data["ranking"], "stable tied ranking")
    return {"scores": result.scores.tolist(), "ranking": result.ranking.tolist()}


def check_seeded_mcda_voi(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["decisions"]["seeded"]
    reference = fixtures["seeded-reference"]
    matrix, minimise = np.asarray(data["matrix"]), np.asarray(data["minimise"])
    settings = {
        "minimise": minimise,
        "draws": data["draws"],
        "seed": data["seed"],
        "concentration": np.asarray(data["concentration"]),
    }
    result = stochastic_acceptability(matrix, **settings)
    repeated = stochastic_acceptability(matrix, **settings)
    stream_hash = hashlib.sha256(result.weight_samples.astype("<f8").tobytes()).hexdigest()
    _expect(stream_hash, reference["weight_samples_f64le_sha256"], "registered seeded stream")
    for field in (
        "weight_samples",
        "rank_acceptability",
        "first_rank_probability",
        "expected_rank",
    ):
        _require(
            np.array_equal(getattr(result, field), getattr(repeated, field)), f"repeat {field}"
        )
    samples = result.weight_samples.tolist()
    _require(
        all(min(row) >= 0 and math.isclose(math.fsum(row), 1) for row in samples), "Weight simplex"
    )
    utility = [[1.0 - row[0], row[0], 0.4] for row in samples]
    counts = [[0] * 3 for _ in range(3)]
    for row in utility:
        for rank, alternative in enumerate(
            sorted(range(3), key=lambda index: (-row[index], index))
        ):
            counts[alternative][rank] += 1
    _expect(counts, reference["rank_counts"], "independent scalar rank counts")
    draws = data["draws"]
    _expect(
        result.rank_acceptability,
        [[value / draws for value in row] for row in counts],
        "SMAA ranks",
    )
    _expect(result.first_rank_probability, [row[0] / draws for row in counts], "SMAA winners")
    _expect(
        result.expected_rank,
        [math.fsum((rank + 1) * count for rank, count in enumerate(row)) / draws for row in counts],
        "SMAA expected ranks",
    )
    expected = [math.fsum(row[index] for row in utility) / draws for index in range(3)]
    perfect = math.fsum(max(row) for row in utility) / draws
    evpi = perfect - max(expected)
    losses = [perfect - value for value in expected]
    _expect(expected, reference["expected_net_benefit"], "registered scalar mean utilities")
    _expect(evpi, reference["evpi_per_decision"], "registered scalar EVPI")
    _expect(losses, reference["expected_opportunity_loss"], "registered scalar expected loss")
    actual_utility = result.weight_samples @ normalise_matrix(matrix, minimise=minimise).T
    value = core_voi(actual_utility)
    _expect(value.expected_net_benefit, expected, "seeded expected utility")
    _expect(value.current_best_index, expected.index(max(expected)), "seeded current decision")
    _expect(value.evpi_per_decision, evpi, "seeded EVPI")
    _expect(value.expected_opportunity_loss, losses, "seeded opportunity loss")
    _expect(
        value.probability_optimal, [row[0] / draws for row in counts], "seeded probability optimal"
    )
    labels = [int(row[0] >= 0.5) for row in samples]
    _expect(evppi_discrete_groups(actual_utility, labels), evpi, "winner-identifying information")
    ordered = sorted(range(draws), key=lambda index: samples[index][0])
    groups = [ordered[start : start + draws // 4] for start in range(0, draws, draws // 4)]
    partial = math.fsum(
        max(
            math.fsum(utility[index][alternative] for index in group) / len(group)
            for alternative in range(3)
        )
        * len(group)
        / draws
        for group in groups
    ) - max(expected)
    _expect(partial, reference["evppi_four_quantile_bins"], "registered quantile-bin reference")
    _expect(
        evppi_quantile_bins(actual_utility, result.weight_samples[:, 0], bins=4),
        partial,
        "independent four-bin EVPPI",
    )
    return {
        "seed": data["seed"],
        "draws": draws,
        "stream_sha256": stream_hash,
        "rank_counts": counts,
        "expected_net_benefit": expected,
        "evpi": evpi,
        "evppi_four_quantile_bins": partial,
    }


def check_voi(fixtures: dict[str, Any]) -> dict[str, Any]:
    data = fixtures["decisions"]["voi"]
    net = np.asarray(data["net_benefit"])
    result = core_voi(net)
    for field in (
        "current_best_index",
        "expected_net_benefit",
        "evpi_per_decision",
        "expected_opportunity_loss",
        "probability_optimal",
    ):
        _expect(getattr(result, field), data[field], f"decision-table {field}")
    _expect(evppi_discrete_groups(net, data["informative_groups"]), 2.75, "informative groups")
    _expect(evppi_discrete_groups(net, data["uninformative_groups"]), 0.0, "uninformative groups")
    _expect(
        evppi_quantile_bins(net, np.asarray(data["parameter_draws"]), bins=2), 2.75, "two-bin EVPPI"
    )
    evsi = evsi_from_posterior_net_benefit(net, np.asarray(data["posterior_expected_net_benefit"]))
    _expect(evsi, data["evsi"], "coherent-posterior EVSI")
    _expect(
        population_value(evsi, **data["population"]), data["population_evsi"], "discounted value"
    )
    research = research_value(
        research_id="synthetic",
        evsi_per_decision=evsi,
        research_cost=data["research_cost"],
        **data["population"],
    )
    _expect(research.affected_decisions, data["affected_decisions"], "discounted decisions")
    _expect(research.expected_net_benefit_of_sampling, data["enbs"], "synthetic ENBS arithmetic")
    return {
        "evpi": result.evpi_per_decision,
        "evsi": evsi,
        "population_evsi": research.discounted_population_evsi,
        "synthetic_enbs": research.expected_net_benefit_of_sampling,
    }


CHECKS = (
    check_demand_conservation,
    check_national_demand,
    check_assignments,
    check_referential_integrity,
    check_weighted_summaries,
    check_baseline_conservation,
    check_course_costs,
    check_cost_accounting,
    check_optimisation,
    check_national_summary,
    check_robust_optimisation,
    check_mcda,
    check_seeded_mcda_voi,
    check_voi,
)


def run_verification(fixture_directory: Path = DEFAULT_FIXTURES) -> dict[str, Any]:
    """Return a receipt with individual pass/fail results and exact scientific evidence scope."""
    results = []
    identities: dict[str, Any] = {}
    try:
        fixtures, identities = load_registered_fixtures(fixture_directory)
    except (KeyError, OSError, ValueError) as error:
        results.append({"check": "fixture_registration", "status": "failed", "error": str(error)})
    else:
        for check in CHECKS:
            try:
                observed = check(fixtures)
            except (
                AssertionError,
                KeyError,
                RuntimeError,
                TypeError,
                ValueError,
                pl.exceptions.PolarsError,
            ) as error:
                results.append({"check": check.__name__, "status": "failed", "error": str(error)})
            else:
                results.append({"check": check.__name__, "status": "passed", "observed": observed})
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=normal"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return {
        "schema_version": "1.0.0",
        "status": "passed" if all(row["status"] == "passed" for row in results) else "failed",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "claim_boundary": CLAIM_BOUNDARY,
        "historical_scientific_replay_passed": False,
        "replacement_freeze_approved": False,
        "git_revision": revision,
        "hosted_execution": {
            key: os.environ.get(key)
            for key in ("GITHUB_REPOSITORY", "GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT")
        },
        "working_tree_dirty": bool(dirty),
        "source_sha256": {name: sha256(ROOT / name) for name in SOURCE_FILES},
        "runtime": {
            "python": platform.python_version(),
            **{
                name: importlib.metadata.version(name)
                for name in ("numpy", "scipy", "polars", "pyarrow")
            },
        },
        "tolerances": {
            "float_absolute": 1e-10,
            "float_relative": 1e-12,
            "stream_hashes_and_integer_counts": "exact",
        },
        **identities,
        "checks": results,
    }


def main() -> int:
    """Write a machine receipt if requested and fail the gate on any incorrect result."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    receipt = run_verification(args.fixtures)
    content = json.dumps(receipt, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if args.receipt is not None:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(content, encoding="utf-8")
    print(content, end="")
    return 0 if receipt["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
