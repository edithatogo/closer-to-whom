#!/usr/bin/env python3
"""Package aggregate workload and source-backed travel-resource perspectives."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any

from closer_to_whom.cost_ledgers import (
    ACCOUNTING_RULES,
    CAPACITY_COST_SCHEMA_VERSION,
    JOURNEY_SCOPE,
    LEDGER_ACCOUNTING_TYPES,
    load_captured_cost_evidence,
    partial_national_cost_perspectives,
    validate_capacity_cost_accounting,
)
from closer_to_whom.pathways import default_synthetic_pathways, pathway_summary

ROOT = Path(__file__).resolve().parents[1]


def _load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TypeError(f"Expected JSON object: {path}")
    return value


def _parameter(
    costs: dict[str, Any], parameter_id: str, expected: dict[str, Any]
) -> dict[str, Any]:
    matches = [item for item in costs["parameters"] if item["id"] == parameter_id]
    if len(matches) != 1:
        raise ValueError(f"Cost input requires exactly one {parameter_id} parameter")
    parameter = matches[0]
    if parameter != expected or json.dumps(
        parameter, sort_keys=True, allow_nan=False
    ) != json.dumps(expected, sort_keys=True, allow_nan=False):
        raise ValueError(f"Cost parameter {parameter_id} differs from captured source evidence")
    return parameter


def build_report(scenario_path: Path, demand_path: Path, costs_path: Path) -> dict[str, Any]:
    scenario = _load(scenario_path)
    demand = _load(demand_path)
    costs = _load(costs_path)
    captured_parameters, reimbursement_source_context = load_captured_cost_evidence(
        source_root=ROOT
    )
    vehicle_parameter = _parameter(costs, "K01", captured_parameters["K01"])
    reimbursement_parameters = [
        _parameter(costs, parameter_id, captured_parameters[parameter_id])
        for parameter_id in ("K02", "K04", "K05")
    ]
    total_courses = float(demand["materialized_expected_courses"])
    if not math.isfinite(total_courses) or total_courses < 0:
        raise ValueError("Expected courses must be finite and non-negative")
    capacity_assumptions = {
        "working_days_per_year": 240.0,
        "productive_hours_per_fte_year": 1500.0,
        "active_nursing_fraction_of_on_site_time": 0.45,
        "chair_utilisation_target": 0.80,
        "peak_to_mean_factor": 1.25,
    }
    treatment_envelopes = []
    for pathway in default_synthetic_pathways():
        profile = pathway_summary(pathway)
        annual_administrations = total_courses * float(profile["expected_administrations"])
        annual_patient_visits = annual_administrations
        annual_on_site_minutes = total_courses * float(profile["course_on_site_minutes"])
        annual_chair_hours = annual_on_site_minutes / 60.0
        annual_nursing_hours = (
            annual_chair_hours * capacity_assumptions["active_nursing_fraction_of_on_site_time"]
        )
        mean_visits_per_day = annual_patient_visits / capacity_assumptions["working_days_per_year"]
        treatment_envelopes.append(
            {
                "pathway_id": profile["pathway_id"],
                "formulation": profile["formulation"],
                "annual_expected_courses": total_courses,
                "annual_administrations": annual_administrations,
                "annual_patient_visits": annual_patient_visits,
                "annual_on_site_minutes": annual_on_site_minutes,
                "annual_chair_hours": annual_chair_hours,
                "annual_active_nursing_hours": annual_nursing_hours,
                "implied_chair_fte_equivalent": annual_chair_hours
                / (
                    capacity_assumptions["productive_hours_per_fte_year"]
                    * capacity_assumptions["chair_utilisation_target"]
                ),
                "implied_nursing_fte": annual_nursing_hours
                / capacity_assumptions["productive_hours_per_fte_year"],
                "peak_equivalent_visits_per_day": mean_visits_per_day
                * capacity_assumptions["peak_to_mean_factor"],
                "profile_status": "synthetic_clinical_fixture_envelope_only",
            }
        )
    configurations = []
    for row in scenario["configurations"]:
        distance = row["expected_annual_round_trip_km"]
        vehicle_cost = row["vehicle_resource_cost_nzd"]
        if (
            isinstance(distance, bool)
            or not isinstance(distance, (int, float))
            or not math.isfinite(distance)
            or distance < 0
            or isinstance(vehicle_cost, bool)
            or not isinstance(vehicle_cost, (int, float))
            or not math.isfinite(vehicle_cost)
            or vehicle_cost < 0
            or not math.isclose(
                vehicle_cost, distance * vehicle_parameter["value"], rel_tol=1e-12, abs_tol=1e-9
            )
        ):
            raise ValueError("Vehicle resource scenario must reconcile to distance times K01")
        site_count = row["candidate_site_count"]
        if isinstance(site_count, bool) or not isinstance(site_count, int) or site_count <= 0:
            raise ValueError("Candidate site count must be a positive integer")
        configurations.append(
            {
                "configuration_id": row["configuration_id"],
                "candidate_site_count": row["candidate_site_count"],
                "expected_annual_courses": total_courses,
                "expected_courses_per_candidate_site": total_courses / row["candidate_site_count"],
                "expected_annual_round_trip_km": row["expected_annual_round_trip_km"],
                "vehicle_resource_cost_nzd": row["vehicle_resource_cost_nzd"],
                "cost_perspectives": {
                    name: summary.model_dump(mode="json")
                    for name, summary in partial_national_cost_perspectives(vehicle_cost).items()
                },
            }
        )
    cost_ledgers = {
        "patient_direct": {
            "status": "not_estimated",
            "components": [
                "patient_vehicle_out_of_pocket_cost",
                "patient_treatment_fees",
                "patient_accommodation_cost",
            ],
            "reason": "Resource-cost proxies do not establish patient expenditure; direct charges and accommodation use are unknown.",
        },
        "whanau_time": {
            "status": "not_estimated",
            "components": ["whanau_travel_time", "caregiving_time"],
            "reason": "No source-backed national time valuation has been selected.",
        },
        "provider": {
            "status": "not_estimated",
            "components": [
                "provider_travel_vehicle_resource_cost",
                "provider_staff_time_resource_cost",
            ],
            "reason": "Provider capability, staffing, and travel are unknown.",
        },
        "facility": {
            "status": "not_estimated",
            "components": ["facility_overhead_resource_cost", "treatment_drug_resource_cost"],
            "reason": "Observed capacity, national treatment mix, and facility resource costs are unknown.",
        },
        "patient_vehicle_resource": {
            "status": "source_backed_scenario",
            "components": ["private_vehicle_distance_resource_cost"],
            "basis": costs_path.as_posix(),
            "configuration_value_field": "vehicle_resource_cost_nzd",
            "parameter_ids": ["K01"],
            "source_ids": vehicle_parameter["source_ids"],
            "reason": "Available scenario subtotal only; no observed mode share, patient expenditure, or full-course visit count is inferred.",
        },
        "patient_other_transport": {
            "status": "not_estimated",
            "components": ["public_transport_fares", "parking"],
            "reason": "No national mode split or fare/parking receipt is available.",
            "source_context": {
                "source_ids": ["candidate.healthnz-nta"],
                "scope": "official National Travel Assistance reimbursement and eligibility metadata",
                "boundary": (
                    "This source does not provide observed national uptake, mode split, fares, "
                    "parking costs, or patient-level eligibility; no transport cost is calculated."
                ),
            },
        },
        "reimbursement": {
            "status": "not_estimated",
            "components": [
                "nta_mileage_transfer",
                "nta_accommodation_transfer",
                "nta_public_transport_transfer",
            ],
            "parameter_ids": ["K02", "K04", "K05"],
            "source_ids": ["candidate.healthnz-nta"],
            "rate_parameters": reimbursement_parameters,
            "eligibility_status": "unknown",
            "uptake_status": "unknown",
            "payer_outflow_sign": 1,
            "recipient_credit_sign": -1,
            "reason": "Captured rates and caps do not establish eligibility, uptake, reimbursable journeys, accommodation nights, or national payment amounts.",
            "source_context": reimbursement_source_context,
        },
    }
    for ledger_id, ledger in cost_ledgers.items():
        ledger.update(
            {
                "ledger_id": ledger_id,
                "accounting_type": LEDGER_ACCOUNTING_TYPES[ledger_id],
                "completeness": "incomplete",
                "total_nzd": None,
            }
        )
    report = {
        "schema_version": CAPACITY_COST_SCHEMA_VERSION,
        "status": "materialized_implied_workload_and_partial_travel_resource_perspective",
        "analysis_population": "aggregate_expected_course_cells",
        "configurations": configurations,
        "treatment_pathway_envelopes": treatment_envelopes,
        "capacity_assumptions": capacity_assumptions,
        "cost_ledgers": cost_ledgers,
        "cost_accounting": dict(ACCOUNTING_RULES),
        "journey_scope": JOURNEY_SCOPE,
        "capacity_status": "not_estimable_observed_capacity_and_staffing_unknown",
        "unpriced_cost_components": [
            "treatment_drug_and_administration_cost",
            "facility_overhead",
            "provider_travel",
            "public_transport_fares",
            "parking",
            "patient_time",
            "whanau_travel_time",
            "caregiving_time",
            "accommodation",
            "patient_out_of_pocket_cost",
            "whanau_out_of_pocket_cost",
            "commissioned_transport",
        ],
        "cost_scope": "private_vehicle_resource_cost_scenario_only",
        "source_inputs": {
            "scenario_summary": scenario_path.as_posix(),
            "national_demand_cells": demand_path.as_posix(),
            "travel_cost_parameters": costs_path.as_posix(),
            "scenario_summary_sha256": hashlib.sha256(scenario_path.read_bytes()).hexdigest(),
            "national_demand_cells_sha256": hashlib.sha256(demand_path.read_bytes()).hexdigest(),
            "travel_cost_parameters_sha256": hashlib.sha256(costs_path.read_bytes()).hexdigest(),
            "cost_assumptions_sha256": costs["assumptions_sha256"],
            "pathway_source_id": "synthetic.clinical-fixture",
            "patient_other_transport_context_source_ids": ["candidate.healthnz-nta"],
            "reimbursement_context_source_ids": ["candidate.healthnz-nta"],
            "reimbursement_source_receipt_sha256": reimbursement_source_context["receipt_sha256"],
        },
        "claim_boundary": (
            "Expected courses are aggregate model cells, not patients or observed workload. "
            "Per-site values are arithmetic workload envelopes, not staffing requirements or capacity. "
            "Vehicle costs are a source-backed private-vehicle resource scenario; omitted cost components "
            "remain unpriced and no operational or policy recommendation is made."
            " Vehicle distance and cost represent one return journey per expected course, not "
            "a full treatment course or observed mode choice. All five cost perspectives remain "
            "incomplete with null totals. Reimbursement is a transfer, not an additional resource "
            "cost; ledger views and alternative configurations must not be added together."
            " Treatment pathway envelopes use synthetic clinical fixtures and are not estimates of "
            "actual treatment mix, staffing, capacity, or service workload."
        ),
        "observed_capacity": "unknown",
        "operational_recommendation": False,
        "generated_at": "derived_from_frozen_national_inputs",
    }
    validate_capacity_cost_accounting(report, source_root=ROOT)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenario", type=Path, default=ROOT / "reports/national-analysis/scenario_summary.json"
    )
    parser.add_argument("--demand", type=Path, default=ROOT / "reports/national-demand-cells.json")
    parser.add_argument("--costs", type=Path, default=ROOT / "reports/travel-cost-parameters.json")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "reports/national-analysis/capacity-cost-perspective.json",
    )
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(build_report(args.scenario, args.demand, args.costs), indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    print(args.output)


if __name__ == "__main__":
    main()
