"""Declared numerical relations on bounded synthetic integer problems; see QA-010."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from closer_to_whom.optimisation import (
    LocationSolution,
    maximal_coverage,
    solve_location_allocation,
)


@st.composite
def problems(draw: st.DrawFn) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Small positive-weight integer problems avoid floating tie-breaking ambiguity."""
    rows = draw(st.integers(1, 6))
    columns = draw(st.integers(1, 5))
    values = draw(st.lists(st.integers(0, 20), min_size=rows * columns, max_size=rows * columns))
    weights = draw(st.lists(st.integers(1, 9), min_size=rows, max_size=rows))
    sites = draw(st.integers(1, columns))
    threshold = draw(st.integers(0, 20))
    return (
        np.asarray(values, dtype=float).reshape(rows, columns),
        np.asarray(weights),
        sites,
        threshold,
    )


def _solutions(
    costs: np.ndarray, weights: np.ndarray, sites: int, threshold: float
) -> tuple[LocationSolution, ...]:
    return (
        solve_location_allocation(costs, weights, site_count=sites, objective="p_median"),
        solve_location_allocation(costs, weights, site_count=sites, objective="p_center"),
        maximal_coverage(costs, weights, site_count=sites, threshold=threshold),
    )


def _assert_cost_scale(
    original: tuple[LocationSolution, ...], scaled: tuple[LocationSolution, ...], factor: int
) -> None:
    for index, (before, after) in enumerate(zip(original, scaled, strict=True)):
        assert after.selected_indices == before.selected_indices
        assert after.assignment_indices == before.assignment_indices
        expected = before.objective_value * factor if index < 2 else before.objective_value
        assert after.objective_value == pytest.approx(expected, rel=1e-12, abs=1e-12)


@settings(max_examples=40, derandomize=True, deadline=None)
@given(problem=problems(), factor=st.integers(2, 7))
def test_cost_and_threshold_scaling_preserves_decisions(problem, factor: int) -> None:
    costs, weights, sites, threshold = problem
    original = _solutions(costs, weights, sites, threshold)
    transformed = _solutions(costs * factor, weights, sites, threshold * factor)
    _assert_cost_scale(original, transformed, factor)


@settings(max_examples=40, derandomize=True, deadline=None)
@given(problem=problems(), factor=st.integers(2, 7))
def test_demand_scaling_and_split_preserve_declared_objectives(problem, factor: int) -> None:
    costs, weights, sites, threshold = problem
    original = _solutions(costs, weights, sites, threshold)
    scaled = _solutions(costs, weights * factor, sites, threshold)
    split = _solutions(np.repeat(costs, 2, axis=0), np.repeat(weights / 2, 2), sites, threshold)
    for index, (before, after, divided) in enumerate(zip(original, scaled, split, strict=True)):
        assert after.selected_indices == divided.selected_indices == before.selected_indices
        expected = before.objective_value if index == 1 else before.objective_value * factor
        assert after.objective_value == pytest.approx(expected, rel=1e-12, abs=1e-12)
        assert divided.objective_value == pytest.approx(
            before.objective_value, rel=1e-12, abs=1e-12
        )


@settings(max_examples=40, derandomize=True, deadline=None)
@given(problem=problems())
def test_relabelled_candidates_preserve_optimum_even_with_ties(problem) -> None:
    costs, weights, sites, threshold = problem
    column_order = np.arange(costs.shape[1])[::-1]
    original = _solutions(costs, weights, sites, threshold)
    transformed = _solutions(costs[:, column_order], weights, sites, threshold)
    for before, after in zip(original, transformed, strict=True):
        assert after.objective_value == pytest.approx(before.objective_value, rel=1e-12, abs=1e-12)
        mapped_sites = set(column_order[list(after.selected_indices)])
        assert len(mapped_sites) == sites
        assert set(column_order[list(after.assignment_indices)]) <= mapped_sites
        # Tied optima may select different identifiers after relabelling; only value is invariant.


def test_cost_scaling_relation_rejects_an_unscaled_objective() -> None:
    costs = np.array([[1.0, 8.0], [5.0, 2.0]])
    weights = np.array([2, 3])
    original = _solutions(costs, weights, 1, 3)
    scaled = _solutions(costs * 3, weights, 1, 9)
    _assert_cost_scale(original, scaled, 3)
    faulty = (replace(scaled[0], objective_value=original[0].objective_value), *scaled[1:])
    with pytest.raises(AssertionError):
        _assert_cost_scale(original, faulty, 3)
