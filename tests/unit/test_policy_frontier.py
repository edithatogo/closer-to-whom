"""Independent keyed arithmetic and dominance checks for a synthetic frontier."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from scripts.materialize_optimisation_comparison import _source_bound_frontier

from closer_to_whom.national_routes import keyed_routes
from closer_to_whom.policy_frontier import (
    OBJECTIVES,
    build_policy_frontier,
    validate_policy_frontier,
    validate_source_bound_frontier_report,
)


@pytest.fixture
def inputs() -> tuple[pl.DataFrame, pl.DataFrame, list[dict]]:
    """Six artificial aggregate cells, including one explicit unknown quintile."""
    origins = [f"area-{index}" for index in range(6)]
    demand = pl.DataFrame(
        {
            "demand_cell_id": origins,
            "expected_courses": [1.0] * 6,
            "deprivation_quintile": [1, 2, 3, 4, 5, None],
            "deprivation_status": ["matched_nzdep2023_sa2_code"] * 5
            + ["unknown_source_value_blank"],
        }
    ).reverse()
    minutes = {"A": [1, 4, 7, 10, 13, 16], "B": [1, 3, 6, 9, 12, 15], "C": [20, 1, 8, 2, 11, 5]}
    distance = {
        "A": [1, 4, 7, 10, 13, 16],
        "B": [20, 30, 60, 90, 120, 150],
        "C": [2, 1, 8, 2, 11, 5],
    }
    routes = pl.DataFrame(
        [
            {
                "demand_cell_id": origin,
                "facility_id": facility,
                "one_way_minutes": float(minutes[facility][index]),
                "one_way_km": float(distance[facility][index]),
                "route_is_approximation": False,
            }
            for facility in ("C", "A", "B")
            for index, origin in enumerate(origins)
        ]
    ).reverse()
    candidates = [
        {"label": "A-only", "selected_facility_ids": ["A"]},
        {"label": "AB", "selected_facility_ids": ["B", "A"]},
        {"label": "AC", "selected_facility_ids": ["C", "A"]},
        {"label": "BC", "selected_facility_ids": ["B", "C"]},
        {"label": "ABC", "selected_facility_ids": ["A", "B", "C"]},
        {"label": "same-ABC", "selected_facility_ids": ["C", "B", "A"]},
    ]
    return demand, routes, candidates


def test_hand_calculated_objectives_unknown_weight_ties_and_dominance(inputs) -> None:
    demand, routes, candidates = inputs
    report = build_policy_frontier(demand, routes, candidates, vehicle_rate=0.5)
    validate_policy_frontier(report)
    by_sites = {tuple(row["selected_facility_ids"]): row for row in report["candidates"]}
    # These values are hand-calculated from the fixture, independently of the generator.
    expected = {
        ("A", "B"): (46 / 6, 12, 451, 5 / 6),
        ("A", "C"): (27 / 6, 11, 27, 24 / 6),
        ("B", "C"): (26 / 6, 11, 99, 21 / 6),
        ("A", "B", "C"): (26 / 6, 11, 80, 20 / 6),
    }
    for sites, values in expected.items():
        assert tuple(by_sites[sites][key] for key in OBJECTIVES) == pytest.approx(values)
    assert report["expected_courses"] == 6
    assert report["known_deprivation_expected_courses"] == 5
    assert report["unknown_deprivation_expected_courses"] == 1
    assert report["unknown_deprivation_cell_count"] == 1
    assert report["candidate_count"] == 5
    assert report["input_candidate_count"] == 6
    assert report["eligible_candidate_count"] == 4
    assert by_sites[("A", "B", "C")]["source_labels"] == ["ABC", "same-ABC"]
    assert by_sites[("A",)][OBJECTIVES[3]] is None
    assert by_sites[("A",)]["status"].startswith("excluded_")
    assert set(report["frontier_ids"]) == {
        by_sites[sites]["configuration_id"] for sites in (("A", "B"), ("A", "C"), ("A", "B", "C"))
    }
    assert report["dominated_ids"] == [by_sites[("B", "C")]["configuration_id"]]


def test_direct_source_ids_reconstruct_each_candidate_and_every_removal(inputs) -> None:
    demand, routes, candidates = inputs
    report = build_policy_frontier(demand, routes, candidates, vehicle_rate=0.5)
    weights = {row["demand_cell_id"]: row["expected_courses"] for row in demand.to_dicts()}
    grid = {(row["demand_cell_id"], row["facility_id"]): row for row in routes.to_dicts()}
    for row in report["candidates"]:
        selected = row["selected_facility_ids"]
        chosen = {
            origin: min(selected, key=lambda site: (grid[origin, site]["one_way_minutes"], site))
            for origin in weights
        }
        mean = sum(
            weights[origin] * grid[origin, chosen[origin]]["one_way_minutes"] for origin in weights
        ) / sum(weights.values())
        cost = sum(
            weights[origin] * grid[origin, chosen[origin]]["one_way_km"] for origin in weights
        )
        assert row[OBJECTIVES[0]] == pytest.approx(mean)
        assert row[OBJECTIVES[2]] == pytest.approx(cost)
        for removal in row["site_removals"]:
            remaining = set(selected) - {removal["removed_facility_id"]}
            after = sum(
                weights[origin] * min(grid[origin, site]["one_way_minutes"] for site in remaining)
                for origin in weights
            ) / sum(weights.values())
            assert removal["weighted_mean_after_minutes"] == pytest.approx(after)
            assert removal["delta_weighted_mean_minutes"] == pytest.approx(after - mean)


@pytest.mark.parametrize(
    "field",
    [
        "vehicle_resource_scope",
        "resource_completeness",
        "decision_completeness",
        "resilience_scope",
        "equity_scope",
        "unestimated_resource_components",
        "claim_boundary",
    ],
)
def test_partial_evidence_boundaries_cannot_be_removed(inputs, field: str) -> None:
    demand, routes, candidates = inputs
    report = build_policy_frontier(demand, routes, candidates, vehicle_rate=0.5)
    report.pop(field)
    with pytest.raises(ValueError):
        validate_policy_frontier(report)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("vehicle_rate_nzd_per_km", -1),
        ("unknown_deprivation_cell_count", -12),
        ("candidate_facility_count", 1),
        ("input_candidate_count", 0),
        ("dominance_absolute_tolerance", 999),
        ("candidate_count", True),
    ],
)
def test_report_rejects_invalid_rates_counts_and_changed_dominance(inputs, field, value) -> None:
    demand, routes, candidates = inputs
    report = build_policy_frontier(demand, routes, candidates, vehicle_rate=0.5)
    report[field] = value
    with pytest.raises(ValueError):
        validate_policy_frontier(report)


def test_report_identity_must_bind_actual_sites(inputs) -> None:
    demand, routes, candidates = inputs
    report = build_policy_frontier(demand, routes, candidates, vehicle_rate=0.5)
    single = next(row for row in report["candidates"] if row["site_count"] == 1)
    single["configuration_id"] = "unrelated-network"
    with pytest.raises(ValueError, match="canonical site set"):
        validate_policy_frontier(report)


def test_source_bound_frontier_requires_recorded_route_qualification(inputs) -> None:
    demand, routes, candidates = inputs
    with pytest.raises(ValueError, match="qualification flags"):
        build_policy_frontier(
            demand, routes.drop("route_is_approximation"), candidates, vehicle_rate=0.5
        )


def test_historical_proxy_recognition_is_exact_and_does_not_qualify_new_contract() -> None:
    path = Path(__file__).parents[2] / "reports/national-analysis/optimisation-comparison.json"
    report = json.loads(path.read_text())
    assert validate_source_bound_frontier_report(report, allow_historical=True) == (
        "historical_v1_proxy_frontier_only"
    )
    with pytest.raises(ValueError, match="requires schema"):
        validate_source_bound_frontier_report(report)
    report["claim_boundary"] += " Changed report."
    with pytest.raises(ValueError, match="Unrecognised historical"):
        validate_source_bound_frontier_report(report, allow_historical=True)


def test_current_frontier_requires_all_parent_and_nested_evidence_bindings(inputs) -> None:
    demand, routes, candidates = inputs
    frontier = build_policy_frontier(demand, routes, candidates, vehicle_rate=0.5)
    mapping = {
        "aggregate_demand": "demand_cells_sha256",
        "baseline_osrm_routes": "route_matrix_sha256",
        "travel_cost_parameters": "travel_cost_parameters_sha256",
        "scenario_summary": "scenario_summary_sha256",
    }
    frontier["source_inputs"] = {
        key: str(index) * 64 for index, key in enumerate([*mapping, "core_receipt"], start=1)
    }
    frontier["source_ids"] = ["candidate.nzdep2023", "candidate.ird-kilometre-rates"]
    frontier["parameter_ids"] = ["K01"]
    report = {
        "schema_version": "1.1.0",
        "source_bound_frontier": frontier,
        "source_inputs": {value: frontier["source_inputs"][key] for key, value in mapping.items()},
    }
    assert validate_source_bound_frontier_report(report).startswith("current_v1_1_")
    report["source_inputs"]["demand_cells_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="differ from its parent"):
        validate_source_bound_frontier_report(report)
    report["schema_version"] = "1.0.0"
    with pytest.raises(ValueError, match="Unrecognised historical"):
        validate_source_bound_frontier_report(report, allow_historical=True)


@pytest.mark.parametrize(
    "fault", [None, "stale_routes", "incomplete_core", "boolean_rate", "foreign_rate_source"]
)
def test_materializer_requires_completed_same_input_core_and_qualified_rate(
    inputs, tmp_path, fault
) -> None:
    import hashlib

    demand, routes, _ = inputs
    demand_path, routes_path = tmp_path / "demand.parquet", tmp_path / "routes.parquet"
    demand.write_parquet(demand_path)
    routes.write_parquet(routes_path)
    costs = {
        "parameters": [
            {
                "id": "K01",
                "value": 0.5,
                "unit": "NZD_per_km",
                "source_ids": ["candidate.ird-kilometre-rates"],
            }
        ]
    }
    if fault == "boolean_rate":
        costs["parameters"][0]["value"] = True
    elif fault == "foreign_rate_source":
        costs["parameters"][0]["source_ids"] = ["unrelated.source"]
    costs_path, scenario_path = tmp_path / "costs.json", tmp_path / "scenario_summary.json"
    costs_path.write_text(json.dumps(costs))
    scenario_path.write_text(
        json.dumps(
            {
                "configurations": [
                    {"configuration_id": "all", "candidate_facility_ids": ["A", "B", "C"]}
                ]
            }
        )
    )
    core = {
        "status": "completed_source_backed_aggregate_analysis",
        "inputs": {
            name: hashlib.sha256(path.read_bytes()).hexdigest()
            for name, path in {
                "aggregate_demand": demand_path,
                "baseline_osrm_routes": routes_path,
                "travel_cost_parameters": costs_path,
            }.items()
        },
        "outputs": [
            {
                "output": "scenario_summary",
                "sha256": hashlib.sha256(scenario_path.read_bytes()).hexdigest(),
            }
        ],
    }
    if fault == "stale_routes":
        core["inputs"]["baseline_osrm_routes"] = "0" * 64
    elif fault == "incomplete_core":
        core["status"] = "failed"
    scenario_path.with_name("receipt.json").write_text(json.dumps(core))
    exact = [{"objective": "p_median", "site_count": 2, "selected_facility_ids": ["A", "B"]}]
    robust = [{"site_count": 2, "selected_facility_ids": ["A", "C"]}]
    if fault is not None:
        with pytest.raises(ValueError):
            _source_bound_frontier(
                demand_path, routes_path, scenario_path, costs_path, exact, robust
            )
    else:
        report = _source_bound_frontier(
            demand_path, routes_path, scenario_path, costs_path, exact, robust
        )
        assert report["candidate_count"] == 3
        assert report["vehicle_rate_nzd_per_km"] == 0.5
        assert len(report["source_inputs"]) == 5


def test_row_and_candidate_order_do_not_change_scientific_result(inputs) -> None:
    demand, routes, candidates = inputs
    first = build_policy_frontier(demand, routes, candidates, vehicle_rate=0.5)
    second = build_policy_frontier(
        demand.reverse(), routes.reverse(), candidates[::-1], vehicle_rate=0.5
    )
    assert first == second


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate_pair",
        "foreign_origin",
        "missing_pair",
        "duplicate_demand",
        "nan_time",
        "negative_distance",
        "negative_weight",
        "zero_weight",
        "unknown_route",
        "approximation",
    ],
)
def test_bad_inputs_fail_before_matrix_reshape(inputs, fault: str) -> None:
    demand, routes, _ = inputs
    if fault == "duplicate_pair":
        routes = pl.concat([routes.head(routes.height - 1), routes.head(1)])
    elif fault == "foreign_origin":
        routes = routes.with_columns(
            pl.when(pl.col("demand_cell_id") == "area-0")
            .then(pl.lit("foreign"))
            .otherwise(pl.col("demand_cell_id"))
            .alias("demand_cell_id")
        )
    elif fault == "missing_pair":
        routes = routes.head(routes.height - 1)
    elif fault == "duplicate_demand":
        demand = pl.concat([demand.head(demand.height - 1), demand.head(1)])
    elif fault == "nan_time":
        routes = routes.with_columns(pl.lit(float("nan")).alias("one_way_minutes"))
    elif fault == "negative_distance":
        routes = routes.with_columns(pl.lit(-1.0).alias("one_way_km"))
    elif fault == "negative_weight":
        demand = demand.with_columns(pl.lit(-1.0).alias("expected_courses"))
    elif fault == "zero_weight":
        demand = demand.with_columns(pl.lit(0.0).alias("expected_courses"))
    elif fault == "unknown_route":
        routes = routes.with_columns(pl.lit(None, dtype=pl.Boolean).alias("route_is_approximation"))
    else:
        routes = routes.with_columns(pl.lit(True).alias("route_is_approximation"))
    with pytest.raises(ValueError):
        keyed_routes(demand, routes, value_columns=("one_way_minutes", "one_way_km"))


@pytest.mark.parametrize(
    "fault",
    [
        "missing_quintile",
        "imputed_unknown",
        "unknown_status",
        "foreign_site",
        "duplicate_site",
        "reused_label",
        "only_single_site",
        "zero_rate",
        "nan_rate",
    ],
)
def test_frontier_refuses_unidentified_or_unestimable_components(inputs, fault: str) -> None:
    demand, routes, candidates = inputs
    rate = 0.5
    if fault == "missing_quintile":
        demand = demand.with_columns(
            pl.when(pl.col("deprivation_quintile") == 5)
            .then(0.0)
            .otherwise(pl.col("expected_courses"))
            .alias("expected_courses")
        )
    elif fault == "imputed_unknown":
        demand = demand.with_columns(pl.col("deprivation_quintile").fill_null(5))
    elif fault == "unknown_status":
        demand = demand.with_columns(pl.lit("unqualified").alias("deprivation_status"))
    elif fault == "foreign_site":
        candidates[1]["selected_facility_ids"] = ["A", "foreign"]
    elif fault == "duplicate_site":
        candidates[1]["selected_facility_ids"] = ["A", "A"]
    elif fault == "reused_label":
        candidates[1]["label"] = "A-only"
    elif fault == "only_single_site":
        candidates = candidates[:1]
    elif fault == "zero_rate":
        rate = 0.0
    else:
        rate = float("nan")
    with pytest.raises(ValueError):
        build_policy_frontier(demand, routes, candidates, vehicle_rate=rate)


@pytest.mark.parametrize(
    "fault",
    [
        "invented_dominance",
        "nan_objective",
        "single_site_zero",
        "duplicate_id",
        "missing_dimension",
        "wrong_count",
        "lost_unknown",
        "operational_claim",
    ],
)
def test_report_validation_rejects_false_frontier_claims(inputs, fault: str) -> None:
    demand, routes, candidates = inputs
    report = copy.deepcopy(build_policy_frontier(demand, routes, candidates, vehicle_rate=0.5))
    eligible = next(row for row in report["candidates"] if row["status"] == "eligible")
    if fault == "invented_dominance":
        report["frontier_ids"].extend(report["dominated_ids"])
    elif fault == "nan_objective":
        eligible[OBJECTIVES[0]] = float("nan")
    elif fault == "single_site_zero":
        next(row for row in report["candidates"] if row["site_count"] == 1)[OBJECTIVES[3]] = 0.0
    elif fault == "duplicate_id":
        report["candidates"][0]["configuration_id"] = report["candidates"][1]["configuration_id"]
    elif fault == "missing_dimension":
        del report["objective_directions"][OBJECTIVES[1]]
    elif fault == "wrong_count":
        report["candidate_count"] += 1
    elif fault == "lost_unknown":
        report["unknown_deprivation_expected_courses"] = 0
    else:
        report["operational_recommendation"] = True
    with pytest.raises(ValueError):
        validate_policy_frontier(report)


def test_numeric_two_digit_axes_and_nonuniform_weights_remain_aligned() -> None:
    demand = pl.DataFrame(
        {
            "demand_cell_id": [f"d{index:02}" for index in range(12)],
            "expected_courses": list(range(1, 13)),
        }
    ).reverse()
    routes = pl.DataFrame(
        [
            {
                "demand_cell_id": f"d{origin:02}",
                "facility_id": f"s{site:02}",
                "one_way_minutes": 100.0 * origin + site,
            }
            for origin in range(12)
            for site in range(12)
        ]
    ).reverse()
    result = keyed_routes(demand, routes)
    np.testing.assert_array_equal(
        result.values["one_way_minutes"],
        np.asarray([[100.0 * origin + site for site in range(12)] for origin in range(12)]),
    )
    np.testing.assert_array_equal(result.weights, np.arange(1, 13))
