import base64
import json
import re
from pathlib import Path

import yaml


def test_dependency_ownership_matches_the_receiving_phase() -> None:
    policy = yaml.safe_load(Path(".github/dependency-policy.yaml").read_text(encoding="utf-8"))
    owner = policy["authoritative_update_system"]
    assert {item["owner"] for item in policy["ecosystems"].values()} == {owner}
    assert all(item["automerge"] is False for item in policy["ecosystems"].values())

    dependabot = Path(".github/dependabot.yml")
    migration = policy["migration"]
    if migration["status"] == "awaiting_hosted_coverage":
        assert owner == "dependabot"
        assert dependabot.is_file(), "Keep existing coverage until Renovate is qualified"
        assert migration["dependabot_config_retained"] is True
        configured = yaml.safe_load(dependabot.read_text(encoding="utf-8"))
        assert {item["package-ecosystem"] for item in configured["updates"]} == {
            "pip",
            "github-actions",
            "docker",
        }
    else:
        assert migration["status"] == "received"
        assert owner == "renovate"
        assert not dependabot.exists(), "Do not retain competing version-update configuration"
        assert migration["dependabot_config_retained"] is False
        assert re.fullmatch(r"[0-9a-f]{40}", migration["receiving_revision"])
        assert migration["receiving_evidence"].startswith("https://github.com/")


def test_declared_manifests_exist_and_preserve_the_qualified_runtime() -> None:
    policy = yaml.safe_load(Path(".github/dependency-policy.yaml").read_text(encoding="utf-8"))
    for ecosystem in policy["ecosystems"].values():
        assert Path(ecosystem["manifest"]).exists()
        for manifest in ecosystem.get("additional_manifests", []):
            assert Path(manifest).is_file()
        if "lockfile" in ecosystem:
            assert Path(ecosystem["lockfile"]).is_file()
    for manifest in policy["renovate_policy"]["runtime_manifests"]:
        assert Path(manifest).is_file()
    assert (
        policy["renovate_policy"]["allowed_python_series"]
        == Path(".python-version").read_text(encoding="utf-8").strip()
    )


def test_central_inheritance_and_explicit_review_policy_are_declared() -> None:
    config = json.loads(Path("renovate.json").read_text(encoding="utf-8"))
    policy = yaml.safe_load(Path(".github/dependency-policy.yaml").read_text(encoding="utf-8"))
    assert policy["migration"]["central_preset"] in config["extends"]
    assert "helpers:pinGitHubActionDigests" in config["extends"]
    assert "rangeStrategy" not in config, "Inherit the central range-preserving policy"
    # Native Renovate tests exercise precedence against the actual inherited package rules.
    review = next(rule for rule in config["packageRules"] if rule.get("matchPackageNames") == ["*"])
    assert review["automerge"] is False
    assert review["platformAutomerge"] is False


def test_native_validator_dependencies_have_exact_versions_and_sha512_integrity() -> None:
    manifest = json.loads(Path("tests/renovate/package.json").read_text(encoding="utf-8"))
    lock = json.loads(Path("tests/renovate/package-lock.json").read_text(encoding="utf-8"))
    assert manifest["private"] is True
    assert manifest["allowScripts"] == {"re2": True}
    assert "dependencies" not in manifest
    assert lock["lockfileVersion"] == 3
    assert "dependencies" not in lock["packages"][""]
    assert lock["packages"][""]["devDependencies"] == manifest["devDependencies"]
    version = manifest["devDependencies"]["renovate"]
    assert manifest["devDependencies"] == {"renovate": version}
    assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    assert lock["packages"]["node_modules/renovate"]["version"] == version
    migration = json.loads(
        Path("tests/renovate/yarn-tar8-migration.json").read_text(encoding="utf-8")
    )
    assert migration["renovate_version"] == version
    assert manifest["overrides"] == {
        f"@yarnpkg/core@{migration['yarn_core_version']}": {"tar": migration["tar_version"]},
        f"renovate@{version}": {
            "cacache": migration["cacache_version"],
            "minimatch": migration["minimatch_version"],
            "glob": migration["glob_version"],
        },
        f"cacache@{migration['cacache_version']}": {"glob": migration["glob_version"]},
    }
    for name, package in lock["packages"].items():
        if not name:
            continue
        assert package["dev"] is True, name
        assert package["resolved"].startswith("https://registry.npmjs.org/"), name
        algorithm, encoded = package["integrity"].split("-", 1)
        assert algorithm == "sha512", name
        assert len(base64.b64decode(encoded, validate=True)) == 64, name
