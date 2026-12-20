import importlib.util
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[2]
SPEC = importlib.util.spec_from_file_location(
    "check_workflow_hardening", ROOT / "scripts/check_workflow_hardening.py"
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
_action_reference_failures = MODULE._action_reference_failures


SHA = "0123456789012345678901234567890123456789"


def workflow_with_steps(steps: list[object]) -> str:
    return yaml.safe_dump({"jobs": {"build": {"steps": steps}}})


class WorkflowActionReferenceTests(unittest.TestCase):
    def test_external_actions_require_full_commit_shas(self) -> None:
        text = workflow_with_steps(
            [
                {"uses": f"actions/checkout@{SHA}"},
                {"uses": "actions/setup-python@v4"},
                {"uses": "./local-action"},
            ]
        )
        self.assertEqual(
            _action_reference_failures(text, "fixture.yml"),
            ["fixture.yml: mutable or non-commit action reference: actions/setup-python@v4"],
        )

    def test_named_steps_require_full_commit_shas(self) -> None:
        for reference in ("v7", "main", "master", SHA[:12]):
            with self.subTest(reference=reference):
                text = workflow_with_steps(
                    [{"name": "Checkout", "uses": f"actions/checkout@{reference}"}]
                )
                self.assertEqual(len(_action_reference_failures(text, "fixture.yml")), 1)
        text = workflow_with_steps([{"name": "Checkout", "uses": f"actions/checkout@{SHA}"}])
        self.assertEqual(_action_reference_failures(text, "fixture.yml"), [])

    def test_reusable_workflows_require_full_commit_shas(self) -> None:
        for reference in ("v1", "main", SHA):
            with self.subTest(reference=reference):
                uses = f"owner/repo/.github/workflows/ci.yml@{reference}"
                text = yaml.safe_dump({"jobs": {"verify": {"uses": uses}}})
                self.assertEqual(
                    len(_action_reference_failures(text, "fixture.yml")), int(reference != SHA)
                )

    def test_quoted_flow_style_references_are_checked(self) -> None:
        text = 'jobs: {build: {steps: [{"name": "Checkout", "uses": "actions/checkout@v7"}]}}'
        self.assertEqual(len(_action_reference_failures(text, "fixture.yml")), 1)
        self.assertEqual(_action_reference_failures(text.replace("v7", SHA), "fixture.yml"), [])

    def test_local_actions_and_workflows_are_allowed(self) -> None:
        text = yaml.safe_dump(
            {
                "jobs": {
                    "build": {"steps": [{"uses": "./.github/actions/local"}]},
                    "verify": {"uses": "./.github/workflows/verify.yml"},
                }
            }
        )
        self.assertEqual(_action_reference_failures(text, "fixture.yml"), [])

    def test_missing_or_non_string_references_fail_closed(self) -> None:
        for value in (None, "", " ", True, 123, ["actions/checkout@v7"], {"ref": SHA}):
            with self.subTest(value=value):
                text = workflow_with_steps([{"uses": value}])
                self.assertEqual(len(_action_reference_failures(text, "fixture.yml")), 1)
                text = yaml.safe_dump({"jobs": {"verify": {"uses": value}}})
                self.assertEqual(len(_action_reference_failures(text, "fixture.yml")), 1)

    def test_external_reference_requires_an_owner_and_repository(self) -> None:
        for action in (
            "checkout",
            "/repo",
            "owner/",
            "owner//repo",
            "owner/repo/../action",
            "owner-/repo",
        ):
            with self.subTest(action=action):
                text = workflow_with_steps([{"uses": f"{action}@{SHA}"}])
                self.assertEqual(len(_action_reference_failures(text, "fixture.yml")), 1)

    def test_only_lowercase_full_hexadecimal_shas_are_allowed(self) -> None:
        for reference in ("A" * 40, "g" * 40, "a" * 39, "a" * 41):
            with self.subTest(reference=reference):
                text = workflow_with_steps([{"uses": f"actions/checkout@{reference}"}])
                self.assertEqual(len(_action_reference_failures(text, "fixture.yml")), 1)

    def test_action_subdirectories_are_supported(self) -> None:
        text = workflow_with_steps([{"uses": f"github/codeql-action/upload-sarif@{SHA}"}])
        self.assertEqual(_action_reference_failures(text, "fixture.yml"), [])

    def test_docker_actions_require_immutable_digests(self) -> None:
        image = "docker://ghcr.io/example/action"
        text = workflow_with_steps([{"uses": f"{image}@sha256:{'a' * 64}"}])
        self.assertEqual(_action_reference_failures(text, "fixture.yml"), [])
        for reference in (f"{image}:latest", f"{image}@sha256:{'a' * 63}"):
            with self.subTest(reference=reference):
                text = workflow_with_steps([{"uses": reference}])
                self.assertEqual(len(_action_reference_failures(text, "fixture.yml")), 1)

    def test_docker_actions_are_not_reusable_workflows(self) -> None:
        text = yaml.safe_dump(
            {"jobs": {"verify": {"uses": f"docker://ghcr.io/example/action@sha256:{'a' * 64}"}}}
        )
        self.assertEqual(len(_action_reference_failures(text, "fixture.yml")), 1)

    def test_run_blocks_do_not_create_action_references(self) -> None:
        text = """
jobs:
  build:
    steps:
      - run: |
          printf '%s\\n' 'uses: actions/checkout@main'
          # - uses: actions/setup-python@v4
"""
        self.assertEqual(_action_reference_failures(text, "fixture.yml"), [])

    def test_malformed_yaml_fails_closed(self) -> None:
        failures = _action_reference_failures("jobs: [", "fixture.yml")
        self.assertEqual(len(failures), 1)
        self.assertIn("invalid YAML", failures[0])

    def test_invalid_workflow_structure_fails_closed(self) -> None:
        for payload in (None, [], {}, {"jobs": []}, {"jobs": {"build": None}}):
            with self.subTest(payload=payload):
                self.assertTrue(_action_reference_failures(yaml.safe_dump(payload), "fixture.yml"))

    def test_invalid_step_structure_fails_closed(self) -> None:
        for steps in (None, "checkout", {"uses": f"actions/checkout@{SHA}"}, [None]):
            with self.subTest(steps=steps):
                text = yaml.safe_dump({"jobs": {"build": {"steps": steps}}})
                self.assertEqual(len(_action_reference_failures(text, "fixture.yml")), 1)


if __name__ == "__main__":
    unittest.main()
