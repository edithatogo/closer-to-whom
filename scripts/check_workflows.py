#!/usr/bin/env python3
"""Apply local least-privilege and reliability checks to GitHub workflows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

if __package__:
    from .check_workflow_hardening import _reusable_job_failures
else:
    from check_workflow_hardening import _reusable_job_failures

ROOT = Path(__file__).resolve().parents[1]


def _job_failures(job: dict[str, Any], workflow_name: str) -> list[str]:
    if "uses" in job:
        # A valid caller has no runner of its own; the called jobs declare their timeouts.
        return _reusable_job_failures(job, workflow_name)
    failures: list[str] = []
    if "timeout-minutes" not in job:
        failures.append(f"{workflow_name}: missing timeout-minutes")
    for step in job.get("steps", []):
        uses = step.get("uses")
        if uses and uses.endswith("@main"):
            failures.append(f"{workflow_name}: action uses mutable @main")
    return failures


def main() -> None:
    failures: list[str] = []
    for path in sorted((ROOT / ".github/workflows").glob("*.y*ml")):
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
        if "permissions" not in payload:
            failures.append(f"{path.name}: missing top-level permissions")
        jobs = payload.get("jobs", {})
        for job_name, job in jobs.items():
            failures.extend(_job_failures(job, f"{path.name}:{job_name}"))
        if payload.get("on") is None and payload.get(True) is None:
            failures.append(f"{path.name}: missing trigger")
    if failures:
        raise SystemExit("\n".join(failures))
    print("Workflow policy checks passed.")


if __name__ == "__main__":
    main()
