"""Qualify current methods offline against explicitly pinned retained candidate inputs."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import os
import platform
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts import replay_scientific_input_candidate as replay

ROOT = Path(__file__).resolve().parents[1]
COMPLETED_STATUS = "candidate_scientific_reports_materialized_and_validated"
CURRENT_METHODS = {
    "capacity_cost_accounting": "current_v1_1_distinct_reimbursement_and_incomplete_perspectives",
    "source_bound_frontier": "current_v1_1_source_bound_partial_resource_frontier",
    "treatment_product_constraints": "current_v1_1_source_product_constraints_not_course_estimates",
}
INPUT_NAMES = {
    Path(destination).name
    for destination in replay.REQUIRED_FILES.values()
    if destination.startswith("data/derived/")
} | {
    "national-demand-cells.parquet",
    "sa2-demographic-allocation.parquet",
    "sa2-deprivation.parquet",
    "sa2-ethnicity.parquet",
    "sa2-rurality.parquet",
    "sa2-vehicle-access.parquet",
}
STAGE_REPORTS = (
    "sa2-census-stratifiers",
    "sa2-deprivation",
    "sa2-rurality",
    "national-demand-cells",
    "national-demand-calibration",
    "travel-cost-parameters",
)
CAPTURED_STAGE_REPORTS = STAGE_REPORTS[:4]
FROZEN_PATHS = ("data/public", "reports", "uv.lock", ".python-version", "compose.osrm.yaml")
RUNTIME_PACKAGES = ("numpy", "scipy", "polars", "pyarrow", "pydantic", "pydantic-core", "PyYAML")
MUTABLE_WORKTREE_REPORTS = {
    *(f"reports/{name}.json" for name in STAGE_REPORTS),
    *(f"reports/national-analysis/{name}.json" for name in (*replay.REPORT_NAMES, "receipt")),
}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _git(root: Path, *arguments: str) -> bytes:
    return subprocess.run(
        ["git", *arguments],
        cwd=root,
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
    ).stdout


def _pin(directory: Path, expected: str) -> str:
    _require(re.fullmatch(r"[0-9a-f]{64}", expected) is not None, "Receipt pin must be a SHA256")
    observed = replay.sha256(replay.safe_file(directory, "receipt.json"))
    _require(observed == expected, "Retained receipt does not match its explicit SHA256 pin")
    return observed


def _verify_inventory(directory: Path, files: Any) -> None:
    _require(isinstance(files, dict) and bool(files), "A complete retained inventory is required")
    for relative, record in files.items():
        _require(
            isinstance(relative, str) and isinstance(record, dict), "Invalid retained inventory"
        )
        path = replay.safe_file(directory, relative)
        _require(type(record.get("bytes")) is int and record["bytes"] >= 0, "Invalid retained size")
        _require(path.stat().st_size == record["bytes"], f"Retained size mismatch: {relative}")
        _require(
            re.fullmatch(r"[0-9a-f]{64}", str(record.get("sha256"))) is not None
            and replay.sha256(path) == record["sha256"],
            f"Retained hash mismatch: {relative}",
        )


def validate_completed_candidate(
    directory: Path, expected_sha256: str, routing: dict[str, Any], routing_sha256: str
) -> dict[str, Any]:
    """Verify every completed-candidate member and its exact routing lineage."""
    _pin(directory, expected_sha256)
    receipt = replay.read_object(replay.safe_file(directory, "receipt.json"))
    _require(receipt.get("schema_version") == "1.0.0", "Unsupported completed-candidate schema")
    _require(
        receipt.get("status") == COMPLETED_STATUS, "A completed scientific candidate is required"
    )
    for name, expected in {
        "local_use_only": True,
        "historical_freeze_unchanged": True,
        "historical_scientific_replay_passed": False,
        "replacement_freeze_approved": False,
        "complete_historical_make_check_passed": False,
    }.items():
        _require(receipt.get(name) is expected, f"Completed-candidate boundary missing: {name}")
    _require(
        receipt.get("qualification") == "unqualified_candidate_evaluation",
        "Completed candidate must retain its unapproved qualification state",
    )
    revision = receipt.get("analysis_source_revision")
    _require(
        isinstance(revision, str)
        and re.fullmatch(r"[0-9a-f]{40}", revision) is not None
        and revision == receipt.get("source_revision"),
        "Completed candidate lacks an exact analysis revision",
    )
    _require(
        receipt.get("candidate_id") == routing["candidate_id"]
        and receipt.get("routing_source_revision") == routing["source_revision"]
        and receipt.get("routing_receipt_sha256") == routing_sha256,
        "Completed candidate and routing lineage do not match",
    )
    for name in ("source_binding_validation", "cross_report_validation"):
        _require(receipt.get(name, {}).get("status") == "passed", f"Prior {name} did not pass")
    files = receipt.get("files")
    _verify_inventory(directory, files)
    required = {
        *(f"inputs/{name}" for name in INPUT_NAMES),
        *(f"reports/{name}.json" for name in STAGE_REPORTS),
        *(f"input-stage-reports/{name}.json" for name in CAPTURED_STAGE_REPORTS),
        *(f"reports/national-analysis/{name}.json" for name in (*replay.REPORT_NAMES, "receipt")),
    }
    _require(
        required <= files.keys(),
        "Completed candidate is missing required retained inputs or reports",
    )
    for original, target in replay.REQUIRED_FILES.items():
        candidate_path = (
            f"inputs/{Path(target).name}" if target.startswith("data/derived/") else target
        )
        _require(
            files[candidate_path]["sha256"] == routing["files"][original]["sha256"]
            and files[candidate_path]["bytes"] == routing["files"][original]["bytes"],
            f"Routing-to-scientific input lineage changed: {candidate_path}",
        )
    return receipt


def _verify_producer_sources(root: Path, revision: str, protected: Any) -> None:
    _require(isinstance(protected, dict) and bool(protected), "Prior source inventory is required")
    _git(root, "cat-file", "-e", f"{revision}^{{commit}}")
    for relative, expected in protected.items():
        replay.receipt_path(relative)
        content = _git(root, "cat-file", "blob", f"{revision}:{relative}")
        _require(
            hashlib.sha256(content).hexdigest() == expected,
            f"Recorded producer source mismatch: {relative}",
        )


def _tree(root: Path, revision: str) -> dict[str, str]:
    return {
        name.decode(): metadata.decode().split()[2]
        for entry in _git(root, "ls-tree", "-rz", revision).split(b"\0")
        if entry
        for metadata, name in (entry.split(b"\t", 1),)
    }


def verify_locked_runtime(root: Path, revision: str) -> dict[str, str]:
    """Require the active scientific interpreter and packages to match committed runtime pins."""
    python_pin = _git(root, "cat-file", "blob", f"{revision}:.python-version").decode().strip()
    family = python_pin.split(".")[:2]
    _require(
        len(family) == 2
        and all(part.isdecimal() for part in family)
        and tuple(map(int, family)) == sys.version_info[:2],
        "Active Python family does not match committed .python-version",
    )
    lock = tomllib.loads(_git(root, "cat-file", "blob", f"{revision}:uv.lock").decode())
    observed = {}
    for name in RUNTIME_PACKAGES:
        versions = {
            row["version"]
            for row in lock.get("package", [])
            if row.get("name", "").casefold() == name.casefold() and "version" in row
        }
        try:
            installed = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError as error:
            raise ValueError(f"Required scientific runtime package is missing: {name}") from error
        _require(
            len(versions) == 1 and installed in versions,
            f"Active scientific runtime version does not match uv.lock: {name}",
        )
        observed[name] = installed
    return {
        "python": platform.python_version(),
        "python_family_pin": python_pin,
        "executable": sys.executable,
        "implementation": platform.python_implementation(),
        **observed,
    }


def verify_analysis_revision(
    root: Path, prior: str, expected_revision: str | None
) -> tuple[str, dict[str, Any]]:
    """Keep frozen evidence and runtime tables fixed while reporting allowed code/policy changes."""
    revision = _git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    _require(
        not _git(root, "status", "--porcelain").strip(),
        "Analysis checkout must be clean and committed",
    )
    if expected_revision is not None:
        _require(
            expected_revision == revision, "Current analysis revision differs from its explicit pin"
        )
    changed_frozen = _git(root, "diff", "--name-only", "-z", prior, revision, "--", *FROZEN_PATHS)
    _require(
        not changed_frozen, "Frozen public inputs, historical reports or locked runtime changed"
    )
    runtime_tables = []
    project_hashes = {}
    for name, commit in (("previous", prior), ("current", revision)):
        raw = _git(root, "cat-file", "blob", f"{commit}:pyproject.toml")
        parsed = tomllib.loads(raw.decode())
        tables = {key: parsed.get(key) for key in ("project", "build-system", "dependency-groups")}
        tables["tool.uv"] = parsed.get("tool", {}).get("uv")
        runtime_tables.append(tables)
        project_hashes[name] = hashlib.sha256(raw).hexdigest()
    _require(runtime_tables[0] == runtime_tables[1], "Runtime-relevant pyproject tables changed")
    before, after = _tree(root, prior), _tree(root, revision)
    changes = [
        {"path": path, "previous_git_blob": before.get(path), "current_git_blob": after.get(path)}
        for path in sorted(before.keys() | after.keys())
        if before.get(path) != after.get(path)
    ]
    return revision, {
        "frozen_paths_unchanged": list(FROZEN_PATHS),
        "runtime_tables_unchanged": ["project", "build-system", "dependency-groups", "tool.uv"],
        "pyproject_sha256": project_hashes,
        "nonruntime_pyproject_change": project_hashes["previous"] != project_hashes["current"],
        "source_changes": changes,
    }


def copy_verified_inputs(
    candidate: Path, worktree: Path, output: Path, files: dict[str, Any]
) -> dict[str, str]:
    """Seed only receipt-bound Parquets and captured input-stage reports, never fresh sources."""
    mapping = {
        **{f"inputs/{name}": f"data/derived/{name}" for name in sorted(INPUT_NAMES)},
        **{f"reports/{name}.json": f"reports/{name}.json" for name in STAGE_REPORTS},
    }
    copied = {}
    for relative, destination in mapping.items():
        target = worktree / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(replay.safe_file(candidate, relative), target)
        _require(
            replay.sha256(target) == files[relative]["sha256"], f"Input copy changed: {relative}"
        )
        copied[destination] = files[relative]["sha256"]
    for name in CAPTURED_STAGE_REPORTS:
        relative = f"input-stage-reports/{name}.json"
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(replay.safe_file(candidate, relative), target)
        _require(
            replay.sha256(target) == files[relative]["sha256"], "Captured stage report copy changed"
        )
    return copied


def require_current_methods(validation: dict[str, Any]) -> None:
    """Do not promote recognition of historical report bytes to current method qualification."""
    _require(validation.get("status") == "passed", "Current cross-report validation failed")
    methods = validation.get("method_contracts", {})
    _require(
        all(methods.get(name) == status for name, status in CURRENT_METHODS.items()),
        "All three current method contracts must pass; historical recognition is insufficient",
    )
    _require(
        validation.get("historical_recognition_qualifies_current_methods") is False,
        "Historical-recognition qualification boundary is missing",
    )


def _verify_worktree_sources(worktree: Path, before: dict[str, str]) -> None:
    after = replay.tracked_snapshot(worktree)
    _require(
        {key: value for key, value in before.items() if key not in MUTABLE_WORKTREE_REPORTS}
        == {key: value for key, value in after.items() if key not in MUTABLE_WORKTREE_REPORTS},
        "Analysis execution changed tracked source outside its declared temporary reports",
    )


def _retain_partial_reports(worktree: Path, output: Path) -> None:
    for name in (*replay.REPORT_NAMES, "receipt"):
        relative = f"reports/national-analysis/{name}.json"
        if (worktree / relative).exists():
            source = replay.safe_file(worktree, relative)
            target = output / "partial-reports" / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)


@contextmanager
def _offline_worktree(root: Path, revision: str) -> Iterator[Path]:
    """Keep the reused worktree helper and its children from lazy-fetching Git objects."""
    previous = os.environ.get("GIT_NO_LAZY_FETCH")
    os.environ["GIT_NO_LAZY_FETCH"] = "1"
    try:
        with replay.detached_worktree(root, revision) as worktree:
            yield worktree
    finally:
        if previous is None:
            os.environ.pop("GIT_NO_LAZY_FETCH", None)
        else:
            os.environ["GIT_NO_LAZY_FETCH"] = previous


def qualify(
    routing_dir: Path,
    candidate_dir: Path,
    output: Path,
    *,
    routing_receipt_sha256: str,
    candidate_receipt_sha256: str,
    expected_analysis_revision: str | None = None,
    root: Path = ROOT,
) -> dict[str, Any]:
    """Run the existing report plan on retained inputs with separate current-method acceptance."""
    routing_digest = _pin(routing_dir, routing_receipt_sha256)
    routing = replay.validate_routing_receipt(routing_dir)
    candidate = validate_completed_candidate(
        candidate_dir, candidate_receipt_sha256, routing, routing_digest
    )
    previous = candidate["analysis_source_revision"]
    _verify_producer_sources(root, routing["source_revision"], routing["protected_files"])
    _verify_producer_sources(root, previous, candidate.get("protected_files"))
    revision, compatibility = verify_analysis_revision(root, previous, expected_analysis_revision)
    runtime = verify_locked_runtime(root, revision)
    _require(
        not output.exists()
        and not output.is_symlink()
        and all(
            not output.resolve().is_relative_to(path.resolve())
            for path in (root, routing_dir, candidate_dir)
        ),
        "Output must be a new directory outside the repository and both retained input directories",
    )
    protected = replay.tracked_snapshot(root)
    output.mkdir(parents=True)
    logs = output / "logs"
    logs.mkdir()
    stages: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        "schema_version": "1.0.0",
        "status": "retained_candidate_qualification_failed",
        "candidate_id": candidate["candidate_id"],
        "routing_source_revision": routing["source_revision"],
        "previous_analysis_source_revision": previous,
        "analysis_source_revision": revision,
        "qualifier_script_sha256": replay.sha256(Path(__file__)),
        "routing_receipt_sha256": routing_digest,
        "previous_candidate_receipt_sha256": candidate_receipt_sha256,
        "verified_routing_files": len(routing["files"]),
        "verified_previous_scientific_files": len(candidate["files"]),
        "analysis_compatibility": compatibility,
        "started_at_utc": datetime.now(UTC).isoformat(),
        "runtime": runtime,
        "local_use_only": True,
        "replacement_freeze_approved": False,
        "historical_scientific_replay_passed": False,
        "complete_historical_make_check_passed": False,
        "publication_performed": False,
        "source_acquisition_performed": False,
        "stages": stages,
        "claim_boundary": (
            "Offline evaluation of current methods on an already retained candidate. "
            "No original scientific replay, replacement freeze, empirical parameter qualification, "
            "clinical or operational authority, publication, or policy recommendation is established."
        ),
    }
    try:
        for directory, name, expected in (
            (routing_dir, "routing", routing_digest),
            (candidate_dir, "previous-scientific", candidate_receipt_sha256),
        ):
            target = output / "parent-receipts" / f"{name}.json"
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(replay.safe_file(directory, "receipt.json"), target)
            _require(replay.sha256(target) == expected, "Copied parent receipt changed")
        with _offline_worktree(root, revision) as worktree:
            initial_sources = replay.tracked_snapshot(worktree)
            for name in (*replay.REPORT_NAMES, "receipt"):
                (worktree / f"reports/national-analysis/{name}.json").unlink(missing_ok=True)
            try:
                copied = copy_verified_inputs(candidate_dir, worktree, output, candidate["files"])
                result["copied_input_sha256"] = copied
                for script, arguments in replay.analysis_plan():
                    replay.begin_stage(stages, script, output)
                    replay.python_command(
                        worktree, script, list(arguments), logs / f"{Path(script).stem}.log"
                    )
                    replay.finish_stage(stages, output)
                validation = replay.read_cross_report_validation(
                    logs / "check_national_scientific_outputs.log"
                )
                result["cross_report_validation"] = validation
                require_current_methods(validation)
                result["source_binding_validation"] = replay.verify_source_bindings(worktree)
                _require(
                    result["source_binding_validation"].get("status") == "passed",
                    "Source bindings failed",
                )
                for relative, expected in copied.items():
                    _require(
                        replay.sha256(replay.safe_file(worktree, relative)) == expected,
                        "Analysis changed a retained input",
                    )
                _verify_worktree_sources(worktree, initial_sources)
                result["files"] = replay.retain_outputs(worktree, output, candidate["candidate_id"])
                result["native_report_count"] = len(replay.REPORT_NAMES)
                result["status"] = "retained_candidate_current_methods_qualified"
            except Exception:
                if stages and stages[-1]["status"] == "running":
                    stages[-1]["status"] = "failed"
                    stages[-1]["finished_at_utc"] = datetime.now(UTC).isoformat()
                    replay.write_json(output / "stage-progress.json", stages)
                _retain_partial_reports(worktree, output)
                raise
    except Exception as error:
        result["status"] = "retained_candidate_qualification_failed"
        result["failure_type"] = type(error).__name__
        result["failure_message"] = str(error)
        raise
    finally:
        try:
            replay.verify_tracked_snapshot(root, protected)
            _require(
                _git(root, "rev-parse", "HEAD").decode().strip() == revision,
                "Invoking source revision changed",
            )
            _pin(routing_dir, routing_digest)
            _pin(candidate_dir, candidate_receipt_sha256)
            _verify_inventory(routing_dir, routing["files"])
            _verify_inventory(candidate_dir, candidate["files"])
            result["source_checkout_and_retained_inputs_unchanged"] = True
            result["historical_freeze_unchanged"] = True
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            result["status"] = "retained_candidate_qualification_failed"
            result["source_checkout_and_retained_inputs_unchanged"] = False
            result["preservation_failure"] = str(error)
            raise
        finally:
            result["finished_at_utc"] = datetime.now(UTC).isoformat()
            result["files"] = {
                path.relative_to(output).as_posix(): {
                    "bytes": path.stat().st_size,
                    "sha256": replay.sha256(path),
                }
                for path in sorted(output.rglob("*"))
                if path.is_file() and path != output / "receipt.json"
            }
            replay.write_json(output / "receipt.json", result)
    return result


def main() -> int:
    """Require known receipt identities and retain a new, local-only qualification artifact."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routing-dir", type=Path, required=True)
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--routing-receipt-sha256", required=True)
    parser.add_argument("--candidate-receipt-sha256", required=True)
    parser.add_argument("--expected-analysis-revision")
    args = parser.parse_args()
    result = qualify(
        args.routing_dir.resolve(),
        args.candidate_dir.resolve(),
        args.output.resolve(),
        routing_receipt_sha256=args.routing_receipt_sha256,
        candidate_receipt_sha256=args.candidate_receipt_sha256,
        expected_analysis_revision=args.expected_analysis_revision,
    )
    print(f"{result['status']}: {args.output / 'receipt.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
