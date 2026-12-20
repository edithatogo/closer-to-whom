#!/usr/bin/env python3
"""Check or restore the exact, locally authorised scientific validation inputs."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path("data/public/scientific-inputs-manifest.json")
NAMES = frozenset(
    {
        "national-demand-cells.parquet",
        "route-matrix.parquet",
        "sa2-ethnicity.parquet",
        "sa2-vehicle-access.parquet",
    }
)


def _repository_path(root: Path, value: str) -> Path:
    path = root / value
    if Path(value).is_absolute() or "\\" in value or ".." in Path(value).parts:
        raise ValueError(f"Manifest path must stay inside the repository: {value}")
    path.resolve().relative_to(root.resolve())
    return path


def load_manifest(root: Path = ROOT) -> list[dict[str, Any]]:
    """Verify that every pin agrees with its committed scientific report."""
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    if (
        manifest.get("schema_version") != "1.0.0"
        or manifest.get("local_use_only") is not True
        or manifest.get("redistribution_allowed") is not False
    ):
        raise ValueError("Scientific input manifest must retain the local-use-only boundary")
    for field in ("authorization_receipt", "input_freeze"):
        if not _repository_path(root, manifest[field]).is_file():
            raise ValueError(f"Scientific input manifest references a missing {field}")
    entries = manifest["files"]
    if len(entries) != len(NAMES) or {item["name"] for item in entries} != NAMES:
        raise ValueError("Scientific input manifest must identify exactly the four approved files")
    for item in entries:
        expected = item["sha256"]
        if not isinstance(expected, str) or re.fullmatch(r"[0-9a-f]{64}", expected) is None:
            raise ValueError(f"Invalid SHA256 for {item['name']}")
        if not item["hash_evidence"]:
            raise ValueError(f"Missing committed hash evidence for {item['name']}")
        for reference in item["hash_evidence"]:
            report = _repository_path(root, reference["path"])
            value = json.loads(report.read_text(encoding="utf-8"))
            for key in reference["keys"]:
                value = value[key]
            if value != expected:
                raise ValueError(
                    f"Manifest SHA256 disagrees with {reference['path']}: {item['name']}"
                )
    return entries


def _read_verified(path: Path, expected: str) -> tuple[bytes | None, str | None]:
    description = f"{path} (expected SHA256 {expected})"
    if path.is_symlink():
        return None, f"Symlink refused: {description}"
    if not path.is_file():
        return None, f"Missing or non-regular file: {description}"
    try:
        payload = path.read_bytes()
    except OSError as error:
        return None, f"Cannot read {description}: {error}"
    actual = hashlib.sha256(payload).hexdigest()
    if actual != expected:
        return None, f"SHA256 mismatch: {description}; observed {actual}"
    return payload, None


def _destination(root: Path) -> Path:
    for path in (root / "data", root / "data/derived"):
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError(f"Restore destination must be a real directory: {path}")
    return root / "data/derived"


def check_inputs(entries: list[dict[str, Any]], root: Path = ROOT) -> list[str]:
    """Return every missing or mismatched file, with its expected digest."""
    destination = _destination(root)
    failures = []
    for item in entries:
        _, failure = _read_verified(destination / item["name"], item["sha256"])
        if failure:
            failures.append(failure)
    return failures


def _bundle_bytes(source: Path, entries: list[dict[str, Any]]) -> dict[str, bytes]:
    if source.is_symlink() or not source.is_dir():
        raise ValueError(f"Bundle must be a directory containing the four approved files: {source}")
    unexpected = {path.name for path in source.iterdir()} - NAMES
    failures = [f"Unexpected bundle entries: {sorted(unexpected)}"] if unexpected else []
    payloads = {}
    for item in entries:
        payload, failure = _read_verified(source / item["name"], item["sha256"])
        if failure:
            failures.append(failure)
        elif payload is not None:
            payloads[item["name"]] = payload
    if failures:
        raise ValueError("\n".join(failures))
    return payloads


def restore_inputs(
    source: Path, entries: list[dict[str, Any]], root: Path = ROOT
) -> dict[str, Any]:
    """Validate the complete bundle before creating any missing destination file."""
    payloads = _bundle_bytes(source, entries)
    destination = _destination(root)
    retained = []
    failures = []
    for item in entries:
        path = destination / item["name"]
        if path.exists() or path.is_symlink():
            _, failure = _read_verified(path, item["sha256"])
            if failure:
                failures.append(f"Existing file preserved. {failure}")
            else:
                retained.append(item["name"])
    if failures:
        raise ValueError("\n".join(failures))
    missing = sorted(NAMES - set(retained))
    if missing:
        destination.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".scientific-inputs-", dir=destination) as directory:
            staging = Path(directory)
            for name in missing:
                (staging / name).write_bytes(payloads[name])
            installed: list[str] = []
            try:
                for name in missing:
                    # Hard links atomically create a new path and never replace an existing one.
                    os.link(staging / name, destination / name)
                    installed.append(name)
            except OSError:
                for name in installed:
                    path = destination / name
                    if path.exists() and path.samefile(staging / name):
                        path.unlink()
                raise
    return {"status": "verified", "restored": missing, "retained": sorted(retained)}


def _report_failure(error: object) -> int:
    print(f"Scientific input verification failed:\n{error}", file=sys.stderr)
    print(
        "See docs/operations/scientific-inputs.md. No existing input was overwritten.",
        file=sys.stderr,
    )
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--source", type=Path, help="Approved flat directory with all four files")
    action.add_argument("--check", action="store_true", help="Check current inputs without writing")
    action.add_argument("--manifest-only", action="store_true", help="Check committed pin evidence")
    args = parser.parse_args(argv)
    try:
        entries = load_manifest()
        if args.manifest_only:
            result = {"status": "manifest_verified", "scientific_inputs_checked": False}
        elif args.check:
            failures = check_inputs(entries)
            if failures:
                return _report_failure("\n".join(failures))
            result = {"status": "verified", "scientific_inputs_checked": True}
        else:
            result = restore_inputs(args.source, entries)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return _report_failure(error)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
