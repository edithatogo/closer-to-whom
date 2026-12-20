"""Synthetic policy observations exercise fail-closed settings drift detection."""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "repository_controls", ROOT / "scripts/check_repository_controls.py"
)
assert SPEC and SPEC.loader
CONTROLS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTROLS)
POLICY = json.loads((ROOT / ".github/repository-controls.json").read_text())
NOW = datetime(2026, 12, 19, 9, tzinfo=UTC)


@pytest.fixture
def observation():
    return {
        "captured_at": NOW.isoformat(),
        "repository": copy.deepcopy(POLICY["repository"]),
        "branch": {"name": "main", "protected": True, "commit": {"sha": "a" * 40}},
        "rulesets": [copy.deepcopy(POLICY["ruleset"])],
        "applied_rules": [
            {
                "type": name,
                "parameters": copy.deepcopy(parameters),
                "ruleset_id": POLICY["ruleset"]["id"],
                "ruleset_source": CONTROLS.REPOSITORY,
                "ruleset_source_type": "Repository",
            }
            for name, parameters in POLICY["rules"].items()
        ],
    }


def evaluate(observation):
    return CONTROLS.evaluate(observation, POLICY, now=NOW)


def test_complete_observation_passes_and_binds_its_bytes(observation):
    result = evaluate(observation)
    assert result["status"] == "passed"
    assert result["observed_main_sha"] == "a" * 40
    observation["branch"]["commit"]["sha"] = "b" * 40
    assert evaluate(observation)["observation_sha256"] != result["observation_sha256"]


@pytest.mark.parametrize("rule", ["deletion", "non_fast_forward", "required_status_checks"])
def test_removed_required_rule_fails(observation, rule):
    observation["applied_rules"] = [
        item for item in observation["applied_rules"] if item["type"] != rule
    ]
    assert evaluate(observation)["status"] == "drift"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("required_approving_review_count", 1),
        ("require_code_owner_review", True),
        ("require_last_push_approval", True),
        ("required_review_thread_resolution", False),
        ("dismiss_stale_reviews_on_push", False),
        ("required_reviewers", [{"reviewer": "another-person"}]),
    ],
)
def test_solo_maintainer_and_thread_controls_cannot_silently_drift(observation, name, value):
    rule = next(item for item in observation["applied_rules"] if item["type"] == "pull_request")
    rule["parameters"][name] = value
    assert evaluate(observation)["status"] == "drift"


@pytest.mark.parametrize("change", ["weakened", "removed", "additional"])
def test_required_checks_match_the_reviewed_policy(observation, change):
    rule = next(
        item for item in observation["applied_rules"] if item["type"] == "required_status_checks"
    )
    if change == "weakened":
        rule["parameters"]["strict_required_status_checks_policy"] = False
    elif change == "removed":
        rule["parameters"]["required_status_checks"].pop()
    else:
        rule["parameters"]["required_status_checks"].append({"context": "unreviewed-gate"})
    assert evaluate(observation)["status"] == "drift"


def test_public_api_hidden_bypass_is_unverified_not_an_empty_list(observation):
    del observation["rulesets"][0]["bypass_actors"]
    result = evaluate(observation)
    assert result["status"] == "unverified"
    assert "ruleset.bypass_actors" in result["unverified"]


def test_added_bypass_and_second_ruleset_fail(observation):
    observation["rulesets"][0]["bypass_actors"] = [{"actor_type": "RepositoryRole", "actor_id": 5}]
    assert evaluate(observation)["status"] == "drift"
    observation["rulesets"] = [copy.deepcopy(POLICY["ruleset"])] * 2
    assert evaluate(observation)["status"] == "drift"


@pytest.mark.parametrize("change", ["duplicate", "foreign", "malformed"])
def test_applied_rule_identity_and_completeness_are_required(observation, change):
    if change == "duplicate":
        observation["applied_rules"].append(copy.deepcopy(observation["applied_rules"][0]))
    elif change == "foreign":
        observation["applied_rules"][0]["ruleset_id"] += 1
    else:
        observation["applied_rules"].append(None)
    assert evaluate(observation)["status"] == "drift"


@pytest.mark.parametrize(
    "captured",
    [
        (NOW - timedelta(hours=25)).isoformat(),
        (NOW + timedelta(minutes=6)).isoformat(),
        "2026-12-19T09:00:00",
        None,
        12,
    ],
)
def test_stale_or_invalid_observation_cannot_pass(observation, captured):
    observation["captured_at"] = captured
    assert evaluate(observation)["status"] != "passed"


@pytest.mark.parametrize("commit", [None, [], {}, {"sha": "main"}, {"sha": "a" * 39}])
def test_missing_or_malformed_source_identity_cannot_pass(observation, commit):
    observation["branch"]["commit"] = commit
    result = evaluate(observation)
    assert result["status"] == "unverified"
    assert "branch.commit.sha" in result["unverified"]


def test_unavailable_repository_metadata_is_never_assumed_enabled(observation):
    del observation["repository"]["allow_squash_merge"]
    assert evaluate(observation)["status"] == "unverified"


def test_different_repository_and_disabled_protection_fail(observation):
    observation["repository"]["full_name"] = "example/unrelated"
    observation["branch"]["protected"] = False
    assert evaluate(observation)["status"] == "drift"


@pytest.mark.parametrize("invalid", [None, [], "not-an-observation", 7])
def test_malformed_top_level_replaces_any_stale_pass_receipt(tmp_path, monkeypatch, invalid):
    snapshot = tmp_path / "observation.json"
    snapshot.write_text(json.dumps(invalid))
    output = tmp_path / "receipt.json"
    output.write_text('{"status": "passed"}')
    monkeypatch.setattr(
        sys,
        "argv",
        ["check_repository_controls", "--snapshot", str(snapshot), "--output", str(output)],
    )
    monkeypatch.setattr(CONTROLS, "source_identity", dict)
    assert CONTROLS.main() == 1
    receipt = json.loads(output.read_text())
    assert receipt["status"] == "unverified"
    assert receipt["error"].startswith("TypeError:")
