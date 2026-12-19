from __future__ import annotations

import hashlib
import json
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Any

import polars as pl
import pytest

ROOT = Path(__file__).parents[2]
_SPEC = spec_from_file_location(
    "restore_scientific_inputs", ROOT / "scripts/restore_scientific_inputs.py"
)
assert _SPEC and _SPEC.loader
_MODULE = module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MODULE
_SPEC.loader.exec_module(_MODULE)


@pytest.fixture
def bundle(tmp_path: Path) -> tuple[Path, Path, list[dict[str, Any]]]:
    """Synthetic temporary files test restoration; they are never national model inputs."""
    root = tmp_path / "checkout"
    source = tmp_path / "approved-fixture-bundle"
    source.mkdir()
    manifest = json.loads((ROOT / _MODULE.MANIFEST).read_text(encoding="utf-8"))
    digests = {}
    for index, entry in enumerate(manifest["files"]):
        name = entry["name"]
        pl.DataFrame({"synthetic_restore_test_only": [index]}).write_parquet(source / name)
        entry["sha256"] = hashlib.sha256((source / name).read_bytes()).hexdigest()
        entry["recorded_rows"] = 1
        entry["hash_evidence"] = [{"path": "fixture-report.json", "keys": [name]}]
        digests[name] = entry["sha256"]
    for name in (manifest["authorization_receipt"], manifest["input_freeze"]):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("Synthetic test fixture only.\n", encoding="utf-8")
    (root / "fixture-report.json").write_text(json.dumps(digests), encoding="utf-8")
    (root / _MODULE.MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
    return root, source, _MODULE.load_manifest(root)


def test_committed_manifest_matches_all_recorded_report_hashes() -> None:
    entries = _MODULE.load_manifest(ROOT)
    assert {entry["name"] for entry in entries} == _MODULE.NAMES
    assert len(entries) == 4


def test_manifest_refuses_digest_drift(bundle: tuple[Path, Path, list[dict[str, Any]]]) -> None:
    root, _, _ = bundle
    path = root / _MODULE.MANIFEST
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["files"][-1]["sha256"] = "0" * 64
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="disagrees"):
        _MODULE.load_manifest(root)


@pytest.mark.parametrize(
    "field,value", [("local_use_only", False), ("redistribution_allowed", True)]
)
def test_manifest_preserves_local_use_boundary(
    bundle: tuple[Path, Path, list[dict[str, Any]]], field: str, value: bool
) -> None:
    root, _, _ = bundle
    path = root / _MODULE.MANIFEST
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest[field] = value
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="local-use-only"):
        _MODULE.load_manifest(root)


def test_doctor_reports_every_missing_path_and_digest(
    bundle: tuple[Path, Path, list[dict[str, Any]]],
) -> None:
    root, _, entries = bundle
    failures = _MODULE.check_inputs(entries, root)
    assert len(failures) == 4
    for entry, failure in zip(entries, failures, strict=True):
        assert str(root / "data/derived" / entry["name"]) in failure
        assert entry["sha256"] in failure
    assert not (root / "data/derived").exists()


def test_valid_bundle_restores_and_retains_existing_files_without_rewriting(
    bundle: tuple[Path, Path, list[dict[str, Any]]],
) -> None:
    root, source, entries = bundle
    first = _MODULE.restore_inputs(source, entries, root)
    assert first["restored"] == sorted(_MODULE.NAMES)
    assert first["retained"] == []
    destination = root / "data/derived"
    before = {path.name: path.stat() for path in destination.iterdir()}
    second = _MODULE.restore_inputs(source, entries, root)
    assert second["restored"] == []
    assert second["retained"] == sorted(_MODULE.NAMES)
    for path in destination.iterdir():
        assert path.read_bytes() == (source / path.name).read_bytes()
        assert path.stat().st_ino == before[path.name].st_ino
        assert path.stat().st_mtime_ns == before[path.name].st_mtime_ns
    assert _MODULE.check_inputs(entries, root) == []


@pytest.mark.parametrize("failure", ["missing", "mismatch", "symlink", "unexpected"])
def test_late_bundle_failure_prevents_all_destination_writes(
    bundle: tuple[Path, Path, list[dict[str, Any]]], failure: str
) -> None:
    root, source, entries = bundle
    last = source / entries[-1]["name"]
    if failure == "missing":
        last.unlink()
    elif failure == "mismatch":
        last.write_bytes(b"unapproved replacement")
    elif failure == "symlink":
        original = source.parent / "original.parquet"
        last.rename(original)
        last.symlink_to(original)
    else:
        (source / "unexpected.txt").write_text("extra payload", encoding="utf-8")
    with pytest.raises(ValueError):
        _MODULE.restore_inputs(source, entries, root)
    assert not (root / "data/derived").exists()


def test_existing_late_mismatch_is_preserved_and_prevents_earlier_copies(
    bundle: tuple[Path, Path, list[dict[str, Any]]],
) -> None:
    root, source, entries = bundle
    destination = root / "data/derived"
    destination.mkdir()
    existing = destination / entries[-1]["name"]
    existing.write_bytes(b"retain this existing file")
    with pytest.raises(ValueError, match="Existing file preserved"):
        _MODULE.restore_inputs(source, entries, root)
    assert list(destination.iterdir()) == [existing]
    assert existing.read_bytes() == b"retain this existing file"


def test_destination_symlink_is_rejected(
    bundle: tuple[Path, Path, list[dict[str, Any]]],
) -> None:
    root, source, entries = bundle
    outside = root.parent / "outside"
    outside.mkdir()
    (root / "data/derived").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="real directory"):
        _MODULE.restore_inputs(source, entries, root)
    assert list(outside.iterdir()) == []


def test_bundle_directory_symlink_is_rejected(
    bundle: tuple[Path, Path, list[dict[str, Any]]],
) -> None:
    root, source, entries = bundle
    link = source.parent / "bundle-link"
    link.symlink_to(source, target_is_directory=True)
    with pytest.raises(ValueError, match="Bundle must be a directory"):
        _MODULE.restore_inputs(link, entries, root)
    assert not (root / "data/derived").exists()


def test_late_install_failure_rolls_back_only_new_files(
    bundle: tuple[Path, Path, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, source, entries = bundle
    destination = root / "data/derived"
    destination.mkdir()
    existing = destination / "route-matrix.parquet"
    existing.write_bytes((source / existing.name).read_bytes())
    previous = existing.stat()
    link = _MODULE.os.link

    def fail_last_link(src: Path, dst: Path) -> None:
        if dst.name == "sa2-vehicle-access.parquet":
            raise PermissionError("Simulated late installation failure")
        link(src, dst)

    monkeypatch.setattr(_MODULE.os, "link", fail_last_link)
    with pytest.raises(PermissionError, match="late installation"):
        _MODULE.restore_inputs(source, entries, root)
    assert list(destination.iterdir()) == [existing]
    assert existing.stat().st_ino == previous.st_ino
    assert existing.stat().st_mtime_ns == previous.st_mtime_ns


def test_concurrent_destination_creation_is_never_overwritten(
    bundle: tuple[Path, Path, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, source, entries = bundle
    destination = root / "data/derived"
    link = _MODULE.os.link
    raced = destination / "sa2-vehicle-access.parquet"

    def race_last_link(src: Path, dst: Path) -> None:
        if dst == raced:
            dst.write_bytes(b"independent concurrent file")
        link(src, dst)

    monkeypatch.setattr(_MODULE.os, "link", race_last_link)
    with pytest.raises(FileExistsError):
        _MODULE.restore_inputs(source, entries, root)
    assert list(destination.iterdir()) == [raced]
    assert raced.read_bytes() == b"independent concurrent file"


def test_manifest_only_never_claims_data_verification(capsys: pytest.CaptureFixture[str]) -> None:
    assert _MODULE.main(["--manifest-only"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output == {"status": "manifest_verified", "scientific_inputs_checked": False}
