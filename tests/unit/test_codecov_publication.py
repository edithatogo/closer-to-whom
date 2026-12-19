"""Real native measurement and data-only publication boundaries; no provider calls."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import coverage
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/ci.yml"
SOURCE = "src/closer_to_whom/choice.py"
OMITTED = "src/closer_to_whom/dashboard/app.py"
EXPORTER_SPEC = importlib.util.spec_from_file_location(
    "closer_codecov_publication", ROOT / "scripts/prepare_codecov_report.py"
)
assert EXPORTER_SPEC is not None and EXPORTER_SPEC.loader is not None
EXPORTER = importlib.util.module_from_spec(EXPORTER_SPEC)
EXPORTER_SPEC.loader.exec_module(EXPORTER)


def _workflow():
    return yaml.safe_load(WORKFLOW.read_text())


def _publisher():
    jobs = _workflow()["jobs"]
    assert "publish-codecov" in jobs, "the successful native artifact needs a publisher"
    return jobs["publish-codecov"]


def test_native_producer_and_application_gate_remain_unchanged():
    jobs = _workflow()["jobs"]
    assert jobs["test-matrix"]["strategy"]["matrix"] == {"python": ["3.14"]}
    matrix_steps = {step.get("name"): step for step in jobs["test-matrix"]["steps"]}
    assert matrix_steps["Install project"]["run"] == "uv sync --locked --extra dev --extra geo"
    assert matrix_steps["Unit, property, and contract tests"]["run"] == (
        "uv run pytest -q --no-cov tests/unit tests/property tests/contract"
    )
    steps = {step.get("name"): step for step in jobs["full"]["steps"]}
    assert any(step.get("run") == "uv sync --locked --all-extras" for step in jobs["full"]["steps"])
    assert steps["Test with coverage"]["run"] == (
        "uv run pytest -q --cov=closer_to_whom --cov-report=xml "
        "--cov-report=term-missing --cov-fail-under=89"
    )
    assert steps["Static quality"]["run"].splitlines() == [
        "uv run ruff format --check src tests scripts",
        "uv run ruff check src tests scripts",
        "uv run mypy src",
        "uv run pyright src",
    ]
    assert steps["Contracts and boundaries"]["run"].splitlines() == [
        "uv run python scripts/check_contracts.py",
        "uv run python scripts/check_claim_boundaries.py",
        "uv run python scripts/check_privacy_and_licences.py",
        "uv run python scripts/secret_scan.py",
    ]
    assert steps["Reproducibility"]["run"] == "uv run python scripts/check_reproducibility.py"
    assert steps["JAX differential"]["run"] == "uv run python scripts/jax_differential.py"
    assert steps["Upload coverage"]["with"] == {
        "name": "coverage",
        "path": "coverage.xml",
        "if-no-files-found": "error",
    }


def test_only_isolated_publisher_can_request_an_oidc_token():
    job = _publisher()
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert _workflow()["permissions"] == {"contents": "read"}
    for name, other_job in _workflow()["jobs"].items():
        if name != "publish-codecov":
            assert other_job.get("permissions", {}).get("id-token", "none") == "none"
    assert "environment" not in job
    assert job["needs"] == "full"
    assert "github.event.pull_request.head.repo.full_name == github.repository" in job["if"]
    assert "github.ref == 'refs/heads/main'" in job["if"]
    assert "github.repository == 'edithatogo/closer-to-whom'" in job["if"]
    assert not any("checkout@" in step.get("uses", "") for step in job["steps"])
    upload = next(step for step in job["steps"] if "codecov-action@" in step.get("uses", ""))
    assert upload["uses"] == "codecov/codecov-action@303a32d7a59b442fa8d48b6a1cc6825c09c847a5"
    options = upload["with"]
    assert options["use_oidc"] is True and "token" not in options
    assert "CODECOV_TOKEN" not in yaml.safe_dump(job)
    assert "secrets." not in yaml.safe_dump(job)
    assert options["version"] == "v11.3.2" and options["plugins"] == "noop"
    for name in (
        "disable_search",
        "disable_file_fixes",
        "disable_safe_directory",
        "disable_telem",
        "cleanup",
        "fail_ci_if_error",
    ):
        assert options[name] is True
    assert options["files"] == "${{ env.CODECOV_ARTIFACT_DIR }}/coverage.xml"
    assert options["working-directory"] == options["root_dir"] == "${{ env.CODECOV_NETWORK_DIR }}"
    assert options["override_commit"] == "${{ needs.full.outputs.source_sha }}"
    assert options["override_branch"] == "${{ github.head_ref || github.ref_name }}"
    assert options["override_pr"] == "${{ github.event.pull_request.number || '' }}"
    assert options["slug"] == "edithatogo/closer-to-whom"


def test_publisher_binds_exact_artifact_and_literal_verifier():
    job = _publisher()
    producer = _workflow()["jobs"]["full"]
    assert producer["outputs"]["coverage_artifact_id"] == (
        "${{ steps.coverage_artifact.outputs.artifact-id }}"
    )
    download = next(step for step in job["steps"] if "download-artifact@" in step.get("uses", ""))
    assert download["with"]["artifact-ids"] == "${{ needs.full.outputs.coverage_artifact_id }}"
    assert download["with"]["digest-mismatch"] == "error"
    assert "name" not in download["with"] and "github-token" not in download["with"]
    verifier = next(step for step in job["steps"] if step.get("id") == "verify_coverage")
    assert verifier["env"]["EXPECTED_CONTEXT_SHA"] == "${{ github.sha }}"
    assert "python -I - <<'PY'" in verifier["run"]
    for forbidden in ("eval(", "exec(", "pickle", "importlib", "subprocess", "os.system"):
        assert forbidden not in verifier["run"]
    assert "scripts/" not in verifier["run"]
    steps = producer["steps"]
    export_position = next(i for i, step in enumerate(steps) if step.get("id") == "coverage_report")
    native_position = next(
        i for i, step in enumerate(steps) if step.get("name") == "Test with coverage"
    )
    assert export_position > native_position
    command = steps[export_position]["run"]
    assert "python -m coverage json \\" in command
    assert "--fail-under=89" in command
    assert '--native-json "$RUNNER_TEMP/closer-native-coverage.json"' in command


@pytest.fixture
def measurement(tmp_path):
    root = tmp_path / "source with spaces"
    package = root / "src/closer_to_whom"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('"""Ordinary synthetic fixture."""\n')
    (package / "choice.py").write_text(
        "def choose(value):\n    if value:\n        return 7\n    return 9\n\nchoose(True)\n"
    )
    (package / "unused.py").write_text("def unused():\n    return 11\n")
    (package / "empty.py").write_text("")
    (package / "dashboard").mkdir()
    (package / "dashboard/__init__.py").write_text('"""Unexecuted package boundary."""\n')
    (package / "dashboard/app.py").write_text(
        "raise RuntimeError('omitted fixture must not run')\n"
    )
    (root / "pyproject.toml").write_text(
        '[tool.coverage.run]\nbranch = true\nparallel = true\nsource = ["closer_to_whom"]\n'
        'omit = ["src/closer_to_whom/dashboard/app.py"]\n'
        "[tool.coverage.report]\nfail_under = 89\n"
    )
    (root / "uv.lock").write_text(
        f'[[package]]\nname = "coverage"\nversion = "{coverage.__version__}"\n'
    )
    for args in (
        ["init", "-q"],
        ["config", "core.autocrlf", "false"],
        ["config", "commit.gpgSign", "false"],
        ["config", "core.hooksPath", "/dev/null"],
        ["config", "user.name", "Synthetic fixture"],
        ["config", "user.email", "fixture@example.invalid"],
        ["add", "."],
        ["commit", "-qm", "ordinary fixture"],
    ):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root).decode().strip()
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("COVERAGE_") and key != "PYTHONPATH"
    }
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            (
                "import coverage,importlib,sys; from pathlib import Path; "
                "sys.path.insert(0,str(Path('src').resolve())); "
                "c=coverage.Coverage(data_file='.coverage',config_file='pyproject.toml',"
                "data_suffix=False); "
                "c.start(); importlib.import_module('closer_to_whom.choice'); c.stop(); c.save(); "
                "c.json_report(outfile=sys.argv[1]); c.xml_report(outfile='coverage.xml')"
            ),
            str(tmp_path / "native-coverage.json"),
        ],
        cwd=root,
        env=env,
        check=True,
        capture_output=True,
    )
    return root, commit


def _export(measurement, output):
    root, commit = measurement
    return EXPORTER.export_report(
        root,
        output,
        native_json_path=root.parent / "native-coverage.json",
        expected_commit=commit,
        run_id="123",
        run_attempt="2",
    )


def test_real_database_preserves_partial_missed_and_empty_files(measurement, tmp_path):
    active = coverage.Coverage.current()
    previous = Path.cwd()
    output = tmp_path / "artifact"
    receipt = _export(measurement, output)
    assert coverage.Coverage.current() is active
    assert Path.cwd() == previous
    # Do not finalize pytest-cov's live collector while its test run is in progress.
    # A separate owned collector admits both the exporter and fixture source, then
    # checks its completed data so an accidental fixture execution remains visible.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("COVERAGE_") and key != "PYTHONPATH"
    }
    completed = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            (
                "import coverage, importlib.util, json, sys\n"
                "from pathlib import Path\n"
                "helper, source, commit, output, native = sys.argv[1:]\n"
                "spec = importlib.util.spec_from_file_location('owned_exporter', helper)\n"
                "module = importlib.util.module_from_spec(spec)\n"
                "spec.loader.exec_module(module)\n"
                "collector = coverage.Coverage(data_file=None, config_file=False, "
                "branch=True, include=[helper, source + '/src/closer_to_whom/*'])\n"
                "before = Path.cwd()\n"
                "collector.start()\n"
                "try:\n"
                "    module.export_report(Path(source), Path(output), "
                "native_json_path=Path(native), expected_commit=commit, "
                "run_id='123', run_attempt='2')\n"
                "    assert coverage.Coverage.current() is collector\n"
                "    assert Path.cwd() == before\n"
                "finally:\n"
                "    collector.stop()\n"
                "print(json.dumps(sorted(collector.get_data().measured_files())))\n"
            ),
            str(ROOT / "scripts/prepare_codecov_report.py"),
            str(measurement[0]),
            measurement[1],
            str(tmp_path / "collector-artifact"),
            str(measurement[0].parent / "native-coverage.json"),
        ],
        cwd=ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(completed.stdout) == [str(ROOT / "scripts/prepare_codecov_report.py")]
    assert receipt["source_sha"] == measurement[1]
    assert receipt["totals"]["files"] == 5
    assert receipt["totals"]["num_branches"] == 2
    assert receipt["totals"]["covered_branches"] == 1
    files = {item["path"]: item for item in receipt["source_files"]}
    assert files["src/closer_to_whom/__init__.py"]["executable_lines"] == 0
    assert files["src/closer_to_whom/empty.py"]["source_lines"] == 0
    assert files["src/closer_to_whom/empty.py"]["executable_lines"] == 0
    assert [item["path"] for item in receipt["excluded_source_files"]] == [OMITTED]
    assert OMITTED not in files
    assert {path.name for path in output.iterdir()} == {"coverage.xml", "receipt.json"}
    assert str(measurement[0]) not in (output / "coverage.xml").read_text()
    assert "omitted fixture must not run" not in (output / "receipt.json").read_text()
    xml = ET.fromstring((output / "coverage.xml").read_bytes())
    classes = {item.get("filename"): item for item in xml.findall(".//class")}
    assert set(classes) == set(files)
    assert all(
        line.get("hits") == "0"
        for line in classes["src/closer_to_whom/unused.py"].findall("./lines/line")
    )
    assert any(
        line.get("condition-coverage") == "50% (1/2)"
        for line in classes[SOURCE].findall("./lines/line")
    )
    assert (
        receipt["report"]["sha256"]
        == hashlib.sha256((output / "coverage.xml").read_bytes()).hexdigest()
    )


@pytest.mark.parametrize(
    "fault",
    [
        "omit",
        "hit",
        "branch",
        "summary",
        "version",
        "boolean",
        "alias",
        "source",
        "untracked",
        "database",
    ],
)
def test_export_refuses_changed_or_incomplete_measurement(measurement, tmp_path, fault):
    root, _ = measurement
    report = root.parent / "native-coverage.json"
    value = json.loads(report.read_text())
    item = value["files"][SOURCE]
    if fault == "omit":
        del value["files"]["src/closer_to_whom/unused.py"]
    elif fault == "hit":
        item["executed_lines"].append(item["missing_lines"].pop())
    elif fault == "branch":
        item["executed_branches"][0][1] = 6
    elif fault == "summary":
        value["totals"]["covered_lines"] += 1
    elif fault == "version":
        value["meta"]["version"] = "0.0.1"
    elif fault == "boolean":
        item["executed_lines"][0] = True
    elif fault == "alias":
        value["files"]["./" + SOURCE] = value["files"].pop(SOURCE)
    elif fault == "source":
        (root / SOURCE).write_text((root / SOURCE).read_text() + "# changed\n")
    elif fault == "untracked":
        (root / "src/closer_to_whom/untracked.py").write_text("value = 1\n")
    elif fault == "database":
        (root / ".coverage").unlink()
    report.write_text(json.dumps(value))
    output = tmp_path / "rejected"
    with pytest.raises((ValueError, TypeError, OSError)):
        _export(measurement, output)
    assert not output.exists()


def test_export_refuses_duplicate_json_and_existing_destination(measurement, tmp_path):
    root, _ = measurement
    output = tmp_path / "artifact"
    output.mkdir()
    (output / "preserved.txt").write_text("keep")
    with pytest.raises(ValueError):
        _export(measurement, output)
    assert (output / "preserved.txt").read_text() == "keep"
    (root.parent / "native-coverage.json").write_text('{"files":{},"files":{}}')
    with pytest.raises(ValueError, match="duplicate"):
        _export(measurement, tmp_path / "other")


@pytest.mark.parametrize("name", ["pyproject.toml", "uv.lock"])
def test_export_refuses_configuration_changed_during_analysis(
    measurement, tmp_path, monkeypatch, name
):
    original = coverage.Coverage.json_report

    def change_after_report(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        path = measurement[0] / name
        path.write_text(path.read_text() + "# changed during analysis\n")
        return result

    monkeypatch.setattr(coverage.Coverage, "json_report", change_after_report)
    output = tmp_path / "rejected"
    with pytest.raises(ValueError, match="tested Git tree"):
        _export(measurement, output)
    assert not output.exists()


@pytest.mark.parametrize("query_fails", [False, True])
def test_export_closes_version_database_on_success_and_failure(
    measurement, tmp_path, monkeypatch, query_fails
):
    original = sqlite3.connect
    opened = []

    class ObservedConnection:
        def __init__(self, connection):
            self.connection = connection
            self.closed = False

        def __enter__(self):
            self.connection.__enter__()
            return self

        def __exit__(self, *args):
            return self.connection.__exit__(*args)

        def execute(self, query):
            if query_fails:
                raise sqlite3.DatabaseError("synthetic version query failure")
            return self.connection.execute(query)

        def close(self):
            self.closed = True
            self.connection.close()

    def connect(*args, **kwargs):
        connection = original(*args, **kwargs)
        if kwargs.get("uri") is True and str(args[0]).endswith("?mode=ro"):
            observed = ObservedConnection(connection)
            opened.append(observed)
            return observed
        return connection

    monkeypatch.setattr(
        EXPORTER,
        "sqlite3",
        SimpleNamespace(connect=connect),
    )
    try:
        if query_fails:
            with pytest.raises(sqlite3.DatabaseError, match="synthetic version query failure"):
                _export(measurement, tmp_path / "artifact")
        else:
            _export(measurement, tmp_path / "artifact")
        assert len(opened) == 1 and opened[0].closed
    finally:
        for item in opened:
            item.connection.close()


def _verify(output, receipt, tmp_path, overrides=None):
    step = next(step for step in _publisher()["steps"] if step.get("id") == "verify_coverage")
    code = step["run"].split("python -I - <<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
    empty = tmp_path / "empty network"
    empty.mkdir(exist_ok=True)
    env = dict(
        os.environ,
        CODECOV_ARTIFACT_DIR=str(output),
        CODECOV_NETWORK_DIR=str(empty),
        EXPECTED_SOURCE_SHA=receipt["source_sha"],
        EXPECTED_CONTEXT_SHA=receipt["source_sha"],
        EXPECTED_SOURCE_TREE=receipt["source_tree"],
        EXPECTED_REPORT_SHA256=hashlib.sha256((output / "coverage.xml").read_bytes()).hexdigest(),
        EXPECTED_RECEIPT_SHA256=hashlib.sha256((output / "receipt.json").read_bytes()).hexdigest(),
        EXPECTED_RUN_ID="123",
        EXPECTED_RUN_ATTEMPT="2",
    )
    env.update(overrides or {})
    return subprocess.run(
        [sys.executable, "-I", "-"],
        input=code,
        text=True,
        env=env,
        cwd=empty,
        capture_output=True,
        check=False,
    )


def test_actual_inline_verifier_accepts_only_the_data_bundle(measurement, tmp_path):
    output = tmp_path / "artifact"
    receipt = _export(measurement, output)
    result = _verify(output, receipt, tmp_path)
    assert result.returncode == 0, result.stderr
    sentinel = tmp_path / "must-not-run"
    (output / "payload.py").write_text(f"from pathlib import Path;Path({str(sentinel)!r}).touch()")
    result = _verify(output, receipt, tmp_path)
    assert result.returncode != 0 and not sentinel.exists()


@pytest.mark.parametrize(
    "fault",
    ["root_attribute", "class_attribute", "text", "source_element", "line_child", "comment"],
)
def test_actual_inline_verifier_rejects_unexpected_xml(measurement, tmp_path, fault):
    output = tmp_path / "artifact"
    receipt = _export(measurement, output)
    xml = ET.fromstring((output / "coverage.xml").read_bytes())
    if fault == "root_attribute":
        xml.set("unrelated", "fictional extra content")
    elif fault == "class_attribute":
        xml.find(".//class").set("unrelated", "fictional extra content")
    elif fault == "text":
        xml.find(".//class").text = "fictional extra content"
    elif fault == "source_element":
        ET.SubElement(xml.find("sources"), "unrelated").text = "fictional extra content"
    elif fault == "line_child":
        ET.SubElement(xml.find(".//line"), "unrelated").text = "fictional extra content"
    elif fault == "comment":
        xml.append(ET.Comment("fictional extra content"))
    raw = ET.tostring(xml, encoding="utf-8", xml_declaration=True) + b"\n"
    (output / "coverage.xml").write_bytes(raw)
    receipt["report"].update(sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))
    (output / "receipt.json").write_text(json.dumps(receipt))
    assert _verify(output, receipt, tmp_path).returncode != 0


@pytest.mark.parametrize(
    "fault",
    [
        "commit",
        "tree",
        "attempt",
        "report_digest",
        "source_path",
        "extra_key",
        "line_bound",
        "network",
        "symlink",
    ],
)
def test_actual_inline_verifier_rejects_tampered_data(measurement, tmp_path, fault):
    output = tmp_path / "artifact"
    original = _export(measurement, output)
    receipt = copy.deepcopy(original)
    if fault in {"commit", "tree"}:
        receipt["source_" + ("sha" if fault == "commit" else "tree")] = "0" * 40
    elif fault == "attempt":
        receipt["run_attempt"] = "1"
    elif fault == "report_digest":
        receipt["report"]["sha256"] = "0" * 64
    elif fault == "source_path":
        receipt["source_files"][0]["path"] = "../outside.py"
    elif fault == "extra_key":
        receipt["run_python"] = "raise SystemExit(0)"
    elif fault == "line_bound":
        next(item for item in receipt["source_files"] if item["path"] == SOURCE)["source_lines"] = 1
    elif fault == "network":
        empty = tmp_path / "empty network"
        empty.mkdir()
        (empty / "decoy.py").write_text("value = 1\n")
    elif fault == "symlink":
        raw = (output / "coverage.xml").read_bytes()
        (tmp_path / "outside.xml").write_bytes(raw)
        (output / "coverage.xml").unlink()
        (output / "coverage.xml").symlink_to(tmp_path / "outside.xml")
    (output / "receipt.json").write_text(json.dumps(receipt))
    assert _verify(output, original, tmp_path).returncode != 0


def test_literal_workspace_setup_handles_spaces_and_refuses_reuse(tmp_path):
    step = next(step for step in _publisher()["steps"] if step.get("id") == "coverage_paths")
    runner = tmp_path / "runner with spaces"
    runner.mkdir()
    envfile = tmp_path / "env file"
    envfile.write_text("EXISTING=kept\n")
    env = dict(os.environ, RUNNER_TEMP=str(runner), GITHUB_ENV=str(envfile))
    args = ["bash", "--noprofile", "--norc", "-euo", "pipefail", "-c", step["run"]]
    assert subprocess.run(args, env=env, capture_output=True, check=False).returncode == 0
    values = dict(line.split("=", 1) for line in envfile.read_text().splitlines())
    assert values["EXISTING"] == "kept"
    network = Path(values["CODECOV_NETWORK_DIR"])
    assert not list(network.iterdir())
    assert Path(values["CODECOV_ARTIFACT_DIR"]) != network
    assert subprocess.run(args, env=env, capture_output=True, check=False).returncode != 0


@pytest.mark.parametrize(
    "fault",
    [
        "source_root",
        "version",
        "total",
        "omitted_class",
        "extra_class",
        "hit",
        "line",
        "duplicate_line",
        "branch",
        "unmeasured_branch",
        "declaration",
    ],
)
def test_export_reconciles_actual_native_xml_with_the_same_database(measurement, tmp_path, fault):
    root, _ = measurement
    path = root / "coverage.xml"
    document = ET.fromstring(path.read_bytes())
    node = next(item for item in document.findall(".//class") if item.get("filename") == SOURCE)
    lines = node.find("lines")
    branch = next(item for item in lines if item.get("branch") == "true")
    if fault == "source_root":
        document.find("./sources/source").text = "/different/checkout"
    elif fault == "version":
        document.set("version", "0.0.1")
    elif fault == "total":
        document.set("lines-covered", str(int(document.get("lines-covered")) + 1))
    elif fault == "omitted_class":
        parent = next(item for item in document.findall(".//classes") if node in item)
        parent.remove(node)
    elif fault == "extra_class":
        parent = next(item for item in document.findall(".//classes") if node in item)
        parent.append(copy.deepcopy(node))
    elif fault == "hit":
        lines[0].set("hits", str(1 - int(lines[0].get("hits"))))
    elif fault == "line":
        lines[0].set("number", "9999")
    elif fault == "duplicate_line":
        lines.append(copy.deepcopy(lines[0]))
    elif fault == "branch":
        branch.set("condition-coverage", "100% (2/2)")
    elif fault == "unmeasured_branch":
        line = next(item for item in lines if item.get("branch") is None)
        line.set("branch", "true")
        line.set("condition-coverage", "0% (0/2)")
    raw = ET.tostring(document, encoding="utf-8", xml_declaration=True) + b"\n"
    if fault == "declaration":
        raw = raw.replace(b"<coverage ", b"<!DOCTYPE coverage><coverage ", 1)
    path.write_bytes(raw)
    output = tmp_path / "rejected"
    with pytest.raises(ValueError):
        _export(measurement, output)
    assert not output.exists()


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate_line",
        "line_past_end",
        "fake_exclusion",
        "branch_past_end",
        "overlap",
        "nonfinite",
        "lines_not_list",
        "branches_not_list",
    ],
)
def test_export_rejects_numeric_forgeries_and_untyped_measurements(measurement, tmp_path, fault):
    root, _ = measurement
    path = root.parent / "native-coverage.json"
    value = json.loads(path.read_text())
    item = value["files"][SOURCE]
    physical_lines = len((root / SOURCE).read_text().splitlines())
    if fault == "duplicate_line":
        item["executed_lines"].append(item["executed_lines"][0])
    elif fault == "line_past_end":
        item["executed_lines"].append(physical_lines + 1)
    elif fault == "fake_exclusion":
        item["excluded_lines"].append(physical_lines + 1)
    elif fault == "branch_past_end":
        item["executed_branches"][0][1] = physical_lines + 1
    elif fault == "overlap":
        item["missing_lines"].append(item["executed_lines"][0])
    elif fault == "nonfinite":
        value["totals"]["covered_lines"] = float("nan")
    elif fault == "lines_not_list":
        item["executed_lines"] = {}
    elif fault == "branches_not_list":
        item["executed_branches"] = {}
    path.write_text(json.dumps(value))
    output = tmp_path / "rejected"
    with pytest.raises((ValueError, TypeError)):
        _export(measurement, output)
    assert not output.exists()


@pytest.mark.parametrize("fault", ["line_only", "foreign_path", "version"])
def test_export_rejects_an_unqualified_database(measurement, tmp_path, fault):
    root, _ = measurement
    if fault == "version":
        connection = sqlite3.connect(root / ".coverage")
        try:
            connection.execute("UPDATE meta SET value='0.0.1' WHERE key='version'")
            connection.commit()
        finally:
            connection.close()
    else:
        data = coverage.CoverageData(basename=str(root / ".coverage"))
        if fault == "line_only":
            data.erase()
            data.add_lines({str(root / SOURCE): {1, 2, 3, 6}})
        else:
            data.read()
            data.add_arcs({str(tmp_path / "outside.py"): {(1, 2)}})
        data.write()
    output = tmp_path / "rejected"
    with pytest.raises(ValueError):
        _export(measurement, output)
    assert not output.exists()


@pytest.mark.parametrize("fault", ["floor", "omission", "branch", "lock"])
def test_export_preserves_committed_native_scope_and_locked_version(measurement, tmp_path, fault):
    root, _ = measurement
    name = "uv.lock" if fault == "lock" else "pyproject.toml"
    path = root / name
    text = path.read_text()
    if fault == "floor":
        text = text.replace("fail_under = 89", "fail_under = 90")
    elif fault == "omission":
        text = text.replace(OMITTED, SOURCE)
    elif fault == "branch":
        text = text.replace("branch = true", "branch = false")
    elif fault == "lock":
        text = text.replace(coverage.__version__, "0.0.1")
    path.write_text(text)
    subprocess.run(["git", "add", name], cwd=root, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-qm", "ordinary incompatible fixture"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root).decode().strip()
    output = tmp_path / "rejected"
    with pytest.raises(ValueError, match=r"native coverage scope|versions must match"):
        _export((root, commit), output)
    assert not output.exists()


def test_export_binds_the_tested_commit_and_a_separate_new_destination(measurement, tmp_path):
    root, _ = measurement
    with pytest.raises(ValueError, match="source commit"):
        _export((root, "0" * 40), tmp_path / "wrong-commit")
    with pytest.raises(ValueError, match="outside the source checkout"):
        _export(measurement, root / "output")
    assert not (root / "output").exists()


def test_native_json_xml_and_database_are_unchanged_by_export(measurement, tmp_path):
    root, _ = measurement
    paths = [root / ".coverage", root / "coverage.xml", root.parent / "native-coverage.json"]
    original = {path: path.read_bytes() for path in paths}
    _export(measurement, tmp_path / "artifact")
    assert {path: path.read_bytes() for path in paths} == original


def _encoded_native_xml(document, encoding, *, empty_dtd=False):
    text = ET.tostring(document, encoding="unicode")
    if empty_dtd:
        text = "<!DOCTYPE coverage>" + text
    declared = "utf-8" if encoding == "utf-8" else "utf-16"
    text = f'<?xml version="1.0" encoding="{declared}"?>\n' + text
    if encoding in ("utf-16-le", "utf-16-be"):
        text = "\ufeff" + text
    return text.encode(encoding)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-16-le", "utf-16-be"])
def test_native_xml_encodings_preserve_the_same_numeric_report(measurement, tmp_path, encoding):
    root, _ = measurement
    path = root / "coverage.xml"
    baseline = tmp_path / "baseline"
    _export(measurement, baseline)
    document = ET.fromstring(path.read_bytes())
    path.write_bytes(_encoded_native_xml(document, encoding))
    encoded = tmp_path / "encoded"
    receipt = _export(measurement, encoded)
    assert (encoded / "coverage.xml").read_bytes() == (baseline / "coverage.xml").read_bytes()
    assert receipt["native_xml_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-16-le", "utf-16-be"])
def test_native_xml_empty_dtd_is_rejected_in_each_encoding(measurement, tmp_path, encoding):
    root, _ = measurement
    path = root / "coverage.xml"
    document = ET.fromstring(path.read_bytes())
    # This ordinary empty declaration contains no entities or external identifiers.
    path.write_bytes(_encoded_native_xml(document, encoding, empty_dtd=True))
    output = tmp_path / "rejected"
    with pytest.raises(ValueError, match=r"DTD|declarations"):
        _export(measurement, output)
    assert not output.exists()


def test_real_cli_matches_the_direct_export_and_emits_only_bound_outputs(measurement, tmp_path):
    root, commit = measurement
    receipt = _export(measurement, tmp_path / "api")
    output = tmp_path / "cli"
    outputs = tmp_path / "github-output"
    outputs.write_text("EXISTING=kept\n")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("COVERAGE_") and key != "PYTHONPATH"
    }
    env["GITHUB_OUTPUT"] = str(outputs)
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            str(ROOT / "scripts/prepare_codecov_report.py"),
            "--root",
            str(root),
            "--native-json",
            str(root.parent / "native-coverage.json"),
            "--expected-commit",
            commit,
            "--run-id",
            "123",
            "--run-attempt",
            "2",
            "--output",
            str(output),
        ],
        env=env,
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=True,
    )
    assert (output / "coverage.xml").read_bytes() == (tmp_path / "api/coverage.xml").read_bytes()
    assert json.loads((output / "receipt.json").read_text()) == receipt
    values = dict(line.split("=", 1) for line in outputs.read_text().splitlines())
    assert values == {
        "EXISTING": "kept",
        "source_sha": commit,
        "source_tree": receipt["source_tree"],
        "report_sha256": receipt["report"]["sha256"],
        "receipt_sha256": hashlib.sha256((output / "receipt.json").read_bytes()).hexdigest(),
    }
    assert json.loads(result.stdout) == {"source_sha": commit, "totals": receipt["totals"]}
    assert result.stderr == ""


@pytest.mark.parametrize(
    "key,value",
    [
        ("EXPECTED_CONTEXT_SHA", "0" * 40),
        ("EXPECTED_REPORT_SHA256", "0" * 64),
        ("EXPECTED_RECEIPT_SHA256", "0" * 64),
        ("EXPECTED_RUN_ID", "124"),
        ("EXPECTED_RUN_ATTEMPT", "3"),
    ],
)
def test_literal_verifier_requires_the_producer_and_current_run_binding(
    measurement, tmp_path, key, value
):
    output = tmp_path / "artifact"
    receipt = _export(measurement, output)
    assert _verify(output, receipt, tmp_path, {key: value}).returncode != 0


@pytest.mark.parametrize(
    "fault",
    ["missing_omission", "wrong_omission", "boolean_counter", "counter_overflow", "duplicate_key"],
)
def test_literal_verifier_rejects_schema_and_omission_changes(measurement, tmp_path, fault):
    output = tmp_path / "artifact"
    original = _export(measurement, output)
    receipt = copy.deepcopy(original)
    if fault == "missing_omission":
        receipt["excluded_source_files"] = []
    elif fault == "wrong_omission":
        receipt["excluded_source_files"][0]["path"] = SOURCE
    elif fault == "boolean_counter":
        receipt["totals"]["covered_lines"] = True
    elif fault == "counter_overflow":
        receipt["source_files"][0]["source_lines"] = 2**63
    raw = json.dumps(receipt)
    if fault == "duplicate_key":
        raw = raw.replace('"schema_version": 1', '"schema_version": 1, "schema_version": 1', 1)
    (output / "receipt.json").write_text(raw)
    assert _verify(output, original, tmp_path).returncode != 0
