from __future__ import annotations

import numpy as np
import pytest

from closer_to_whom.optimisation import (
    ParetoPoint,
    greedy_p_median,
    maximal_coverage,
    pareto_frontier,
    solve_location_allocation,
)

COSTS = np.array([[1.0, 10.0, 5.0], [9.0, 1.0, 5.0], [4.0, 4.0, 1.0]])
WEIGHTS = np.array([1.0, 1.0, 1.0])


def test_exact_p_median_and_p_center() -> None:
    median = solve_location_allocation(COSTS, WEIGHTS, site_count=2, objective="p_median")
    center = solve_location_allocation(COSTS, WEIGHTS, site_count=2, objective="p_center")
    assert median.optimal and center.optimal
    assert len(median.selected_indices) == 2
    assert median.objective_value <= 6
    assert center.objective_value <= 4


def test_maximal_coverage_and_greedy() -> None:
    coverage = maximal_coverage(COSTS, WEIGHTS, site_count=1, threshold=1.0)
    assert coverage.objective_value == 1.0
    greedy = greedy_p_median(COSTS, WEIGHTS, site_count=2)
    assert len(greedy.selected_indices) == 2
    assert not greedy.optimal


def test_problem_validation_and_oracle_limit() -> None:
    with pytest.raises(ValueError):
        solve_location_allocation(COSTS, WEIGHTS, site_count=0)
    with pytest.raises(ValueError, match="HiGHS"):
        solve_location_allocation(np.ones((2, 20)), np.ones(2), site_count=10, max_enumerations=2)
    with pytest.raises(ValueError):
        maximal_coverage(COSTS, WEIGHTS, site_count=1, threshold=-1)


def test_pareto_frontier() -> None:
    points = (
        ParetoPoint("a", (1.0, 3.0)),
        ParetoPoint("b", (2.0, 2.0)),
        ParetoPoint("c", (3.0, 3.0)),
    )
    frontier = pareto_frontier(points, minimise=(True, True))
    assert {point.label for point in frontier} == {"a", "b"}
    assert pareto_frontier((), minimise=()) == ()
    with pytest.raises(ValueError):
        pareto_frontier(points, minimise=(True,))


def test_location_objectives_are_invariant_to_demand_row_permutation() -> None:
    row_order = np.array([2, 0, 1])

    original_median = solve_location_allocation(COSTS, WEIGHTS, site_count=2, objective="p_median")
    permuted_median = solve_location_allocation(
        COSTS[row_order], WEIGHTS[row_order], site_count=2, objective="p_median"
    )
    original_coverage = maximal_coverage(COSTS, WEIGHTS, site_count=1, threshold=5.0)
    permuted_coverage = maximal_coverage(
        COSTS[row_order], WEIGHTS[row_order], site_count=1, threshold=5.0
    )

    assert permuted_median.selected_indices == original_median.selected_indices
    assert permuted_median.objective_value == pytest.approx(original_median.objective_value)
    assert permuted_coverage.selected_indices == original_coverage.selected_indices
    assert permuted_coverage.objective_value == pytest.approx(original_coverage.objective_value)


def test_zero_weight_rows_do_not_change_the_center_objective() -> None:
    solution = solve_location_allocation(
        np.array([[1.0, 2.0], [100.0, 0.0]]),
        np.array([1.0, 0.0]),
        site_count=1,
        objective="p_center",
    )
    assert solution.selected_indices == (0,)
    assert solution.objective_value == 1.0
    with pytest.raises(ValueError, match="Total demand weight must be positive"):
        solve_location_allocation(COSTS, np.zeros(3), site_count=1)


def test_enumeration_budget_includes_the_exact_boundary() -> None:
    # Three choose two is exactly three; the same declared budget applies to both oracles.
    assert solve_location_allocation(COSTS, WEIGHTS, site_count=2, max_enumerations=3).optimal
    assert maximal_coverage(COSTS, WEIGHTS, site_count=2, threshold=1, max_enumerations=3).optimal
    with pytest.raises(ValueError, match="oracle limit"):
        maximal_coverage(COSTS, WEIGHTS, site_count=2, threshold=1, max_enumerations=2)


def test_exact_ties_and_declared_tolerance_keep_first_candidate() -> None:
    tied = np.ones((1, 2))
    assert solve_location_allocation(tied, np.ones(1), site_count=1).selected_indices == (0,)
    assert maximal_coverage(tied, np.ones(1), site_count=1, threshold=1).selected_indices == (0,)
    # The oracle deliberately requires an improvement greater than its 1e-12 tolerance.
    median = solve_location_allocation(np.array([[1e-12, 0.0]]), np.ones(1), site_count=1)
    coverage = maximal_coverage(
        np.array([[2.0, 0.0]]), np.array([1e-12]), site_count=1, threshold=1
    )
    assert median.selected_indices == coverage.selected_indices == (0,)
    assert median.objective_value == 1e-12
    assert coverage.objective_value == 0.0


@pytest.mark.parametrize(
    ("objectives", "directions", "expected"),
    [
        (((1.0, 1.0), (1.0, 2.0), (2.0, 1.0)), (True, True), ("a",)),
        (((1.0, 2.0), (1.0, 1.0), (2.0, 2.0)), (True, False), ("a",)),
        (((0.0, 0.0), (0.0, 0.0)), (True, True), ("a", "b")),
        (((0.0, 0.0), (1e-12, 1e-12)), (True, True), ("a", "b")),
        (((1e-12, 0.0), (0.0, 2e-12)), (True, True), ("a",)),
    ],
    ids=[
        "weak-dominance",
        "mixed-directions",
        "duplicates",
        "within-tolerance",
        "tolerant-dominance",
    ],
)
def test_pareto_dominance_directions_and_tolerance(objectives, directions, expected) -> None:
    points = tuple(
        ParetoPoint(label, values) for label, values in zip("abc", objectives, strict=False)
    )
    assert tuple(point.label for point in pareto_frontier(points, minimise=directions)) == expected
