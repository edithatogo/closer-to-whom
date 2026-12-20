"""Verify saved current-method outputs in place, without generating or adopting inputs."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts import check_national_scientific_outputs as scientific
from scripts import qualify_retained_scientific_candidate as qualification
from scripts import replay_scientific_input_candidate as replay

ROOT = Path(__file__).resolve().parents[1]
QUALIFIED_STATUS = "retained_candidate_current_methods_qualified"
BOUNDARIES = {
    "local_use_only": True,
    "historical_freeze_unchanged": True,
    "source_checkout_and_retained_inputs_unchanged": True,
    "replacement_freeze_approved": False,
    "historical_scientific_replay_passed": False,
    "complete_historical_make_check_passed": False,
    "publication_performed": False,
    "source_acquisition_performed": False,
}


def _require(condition: bool, message: str) -> None:
    qualification._require(condition, message)


def _snapshot(directory: Path) -> dict[str, dict[str, Any]]:
    """Observe original bytes, including supplemental metadata outside the pinned inventory."""
    paths = sorted(directory.rglob("*"))
    _require(not any(path.is_symlink() for path in paths), "Retained directory contains a symlink")
    return {
        path.relative_to(directory).as_posix(): {
            "bytes": path.stat().st_size,
            "sha256": replay.sha256(
                replay.safe_file(directory, path.relative_to(directory).as_posix())
            ),
        }
        for path in paths
        if path.is_file()
    }


def _current_receipt(directory: Path, expected_sha256: str) -> dict[str, Any]:
    qualification._pin(directory, expected_sha256)
    receipt = replay.read_object(replay.safe_file(directory, "receipt.json"))
    _require(
        receipt.get("schema_version") == "1.0.0" and receipt.get("status") == QUALIFIED_STATUS,
        "A successful current-method qualification receipt is required",
    )
    for field, expected in BOUNDARIES.items():
        _require(receipt.get(field) is expected, f"Current-candidate boundary missing: {field}")
    for field in (
        "routing_source_revision",
        "previous_analysis_source_revision",
        "analysis_source_revision",
    ):
        _require(
            re.fullmatch(r"[0-9a-f]{40}", str(receipt.get(field, ""))) is not None,
            f"Exact source revision missing: {field}",
        )
    _require(
        isinstance(receipt.get("candidate_id"), str) and bool(receipt["candidate_id"]),
        "Current receipt lacks its candidate identity",
    )
    qualification._verify_inventory(directory, receipt.get("files"))
    required = {
        *(f"inputs/{name}" for name in qualification.INPUT_NAMES),
        *(f"reports/{name}.json" for name in qualification.STAGE_REPORTS),
        *(f"input-stage-reports/{name}.json" for name in qualification.CAPTURED_STAGE_REPORTS),
        *(f"reports/national-analysis/{name}.json" for name in (*replay.REPORT_NAMES, "receipt")),
        *(f"reports/national-analysis/{name}.candidate.json" for name in replay.REPORT_NAMES),
        "parent-receipts/routing.json",
        "parent-receipts/previous-scientific.json",
        "stage-progress.json",
    }
    _require(required <= receipt["files"].keys(), "Current candidate lacks a required member")
    _require(
        receipt.get("native_report_count") == len(replay.REPORT_NAMES),
        "Current receipt does not declare all ten reports",
    )
    expected_stages = [script for script, _ in replay.analysis_plan()]
    stages = receipt.get("stages", [])
    _require(
        isinstance(stages, list)
        and all(isinstance(row, dict) for row in stages)
        and [row.get("name") for row in stages] == expected_stages
        and all(row.get("status") == "passed" for row in stages),
        "Current receipt lacks the complete successful analysis plan",
    )
    _require(
        json.loads(replay.safe_file(directory, "stage-progress.json").read_text()) == stages,
        "Retained stage progress differs from the qualification receipt",
    )
    for field in ("cross_report_validation", "source_binding_validation", "runtime"):
        _require(isinstance(receipt.get(field), dict), f"Recorded {field} is required")
    qualification.require_current_methods(receipt["cross_report_validation"])
    _require(
        receipt.get("source_binding_validation", {}).get("status") == "passed",
        "The recorded source-binding validation did not pass",
    )
    return receipt


def _parents(directory: Path, receipt: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Verify embedded receipt identities and lineage without claiming their full data inventories."""
    parents = []
    for name, field in (
        ("routing", "routing_receipt_sha256"),
        ("previous-scientific", "previous_candidate_receipt_sha256"),
    ):
        path = replay.safe_file(directory, f"parent-receipts/{name}.json")
        _require(
            replay.sha256(path) == receipt.get(field), f"Embedded {name} receipt hash mismatch"
        )
        parent = replay.read_object(path)
        _require(
            parent.get("schema_version") == "1.0.0"
            and parent.get("candidate_id") == receipt["candidate_id"],
            f"Embedded {name} receipt has a different candidate identity",
        )
        for flag in (
            "local_use_only",
            "historical_freeze_unchanged",
            "replacement_freeze_approved",
            "historical_scientific_replay_passed",
        ):
            _require(
                parent.get(flag) is BOUNDARIES[flag], f"Parent candidate boundary changed: {flag}"
            )
        parents.append(parent)
    routing, previous = parents
    _require(
        routing.get("status") == replay.EXPECTED_STATUS
        and routing.get("source_revision") == receipt["routing_source_revision"],
        "Embedded routing producer identity or status changed",
    )
    _require(
        previous.get("status") == qualification.COMPLETED_STATUS
        and previous.get("qualification") == "unqualified_candidate_evaluation"
        and previous.get("complete_historical_make_check_passed") is False
        and previous.get("source_revision") == receipt["previous_analysis_source_revision"]
        and previous.get("analysis_source_revision") == receipt["previous_analysis_source_revision"]
        and previous.get("routing_source_revision") == routing["source_revision"]
        and previous.get("routing_receipt_sha256") == receipt["routing_receipt_sha256"],
        "Embedded prior analysis and routing lineage do not match",
    )
    for name in ("source_binding_validation", "cross_report_validation"):
        _require(previous.get(name, {}).get("status") == "passed", f"Prior {name} did not pass")
    return routing, previous


def _consumed_inputs(
    directory: Path,
    receipt: dict[str, Any],
    routing: dict[str, Any],
    previous: dict[str, Any],
) -> dict[str, str]:
    mapping = {
        **{f"inputs/{name}": f"data/derived/{name}" for name in sorted(qualification.INPUT_NAMES)},
        **{f"reports/{name}.json": f"reports/{name}.json" for name in qualification.STAGE_REPORTS},
    }
    prior_files = previous.get("files", {})
    _require(isinstance(prior_files, dict), "Prior receipt lacks its input inventory")
    observed = {}
    for relative, destination in mapping.items():
        _require(
            receipt["files"][relative] == prior_files.get(relative),
            f"Consumed input differs from the embedded prior receipt: {relative}",
        )
        observed[destination] = replay.sha256(replay.safe_file(directory, relative))
    _require(
        receipt.get("copied_input_sha256") == observed,
        "The consumed input set differs from its recorded bindings",
    )
    for original, target in replay.REQUIRED_FILES.items():
        relative = f"inputs/{Path(target).name}" if target.startswith("data/derived/") else target
        _require(
            prior_files.get(relative) == routing.get("files", {}).get(original),
            f"Routing-to-scientific input lineage changed: {relative}",
        )
    for name in qualification.CAPTURED_STAGE_REPORTS:
        relative = f"input-stage-reports/{name}.json"
        _require(
            receipt["files"][relative] == prior_files.get(relative),
            f"Captured input-stage report differs from the prior receipt: {name}",
        )
    return observed


def _sidecars(directory: Path, candidate_id: str) -> None:
    for name in replay.REPORT_NAMES:
        relative = f"reports/national-analysis/{name}"
        sidecar = replay.read_object(replay.safe_file(directory, f"{relative}.candidate.json"))
        _require(
            sidecar.get("candidate_id") == candidate_id
            and sidecar.get("report_sha256")
            == replay.sha256(replay.safe_file(directory, f"{relative}.json"))
            and sidecar.get("qualification") == "unqualified_candidate_evaluation"
            and sidecar.get("replacement_freeze_approved") is False
            and sidecar.get("historical_scientific_replay_passed") is False,
            f"Candidate sidecar identity or boundary changed: {name}",
        )


def _analysis_source(
    source_root: Path, receipt: dict[str, Any], routing: dict[str, Any], previous: dict[str, Any]
) -> dict[str, str]:
    revision, compatibility = qualification.verify_analysis_revision(
        source_root,
        receipt["previous_analysis_source_revision"],
        receipt["analysis_source_revision"],
    )
    _require(
        compatibility == receipt.get("analysis_compatibility"),
        "Recorded analysis compatibility differs from the exact source commits",
    )
    _require(
        replay.sha256(
            replay.safe_file(source_root, "scripts/qualify_retained_scientific_candidate.py")
        )
        == receipt.get("qualifier_script_sha256"),
        "Recorded qualifier source differs from the analysis checkout",
    )
    for parent in (routing, previous):
        qualification._verify_producer_sources(
            source_root, parent["source_revision"], parent.get("protected_files")
        )
    runtime = qualification.verify_locked_runtime(source_root, revision)
    _require(
        all(
            receipt["runtime"].get(key) == value
            for key, value in runtime.items()
            if key != "executable"
        ),
        "Active runtime differs from the recorded qualification runtime",
    )
    return runtime


def _loaded_method_sources(source_root: Path) -> dict[str, str]:
    """Bind the imported model validators and their loaded package dependencies to the producer."""
    observed = {}
    for name, module in sorted(sys.modules.copy().items()):
        if name != "closer_to_whom" and not name.startswith("closer_to_whom."):
            continue
        suffix = "/__init__.py" if hasattr(module, "__path__") else ".py"
        relative = f"src/{name.replace('.', '/')}{suffix}"
        loaded_path = getattr(module, "__file__", None)
        _require(isinstance(loaded_path, str), f"Imported model source is unavailable: {name}")
        digest = replay.sha256(Path(loaded_path))
        _require(
            digest == replay.sha256(replay.safe_file(source_root, relative)),
            f"Imported model source differs from the analysis checkout: {name}",
        )
        observed[relative] = digest
    return observed


def verify(candidate_dir: Path, *, receipt_sha256: str, source_root: Path) -> dict[str, Any]:
    """Check a pinned saved qualification without running generators or writing its sources."""
    receipt = _current_receipt(candidate_dir, receipt_sha256)
    candidate_before = _snapshot(candidate_dir)
    source_before = replay.tracked_snapshot(source_root)
    try:
        routing, previous = _parents(candidate_dir, receipt)
        inputs = _consumed_inputs(candidate_dir, receipt, routing, previous)
        _sidecars(candidate_dir, receipt["candidate_id"])
        runtime = _analysis_source(source_root, receipt, routing, previous)
        method_sources = _loaded_method_sources(source_root)
        validation = scientific.validate(
            report_dir=candidate_dir / "reports/national-analysis",
            source_root=source_root,
            allow_historical=False,
        )
        qualification.require_current_methods(validation)
        source_bindings = replay.verify_source_bindings(
            source_root,
            input_dir=candidate_dir / "inputs",
            reports_root=candidate_dir / "reports",
        )
        _require(source_bindings.get("status") == "passed", "Retained source bindings failed")
        _require(
            _loaded_method_sources(source_root) == method_sources,
            "Imported model source set changed during verification",
        )
    finally:
        qualification._pin(candidate_dir, receipt_sha256)
        _require(_snapshot(candidate_dir) == candidate_before, "Retained candidate bytes changed")
        replay.verify_tracked_snapshot(source_root, source_before)
        _require(
            not qualification._git(source_root, "status", "--porcelain").strip(),
            "Analysis checkout is not clean after verification",
        )
        _require(
            qualification._git(source_root, "rev-parse", "HEAD").decode().strip()
            == receipt["analysis_source_revision"],
            "Analysis source revision changed",
        )
    return {
        "schema_version": "1.0.0",
        "status": "retained_current_candidate_verified_without_regeneration",
        "verified_at_utc": datetime.now(UTC).isoformat(),
        "candidate_id": receipt["candidate_id"],
        "qualification_receipt_sha256": receipt_sha256,
        "analysis_source_revision": receipt["analysis_source_revision"],
        "previous_analysis_source_revision": receipt["previous_analysis_source_revision"],
        "routing_source_revision": receipt["routing_source_revision"],
        "verifier_script_sha256": replay.sha256(Path(__file__)),
        "verification_helper_sha256": {
            path: replay.sha256(ROOT / path)
            for path in (
                "scripts/check_national_scientific_outputs.py",
                "scripts/replay_scientific_input_candidate.py",
                "scripts/qualify_retained_scientific_candidate.py",
            )
        },
        "runtime": runtime,
        "recorded_runtime_matched_except_executable_path": True,
        "imported_model_source_sha256": method_sources,
        "verified_current_members": len(receipt["files"]),
        "verified_current_bytes": sum(row["bytes"] for row in receipt["files"].values()),
        "verified_native_reports": len(replay.REPORT_NAMES),
        "verified_candidate_sidecars": len(replay.REPORT_NAMES),
        "verified_consumed_input_bindings": len(inputs),
        "embedded_parent_receipts_verified": {
            "routing": receipt["routing_receipt_sha256"],
            "previous_scientific": receipt["previous_candidate_receipt_sha256"],
        },
        "full_parent_inventory_reverification": False,
        "parent_verification_scope": "Embedded receipt identities, producer sources and consumed input lineage only; unused parent data members were not supplied or reverified.",
        "unindexed_members_preserved_not_scientifically_validated": sorted(
            candidate_before.keys() - receipt["files"].keys() - {"receipt.json"}
        ),
        "cross_report_validation": validation,
        "source_binding_validation": source_bindings,
        "source_checkout_and_retained_inputs_unchanged": True,
        "generators_executed": False,
        "data_import_performed": False,
        "source_acquisition_performed": False,
        "historical_scientific_replay_passed": False,
        "replacement_freeze_approved": False,
        "publication_performed": False,
        "claim_boundary": "Read-only integrity and current-contract verification of a previously qualified candidate. This is not a new analysis, full parent-data revalidation, historical frozen-input replay, freeze adoption, publication, empirical qualification or operational recommendation.",
    }


def _write_receipt(path: Path, result: dict[str, Any], protected: tuple[Path, ...]) -> None:
    protected = (*protected, ROOT / "data/public", ROOT / "data/derived", ROOT / "reports")
    _require(
        not path.exists()
        and not path.is_symlink()
        and all(not path.resolve().is_relative_to(root.resolve()) for root in protected),
        "Verification receipt must be a new file outside the candidate, analysis source and scientific data/report trees",
    )
    with path.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--receipt-sha256", required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    try:
        result = verify(
            args.candidate_dir, receipt_sha256=args.receipt_sha256, source_root=args.source_root
        )
        if args.receipt is not None:
            _write_receipt(args.receipt, result, (args.candidate_dir, args.source_root))
    except (ValueError, TypeError, OSError, KeyError, subprocess.CalledProcessError) as error:
        print(
            json.dumps(
                {
                    "status": "retained_current_candidate_verification_failed",
                    "failure_type": type(error).__name__,
                    "failure_message": str(error),
                },
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        return 1
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
