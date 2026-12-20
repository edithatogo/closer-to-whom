"""Project captured product constraints without inventing full-course resource needs."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import yaml

TREATMENT_REGISTER_SCHEMA_VERSION = "1.1.0"
FROZEN_PRODUCT_EVIDENCE_SHA256 = "129aed618dd626d3c0cdcdc915d93760a22456e5a03ad45fb30149d017f57405"
HISTORICAL_TREATMENT_REGISTER_CONTENT_SHA256 = (
    "47d622e86e4277e2fd54814e3bd9cdb1787fc976262efb77c1f5bb07d142c276"
)
PRODUCT_CONSTRAINT_SCOPE = "captured_product_constraints_not_full_course_or_setting_resource_times"
FORMULATION_PATHWAYS = {
    "trastuzumab_iv": "early_trastuzumab_iv",
    "trastuzumab_sc": "early_trastuzumab_sc",
    "phesgo_sc": "metastatic_phesgo",
}
UNESTIMATED_COURSE_FIELDS = (
    "expected_administrations",
    "course_on_site_minutes",
    "setting_on_site_minutes",
    "patient_travel_minutes",
    "provider_travel_minutes",
)


def _project_product(pathway: Mapping[str, Any], formulation: str) -> dict[str, Any]:
    """Copy the captured constraints, preserving phase conditionality and missing times."""
    schedule = copy.deepcopy(pathway["schedule"])
    administration_fields = sorted(name for name in schedule if "administration_minutes" in name)
    observation_fields = sorted(name for name in schedule if "observation_minutes" in name)
    funding = {
        key: value.isoformat() if isinstance(value, date) else copy.deepcopy(value)
        for key, value in pathway["funding"].items()
    }
    return {
        "pathway_id": pathway["pathway_id"],
        "formulation": formulation,
        "evidence_state": pathway["evidence_state"],
        "source_ids": list(pathway["source_ids"]),
        "indication": pathway["indication"],
        "route": pathway["route"],
        "schedule_constraints": schedule,
        "per_administration_time_fields": administration_fields,
        "per_administration_observation_fields": observation_fields,
        "observation_time_status": (
            "captured_product_constraint" if observation_fields else "not_captured_in_frozen_record"
        ),
        "captured_funding_constraints": funding,
        "setting_constraints": copy.deepcopy(pathway["setting_constraints"]),
        "full_course_resource_status": "not_estimated",
        "full_course_resource_requirements": dict.fromkeys(UNESTIMATED_COURSE_FIELDS),
        "scope": PRODUCT_CONSTRAINT_SCOPE,
    }


def load_source_product_constraints(evidence_path: Path) -> dict[str, dict[str, Any]]:
    """Project only the existing immutable clinical evidence capture.

    A changed capture requires explicit reconciliation and a new supported fingerprint;
    an arbitrary source path cannot silently promote new numerical product constraints.
    """
    raw = evidence_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FROZEN_PRODUCT_EVIDENCE_SHA256:
        raise ValueError("Clinical product evidence differs from the frozen source fingerprint")
    evidence = yaml.safe_load(raw)
    pathways = {pathway["pathway_id"]: pathway for pathway in evidence["pathways"]}
    return {
        pathway_id: _project_product(pathways[pathway_id], formulation)
        for formulation, pathway_id in FORMULATION_PATHWAYS.items()
    }


def _validate_scenario_product_references(
    scenarios: Any, constraints: Mapping[str, Mapping[str, Any]]
) -> None:
    """Keep product evidence, synthetic profiles, and unknown clinical applicability separate."""
    if not isinstance(scenarios, list) or not scenarios:
        raise ValueError("Treatment register requires scenario definitions")
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            raise TypeError("Each treatment scenario must be an object")
        formulations = scenario.get("allowed_formulations")
        if (
            not isinstance(formulations, list)
            or not formulations
            or any(formulation not in FORMULATION_PATHWAYS for formulation in formulations)
        ):
            raise ValueError("Every scenario formulation needs captured product constraints")
        expected_ids = [FORMULATION_PATHWAYS[formulation] for formulation in formulations]
        if scenario.get("source_product_constraint_ids") != expected_ids:
            raise ValueError("Scenario product references do not match its allowed formulations")
        sources = sorted(
            {
                source_id
                for pathway_id in expected_ids
                for source_id in constraints[pathway_id]["source_ids"]
            }
        )
        if scenario.get("formulation_evidence_source_ids") != sources:
            raise ValueError("Scenario product evidence source IDs do not reconcile")
        if scenario.get("capability_state") != "unknown" or any(
            scenario.get(field) != "not_estimated"
            for field in (
                "clinical_eligibility_state",
                "patient_travel_status",
                "provider_travel_status",
            )
        ):
            raise ValueError(
                "Product constraints cannot establish capability, eligibility, or travel"
            )
        profiles = scenario.get("resource_profiles")
        if not isinstance(profiles, list) or any(
            not isinstance(profile, dict)
            or profile.get("profile_status") != "synthetic_clinical_fixture_only"
            or profile.get("pathway_id") in constraints
            for profile in profiles
        ):
            raise ValueError(
                "Course resource profiles must remain explicitly synthetic and separate"
            )


def validate_product_constraint_register(
    report: Mapping[str, Any], evidence_path: Path, *, allow_historical: bool = False
) -> str:
    """Validate captured numerical constraints and reject promotion of unknown course resources."""
    if report.get("schema_version") == "1.0.0" and allow_historical:
        digest = hashlib.sha256(
            json.dumps(
                dict(report), sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode()
        ).hexdigest()
        if digest == HISTORICAL_TREATMENT_REGISTER_CONTENT_SHA256:
            return "historical_v1_source_links_without_product_constraint_projection"
        raise ValueError("Unrecognised historical treatment register; current schema is required")
    if report.get("schema_version") != TREATMENT_REGISTER_SCHEMA_VERSION:
        raise ValueError("Treatment register requires schema version 1.1.0")
    expected = load_source_product_constraints(evidence_path)
    if json.dumps(
        report.get("source_product_constraints"), sort_keys=True, allow_nan=False
    ) != json.dumps(expected, sort_keys=True, allow_nan=False):
        raise ValueError(
            "Product constraints or unestimated full-course values differ from frozen evidence"
        )
    source_inputs = report.get("source_inputs")
    if (
        not isinstance(source_inputs, dict)
        or source_inputs.get("clinical_product_evidence_sha256") != FROZEN_PRODUCT_EVIDENCE_SHA256
        or not isinstance(source_inputs.get("scenario_catalogue_sha256"), str)
        or len(source_inputs["scenario_catalogue_sha256"]) != 64
        or not isinstance(source_inputs.get("assumptions_sha256"), str)
        or len(source_inputs["assumptions_sha256"]) != 64
    ):
        raise ValueError("Treatment register must retain source and assumption fingerprints")
    if (
        report.get("product_constraint_scope") != PRODUCT_CONSTRAINT_SCOPE
        or report.get("synthetic_resource_profile_source_id") != "synthetic.clinical-fixture"
        or "Synthetic pathway profiles only" not in str(report.get("resource_profile_scope", ""))
    ):
        raise ValueError(
            "Treatment register must distinguish product constraints from synthetic profiles"
        )
    _validate_scenario_product_references(report.get("scenarios"), expected)
    if report.get("scenario_count") != len(report["scenarios"]):
        raise ValueError("Treatment scenario count does not reconcile")
    return "current_v1_1_source_product_constraints_not_course_estimates"
