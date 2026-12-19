from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import polars as pl
import pytest
import yaml


@pytest.fixture
def checker():
    path = Path(__file__).parents[2] / "scripts/check_frozen_source.py"
    spec = importlib.util.spec_from_file_location("check_frozen_source", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def population(tmp_path):
    frame = pl.DataFrame({"AREA_POPES_SUB_004": range(100000, 102313), "OBS_VALUE": [100] * 2313})
    csv = tmp_path / "population.csv"
    parquet = tmp_path / "population.parquet"
    frame.write_csv(csv)
    frame.write_parquet(parquet)
    receipt = tmp_path / "population-receipt.json"
    receipt.write_text(
        json.dumps(
            {
                "source_id": "candidate.statsnz-population-estimates-2023-base",
                "raw_csv_sha256": "0" * 64,
                "latest_sa2_capture": {
                    "raw_csv_sha256": hashlib.sha256(csv.read_bytes()).hexdigest(),
                    "parquet_sha256": hashlib.sha256(parquet.read_bytes()).hexdigest(),
                },
            }
        ),
        encoding="utf-8",
    )
    return csv, parquet, receipt


@pytest.fixture
def pbf(tmp_path):
    path = tmp_path / "network.osm.pbf"
    payload = b"synthetic network identity fixture\n" * 70_000
    path.write_bytes(payload)
    freeze = tmp_path / "routing-network-freeze.yaml"
    freeze.write_text(
        yaml.safe_dump(
            {
                "road_network": {
                    "source_id": "candidate.osm-geofabrik-nz-network",
                    "published_bytes": len(payload),
                    "published_md5": hashlib.md5(payload, usedforsecurity=False).hexdigest(),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                }
            }
        ),
        encoding="utf-8",
    )
    return path, freeze


def test_population_uses_the_final_sa2_capture_without_writing(checker, population):
    before = {path: path.read_bytes() for path in population}
    result = checker.verify_population(*population)
    assert result["status"] == "verified_frozen_source"
    assert result["source_kind"] == "population"
    assert result["files"]["csv"]["sha256"] != "0" * 64
    assert result["pin_document"]["sha256"] == hashlib.sha256(before[population[2]]).hexdigest()
    assert "not a complete scientific replay" in result["claim_boundary"]
    assert {path: path.read_bytes() for path in population} == before


def test_same_shape_and_codes_do_not_establish_frozen_population_identity(checker, population):
    csv, parquet, receipt = population
    frame = pl.read_parquet(parquet).with_columns((pl.col("OBS_VALUE") + 10).alias("OBS_VALUE"))
    frame.write_csv(csv)
    frame.write_parquet(parquet)
    codes = frame["AREA_POPES_SUB_004"].cast(pl.String)
    assert frame.height == codes.n_unique() == 2313
    assert all(len(code) == 6 and code.isdigit() for code in codes)
    with pytest.raises(
        ValueError,
        match="csv SHA256 mismatch",
        check=lambda e: "parquet SHA256 mismatch" in str(e),
    ):
        checker.verify_population(csv, parquet, receipt)


@pytest.mark.parametrize("index", [0, 1])
def test_each_population_payload_is_independently_bound(checker, population, index):
    population[index].write_bytes(b"different bytes")
    with pytest.raises(ValueError, match="SHA256 mismatch"):
        checker.verify_population(*population)


@pytest.mark.parametrize("index", [0, 1])
def test_missing_population_payload_fails(checker, population, index):
    population[index].unlink()
    with pytest.raises(ValueError, match="regular file"):
        checker.verify_population(*population)


def test_population_symlink_is_refused(checker, population, tmp_path):
    link = tmp_path / "linked-population.csv"
    link.symlink_to(population[0])
    with pytest.raises(ValueError, match="not a symlink"):
        checker.verify_population(link, population[1], population[2])


@pytest.mark.parametrize(
    "change",
    [
        {"source_id": "other-source"},
        {"latest_sa2_capture": None},
        {"latest_sa2_capture": {"raw_csv_sha256": "0" * 64}},
        {"latest_sa2_capture": {"raw_csv_sha256": "bad", "parquet_sha256": "0" * 64}},
    ],
)
def test_missing_or_invalid_latest_capture_pin_fails(checker, population, change):
    receipt = json.loads(population[2].read_text())
    receipt.update(change)
    population[2].write_text(json.dumps(receipt), encoding="utf-8")
    with pytest.raises(ValueError):
        checker.verify_population(*population)


def test_pbf_streamed_identity_checks_all_pins_without_writing(checker, pbf):
    before = {path: path.read_bytes() for path in pbf}
    result = checker.verify_pbf(*pbf)
    assert result["status"] == "verified_frozen_source"
    assert result["files"]["pbf"]["bytes"] > 1024 * 1024
    assert result["files"]["pbf"]["sha256"] == hashlib.sha256(before[pbf[0]]).hexdigest()
    assert {path: path.read_bytes() for path in pbf} == before


@pytest.mark.parametrize("field", ["sha256", "published_md5", "published_bytes"])
def test_pbf_requires_every_recorded_identity_component(checker, pbf, field):
    freeze = yaml.safe_load(pbf[1].read_text())
    previous = freeze["road_network"][field]
    freeze["road_network"][field] = (
        previous + 1 if isinstance(previous, int) else "0" * len(previous)
    )
    pbf[1].write_text(yaml.safe_dump(freeze), encoding="utf-8")
    with pytest.raises(ValueError, match="mismatch"):
        checker.verify_pbf(*pbf)


@pytest.mark.parametrize("network", [None, {}, {"source_id": "other-source"}])
def test_pbf_requires_a_valid_frozen_network_record(checker, pbf, network):
    pbf[1].write_text(yaml.safe_dump({"road_network": network}), encoding="utf-8")
    with pytest.raises((TypeError, ValueError)):
        checker.verify_pbf(*pbf)


def test_cli_returns_no_verified_receipt_after_mismatch(checker, population, capsys):
    population[0].write_bytes(b"unqualified source capture")
    assert (
        checker.main(
            [
                "population",
                "--csv",
                str(population[0]),
                "--parquet",
                str(population[1]),
                "--receipt",
                str(population[2]),
            ]
        )
        == 1
    )
    result = capsys.readouterr()
    assert result.out == ""
    assert "Frozen source verification failed" in result.err
    assert "SHA256 mismatch" in result.err


def test_cli_success_receipt_identifies_the_checked_files(checker, pbf, capsys):
    assert checker.main(["pbf", "--input", str(pbf[0]), "--freeze", str(pbf[1])]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["source_kind"] == "pbf"
    assert result["files"]["pbf"]["path"] == str(pbf[0])
