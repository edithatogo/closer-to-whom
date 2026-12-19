"""Synthetic arithmetic qualification; these examples are not national cost evidence."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from closer_to_whom.cost_ledgers import CostComponent, CostSummary, summarize_cost_components


def test_resource_total_excludes_transfer_and_financial_view() -> None:
    summary = summarize_cost_components(
        (
            CostComponent(component_id="vehicle", accounting_type="resource_cost", amount_nzd=40),
            CostComponent(component_id="provider", accounting_type="resource_cost", amount_nzd=5),
            CostComponent(component_id="reimbursement", accounting_type="transfer", amount_nzd=19),
            CostComponent(component_id="fare", accounting_type="financial_expense", amount_nzd=12),
        ),
        resource_only=True,
    )
    assert summary.total_nzd == 45
    assert summary.known_subtotal_nzd == 45
    assert summary.status == "complete"
    assert summary.excluded_component_ids == ("fare", "reimbursement")


@pytest.mark.parametrize("known", [None, 0, 40])
def test_partial_resource_total_preserves_unknown_and_known_zero(known: float | None) -> None:
    summary = summarize_cost_components(
        (
            CostComponent(
                component_id="vehicle", accounting_type="resource_cost", amount_nzd=known
            ),
            CostComponent(
                component_id="provider", accounting_type="resource_cost", amount_nzd=None
            ),
            CostComponent(
                component_id="reimbursement", accounting_type="transfer", amount_nzd=None
            ),
        ),
        resource_only=True,
    )
    assert summary.status == "incomplete"
    assert summary.known_subtotal_nzd == known
    assert summary.total_nzd is None
    assert summary.excluded_component_ids == ("reimbursement",)
    assert summary.missing_component_ids == (
        ("provider", "vehicle") if known is None else ("provider",)
    )


def test_signed_transfer_preserves_recipient_and_payer_cash_identity() -> None:
    recipient = summarize_cost_components(
        (
            CostComponent(
                component_id="expense", accounting_type="financial_expense", amount_nzd=30
            ),
            CostComponent(component_id="reimbursement", accounting_type="transfer", amount_nzd=-50),
        )
    )
    payer = summarize_cost_components(
        (CostComponent(component_id="reimbursement", accounting_type="transfer", amount_nzd=50),)
    )
    assert recipient.total_nzd == -20
    assert payer.total_nzd == 50
    assert recipient.total_nzd + payer.total_nzd == 30


def test_duplicate_identity_cannot_double_count_a_component() -> None:
    with pytest.raises(ValueError, match="double count"):
        summarize_cost_components(
            (
                CostComponent(
                    component_id="vehicle", accounting_type="resource_cost", amount_nzd=40
                ),
                CostComponent(
                    component_id="vehicle", accounting_type="financial_expense", amount_nzd=40
                ),
            ),
            resource_only=True,
        )


@pytest.mark.parametrize("amount", [float("inf"), float("-inf"), float("nan"), -1, True, "0"])
def test_resource_component_rejects_invalid_money(amount: object) -> None:
    with pytest.raises(ValueError):
        CostComponent.model_validate(
            {"component_id": "vehicle", "accounting_type": "resource_cost", "amount_nzd": amount}
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("known_subtotal_nzd", 999),
        ("total_nzd", 40),
        ("status", "complete"),
        ("missing_component_ids", []),
    ],
)
def test_serialized_partial_summary_cannot_claim_a_complete_total(
    field: str, value: object
) -> None:
    summary = summarize_cost_components(
        (
            CostComponent(component_id="vehicle", accounting_type="resource_cost", amount_nzd=40),
            CostComponent(
                component_id="provider", accounting_type="resource_cost", amount_nzd=None
            ),
        )
    ).model_dump(mode="json")
    summary[field] = value
    with pytest.raises(ValueError):
        CostSummary.model_validate(summary)


def test_empty_resource_scope_cannot_be_misrepresented_as_zero_cost() -> None:
    with pytest.raises(ValueError, match="declare its components"):
        summarize_cost_components(())
    with pytest.raises(ValueError, match="at least one resource"):
        summarize_cost_components(
            (CostComponent(component_id="transfer", accounting_type="transfer", amount_nzd=5),),
            resource_only=True,
        )


@given(
    st.floats(min_value=0, max_value=1e6, allow_nan=False, allow_infinity=False),
    st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False),
)
def test_resource_total_is_invariant_to_the_transfer(amount: float, transfer: float) -> None:
    summary = summarize_cost_components(
        (
            CostComponent(
                component_id="vehicle", accounting_type="resource_cost", amount_nzd=amount
            ),
            CostComponent(component_id="transfer", accounting_type="transfer", amount_nzd=transfer),
        ),
        resource_only=True,
    )
    assert summary.total_nzd == amount
