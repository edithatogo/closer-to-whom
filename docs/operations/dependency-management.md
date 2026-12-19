# Dependency management policy

The repository is qualifying hosted Renovate as its single dependency updater in
[issue #187](https://github.com/edithatogo/closer-to-whom/issues/187).
`renovate.json` inherits `github>edithatogo/renovate-config`; the machine-readable
ownership and rollout contract is `.github/dependency-policy.yaml`.

## Receiving gate

Dependabot remains the declared authority during qualification. Its existing
`.github/dependabot.yml` is deliberately retained until a receiving Renovate run
shows complete Python, Docker and GitHub Actions coverage with no unresolved
configuration or package-lookup errors. Parallel configuration is temporary and
must not be reported as completed single-bot ownership.

The [Dependency Dashboard](https://github.com/edithatogo/closer-to-whom/issues/214)
and active Renovate pull requests establish app access. The 19 December 2026
pre-migration dashboard also exposed two coverage problems: a SciPy lookup error,
and bare Action SHAs without version comments. Public PyPI returned SciPy metadata
successfully; this does not establish that the hosted updater's retry succeeded.
Retain its fresh dashboard/run evidence before retiring the fallback.

The first merged receiving revision,
`3d5d65b12478eac52cb9c92283b5739bbbf48599`, restored SciPy lookup and all 105
immutable Action references across 26 workflows. The dashboard refresh at
09:44:07 UTC on 19 December also exposed a runtime-policy gap: the refreshed
[Python proposal #229](https://github.com/edithatogo/closer-to-whom/pull/229)
changed `mise.toml` from 3.14 to 3.15.3. Renovate extracts `python/cpython` for
mise and `actions/python-versions` for setup-python, in addition to `python`
for the other managers. The local restriction now covers all three identities,
and the native regression checks the actual extracted repository records. A
fresh hosted receiving run must confirm this correction before retirement.

After that receiving gate, remove the Dependabot version-update file and change
the ownership contract to `renovate`, with the exact receiving revision and
evidence links. Retire overlapping bot proposals without upgrading their contents
implicitly. GitHub vulnerability alerts and independent dependency/security
scanning stay enabled; removing a version-update file does not mean disabling
those controls.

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
