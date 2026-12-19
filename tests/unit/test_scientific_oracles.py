"""Exercise registered independent references and the counterexamples they must reject."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest
from scripts import check_scientific_oracles as oracle

from closer_to_whom.assignment import assign_services
from closer_to_whom.demand import allocate_to_routing_points, calibrate_to_total, expected_courses
from closer_to_whom.metrics import weighted_quantile


@pytest.fixture(scope="module")
def registered() -> dict[str, Any]:
    """Verify content identities before exposing any fixture to a numerical test."""
    fixtures, _ = oracle.load_registered_fixtures(oracle.DEFAULT_FIXTURES)
    return fixtures


@pytest.mark.parametrize("check", oracle.CHECKS, ids=lambda check: check.__name__)
def test_registered_independent_oracle(
    check: Callable[[dict[str, Any]], dict[str, Any]], registered: dict[str, Any]
) -> None:
    check(registered)


def test_changed_fixture_cannot_pass_registration(tmp_path: Path) -> None:
    fixtures = tmp_path / "fixtures"
    shutil.copytree(oracle.DEFAULT_FIXTURES, fixtures)
    path = fixtures / "aggregate.json"
    data = json.loads(path.read_text())
    data["calibration_total"] = 25.0
    path.write_text(json.dumps(data))
    receipt = oracle.run_verification(fixtures)
    assert receipt["status"] == "failed"
    assert len(receipt["checks"]) == 1
    assert receipt["checks"][0]["check"] == "fixture_registration"
    assert "fixture hash" in receipt["checks"][0]["error"]


def test_correctness_check_detects_repeatable_wrong_ranking(
    registered: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    native = oracle.stochastic_acceptability

    def wrong(*args: Any, **kwargs: Any) -> Any:
        result = native(*args, **kwargs)
        # This remains deterministic and stochastic: each row and column still sums to one.
        ranks = np.roll(result.rank_acceptability, 1, axis=0)
        return replace(result, rank_acceptability=ranks)

    monkeypatch.setattr(oracle, "stochastic_acceptability", wrong)
    with pytest.raises(ValueError, match="SMAA ranks"):
        oracle.check_seeded_mcda_voi(registered)


def test_correctness_check_detects_demand_loss(
    registered: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    native = oracle.assign_services

    def dropped(*args: Any, **kwargs: Any) -> pl.DataFrame:
        return native(*args, **kwargs).head(3)

    monkeypatch.setattr(oracle, "assign_services", dropped)
    with pytest.raises(ValueError, match="keyed assignment"):
        oracle.check_assignments(registered)


def test_routing_negative_weight_cannot_cancel_to_valid_sum(registered: dict[str, Any]) -> None:
    data = registered["aggregate"]
    points = pl.DataFrame(data["routing_points"]).with_columns(
        pl.Series("weight", [1.25, -0.25, 1.0, 0.5, 0.5, 1.0])
    )
    with pytest.raises(ValueError, match="finite and non-negative"):
        allocate_to_routing_points(pl.DataFrame(data["areas"]), points)


@pytest.mark.parametrize("invalid", [-1.0, float("inf"), float("nan"), None])
def test_calibration_rejects_invalid_demand_mass(invalid: float | None) -> None:
    frame = pl.DataFrame({"expected_courses": [2.0, invalid]})
    with pytest.raises(ValueError, match="finite and non-negative"):
        calibrate_to_total(frame, target_expected_courses=1.0)


def test_zero_mass_is_preserved_but_cannot_supply_positive_target() -> None:
    frame = pl.DataFrame({"expected_courses": [0.0, 0.0]})
    assert calibrate_to_total(frame, target_expected_courses=0.0).equals(frame)
    with pytest.raises(ValueError, match="positive"):
        calibrate_to_total(frame, target_expected_courses=1.0)


@pytest.mark.parametrize("invalid", [float("inf"), float("nan")])
def test_nonfinite_population_or_calibration_total_fails(invalid: float) -> None:
    from closer_to_whom.demand import DemandFactors

    with pytest.raises(ValueError, match="finite"):
        expected_courses(invalid, DemandFactors(0.1, 0.5, 1.0, 1.0))
    with pytest.raises(ValueError, match="finite"):
        calibrate_to_total(
            pl.DataFrame({"expected_courses": [1.0]}), target_expected_courses=invalid
        )


@pytest.mark.parametrize("invalid", [-1.0, float("inf"), float("nan"), None])
def test_assignment_rejects_invalid_travel_times(
    registered: dict[str, Any], invalid: float | None
) -> None:
    demand, facilities, routes = oracle.aggregate_frames(registered["aggregate"])
    routes = routes.with_columns(pl.lit(invalid, dtype=pl.Float64).alias("one_way_minutes"))
    with pytest.raises(ValueError, match="finite and non-negative"):
        assign_services(demand, facilities, routes, oracle.scenario("nearest_eligible"))


def test_weighted_quantile_ignores_zero_mass_missing_values() -> None:
    frame = pl.DataFrame({"value": [None, 5.0, 9.0], "expected_courses": [0.0, 1.0, 1.0]})
    assert weighted_quantile(frame, "value", 0.0) == 5.0
    assert weighted_quantile(frame, "value", 1.0) == 9.0


@pytest.mark.parametrize("invalid", [float("inf"), float("nan"), None])
def test_weighted_quantile_rejects_unknown_positive_mass_outcomes(invalid: float | None) -> None:
    frame = pl.DataFrame({"value": [invalid, 5.0], "expected_courses": [1.0, 1.0]})
    with pytest.raises(ValueError, match="finite"):
        weighted_quantile(frame, "value", 0.5)


def test_machine_receipt_has_no_scientific_replay_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "receipt.json"
    monkeypatch.setattr("sys.argv", ["check_scientific_oracles", "--receipt", str(path)])
    assert oracle.main() == 0
    receipt = json.loads(path.read_text())
    assert receipt["status"] == "passed"
    assert len(receipt["checks"]) == len(oracle.CHECKS)
    assert receipt["historical_scientific_replay_passed"] is False
    assert receipt["replacement_freeze_approved"] is False
    assert receipt["fixture_sha256"]
    assert receipt["source_sha256"]["uv.lock"]
    assert receipt["runtime"]["python"].startswith("3.14.")
