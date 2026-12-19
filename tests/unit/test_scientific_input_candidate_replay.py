"""Boundary and coherence checks for isolated scientific candidate evaluation."""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/replay_scientific_input_candidate.py"
SPEC = importlib.util.spec_from_file_location("candidate_scientific_replay_tests", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
replay = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = replay
SPEC.loader.exec_module(replay)


def write(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture
def candidate(tmp_path: Path) -> Path:
    directory = tmp_path / "candidate"
    directory.mkdir()
    files = {}
    for relative in replay.REQUIRED_FILES:
        path = directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"synthetic inventory fixture: {relative}".encode())
        files[relative] = {"bytes": path.stat().st_size, "sha256": replay.sha256(path)}
    write(
        directory / "receipt.json",
        {
            "schema_version": "1.0.0",
            "candidate_id": "test-candidate",
            "source_revision": "a" * 40,
            "status": replay.EXPECTED_STATUS,
            "local_use_only": True,
            "replacement_freeze_approved": False,
            "historical_freeze_unchanged": True,
            "historical_scientific_replay_passed": False,
            "files": files,
            "protected_files": {"data/public/input-freeze.yaml": "b" * 64},
        },
    )
    return directory


def test_complete_candidate_inventory_is_accepted(candidate: Path) -> None:
    receipt = replay.validate_routing_receipt(candidate)
    assert set(receipt["files"]) == set(replay.REQUIRED_FILES)
    assert receipt["historical_scientific_replay_passed"] is False


def test_tampered_input_fails_before_creating_outputs(candidate: Path) -> None:
    path = candidate / "inputs/route-matrix.parquet"
    original = path.read_bytes()
    path.write_bytes(b"x" * len(original))
    output = candidate / "scientific-replay"
    with pytest.raises(ValueError, match="hash mismatch"):
        replay.evaluate(candidate, output, root=candidate.parent)
    assert not output.exists()
    assert path.read_bytes() == b"x" * len(original)


@pytest.mark.parametrize(
    "field",
    [
        "replacement_freeze_approved",
        "historical_scientific_replay_passed",
    ],
)
def test_candidate_cannot_assert_frozen_approval(candidate: Path, field: str) -> None:
    receipt = replay.read_object(candidate / "receipt.json")
    receipt[field] = True
    write(candidate / "receipt.json", receipt)
    with pytest.raises(ValueError, match="candidate boundaries"):
        replay.validate_routing_receipt(candidate)


def test_missing_required_input_is_rejected(candidate: Path) -> None:
    receipt = replay.read_object(candidate / "receipt.json")
    del receipt["files"]["population/population.parquet"]
    write(candidate / "receipt.json", receipt)
    with pytest.raises(ValueError, match="required scientific input"):
        replay.validate_routing_receipt(candidate)


def test_inventory_cannot_escape_selected_artifact(candidate: Path) -> None:
    outside = candidate.parent / "outside.json"
    outside.write_bytes(b"outside")
    receipt = replay.read_object(candidate / "receipt.json")
    receipt["files"]["../outside.json"] = {
        "bytes": outside.stat().st_size,
        "sha256": replay.sha256(outside),
    }
    write(candidate / "receipt.json", receipt)
    with pytest.raises(ValueError, match="Unsafe receipt path"):
        replay.validate_routing_receipt(candidate)


def test_inventory_rejects_symlink_sources(candidate: Path) -> None:
    path = candidate / "inputs/route-matrix.parquet"
    outside = candidate.parent / "outside.parquet"
    outside.write_bytes(path.read_bytes())
    path.unlink()
    path.symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        replay.validate_routing_receipt(candidate)


def test_protected_source_modification_is_detected(tmp_path: Path) -> None:
    source = tmp_path / "reports/frozen.json"
    write(source, {"historical": 1})
    protected = {"reports/frozen.json": replay.sha256(source)}
    replay.verify_protected(tmp_path, protected)
    write(source, {"historical": 2})
    with pytest.raises(ValueError, match="Protected source changed"):
        replay.verify_protected(tmp_path, protected)


@pytest.fixture
def bound_tree(tmp_path: Path) -> Path:
    root = tmp_path / "worktree"
    input_paths = (
        "data/derived/national-demand-cells.parquet",
        "data/derived/facility-registry.parquet",
        "data/derived/route-matrix.parquet",
        "data/derived/route-matrix-spatial-sensitivity.parquet",
        "data/derived/sa2-ethnicity.parquet",
        "data/derived/sa2-vehicle-access.parquet",
        "reports/national-demand-cells.json",
        "reports/travel-cost-parameters.json",
    )
    for relative in input_paths:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"binding fixture: {relative}".encode())
    reports = root / "reports/national-analysis"
    outputs = []
    for name in replay.CORE_REPORTS:
        path = reports / f"{name}.json"
        write(path, {"synthetic_binding_fixture": name})
        outputs.append({"output": name, "path": path.name, "sha256": replay.sha256(path)})

    def digest(relative: str) -> str:
        return replay.sha256(root / relative)

    write(
        reports / "receipt.json",
        {
            "status": "completed_source_backed_aggregate_analysis",
            "inputs": {
                "aggregate_demand": digest("data/derived/national-demand-cells.parquet"),
                "candidate_facilities": digest("data/derived/facility-registry.parquet"),
                "baseline_osrm_routes": digest("data/derived/route-matrix.parquet"),
                "spatial_sensitivity_osrm_routes": digest(
                    "data/derived/route-matrix-spatial-sensitivity.parquet"
                ),
                "travel_cost_parameters": digest("reports/travel-cost-parameters.json"),
            },
            "outputs": outputs,
        },
    )
    demand = digest("data/derived/national-demand-cells.parquet")
    routes = digest("data/derived/route-matrix.parquet")
    scenario = digest("reports/national-analysis/scenario_summary.json")
    bindings = {
        "distributional-equity": {
            "demand_cells_sha256": demand,
            "route_matrix_sha256": routes,
            "ethnicity_sha256": digest("data/derived/sa2-ethnicity.parquet"),
            "vehicle_access_sha256": digest("data/derived/sa2-vehicle-access.parquet"),
        },
        "capacity-cost-perspective": {
            "scenario_summary_sha256": scenario,
            "national_demand_cells_sha256": digest("reports/national-demand-cells.json"),
            "travel_cost_parameters_sha256": digest("reports/travel-cost-parameters.json"),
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
    for name, source in bindings.items():
        write(reports / f"{name}.json", {"source_inputs": source})
    return root


def test_actual_source_hash_coherence_passes(bound_tree: Path) -> None:
    result = replay.verify_source_bindings(bound_tree)
    assert result["status"] == "passed"
    assert len(result["extension_inputs"]) == 4


@pytest.mark.parametrize("name", replay.EXTENSIONS)
def test_stale_extension_input_is_rejected(bound_tree: Path, name: str) -> None:
    path = bound_tree / f"reports/national-analysis/{name}.json"
    report = replay.read_object(path)
    key = next(iter(report["source_inputs"]))
    report["source_inputs"][key] = "0" * 64
    write(path, report)
    with pytest.raises(ValueError, match=f"Candidate source binding mismatch: {name}"):
        replay.verify_source_bindings(bound_tree)


def test_core_cannot_use_a_different_demand_generation(bound_tree: Path) -> None:
    path = bound_tree / "reports/national-analysis/receipt.json"
    receipt = replay.read_object(path)
    receipt["inputs"]["aggregate_demand"] = "0" * 64
    write(path, receipt)
    with pytest.raises(ValueError, match="complete candidate input set"):
        replay.verify_source_bindings(bound_tree)


def test_modified_native_output_is_detected(bound_tree: Path) -> None:
    write(bound_tree / "reports/national-analysis/scenario_summary.json", {"changed": True})
    with pytest.raises(ValueError, match="does not bind output"):
        replay.verify_source_bindings(bound_tree)


def test_validator_runs_after_all_report_generators() -> None:
    names = [name for name, _ in replay.analysis_plan()]
    assert names[-1] == "check_national_scientific_outputs.py"
    assert set(names[:-1]) == {
        "materialize_national_analysis.py",
        "materialize_treatment_delivery_scenarios.py",
        "materialize_distributional_equity.py",
        "materialize_capacity_cost_perspective.py",
        "materialize_resilience_sensitivity.py",
        "materialize_optimisation_comparison.py",
    }


def test_numeric_comparison_aligns_rows_and_ignores_timings() -> None:
    old = {
        "rows": [
            {"configuration_id": "a", "mean": 12.0, "runtime_seconds": 1.0},
            {"configuration_id": "b", "mean": 24.0, "runtime_seconds": 2.0},
        ]
    }
    new = {
        "rows": [
            {"configuration_id": "b", "mean": 24.0, "runtime_seconds": 9.0},
            {"configuration_id": "a", "mean": 10.0, "runtime_seconds": 8.0},
        ]
    }
    result = replay.numeric_differences(old, new)
    assert result["changed_numeric_values"] == 1
    assert result["retained"] == [
        {"path": "/rows/a/mean", "historical": 12.0, "candidate": 10.0, "difference": -2.0},
    ]


def test_numeric_comparison_bounds_details_without_inventing_missing_values() -> None:
    old: dict[str, Any] = {"a": 1, "b": 2, "flag": False}
    new = {"a": 3, "b": 4, "flag": True, "new_population_total": 100}
    result = replay.numeric_differences(old, new, limit=1)
    assert result["changed_numeric_values"] == 2
    assert len(result["retained"]) == 1
    assert result["truncated"] is True
    assert "new_population_total" not in str(result["retained"])


def test_nonfinite_comparison_fails_closed() -> None:
    with pytest.raises(ValueError, match="Non-finite"):
        replay.numeric_differences({"value": 1.0}, {"value": float("nan")})


def test_query_credentials_are_redacted_case_insensitively() -> None:
    value = replay.public_url(
        "https://example.test/query?layer=111198&KeY=alpha&TOKEN=beta"
        "&Api_Key=gamma&Access_Token=delta"
    )
    assert value == "https://example.test/query?layer=111198"


@pytest.mark.parametrize(
    "payload",
    [
        b'{"echo":"private a&b"}',
        b'{"echo":"private%20a%26b"}',
        b'{"echo":"private+a%26b"}',
    ],
)
def test_encoded_token_echo_is_rejected(payload: bytes) -> None:
    with pytest.raises(ValueError, match="echoed an access token"):
        replay.refuse_token_echo("https://example.test/?Api_Key=private%20a%26b", payload)


def test_echoing_download_writes_no_payload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Response:
        status = 200
        url = "https://example.test/?key=private-query-value"
        headers: ClassVar[dict[str, str]] = {}

        def __enter__(self) -> Any:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self, _limit: int) -> bytes:
            return b'{"echo":"private-query-value"}'

    monkeypatch.setattr(replay, "urlopen", lambda *_args, **_kwargs: Response())
    target = tmp_path / "retained/source.json"
    with pytest.raises(ValueError, match="echoed an access token"):
        replay.download(Response.url, target, limit=1024)
    assert not target.exists()


def test_retained_capture_mutation_is_detected(tmp_path: Path) -> None:
    path = tmp_path / "sources/census.json"
    write(path, {"features": [1]})
    record = {
        "retained_path": "sources/census.json",
        "bytes": path.stat().st_size,
        "sha256": replay.sha256(path),
    }
    replay.verify_captures(tmp_path, [record])
    write(path, {"features": [2]})
    with pytest.raises(ValueError, match="Retained source capture changed"):
        replay.verify_captures(tmp_path, [record])


def test_structural_and_null_changes_are_visible() -> None:
    old = {
        "rows": [
            {"configuration_id": "a", "mean": 12.0, "selected": ["site-1"]},
            {"configuration_id": "removed", "mean": 9.0},
        ],
        "removed_key": 1,
    }
    new = {
        "rows": [
            {"configuration_id": "a", "mean": None, "selected": ["site-2"]},
            {"configuration_id": "added", "mean": 10.0},
        ],
        "added_key": 2,
    }
    result = replay.numeric_differences(old, new)
    assert result["structural_change_counts"] == {
        "removed_mapping_key": 1,
        "added_mapping_key": 1,
        "removed_identified_row": 1,
        "added_identified_row": 1,
        "type_or_null_transition": 1,
        "categorical_change": 1,
    }
    assert result["changed_numeric_values"] == 0


def test_failed_stage_retains_new_inputs_without_old_reports(
    candidate: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "repo"
    frozen = root / "data/public/input-freeze.yaml"
    frozen.parent.mkdir(parents=True)
    frozen.write_text("frozen-source", encoding="utf-8")
    receipt = replay.read_object(candidate / "receipt.json")
    receipt["protected_files"] = {"data/public/input-freeze.yaml": replay.sha256(frozen)}
    write(candidate / "receipt.json", receipt)
    worktree = tmp_path / "detached"
    for name in replay.REPORT_NAMES:
        write(root / f"reports/national-analysis/{name}.json", {"historical": name})
        write(worktree / f"reports/national-analysis/{name}.json", {"historical": name})
    original = (root / "reports/national-analysis/scenario_summary.json").read_bytes()

    @contextmanager
    def isolated(_root: Path, _revision: str) -> Iterator[Path]:
        yield worktree

    def fail_after_input(
        current: Path,
        output: Path,
        _logs: Path,
        _sources: Any,
        stages: Any,
    ) -> None:
        replay.begin_stage(stages, "fixture_failure", output)
        (current / "data/derived/sa2-ethnicity.parquet").write_bytes(b"generated-before-failure")
        write(current / "reports/national-analysis/scenario_summary.json", {"candidate": True})
        raise RuntimeError("Synthetic generator failure")

    monkeypatch.setattr(replay, "detached_worktree", isolated)
    monkeypatch.setattr(
        replay.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(stdout="a" * 40 + "\n")
    )
    monkeypatch.setattr(replay, "capture_nonrouting", fail_after_input)
    output = candidate / "scientific-replay"
    with pytest.raises(RuntimeError, match="Synthetic generator failure"):
        replay.evaluate(candidate, output, root=root)
    assert (
        output / "partial-inputs/sa2-ethnicity.parquet"
    ).read_bytes() == b"generated-before-failure"
    assert {path.name for path in (output / "partial-reports").iterdir()} == {
        "scenario_summary.json"
    }
    assert (root / "reports/national-analysis/scenario_summary.json").read_bytes() == original
    failed = replay.read_object(output / "receipt.json")
    assert failed["status"] == "candidate_scientific_evaluation_failed"
    assert failed["historical_freeze_unchanged"] is True
    assert failed["stages"][-1]["status"] == "failed"
    assert failed["historical_scientific_replay_passed"] is False
