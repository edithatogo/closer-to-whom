#!/usr/bin/env python3
"""Static checks for least-privilege and bounded GitHub Actions workflows."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
GITHUB_ACTION_PATH = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*"
)
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
DOCKER_ACTION = re.compile(r"docker://[A-Za-z0-9][A-Za-z0-9._:/-]*@sha256:[0-9a-f]{64}")
REUSABLE_WORKFLOW_PATH = re.compile(r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml")
# GitHub's caller-job schema excludes executable-job settings such as timeout-minutes.
# https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations
REUSABLE_JOB_KEYS = frozenset(
    {
        "name",
        "uses",
        "with",
        "secrets",
        "strategy",
        "needs",
        "if",
        "concurrency",
        "permissions",
        "cache-mode",
    }
)
DANGEROUS = ("pull_request_target",)


def _reference_failures(value: object, workflow_name: str, *, reusable: bool = False) -> list[str]:
    if not isinstance(value, str) or not value:
        return [f"{workflow_name}: action reference must be a non-empty string"]
    if reusable:
        path = value[2:] if value.startswith("./") else value.rpartition("@")[0].split("/", 2)[-1]
        if not REUSABLE_WORKFLOW_PATH.fullmatch(path):
            return [f"{workflow_name}: invalid reusable workflow path: {value}"]
    if value.startswith("./"):
        parts = value[2:].split("/")
        if all(part and part not in {".", ".."} for part in parts):
            return []
    elif value.startswith("docker://"):
        if not reusable and DOCKER_ACTION.fullmatch(value):
            return []
    else:
        action, separator, reference = value.rpartition("@")
        if (
            separator
            and GITHUB_ACTION_PATH.fullmatch(action)
            and all(part not in {".", ".."} for part in action.split("/"))
            and FULL_SHA.fullmatch(reference)
        ):
            return []
    return [f"{workflow_name}: mutable or non-commit action reference: {value}"]


def _reusable_job_failures(job: dict[str, Any], workflow_name: str) -> list[str]:
    failures = _reference_failures(job.get("uses"), workflow_name, reusable=True)
    unsupported = set(job) - REUSABLE_JOB_KEYS
    if unsupported:
        failures.append(
            f"{workflow_name}: unsupported reusable-workflow job keys: {', '.join(sorted(unsupported))}"
        )
    return failures


def _workflow_action_reference_failures(payload: Any, workflow_name: str) -> list[str]:
    if not isinstance(payload, dict):
        return [f"{workflow_name}: top-level workflow is not a mapping"]
    jobs = payload.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        return [f"{workflow_name}: no jobs"]
    failures: list[str] = []
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            failures.append(f"{workflow_name}:{job_name}: job is not a mapping")
            continue
        if "uses" in job:
            failures.extend(_reusable_job_failures(job, f"{workflow_name}:{job_name}"))
        steps = job.get("steps", [])
        if not isinstance(steps, list):
            failures.append(f"{workflow_name}:{job_name}: steps is not a list")
            continue
        for step_number, step in enumerate(steps, start=1):
            if not isinstance(step, dict):
                failures.append(f"{workflow_name}:{job_name}: step {step_number} is not a mapping")
            elif "uses" in step:
                failures.extend(_reference_failures(step["uses"], workflow_name))
    return failures


def _action_reference_failures(text: str, workflow_name: str) -> list[str]:
    try:
        payload = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return [f"{workflow_name}: invalid YAML: {exc}"]
    return _workflow_action_reference_failures(payload, workflow_name)


def main() -> int:
    failures: list[str] = []
    warnings: list[str] = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        text = path.read_text(encoding="utf-8")
        try:
            payload: Any = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            failures.append(f"{path.name}: invalid YAML: {exc}")
            continue
        if not isinstance(payload, dict):
            failures.append(f"{path.name}: top-level workflow is not a mapping")
            continue
        trigger = payload.get("on") or payload.get(True)  # PyYAML YAML 1.1 compatibility
        trigger_text = str(trigger)
        if any(event in trigger_text for event in DANGEROUS):
            failures.append(f"{path.name}: pull_request_target is forbidden")
        if "permissions" not in payload:
            failures.append(f"{path.name}: missing explicit top-level permissions")
        jobs = payload.get("jobs", {})
        if not isinstance(jobs, dict) or not jobs:
            failures.append(f"{path.name}: no jobs")
            continue
        for job_name, job in jobs.items():
            if not isinstance(job, dict):
                continue
            if "uses" not in job and "timeout-minutes" not in job:
                warnings.append(f"{path.name}:{job_name}: no timeout-minutes")
        failures.extend(_workflow_action_reference_failures(payload, path.name))
    if warnings:
        print("Workflow hardening warnings:")
        print("\n".join(f"- {warning}" for warning in warnings))
    if failures:
        print("Workflow hardening failures:", file=sys.stderr)
        print("\n".join(f"- {failure}" for failure in failures), file=sys.stderr)
        return 1
    print("Workflow hardening checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
