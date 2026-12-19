#!/usr/bin/env python3
"""Verify supplied source bytes against the existing scientific freeze."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
POPULATION_RECEIPT = (
    ROOT / "data/public/receipts/input-freeze/candidate.statsnz-population-estimates.json"
)
ROUTING_FREEZE = ROOT / "data/public/routing-network-freeze.yaml"
CLAIM_BOUNDARY = (
    "Source byte-identity verification only; not a complete scientific replay, "
    "a new source-freeze approval, or permission to redistribute payloads."
)


def _hash_pin(value: object, label: str, length: int = 64) -> str:
    if not isinstance(value, str) or re.fullmatch(f"[0-9a-f]{{{length}}}", value) is None:
        raise ValueError(f"Missing or invalid {label} in the frozen source record")
    return value


def _identity(path: Path, *, include_md5: bool = False) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Source must be a regular file, not a symlink: {path}")
    sha256 = hashlib.sha256()
    md5 = hashlib.md5(usedforsecurity=False) if include_md5 else None
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            sha256.update(chunk)
            if md5 is not None:
                md5.update(chunk)
    result: dict[str, Any] = {"path": str(path), "bytes": size, "sha256": sha256.hexdigest()}
    if md5 is not None:
        result["md5"] = md5.hexdigest()
    return result


def _result(kind: str, record: Path, files: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "status": "verified_frozen_source",
        "source_kind": kind,
        "pin_document": _identity(record),
        "files": files,
        "claim_boundary": CLAIM_BOUNDARY,
    }


def verify_population(
    csv_path: Path, parquet_path: Path, receipt_path: Path = POPULATION_RECEIPT
) -> dict[str, Any]:
    """Require the final recorded SA2 capture, never an earlier or fresh capture."""
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if (
        not isinstance(receipt, dict)
        or receipt.get("source_id") != "candidate.statsnz-population-estimates-2023-base"
        or not isinstance(receipt.get("latest_sa2_capture"), dict)
    ):
        raise ValueError("Population receipt must identify its frozen latest_sa2_capture")
    capture = receipt["latest_sa2_capture"]
    expected = {
        "csv": _hash_pin(capture.get("raw_csv_sha256"), "latest_sa2_capture.raw_csv_sha256"),
        "parquet": _hash_pin(capture.get("parquet_sha256"), "latest_sa2_capture.parquet_sha256"),
    }
    files = {"csv": _identity(csv_path), "parquet": _identity(parquet_path)}
    failures = [
        f"{name} SHA256 mismatch: expected {expected[name]}; observed {identity['sha256']}"
        for name, identity in files.items()
        if identity["sha256"] != expected[name]
    ]
    if failures:
        raise ValueError("\n".join(failures))
    return _result("population", receipt_path, files)


def verify_pbf(input_path: Path, freeze_path: Path = ROUTING_FREEZE) -> dict[str, Any]:
    """Require the frozen network SHA256 in addition to provider size and MD5."""
    freeze = yaml.safe_load(freeze_path.read_text(encoding="utf-8"))
    if not isinstance(freeze, dict) or not isinstance(freeze.get("road_network"), dict):
        raise TypeError("Routing freeze must identify its road_network")
    network = freeze["road_network"]
    if network.get("source_id") != "candidate.osm-geofabrik-nz-network":
        raise ValueError("Routing freeze must identify the recorded Geofabrik network source")
    size = network.get("published_bytes")
    if type(size) is not int or size <= 0:
        raise ValueError("Routing freeze must record a positive integer published_bytes")
    expected = {
        "sha256": _hash_pin(network.get("sha256"), "road_network.sha256"),
        "md5": _hash_pin(network.get("published_md5"), "road_network.published_md5", 32),
        "bytes": size,
    }
    identity = _identity(input_path, include_md5=True)
    failures = [
        f"PBF {field} mismatch: expected {value}; observed {identity[field]}"
        for field, value in expected.items()
        if identity[field] != value
    ]
    if failures:
        raise ValueError("\n".join(failures))
    return _result("pbf", freeze_path, {"pbf": identity})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sources = parser.add_subparsers(dest="source", required=True)
    population = sources.add_parser("population", help="Verify the frozen CSV and Parquet pair")
    population.add_argument("--csv", type=Path, required=True)
    population.add_argument("--parquet", type=Path, required=True)
    population.add_argument("--receipt", type=Path, default=POPULATION_RECEIPT)
    pbf = sources.add_parser("pbf", help="Verify the frozen road-network extract")
    pbf.add_argument("--input", type=Path, required=True)
    pbf.add_argument("--freeze", type=Path, default=ROUTING_FREEZE)
    args = parser.parse_args(argv)
    try:
        result = (
            verify_population(args.csv, args.parquet, args.receipt)
            if args.source == "population"
            else verify_pbf(args.input, args.freeze)
        )
    except (OSError, TypeError, ValueError, yaml.YAMLError) as error:
        print(f"Frozen source verification failed:\n{error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
