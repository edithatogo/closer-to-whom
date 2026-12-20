#!/usr/bin/env python3
"""Evaluate a separately identified scientific candidate in an isolated worktree."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import parse_qsl, quote, quote_plus, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_STATUS = "candidate_routing_materialized_not_frozen_replay"
NZDEP_SHA256 = "9a7392a72f6412399ce44fc4d7ae84fd816514f31e4eb03327d298407d1b0f2a"
HISTORICAL_PATHS = (
    "data/public",
    "reports",
    "assumptions",
    "uv.lock",
    "pyproject.toml",
    "compose.osrm.yaml",
)
REQUIRED_FILES = {
    "population/population.parquet": "data/derived/stats-nz-population.parquet",
    "inputs/sa2-routing-points.parquet": "data/derived/sa2-routing-points.parquet",
    "inputs/baseline-route-origins.parquet": "data/derived/baseline-route-origins.parquet",
    "inputs/sa2-population-weighted-origins.parquet": "data/derived/sa2-population-weighted-origins.parquet",
    "inputs/facility-registry.parquet": "data/derived/facility-registry.parquet",
    "inputs/route-matrix.parquet": "data/derived/route-matrix.parquet",
    "inputs/route-matrix-spatial-sensitivity.parquet": "data/derived/route-matrix-spatial-sensitivity.parquet",
    "reports/travel-cost-parameters.json": "reports/travel-cost-parameters.json",
}
CORE_REPORTS = (
    "scenario_summary",
    "optimisation_frontier",
    "uncertainty_analysis",
    "mcda_outputs",
    "voi_outputs",
)
EXTENSIONS = (
    "distributional-equity",
    "capacity-cost-perspective",
    "resilience-sensitivity",
    "optimisation-comparison",
)
REPORT_NAMES = (*CORE_REPORTS, "treatment-delivery-scenarios", *EXTENSIONS)
ROW_KEYS = (
    ("configuration_id", "parameter"),
    ("configuration_id", "removed_candidate_facility_id"),
    ("dimension", "group", "status"),
    ("site_count", "objective"),
    ("configuration_id",),
    ("scenario_id",),
    ("label",),
)


def sha256(path: Path) -> str:
    """Hash a file without loading a routing matrix into memory."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_object(path: Path) -> dict[str, Any]:
    """Read a JSON object."""
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TypeError(f"Expected JSON object: {path.name}")
    return value


def write_json(path: Path, value: object) -> None:
    """Write strict JSON with stable formatting."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def receipt_path(relative: str) -> PurePosixPath:
    """Require a canonical relative receipt path before filesystem or Git lookup."""
    item = PurePosixPath(relative)
    if (
        not relative
        or "\\" in relative
        or item.is_absolute()
        or any(part in {".", ".."} for part in item.parts)
        or item.as_posix() != relative
    ):
        raise ValueError(f"Unsafe receipt path: {relative!r}")
    return item


def safe_file(root: Path, relative: str) -> Path:
    """Resolve a regular, non-symlink file within an explicitly selected root."""
    item = receipt_path(relative)
    path = root.joinpath(*item.parts)
    if any(
        root.joinpath(*item.parts[:index]).is_symlink() for index in range(1, len(item.parts) + 1)
    ):
        raise ValueError(f"Receipt path is a symlink: {relative}")
    if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Receipt file is unavailable: {relative}")
    return path


def validate_routing_receipt(candidate_dir: Path) -> dict[str, Any]:
    """Verify the complete input inventory before copying or generating anything."""
    receipt = read_object(safe_file(candidate_dir, "receipt.json"))
    required_flags = {
        "local_use_only": True,
        "replacement_freeze_approved": False,
        "historical_freeze_unchanged": True,
        "historical_scientific_replay_passed": False,
    }
    if receipt.get("schema_version") != "1.0.0" or receipt.get("status") != EXPECTED_STATUS:
        raise ValueError("Routing receipt is not a completed candidate evaluation")
    if any(receipt.get(key) is not expected for key, expected in required_flags.items()):
        raise ValueError("Routing receipt lacks the required candidate boundaries")
    if not isinstance(receipt.get("candidate_id"), str) or not receipt["candidate_id"]:
        raise ValueError("Routing receipt lacks a candidate identity")
    if re.fullmatch(r"[0-9a-f]{40}", str(receipt.get("source_revision", ""))) is None:
        raise ValueError("Routing receipt lacks an exact source revision")
    files = receipt.get("files")
    if not isinstance(files, dict) or not REQUIRED_FILES.keys() <= files.keys():
        raise ValueError("Routing receipt lacks a required scientific input")
    for relative, record in files.items():
        if not isinstance(relative, str) or not isinstance(record, dict):
            raise TypeError("Invalid routing inventory entry")
        path = safe_file(candidate_dir, relative)
        size = record.get("bytes")
        digest = record.get("sha256")
        if type(size) is not int or size < 0 or path.stat().st_size != size:
            raise ValueError(f"Routing inventory size mismatch: {relative}")
        if re.fullmatch(r"[0-9a-f]{64}", str(digest)) is None or sha256(path) != digest:
            raise ValueError(f"Routing inventory hash mismatch: {relative}")
    protected = receipt.get("protected_files")
    if not isinstance(protected, dict) or not protected:
        raise ValueError("Routing receipt lacks the protected source inventory")
    return receipt


def verify_protected(root: Path, protected: dict[str, str]) -> None:
    """Require every recorded historical source file to remain unchanged."""
    for relative, expected in protected.items():
        if sha256(safe_file(root, relative)) != expected:
            raise ValueError(f"Protected source changed: {relative}")


def tracked_snapshot(root: Path) -> dict[str, str]:
    """Protect the actual current tracked files, including current Conductor records."""
    paths = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split("\0")
    return {path: sha256(safe_file(root, path)) for path in paths if path}


def verify_tracked_snapshot(root: Path, expected: dict[str, str]) -> None:
    """Reject additions, removals or byte changes to the received tracked files."""
    if tracked_snapshot(root) != expected:
        raise ValueError("Current tracked files changed during candidate evaluation")


def validate_source_revisions(
    root: Path,
    receipt: dict[str, Any],
    routing_source_revision: str | None,
) -> str:
    """Allow a different producer revision only through an explicit verified pin."""
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if routing_source_revision is None:
        if head != receipt["source_revision"]:
            raise ValueError("Routing candidate and current source revision differ")
        verify_protected(root, receipt["protected_files"])
        return head
    if (
        re.fullmatch(r"[0-9a-f]{40}", routing_source_revision) is None
        or routing_source_revision != receipt["source_revision"]
    ):
        raise ValueError("Explicit routing source revision must match the receipt exactly")
    subprocess.run(
        ["git", "cat-file", "-e", f"{routing_source_revision}^{{commit}}"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    for relative, expected in receipt["protected_files"].items():
        receipt_path(relative)
        content = subprocess.run(
            ["git", "cat-file", "blob", f"{routing_source_revision}:{relative}"],
            cwd=root,
            check=True,
            capture_output=True,
        ).stdout
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError(f"Routing revision protected-source mismatch: {relative}")
    difference = subprocess.run(
        ["git", "diff", "--quiet", routing_source_revision, "--", *HISTORICAL_PATHS],
        cwd=root,
        check=False,
        capture_output=True,
    )
    if difference.returncode == 1:
        raise ValueError("Historical inputs, reports, assumptions or runtime files changed")
    difference.check_returncode()
    return head


def validate_nzdep_workbook(path: Path) -> None:
    """Accept only a regular local workbook with the exact approved byte identity."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("Local NZDep workbook must be a regular, non-symlink file")
    if sha256(path) != NZDEP_SHA256:
        raise ValueError("NZDep workbook differs from its approved source identity")


def copy_nzdep_workbook(source: Path, target: Path) -> dict[str, Any]:
    """Record an actual local verified copy without claiming an HTTP retrieval."""
    validate_nzdep_workbook(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    validate_nzdep_workbook(target)
    return {
        "transport": "verified_local_file_copy",
        "local_source_path": str(source.resolve()),
        "verified_at_utc": datetime.now(UTC).isoformat(),
        "bytes": target.stat().st_size,
        "sha256": NZDEP_SHA256,
    }


def copy_candidate_inputs(candidate_dir: Path, worktree: Path, files: dict[str, Any]) -> None:
    """Copy each scientific input and independently verify its receipt-bound hash."""
    for source, destination in REQUIRED_FILES.items():
        target = worktree / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(candidate_dir / source, target)
        if sha256(target) != files[source]["sha256"]:
            raise ValueError(f"Copied candidate input differs: {source}")


@contextmanager
def detached_worktree(root: Path, revision: str) -> Iterator[Path]:
    """Keep candidate reports outside the received checkout."""
    runner_temp = os.environ.get("RUNNER_TEMP", tempfile.gettempdir())
    with tempfile.TemporaryDirectory(prefix="ctw-scientific-candidate-", dir=runner_temp) as temp:
        path = Path(temp) / "worktree"
        subprocess.run(
            ["git", "worktree", "add", "--detach", str(path), revision],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )
        try:
            yield path
        finally:
            subprocess.run(
                ["git", "worktree", "remove", "--force", str(path)],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            )


def python_command(worktree: Path, script: str, arguments: list[str], log: Path) -> None:
    """Run the actual checked-out generator with the caller's locked interpreter."""
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(worktree / "src")
    command = [sys.executable, str(worktree / "scripts" / script), *arguments]
    with log.open("w", encoding="utf-8") as stream:
        subprocess.run(
            command,
            cwd=worktree,
            env=environment,
            check=True,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )


def import_materializer(worktree: Path, name: str) -> Any:
    """Import an existing generator from the isolated source revision."""
    sys.path.insert(0, str(worktree / "src"))
    path = worktree / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"candidate_{name}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot import materializer: {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def public_url(url: str) -> str:
    """Exclude transient query credentials from retained metadata."""
    parts = urlsplit(url)
    query = urlencode(
        sorted(
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key.lower() not in {"key", "token", "api_key", "access_token"}
        )
    )
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def refuse_token_echo(url: str, payload: bytes) -> None:
    """Reject an echoed request credential before writing any source payload."""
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
            raise ValueError("Candidate source response echoed an access token")


def download(url: str, target: Path, *, limit: int) -> dict[str, Any]:
    """Validate a bounded HTTPS response before persisting its exact bytes."""
    if urlsplit(url).scheme != "https":
        raise ValueError("Candidate source must use HTTPS")
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 closer-to-whom-candidate/1.0"})
    with urlopen(request, timeout=120) as response:
        if response.status != 200:
            raise ValueError("Source did not return HTTP 200")
        payload = response.read(limit + 1)
        if len(payload) > limit:
            raise ValueError("Candidate source exceeded its declared size limit")
        refuse_token_echo(url, payload)
        refuse_token_echo(response.url, payload)
        metadata = {
            "url": public_url(url),
            "resolved_url": public_url(response.url),
            "retrieved_at_utc": datetime.now(UTC).isoformat(),
            "http_status": response.status,
            "content_type": response.headers.get("Content-Type"),
        }
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        stream.write(payload)
    return {**metadata, "bytes": len(payload), "sha256": sha256(target)}


def verify_captures(output: Path, sources: list[dict[str, Any]]) -> None:
    """Recheck retained raw source bytes after all transformations."""
    for source in sources:
        relative = source.get("retained_path")
        if relative is None:
            continue
        path = safe_file(output, relative)
        if path.stat().st_size != source["bytes"] or sha256(path) != source["sha256"]:
            raise ValueError(f"Retained source capture changed: {relative}")


def begin_stage(stages: list[dict[str, Any]], name: str, output: Path) -> None:
    """Persist the running stage so failures cannot resemble completed generation."""
    stages.append(
        {"name": name, "status": "running", "started_at_utc": datetime.now(UTC).isoformat()}
    )
    write_json(output / "stage-progress.json", stages)


def finish_stage(
    stages: list[dict[str, Any]],
    output: Path,
    report: Path | None = None,
) -> None:
    """Preserve a completed input report before later stages can fail."""
    stage = stages[-1]
    stage["status"] = "passed"
    stage["finished_at_utc"] = datetime.now(UTC).isoformat()
    if report is not None:
        destination = output / "input-stage-reports" / report.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(report, destination)
        stage["generated_report"] = destination.relative_to(output).as_posix()
        stage["generated_report_sha256"] = sha256(destination)
    write_json(output / "stage-progress.json", stages)


def capture_nonrouting(
    worktree: Path,
    output: Path,
    logs: Path,
    sources: list[dict[str, Any]],
    stages: list[dict[str, Any]],
    *,
    nzdep_workbook: Path | None = None,
) -> None:
    """Use the existing census, deprivation, rurality and demand materializers."""
    derived = worktree / "data/derived"
    population = derived / "stats-nz-population.parquet"
    notice = output / "sources/NOTICE.txt"
    notice.parent.mkdir(parents=True, exist_ok=True)
    notice.write_text(
        "Source: Stats NZ Tatauranga Aotearoa, 2023 Census SA2 and Urban Rural 2023 "
        "public aggregate layers. Source URLs, retrieval dates and exact hashes are "
        "recorded in the candidate receipt. CC BY 4.0 is recorded in the repository "
        "source receipts. Selected Census fields are joined to the candidate population; "
        "rurality is classified at official aggregate centroids. No endorsement is claimed. "
        "NZDep2023 attribution: University of Otago; the raw workbook is excluded. "
        "This candidate evaluation does not change historical source or publication approvals.\n",
        encoding="utf-8",
    )
    snapshots = worktree / ".candidate-sources/census-snapshot"
    begin_stage(stages, "census_stratifiers", output)
    census = import_materializer(worktree, "materialize_sa2_census_stratifiers")

    def census_getter(url: str) -> dict[str, Any]:
        query = dict(parse_qsl(urlsplit(url).query))
        prefix = "census-individuals" if "for_individuals_" in url else "census-households"
        page = int(query["resultOffset"]) // int(query["resultRecordCount"])
        name = f"{prefix}-page{page}.json"
        target = output / "sources/census" / name
        metadata = download(url, target, limit=8 * 1024 * 1024)
        parsed = read_object(target)
        sources.append({**metadata, "retained_path": target.relative_to(output).as_posix()})
        snapshots.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(target, snapshots / name)
        if sha256(snapshots / name) != metadata["sha256"]:
            raise ValueError("Census replay snapshot changed during copy")
        return parsed

    census.materialize(
        population,
        derived / "sa2-ethnicity.parquet",
        derived / "sa2-vehicle-access.parquet",
        derived / "sa2-demographic-allocation.parquet",
        worktree / "reports/sa2-census-stratifiers.json",
        getter=census_getter,
        snapshot_dir=snapshots,
    )
    finish_stage(stages, output, worktree / "reports/sa2-census-stratifiers.json")
    begin_stage(stages, "deprivation", output)
    private = worktree / ".candidate-sources"
    workbook = private / "NZDep2023_WgtAvSA2.xlsx"
    record = read_object(worktree / "data/public/receipts/input-freeze/candidate.nzdep2023.json")
    metadata = (
        download(record["url"], workbook, limit=2 * 1024 * 1024)
        if nzdep_workbook is None
        else copy_nzdep_workbook(nzdep_workbook, workbook)
    )
    if metadata["sha256"] != NZDEP_SHA256:
        raise ValueError("NZDep workbook differs from its approved source identity")
    sources.append(
        {
            **metadata,
            "recorded_source_url": public_url(record["url"]),
            "retained_path": None,
            "omission": "Raw workbook excluded from the common evidence artifact",
        }
    )
    python_command(
        worktree,
        "materialize_sa2_deprivation.py",
        [
            "--source",
            str(workbook),
            "--population",
            str(population),
        ],
        logs / "deprivation.log",
    )
    finish_stage(stages, output, worktree / "reports/sa2-deprivation.json")
    begin_stage(stages, "rurality", output)
    rurality = import_materializer(worktree, "materialize_sa2_rurality")
    cache = output / "sources/rurality"
    query = urlencode(
        {
            "where": "1=1",
            "outFields": "UR2023_V1_00,UR2023_V1_00_NAME,IUR2023_V1_00,IUR2023_V1_00_NAME",
            "returnGeometry": "true",
            "outSR": "4326",
            "f": "geojson",
        }
    )
    metadata = download(
        f"{rurality.ARCGIS_LAYER_URL}/query?{query}",
        cache / "stats-nz-ur2023-clipped.geojson",
        limit=128 * 1024 * 1024,
    )
    sources.append(
        {
            **metadata,
            "retained_path": (cache / "stats-nz-ur2023-clipped.geojson")
            .relative_to(output)
            .as_posix(),
        }
    )

    locks: dict[str, Any] = {}
    lock_registry = threading.Lock()

    def refinement_getter(url: str) -> dict[str, Any]:
        key = hashlib.sha256(public_url(url).encode()).hexdigest()
        target = output / "sources/rurality/raw" / f"{key}.json"
        with lock_registry:
            lock = locks.setdefault(key, threading.Lock())
        with lock:
            if not target.exists():
                sources.append(
                    {
                        **download(url, target, limit=8 * 1024 * 1024),
                        "retained_path": target.relative_to(output).as_posix(),
                    }
                )
            return read_object(target)

    rurality.materialize(
        derived / "sa2-routing-points.parquet",
        derived / "sa2-rurality.parquet",
        worktree / "reports/sa2-rurality.json",
        cache_dir=cache,
        source="arcgis",
        getter=refinement_getter,
        workers=4,
    )
    finish_stage(stages, output, worktree / "reports/sa2-rurality.json")
    begin_stage(stages, "national_demand", output)
    python_command(worktree, "materialize_national_demand_cells.py", [], logs / "demand.log")
    finish_stage(stages, output, worktree / "reports/national-demand-cells.json")


def analysis_plan() -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Generate all ten reports before running the cross-report validator."""
    return (
        ("materialize_national_analysis.py", ("--output", "reports/national-analysis")),
        ("materialize_treatment_delivery_scenarios.py", ()),
        ("materialize_distributional_equity.py", ()),
        ("materialize_capacity_cost_perspective.py", ()),
        ("materialize_resilience_sensitivity.py", ()),
        ("materialize_optimisation_comparison.py", ()),
        ("check_national_scientific_outputs.py", ()),
    )


def read_cross_report_validation(path: Path) -> dict[str, Any]:
    """Require an explicit successful result from the native cross-report validator."""
    validation = read_object(path)
    if validation.get("status") != "passed":
        raise ValueError("Candidate cross-report validation did not pass")
    return validation


def _modern_source_paths(reports: Path) -> dict[str, dict[str, str]]:
    """Add evidence bindings required by the newer incomplete-cost and frontier contracts."""
    paths: dict[str, dict[str, str]] = {}
    capacity = read_object(reports / "capacity-cost-perspective.json")
    if capacity.get("schema_version") == "1.1.0":
        paths["capacity-cost-perspective"] = {
            "reimbursement_source_receipt_sha256": (
                "data/public/receipts/input-freeze/candidate.healthnz-nta-2024.json"
            )
        }
    optimisation = read_object(reports / "optimisation-comparison.json")
    if optimisation.get("schema_version") == "1.1.0":
        paths["optimisation-comparison"] = {
            "scenario_summary_sha256": "reports/national-analysis/scenario_summary.json",
            "travel_cost_parameters_sha256": "reports/travel-cost-parameters.json",
        }
    treatment_path = reports / "treatment-delivery-scenarios.json"
    if treatment_path.is_file() and read_object(treatment_path).get("schema_version") == "1.1.0":
        paths["treatment-delivery-scenarios"] = {
            "scenario_catalogue_sha256": "scenarios/scenario-catalogue.yaml",
            "clinical_product_evidence_sha256": "data/public/clinical-pathway-evidence.yaml",
            "assumptions_sha256": "assumptions/assumptions.yaml",
        }
    return paths


def _binding_file(source_root: Path, relative: str, input_dir: Path, reports_root: Path) -> Path:
    """Resolve a declared binding in either a worktree or a retained candidate layout."""
    if relative.startswith("data/derived/"):
        return safe_file(input_dir, relative.removeprefix("data/derived/"))
    if relative.startswith("reports/"):
        return safe_file(reports_root, relative.removeprefix("reports/"))
    return safe_file(source_root, relative)


def _verify_frontier_source_bindings(
    source_root: Path, input_dir: Path, reports_root: Path
) -> dict[str, str]:
    """Bind the nested frontier to the actual candidate bytes, including the core receipt."""
    reports = reports_root / "national-analysis"
    report = read_object(reports / "optimisation-comparison.json")
    if report.get("schema_version") != "1.1.0":
        return {}
    paths = {
        "aggregate_demand": "data/derived/national-demand-cells.parquet",
        "baseline_osrm_routes": "data/derived/route-matrix.parquet",
        "travel_cost_parameters": "reports/travel-cost-parameters.json",
        "scenario_summary": "reports/national-analysis/scenario_summary.json",
        "core_receipt": "reports/national-analysis/receipt.json",
    }
    expected = {
        key: sha256(_binding_file(source_root, path, input_dir, reports_root))
        for key, path in paths.items()
    }
    if report.get("source_bound_frontier", {}).get("source_inputs") != expected:
        raise ValueError("Candidate source binding mismatch: source_bound_frontier")
    costs = read_object(
        _binding_file(source_root, paths["travel_cost_parameters"], input_dir, reports_root)
    )
    rate = [row for row in costs.get("parameters", []) if row.get("id") == "K01"]
    if (
        len(rate) != 1
        or report["source_bound_frontier"].get("vehicle_rate_nzd_per_km") != rate[0].get("value")
        or rate[0].get("unit") != "NZD_per_km"
        or rate[0].get("source_ids") != ["candidate.ird-kilometre-rates"]
    ):
        raise ValueError("Candidate frontier vehicle-rate projection differs from its bound input")
    return expected


def verify_source_bindings(
    worktree: Path, *, input_dir: Path | None = None, reports_root: Path | None = None
) -> dict[str, Any]:
    """Independently reject reports generated from stale or mixed input files."""
    input_dir = worktree / "data/derived" if input_dir is None else input_dir
    reports_root = worktree / "reports" if reports_root is None else reports_root
    reports = reports_root / "national-analysis"
    core = read_object(reports / "receipt.json")
    if core.get("status") != "completed_source_backed_aggregate_analysis":
        raise ValueError("Core candidate analysis did not complete")
    core_paths = {
        "aggregate_demand": "data/derived/national-demand-cells.parquet",
        "candidate_facilities": "data/derived/facility-registry.parquet",
        "baseline_osrm_routes": "data/derived/route-matrix.parquet",
        "spatial_sensitivity_osrm_routes": "data/derived/route-matrix-spatial-sensitivity.parquet",
        "travel_cost_parameters": "reports/travel-cost-parameters.json",
    }
    expected = {
        key: sha256(_binding_file(worktree, path, input_dir, reports_root))
        for key, path in core_paths.items()
    }
    if core.get("inputs") != expected:
        raise ValueError("Core reports do not bind the complete candidate input set")
    outputs = core.get("outputs", [])
    if len(outputs) != len(CORE_REPORTS) or {row.get("output") for row in outputs} != set(
        CORE_REPORTS
    ):
        raise ValueError("Core report receipt has an incomplete output set")
    for row in outputs:
        name = row["output"]
        if row.get("path") != f"{name}.json" or row.get("sha256") != sha256(
            reports / f"{name}.json"
        ):
            raise ValueError(f"Core report receipt does not bind output: {name}")
    demand = "data/derived/national-demand-cells.parquet"
    routes = "data/derived/route-matrix.parquet"
    scenario = "reports/national-analysis/scenario_summary.json"
    bindings = {
        "distributional-equity": {
            "demand_cells_sha256": demand,
            "route_matrix_sha256": routes,
            "ethnicity_sha256": "data/derived/sa2-ethnicity.parquet",
            "vehicle_access_sha256": "data/derived/sa2-vehicle-access.parquet",
        },
        "capacity-cost-perspective": {
            "scenario_summary_sha256": scenario,
            "national_demand_cells_sha256": "reports/national-demand-cells.json",
            "travel_cost_parameters_sha256": "reports/travel-cost-parameters.json",
        },
        "resilience-sensitivity": {
            "scenario_summary_sha256": scenario,
            "national_demand_cells_sha256": demand,
            "route_matrix_sha256": routes,
        },
        "optimisation-comparison": {
            "demand_cells_sha256": demand,
            "route_matrix_sha256": routes,
        },
    }
    for name, additions in _modern_source_paths(reports).items():
        bindings.setdefault(name, {}).update(additions)
    observed = {}
    for name, mapping in bindings.items():
        source_inputs = read_object(reports / f"{name}.json").get("source_inputs", {})
        observed[name] = {}
        for key, path in mapping.items():
            digest = sha256(_binding_file(worktree, path, input_dir, reports_root))
            if source_inputs.get(key) != digest:
                raise ValueError(f"Candidate source binding mismatch: {name}.{key}")
            observed[name][key] = digest
    return {
        "status": "passed",
        "core_inputs": expected,
        "extension_inputs": observed,
        "source_bound_frontier_inputs": _verify_frontier_source_bindings(
            worktree, input_dir, reports_root
        ),
    }


def numeric_differences(old: Any, new: Any, *, limit: int = 200) -> dict[str, Any]:
    """Compare observed values and explicitly retain structural/categorical changes."""
    changes: list[dict[str, Any]] = []
    structural: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    changed = 0

    def brief(value: Any) -> Any:
        if isinstance(value, dict):
            return {"object_keys": sorted(value)}
        if isinstance(value, list):
            return {"list_length": len(value)}
        if isinstance(value, str) and len(value) > 200:
            return value[:200] + "..."
        return value

    def note(kind: str, path: str, before: Any, after: Any) -> None:
        counts[kind] = counts.get(kind, 0) + 1
        if len(structural) < limit:
            structural.append(
                {
                    "kind": kind,
                    "path": path,
                    "historical": brief(before),
                    "candidate": brief(after),
                }
            )

    def visit(left: Any, right: Any, path: str) -> None:
        nonlocal changed
        if type(left) in {int, float} and type(right) in {int, float}:
            if not math.isfinite(left) or not math.isfinite(right):
                raise ValueError("Non-finite report value")
            if left != right:
                changed += 1
                if len(changes) < limit:
                    changes.append(
                        {
                            "path": path,
                            "historical": left,
                            "candidate": right,
                            "difference": right - left,
                        }
                    )
        elif isinstance(left, dict) and isinstance(right, dict):
            ignored = {"generated_at", "runtime_seconds", "source_inputs"}
            for key in sorted((left.keys() - right.keys()) - ignored):
                note("removed_mapping_key", f"{path}/{key}", left[key], None)
            for key in sorted((right.keys() - left.keys()) - ignored):
                note("added_mapping_key", f"{path}/{key}", None, right[key])
            for key in sorted((left.keys() & right.keys()) - ignored):
                visit(left[key], right[key], f"{path}/{key}")
        elif isinstance(left, list) and isinstance(right, list):
            for keys in ROW_KEYS:
                rows = [*left, *right]
                if rows and all(
                    isinstance(row, dict) and all(key in row for key in keys) for row in rows
                ):
                    before = {tuple(str(row[key]) for key in keys): row for row in left}
                    after = {tuple(str(row[key]) for key in keys): row for row in right}
                    if len(before) != len(left) or len(after) != len(right):
                        continue
                    for identity in sorted(before.keys() - after.keys()):
                        note(
                            "removed_identified_row",
                            f"{path}/{'|'.join(identity)}",
                            before[identity],
                            None,
                        )
                    for identity in sorted(after.keys() - before.keys()):
                        note(
                            "added_identified_row",
                            f"{path}/{'|'.join(identity)}",
                            None,
                            after[identity],
                        )
                    for identity in sorted(before.keys() & after.keys()):
                        visit(before[identity], after[identity], f"{path}/{'|'.join(identity)}")
                    return
            for index, (before, after) in enumerate(zip(left, right, strict=False)):
                visit(before, after, f"{path}/{index}")
            for index in range(min(len(left), len(right)), max(len(left), len(right))):
                note(
                    "removed_sequence_item" if index < len(left) else "added_sequence_item",
                    f"{path}/{index}",
                    left[index] if index < len(left) else None,
                    right[index] if index < len(right) else None,
                )
        elif type(left) is not type(right):
            note("type_or_null_transition", path, left, right)
        elif left != right:
            note("categorical_change", path, left, right)

    if limit < 0:
        raise ValueError("Numeric difference limit must be non-negative")
    visit(old, new, "")
    structural_count = sum(counts.values())
    return {
        "changed_numeric_values": changed,
        "retained": changes,
        "truncated": changed > len(changes),
        "structural_change_counts": counts,
        "structural_changes": structural,
        "structural_details_truncated": structural_count > len(structural),
        "comparison_boundary": (
            "Recorded historical report values only; missing original data are not inferred. "
            "Source-input identities are checked separately; runtime and timestamps are excluded."
        ),
    }


def retain_outputs(worktree: Path, output: Path, candidate_id: str) -> dict[str, dict[str, Any]]:
    """Retain generated candidate inputs/reports without the raw NZDep workbook."""
    for relative in ("data/derived", "reports/national-analysis"):
        destination = output / (
            "inputs" if relative == "data/derived" else "reports/national-analysis"
        )
        shutil.copytree(
            worktree / relative,
            destination,
            ignore=shutil.ignore_patterns(".gitkeep") if relative == "data/derived" else None,
        )
    for name in (
        "sa2-census-stratifiers",
        "sa2-deprivation",
        "sa2-rurality",
        "national-demand-cells",
        "national-demand-calibration",
        "travel-cost-parameters",
    ):
        shutil.copyfile(worktree / f"reports/{name}.json", output / f"reports/{name}.json")
    for name in REPORT_NAMES:
        report = output / f"reports/national-analysis/{name}.json"
        write_json(
            report.with_suffix(".candidate.json"),
            {
                "candidate_id": candidate_id,
                "report_sha256": sha256(report),
                "qualification": "unqualified_candidate_evaluation",
                "historical_scientific_replay_passed": False,
                "replacement_freeze_approved": False,
                "metadata_notice": "Native generator wording is preserved; input identities belong to this candidate",
            },
        )
    return {
        path.relative_to(output).as_posix(): {"bytes": path.stat().st_size, "sha256": sha256(path)}
        for path in sorted(output.rglob("*"))
        if path.is_file() and path != output / "receipt.json"
    }


def evaluate(
    candidate_dir: Path,
    output: Path,
    *,
    root: Path = ROOT,
    nzdep_workbook: Path | None = None,
    routing_source_revision: str | None = None,
) -> dict[str, Any]:
    """Generate and validate candidate science without changing received frozen evidence."""
    receipt = validate_routing_receipt(candidate_dir)
    head = validate_source_revisions(root, receipt, routing_source_revision)
    protected = tracked_snapshot(root)
    if nzdep_workbook is not None:
        validate_nzdep_workbook(nzdep_workbook)
    if output.exists() or not output.resolve().is_relative_to(candidate_dir.resolve()):
        raise ValueError("Scientific output must be a new directory inside the candidate artifact")
    output.mkdir(parents=True)
    logs = output / "logs"
    logs.mkdir()
    (output / "README.md").write_text(
        "# Unqualified scientific candidate evaluation\n\n"
        "These files evaluate a separately identified source vintage in an isolated worktree. "
        "They are not an exact historical replay, an adopted replacement freeze, a release, "
        "clinical guidance or an operational recommendation. Native report contents are retained "
        "with candidate sidecars. Literal legacy generator wording about frozen inputs does not "
        "qualify this candidate. The receipt binds actual candidate input and output hashes.\n\n"
        "The raw NZDep workbook is intentionally excluded. Its verified retrieval hash "
        "and derived input remain recorded; the rurality source geometry is retained. "
        "Historical source files and published reports are unchanged.\n",
        encoding="utf-8",
    )
    sources: list[dict[str, Any]] = []
    stages: list[dict[str, Any]] = []
    result = {
        "schema_version": "1.0.0",
        "candidate_id": receipt["candidate_id"],
        "source_revision": head,
        "analysis_source_revision": head,
        "routing_source_revision": receipt["source_revision"],
        "explicit_routing_source_revision": routing_source_revision,
        "protected_files": protected,
        "routing_receipt_sha256": sha256(candidate_dir / "receipt.json"),
        "started_at_utc": datetime.now(UTC).isoformat(),
        "disk_free_bytes_start": shutil.disk_usage(output).free,
        "local_use_only": True,
        "replacement_freeze_approved": False,
        "historical_scientific_replay_passed": False,
        "complete_historical_make_check_passed": False,
        "qualification": "unqualified_candidate_evaluation",
        "source_captures": sources,
        "stages": stages,
    }
    try:
        with detached_worktree(root, head) as worktree:
            try:
                for name in (*REPORT_NAMES, "receipt"):
                    (worktree / f"reports/national-analysis/{name}.json").unlink(missing_ok=True)
                copy_candidate_inputs(candidate_dir, worktree, receipt["files"])
                historical = {
                    name: read_object(root / f"reports/national-analysis/{name}.json")
                    for name in REPORT_NAMES
                }
                capture_nonrouting(
                    worktree,
                    output,
                    logs,
                    sources,
                    stages,
                    nzdep_workbook=nzdep_workbook,
                )
                verify_captures(output, sources)
                for script, arguments in analysis_plan():
                    begin_stage(stages, script, output)
                    python_command(
                        worktree, script, list(arguments), logs / f"{Path(script).stem}.log"
                    )
                    finish_stage(stages, output)
                result["cross_report_validation"] = read_cross_report_validation(
                    logs / "check_national_scientific_outputs.log"
                )
                result["source_binding_validation"] = verify_source_bindings(worktree)
                result["numeric_report_comparison"] = {
                    name: numeric_differences(
                        historical[name],
                        read_object(worktree / f"reports/national-analysis/{name}.json"),
                        limit=100,
                    )
                    for name in REPORT_NAMES
                }
                write_json(
                    output / "numeric-report-comparison.json", result["numeric_report_comparison"]
                )
                verify_captures(output, sources)
                result["files"] = retain_outputs(worktree, output, receipt["candidate_id"])
                result["status"] = "candidate_scientific_reports_materialized_and_validated"
            except Exception:
                if stages and stages[-1]["status"] == "running":
                    stages[-1]["status"] = "failed"
                    stages[-1]["finished_at_utc"] = datetime.now(UTC).isoformat()
                    write_json(output / "stage-progress.json", stages)
                partial = output / "partial-inputs"
                if (worktree / "data/derived").exists():
                    shutil.copytree(
                        worktree / "data/derived",
                        partial,
                        ignore=shutil.ignore_patterns(".gitkeep"),
                    )
                for name in (*REPORT_NAMES, "receipt"):
                    path = worktree / f"reports/national-analysis/{name}.json"
                    if path.is_file():
                        destination = output / "partial-reports" / path.name
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(path, destination)
                result["partial_files"] = {
                    path.relative_to(output).as_posix(): {
                        "bytes": path.stat().st_size,
                        "sha256": sha256(path),
                    }
                    for directory in ("partial-inputs", "partial-reports", "input-stage-reports")
                    for path in sorted((output / directory).rglob("*"))
                    if path.is_file()
                }
                result["partial_claim_boundary"] = (
                    "Failed candidate evaluation. Inputs may be copied or partially generated; "
                    "only passed stages in stage-progress.json establish completed generation. "
                    "Historical national report files were removed from the isolated worktree "
                    "before generation, so partial reports do not include untouched historical reports."
                )
                raise
    except Exception as error:
        result["status"] = "candidate_scientific_evaluation_failed"
        result["failure_type"] = type(error).__name__
        raise
    finally:
        verify_tracked_snapshot(root, protected)
        result["historical_freeze_unchanged"] = True
        result["finished_at_utc"] = datetime.now(UTC).isoformat()
        result["disk_free_bytes_end"] = shutil.disk_usage(output).free
        result.setdefault("status", "candidate_scientific_evaluation_failed")
        write_json(output / "receipt.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--nzdep-workbook", type=Path)
    parser.add_argument("--routing-source-revision")
    args = parser.parse_args()
    result = evaluate(
        args.candidate_dir.resolve(),
        args.output.resolve(),
        nzdep_workbook=args.nzdep_workbook,
        routing_source_revision=args.routing_source_revision,
    )
    print(
        json.dumps(
            {
                "status": result["status"],
                "candidate_id": result["candidate_id"],
                "source_revision": result["source_revision"],
                "analysis_source_revision": result["analysis_source_revision"],
                "routing_source_revision": result["routing_source_revision"],
                "historical_scientific_replay_passed": False,
                "replacement_freeze_approved": False,
                "historical_freeze_unchanged": result["historical_freeze_unchanged"],
                "cross_report_validation": result["cross_report_validation"],
                "source_binding_validation": result["source_binding_validation"],
                "numeric_report_comparison": {
                    name: {
                        **summary,
                        "retained": summary["retained"][:8],
                        "structural_changes": summary["structural_changes"][:8],
                        "log_detail_truncated": (
                            len(summary["retained"]) > 8 or len(summary["structural_changes"]) > 8
                        ),
                    }
                    for name, summary in result["numeric_report_comparison"].items()
                },
                "receipt_sha256": sha256(args.output / "receipt.json"),
            },
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
