#!/usr/bin/env python3
"""Materialize evidence-bounded treatment and delivery-setting scenario definitions."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from closer_to_whom.pathways import default_synthetic_pathways, pathway_summary
from closer_to_whom.product_constraints import (
    FORMULATION_PATHWAYS,
    PRODUCT_CONSTRAINT_SCOPE,
    TREATMENT_REGISTER_SCHEMA_VERSION,
    load_source_product_constraints,
    validate_product_constraint_register,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CLINICAL_EVIDENCE = ROOT / "data/public/clinical-pathway-evidence.yaml"
DEFAULT_ASSUMPTIONS = ROOT / "assumptions/assumptions.yaml"


def _resource_profiles() -> dict[str, dict[str, Any]]:
    profiles = {}
    for pathway in default_synthetic_pathways():
        summary = pathway_summary(pathway)
        profiles[str(summary["formulation"])] = {
            "pathway_id": summary["pathway_id"],
            "expected_administrations": summary["expected_administrations"],
            "course_on_site_minutes": summary["course_on_site_minutes"],
            "hospital_required_visits": summary["hospital_required_visits"],
            "home_eligible_visits": summary["home_eligible_visits"],
            "profile_status": "synthetic_clinical_fixture_only",
        }
    return profiles


def materialize(
    catalogue: Path,
    output: Path,
    *,
    clinical_evidence: Path = DEFAULT_CLINICAL_EVIDENCE,
    assumptions: Path = DEFAULT_ASSUMPTIONS,
) -> None:
    payload = yaml.safe_load(catalogue.read_text(encoding="utf-8"))
    product_constraints = load_source_product_constraints(clinical_evidence)
    resource_profiles = _resource_profiles()
    scenarios: list[dict[str, Any]] = []
    for source in payload.get("scenarios", []):
        if any(
            formulation not in FORMULATION_PATHWAYS
            for formulation in source["allowed_formulations"]
        ):
            raise ValueError("Every scenario formulation requires captured product constraints")
        product_ids = [
            FORMULATION_PATHWAYS[formulation] for formulation in source["allowed_formulations"]
        ]
        kind = str(source["kind"])
        if kind == "current_documented":
            status = "definition_only_current_documented_evidence"
        elif kind in {"commissioning_counterfactual", "infrastructure_exploratory"}:
            status = "definition_only_not_estimated_counterfactual"
        else:
            status = "definition_only_evidence_pending"
        scenarios.append(
            {
                "scenario_id": source["scenario_id"],
                "name": source["name"],
                "kind": kind,
                "status": status,
                "allowed_delivery_modes": source["allowed_delivery_modes"],
                "allowed_formulations": source["allowed_formulations"],
                "source_product_constraint_ids": product_ids,
                "formulation_evidence_source_ids": sorted(
                    {
                        source_id
                        for pathway_id in product_ids
                        for source_id in product_constraints[pathway_id]["source_ids"]
                    }
                ),
                "evidence_grade_threshold": source["evidence_grade_threshold"],
                "candidate_site_count": source["candidate_site_count"],
                "capacity_envelope": source["capacity_envelope"],
                "capability_state": "unknown",
                "clinical_eligibility_state": "not_estimated",
                "resource_profiles": [
                    resource_profiles[formulation]
                    for formulation in source["allowed_formulations"]
                    if formulation in resource_profiles
                ],
                "patient_travel_status": "not_estimated",
                "provider_travel_status": "not_estimated",
            }
        )
    result = {
        "schema_version": TREATMENT_REGISTER_SCHEMA_VERSION,
        "generated_at": "derived_from_scenario_catalogue",
        "status": "materialized_evidence_bounded_scenario_register",
        "scenario_count": len(scenarios),
        "scenarios": scenarios,
        "source_product_constraints": product_constraints,
        "product_constraint_scope": PRODUCT_CONSTRAINT_SCOPE,
        "synthetic_resource_profile_source_id": "synthetic.clinical-fixture",
        "source_inputs": {
            "scenario_catalogue": catalogue.as_posix(),
            "scenario_catalogue_sha256": hashlib.sha256(catalogue.read_bytes()).hexdigest(),
            "clinical_product_evidence": clinical_evidence.as_posix(),
            "clinical_product_evidence_sha256": hashlib.sha256(
                clinical_evidence.read_bytes()
            ).hexdigest(),
            "assumptions_sha256": hashlib.sha256(assumptions.read_bytes()).hexdigest(),
        },
        "resource_profile_scope": "Synthetic pathway profiles only; formulation evidence links constrain interpretation but no national treatment mix or capability is inferred.",
        "claim_boundary": (
            "Scenario definitions are aggregate policy-model inputs. They do not establish funding, "
            "clinical eligibility, service capability, observed capacity, or operational feasibility."
            " Captured administration and observation constraints remain separate from synthetic "
            "course profiles. They do not supply a national treatment mix, complete-course "
            "administration counts, setting-specific on-site time, or patient/provider travel."
        ),
    }
    validate_product_constraint_register(result, clinical_evidence)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue", type=Path, default=Path("scenarios/scenario-catalogue.yaml"))
    parser.add_argument("--clinical-evidence", type=Path, default=DEFAULT_CLINICAL_EVIDENCE)
    parser.add_argument("--assumptions", type=Path, default=DEFAULT_ASSUMPTIONS)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("reports/national-analysis/treatment-delivery-scenarios.json"),
    )
    args = parser.parse_args()
    materialize(
        args.catalogue,
        args.output,
        clinical_evidence=args.clinical_evidence,
        assumptions=args.assumptions,
    )
    print(args.output)


if __name__ == "__main__":
    main()
