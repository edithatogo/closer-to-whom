#!/usr/bin/env python3
"""Read GitHub controls or replay an observation; fail closed on drift or hidden fields."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / ".github/repository-controls.json"
REPOSITORY = "edithatogo/closer-to-whom"
API = f"https://api.github.com/repos/{REPOSITORY}"


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def fetch_json(path: str) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
        "User-Agent": "closer-to-whom-controls",
    }
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"{API}{path}", headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        if 'rel="next"' in response.headers.get("Link", ""):
            raise ValueError("Paginated controls require a complete observation")
        return json.load(response)


def capture() -> dict[str, Any]:
    repository = fetch_json("")
    branch = fetch_json("/branches/main")
    applied_rules = fetch_json("/rules/branches/main?per_page=100")
    if not isinstance(applied_rules, list) or not applied_rules:
        raise ValueError("No applied main-branch rules were returned")
    identifiers = {item["ruleset_id"] for item in applied_rules}
    if any(type(identifier) is not int for identifier in identifiers):
        raise ValueError("Ruleset identities must be integers")
    rulesets = [fetch_json(f"/rulesets/{identifier}") for identifier in sorted(identifiers)]
    return {
        "captured_at": datetime.now(UTC).isoformat(),
        "repository": repository,
        "branch": branch,
        "applied_rules": applied_rules,
        "rulesets": rulesets,
    }


def compare(
    expected: Any,
    observed: Any,
    path: str,
    drift: list[str],
    unverified: list[str],
) -> None:
    if isinstance(expected, dict):
        if not isinstance(observed, dict):
            drift.append(f"{path}: expected an object")
            return
        for key, value in expected.items():
            location = f"{path}.{key}"
            if key not in observed:
                unverified.append(location)
            else:
                compare(value, observed[key], location, drift, unverified)
    elif isinstance(expected, list):
        if not isinstance(observed, list) or sorted(map(canonical, observed)) != sorted(
            map(canonical, expected)
        ):
            drift.append(f"{path}: list differs from the reviewed policy")
    elif type(observed) is not type(expected) or observed != expected:
        drift.append(f"{path}: expected {expected!r}, observed {observed!r}")


def evaluate(snapshot: dict[str, Any], policy: dict[str, Any], *, now: datetime) -> dict[str, Any]:
    if not isinstance(snapshot, dict) or not isinstance(policy, dict):
        raise TypeError("Observation and policy must be JSON objects")
    drift: list[str] = []
    unverified: list[str] = []
    try:
        captured = datetime.fromisoformat(snapshot["captured_at"])
        if captured.tzinfo is None or not timedelta(minutes=-5) <= now - captured <= timedelta(
            hours=24
        ):
            drift.append("captured_at: observation is stale, future-dated, or has no timezone")
    except KeyError, TypeError, ValueError:
        unverified.append("captured_at")
    compare(policy["repository"], snapshot.get("repository"), "repository", drift, unverified)
    branch = snapshot.get("branch", {})
    compare({"name": "main", "protected": True}, branch, "branch", drift, unverified)
    commit = branch.get("commit") if isinstance(branch, dict) else None
    sha = commit.get("sha") if isinstance(commit, dict) else None
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        unverified.append("branch.commit.sha")
    rulesets = snapshot.get("rulesets")
    expected_id = policy["ruleset"]["id"]
    if not isinstance(rulesets, list) or len(rulesets) != 1:
        drift.append("rulesets: expected exactly the reviewed main-branch ruleset")
    else:
        compare(policy["ruleset"], rulesets[0], "ruleset", drift, unverified)
    applied = snapshot.get("applied_rules")
    if not isinstance(applied, list):
        unverified.append("applied_rules")
        applied = []
    names = [item.get("type") for item in applied if isinstance(item, dict)]
    if len(names) != len(applied) or sorted(names, key=str) != sorted(policy["rules"]):
        drift.append("applied_rules: added, missing, duplicated, or malformed rule")
    for item in applied:
        if not isinstance(item, dict):
            continue
        compare(
            {
                "ruleset_id": expected_id,
                "ruleset_source": REPOSITORY,
                "ruleset_source_type": "Repository",
            },
            item,
            f"rule.{item.get('type')}",
            drift,
            unverified,
        )
        if item.get("type") in policy["rules"]:
            compare(
                policy["rules"][item["type"]],
                item.get("parameters", {}),
                f"rule.{item['type']}.parameters",
                drift,
                unverified,
            )
    return {
        "status": "drift" if drift else "unverified" if unverified else "passed",
        "drift": drift,
        "unverified": unverified,
        "observed_main_sha": sha,
        "observation_sha256": hashlib.sha256(canonical(snapshot).encode()).hexdigest(),
    }


def source_identity() -> dict[str, Any]:
    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    return {
        "commit_sha": git("rev-parse", "HEAD"),
        "dirty": bool(git("status", "--porcelain")),
        "checker_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "policy_sha256": hashlib.sha256(POLICY.read_bytes()).hexdigest(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, help="Replay a complete, recent API observation")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/repository-controls.json")
    args = parser.parse_args()
    report: dict[str, Any] = {
        "schema_version": "1.0.0",
        "repository": REPOSITORY,
        "checked_at": datetime.now(UTC).isoformat(),
        "mode": "snapshot" if args.snapshot else "live",
        "claim_boundary": (
            "Repository policy only. Hidden controls are unverified. This receipt does not "
            "qualify scientific inputs, account-wide security features, coverage, or a release."
        ),
    }
    try:
        report["source"] = source_identity()
        snapshot = json.loads(args.snapshot.read_text()) if args.snapshot else capture()
        report.update(evaluate(snapshot, json.loads(POLICY.read_text()), now=datetime.now(UTC)))
        report["observation"] = snapshot
    except (
        OSError,
        urllib.error.URLError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.CalledProcessError,
    ) as exc:
        report.update(status="unverified", error=f"{type(exc).__name__}: {exc}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(f"Repository controls: {report['status']}; receipt: {args.output}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
