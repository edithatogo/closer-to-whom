import importlib.util
import shutil
from pathlib import Path

import pytest


def _module():
    path = Path(__file__).parents[2] / "scripts/check_national_scientific_outputs.py"
    spec = importlib.util.spec_from_file_location("check_national_scientific_outputs", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_national_reports_form_a_claim_bounded_scientific_set() -> None:
    receipt = _module().validate()
    assert receipt["status"] == "passed"
    assert (
        receipt["validation_scope"] == "historical_report_compatibility_with_explicit_method_gaps"
    )
    assert receipt["historical_recognition_qualifies_current_methods"] is False
    assert all(status.startswith("historical_") for status in receipt["method_contracts"].values())
    assert receipt["configuration_count"] == 5
    assert "spatial_structural" in receipt["uncertainty_types"]
    assert len(receipt["report_sha256"]) == 9
    assert "distributional-equity" in receipt["report_names"]
    assert "capacity-cost-perspective" in receipt["report_names"]
    assert "resilience-sensitivity" in receipt["report_names"]
    assert "optimisation-comparison" in receipt["report_names"]

    report = _module().REPORT_DIR.joinpath("optimisation-comparison.json")
    import json

    optimisation = json.loads(report.read_text(encoding="utf-8"))
    assert optimisation["robust_analysis"]["optimality"] == "exact_within_declared_scope"
    assert optimisation["multiobjective_frontier"]["frontier"]
    assert all(row["solver_status"] == "optimal" for row in optimisation["rows"])
    assert all(row["optimality_gap"] == 0.0 for row in optimisation["rows"])

    scenario_report = json.loads(
        (_module().REPORT_DIR / "treatment-delivery-scenarios.json").read_text(encoding="utf-8")
    )
    assert all(row["formulation_evidence_source_ids"] for row in scenario_report["scenarios"])

    capacity = json.loads(
        (_module().REPORT_DIR / "capacity-cost-perspective.json").read_text(encoding="utf-8")
    )
    transport = capacity["cost_ledgers"]["patient_other_transport"]
    assert transport["status"] == "not_estimated"
    assert transport["source_context"]["source_ids"] == ["candidate.healthnz-nta"]
    assert "uptake" in transport["source_context"]["boundary"]


def test_explicit_report_directory_preserves_historical_default_behavior(tmp_path, monkeypatch):
    checker = _module()
    expected = checker.validate()
    report_dir = tmp_path / "retained-reports"
    shutil.copytree(checker.REPORT_DIR, report_dir)
    monkeypatch.setattr(checker, "REPORT_DIR", tmp_path / "unavailable-default")
    assert checker.validate(report_dir=report_dir, source_root=checker.ROOT) == expected


def test_explicit_verification_cannot_accept_historical_method_contracts():
    checker = _module()
    with pytest.raises(ValueError, match="schema"):
        checker.validate(
            report_dir=checker.REPORT_DIR, source_root=checker.ROOT, allow_historical=False
        )
