"""Bounded transport and acceptance tests using explicitly synthetic retained bundles."""

from __future__ import annotations

import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from scripts import qualify_retained_scientific_candidate as qualification
from scripts import replay_scientific_input_candidate as replay
from scripts import verify_retained_scientific_candidate as verification


@pytest.fixture
def saved_current(retained: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Exercise only transport using the existing synthetic native-stage fixture."""
    _native_fixture(retained, monkeypatch)
    retained.qualified = _qualify(retained)
    retained.output_pin = replay.sha256(retained.output / "receipt.json")
    (retained.output / "README.md").write_text("Synthetic supplemental metadata, not indexed.\n")
    retained.verification_calls = []

    def no_execution(*args, **kwargs):
        pytest.fail("Verification must not invoke native stages or create a worktree")

    def contracts(*, report_dir, source_root, allow_historical):
        assert report_dir == retained.output / "reports/national-analysis"
        assert source_root == retained.root
        assert allow_historical is False
        retained.verification_calls.append("contracts")
        return retained.qualified["cross_report_validation"]

    def bindings(source_root, *, input_dir, reports_root):
        assert source_root == retained.root
        assert input_dir == retained.output / "inputs"
        assert reports_root == retained.output / "reports"
        retained.verification_calls.append("bindings")
        return {"status": "passed", "synthetic_transport_fixture": True}

    monkeypatch.setattr(replay, "python_command", no_execution)
    monkeypatch.setattr(replay, "detached_worktree", no_execution)
    monkeypatch.setattr(verification.scientific, "validate", contracts)
    monkeypatch.setattr(replay, "verify_source_bindings", bindings)
    return retained


def _verify_saved(case: SimpleNamespace) -> dict[str, Any]:
    return verification.verify(case.output, receipt_sha256=case.output_pin, source_root=case.root)


def _pin_saved(case: SimpleNamespace, receipt: dict[str, Any]) -> None:
    replay.write_json(case.output / "receipt.json", receipt)
    case.output_pin = replay.sha256(case.output / "receipt.json")


def _refresh_saved_member(case: SimpleNamespace, relative: str) -> dict[str, Any]:
    receipt = replay.read_object(case.output / "receipt.json")
    receipt["files"][relative] = _inventory(case.output)[relative]
    _pin_saved(case, receipt)
    return receipt


def _git(root: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


def _write(root: Path, relative: str, value: object) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _inventory(root: Path) -> dict[str, dict[str, Any]]:
    return {
        path.relative_to(root).as_posix(): {
            "bytes": path.stat().st_size,
            "sha256": replay.sha256(path),
        }
        for path in sorted(root.rglob("*"))
        if path.is_file() and path != root / "receipt.json"
    }


def _repin(case: SimpleNamespace, *, routing: bool = False) -> None:
    directory = case.routing if routing else case.candidate
    receipt = replay.read_object(directory / "receipt.json")
    receipt["files"] = _inventory(directory)
    replay.write_json(directory / "receipt.json", receipt)
    if routing:
        case.routing_pin = replay.sha256(directory / "receipt.json")
    else:
        case.candidate_pin = replay.sha256(directory / "receipt.json")


@pytest.fixture
def retained(tmp_path: Path) -> SimpleNamespace:
    """Construct two tiny indexed bundles and two real Git commits; no national data are used."""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "--quiet")
    _git(root, "config", "user.email", "fixture@example.invalid")
    _git(root, "config", "user.name", "Synthetic fixture")
    (root / ".gitignore").write_text("data/derived/*\n!data/derived/.gitkeep\n")
    (root / "pyproject.toml").write_text(
        '[project]\nname = "synthetic-fixture"\nversion = "0.0.0"\n'
        'requires-python = "==3.14.*"\ndependencies = []\n[build-system]\nrequires = []\n'
        '[tool.codespell]\nskip = "old-synthetic-policy"\n'
    )
    (root / "uv.lock").write_text(
        "# Synthetic runtime fixture matching the active test interpreter\n"
        + "\n".join(
            f'[[package]]\nname = "{name.casefold()}"\nversion = "{importlib.metadata.version(name)}"\n'
            for name in qualification.RUNTIME_PACKAGES
        )
    )
    (root / ".python-version").write_text("3.14\n")
    (root / "compose.osrm.yaml").write_text("# Synthetic unchanged engine fixture\n")
    _write(root, "data/public/frozen.json", {"classification": "synthetic"})
    _write(root, "src/method.json", {"synthetic_method": "previous"})
    for name, module in list(sys.modules.items()):
        if name == "closer_to_whom" or name.startswith("closer_to_whom."):
            suffix = "/__init__.py" if hasattr(module, "__path__") else ".py"
            target = root / f"src/{name.replace('.', '/')}{suffix}"
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(module.__file__, target)
    (root / "scripts").mkdir()
    shutil.copy2(Path(qualification.__file__), root / "scripts" / Path(qualification.__file__).name)
    (root / "data/derived").mkdir()
    (root / "data/derived/.gitkeep").touch()
    for name in qualification.STAGE_REPORTS:
        _write(root, f"reports/{name}.json", {"classification": "synthetic", "historical": name})
    for name in (*replay.REPORT_NAMES, "receipt"):
        _write(
            root,
            f"reports/national-analysis/{name}.json",
            {"classification": "synthetic", "historical": name},
        )
    _git(root, "add", ".")
    _git(root, "commit", "--quiet", "-m", "Synthetic prior analysis")
    previous = _git(root, "rev-parse", "HEAD")
    producer_sources = replay.tracked_snapshot(root)
    _write(root, "src/method.json", {"synthetic_method": "current"})
    pyproject = root / "pyproject.toml"
    pyproject.write_text(
        pyproject.read_text().replace("old-synthetic-policy", "new-synthetic-policy")
    )
    _git(root, "add", ".")
    _git(root, "commit", "--quiet", "-m", "Synthetic current analysis with lint policy change")
    current = _git(root, "rev-parse", "HEAD")

    routing, candidate = tmp_path / "routing", tmp_path / "completed"
    routing.mkdir()
    candidate.mkdir()
    for name in replay.REQUIRED_FILES:
        _write(routing, name, {"classification": "synthetic", "routing_input": name})
    _write(routing, "captures/unused-metadata.json", {"classification": "synthetic"})
    routing_receipt = {
        "schema_version": "1.0.0",
        "status": replay.EXPECTED_STATUS,
        "candidate_id": "synthetic-retained-candidate",
        "source_revision": previous,
        "local_use_only": True,
        "replacement_freeze_approved": False,
        "historical_freeze_unchanged": True,
        "historical_scientific_replay_passed": False,
        "protected_files": producer_sources,
        "files": _inventory(routing),
    }
    replay.write_json(routing / "receipt.json", routing_receipt)
    for name in qualification.INPUT_NAMES:
        _write(candidate, f"inputs/{name}", {"classification": "synthetic", "input": name})
    for name in qualification.STAGE_REPORTS:
        _write(candidate, f"reports/{name}.json", {"classification": "synthetic", "stage": name})
    for name in qualification.CAPTURED_STAGE_REPORTS:
        _write(
            candidate,
            f"input-stage-reports/{name}.json",
            {"classification": "synthetic", "stage": name},
        )
    for original, target in replay.REQUIRED_FILES.items():
        relative = f"inputs/{Path(target).name}" if target.startswith("data/derived/") else target
        path = candidate / relative
        path.write_bytes((routing / original).read_bytes())
    for name in (*replay.REPORT_NAMES, "receipt"):
        _write(
            candidate,
            f"reports/national-analysis/{name}.json",
            {"classification": "synthetic", "previous_analysis": name},
        )
    _write(candidate, "captures/unused-metadata.json", {"classification": "synthetic"})
    receipt = {
        "schema_version": "1.0.0",
        "status": qualification.COMPLETED_STATUS,
        "candidate_id": routing_receipt["candidate_id"],
        "source_revision": previous,
        "analysis_source_revision": previous,
        "routing_source_revision": previous,
        "routing_receipt_sha256": replay.sha256(routing / "receipt.json"),
        "local_use_only": True,
        "replacement_freeze_approved": False,
        "historical_freeze_unchanged": True,
        "historical_scientific_replay_passed": False,
        "complete_historical_make_check_passed": False,
        "qualification": "unqualified_candidate_evaluation",
        "source_binding_validation": {"status": "passed"},
        "cross_report_validation": {"status": "passed"},
        "protected_files": producer_sources,
        "files": _inventory(candidate),
    }
    replay.write_json(candidate / "receipt.json", receipt)
    return SimpleNamespace(
        root=root,
        routing=routing,
        candidate=candidate,
        output=tmp_path / "new-qualification",
        previous=previous,
        current=current,
        routing_pin=replay.sha256(routing / "receipt.json"),
        candidate_pin=replay.sha256(candidate / "receipt.json"),
    )


def _qualify(case: SimpleNamespace) -> dict[str, Any]:
    return qualification.qualify(
        case.routing,
        case.candidate,
        case.output,
        root=case.root,
        routing_receipt_sha256=case.routing_pin,
        candidate_receipt_sha256=case.candidate_pin,
        expected_analysis_revision=case.current,
    )


def _native_fixture(
    case: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    *,
    historical_method: bool = False,
    fail_script: str | None = None,
    change_source: bool = False,
) -> list[str]:
    called = []
    extensions = {
        "materialize_treatment_delivery_scenarios.py": "treatment-delivery-scenarios",
        "materialize_distributional_equity.py": "distributional-equity",
        "materialize_capacity_cost_perspective.py": "capacity-cost-perspective",
        "materialize_resilience_sensitivity.py": "resilience-sensitivity",
        "materialize_optimisation_comparison.py": "optimisation-comparison",
    }

    def command(worktree: Path, script: str, arguments: list[str], log: Path) -> None:
        del arguments
        called.append(script)
        assert worktree != case.root
        assert os.environ.get("GIT_NO_LAZY_FETCH") == "1"
        assert _git(worktree, "rev-parse", "HEAD") == case.current
        log.write_text("Synthetic fixture execution only\n")
        if script == fail_script:
            raise RuntimeError("Synthetic native-stage failure")
        if script == "materialize_national_analysis.py":
            assert not (worktree / "reports/national-analysis/scenario_summary.json").exists()
            for name in (*replay.CORE_REPORTS, "receipt"):
                _write(
                    worktree,
                    f"reports/national-analysis/{name}.json",
                    {"classification": "synthetic", "new_analysis": name},
                )
        elif script in extensions:
            name = extensions[script]
            _write(
                worktree,
                f"reports/national-analysis/{name}.json",
                {"classification": "synthetic", "new_analysis": name},
            )
        else:
            methods = qualification.CURRENT_METHODS.copy()
            if historical_method:
                methods["source_bound_frontier"] = "historical_recognition_only"
            replay.write_json(
                log,
                {
                    "status": "passed",
                    "method_contracts": methods,
                    "historical_recognition_qualifies_current_methods": False,
                },
            )
            if change_source:
                _write(worktree, "src/method.json", {"unexpected": "mutation"})

    monkeypatch.setattr(replay, "python_command", command)
    monkeypatch.setattr(
        replay,
        "verify_source_bindings",
        lambda worktree: {"status": "passed", "fixture_only": True},
    )
    return called


def test_saved_verification_needs_only_current_members_and_preserves_all_originals(saved_current):
    before = verification._snapshot(saved_current.output)
    source_before = replay.tracked_snapshot(saved_current.root)
    shutil.rmtree(saved_current.routing)
    shutil.rmtree(saved_current.candidate)
    result = _verify_saved(saved_current)
    assert result["status"] == "retained_current_candidate_verified_without_regeneration"
    assert result["analysis_source_revision"] == saved_current.current
    assert result["verified_current_members"] == 54
    assert result["verified_native_reports"] == result["verified_candidate_sidecars"] == 10
    assert result["verified_consumed_input_bindings"] == 19
    assert result["full_parent_inventory_reverification"] is False
    assert result["generators_executed"] is result["data_import_performed"] is False
    assert result["source_acquisition_performed"] is result["publication_performed"] is False
    assert result["unindexed_members_preserved_not_scientifically_validated"] == ["README.md"]
    assert saved_current.verification_calls == ["contracts", "bindings"]
    assert verification._snapshot(saved_current.output) == before
    assert replay.tracked_snapshot(saved_current.root) == source_before


def test_saved_verification_requires_previously_known_receipt_pin(saved_current):
    saved_current.output_pin = "0" * 64
    with pytest.raises(ValueError, match="explicit SHA256 pin"):
        _verify_saved(saved_current)
    assert not saved_current.verification_calls


@pytest.mark.parametrize(
    "relative",
    [
        "inputs/national-demand-cells.parquet",
        "reports/national-analysis/scenario_summary.json",
        "logs/materialize_national_analysis.log",
    ],
)
def test_saved_verification_hashes_even_unconsumed_current_members(saved_current, relative):
    path = saved_current.output / relative
    assert path.is_file()
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="Retained size mismatch"):
        _verify_saved(saved_current)
    assert not saved_current.verification_calls


def test_saved_verification_rejects_missing_and_unindexed_required_members(saved_current):
    relative = "reports/national-analysis/voi_outputs.candidate.json"
    path = saved_current.output / relative
    path.unlink()
    with pytest.raises(ValueError, match="unavailable"):
        _verify_saved(saved_current)
    receipt = replay.read_object(saved_current.output / "receipt.json")
    del receipt["files"][relative]
    _pin_saved(saved_current, receipt)
    with pytest.raises(ValueError, match="required member"):
        _verify_saved(saved_current)


def test_saved_verification_checks_parent_identity_beyond_outer_member_hash(saved_current):
    relative = "parent-receipts/previous-scientific.json"
    path = saved_current.output / relative
    parent = replay.read_object(path)
    parent["candidate_id"] = "different-synthetic-candidate"
    replay.write_json(path, parent)
    receipt = _refresh_saved_member(saved_current, relative)
    receipt["previous_candidate_receipt_sha256"] = replay.sha256(path)
    _pin_saved(saved_current, receipt)
    with pytest.raises(ValueError, match="different candidate identity"):
        _verify_saved(saved_current)


def test_saved_verification_rejects_mixed_consumed_inputs_even_if_current_rehashed(saved_current):
    relative = "inputs/national-demand-cells.parquet"
    _write(saved_current.output, relative, {"classification": "synthetic", "other_input": True})
    receipt = _refresh_saved_member(saved_current, relative)
    receipt["copied_input_sha256"]["data/derived/national-demand-cells.parquet"] = replay.sha256(
        saved_current.output / relative
    )
    _pin_saved(saved_current, receipt)
    with pytest.raises(ValueError, match="differs from the embedded prior receipt"):
        _verify_saved(saved_current)


def test_saved_verification_rejects_promoted_report_sidecar(saved_current):
    relative = "reports/national-analysis/voi_outputs.candidate.json"
    sidecar = replay.read_object(saved_current.output / relative)
    sidecar["replacement_freeze_approved"] = True
    _write(saved_current.output, relative, sidecar)
    _refresh_saved_member(saved_current, relative)
    with pytest.raises(ValueError, match="sidecar identity or boundary"):
        _verify_saved(saved_current)


def test_saved_verification_requires_fresh_current_contracts(saved_current):
    saved_current.qualified["cross_report_validation"]["method_contracts"][
        "source_bound_frontier"
    ] = "historical_recognition_only"
    with pytest.raises(ValueError, match="current method contract"):
        _verify_saved(saved_current)
    assert saved_current.verification_calls == ["contracts"]


@pytest.mark.parametrize("change", ["wrong_revision", "dirty_source", "runtime_mismatch"])
def test_saved_verification_requires_exact_clean_source_and_runtime(
    saved_current, monkeypatch, change
):
    if change == "wrong_revision":
        _git(saved_current.root, "checkout", "--quiet", saved_current.previous)
    elif change == "dirty_source":
        _write(
            saved_current.root, "src/method.json", {"classification": "synthetic", "dirty": True}
        )
    else:
        original = importlib.metadata.version
        monkeypatch.setattr(
            importlib.metadata,
            "version",
            lambda name: "0.0.0" if name == "numpy" else original(name),
        )
    with pytest.raises(ValueError):
        _verify_saved(saved_current)
    assert not saved_current.verification_calls


def test_saved_verification_rejects_different_imported_method_source(saved_current, monkeypatch):
    original = verification.scientific.validate_capacity_cost_accounting.__module__
    substitute = saved_current.output.parent / "different-model.py"
    substitute.write_text("# Synthetic mismatched installed module source\n")
    monkeypatch.setattr(sys.modules[original], "__file__", str(substitute))
    with pytest.raises(ValueError, match="Imported model source differs"):
        _verify_saved(saved_current)
    assert not saved_current.verification_calls


def test_saved_verification_requires_recorded_runtime_beyond_python_family(saved_current):
    receipt = replay.read_object(saved_current.output / "receipt.json")
    family, patch = receipt["runtime"]["python"].rsplit(".", 1)
    receipt["runtime"]["python"] = f"{family}.{int(patch) + 1}"
    _pin_saved(saved_current, receipt)
    with pytest.raises(ValueError, match="recorded qualification runtime"):
        _verify_saved(saved_current)
    assert not saved_current.verification_calls


@pytest.mark.parametrize("tree", ["data/public", "data/derived", "reports"])
def test_verification_receipt_cannot_enter_the_verifier_scientific_trees(
    tmp_path, monkeypatch, tree
):
    monkeypatch.setattr(verification, "ROOT", tmp_path)
    target = tmp_path / tree / "new-verification.json"
    target.parent.mkdir(parents=True)
    with pytest.raises(ValueError, match="scientific data/report trees"):
        verification._write_receipt(target, {"status": "synthetic"}, ())
    assert not target.exists()


def test_verification_receipt_is_explicit_new_metadata_outside_protected_sources(tmp_path):
    protected = tmp_path / "protected"
    protected.mkdir()
    with pytest.raises(ValueError, match="new file outside"):
        verification._write_receipt(protected / "new.json", {}, (protected,))
    target = tmp_path / "verification.json"
    verification._write_receipt(target, {"status": "synthetic"}, (protected,))
    with pytest.raises(ValueError, match="new file outside"):
        verification._write_receipt(target, {"status": "replacement"}, (protected,))
    assert replay.read_object(target) == {"status": "synthetic"}


def test_offline_qualification_uses_exact_commit_and_retains_complete_new_outputs(
    retained: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = replay.tracked_snapshot(retained.root)
    called = _native_fixture(retained, monkeypatch)
    receipt = _qualify(retained)
    assert receipt["status"] == "retained_candidate_current_methods_qualified"
    assert called == [script for script, _ in replay.analysis_plan()]
    assert receipt["analysis_source_revision"] == retained.current
    assert receipt["previous_analysis_source_revision"] == retained.previous
    assert receipt["analysis_compatibility"]["nonruntime_pyproject_change"] is True
    assert receipt["native_report_count"] == 10
    assert receipt["verified_routing_files"] == len(_inventory(retained.routing))
    assert receipt["verified_previous_scientific_files"] == len(_inventory(retained.candidate))
    for name in replay.REPORT_NAMES:
        assert f"reports/national-analysis/{name}.json" in receipt["files"]
        sidecar = replay.read_object(
            retained.output / f"reports/national-analysis/{name}.candidate.json"
        )
        assert sidecar["replacement_freeze_approved"] is False
    assert receipt["source_acquisition_performed"] is False
    assert receipt["historical_scientific_replay_passed"] is False
    assert receipt["publication_performed"] is False
    assert receipt["source_checkout_and_retained_inputs_unchanged"] is True
    assert replay.tracked_snapshot(retained.root) == before
    assert _git(retained.root, "worktree", "list", "--porcelain").count("worktree ") == 1


@pytest.mark.parametrize("which", ["routing", "candidate"])
def test_receipt_identity_is_required_before_output(retained: SimpleNamespace, which: str) -> None:
    setattr(retained, f"{which}_pin", "0" * 64)
    with pytest.raises(ValueError, match="explicit SHA256 pin"):
        _qualify(retained)
    assert not retained.output.exists()


@pytest.mark.parametrize("which", ["routing", "candidate"])
def test_all_indexed_members_are_checked_including_unused_capture(
    retained: SimpleNamespace,
    which: str,
) -> None:
    directory = getattr(retained, which)
    (directory / "captures/unused-metadata.json").write_text("changed synthetic capture")
    with pytest.raises(ValueError, match=r"(inventory|Retained) (size|hash) mismatch"):
        _qualify(retained)
    assert not retained.output.exists()


def test_retained_symlink_is_rejected(retained: SimpleNamespace) -> None:
    path = retained.candidate / "captures/unused-metadata.json"
    original = path.read_bytes()
    external = retained.candidate.parent / "external.json"
    external.write_bytes(original)
    path.unlink()
    path.symlink_to(external)
    with pytest.raises(ValueError, match="symlink"):
        _qualify(retained)


def test_self_consistent_changed_route_still_fails_parent_lineage(
    retained: SimpleNamespace,
) -> None:
    _write(
        retained.candidate,
        "inputs/route-matrix.parquet",
        {"classification": "synthetic", "changed": True},
    )
    _repin(retained)
    with pytest.raises(ValueError, match="lineage changed"):
        _qualify(retained)


@pytest.mark.parametrize(
    "field", ["replacement_freeze_approved", "historical_scientific_replay_passed"]
)
def test_boundary_flags_cannot_be_promoted(retained: SimpleNamespace, field: str) -> None:
    path = retained.candidate / "receipt.json"
    receipt = replay.read_object(path)
    receipt[field] = True
    replay.write_json(path, receipt)
    retained.candidate_pin = replay.sha256(path)
    with pytest.raises(ValueError, match="boundary missing"):
        _qualify(retained)


def test_dirty_or_wrong_analysis_revision_fails_before_execution(retained: SimpleNamespace) -> None:
    (retained.root / "uncommitted.txt").write_text("synthetic uncommitted change")
    with pytest.raises(ValueError, match="clean and committed"):
        _qualify(retained)
    (retained.root / "uncommitted.txt").unlink()
    retained.current = retained.previous
    with pytest.raises(ValueError, match="explicit pin"):
        _qualify(retained)


@pytest.mark.parametrize(
    "path",
    ["uv.lock", ".python-version", "data/public/frozen.json", "reports/national-demand-cells.json"],
)
def test_frozen_evidence_cannot_change_between_analysis_revisions(
    retained: SimpleNamespace, path: str
) -> None:
    (retained.root / path).write_text("synthetic changed freeze")
    _git(retained.root, "add", ".")
    _git(retained.root, "commit", "--quiet", "-m", "Synthetic disallowed freeze change")
    retained.current = _git(retained.root, "rev-parse", "HEAD")
    with pytest.raises(ValueError, match="Frozen public inputs"):
        _qualify(retained)


def test_runtime_change_is_not_a_lint_policy_exception(retained: SimpleNamespace) -> None:
    path = retained.root / "pyproject.toml"
    path.write_text(
        path.read_text().replace("dependencies = []", 'dependencies = ["changed-runtime"]')
    )
    _git(retained.root, "add", ".")
    _git(retained.root, "commit", "--quiet", "-m", "Synthetic disallowed runtime change")
    retained.current = _git(retained.root, "rev-parse", "HEAD")
    with pytest.raises(ValueError, match="Runtime-relevant"):
        _qualify(retained)


def test_active_package_version_must_match_unchanged_lock(
    retained: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = importlib.metadata.version
    monkeypatch.setattr(
        importlib.metadata, "version", lambda name: "0.0.0" if name == "numpy" else original(name)
    )
    with pytest.raises(ValueError, match=r"Active scientific runtime version.*numpy"):
        _qualify(retained)
    assert not retained.output.exists()


def test_active_python_family_must_match_committed_pin(
    retained: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(qualification.sys, "version_info", (3, 13, 0))
    with pytest.raises(ValueError, match="Active Python family"):
        _qualify(retained)
    assert not retained.output.exists()


def test_historical_contract_recognition_is_not_current_qualification(
    retained: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _native_fixture(retained, monkeypatch, historical_method=True)
    with pytest.raises(ValueError, match="historical recognition is insufficient"):
        _qualify(retained)
    receipt = replay.read_object(retained.output / "receipt.json")
    assert receipt["status"] == "retained_candidate_qualification_failed"
    assert receipt["historical_scientific_replay_passed"] is False
    assert len(list((retained.output / "partial-reports").glob("*.json"))) == 11


def test_failed_stage_retains_only_new_partial_reports(
    retained: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _native_fixture(
        retained, monkeypatch, fail_script="materialize_treatment_delivery_scenarios.py"
    )
    with pytest.raises(RuntimeError, match="Synthetic native-stage failure"):
        _qualify(retained)
    receipt = replay.read_object(retained.output / "receipt.json")
    assert receipt["stages"][-1]["status"] == "failed"
    assert len(list((retained.output / "partial-reports").glob("*.json"))) == 6
    assert not (retained.output / "partial-reports/treatment-delivery-scenarios.json").exists()
    assert receipt["source_checkout_and_retained_inputs_unchanged"] is True


def test_unexpected_analysis_source_mutation_is_detected(
    retained: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _native_fixture(retained, monkeypatch, change_source=True)
    with pytest.raises(ValueError, match="outside its declared temporary reports"):
        _qualify(retained)
    assert (
        replay.read_object(retained.output / "receipt.json")["status"]
        == "retained_candidate_qualification_failed"
    )


def test_missing_current_method_boundary_is_rejected() -> None:
    with pytest.raises(ValueError, match="boundary is missing"):
        qualification.require_current_methods(
            {"status": "passed", "method_contracts": qualification.CURRENT_METHODS}
        )


@pytest.mark.parametrize("location", ["existing", "inside_inputs", "inside_repository"])
def test_output_cannot_overwrite_or_enter_protected_locations(
    retained: SimpleNamespace, location: str
) -> None:
    if location == "existing":
        retained.output.mkdir()
    elif location == "inside_inputs":
        retained.output = retained.routing / "new-result"
    else:
        retained.output = retained.root / "new-result"
    with pytest.raises(ValueError, match="Output must be a new directory outside"):
        _qualify(retained)
