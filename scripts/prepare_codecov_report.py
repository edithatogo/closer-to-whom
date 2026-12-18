"""Export the existing native Python measurement without executing source code.

The existing branch-aware pytest command remains the 89% gate. This exporter
checks its reports against the same native database, exact Git source and lock,
then emits a two-file data artifact for a read-only tokenless publisher.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import tomllib
from collections import Counter
from collections.abc import Generator
from contextlib import closing, contextmanager
from pathlib import Path, PurePosixPath
from typing import Any

import coverage
from defusedxml.ElementTree import fromstring, tostring

SCOPE = "src/closer_to_whom"
OMITTED = SCOPE + "/dashboard/app.py"
MAX_REPORT_BYTES = 32 * 1024 * 1024
MAX_DATABASE_BYTES = 64 * 1024 * 1024
GIT = shutil.which("git")


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise ValueError("coverage value must be an object with string keys")
    return value


def _integer(value: Any, *, minimum: int = 0) -> int:
    if type(value) is not int or not minimum <= value <= 2**63 - 1:
        raise ValueError("coverage counter must be a bounded integer")
    return value


def _pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _constant(_value: str) -> Any:
    raise ValueError("non-finite JSON values are forbidden")


def _regular(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError("measurement must be a bounded regular file")
    return path.read_bytes()


def _json(raw: bytes) -> dict[str, Any]:
    return _object(json.loads(raw, object_pairs_hook=_pairs, parse_constant=_constant))


def _git(root: Path, *arguments: str) -> bytes:
    if GIT is None:
        raise ValueError("Git is required to bind measured source")
    return subprocess.run(
        [GIT, "-C", str(root), *arguments], check=True, capture_output=True, timeout=30
    ).stdout


def _source(root: Path, name: str, blob: str) -> bytes:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or str(path) != name or "\\" in name:
        raise ValueError("source path must be canonical and relative")
    local = root / name
    if local.is_symlink() or not local.is_file() or local.resolve() != local:
        raise ValueError("source must be a contained regular file")
    raw = local.read_bytes()
    if len(raw) > MAX_REPORT_BYTES or raw != _git(root, "cat-file", "blob", blob):
        raise ValueError("source bytes differ from the tested Git tree")
    return raw


def _inventory(root: Path, commit: str) -> dict[str, dict[str, Any]]:
    result = {}
    for entry in _git(root, "ls-tree", "-r", "-z", commit, "--", SCOPE).split(b"\0"):
        if not entry:
            continue
        metadata, raw_name = entry.split(b"\t", 1)
        name = raw_name.decode("utf-8")
        if not name.endswith(".py"):
            continue
        mode, kind, blob = metadata.decode().split()
        if mode not in {"100644", "100755"} or kind != "blob":
            raise ValueError("measured source must be a regular tracked Git blob")
        raw = _source(root, name, blob)
        result[name] = {
            "path": name,
            "git_blob_sha": blob,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "source_lines": len(raw.decode("utf-8").splitlines()),
        }
    observed = set()
    for path in (root / SCOPE).rglob("*"):
        if path.is_symlink():
            raise ValueError("symlink in measured source")
        if path.suffix == ".py":
            observed.add(path.relative_to(root).as_posix())
    if not result or observed != result.keys():
        raise ValueError("measured scope has untracked, missing or empty source inventory")
    return result


def _configuration(root: Path, commit: str, name: str) -> tuple[bytes, dict[str, str]]:
    blob = _git(root, "rev-parse", f"{commit}:{name}").decode().strip()
    raw = _source(root, name, blob)
    return raw, {"git_blob_sha": blob, "sha256": hashlib.sha256(raw).hexdigest()}


@contextmanager
def _analysis_directory(root: Path) -> Generator[None]:
    previous = Path.cwd()
    os.chdir(root)
    try:
        yield
    finally:
        os.chdir(previous)
        # Restore coverage.py's relative-path base without starting a collector.
        coverage.Coverage(data_file=None, config_file=False).load()


def _files(value: Any) -> dict[str, Any]:
    files = _object(value)
    for name in files:
        path = PurePosixPath(name)
        if (
            not name.startswith(SCOPE + "/")
            or path.is_absolute()
            or ".." in path.parts
            or str(path) != name
            or "\\" in name
            or ":" in name
        ):
            raise ValueError("report filename is outside the canonical native Python scope")
    return files


def _lines(value: Any, limit: int) -> set[int]:
    if not isinstance(value, list):
        raise TypeError("measured lines must be a list")
    result = set()
    for item in value:
        number = _integer(item, minimum=1)
        if number > limit or number in result:
            raise ValueError("duplicate or out-of-source measured line")
        result.add(number)
    return result


def _arcs(value: Any, statements: set[int], limit: int) -> set[tuple[int, int]]:
    if not isinstance(value, list):
        raise TypeError("measured branches must be a list")
    result = set()
    for pair in value:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("branch measurement must be a pair")
        source = _integer(pair[0], minimum=1)
        target = _integer(pair[1], minimum=-limit)
        if source not in statements or target == 0 or target > limit or (source, target) in result:
            raise ValueError("duplicate or out-of-source measured branch")
        result.add((source, target))
    return result


def _summary(value: Any, expected: dict[str, int]) -> None:
    summary = _object(value)
    if any(_integer(summary.get(key)) != number for key, number in expected.items()):
        raise ValueError("coverage summary differs from measured source")


def _measure(
    root: Path,
    native: dict[str, Any],
    inventory: dict[str, dict[str, Any]],
    database: Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    files = _files(native.get("files"))
    if files.keys() != inventory.keys():
        raise ValueError("report differs from the complete tracked source inventory")
    measured: dict[str, dict[str, Any]] = {}
    totals: Counter[str] = Counter()
    with _analysis_directory(root), tempfile.TemporaryDirectory(prefix="closer-codecov-") as temp:
        analyser = coverage.Coverage(
            data_file=str(database),
            config_file=str(root / "pyproject.toml"),
            source=[str(root / SCOPE)],
            branch=True,
        )
        analyser.load()
        data = analyser.get_data()
        if not data.has_arcs():
            raise ValueError("native database lacks branch measurement")
        recorded = {Path(name).resolve() for name in data.measured_files()}
        if not recorded or not recorded <= {root / name for name in inventory}:
            raise ValueError("native database contains missing or out-of-scope measurements")
        fresh_path = Path(temp) / "coverage.json"
        analyser.json_report(outfile=str(fresh_path))
        fresh = _files(_json(_regular(fresh_path, MAX_REPORT_BYTES)).get("files"))
        if fresh.keys() != inventory.keys():
            raise ValueError("database report differs from complete tracked source inventory")
        for name, binding in inventory.items():
            entry = _object(files[name])
            actual = _object(fresh[name])
            limit = binding["source_lines"]
            executed = _lines(entry.get("executed_lines"), limit)
            missing = _lines(entry.get("missing_lines"), limit)
            excluded = _lines(entry.get("excluded_lines"), limit + 1)
            statements = executed | missing
            if executed & missing or statements & excluded:
                raise ValueError("overlapping executed, missing or excluded statements")
            _, actual_statements, actual_excluded, actual_missing, _ = analyser.analysis2(
                str(root / name)
            )
            if statements != set(actual_statements) or excluded != set(actual_excluded):
                raise ValueError("report differs from executable source analysis")
            if missing != set(actual_missing) or executed != set(actual["executed_lines"]):
                raise ValueError("report execution differs from the native database")
            covered = _arcs(entry.get("executed_branches"), statements, limit)
            absent = _arcs(entry.get("missing_branches"), statements, limit)
            if covered & absent or any(start not in executed for start, _ in covered):
                raise ValueError("conflicting branch measurements")
            if covered != _arcs(
                actual.get("executed_branches"), statements, limit
            ) or absent != _arcs(actual.get("missing_branches"), statements, limit):
                raise ValueError("branch destinations differ from the native database")
            expected = {
                "num_statements": len(statements),
                "covered_lines": len(executed),
                "missing_lines": len(missing),
                "excluded_lines": len(excluded),
                "num_branches": len(covered | absent),
                "covered_branches": len(covered),
                "missing_branches": len(absent),
            }
            _summary(entry.get("summary"), expected)
            totals.update(expected)
            measured[name] = {
                **binding,
                "statements": statements,
                "executed": executed,
                "branches": covered | absent,
                "covered_branches": covered,
            }
    _summary(native.get("totals"), dict(totals))
    return measured, dict(totals)


def _subelement(parent: Any, tag: str, **attributes: str) -> Any:
    """Build an output node without exposing an unhardened XML parser."""
    child = parent.makeelement(tag, attributes)
    parent.append(child)
    return child


def _xml(
    files: dict[str, dict[str, Any]], totals: dict[str, int]
) -> tuple[bytes, list[dict[str, Any]]]:
    root = fromstring("<coverage />", forbid_dtd=True, forbid_entities=True, forbid_external=True)
    root.attrib.update(version=coverage.__version__, complexity="0")
    _subelement(_subelement(root, "sources"), "source").text = "."
    package = _subelement(_subelement(root, "packages"), "package", name="closer_to_whom")
    classes = _subelement(package, "classes")
    manifest = []
    for name, item in sorted(files.items()):
        node = _subelement(classes, "class", name=name, filename=name, complexity="0")
        lines = _subelement(node, "lines")
        counts = Counter(start for start, _ in item["branches"])
        hits = Counter(start for start, _ in item["covered_branches"])
        for number in sorted(item["statements"]):
            attributes = {"number": str(number), "hits": str(int(number in item["executed"]))}
            if number in counts:
                total, covered = counts[number], hits[number]
                attributes.update(
                    branch="true",
                    **{"condition-coverage": f"{100 * covered // total}% ({covered}/{total})"},
                )
            _subelement(lines, "line", **attributes)
        manifest.append(
            {
                **{key: item[key] for key in ("path", "git_blob_sha", "sha256", "source_lines")},
                "executable_lines": len(item["statements"]),
            }
        )
    root.attrib.update(
        {
            "lines-valid": str(totals["num_statements"]),
            "lines-covered": str(totals["covered_lines"]),
            "branches-valid": str(totals["num_branches"]),
            "branches-covered": str(totals["covered_branches"]),
            "line-rate": str(totals["covered_lines"] / totals["num_statements"]),
            "branch-rate": str(totals["covered_branches"] / totals["num_branches"]),
        }
    )
    return tostring(root, encoding="utf-8", xml_declaration=True) + b"\n", manifest


def _native_xml_matches(
    source_root: Path,
    raw: bytes,
    files: dict[str, dict[str, Any]],
    totals: dict[str, int],
) -> None:
    """Reconcile the original native XML with the same-database numeric projection."""
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise ValueError("native XML declarations are forbidden")
    document = fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    if document.tag != "coverage" or document.get("version") != coverage.__version__:
        raise ValueError("native XML coverage version differs")
    if [entry.text for entry in document.findall("./sources/source")] != [str(source_root)]:
        raise ValueError("native XML source root differs from the tested checkout")
    expected_totals = {
        "lines-valid": totals["num_statements"],
        "lines-covered": totals["covered_lines"],
        "branches-valid": totals["num_branches"],
        "branches-covered": totals["covered_branches"],
    }
    if any(document.get(key) != str(value) for key, value in expected_totals.items()):
        raise ValueError("native XML totals differ from the database")
    seen = set()
    for node in document.findall(".//class"):
        name = node.get("filename")
        if name not in files or name in seen:
            raise ValueError("native XML source inventory differs")
        seen.add(name)
        item = files[name]
        branch_counts = Counter(start for start, _ in item["branches"])
        branch_hits = Counter(start for start, _ in item["covered_branches"])
        line_numbers = set()
        for line in node.findall("./lines/line"):
            number_text = line.get("number", "")
            if not re.fullmatch(r"[1-9][0-9]*", number_text):
                raise ValueError("native XML line must be a positive decimal")
            number = int(number_text)
            if number not in item["statements"] or number in line_numbers:
                raise ValueError("native XML executable lines differ")
            line_numbers.add(number)
            if line.get("hits") != str(int(number in item["executed"])):
                raise ValueError("native XML hits differ from the database")
            if number in branch_counts:
                count, hits = branch_counts[number], branch_hits[number]
                fraction = f"{100 * hits // count}% ({hits}/{count})"
                if line.get("branch") != "true" or line.get("condition-coverage") != fraction:
                    raise ValueError("native XML branch fractions differ from the database")
            elif line.get("branch") is not None or line.get("condition-coverage") is not None:
                raise ValueError("native XML contains an unmeasured branch")
        if line_numbers != item["statements"]:
            raise ValueError("native XML omits executable lines")
    if seen != files.keys():
        raise ValueError("native XML omits a tracked source module")


def export_report(
    root: Path,
    output: Path,
    *,
    native_json_path: Path,
    expected_commit: str,
    run_id: str,
    run_attempt: str,
) -> dict[str, Any]:
    """Bind the actual tested commit and native report before creating an artifact."""
    root = root.resolve()
    if (
        not re.fullmatch(r"[0-9a-f]{40}", expected_commit)
        or _git(root, "rev-parse", "HEAD").decode().strip() != expected_commit
    ):
        raise ValueError("source commit differs from the tested checkout")
    if not all(re.fullmatch(r"[1-9][0-9]*", value) for value in (run_id, run_attempt)):
        raise ValueError("run identities must be positive decimal strings")
    if output.exists() or output.is_symlink() or output.resolve().is_relative_to(root):
        raise ValueError("artifact must be a new directory outside the source checkout")
    all_sources = _inventory(root, expected_commit)
    if OMITTED not in all_sources:
        raise ValueError("the declared dashboard omission must remain tracked")
    inventory = {name: item for name, item in all_sources.items() if name != OMITTED}
    config_raw, config = _configuration(root, expected_commit, "pyproject.toml")
    configured = tomllib.loads(config_raw.decode())["tool"]["coverage"]
    if (
        configured["run"].get("branch") is not True
        or configured["run"].get("source") != ["closer_to_whom"]
        or configured["run"].get("omit") != [OMITTED]
        or configured["report"].get("fail_under") != 89
    ):
        raise ValueError("the existing native coverage scope and floor must be preserved")
    lock_raw, lock = _configuration(root, expected_commit, "uv.lock")
    versions = [
        entry["version"]
        for entry in tomllib.loads(lock_raw.decode())["package"]
        if entry["name"] == "coverage"
    ]
    native_json = _regular(native_json_path, MAX_REPORT_BYTES)
    native_xml = _regular(root / "coverage.xml", MAX_REPORT_BYTES)
    native = _json(native_json)
    meta = _object(native.get("meta"))
    if versions != [coverage.__version__] or meta.get("version") != coverage.__version__:
        raise ValueError("locked, native-report and exporter coverage versions must match")
    if (
        type(meta.get("format")) is not int
        or meta["format"] != 3
        or meta.get("branch_coverage") is not True
    ):
        raise ValueError("the existing branch-aware format3 native measurement is required")
    database = root / ".coverage"
    database_bytes = _regular(database, MAX_DATABASE_BYTES)
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        version = connection.execute("SELECT value FROM meta WHERE key='version'").fetchone()
    if version != (coverage.__version__,):
        raise ValueError("native database and exporter versions must match")
    files, totals = _measure(root, native, inventory, database)
    if not totals["num_statements"] or not totals["covered_lines"] or not totals["num_branches"]:
        raise ValueError("report lacks nonempty executed application and branch coverage")
    if (
        _regular(database, MAX_DATABASE_BYTES) != database_bytes
        or _inventory(root, expected_commit) != all_sources
    ):
        raise ValueError("native database or source changed during export")
    if (
        _configuration(root, expected_commit, "pyproject.toml")[1] != config
        or _configuration(root, expected_commit, "uv.lock")[1] != lock
    ):
        raise ValueError("native configuration or lock changed during export")
    if (
        _regular(native_json_path, MAX_REPORT_BYTES) != native_json
        or _regular(root / "coverage.xml", MAX_REPORT_BYTES) != native_xml
    ):
        raise ValueError("native report changed during export")
    _native_xml_matches(root, native_xml, files, totals)
    report, manifest = _xml(files, totals)
    receipt = {
        "schema_version": 1,
        "measurement": "native_closer_to_whom_python_branch_coverage",
        "source_sha": expected_commit,
        "source_tree": _git(root, "rev-parse", f"{expected_commit}^{{tree}}").decode().strip(),
        "run_id": run_id,
        "run_attempt": run_attempt,
        "coverage_version": coverage.__version__,
        "configuration": config,
        "lock": lock,
        "database_sha256": hashlib.sha256(database_bytes).hexdigest(),
        "native_json_sha256": hashlib.sha256(native_json).hexdigest(),
        "native_xml_sha256": hashlib.sha256(native_xml).hexdigest(),
        "report": {
            "file": "coverage.xml",
            "sha256": hashlib.sha256(report).hexdigest(),
            "bytes": len(report),
        },
        "totals": {"files": len(manifest), **totals},
        "source_files": manifest,
        "excluded_source_files": [all_sources[OMITTED]],
    }
    output.mkdir(parents=True, exist_ok=False)
    (output / "coverage.xml").write_bytes(report)
    (output / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--native-json", type=Path, required=True)
    parser.add_argument("--expected-commit", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-attempt", required=True)
    args = parser.parse_args()
    receipt = export_report(
        args.root,
        args.output,
        native_json_path=args.native_json,
        expected_commit=args.expected_commit,
        run_id=args.run_id,
        run_attempt=args.run_attempt,
    )
    if "GITHUB_OUTPUT" in os.environ:
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
            stream.write(
                f"source_sha={receipt['source_sha']}\nsource_tree={receipt['source_tree']}\n"
            )
            stream.write(f"report_sha256={receipt['report']['sha256']}\n")
            receipt_hash = hashlib.sha256((args.output / "receipt.json").read_bytes()).hexdigest()
            stream.write(f"receipt_sha256={receipt_hash}\n")
    print(json.dumps({"source_sha": receipt["source_sha"], "totals": receipt["totals"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
