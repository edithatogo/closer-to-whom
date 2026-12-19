"""Keep route costs, demand weights, and reported facility identities aligned."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import polars as pl
import pytest

_SPEC = importlib.util.spec_from_file_location(
    "national_optimisation_input_regression",
    Path(__file__).parents[2] / "scripts/materialize_optimisation_comparison.py",
)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)


@pytest.fixture
def route_inputs(tmp_path: Path) -> tuple[Path, Path, np.ndarray, np.ndarray, list[str]]:
    """Use two-digit indices on both axes and nonuniform demand weights."""
    origins = [f"demand-{index:02}" for index in range(12)]
    facilities = [f"site-{index:02}" for index in range(12)]
    weights = np.arange(1, 13, dtype=float)
    costs = np.asarray(
        [
            [float(origin) + (0.1 if facility == 2 else 100.0 + facility) for facility in range(12)]
            for origin in range(12)
        ]
    )
    demand_path = tmp_path / "demand.parquet"
    routes_path = tmp_path / "routes.parquet"
    pl.DataFrame({"demand_cell_id": origins, "expected_courses": weights}).reverse().write_parquet(
        demand_path
    )
    pl.DataFrame(
        [
            {
                "demand_cell_id": origin,
                "facility_id": facility,
                "one_way_minutes": costs[origin_index, facility_index],
            }
            for origin_index, origin in enumerate(origins)
            for facility_index, facility in enumerate(facilities)
        ]
    ).reverse().write_parquet(routes_path)
    return demand_path, routes_path, costs, weights, facilities


def test_two_digit_indices_keep_both_matrix_axes_aligned(
    route_inputs: tuple[Path, Path, np.ndarray, np.ndarray, list[str]],
) -> None:
    demand_path, routes_path, expected_costs, expected_weights, expected_facilities = route_inputs
    costs, weights, facilities = _MODULE._inputs(demand_path, routes_path)
    np.testing.assert_array_equal(costs, expected_costs)
    np.testing.assert_array_equal(weights, expected_weights)
    assert facilities == expected_facilities


def test_report_objectives_use_the_routes_for_the_reported_sites(
    route_inputs: tuple[Path, Path, np.ndarray, np.ndarray, list[str]],
) -> None:
    demand_path, routes_path, _, _, _ = route_inputs
    report = _MODULE.build_report(demand_path, routes_path)
    demand = {
        row["demand_cell_id"]: row["expected_courses"]
        for row in pl.read_parquet(demand_path).iter_rows(named=True)
    }
    routes = {
        (row["demand_cell_id"], row["facility_id"]): row["one_way_minutes"]
        for row in pl.read_parquet(routes_path).iter_rows(named=True)
    }

    def selected_minutes(selected: list[str]) -> dict[str, float]:
        return {origin: min(routes[origin, site] for site in selected) for origin in demand}

    def weighted_minutes(selected: list[str]) -> float:
        return sum(
            demand[origin] * minutes for origin, minutes in selected_minutes(selected).items()
        )

    one_site = next(
        row for row in report["rows"] if row["site_count"] == 1 and row["objective"] == "p_median"
    )
    assert one_site["selected_facility_ids"] == ["site-02"]
    assert one_site["objective_value"] == pytest.approx(579.8)

    for row in report["rows"]:
        served = selected_minutes(row["selected_facility_ids"])
        if row["objective"] == "p_median":
            expected = sum(demand[origin] * minutes for origin, minutes in served.items())
        elif row["objective"] == "p_center":
            expected = max(served.values())
        else:
            assert row["objective"] == "maximal_coverage_at_60_minutes"
            expected = sum(demand[origin] for origin, minutes in served.items() if minutes <= 60.0)
        assert row["objective_value"] == pytest.approx(expected)

    optimum = weighted_minutes(["site-02"])
    for row in report["robust_analysis"]["rows"]:
        nominal = weighted_minutes(row["selected_facility_ids"])
        assert row["expected_weighted_minutes"] == pytest.approx(1.05 * nominal)
        assert row["worst_case_weighted_minutes"] == pytest.approx(1.10 * nominal)
        assert row["maximum_regret_weighted_minutes"] == pytest.approx(1.10 * (nominal - optimum))

    for row in report["multiobjective_frontier"]["frontier"]:
        mean = weighted_minutes(row["selected_facility_ids"]) / sum(demand.values())
        assert row["access_weighted_mean_minutes"] == pytest.approx(mean)
        assert row["resilience_stress_delta_weighted_mean_minutes"] == pytest.approx(0.1 * mean)
