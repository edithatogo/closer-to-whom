from __future__ import annotations

import hashlib
import io
import json
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import polars as pl
import pytest

ROOT = Path(__file__).parents[2]
SPEC = spec_from_file_location(
    "build_scientific_input_candidate", ROOT / "scripts/build_scientific_input_candidate.py"
)
assert SPEC and SPEC.loader
MODULE = module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


@pytest.fixture
def population_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, dict[str, Any]]:
    """Synthetic ZIPs exercise intake controls; they are never scientific candidates."""
    archive = tmp_path / "population.zip"
    members = {
        name: f"Synthetic unit-test member: {name}".encode() for name in MODULE.POPULATION_MEMBERS
    }
    with ZipFile(archive, "w") as bundle:
        for name, value in members.items():
            bundle.writestr(name, value)
    monkeypatch.setattr(
        MODULE,
        "POPULATION_MEMBERS",
        {name: hashlib.sha256(value).hexdigest() for name, value in members.items()},
    )
    digest = MODULE.sha256(archive)
    monkeypatch.setattr(MODULE, "POPULATION_ARCHIVE_SHA256", digest)
    return archive, {
        "id": MODULE.POPULATION_ARTIFACT_ID,
        "expired": False,
        "digest": f"sha256:{digest}",
        "workflow_run": {
            "id": MODULE.POPULATION_RUN_ID,
            "head_sha": MODULE.POPULATION_COMMIT,
        },
    }


def test_candidate_intake_verifies_every_member_without_writing(
    population_fixture: tuple[Path, dict[str, Any]],
) -> None:
    archive, metadata = population_fixture
    before = set(archive.parent.iterdir())
    result = MODULE.verified_population(archive, metadata)
    assert set(result) == set(MODULE.POPULATION_MEMBERS)
    assert set(archive.parent.iterdir()) == before


@pytest.mark.parametrize(
    "field,value", [("id", 1), ("expired", True), ("digest", "sha256:" + "0" * 64)]
)
def test_candidate_intake_rejects_wrong_artifact_metadata(
    population_fixture: tuple[Path, dict[str, Any]], field: str, value: Any
) -> None:
    archive, metadata = population_fixture
    metadata[field] = value
    with pytest.raises(ValueError, match="identity disagrees"):
        MODULE.verified_population(archive, metadata)


@pytest.mark.parametrize("field,value", [("id", 1), ("head_sha", "0" * 40)])
def test_candidate_intake_rejects_wrong_producer(
    population_fixture: tuple[Path, dict[str, Any]], field: str, value: Any
) -> None:
    archive, metadata = population_fixture
    metadata["workflow_run"][field] = value
    with pytest.raises(ValueError, match="identity disagrees"):
        MODULE.verified_population(archive, metadata)


def test_candidate_intake_rejects_modified_archive(
    population_fixture: tuple[Path, dict[str, Any]],
) -> None:
    archive, metadata = population_fixture
    archive.write_bytes(archive.read_bytes() + b"altered")
    with pytest.raises(ValueError, match="identity disagrees"):
        MODULE.verified_population(archive, metadata)


def test_candidate_intake_rejects_member_escape_even_when_outer_digest_is_allowed(
    population_fixture: tuple[Path, dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    archive, metadata = population_fixture
    with ZipFile(archive, "a") as bundle:
        bundle.writestr("../outside.txt", "not permitted")
    digest = MODULE.sha256(archive)
    monkeypatch.setattr(MODULE, "POPULATION_ARCHIVE_SHA256", digest)
    metadata["digest"] = f"sha256:{digest}"
    with pytest.raises(ValueError, match="exact declared set"):
        MODULE.verified_population(archive, metadata)
    assert not (archive.parent / "outside.txt").exists()


def test_candidate_intake_rejects_modified_member_content(
    population_fixture: tuple[Path, dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    archive, metadata = population_fixture
    with ZipFile(archive, "w") as bundle:
        for name in MODULE.POPULATION_MEMBERS:
            bundle.writestr(name, b"different content")
    digest = MODULE.sha256(archive)
    monkeypatch.setattr(MODULE, "POPULATION_ARCHIVE_SHA256", digest)
    metadata["digest"] = f"sha256:{digest}"
    with pytest.raises(ValueError, match="member content"):
        MODULE.verified_population(archive, metadata)


def test_candidate_output_is_separate_from_frozen_directories(tmp_path: Path) -> None:
    root = tmp_path / "checkout"
    assert (
        MODULE.candidate_output(root / "artifacts/candidate", root)
        == root / "artifacts/candidate"
    )
    for path in (
        root / "data/derived",
        root / "reports",
        root / "artifacts",
        tmp_path / "elsewhere",
    ):
        with pytest.raises(ValueError, match="separate directory"):
            MODULE.candidate_output(path, root)
    (root / "artifacts").mkdir(parents=True)
    (root / "artifacts/escape").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="separate directory"):
        MODULE.candidate_output(root / "artifacts/escape/write", root)
    other = tmp_path / "other-checkout"
    other.mkdir()
    (other / "artifacts").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="separate directory"):
        MODULE.candidate_output(other / "artifacts/write", other)


def test_candidate_geography_provenance_omits_access_tokens() -> None:
    url = (
        "https://datafinder.stats.govt.nz/services/query/v1/vector.json"
        "?x=172&key=secret&y=-43&token=secret"
    )
    assert MODULE.public_query(url) == (
        "https://datafinder.stats.govt.nz/services/query/v1/vector.json?x=172&y=-43"
    )
    for bad in (
        "http://datafinder.stats.govt.nz/x",
        "https://example.com/x",
        MODULE.urlunsplit(("https", "test-user:test-password@services2.arcgis.com", "/x", "", "")),
    ):
        with pytest.raises(ValueError, match="official hosts"):
            MODULE.public_query(bad)


def test_candidate_geography_refuses_token_echo_before_persistence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "synthetic-token with/slash"
    url = (
        "https://datafinder.stats.govt.nz/services/query/v1/vector.json?"
        + MODULE.urlencode({"key": token, "layer": "111211"})
    )
    capture = MODULE.GeographyCapture(tmp_path / "capture")
    for echoed in (token, MODULE.quote(token, safe=""), MODULE.quote_plus(token)):
        payload = json.dumps({"echo": echoed}).encode()
        monkeypatch.setattr(
            MODULE,
            "urlopen",
            lambda _request, *, timeout, payload=payload: io.BytesIO(payload),
        )
        with pytest.raises(ValueError, match="echoed an access token"):
            capture(url)
        assert list((tmp_path / "capture").iterdir()) == []


@pytest.fixture
def matrix() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "demand_cell_id": ["a", "a", "b", "b"],
            "facility_id": ["x", "y", "x", "y"],
            "one_way_km": [0.0, 1.0, 2.0, 3.0],
            "one_way_minutes": [0.0, 2.0, 4.0, 6.0],
            "route_engine": ["osrm"] * 4,
            "route_engine_version": [MODULE.OSRM_VERSION] * 4,
            "route_is_approximation": [False] * 4,
        }
    )


def test_candidate_matrix_requires_actual_complete_cartesian_routes(
    matrix: pl.DataFrame,
) -> None:
    MODULE.validate_matrix(matrix, {"a", "b"}, {"x", "y"}, "demand_cell_id")
    with pytest.raises(ValueError, match="Cartesian"):
        MODULE.validate_matrix(matrix.head(3), {"a", "b"}, {"x", "y"}, "demand_cell_id")
    with pytest.raises(ValueError, match="duplicate"):
        MODULE.validate_matrix(
            pl.concat([matrix.head(2), matrix.head(2)]),
            {"a", "b"},
            {"x", "y"},
            "demand_cell_id",
        )
    with pytest.raises(ValueError, match="different origin"):
        MODULE.validate_matrix(matrix, {"a", "other"}, {"x", "y"}, "demand_cell_id")


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1.0, None])
def test_candidate_matrix_rejects_unavailable_or_invalid_routes(
    matrix: pl.DataFrame, value: float | None
) -> None:
    altered = matrix.with_columns(pl.Series("one_way_minutes", [value, 2.0, 4.0, 6.0]))
    with pytest.raises(ValueError, match="finite and nonnegative"):
        MODULE.validate_matrix(altered, {"a", "b"}, {"x", "y"}, "demand_cell_id")


@pytest.mark.parametrize(
    "field,value",
    [
        ("route_engine", "offline"),
        ("route_engine_version", "other"),
        ("route_is_approximation", True),
    ],
)
def test_candidate_matrix_rejects_approximation_or_another_engine(
    matrix: pl.DataFrame, field: str, value: str | bool
) -> None:
    with pytest.raises(ValueError, match="actual OSRM"):
        MODULE.validate_matrix(
            matrix.with_columns(pl.lit(value).alias(field)),
            {"a", "b"},
            {"x", "y"},
            "demand_cell_id",
        )


def test_candidate_compose_preserves_original_and_loopback_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "checkout"
    root.mkdir()
    original = (ROOT / "compose.osrm.yaml").read_bytes()
    (root / "compose.osrm.yaml").write_bytes(original)
    monkeypatch.setattr(MODULE, "ROOT", root)
    monkeypatch.setattr(MODULE, "candidate_output", lambda path: path)
    pbf = tmp_path / MODULE.PBF_NAME
    pbf.write_bytes(b"synthetic network fixture")
    monkeypatch.setattr(MODULE, "PBF_BYTES", pbf.stat().st_size)
    monkeypatch.setattr(
        MODULE, "PBF_MD5", hashlib.md5(pbf.read_bytes(), usedforsecurity=False).hexdigest()
    )
    monkeypatch.setattr(MODULE, "PBF_SHA256", MODULE.sha256(pbf))
    output = root / "artifacts/candidate"
    MODULE.network(pbf, output)
    assert (root / "compose.osrm.yaml").read_bytes() == original
    compose = MODULE.yaml.safe_load((output / "compose.candidate.yaml").read_text())
    assert compose["services"]["osrm-routed"]["ports"] == ["127.0.0.1:5000:5000"]
    assert compose["services"]["osrm-routed"]["volumes"][0]["read_only"] is True
    for name in ("osrm-extract", "osrm-partition", "osrm-customize"):
        assert compose["services"][name]["network_mode"] == "none"
    assert all(
        service["image"] == MODULE.OSRM_IMAGE for service in compose["services"].values()
    )
    assert (
        json.loads((output / "network-source.json").read_text())["sha256"] == MODULE.sha256(pbf)
    )
