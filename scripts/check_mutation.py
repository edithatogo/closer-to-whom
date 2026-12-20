"""Bound a native pytest-gremlins cohort and qualify its complete JSON report."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
from collections import Counter
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_MUTANTS = 100
MINIMUM_KILL_PERCENT = 80
STATUSES = ("zapped", "survived", "timeout", "error", "pardoned")
INPUT_PATHS = (
    "pyproject.toml",
    "uv.lock",
    "scripts/check_mutation.py",
    "tests/unit/test_optimisation.py",
    "tests/property/test_optimisation_metamorphic.py",
    "tests/mutation/test_controls.py",
)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(target: Path, operators: str) -> dict:
    """Use the pinned engine's public instrumenter; do not execute or implement mutations."""
    if version("pytest-gremlins") != "1.16.1":
        raise ValueError("Qualify a new pytest-gremlins version before changing this cohort")

    from pytest_gremlins.instrumentation import transform_source
    from pytest_gremlins.operators import ArithmeticOperator, ComparisonOperator

    available = {"comparison": ComparisonOperator, "arithmetic": ArithmeticOperator}
    selected = operators.split(",")
    target = target.resolve()
    gremlins, _tree = transform_source(
        target.read_text(encoding="utf-8"), str(target), [available[name]() for name in selected]
    )
    if not 0 < len(gremlins) <= MAX_MUTANTS:
        raise ValueError(f"Expected 1-{MAX_MUTANTS} mutants, generated {len(gremlins)}")
    if any(item.pardoned for item in gremlins):
        raise ValueError("The initial cohort permits no pardons")
    return {
        "target": str(target),
        "source_sha256": _digest(target),
        "python": platform.python_version(),
        "tools": {
            name: version(name) for name in ("pytest-gremlins", "pytest", "coverage", "hypothesis")
        },
        "operators": selected,
        "maximum_mutants": MAX_MUTANTS,
        "gremlins": [
            {"id": item.gremlin_id, "line": item.line_number, "operator": item.operator_name}
            for item in gremlins
        ],
        "inputs_sha256": {path: _digest(ROOT / path) for path in INPUT_PATHS},
    }


def qualify(declared: dict, report: dict, *, expected: str = "cohort") -> dict:
    """Count genuine kills against every generated mutant; unknown outcomes fail closed."""
    results = report["results"]
    summary = report["summary"]
    ids = [item["gremlin_id"] for item in results]
    declared_ids = [item["id"] for item in declared["gremlins"]]
    generated = set(declared_ids)
    failures: list[str] = []
    if len(declared_ids) != len(generated):
        failures.append("declared mutant identifiers must be unique")
    if not 0 < len(generated) <= MAX_MUTANTS:
        failures.append("invalid generated mutant count")
    if len(ids) != len(set(ids)) or set(ids) != generated:
        failures.append("report does not contain every generated mutant exactly once")
    counts = Counter(item["status"] for item in results)
    if set(counts) - set(STATUSES):
        failures.append("unknown mutation outcome")
    if summary.get("total") != len(results) or any(
        summary.get(status) != counts[status] for status in STATUSES
    ):
        failures.append("native summary differs from individual results")
    if counts["timeout"] or counts["error"] or counts["pardoned"] or report.get("skipped_files"):
        failures.append("timeouts, errors, pardons, and skipped files are not qualified")
    if any(item["file_path"] != declared["target"] for item in results):
        failures.append("report target differs from the declared cohort")
    target = Path(declared["target"])
    if _digest(target) != declared["source_sha256"]:
        failures.append("target source changed after inventory")
    bindings = declared.get("inputs_sha256")
    if (
        not isinstance(bindings, dict)
        or set(bindings) != set(INPUT_PATHS)
        or any(
            not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
            for digest in bindings.values()
        )
    ):
        failures.append("inventory requires the exact input path set and valid SHA-256 digests")
    elif any(_digest(ROOT / path) != bindings[path] for path in INPUT_PATHS):
        failures.append("test, configuration, lock, or gate source changed after inventory")
    genuine_kills = sum(
        item["status"] == "zapped" and item.get("killing_test") not in (None, "", "<collection>")
        for item in results
    )
    if genuine_kills != counts["zapped"]:
        failures.append("a claimed kill has no executing test")
    percent = 100 * genuine_kills / len(generated) if generated else 0.0
    if expected == "cohort" and percent < MINIMUM_KILL_PERCENT:
        failures.append(f"genuine kill percentage is below {MINIMUM_KILL_PERCENT}")
    if expected == "killed-control" and (genuine_kills != 2 or counts["survived"]):
        failures.append("known boundary control must kill both comparison mutants")
    if expected == "survivor-control" and (genuine_kills != 1 or counts["survived"] != 1):
        failures.append("weak control must expose one survivor and kill the reversed comparison")
    return {
        "qualified": not failures,
        "failures": failures,
        "expected": expected,
        "generated": len(generated),
        "counts": {status: counts[status] for status in STATUSES},
        "genuine_kills": genuine_kills,
        "denominator": len(generated),
        "kill_percent": percent,
        "minimum_kill_percent": MINIMUM_KILL_PERCENT if expected == "cohort" else None,
        "uncovered": sum(
            not item.get("selected_tests") and item["status"] == "survived" for item in results
        ),
        "excluded_from_cohort": ["boolean", "boundary", "return", "all other source modules"],
        "equivalent_or_pardoned_excluded_from_denominator": 0,
        "survivors": [item for item in results if item["status"] == "survived"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    before = commands.add_parser("inventory")
    before.add_argument("--target", required=True, type=Path)
    before.add_argument("--operators", default="comparison,arithmetic")
    before.add_argument("--output", required=True, type=Path)
    after = commands.add_parser("report")
    after.add_argument("--inventory", required=True, type=Path)
    after.add_argument("--report", required=True, type=Path)
    after.add_argument("--output", required=True, type=Path)
    after.add_argument(
        "--expected", choices=["cohort", "killed-control", "survivor-control"], default="cohort"
    )
    args = parser.parse_args()
    if args.command == "inventory":
        result = inventory(args.target, args.operators)
    else:
        result = qualify(
            json.loads(args.inventory.read_text(encoding="utf-8")),
            json.loads(args.report.read_text(encoding="utf-8")),
            expected=args.expected,
        )
        result["inventory_sha256"] = _digest(args.inventory)
        result["native_report_sha256"] = _digest(args.report)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(result if args.command == "report" else {"generated": len(result["gremlins"])})
    )
    return 0 if result.get("qualified", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
