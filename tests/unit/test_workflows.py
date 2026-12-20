"""Regressions for the boundary between reusable callers and executable jobs."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from scripts import check_workflows

ROOT = Path(__file__).parents[2]
SHA = "0123456789012345678901234567890123456789"
REMOTE = f"owner/repo/.github/workflows/check.yml@{SHA}"


class WorkflowTimeoutTests(unittest.TestCase):
    def test_executable_jobs_still_require_a_timeout(self) -> None:
        job = {"runs-on": "ubuntu-latest", "steps": [{"run": "true"}]}
        self.assertEqual(
            check_workflows._job_failures(job, "fixture.yml:build"),
            ["fixture.yml:build: missing timeout-minutes"],
        )
        self.assertEqual(
            check_workflows._job_failures({**job, "timeout-minutes": 12}, "fixture.yml:build"),
            [],
        )

    def test_supported_reusable_callers_delegate_execution_timeout(self) -> None:
        for reference in (REMOTE, "./.github/workflows/check.yaml"):
            with self.subTest(reference=reference):
                job = {"uses": reference, "cache-mode": "none", "with": {"revision": SHA}}
                self.assertEqual(check_workflows._job_failures(job, "fixture.yml:call"), [])

    def test_invalid_uses_cannot_avoid_timeout_policy(self) -> None:
        for reference in (
            None,
            "",
            True,
            [],
            "owner/repo/.github/workflows/check.yml@main",
            f"owner/repo/action@{SHA}",
            f"owner/repo/.github/workflows/subdirectory/check.yml@{SHA}",
            "./.github/actions/local",
            "./.github/workflows/${{ inputs.workflow }}.yml",
            f"./.github/workflows/check.yml@{SHA}",
            f"docker://ghcr.io/owner/action@sha256:{'a' * 64}",
        ):
            with self.subTest(reference=reference):
                self.assertTrue(
                    check_workflows._job_failures({"uses": reference}, "fixture.yml:call")
                )

    def test_reusable_callers_reject_executable_job_keys(self) -> None:
        for key, value in (
            ("runs-on", "ubuntu-latest"),
            ("steps", [{"run": "true"}]),
            ("timeout-minutes", 12),
            ("env", {"EXAMPLE": "value"}),
        ):
            with self.subTest(key=key):
                failures = check_workflows._job_failures(
                    {"uses": REMOTE, key: value}, "fixture.yml:call"
                )
                self.assertEqual(
                    failures,
                    [f"fixture.yml:call: unsupported reusable-workflow job keys: {key}"],
                )

    def test_local_yaml_executable_jobs_are_checked_for_timeouts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workflows = root / ".github/workflows"
            workflows.mkdir(parents=True)
            (workflows / "called.yaml").write_text(
                "on: workflow_call\npermissions: {}\njobs:\n  run:\n    runs-on: ubuntu-latest\n",
                encoding="utf-8",
            )
            with (
                patch.object(check_workflows, "ROOT", root),
                self.assertRaisesRegex(SystemExit, "called.yaml:run: missing timeout-minutes"),
            ):
                check_workflows.main()

    def test_deployed_caller_keeps_the_execution_pin_and_input_together(self) -> None:
        payload = yaml.safe_load(
            (ROOT / ".github/workflows/merge-conflict-reconcile.yml").read_text(encoding="utf-8")
        )
        self.assertEqual(payload["permissions"], {"contents": "read", "pull-requests": "read"})
        job = payload["jobs"]["reconcile"]
        self.assertEqual(
            check_workflows._job_failures(job, "merge-conflict-reconcile.yml:reconcile"), []
        )
        self.assertEqual(job["cache-mode"], "none")
        self.assertEqual(job["with"], {"standards_revision": job["uses"].rsplit("@", 1)[1]})


if __name__ == "__main__":
    unittest.main()
