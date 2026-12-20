"""Qualify ledger contracts with synthetic configurations and captured rate metadata."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from closer_to_whom.cost_ledgers import validate_capacity_cost_accounting

ROOT = Path(__file__).parents[2]


def _module() -> ModuleType:
    path = ROOT / "scripts/materialize_capacity_cost_perspective.py"
    spec = importlib.util.spec_from_file_location("materialize_capacity_cost_perspective", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def inputs(tmp_path: Path) -> tuple[Path, Path, Path]:
    scenario = tmp_path / "synthetic-scenario.json"
    scenario.write_text(
        json.dumps(
            {
                "configurations": [
                    {
                        "configuration_id": "synthetic_a",
                        "candidate_site_count": 1,
                        "expected_annual_round_trip_km": 100,
                        "vehicle_resource_cost_nzd": 37,
                    },
                    {
                        "configuration_id": "synthetic_b",
                        "candidate_site_count": 2,
                        "expected_annual_round_trip_km": 20,
                        "vehicle_resource_cost_nzd": 7.4,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    demand = tmp_path / "synthetic-demand.json"
    demand.write_text(json.dumps({"materialized_expected_courses": 10}), encoding="utf-8")
    costs = tmp_path / "captured-cost-parameters.json"
    costs.write_bytes((ROOT / "reports/travel-cost-parameters.json").read_bytes())
    return scenario, demand, costs


def test_new_report_has_distinct_transfer_and_incomplete_perspectives(
    inputs: tuple[Path, Path, Path],
) -> None:
    report = _module().build_report(*inputs)
    assert validate_capacity_cost_accounting(report).startswith("current_v1_1")
    assert report["schema_version"] == "1.1.0"
    assert len(report["cost_ledgers"]) == 7
    transfer = report["cost_ledgers"]["reimbursement"]
    assert transfer["accounting_type"] == "transfer"
    assert transfer["total_nzd"] is None
    assert transfer["eligibility_status"] == transfer["uptake_status"] == "unknown"
    assert [item["value"] for item in transfer["rate_parameters"]] == [0.34, 140, 35]
    assert transfer["source_context"]["retrieved_on"] == "2026-07-24"
    assert (
        report["journey_scope"]
        == "one_return_journey_per_expected_course_not_full_treatment_course"
    )
    for configuration, subtotal in zip(report["configurations"], [37, 7.4], strict=True):
        perspectives = configuration["cost_perspectives"]
        assert set(perspectives) == {"patient", "whanau", "payer", "provider", "societal_resource"}
        assert all(summary["status"] == "incomplete" for summary in perspectives.values())
        assert all(summary["total_nzd"] is None for summary in perspectives.values())
        resource = perspectives["societal_resource"]
        assert resource["known_subtotal_nzd"] == subtotal
        assert resource["excluded_component_ids"] == ["reimbursement"]
        assert all(
            perspectives[name]["known_subtotal_nzd"] is None
            for name in ("patient", "whanau", "payer", "provider")
        )
    assert report["observed_capacity"] == "unknown"
    assert report["operational_recommendation"] is False
    assert report == _module().build_report(*inputs)


@pytest.mark.parametrize(
    "mutation",
    [
        "missing_reimbursement",
        "reclassified_transfer",
        "invented_eligibility",
        "ledger_total",
        "missing_total",
        "patient_total",
        "resource_total",
        "drop_missing_component",
        "remove_perspective",
        "double_count",
        "duplicate_configuration",
        "downgrade",
        "missing_rate_evidence",
        "wrong_rate_unit",
        "missing_source_binding",
        "integer_accounting_rule",
    ],
)
def test_new_contract_rejects_incomplete_or_malformed_accounting(
    inputs: tuple[Path, Path, Path], mutation: str
) -> None:
    report = _module().build_report(*inputs)
    transfer = report["cost_ledgers"]["reimbursement"]
    perspectives = report["configurations"][0]["cost_perspectives"]
    if mutation == "missing_reimbursement":
        del report["cost_ledgers"]["reimbursement"]
    elif mutation == "reclassified_transfer":
        transfer["accounting_type"] = "resource_cost"
    elif mutation == "invented_eligibility":
        transfer["eligibility_status"] = "all_expected_courses"
    elif mutation == "ledger_total":
        transfer["total_nzd"] = 0
    elif mutation == "missing_total":
        del transfer["total_nzd"]
    elif mutation == "patient_total":
        perspectives["patient"]["total_nzd"] = 37
    elif mutation == "resource_total":
        perspectives["societal_resource"]["total_nzd"] = 37
    elif mutation == "drop_missing_component":
        resource = perspectives["societal_resource"]
        resource["components"] = resource["components"][:1]
        resource["status"] = "complete"
        resource["total_nzd"] = 37
        resource["missing_component_ids"] = []
        resource["excluded_component_ids"] = []
    elif mutation == "remove_perspective":
        del perspectives["payer"]
    elif mutation == "double_count":
        perspectives["societal_resource"]["components"].append(
            copy.deepcopy(perspectives["societal_resource"]["components"][0])
        )
    elif mutation == "duplicate_configuration":
        report["configurations"][1]["configuration_id"] = report["configurations"][0][
            "configuration_id"
        ]
    elif mutation == "missing_rate_evidence":
        del transfer["rate_parameters"]
    elif mutation == "wrong_rate_unit":
        transfer["rate_parameters"][0]["unit"] = "NZD_per_night"
    elif mutation == "missing_source_binding":
        del report["source_inputs"]["reimbursement_source_receipt_sha256"]
    elif mutation == "integer_accounting_rule":
        report["cost_accounting"]["ledger_views_are_additive"] = 0
    else:
        report["schema_version"] = "1.0.0"
    with pytest.raises(ValueError):
        validate_capacity_cost_accounting(report, allow_historical=True)


def test_only_exact_historical_report_has_compatibility_status() -> None:
    historical = json.loads(
        (ROOT / "reports/national-analysis/capacity-cost-perspective.json").read_text(
            encoding="utf-8"
        )
    )
    assert (
        validate_capacity_cost_accounting(historical, allow_historical=True)
        == "historical_v1_without_distinct_reimbursement"
    )
    with pytest.raises(ValueError, match="schema version"):
        validate_capacity_cost_accounting(historical)
    historical["cost_ledgers"]["patient_direct"]["status"] = "complete"
    with pytest.raises(ValueError, match="Unrecognised historical"):
        validate_capacity_cost_accounting(historical, allow_historical=True)


@pytest.mark.parametrize(
    "mutation",
    [
        "different_rate",
        "missing_parameter",
        "duplicate_parameter",
        "wrong_unit",
        "wrong_source",
        "nan_rate",
    ],
)
def test_reimbursement_metadata_must_reconcile_to_captured_evidence(
    inputs: tuple[Path, Path, Path], mutation: str
) -> None:
    costs = json.loads(inputs[2].read_text(encoding="utf-8"))
    parameter = next(item for item in costs["parameters"] if item["id"] == "K02")
    if mutation == "different_rate":
        parameter["value"] = 0.99
    elif mutation == "missing_parameter":
        costs["parameters"].remove(parameter)
    elif mutation == "duplicate_parameter":
        costs["parameters"].append(parameter)
    elif mutation == "wrong_unit":
        parameter["unit"] = "NZD_per_night"
    elif mutation == "wrong_source":
        parameter["source_ids"] = ["synthetic.parameter-fixture"]
    else:
        parameter["value"] = float("nan")
    inputs[2].write_text(json.dumps(costs), encoding="utf-8")
    with pytest.raises(ValueError, match="parameter"):
        _module().build_report(*inputs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("vehicle_resource_cost_nzd", 38),
        ("vehicle_resource_cost_nzd", float("nan")),
        ("expected_annual_round_trip_km", -1),
        ("candidate_site_count", 0),
    ],
)
def test_resource_subtotal_must_reconcile_to_source_rate_and_distance(
    inputs: tuple[Path, Path, Path], field: str, value: Any
) -> None:
    scenario = json.loads(inputs[0].read_text(encoding="utf-8"))
    scenario["configurations"][0][field] = value
    inputs[0].write_text(json.dumps(scenario), encoding="utf-8")
    with pytest.raises(ValueError):
        _module().build_report(*inputs)


@pytest.mark.parametrize(
    "path,value",
    [
        (("patient_vehicle_resource", "source_ids"), ["unrelated.source"]),
        (("patient_vehicle_resource", "parameter_ids"), ["K03"]),
        (("patient_vehicle_resource", "configuration_value_field"), "patient_cost_nzd"),
        (("patient_vehicle_resource", "basis"), "unrelated-costs.json"),
        (("reimbursement", "rate_parameters", 0, "value"), 999),
        (("reimbursement", "rate_parameters", 1, "value"), 999),
        (("reimbursement", "rate_parameters", 2, "value"), 999),
        (("reimbursement", "rate_parameters", 0, "lower"), 0),
        (("reimbursement", "rate_parameters", 0, "upper"), 999),
        (("reimbursement", "rate_parameters", 0, "status"), "observed_cost"),
        (("reimbursement", "rate_parameters", 0, "uncertainty"), "none"),
        (("reimbursement", "rate_parameters", 0, "rationale"), "Universal patient payment"),
        (("reimbursement", "rate_parameters", 1, "price_year"), 2099),
        (("reimbursement", "source_context", "receipt_path"), "unrelated-source.json"),
        (("reimbursement", "source_context", "receipt_sha256"), "0" * 64),
        (("reimbursement", "source_context", "retrieved_on"), "2099-01-01"),
        (("reimbursement", "source_context", "effective_from"), "2099-01-01"),
        (("reimbursement", "source_context", "scope"), "Observed national expenditure"),
    ],
)
def test_current_projection_cannot_change_under_unchanged_source_hashes(
    inputs: tuple[Path, Path, Path], path: tuple[str | int, ...], value: Any
) -> None:
    report = _module().build_report(*inputs)
    original_bindings = copy.deepcopy(report["source_inputs"])
    node = report["cost_ledgers"]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    assert report["source_inputs"] == original_bindings
    with pytest.raises(ValueError):
        validate_capacity_cost_accounting(report, source_root=ROOT)


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_ids", ["unrelated.source"]),
        ("id", "unrelated.parameter"),
        ("unit", "NZD_per_night"),
        ("value", 0.99),
        ("lower", 0),
        ("status", "observed_patient_cost"),
    ],
)
def test_vehicle_parameter_must_match_captured_provenance(
    inputs: tuple[Path, Path, Path], field: str, value: Any
) -> None:
    costs = json.loads(inputs[2].read_text(encoding="utf-8"))
    parameter = next(item for item in costs["parameters"] if item["id"] == "K01")
    parameter[field] = value
    inputs[2].write_text(json.dumps(costs), encoding="utf-8")
    with pytest.raises(ValueError, match="parameter"):
        _module().build_report(*inputs)


def test_validator_reconciles_vehicle_distance_to_captured_rate(
    inputs: tuple[Path, Path, Path],
) -> None:
    report = _module().build_report(*inputs)
    report["configurations"][0]["expected_annual_round_trip_km"] += 1
    with pytest.raises(ValueError, match="distance times captured K01"):
        validate_capacity_cost_accounting(report)


@pytest.mark.parametrize(
    "changed_receipt",
    ["candidate.ird-kilometre-rates-2025-26.json", "candidate.healthnz-nta-2024.json"],
)
def test_relocated_evidence_must_preserve_exact_captured_receipt_bytes(
    inputs: tuple[Path, Path, Path], tmp_path: Path, changed_receipt: str
) -> None:
    report = _module().build_report(*inputs)
    evidence_root = tmp_path / "captured-evidence"
    receipt_directory = Path("data/public/receipts/input-freeze")
    for relative in (
        Path("assumptions/assumptions.yaml"),
        receipt_directory / "candidate.ird-kilometre-rates-2025-26.json",
        receipt_directory / "candidate.healthnz-nta-2024.json",
    ):
        target = evidence_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / relative).read_bytes())
    assert validate_capacity_cost_accounting(report, source_root=evidence_root).startswith(
        "current_v1_1"
    )
    changed_path = evidence_root / receipt_directory / changed_receipt
    changed_path.write_bytes(changed_path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="frozen source fingerprint"):
        validate_capacity_cost_accounting(report, source_root=evidence_root)
