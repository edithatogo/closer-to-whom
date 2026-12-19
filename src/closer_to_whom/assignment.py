"""Transparent service-assignment rules."""

from __future__ import annotations

import polars as pl

from closer_to_whom.models import Scenario
from closer_to_whom.types import AssignmentRule


def _validate_assignment_inputs(
    demand: pl.DataFrame,
    facilities: pl.DataFrame,
    routes: pl.DataFrame,
) -> None:
    """Check the declared demand, eligible-facility and route key universes."""
    for label, frame, key in (
        ("Demand", demand, "demand_cell_id"),
        ("Facility", facilities, "facility_id"),
    ):
        if key not in frame.columns or "district" not in frame.columns:
            raise ValueError(f"{label} requires {key} and district")
        if frame[key].null_count() or frame[key].n_unique() != frame.height:
            raise ValueError(f"{label} identifiers must be non-null and unique")
    route_keys = ["demand_cell_id", "facility_id"]
    if not {*route_keys, "one_way_minutes"}.issubset(routes.columns):
        raise ValueError("Routes require demand, facility and travel-time columns")
    if any(routes[key].null_count() for key in route_keys):
        raise ValueError("Route references must be non-null")
    if routes.select(route_keys).n_unique() != routes.height:
        raise ValueError("Route origin-facility pairs must be unique")
    if set(routes["demand_cell_id"]) - set(demand["demand_cell_id"]):
        raise ValueError("Routes reference unknown demand cells")
    if set(routes["facility_id"]) - set(facilities["facility_id"]):
        raise ValueError("Routes reference unknown eligible facilities")
    for outcome in ("one_way_minutes", "one_way_km"):
        if outcome in routes.columns:
            values = routes[outcome]
            if values.null_count() or not values.is_finite().all() or (values < 0).any():
                raise ValueError("Route distances and times must be finite and non-negative")


def assign_services(
    demand: pl.DataFrame,
    facilities: pl.DataFrame,
    routes: pl.DataFrame,
    scenario: Scenario,
) -> pl.DataFrame:
    """Assign every aggregate demand cell once, rejecting incomplete or ambiguous references."""
    if routes.is_empty() or facilities.is_empty():
        raise ValueError(f"Scenario {scenario.scenario_id} has no eligible assignments")
    _validate_assignment_inputs(demand, facilities, routes)
    candidates = routes.join(
        facilities.select("facility_id", "district"),
        on="facility_id",
        how="inner",
        validate="m:1",
    ).join(
        demand.select("demand_cell_id", pl.col("district").alias("demand_district")),
        on="demand_cell_id",
        how="inner",
        validate="m:1",
    )
    if candidates.is_empty():
        raise ValueError(f"Scenario {scenario.scenario_id} has no eligible assignments")
    if candidates["demand_cell_id"].n_unique() != demand.height:
        raise ValueError("Every demand cell requires at least one eligible assignment")

    if scenario.assignment_rule is AssignmentRule.CENTRAL_ONLY:
        selected = candidates.filter(pl.col("facility_id") == scenario.central_facility_id)
        if selected.select(pl.col("demand_cell_id").n_unique()).item() != demand.height:
            raise ValueError("Central facility is unavailable for one or more demand cells")
        return selected.sort("demand_cell_id")

    if scenario.assignment_rule is AssignmentRule.DOMICILE_DISTRICT:
        candidates = candidates.with_columns(
            (pl.col("district") != pl.col("demand_district"))
            .cast(pl.Int8)
            .alias("outside_district")
        )
        return (
            candidates.sort(
                ["demand_cell_id", "outside_district", "one_way_minutes", "facility_id"]
            )
            .group_by("demand_cell_id", maintain_order=True)
            .first()
            .drop("outside_district")
        )

    # The uncapacitated potential-access implementation is the declared fallback for both nearest
    # and optimisation scenarios. The optimisation module separately proposes candidate networks.
    return (
        candidates.sort(["demand_cell_id", "one_way_minutes", "facility_id"])
        .group_by("demand_cell_id", maintain_order=True)
        .first()
    )
