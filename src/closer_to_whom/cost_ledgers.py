"""Explicit cost perspectives, incomplete totals, and transfer accounting."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field, FiniteFloat, model_validator

from closer_to_whom.models import StrictModel

CAPACITY_COST_SCHEMA_VERSION = "1.1.0"
JOURNEY_SCOPE = "one_return_journey_per_expected_course_not_full_treatment_course"
HISTORICAL_CAPACITY_CONTENT_SHA256 = (
    "2f75aceedc0e5d6f77cc147f7750c2671648eff8e2add1317de6d7ee216c55ce"
)
LEDGER_ACCOUNTING_TYPES = {
    "patient_direct": "financial_expense",
    "patient_other_transport": "financial_expense",
    "patient_vehicle_resource": "resource_cost",
    "whanau_time": "resource_cost",
    "provider": "resource_cost",
    "facility": "resource_cost",
    "reimbursement": "transfer",
}
ACCOUNTING_RULES = {
    "ledger_views_are_additive": False,
    "configuration_results_are_alternatives": True,
    "reimbursement_is_transfer": True,
    "resource_totals_exclude_transfers": True,
    "financial_expense_is_resource_cost": False,
    "missing_amounts_are_zero": False,
}
_SOURCE_ROOT = Path(__file__).resolve().parents[2]
_IRD_RECEIPT = "data/public/receipts/input-freeze/candidate.ird-kilometre-rates-2025-26.json"
_IRD_RECEIPT_SHA256 = "ce43f3bddc86bd7f313dabe3f782cd5c44bc36ca59c818ed2546fe3bd974fe05"
_NTA_RECEIPT = "data/public/receipts/input-freeze/candidate.healthnz-nta-2024.json"
_NTA_RECEIPT_SHA256 = "05f7f9ed0197952903b27a944799360eae30e1799484939de2364b00a6cfcca0"


def _captured_receipt(source_root: Path, relative: str, expected_digest: str) -> dict[str, Any]:
    """Read the existing capture, rejecting an unreviewed replacement source vintage."""
    raw = (source_root / relative).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_digest:
        raise ValueError("Cost source receipt differs from its frozen source fingerprint")
    receipt = json.loads(raw)
    if not isinstance(receipt, dict):
        raise TypeError("Captured cost source receipt must be an object")
    return receipt


def _validate_parameter_evidence(
    parameter: Mapping[str, Any], receipt: Mapping[str, Any], unit: str, claims: tuple[str, ...]
) -> None:
    """Bind the selected value and bounds to the captured policy-rate evidence."""
    if (
        parameter.get("unit") != unit
        or parameter.get("source_ids") != [receipt["source_id"]]
        or parameter.get("id") not in receipt["parameter_ids"]
    ):
        raise ValueError("Cost parameter unit, identity, or source differs from captured evidence")
    for field, claim in zip(("value", "lower", "upper"), claims, strict=True):
        amount = parameter.get(field)
        if (
            isinstance(amount, bool)
            or not isinstance(amount, (int, float))
            or not math.isfinite(amount)
            or amount != receipt["extracted_claims"][claim]
        ):
            raise ValueError("Cost parameter value or bounds differ from captured evidence")


def load_captured_cost_evidence(
    *, source_root: Path | None = None
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Return source-checked parameter records and the exact captured NTA context.

    Assumption records provide the projected names, status, and explanatory metadata.
    Their selected values, bounds, units, and source IDs must match the existing frozen
    IRD/NTA receipts. A caller-supplied root relocates those exact captures; it does not
    permit a new evidence vintage or an invented rate.
    """
    root = _SOURCE_ROOT if source_root is None else source_root
    vehicle = _captured_receipt(root, _IRD_RECEIPT, _IRD_RECEIPT_SHA256)
    reimbursement = _captured_receipt(root, _NTA_RECEIPT, _NTA_RECEIPT_SHA256)
    specifications = {
        "K01": (
            vehicle,
            "NZD_per_km",
            ("petrol_tier_2_nzd_per_km", "electric_tier_2_nzd_per_km", "petrol_tier_1_nzd_per_km"),
        ),
        "K02": (reimbursement, "NZD_per_km", ("private_mileage_nzd_per_km",) * 3),
        "K04": (reimbursement, "NZD_per_night", ("accommodation_cap_nzd_per_night",) * 3),
        "K05": (
            reimbursement,
            "NZD_per_night",
            ("friends_whanau_accommodation_nzd_per_night",) * 3,
        ),
    }
    assumptions = yaml.safe_load((root / "assumptions/assumptions.yaml").read_bytes())
    parameters = {}
    for parameter_id, (receipt, unit, claims) in specifications.items():
        selected = [item for item in assumptions["assumptions"] if item["id"] == parameter_id]
        if len(selected) != 1:
            raise ValueError(f"Cost evidence requires exactly one {parameter_id} parameter")
        parameter = selected[0]
        _validate_parameter_evidence(parameter, receipt, unit, claims)
        parameters[parameter_id] = parameter
    return parameters, {
        "receipt_path": _NTA_RECEIPT,
        "receipt_sha256": _NTA_RECEIPT_SHA256,
        "retrieved_on": reimbursement["retrieved_on"],
        "effective_from": reimbursement["effective_from"],
        "scope": reimbursement["claim_boundary"],
    }


class CostComponent(StrictModel):
    """One economic quantity; a missing amount is unknown and never an implicit zero."""

    component_id: str = Field(min_length=1)
    accounting_type: Literal["resource_cost", "financial_expense", "transfer"]
    amount_nzd: FiniteFloat | None = Field(strict=True)

    @model_validator(mode="after")
    def validate_sign(self) -> CostComponent:
        """Allow signed transfers, while keeping represented resource use non-negative."""
        if (
            self.amount_nzd is not None
            and self.amount_nzd < 0
            and self.accounting_type != "transfer"
        ):
            raise ValueError("Only transfer components may be signed")
        return self


def _summary_values(
    components: tuple[CostComponent, ...], resource_only: bool
) -> tuple[float | None, float | None, tuple[str, ...], tuple[str, ...]]:
    if not components:
        raise ValueError("A cost perspective must declare its components")
    identities = [component.component_id for component in components]
    if len(identities) != len(set(identities)):
        raise ValueError("Duplicate component identity would double count a cost")
    included = tuple(
        component
        for component in components
        if not resource_only or component.accounting_type == "resource_cost"
    )
    if not included:
        raise ValueError("A resource perspective must declare at least one resource component")
    excluded = tuple(sorted(set(identities) - {item.component_id for item in included}))
    missing = tuple(sorted(item.component_id for item in included if item.amount_nzd is None))
    known = [item.amount_nzd for item in included if item.amount_nzd is not None]
    subtotal = math.fsum(known) if known else None
    total = subtotal if not missing else None
    return subtotal, total, missing, excluded


class CostSummary(StrictModel):
    """A validated subtotal and completeness state for one declared perspective."""

    components: tuple[CostComponent, ...]
    resource_only: bool = Field(strict=True)
    status: Literal["complete", "incomplete"]
    known_subtotal_nzd: FiniteFloat | None = Field(strict=True)
    total_nzd: FiniteFloat | None = Field(strict=True)
    missing_component_ids: tuple[str, ...]
    excluded_component_ids: tuple[str, ...]

    @model_validator(mode="after")
    def reconcile(self) -> CostSummary:
        """Reject totals that hide missingness, count transfers, or disagree with components."""
        subtotal, total, missing, excluded = _summary_values(self.components, self.resource_only)
        if self.status != ("incomplete" if missing else "complete"):
            raise ValueError("Cost completeness does not match its components")
        if self.missing_component_ids != missing or self.excluded_component_ids != excluded:
            raise ValueError("Cost component inclusion or missingness does not reconcile")
        for observed, expected in (
            (self.known_subtotal_nzd, subtotal),
            (self.total_nzd, total),
        ):
            if expected is None:
                if observed is not None:
                    raise ValueError("An incomplete or wholly unknown cost cannot have a total")
            elif observed is None or not math.isclose(
                observed, expected, rel_tol=1e-12, abs_tol=1e-9
            ):
                raise ValueError("Cost total does not reconcile with its included components")
        return self


def summarize_cost_components(
    components: Iterable[CostComponent], *, resource_only: bool = False
) -> CostSummary:
    """Sum a declared perspective once, excluding transfers from resource-only accounting.

    A signed transfer records the recipient's credit or payer's outflow. Net financial
    balances may therefore be negative; they are not silently floored at zero. Financial
    expenditure and underlying resource use are distinct views and are not additive.
    """
    materialized = tuple(components)
    subtotal, total, missing, excluded = _summary_values(materialized, resource_only)
    return CostSummary(
        components=materialized,
        resource_only=resource_only,
        status="incomplete" if missing else "complete",
        known_subtotal_nzd=subtotal,
        total_nzd=total,
        missing_component_ids=missing,
        excluded_component_ids=excluded,
    )


def partial_national_cost_perspectives(vehicle_resource_cost_nzd: float) -> dict[str, CostSummary]:
    """Expose the available vehicle scenario without implying complete national costs."""
    resource_names = (
        "private_vehicle_distance_resource_cost",
        "patient_time",
        "whanau_travel_time",
        "caregiving_time",
        "public_transport_resource_cost",
        "parking_resource_cost",
        "accommodation_resource_cost",
        "provider_travel_vehicle_resource_cost",
        "provider_staff_time_resource_cost",
        "facility_overhead_resource_cost",
        "treatment_drug_resource_cost",
    )
    resources = {
        name: CostComponent(
            component_id=name,
            accounting_type="resource_cost",
            amount_nzd=(
                vehicle_resource_cost_nzd
                if name == "private_vehicle_distance_resource_cost"
                else None
            ),
        )
        for name in resource_names
    }
    reimbursement = CostComponent(
        component_id="reimbursement", accounting_type="transfer", amount_nzd=None
    )

    def expenses(*names: str) -> tuple[CostComponent, ...]:
        return tuple(
            CostComponent(component_id=name, accounting_type="financial_expense", amount_nzd=None)
            for name in names
        )

    return {
        "patient": summarize_cost_components(
            (
                *expenses(
                    "patient_vehicle_out_of_pocket_cost",
                    "patient_treatment_fees",
                    "patient_accommodation_cost",
                    "public_transport_fares",
                    "parking",
                ),
                resources["patient_time"],
                reimbursement,
            )
        ),
        "whanau": summarize_cost_components(
            (
                resources["whanau_travel_time"],
                resources["caregiving_time"],
                *expenses("whanau_out_of_pocket_cost"),
            )
        ),
        "payer": summarize_cost_components((reimbursement, *expenses("commissioned_transport"))),
        "provider": summarize_cost_components(
            tuple(
                resources[name]
                for name in (
                    "provider_travel_vehicle_resource_cost",
                    "provider_staff_time_resource_cost",
                    "facility_overhead_resource_cost",
                    "treatment_drug_resource_cost",
                )
            )
        ),
        "societal_resource": summarize_cost_components(
            (*resources.values(), reimbursement), resource_only=True
        ),
    }


def _validate_ledger_set(ledgers: Any) -> dict[str, Any]:
    """Require distinct ledger identities, classifications, and explicit incomplete totals."""
    if not isinstance(ledgers, dict) or set(ledgers) != set(LEDGER_ACCOUNTING_TYPES):
        raise ValueError("Capacity report must expose seven distinct cost ledgers")
    for ledger_id, accounting_type in LEDGER_ACCOUNTING_TYPES.items():
        ledger = ledgers[ledger_id]
        if not isinstance(ledger, dict) or (
            ledger.get("ledger_id") != ledger_id or ledger.get("accounting_type") != accounting_type
        ):
            raise ValueError("Cost ledger identity or transfer/resource classification is invalid")
        expected_status = (
            "source_backed_scenario" if ledger_id == "patient_vehicle_resource" else "not_estimated"
        )
        if (
            ledger.get("status") != expected_status
            or ledger.get("completeness") != "incomplete"
            or "total_nzd" not in ledger
            or ledger["total_nzd"] is not None
        ):
            raise ValueError("Incomplete cost ledgers must retain explicit null totals")
    return ledgers


def _validate_reimbursement_rates(
    reimbursement: Mapping[str, Any], parameters: Mapping[str, dict[str, Any]]
) -> None:
    """Require the projected rows, including metadata, to match source-checked records."""
    expected = [parameters[parameter_id] for parameter_id in ("K02", "K04", "K05")]
    if json.dumps(
        reimbursement.get("rate_parameters"), sort_keys=True, allow_nan=False
    ) != json.dumps(expected, sort_keys=True, allow_nan=False):
        raise ValueError("Reimbursement rate parameters differ from captured source evidence")


def _validate_reimbursement_source(
    reimbursement: Mapping[str, Any], source_inputs: Any, expected_context: Mapping[str, Any]
) -> None:
    """Compare receipt provenance to the actual capture, not only a self-declared hash."""
    if (
        reimbursement.get("source_context") != expected_context
        or not isinstance(source_inputs, dict)
        or expected_context["receipt_sha256"]
        != source_inputs.get("reimbursement_source_receipt_sha256")
        or source_inputs.get("reimbursement_context_source_ids") != ["candidate.healthnz-nta"]
    ):
        raise ValueError("Reimbursement ledger lacks its captured source receipt binding")


def _validate_vehicle_source(ledger: Mapping[str, Any], source_inputs: Any) -> None:
    """Require the vehicle subtotal to retain its captured K01 identity and provenance."""
    if (
        ledger.get("parameter_ids") != ["K01"]
        or ledger.get("source_ids") != ["candidate.ird-kilometre-rates"]
        or ledger.get("components") != ["private_vehicle_distance_resource_cost"]
        or ledger.get("configuration_value_field") != "vehicle_resource_cost_nzd"
        or not isinstance(source_inputs, dict)
        or not isinstance(source_inputs.get("travel_cost_parameters"), str)
        or not source_inputs["travel_cost_parameters"]
        or ledger.get("basis") != source_inputs["travel_cost_parameters"]
    ):
        raise ValueError("Vehicle resource ledger differs from captured K01 provenance")


def _validate_configuration_vehicle_amount(configuration: Mapping[str, Any], rate: float) -> float:
    """Reconcile the declared scenario subtotal to the existing one-return-trip distance."""
    values = []
    for field in ("vehicle_resource_cost_nzd", "expected_annual_round_trip_km"):
        value = configuration.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError("Vehicle scenario requires finite non-negative cost and distance")
        if not math.isfinite(value) or value < 0:
            raise ValueError("Vehicle scenario requires finite non-negative cost and distance")
        values.append(float(value))
    amount, distance = values
    if not math.isclose(amount, distance * rate, rel_tol=1e-12, abs_tol=1e-9):
        raise ValueError("Vehicle resource scenario must reconcile to distance times captured K01")
    return amount


def _validate_configuration_perspectives(configurations: Any, vehicle_rate: float) -> None:
    """Reconcile each alternative configuration to the declared incomplete perspectives."""
    if not isinstance(configurations, list) or not configurations:
        raise ValueError("Cost report must contain distinct configuration perspectives")
    configuration_ids: set[str] = set()
    for configuration in configurations:
        if not isinstance(configuration, dict):
            raise TypeError("Cost configuration must be an object")
        configuration_id = configuration.get("configuration_id")
        if (
            not isinstance(configuration_id, str)
            or not configuration_id
            or configuration_id in configuration_ids
        ):
            raise ValueError("Cost configuration identities must be nonempty and unique")
        configuration_ids.add(configuration_id)
        amount = _validate_configuration_vehicle_amount(configuration, vehicle_rate)
        expected = partial_national_cost_perspectives(amount)
        perspectives = configuration.get("cost_perspectives")
        if not isinstance(perspectives, dict) or set(perspectives) != set(expected):
            raise ValueError("Cost configuration must expose all five distinct perspectives")
        for perspective_id, expected_summary in expected.items():
            summary = CostSummary.model_validate(perspectives[perspective_id])
            if summary != expected_summary:
                raise ValueError(
                    "National cost perspectives must retain their unestimated components"
                )


def validate_capacity_cost_accounting(
    report: Mapping[str, Any], *, allow_historical: bool = False, source_root: Path | None = None
) -> str:
    """Validate current cost semantics or recognise the exact immutable historical report.

    Historical recognition preserves compatibility, but does not qualify the old report
    against the new distinct-reimbursement criterion. A version downgrade, added field,
    altered amount, or new malformed report cannot take the historical path. Current
    source projections are checked against the captured evidence under ``source_root``;
    omitting it uses this module's repository root.
    """
    if report.get("schema_version") == "1.0.0" and allow_historical:
        digest = hashlib.sha256(
            json.dumps(
                dict(report), sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode()
        ).hexdigest()
        if digest == HISTORICAL_CAPACITY_CONTENT_SHA256:
            return "historical_v1_without_distinct_reimbursement"
        raise ValueError("Unrecognised historical capacity report; current cost schema is required")
    if report.get("schema_version") != CAPACITY_COST_SCHEMA_VERSION:
        raise ValueError("Capacity cost report requires schema version 1.1.0")
    parameters, source_context = load_captured_cost_evidence(source_root=source_root)
    ledgers = _validate_ledger_set(report.get("cost_ledgers"))
    reimbursement = ledgers["reimbursement"]
    if (
        reimbursement.get("eligibility_status") != "unknown"
        or reimbursement.get("uptake_status") != "unknown"
        or reimbursement.get("source_ids") != ["candidate.healthnz-nta"]
        or reimbursement.get("parameter_ids") != ["K02", "K04", "K05"]
        or reimbursement.get("payer_outflow_sign") != 1
        or reimbursement.get("recipient_credit_sign") != -1
    ):
        raise ValueError("Reimbursement ledger must retain its evidence and unknown applicability")
    _validate_reimbursement_rates(reimbursement, parameters)
    _validate_reimbursement_source(reimbursement, report.get("source_inputs"), source_context)
    _validate_vehicle_source(ledgers["patient_vehicle_resource"], report.get("source_inputs"))
    rules = report.get("cost_accounting")
    if (
        not isinstance(rules, dict)
        or rules.keys() != ACCOUNTING_RULES.keys()
        or any(rules[name] is not value for name, value in ACCOUNTING_RULES.items())
        or report.get("journey_scope") != JOURNEY_SCOPE
    ):
        raise ValueError("Cost report lacks its non-additivity or partial journey scope")
    _validate_configuration_perspectives(report.get("configurations"), parameters["K01"]["value"])
    return "current_v1_1_distinct_reimbursement_and_incomplete_perspectives"
