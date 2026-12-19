# Dependency management policy

Hosted Renovate is the repository's single version updater for Python, Docker,
GitHub Actions and runtime manifests. The migration is tracked in
[issue #187](https://github.com/edithatogo/closer-to-whom/issues/187).
`renovate.json` inherits `github>edithatogo/renovate-config`; the machine-readable
ownership and rollout contract is `.github/dependency-policy.yaml`.

## Receiving evidence

The replacement qualified on merged revision
`de880ea59e46939c7b3e67c03165e7ac6ee97906` on 19 December 2026. The
[native validation run](https://github.com/edithatogo/closer-to-whom/actions/runs/50473376052)
passed strict configuration validation and all six policy/extraction tests using
Renovate 44.166.0. It tested merge revision
`24b53cdcb5abfc0e3e8fa52e5b11d3d2d5834eaf`, whose tree
`8c2163e0598fa363884cc24c8085eda270f45ac8` is identical to received main.
The retained artifact verifies `uv.lock`, 26 actual Python runtime records across
all five managers and three package identities, and both Rust `stable` records.

The [Dependency Dashboard](https://github.com/edithatogo/closer-to-whom/issues/214)
then refreshed at 10:02:18 UTC. Hosted intake detected all 105 immutable Action
references across 26 workflows, the Python manifest including SciPy and
pytest-gremlins, hashed uv requirements, both Dockerfiles and Docker Compose.
It scheduled lockfile maintenance and grouped Action updates, reported no lookup
or configuration errors, and cleared the manual-run request. No Python 3.15
proposal remained. Renovate itself closed
[proposal #229](https://github.com/edithatogo/closer-to-whom/pull/229) unmerged at
10:02:19 UTC. The ownership contract records the exact revision, evidence URLs,
observation time and dashboard-body hash.

With that receiving gate satisfied, `.github/dependabot.yml` has been removed and
each ecosystem's owner is `renovate`. GitHub vulnerability alerts and independent
dependency/security scanning stay enabled. Removing the version-update file does
not disable those controls or upgrade existing dependencies. Overlapping stale
bot proposals are reconciled separately against the qualified policy.

### Migration history

The pre-migration dashboard exposed a SciPy lookup failure and bare Action SHAs
without version comments. The migration retained Dependabot coverage until
Renovate's actual intake, rather than an independent PyPI lookup alone, qualified
the replacement.

The first merged receiving revision,
`3d5d65b12478eac52cb9c92283b5739bbbf48599`, restored SciPy lookup and all 105
immutable Action references across 26 workflows. The dashboard refresh at
09:44:07 UTC on 19 December also exposed a runtime-policy gap: the refreshed
[Python proposal #229](https://github.com/edithatogo/closer-to-whom/pull/229)
changed `mise.toml` from 3.14 to 3.15.3. Renovate extracts `python/cpython` for
mise and `actions/python-versions` for setup-python, in addition to `python`
for the other managers. The corrected local restriction covers all three
identities, and the native regression checks the actual extracted Python and
Rust records. The second receiving run above confirmed that correction before
the fallback version updater was retired.

## Inherited policy and local exceptions

The [central preset](https://github.com/edithatogo/renovate-config) supplies a
bounded weekly schedule, PR limits, vulnerability alerts, GitHub Actions grouping,
and the supported three-day package-release cooldown. The reviewed central
revision is `c16e72dbc29f0df4a06b2ea7094ebb5e3b539970`. Security updates bypass the
routine cooldown under the inherited policy and still require repository checks.

Local rules disable both Renovate automerge and platform automerge, including the
central preset's low-risk digest/pin/patch opt-in. Dependency updates go through
the normal protected pull-request process without adding mandatory human reviews.
They retain the Python 3.14 checks, lockfile consistency, dependency audit, Bandit,
immutable-action checks, and repository contracts.

The central `rangeStrategy: auto` preserves the existing manifest ranges; the
frozen `uv.lock` remains the reproducible installation input. Weekly lockfile
maintenance and grouped non-major Python updates may propose changes for review.
This rollout does not itself upgrade packages or accept the broad pinning proposal.

Python is restricted to the qualified 3.14 series in manifests, toolchain files,
workflow inputs and Docker images. Python 3.15 remains held for separate wheel and
compatibility qualification. Deliberate Rust `stable` channels remain channels.
Dockerfile, Docker Compose, PEP 621/uv, hashed pip requirements, mise and pyenv
remain covered by Renovate's native managers.

## Immutable Actions coverage

Actions remain pinned to full commit SHAs and grouped by the inherited
`github-actions` rule. Renovate requires a version or branch comment beside each
SHA to know which upstream ref to follow. Comments record verified upstream tags;
the existing CodeQL and softprops snapshots follow their verified `main` and
`master` refs, and the shared privacy action follows `repository-standards/main`.
Comments do not change any executable revision. Updates to those branch-backed
pins still require the same protected pull-request checks and explicit merge.

See Renovate's official
[Actions extraction documentation](https://docs.renovatebot.com/modules/manager/github-actions/)
and [PEP 621/uv support](https://docs.renovatebot.com/modules/manager/pep621/).

## Verification and cost

The dedicated `Renovate configuration` workflow uses a standard public Ubuntu
runner, read-only repository permission, immutable Actions, an exact native
Renovate validator version, bounded runtime and concurrency. It does not run an
updater or create branches, pull requests or comments. No self-hosted runner or
paid service is introduced.

The official validator runs in strict repository mode. Native Renovate contract
tests resolve the inherited preset, exercise effective policy precedence,
inventory immutable Action extraction and Python/uv coverage, and retry the
specific SciPy datasource lookup. Runtime tests use each native extractor's
package identity, including mise and setup-python aliases, rather than a
constructed generic Python record. Their retained observations complement the
hosted updater's actual receiving run; they do not substitute for it.

Manual upgrades remain available for urgent fixes or unavailable update metadata,
with applicable lockfile changes and the same verification evidence.
