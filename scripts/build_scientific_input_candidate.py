"""Build isolated routing candidates without replacing any frozen scientific input."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
import threading
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import parse_qsl, quote, quote_plus, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from zipfile import ZipFile

import polars as pl
import yaml

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "artifacts/scientific-input-candidate"
CANDIDATE_ID = "CTW-080g-20261219"
POPULATION_ARTIFACT_ID = 17305027120
POPULATION_RUN_ID = 50475590635
POPULATION_COMMIT = "c935f57bdc551f33d46cf77dbd0e32911e25d15d"
POPULATION_ARCHIVE_SHA256 = "ec0af33d0afc3b906db72376b07f60296bc1772c282181cc2ae356fd6d0f8de0"
POPULATION_MEMBERS = {
    "NOTICE.txt": "08b94abb4f8b93dcbeaa24319bc8167c36e69234b35a7182d8897d6c49d26631",
    "population.parquet": "75b517ef40596f0f18e3faaa3708630e3444259001098150e1592fa7956f6cab",
    "quality.json": "d67869c95ecc0ed38b02a63862b9ad8c2935d4f76af341cf66501c65dfc8f334",
    "receipt.json": "50513243b5f428480010f2ef12b492b55d0d940fb909d29ffd75ae28b4b90011",
    "response.csv": "28013db8980582c744fae644f6005251b1984104bca71b69e31b1cfc6dc8777e",
    "structure-inventory.json": "63a6653ae350a228c487ab2d94a198fa8e7c7f5f6f56f8de1f7f3b2904e7c8d4",
    "structure.xml": "e7e5421bfe1e94113293e86f9680b22788db77cdd7caeac0b621ea4e393ccb59",
}
PBF_NAME = "new-zealand-261218.osm.pbf"
PBF_URL = f"https://download.geofabrik.de/australia-oceania/new-zealand/{PBF_NAME}"
PBF_BYTES = 407662662
PBF_MD5 = "80a40be5e85c34484424ace254d48260"
PBF_SHA256 = "7f44329359c4ed4154184efba5b0669b49a087f59277b97a68d0a4679f8d1aad"
OSRM_IMAGE = "ghcr.io/project-osrm/osrm-backend@sha256:a7091038e39a73659767f34ef2d389909b42ea80b09bd2bdca482dce2991cbad"
OSRM_VERSION = "26.7.3"
BOUNDARY = (
    "Separate unqualified source-vintage experiment for authorized local use only. "
    "This does not restore the historical freeze, approve a replacement freeze, "
    "reproduce published scientific results, or authorize publication."
)


def sha256(path: Path) -> str:
    """Hash a local file without loading a road-network extract into memory."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def write_json(path: Path, value: object) -> None:
    """Write a readable candidate-only receipt."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def candidate_output(path: Path, repository_root: Path = ROOT) -> Path:
    """Restrict candidate writes to a separate directory below ignored artifacts."""
    resolved = path.resolve()
    allowed = repository_root.resolve() / "artifacts"
    if not resolved.is_relative_to(allowed) or resolved == allowed:
        raise ValueError("Candidate output must be a separate directory below artifacts")
    return resolved


def protected_files(repository_root: Path = ROOT) -> dict[str, str]:
    """Bind original freezes, reports, assumptions and source declarations."""
    result = subprocess.run(
        [
            "git",
            "ls-files",
            "-z",
            "--",
            "data/public",
            "reports",
            "assumptions",
            "conductor",
            "uv.lock",
            "pyproject.toml",
            "compose.osrm.yaml",
        ],
        cwd=repository_root,
        check=True,
        capture_output=True,
    )
    return {
        name: sha256(repository_root / name)
        for name in result.stdout.decode().split("\0")
        if name
    }


def verified_population(archive: Path, metadata: dict[str, Any]) -> dict[str, bytes]:
    """Verify producer metadata, the whole ZIP and every member before any extraction."""
    producer = metadata.get("workflow_run", {})
    if (
        metadata.get("id") != POPULATION_ARTIFACT_ID
        or metadata.get("expired") is not False
        or producer.get("id") != POPULATION_RUN_ID
        or producer.get("head_sha") != POPULATION_COMMIT
        or metadata.get("digest") != f"sha256:{POPULATION_ARCHIVE_SHA256}"
        or sha256(archive) != POPULATION_ARCHIVE_SHA256
    ):
        raise ValueError("Population candidate artifact identity disagrees with its declared pin")
    with ZipFile(archive) as bundle:
        entries = bundle.infolist()
        if len(entries) != len(POPULATION_MEMBERS) or {p.filename for p in entries} != set(
            POPULATION_MEMBERS
        ):
            raise ValueError("Population candidate ZIP members are not the exact declared set")
        if any(p.file_size > 8 * 1024 * 1024 or p.is_dir() for p in entries):
            raise ValueError("Population candidate ZIP member is outside its size/type boundary")
        payloads = {name: bundle.read(name) for name in POPULATION_MEMBERS}
    if any(
        hashlib.sha256(payloads[name]).hexdigest() != expected
        for name, expected in POPULATION_MEMBERS.items()
    ):
        raise ValueError("Population candidate ZIP member content disagrees with its pin")
    return payloads


def materializer(name: str) -> ModuleType:
    """Load the existing implementation without copying its scientific calculations."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load materializer {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def public_query(url: str) -> str:
    """Retain the complete scientific query while excluding anonymous access tokens."""
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.hostname not in {"datafinder.stats.govt.nz", "services2.arcgis.com"}
        or parts.username
        or parts.password
    ):
        raise ValueError("Candidate geography query is outside the declared official hosts")
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in {"key", "token", "api_key", "access_token"}
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(sorted(query)), ""))


def refuse_token_echo(url: str, payload: bytes) -> None:
    """Refuse to persist a source response that echoes an access-token value."""
    tokens = [
        value
        for key, value in parse_qsl(urlsplit(url).query, keep_blank_values=True)
        if key.lower() in {"key", "token", "api_key", "access_token"} and value
    ]
    for token in tokens:
        representations = {
            token,
            quote(token, safe=""),
            quote_plus(token),
            json.dumps(token, ensure_ascii=True)[1:-1],
        }
        if any(value.encode() in payload for value in representations):
            raise ValueError("Candidate geography response echoed an access token")


class GeographyCapture:
    """Capture exact aggregate JSON responses with redacted request provenance."""

    __slots__ = ("directory", "lock", "records")

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.records: dict[str, dict[str, Any]] = {}
        self.lock = threading.Lock()

    def __call__(self, url: str) -> dict[str, Any]:
        request_url = public_query(url)
        key = hashlib.sha256(request_url.encode()).hexdigest()
        path = self.directory / f"{key}.json"
        request = Request(url, headers={"User-Agent": "closer-to-whom/0.2 candidate-capture"})
        with urlopen(request, timeout=180) as response:
            payload = response.read(128 * 1024 * 1024 + 1)
        if len(payload) > 128 * 1024 * 1024:
            raise ValueError("Candidate geography response exceeds 128 MiB")
        refuse_token_echo(url, payload)
        parsed = json.loads(payload)
        if not isinstance(parsed, dict):
            raise TypeError("Candidate geography response must be an object")
        with self.lock:
            if path.exists() and path.read_bytes() != payload:
                raise ValueError("Candidate geography source changed within one capture")
            path.write_bytes(payload)
            self.records[key] = {
                "url_without_access_token": request_url,
                "path": path.name,
                "bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
            write_json(self.directory / "index.json", list(self.records.values()))
        return parsed


def prepare(archive: Path, metadata_path: Path, output: Path) -> None:
    """Create an isolated, source-bound set of both baseline and weighted origins."""
    output = candidate_output(output)
    payloads = verified_population(archive, json.loads(metadata_path.read_text()))
    if output.exists():
        raise ValueError("Candidate output already exists; refusing to replace prior evidence")
    protected = protected_files()
    for name, contents in payloads.items():
        path = output / "population" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
    write_json(output / "population/artifact-metadata.json", json.loads(metadata_path.read_text()))
    shutil.copyfile(archive, output / "population/original-capture.zip")
    write_json(
        output / "candidate.json",
        {
            "schema_version": "1.0.0",
            "candidate_id": CANDIDATE_ID,
            "status": "preparing_unqualified_candidate",
            "local_use_only": True,
            "replacement_freeze_approved": False,
            "claim_boundary": BOUNDARY,
            "source_revision": os.environ.get("GITHUB_SHA"),
            "protected_files": protected,
            "population_artifact_sha256": POPULATION_ARCHIVE_SHA256,
        },
    )
    inputs = output / "inputs"
    reports = output / "reports"
    inputs.mkdir()
    population = output / "population/population.parquet"
    capture = GeographyCapture(output / "sources/geography")
    points = inputs / "sa2-routing-points.parquet"
    materializer("materialize_sa2_true_centroids").materialize(
        population,
        points,
        reports / "sa2-routing-points.json",
        getter=capture,
        workers=4,
    )
    materializer("materialize_baseline_route_origins").materialize(
        points,
        inputs / "baseline-route-origins.parquet",
        reports / "baseline-route-origins.json",
    )
    materializer("materialize_sa2_population_weighted_origins").materialize(
        population,
        points,
        inputs / "sa2-population-weighted-origins.parquet",
        reports / "sa2-population-weighted-origins.json",
        getter=capture,
    )
    materializer("materialize_service_census").materialize(
        ROOT / "data/public/service-census-records.yaml",
        inputs / "facility-registry.parquet",
        reports / "service-census-flow.json",
        reports / "service-census-disagreements.csv",
        ROOT / "data/public/source-registry.yaml",
    )
    materializer("materialize_travel_cost_parameters").materialize(
        ROOT / "assumptions/assumptions.yaml",
        reports / "travel-cost-parameters.json",
    )
    if protected_files() != protected:
        raise ValueError("Candidate preparation changed a protected original input or report")
    (output / "NOTICE.md").write_text(
        "# Separate scientific input candidate\n\n"
        + BOUNDARY
        + "\n\n"
        "Population: Stats NZ Tatauranga Aotearoa; see population/NOTICE.txt.\n"
        "Geography: official Stats NZ 2023 aggregate layers, CC BY 4.0; "
        "source queries and transformations are recorded in the capture and generator receipts. "
        "No endorsement is claimed.\n"
        "Road data: © OpenStreetMap contributors, processed by Geofabrik, ODbL 1.0 "
        "(https://www.openstreetmap.org/copyright). The raw PBF and graph are excluded "
        "from this evidence artifact.\n"
        "All generated matrices remain local-use candidate artifacts pending source-vintage "
        "reconciliation and scientific qualification.\n",
        encoding="utf-8",
    )


def network(pbf: Path, output: Path) -> None:
    """Validate the dated candidate and derive an isolated compose file from the existing one."""
    output = candidate_output(output)
    if pbf.name != PBF_NAME or pbf.stat().st_size != PBF_BYTES:
        raise ValueError("Road candidate filename or byte count disagrees with its pin")
    with pbf.open("rb") as handle:
        md5 = hashlib.file_digest(handle, "md5").hexdigest()
    if md5 != PBF_MD5:
        raise ValueError("Road candidate MD5 disagrees with the dated publisher checksum")
    digest = sha256(pbf)
    if digest != PBF_SHA256:
        raise ValueError("Road candidate SHA256 disagrees with its independently acquired pin")
    write_json(
        output / "network-source.json",
        {
            "candidate_id": CANDIDATE_ID,
            "url": PBF_URL,
            "filename": PBF_NAME,
            "bytes": PBF_BYTES,
            "md5": md5,
            "sha256": digest,
            "captured_at": datetime.now(UTC).isoformat(),
            "payload_in_artifact": False,
            "osrm_image": OSRM_IMAGE,
            "osrm_version": OSRM_VERSION,
            "algorithm": "mld",
            "claim_boundary": BOUNDARY,
        },
    )
    compose = yaml.safe_load((ROOT / "compose.osrm.yaml").read_text())
    for service in compose["services"].values():
        if service["image"] != OSRM_IMAGE:
            raise ValueError("Original compose image changed; candidate requires reconciliation")
        service["command"] = [
            value.replace("new-zealand-260723", "new-zealand-261218")
            for value in service["command"]
        ]
        service["volumes"] = [
            {
                "type": "bind",
                "source": str(pbf.parent.resolve()),
                "target": "/data",
                "read_only": "osrm-routed" in service["command"][0],
            }
        ]
    (output / "compose.candidate.yaml").write_text(yaml.safe_dump(compose, sort_keys=False))


def route(output: Path) -> None:
    """Generate both matrices using the existing loopback-only routing clients."""
    output = candidate_output(output)
    inputs, reports = output / "inputs", output / "reports"
    materializer("materialize_route_costs").materialize(
        inputs / "baseline-route-origins.parquet",
        inputs / "facility-registry.parquet",
        inputs / "route-matrix.parquet",
        reports / "routing-costs-flow.json",
        osrm_base_url="http://127.0.0.1:5000",
        osrm_version=OSRM_VERSION,
        cost_parameters_path=reports / "travel-cost-parameters.json",
    )
    materializer("materialize_route_sensitivity").materialize(
        inputs / "sa2-population-weighted-origins.parquet",
        inputs / "facility-registry.parquet",
        inputs / "route-matrix-spatial-sensitivity.parquet",
        reports / "routing-spatial-sensitivity.json",
        osrm_base_url="http://127.0.0.1:5000",
        osrm_version=OSRM_VERSION,
    )


def validate_matrix(
    routes: pl.DataFrame, origins: set[str], facilities: set[str], key: str
) -> None:
    """Require actual complete finite road routes rather than an approximation or partial matrix."""
    expected_rows = len(origins) * len(facilities)
    if not expected_rows or routes.height != expected_rows:
        raise ValueError("Candidate route matrix does not have the complete Cartesian row count")
    if routes.select(key, "facility_id").unique().height != expected_rows:
        raise ValueError("Candidate route matrix contains duplicate origin-destination pairs")
    if set(routes[key]) != origins or set(routes["facility_id"]) != facilities:
        raise ValueError("Candidate route matrix refers to a different origin or facility set")
    if (
        routes["route_engine"].to_list() != ["osrm"] * expected_rows
        or routes["route_engine_version"].to_list() != [OSRM_VERSION] * expected_rows
        or routes["route_is_approximation"].to_list() != [False] * expected_rows
    ):
        raise ValueError("Candidate route matrix is not the declared actual OSRM result")
    for column in ("one_way_km", "one_way_minutes"):
        values = routes[column]
        if values.null_count() or not values.is_finite().all() or (values < 0).any():
            raise ValueError("Candidate route distances and durations must be finite and nonnegative")


def receipt(output: Path) -> dict[str, Any]:
    """Bind every candidate file while retaining the historical scientific hold."""
    output = candidate_output(output)
    original = json.loads((output / "candidate.json").read_text())
    if protected_files() != original["protected_files"]:
        raise ValueError("Candidate execution changed a protected original input or report")
    inputs = output / "inputs"
    facilities = set(pl.read_parquet(inputs / "facility-registry.parquet")["facility_id"])
    baseline = pl.read_parquet(inputs / "baseline-route-origins.parquet")
    spatial = pl.read_parquet(inputs / "sa2-population-weighted-origins.parquet")
    for filename, origins, key in (
        ("route-matrix.parquet", set(baseline["demand_cell_id"]), "demand_cell_id"),
        (
            "route-matrix-spatial-sensitivity.parquet",
            set(spatial["routing_point_id"]),
            "routing_point_id",
        ),
    ):
        validate_matrix(pl.read_parquet(inputs / filename), origins, facilities, key)
    network_receipt = json.loads((output / "network-source.json").read_text())
    if (output / "osrm-image-digest.txt").read_text().strip() != OSRM_IMAGE:
        raise ValueError("Resolved routing image disagrees with the declared immutable image")
    result = {
        **original,
        "status": "candidate_routing_materialized_not_frozen_replay",
        "completed_at": datetime.now(UTC).isoformat(),
        "historical_freeze_unchanged": True,
        "historical_scientific_replay_passed": False,
        "source_revision": os.environ.get("GITHUB_SHA"),
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        "runtime": {
            "python": platform.python_version(),
            **{
                name: version(name)
                for name in ("polars", "pyarrow", "numpy", "scipy", "shapely")
            },
        },
        "network": network_receipt,
        "origin_counts": {"baseline": baseline.height, "spatial": spatial.height},
        "facility_count": len(facilities),
        "files": {
            path.relative_to(output).as_posix(): {
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
            for path in sorted(output.rglob("*"))
            if path.is_file() and path != output / "receipt.json"
        },
    }
    write_json(output / "receipt.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "network", "route", "receipt"))
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--population-archive", type=Path)
    parser.add_argument("--population-metadata", type=Path)
    parser.add_argument("--pbf", type=Path)
    args = parser.parse_args()
    if args.stage == "prepare":
        if args.population_archive is None or args.population_metadata is None:
            parser.error("prepare requires population archive and metadata paths")
        prepare(args.population_archive, args.population_metadata, args.output)
    elif args.stage == "network":
        if args.pbf is None:
            parser.error("network requires --pbf")
        network(args.pbf, args.output)
    elif args.stage == "route":
        route(args.output)
    else:
        result = receipt(args.output)
        print(json.dumps({"status": result["status"], "origin_counts": result["origin_counts"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
