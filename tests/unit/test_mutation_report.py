"""Conservative classification controls for the native mutation report gate."""

from __future__ import annotations

import hashlib
import sys
from collections import Counter
from pathlib import Path
from runpy import run_path

import pytest

ROOT = Path(__file__).parents[2]
_CHECKER = run_path(ROOT / "scripts" / "check_mutation.py")
_INVENTORY = _CHECKER["inventory"]
_QUALIFY = _CHECKER["qualify"]


@pytest.mark.parametrize("installed", ["1.16.0", "1.16.1rc1", "1.16.1.post1", "1.16.2"])
def test_unqualified_engine_is_rejected_before_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed: str
) -> None:
    def installed_version(name: str) -> str:
        assert name == "pytest-gremlins"
        return installed

    monkeypatch.setitem(_INVENTORY.__globals__, "version", installed_version)
    monkeypatch.setitem(sys.modules, "pytest_gremlins.instrumentation", None)
    with pytest.raises(ValueError, match="Qualify a new pytest-gremlins version"):
        _INVENTORY(tmp_path / "unread_subject.py", "comparison")


def _fixture(tmp_path: Path, statuses: tuple[str, ...] = ("zapped",) * 4 + ("survived",)):
    target = tmp_path / "synthetic_subject.py"
    target.write_text("value = 1\n", encoding="utf-8")
    declared = {
        "target": str(target),
        "source_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "gremlins": [{"id": f"g{index}"} for index in range(len(statuses))],
        "inputs_sha256": {
            path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
            for path in _CHECKER["INPUT_PATHS"]
        },
    }
    counts = Counter(statuses)
    report = {
        "summary": {
            "total": len(statuses),
            **{
                status: counts[status]
                for status in ("zapped", "survived", "timeout", "error", "pardoned")
            },
        },
        "results": [
            {
                "gremlin_id": f"g{index}",
                "file_path": str(target),
                "status": status,
                "killing_test": "test_synthetic" if status == "zapped" else None,
                "selected_tests": ["test_synthetic"],
            }
            for index, status in enumerate(statuses)
        ],
    }
    return declared, report


def test_all_generated_mutants_stay_in_score_denominator(tmp_path: Path) -> None:
    declared, report = _fixture(tmp_path)
    result = _QUALIFY(declared, report)
    assert result["qualified"]
    assert (result["genuine_kills"], result["denominator"], result["kill_percent"]) == (4, 5, 80.0)
    report["results"][-1].pop("selected_tests")
    assert _QUALIFY(declared, report)["uncovered"] == 1


@pytest.mark.parametrize("status", ["timeout", "error", "pardoned", "unknown"])
def test_unqualified_outcomes_never_count_as_kills(tmp_path: Path, status: str) -> None:
    declared, report = _fixture(tmp_path, ("zapped",) * 4 + (status,))
    # A native score, including a timeout as a kill, cannot override the local policy.
    report["summary"]["percentage"] = 100
    result = _QUALIFY(declared, report)
    assert not result["qualified"]
    assert result["genuine_kills"] == 4
    assert result["denominator"] == 5


def test_below_threshold_and_collection_failures_do_not_pass(tmp_path: Path) -> None:
    declared, report = _fixture(tmp_path, ("zapped",) * 3 + ("survived",) * 2)
    assert not _QUALIFY(declared, report)["qualified"]
    declared, report = _fixture(tmp_path)
    report["results"][0]["killing_test"] = "<collection>"
    result = _QUALIFY(declared, report)
    assert not result["qualified"]
    assert result["genuine_kills"] == 3


@pytest.mark.parametrize(
    "change", ["missing", "duplicate", "summary", "skipped", "target", "source"]
)
def test_incomplete_or_stale_evidence_fails(tmp_path: Path, change: str) -> None:
    declared, report = _fixture(tmp_path)
    if change == "missing":
        report["results"].pop()
    elif change == "duplicate":
        report["results"][0]["gremlin_id"] = report["results"][1]["gremlin_id"]
    elif change == "summary":
        report["summary"]["zapped"] += 1
    elif change == "skipped":
        report["skipped_files"] = {"synthetic_subject.py": "instrumentation unavailable"}
    elif change == "target":
        report["results"][0]["file_path"] = "other.py"
    else:
        Path(declared["target"]).write_text("value = 2\n", encoding="utf-8")
    assert not _QUALIFY(declared, report)["qualified"]


@pytest.mark.parametrize(
    ("statuses", "mode"),
    [(("zapped", "zapped"), "killed-control"), (("zapped", "survived"), "survivor-control")],
)
def test_qualification_controls_have_distinct_expected_outcomes(
    tmp_path: Path, statuses, mode
) -> None:
    declared, report = _fixture(tmp_path, statuses)
    assert _QUALIFY(declared, report, expected=mode)["qualified"]
    other = "survivor-control" if mode == "killed-control" else "killed-control"
    assert not _QUALIFY(declared, report, expected=other)["qualified"]


def test_empty_cohort_cannot_be_qualified(tmp_path: Path) -> None:
    declared, report = _fixture(tmp_path, ())
    assert not _QUALIFY(declared, report)["qualified"]


@pytest.mark.parametrize(
    "change", ["missing", "empty", "partial", "extra", "invalid", "non-string", "mismatched"]
)
def test_every_input_binding_is_required_and_verified(tmp_path: Path, change: str) -> None:
    declared, report = _fixture(tmp_path)
    first = _CHECKER["INPUT_PATHS"][0]
    if change == "missing":
        declared.pop("inputs_sha256")
    elif change == "empty":
        declared["inputs_sha256"] = {}
    elif change == "partial":
        declared["inputs_sha256"].pop(first)
    elif change == "extra":
        declared["inputs_sha256"]["unexpected.py"] = "0" * 64
    elif change == "invalid":
        declared["inputs_sha256"][first] = "not-a-digest"
    elif change == "non-string":
        declared["inputs_sha256"][first] = None
    else:
        declared["inputs_sha256"][first] = "0" * 64
    assert not _QUALIFY(declared, report)["qualified"]


def test_duplicate_inventory_identifiers_cannot_be_collapsed_into_a_pass(tmp_path: Path) -> None:
    declared, report = _fixture(tmp_path)
    declared["gremlins"].append(dict(declared["gremlins"][0]))
    result = _QUALIFY(declared, report)
    assert not result["qualified"]
    assert "declared mutant identifiers must be unique" in result["failures"]
