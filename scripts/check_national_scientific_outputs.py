#!/usr/bin/env python3
"""Validate the cross-report scientific contract for national outputs."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from closer_to_whom.cost_ledgers import validate_capacity_cost_accounting
from closer_to_whom.policy_frontier import validate_source_bound_frontier_report
from closer_to_whom.product_constraints import validate_product_constraint_register

ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "reports/national-analysis"
REPORTS = (
    "scenario_summary",
    "optimisation_frontier",
    "uncertainty_analysis",
    "mcda_outputs",
    "voi_outputs",
    "distributional-equity",
    "capacity-cost-perspective",
    "resilience-sensitivity",
    "optimisation-comparison",
)
SCENARIO_REGISTER = "treatment-delivery-scenarios"


def _load(name: str, report_dir: Path) -> dict[str, Any]:
    path = report_dir / f"{name}.json"
    if not path.exists():
        raise ValueError(f"Missing national report: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"National report is not an object: {name}")
    return payload


def validate(
    *,
    report_dir: Path | None = None,
    source_root: Path | None = None,
    allow_historical: bool = True,
) -> dict[str, Any]:
    """Check an explicit report set while preserving historical default-path recognition."""
    report_dir = REPORT_DIR if report_dir is None else report_dir
    source_root = ROOT if source_root is None else source_root
    reports = {name: _load(name, report_dir) for name in REPORTS}
    scenario_register = _load(SCENARIO_REGISTER, report_dir)
    product_contract = validate_product_constraint_register(
        scenario_register,
        source_root / "data/public/clinical-pathway-evidence.yaml",
        allow_historical=allow_historical,
    )
    scenarios = scenario_register.get("scenarios", [])
    if not scenarios or any(
        row.get("capability_state") != "unknown"
        or row.get("clinical_eligibility_state") != "not_estimated"
        or row.get("patient_travel_status") != "not_estimated"
        or row.get("provider_travel_status") != "not_estimated"
        for row in scenarios
    ):
        raise ValueError(
            "Treatment scenario register must preserve unknown/not-estimated boundaries"
        )
    if "Synthetic pathway profiles only" not in str(
        scenario_register.get("resource_profile_scope", "")
    ):
        raise ValueError("Treatment scenario register lacks its synthetic profile boundary")
    for name, payload in reports.items():
        if payload.get("operational_recommendation") is not False:
            raise ValueError(f"{name} crosses the operational recommendation boundary")
        if not payload.get("claim_boundary"):
            raise ValueError(f"{name} lacks a claim boundary")
        if payload.get("analysis_population") != "aggregate_expected_course_cells":
            raise ValueError(f"{name} lacks the aggregate analysis population contract")
    equity = reports["distributional-equity"]
    required_dimensions = {
        "deprivation_quintile",
        "rurality",
        "vehicle_access",
        "ethnicity_total_response",
    }
    if set(equity.get("dimensions", [])) != required_dimensions:
        raise ValueError(
            "Distributional report must cover all four aggregate stratifier dimensions"
        )
    if "unknown" not in {row.get("group") for row in equity.get("rows", [])}:
        raise ValueError("Distributional report must retain explicit unknown groups")
    if "ecological" not in str(equity.get("claim_boundary", "")).lower():
        raise ValueError("Distributional report lacks its ecological claim boundary")
    capacity = reports["capacity-cost-perspective"]
    if capacity.get("capacity_status") != "not_estimable_observed_capacity_and_staffing_unknown":
        raise ValueError("Capacity report must keep observed capacity and staffing unknown")
    capacity_contract = validate_capacity_cost_accounting(
        capacity, allow_historical=allow_historical, source_root=source_root
    )
    envelopes = capacity.get("treatment_pathway_envelopes")
    if not isinstance(envelopes, list) or not envelopes:
        raise ValueError("Capacity report must contain treatment pathway envelopes")
    if any(
        row.get("profile_status") != "synthetic_clinical_fixture_envelope_only"
        for row in envelopes
        if isinstance(row, dict)
    ):
        raise ValueError("Capacity envelopes must declare their synthetic fixture boundary")
    if capacity.get("operational_recommendation") is not False:
        raise ValueError("Capacity report crosses the operational recommendation boundary")
    resilience = reports["resilience-sensitivity"]
    if resilience.get("outage_scenario_type") != "counterfactual_candidate_site_removal":
        raise ValueError("Resilience report must declare its counterfactual scenario type")
    if "hypothetical" not in str(resilience.get("claim_boundary", "")).lower():
        raise ValueError("Resilience report lacks its hypothetical claim boundary")
    optimisation = reports["optimisation-comparison"]
    rows = optimisation.get("rows", [])
    if not rows or not all(row.get("optimal") is True for row in rows):
        raise ValueError("Tractable optimisation comparison must contain exact optimal rows")
    required_solver_fields = {"solver_status", "bound", "optimality_gap", "runtime_seconds"}
    if any(not required_solver_fields <= row.keys() for row in rows):
        raise ValueError("Optimisation rows must expose solver status, bound, gap, and runtime")
    if any(
        row.get("solver_status") != "optimal" or row.get("optimality_gap") != 0.0 for row in rows
    ):
        raise ValueError("Exact optimisation rows must report optimal status and zero gap")
    if "p=1,3,5" not in str(optimisation.get("solver_scope", "")):
        raise ValueError("Optimisation comparison lacks its finite solver scope")
    robust = optimisation.get("robust_analysis")
    if (
        not isinstance(robust, dict)
        or robust.get("status") != "materialized_exact_counterfactual_robust_p_median"
    ):
        raise ValueError("Optimisation comparison lacks exact bounded robust analysis")
    if robust.get("optimality") != "exact_within_declared_scope" or len(robust.get("rows", [])) < 3:
        raise ValueError("Robust analysis lacks finite-scope optimality evidence")
    if any(row.get("observed") is not False for row in robust.get("scenario_definitions", [])[1:]):
        raise ValueError("Robust stress scenarios must be explicitly counterfactual")
    frontier = optimisation.get("multiobjective_frontier")
    if (
        not isinstance(frontier, dict)
        or frontier.get("status") != "materialized_non_dominated_frontier"
    ):
        raise ValueError("Optimisation comparison lacks a multi-objective frontier")
    if frontier.get("candidate_count", 0) < 3 or not frontier.get("frontier"):
        raise ValueError("Multi-objective frontier lacks candidate and non-dominated rows")
    if "not a policy" not in str(frontier.get("claim_boundary", "")).lower():
        raise ValueError("Multi-objective frontier lacks its claim boundary")
    frontier_contract = validate_source_bound_frontier_report(
        optimisation, allow_historical=allow_historical
    )
    summary_ids = {row["configuration_id"] for row in reports["scenario_summary"]["configurations"]}
    frontier_ids = {row["configuration_id"] for row in reports["optimisation_frontier"]["points"]}
    if summary_ids != frontier_ids:
        raise ValueError("Scenario and optimisation configuration IDs differ")
    uncertainty_types = {row["uncertainty_type"] for row in reports["uncertainty_analysis"]["rows"]}
    required_types = {"spatial_structural", "temporal_scenario", "deterministic_cost_scenario"}
    if not required_types <= uncertainty_types:
        raise ValueError(f"Uncertainty types missing: {sorted(required_types - uncertainty_types)}")
    if reports["optimisation_frontier"].get("optimality_claimed") is not False:
        raise ValueError("Frontier must not claim optimality without an exact-solver receipt")
    return {
        "schema_version": "1.0.0",
        "status": "passed",
        "method_contracts": {
            "capacity_cost_accounting": capacity_contract,
            "source_bound_frontier": frontier_contract,
            "treatment_product_constraints": product_contract,
        },
        "historical_recognition_qualifies_current_methods": False,
        "validation_scope": (
            "historical_report_compatibility_with_explicit_method_gaps"
            if any(
                status.startswith("historical_")
                for status in (capacity_contract, frontier_contract, product_contract)
            )
            else "current_method_contracts"
        ),
        "report_names": list(REPORTS),
        "configuration_count": len(summary_ids),
        "uncertainty_types": sorted(uncertainty_types),
        "report_sha256": {
            name: hashlib.sha256((report_dir / f"{name}.json").read_bytes()).hexdigest()
            for name in REPORTS
        },
        "claim_boundary": "Scientific contract validation only; outputs remain aggregate policy simulations, not clinical or operational evidence.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", type=Path)
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--require-current", action="store_true")
    args = parser.parse_args()
    result = validate(
        report_dir=args.report_dir,
        source_root=args.source_root,
        allow_historical=not args.require_current,
    )
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
