"""Strict keyed route matrices for aggregate national calculations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import polars as pl


@dataclass(frozen=True)
class KeyedRoutes:
    """An explicitly ordered demand table and complete route matrices."""

    demand: pl.DataFrame
    facility_ids: tuple[str, ...]
    weights: np.ndarray
    values: dict[str, np.ndarray]


def _identifiers(frame: pl.DataFrame, column: str, *, unique: bool) -> None:
    values = frame[column].to_list()
    if not values or any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError(f"{column} must contain non-empty string identifiers")
    if unique and len(set(values)) != len(values):
        raise ValueError(f"Duplicate {column} values")


def keyed_routes(
    demand: pl.DataFrame,
    routes: pl.DataFrame,
    *,
    value_columns: Sequence[str] = ("one_way_minutes",),
) -> KeyedRoutes:
    """Validate full pair membership before creating numeric-index matrices."""
    required_demand = {"demand_cell_id", "expected_courses"}
    required_routes = {"demand_cell_id", "facility_id", *value_columns}
    if not required_demand <= set(demand.columns) or not required_routes <= set(routes.columns):
        raise ValueError("Missing required demand or route columns")
    if not value_columns or len(set(value_columns)) != len(value_columns):
        raise ValueError("Route value columns must be non-empty and distinct")
    _identifiers(demand, "demand_cell_id", unique=True)
    _identifiers(routes, "demand_cell_id", unique=False)
    _identifiers(routes, "facility_id", unique=False)
    ordered_demand = demand.sort("demand_cell_id")
    weights = np.asarray(ordered_demand["expected_courses"].to_numpy(), dtype=float)
    if not np.isfinite(weights).all() or np.any(weights < 0) or weights.sum() <= 0:
        raise ValueError(
            "Expected-course weights must be finite, non-negative and positive in total"
        )
    if set(routes["demand_cell_id"].to_list()) != set(ordered_demand["demand_cell_id"].to_list()):
        raise ValueError("Route origin membership must exactly match demand")
    if routes.select("demand_cell_id", "facility_id").unique().height != routes.height:
        raise ValueError("Duplicate origin-facility route pairs")
    facilities = tuple(sorted(routes["facility_id"].unique().to_list()))
    if routes.height != ordered_demand.height * len(facilities):
        raise ValueError("Route matrix is not a complete origin-facility grid")
    if "route_is_approximation" in routes.columns and (
        routes["route_is_approximation"].null_count() or routes["route_is_approximation"].any()
    ):
        raise ValueError("Approximate or unqualified routes are not accepted")
    ordered = (
        routes.join(
            ordered_demand.select("demand_cell_id").with_row_index("demand_index"),
            on="demand_cell_id",
            validate="m:1",
        )
        .join(
            pl.DataFrame({"facility_id": facilities}).with_row_index("facility_index"),
            on="facility_id",
            validate="m:1",
        )
        .sort("demand_index", "facility_index")
    )
    values = {}
    for name in value_columns:
        array = np.asarray(ordered[name].to_numpy(), dtype=float)
        if not np.isfinite(array).all() or np.any(array < 0):
            raise ValueError(f"{name} must be finite and non-negative")
        values[name] = array.reshape(ordered_demand.height, len(facilities))
    return KeyedRoutes(ordered_demand, facilities, weights, values)
