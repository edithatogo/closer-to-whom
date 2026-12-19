import importlib.util
import json
from pathlib import Path

import pytest
import yaml

from closer_to_whom.product_constraints import (
    FROZEN_PRODUCT_EVIDENCE_SHA256,
    validate_product_constraint_register,
)

ROOT = Path(__file__).parents[2]
EVIDENCE = ROOT / "data/public/clinical-pathway-evidence.yaml"


def _module():
    path = Path(__file__).parents[2] / "scripts/materialize_treatment_delivery_scenarios.py"
    spec = importlib.util.spec_from_file_location("materialize_treatment_delivery_scenarios", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_scenario_register_preserves_unknown_capability(tmp_path: Path) -> None:
    output = tmp_path / "scenarios.json"
    _module().materialize(Path("scenarios/scenario-catalogue.yaml"), output)
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["status"] == "materialized_evidence_bounded_scenario_register"
    assert payload["scenario_count"] == 11
    assert {row["capability_state"] for row in payload["scenarios"]} == {"unknown"}
    assert {row["clinical_eligibility_state"] for row in payload["scenarios"]} == {"not_estimated"}
    assert all("resource_profiles" in row for row in payload["scenarios"])
    assert {row["patient_travel_status"] for row in payload["scenarios"]} == {"not_estimated"}
    assert any(payload_row["resource_profiles"] for payload_row in payload["scenarios"])


def test_captured_per_administration_constraints_are_separate_from_synthetic_courses(
    tmp_path: Path,
) -> None:
    output = tmp_path / "scenarios.json"
    _module().materialize(ROOT / "scenarios/scenario-catalogue.yaml", output)
    report = json.loads(output.read_text(encoding="utf-8"))
    assert validate_product_constraint_register(report, EVIDENCE).startswith("current_v1_1")
    assert (
        report["source_inputs"]["clinical_product_evidence_sha256"]
        == FROZEN_PRODUCT_EVIDENCE_SHA256
    )
    products = report["source_product_constraints"]
    assert set(products) == {"early_trastuzumab_iv", "early_trastuzumab_sc", "metastatic_phesgo"}
    iv = products["early_trastuzumab_iv"]
    assert iv["schedule_constraints"]["loading_administration_minutes"] == 90
    assert (
        iv["schedule_constraints"]["subsequent_administration_minutes_if_loading_tolerated"] == 30
    )
    assert iv["per_administration_time_fields"] == [
        "loading_administration_minutes",
        "subsequent_administration_minutes_if_loading_tolerated",
    ]
    assert iv["observation_time_status"] == "not_captured_in_frozen_record"
    sc = products["early_trastuzumab_sc"]
    assert sc["schedule_constraints"]["administration_minutes_range"] == [2, 5]
    assert sc["observation_time_status"] == "not_captured_in_frozen_record"
    assert sc["captured_funding_constraints"]["status"] == "unknown"
    assert (
        sc["captured_funding_constraints"]["interpretation"]
        == "negative_search_observation_not_proof_of_unfunded_status"
    )
    phesgo = products["metastatic_phesgo"]
    assert phesgo["schedule_constraints"]["loading_administration_minutes"] == 8
    assert phesgo["schedule_constraints"]["maintenance_administration_minutes"] == 5
    assert phesgo["schedule_constraints"]["loading_observation_minutes"] == 30
    assert phesgo["schedule_constraints"]["maintenance_observation_minutes"] == 15
    assert phesgo["observation_time_status"] == "captured_product_constraint"
    assert phesgo["captured_funding_constraints"]["effective_from"] == "2025-12-01"
    for product in products.values():
        assert product["setting_constraints"]["healthcare_professional"] == "required"
        assert product["setting_constraints"]["home_or_community_evidence"] == "unknown"
        assert product["full_course_resource_status"] == "not_estimated"
        assert set(product["full_course_resource_requirements"]) == {
            "expected_administrations",
            "course_on_site_minutes",
            "setting_on_site_minutes",
            "patient_travel_minutes",
            "provider_travel_minutes",
        }
        assert all(value is None for value in product["full_course_resource_requirements"].values())
    original = output.read_bytes()
    _module().materialize(ROOT / "scenarios/scenario-catalogue.yaml", output)
    assert output.read_bytes() == original


@pytest.mark.parametrize(
    "mutation",
    [
        "changed_minutes",
        "unconditional_iv",
        "missing_product",
        "promoted_full_course",
        "promoted_setting",
        "missing_source_hash",
        "synthetic_promotion",
        "mixed_source_profile",
        "wrong_product_reference",
        "boolean_as_numeric",
        "downgrade",
    ],
)
def test_product_projection_rejects_altered_evidence_and_boundary_promotions(
    tmp_path: Path, mutation: str
) -> None:
    output = tmp_path / "scenarios.json"
    _module().materialize(ROOT / "scenarios/scenario-catalogue.yaml", output)
    report = json.loads(output.read_text(encoding="utf-8"))
    iv = report["source_product_constraints"]["early_trastuzumab_iv"]
    scenario = report["scenarios"][0]
    if mutation == "changed_minutes":
        iv["schedule_constraints"]["loading_administration_minutes"] = 91
    elif mutation == "unconditional_iv":
        iv["schedule_constraints"]["subsequent_administration_minutes"] = iv[
            "schedule_constraints"
        ].pop("subsequent_administration_minutes_if_loading_tolerated")
    elif mutation == "missing_product":
        del report["source_product_constraints"]["early_trastuzumab_sc"]
    elif mutation == "promoted_full_course":
        iv["full_course_resource_requirements"]["expected_administrations"] = 18
    elif mutation == "promoted_setting":
        iv["setting_constraints"]["home_or_community_evidence"] = "established"
    elif mutation == "missing_source_hash":
        del report["source_inputs"]["clinical_product_evidence_sha256"]
    elif mutation == "synthetic_promotion":
        scenario["resource_profiles"][0]["profile_status"] = "source_backed"
    elif mutation == "mixed_source_profile":
        scenario["resource_profiles"][0]["pathway_id"] = "early_trastuzumab_iv"
    elif mutation == "wrong_product_reference":
        scenario["source_product_constraint_ids"] = ["metastatic_phesgo"]
    elif mutation == "boolean_as_numeric":
        report["source_product_constraints"]["early_trastuzumab_sc"]["schedule_constraints"][
            "loading_dose_required"
        ] = 0
    else:
        report["schema_version"] = "1.0.0"
    with pytest.raises(ValueError):
        validate_product_constraint_register(report, EVIDENCE, allow_historical=True)


def test_source_change_fails_before_report_write(tmp_path: Path) -> None:
    evidence = tmp_path / "changed-evidence.yaml"
    evidence.write_text(
        EVIDENCE.read_text(encoding="utf-8").replace(
            "loading_administration_minutes: 90", "loading_administration_minutes: 91"
        ),
        encoding="utf-8",
    )
    output = tmp_path / "scenarios.json"
    output.write_text("preserve previous report\n", encoding="utf-8")
    with pytest.raises(ValueError, match="frozen source fingerprint"):
        _module().materialize(
            ROOT / "scenarios/scenario-catalogue.yaml", output, clinical_evidence=evidence
        )
    assert output.read_text(encoding="utf-8") == "preserve previous report\n"


def test_unknown_formulation_cannot_lose_its_evidence_silently(tmp_path: Path) -> None:
    catalogue = yaml.safe_load(
        (ROOT / "scenarios/scenario-catalogue.yaml").read_text(encoding="utf-8")
    )
    catalogue["scenarios"][0]["allowed_formulations"] = ["unsupported_formulation"]
    source = tmp_path / "catalogue.yaml"
    source.write_text(yaml.safe_dump(catalogue), encoding="utf-8")
    output = tmp_path / "scenarios.json"
    with pytest.raises(ValueError, match="requires captured product"):
        _module().materialize(source, output)
    assert not output.exists()


def test_historical_compatibility_does_not_qualify_new_product_constraint_criterion() -> None:
    report = json.loads(
        (ROOT / "reports/national-analysis/treatment-delivery-scenarios.json").read_text(
            encoding="utf-8"
        )
    )
    assert (
        validate_product_constraint_register(report, EVIDENCE, allow_historical=True)
        == "historical_v1_source_links_without_product_constraint_projection"
    )
    with pytest.raises(ValueError, match="schema version"):
        validate_product_constraint_register(report, EVIDENCE)
    report["scenario_count"] += 1
    with pytest.raises(ValueError, match="Unrecognised historical"):
        validate_product_constraint_register(report, EVIDENCE, allow_historical=True)
