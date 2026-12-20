#!/usr/bin/env python3
"""Materialise tractable exact optimisation comparisons for national routes."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from closer_to_whom.national_routes import keyed_routes
from closer_to_whom.optimisation import (
    ParetoPoint,
    maximal_coverage,
    pareto_frontier,
    solve_location_allocation,
)
from closer_to_whom.policy_frontier import build_policy_frontier, validate_policy_frontier
from closer_to_whom.robust_optimisation import robust_p_median_oracle

ROOT = Path(__file__).resolve().parents[1]
SITE_COUNTS = (1, 3, 5)


def _inputs(demand_path: Path, routes_path: Path) -> tuple[np.ndarray, np.ndarray, list[str]]:
    inputs = keyed_routes(pl.read_parquet(demand_path), pl.read_parquet(routes_path))
    return inputs.values["one_way_minutes"], inputs.weights, list(inputs.facility_ids)


def _weighted_quantile(values: np.ndarray, weights: np.ndarray, quantile: float) -> float:
    order = np.argsort(values, kind="stable")
    ordered_values = values[order]
    cumulative = np.cumsum(weights[order]) / weights.sum()
    return float(ordered_values[np.searchsorted(cumulative, quantile, side="left")])


def _frontier(rows: list[dict[str, Any]], costs: np.ndarray, weights: np.ndarray) -> dict[str, Any]:
    points: list[ParetoPoint] = []
    details: dict[str, dict[str, Any]] = {}
    for row in rows:
        selected = tuple(row["selected_facility_indices"])
        served = costs[:, selected].min(axis=1)
        stressed = (costs * 1.10)[:, selected].min(axis=1)
        label = f"{row['objective']}-p{row['site_count']}"
        objectives = (
            float(np.average(served, weights=weights)),
            _weighted_quantile(served, weights, 0.9) - _weighted_quantile(served, weights, 0.5),
            float(row["site_count"]),
            float(np.average(stressed - served, weights=weights)),
        )
        points.append(ParetoPoint(label, objectives))
        details[label] = {
            "label": label,
            "site_count": row["site_count"],
            "objective": row["objective"],
            "selected_facility_ids": row["selected_facility_ids"],
            "access_weighted_mean_minutes": objectives[0],
            "equity_p90_minus_p50_minutes": objectives[1],
            "resource_site_count": objectives[2],
            "resilience_stress_delta_weighted_mean_minutes": objectives[3],
        }
    frontier = pareto_frontier(points, minimise=(True, True, True, True))
    return {
        "status": "materialized_non_dominated_frontier",
        "objective_directions": {
            "access_weighted_mean_minutes": "minimise",
            "equity_p90_minus_p50_minutes": "minimise",
            "resource_site_count": "minimise",
            "resilience_stress_delta_weighted_mean_minutes": "minimise",
        },
        "frontier": [details[point.label] for point in frontier],
        "candidate_count": len(points),
        "scenario": "counterfactual_uniform_route_time_stress_10_percent",
        "equity_scope": "aggregate travel-dispersion proxy; not individual or protected-group equity evidence",
        "claim_boundary": "Non-dominated configurations within the enumerated candidate set only; not a policy or operational recommendation.",
    }


def _source_bound_frontier(
    demand_path: Path,
    routes_path: Path,
    scenario_path: Path,
    costs_path: Path,
    exact_rows: list[dict[str, Any]],
    robust_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    scenario = json.loads(scenario_path.read_text(encoding="utf-8"))
    core_receipt = json.loads(scenario_path.with_name("receipt.json").read_text(encoding="utf-8"))
    if core_receipt.get("status") != "completed_source_backed_aggregate_analysis":
        raise ValueError("Greedy candidate report requires a completed core analysis receipt")
    expected = {
        "aggregate_demand": hashlib.sha256(demand_path.read_bytes()).hexdigest(),
        "baseline_osrm_routes": hashlib.sha256(routes_path.read_bytes()).hexdigest(),
        "travel_cost_parameters": hashlib.sha256(costs_path.read_bytes()).hexdigest(),
    }
    if any(core_receipt.get("inputs", {}).get(key) != value for key, value in expected.items()):
        raise ValueError("Greedy candidate report uses a different demand, route or cost input")
    recorded = [
        row for row in core_receipt.get("outputs", []) if row.get("output") == "scenario_summary"
    ]
    if (
        len(recorded) != 1
        or recorded[0].get("sha256") != hashlib.sha256(scenario_path.read_bytes()).hexdigest()
    ):
        raise ValueError("Greedy candidate report does not match its core receipt")
    costs = json.loads(costs_path.read_text(encoding="utf-8"))
    vehicle = [row for row in costs.get("parameters", []) if row.get("id") == "K01"]
    if (
        len(vehicle) != 1
        or vehicle[0].get("unit") != "NZD_per_km"
        or vehicle[0].get("source_ids") != ["candidate.ird-kilometre-rates"]
        or isinstance(vehicle[0].get("value"), bool)
        or not isinstance(vehicle[0].get("value"), (int, float))
        or not math.isfinite(vehicle[0]["value"])
        or vehicle[0]["value"] <= 0
    ):
        raise ValueError("Frontier requires the recorded K01 vehicle resource scenario")
    candidates = [
        {
            "label": f"{row['objective']}-p{row['site_count']}",
            "selected_facility_ids": row["selected_facility_ids"],
        }
        for row in exact_rows
    ]
    candidates.extend(
        {
            "label": f"robust-p{row['site_count']}-rank{index}",
            "selected_facility_ids": row["selected_facility_ids"],
        }
        for index, row in enumerate(robust_rows)
    )
    candidates.extend(
        {
            "label": f"greedy-{row['configuration_id']}",
            "selected_facility_ids": row["candidate_facility_ids"],
        }
        for row in scenario["configurations"]
    )
    frontier = build_policy_frontier(
        pl.read_parquet(demand_path),
        pl.read_parquet(routes_path),
        candidates,
        vehicle_rate=float(vehicle[0]["value"]),
    )
    frontier["source_inputs"] = {
        **expected,
        "scenario_summary": hashlib.sha256(scenario_path.read_bytes()).hexdigest(),
        "core_receipt": hashlib.sha256(
            scenario_path.with_name("receipt.json").read_bytes()
        ).hexdigest(),
    }
    frontier["parameter_ids"] = ["K01"]
    frontier["source_ids"] = ["candidate.nzdep2023", "candidate.ird-kilometre-rates"]
    validate_policy_frontier(frontier)
    return frontier


def build_report(
    demand_path: Path,
    routes_path: Path,
    *,
    scenario_path: Path | None = None,
    costs_path: Path | None = None,
) -> dict[str, Any]:
    if (scenario_path is None) != (costs_path is None):
        raise ValueError("Source-bound frontier requires both scenario and cost inputs")
    costs, weights, facilities = _inputs(demand_path, routes_path)
    rows: list[dict[str, Any]] = []
    for count in SITE_COUNTS:
        for objective in ("p_median", "p_center"):
            started = time.perf_counter()
            solution = solve_location_allocation(
                costs, weights, site_count=count, objective=objective
            )
            rows.append(
                {
                    "site_count": count,
                    "objective": objective,
                    "solver": solution.solver,
                    "solver_status": "optimal" if solution.optimal else "feasible",
                    "optimal": solution.optimal,
                    "objective_value": solution.objective_value,
                    "bound": solution.objective_value if solution.optimal else None,
                    "optimality_gap": 0.0 if solution.optimal else None,
                    "runtime_seconds": round(time.perf_counter() - started, 6),
                    "selected_facility_indices": list(solution.selected_indices),
                    "selected_facility_ids": [
                        facilities[index] for index in solution.selected_indices
                    ],
                }
            )
        started = time.perf_counter()
        coverage = maximal_coverage(costs, weights, site_count=count, threshold=60.0)
        rows.append(
            {
                "site_count": count,
                "objective": "maximal_coverage_at_60_minutes",
                "solver": coverage.solver,
                "solver_status": "optimal" if coverage.optimal else "feasible",
                "optimal": coverage.optimal,
                "objective_value": coverage.objective_value,
                "bound": coverage.objective_value if coverage.optimal else None,
                "optimality_gap": 0.0 if coverage.optimal else None,
                "runtime_seconds": round(time.perf_counter() - started, 6),
                "selected_facility_indices": list(coverage.selected_indices),
                "selected_facility_ids": [facilities[index] for index in coverage.selected_indices],
            }
        )
    robust_started = time.perf_counter()
    scenario_costs = np.stack((costs, costs * 1.10))
    robust_rows = []
    for count in SITE_COUNTS:
        selections = robust_p_median_oracle(scenario_costs, weights, count)
        for selection in selections[:3]:
            robust_rows.append(
                {
                    "site_count": count,
                    "selected_facility_ids": [
                        facilities[index] for index in selection.selected_indices
                    ],
                    "expected_weighted_minutes": selection.expected_objective,
                    "worst_case_weighted_minutes": selection.worst_case_objective,
                    "maximum_regret_weighted_minutes": selection.maximum_regret,
                }
            )
    report = {
        "schema_version": "1.0.0",
        "status": "materialized_exact_tractable_optimisation_comparison",
        "analysis_population": "aggregate_expected_course_cells",
        "site_counts": list(SITE_COUNTS),
        "coverage_threshold_minutes": 60.0,
        "rows": rows,
        "solver_scope": "Exact deterministic enumeration for p=1,3,5; each row records status, bound, gap, and runtime. Robust enumeration is exact within the two-scenario finite scope.",
        "robust_analysis": {
            "status": "materialized_exact_counterfactual_robust_p_median",
            "solver": "robust_p_median_oracle",
            "optimality": "exact_within_declared_scope",
            "scenario_definitions": [
                {"id": "nominal_route_matrix", "observed": True},
                {"id": "counterfactual_uniform_route_time_stress_10_percent", "observed": False},
            ],
            "rows": robust_rows,
            "runtime_seconds": round(time.perf_counter() - robust_started, 6),
            "claim_boundary": "Stress scenario is structural and hypothetical; it is not an observed disruption forecast or operational assurance.",
        },
        "multiobjective_frontier": _frontier(rows, costs, weights),
        "source_inputs": {
            "demand_cells": demand_path.as_posix(),
            "route_matrix": routes_path.as_posix(),
            "demand_cells_sha256": hashlib.sha256(demand_path.read_bytes()).hexdigest(),
            "route_matrix_sha256": hashlib.sha256(routes_path.read_bytes()).hexdigest(),
        },
        "claim_boundary": (
            "Exactness applies only to the declared finite p=1,3,5 route-selection problems and their "
            "stated objectives. Candidate facilities remain plausible locations, not confirmed services; "
            "the results are not operational or policy recommendations."
        ),
        "observed_capacity": "unknown",
        "operational_recommendation": False,
        "generated_at": "derived_from_frozen_national_inputs",
    }
    if scenario_path is not None and costs_path is not None:
        report["schema_version"] = "1.1.0"
        report["source_bound_frontier"] = _source_bound_frontier(
            demand_path,
            routes_path,
            scenario_path,
            costs_path,
            rows,
            robust_rows,
        )
        report["source_inputs"].update(
            {
                "scenario_summary_sha256": hashlib.sha256(scenario_path.read_bytes()).hexdigest(),
                "travel_cost_parameters_sha256": hashlib.sha256(
                    costs_path.read_bytes()
                ).hexdigest(),
            }
        )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--demand", type=Path, default=ROOT / "data/derived/national-demand-cells.parquet"
    )
    parser.add_argument("--routes", type=Path, default=ROOT / "data/derived/route-matrix.parquet")
    parser.add_argument(
        "--scenario", type=Path, default=ROOT / "reports/national-analysis/scenario_summary.json"
    )
    parser.add_argument("--costs", type=Path, default=ROOT / "reports/travel-cost-parameters.json")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "reports/national-analysis/optimisation-comparison.json",
    )
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            build_report(
                args.demand, args.routes, scenario_path=args.scenario, costs_path=args.costs
            ),
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    print(args.output)


if __name__ == "__main__":
    main()
