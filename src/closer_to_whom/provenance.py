"""Provenance, hashing, and assumption-fingerprint utilities."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

import yaml
from pydantic_core import to_json


def sha256_bytes(payload: bytes) -> str:
    """Return a lowercase SHA-256 digest."""
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    """Hash one file in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_json_value(value: Any) -> Any:
    """Order JSON objects and preserve the historical YAML date representation."""
    if value is None or isinstance(value, (str, bool, float)):
        return value
    if isinstance(value, int):
        if not -(2**63) <= value < 2**64:
            raise TypeError("Canonical JSON integers must fit the historical 64-bit range")
        return value
    if isinstance(value, (datetime, date, time)):
        if isinstance(value, time) and value.tzinfo is not None:
            raise TypeError("Canonical JSON time values must not have a timezone")
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_canonical_json_value(item) for item in value]
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise TypeError("Canonical JSON object keys must be strings")
        return {key: _canonical_json_value(value[key]) for key in sorted(value)}
    raise TypeError("Canonical JSON requires JSON-compatible values or YAML dates")


def canonical_json_bytes(value: Any) -> bytes:
    """Serialise JSON values with byte-compatible provenance fingerprints."""
    return to_json(_canonical_json_value(value), inf_nan_mode="null")


def fingerprint_mapping(value: Mapping[str, Any]) -> str:
    """Create a stable fingerprint for a JSON-compatible mapping."""
    return sha256_bytes(canonical_json_bytes(value))


def load_yaml(path: Path) -> Any:
    """Load one YAML file with safe parsing."""
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def assumptions_fingerprint(paths: Iterable[Path]) -> str:
    """Fingerprint ordered, parsed assumption files rather than formatting."""
    payload: list[dict[str, Any]] = []
    for path in sorted(paths, key=lambda item: item.as_posix()):
        payload.append({"path": path.as_posix(), "content": load_yaml(path)})
    return sha256_bytes(canonical_json_bytes(payload))


def git_revision(repo: Path) -> str:
    """Return the current Git revision or an explicit unavailable marker."""
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=False,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else "unavailable"


def runtime_manifest(repo: Path, *, deterministic: bool = False) -> dict[str, Any]:
    """Build a runtime and source manifest for a verification receipt."""
    timestamp = (
        datetime.fromtimestamp(int(os.environ.get("SOURCE_DATE_EPOCH", "0")), tz=UTC)
        if deterministic
        else datetime.now(tz=UTC)
    )
    return {
        "created_at": timestamp.isoformat(),
        "git_revision": git_revision(repo),
        "python": sys.version,
        "platform": platform.platform(),
        "implementation": platform.python_implementation(),
    }


def write_json(path: Path, value: Any) -> None:
    """Write stable, newline-terminated JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
