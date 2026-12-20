# Dependency management policy

Hosted Renovate is the repository's single version updater for Python, Docker,
GitHub Actions, runtime manifests and the native npm validator. The migration is
tracked in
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

### Native validator manifest discovery

The repository's only tracked npm manifest is the private development harness at
`tests/renovate/package.json`. The inherited `config:recommended` preset includes
`:ignoreModulesAndTests`, whose `**/tests/**` rule would otherwise hide that
manifest before npm extraction. The local npm manager therefore includes exactly
that manifest and overrides its own ignore list with all inherited exclusions
except `**/tests/**`. The global ignore list remains unchanged for other managers.
Other test projects, nested fixtures, vendor directories, installed modules and
example manifests remain outside this explicit npm scope.

This uses Renovate's documented manager-scoped
[includePaths](https://docs.renovatebot.com/configuration-options/#includepaths)
and non-mergeable
[ignorePaths](https://docs.renovatebot.com/configuration-options/#ignorepaths).
Appending a negative pattern to the inherited list does not cancel an existing
positive exclusion in the qualified native version. Strict configuration
validation checks the supported manager scope, and the native policy test now
applies `getMatchingFiles` to the fully resolved configuration before the existing
manifest/lock extraction checks. It tests the exact manifest against sibling,
nested, fixture and vendor examples and refuses a future tracked npm manifest
until its discovery scope is reviewed. These local observations do not establish
that the hosted updater has received the change; that requires separate receiving
evidence. The existing integrity lock, guarded migration, RE2 check, vulnerability
audit, single updater and explicit-merge policy retain their existing scope.

## Immutable Actions coverage

Actions remain pinned to full commit SHAs and grouped by the inherited
`github-actions` rule. Renovate requires a version or branch comment beside each
SHA to know which upstream ref to follow. Comments record verified upstream tags;
the existing CodeQL and softprops snapshots follow their verified `main` and
`master` refs, and the shared privacy action follows `repository-standards/main`.
Comments do not change any executable revision. Updates to those branch-backed
pins still require the same protected pull-request checks and explicit merge.

The merge-conflict reconciliation caller also tracks `repository-standards/main`
through a full commit pin and a `# main` comment. Native Renovate extraction
classifies this reusable workflow as `github-digest` with `exact` versioning;
the comment enables digest proposals and does not make execution mutable.
When reviewing an update, keep `with.standards_revision` equal to the `uses` pin
and inspect the called workflow's executable jobs. The reviewed
[callee at 3723466f](https://github.com/edithatogo/repository-standards/blob/3723466f0686592669a08f1d5f0df8f0b5e0cfa0/.github/workflows/reusable-merge-conflict-reconcile.yml)
sets a 12-minute timeout on its runner job. GitHub's
[reusable-caller schema](https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations#supported-keywords-for-jobs-that-call-a-reusable-workflow)
supports `cache-mode: none` but excludes caller-level `timeout-minutes`.
The local checks distinguish valid pinned reusable callers from executable jobs,
reject runner/step/timeout keys on callers, and continue requiring timeouts on
executable jobs. Unit and native extraction checks cover this boundary.

See Renovate's official
[Actions extraction documentation](https://docs.renovatebot.com/modules/manager/github-actions/)
and [PEP 621/uv support](https://docs.renovatebot.com/modules/manager/pep621/).

## Verification and cost

The dedicated `Renovate configuration` workflow uses a standard public Ubuntu
runner, read-only repository permission, immutable Actions, an integrity-locked native
Renovate validator installation, bounded runtime and concurrency. It does not run an
updater or create branches, pull requests or comments. No self-hosted runner or
paid service is introduced.

The official validator runs in strict repository mode. Native Renovate contract
tests resolve the inherited preset, exercise effective policy precedence,
inventory immutable Action extraction and Python/uv coverage, and retry the
specific SciPy datasource lookup. Runtime tests use each native extractor's
package identity, including mise and setup-python aliases, rather than a
constructed generic Python record. Their retained observations complement the
hosted updater's actual receiving run; they do not substitute for it.

The validator has a private npm manifest and generated lockfile in
`tests/renovate/`. Renovate is a development dependency of this validation project;
the manifest declares no runtime dependencies. Every locked package, including
optional packages, is marked for development use. The lockfile records the exact
Renovate version and the resolved tarball URL and SHA512 integrity for every
dependency. CI runs `npm ci` with lifecycle scripts disabled and development
dependencies explicitly included, which refuses a manifest/lockfile mismatch and
verifies the locked package bytes. It audits that graph and applies the reviewed Yarn archive
compatibility migration described below before loading the validator. It then
rebuilds only RE2, the native regex engine used by
Renovate. The RE2 package includes the expected SHA256 for its prebuilt binary inside
the integrity-locked npm tarball; a separate check verifies those bytes before the
validator loads them. An absent hash or a different binary fails this check, and the
native tests reject Renovate's less accurate JavaScript regex fallback. The validator
and native tests load the same local installation. The npm manifest is owned by
Renovate under the existing explicit merge policy; it does not introduce another
updater.

Installation, RE2 rebuilding and the audit explicitly include development dependencies
even when the surrounding environment selects production mode. Classifying the
validator correctly does not change its upstream licenses or waive vulnerabilities.
The native policy tests verify its actual development-scope extraction, and the
Python policy test checks the development classification and integrity of the
complete lock.

The already required `Dependency review / review` job also audits the complete
validator lock with `--include=dev --package-lock-only --ignore-scripts` and the
existing moderate severity threshold. This audit reads the lock without installing
or running dependency code, and a failed audit blocks the job. Its JSON result is
retained in the job log. The separate native job retains its installed-graph audit
and runtime qualification artifacts.

The existing dependency-review action and its AGPL denial remain unchanged. Its
[pinned configuration](https://github.com/actions/dependency-review-action/blob/bbc44d14a204704ccc493733616cd1e93a0321ec/src/schemas.ts)
defaults to runtime dependencies, and its
[implementation](https://github.com/actions/dependency-review-action/blob/bbc44d14a204704ccc493733616cd1e93a0321ec/src/main.ts)
filters scope before checking licences and vulnerabilities. Correcting this
test harness's declaration requires no licence allowance; the explicit required
lock audit preserves vulnerability coverage for all its development dependencies.
See the [npm audit contract](https://docs.npmjs.com/cli/v11/commands/npm-audit/) and
the [development-scope receipt](https://github.com/edithatogo/closer-to-whom/blob/main/conductor/receipts/SEC-023-native-validator-development-scope-2026-12-19.json).

Run the same checks from the repository root:

```sh
npm --prefix tests/renovate ci --include=dev --ignore-scripts --no-audit --no-fund
npm --prefix tests/renovate audit --include=dev --audit-level=moderate --json
node --test tests/renovate/test-migration.mjs
node tests/renovate/migrate-native-dependencies.mjs
npm --prefix tests/renovate rebuild re2 --include=dev --ignore-scripts=false
node tests/renovate/verify-install.mjs
tests/renovate/node_modules/.bin/renovate-config-validator --strict --no-global renovate.json
node --test tests/renovate/test-policy.mjs
node tests/renovate/test-compatibility.mjs
```

Regenerate the lockfile through npm when changing the declared validator version:
`npm --prefix tests/renovate install --package-lock-only --include=dev --ignore-scripts --no-audit --no-fund`.
Review the manifest and lockfile together, then run the checks above. See the
official [npm ci contract](https://docs.npmjs.com/cli/v11/commands/npm-ci/),
[lockfile format](https://docs.npmjs.com/cli/v11/configuring-npm/package-lock-json/)
and [Renovate validator documentation](https://docs.renovatebot.com/config-validation/).
The [upstream Renovate image](https://github.com/renovatebot/renovate/blob/45.43.6/tools/docker/Dockerfile)
also installs without scripts before rebuilding RE2. Its installer's
[artifact integrity documentation](https://github.com/uhop/install-artifact-from-github/blob/1.8.1/README.md#verifying-downloads-since-170)
explains how the npm package binds the native binary.

### Native-tool advisory history

The 19 December 2026 audit of Renovate 44.166.0 reported 15 affected dependency
entries, including four high-severity entries. Updating the validator to 45.43.6
and applying compatible transitive repairs initially reduced that to three entries.
That earlier `npm audit --json` result failed and remains recorded as failed:

| Dependency path | Installed version | Constraint retaining it |
| --- | --- | --- |
| `@yarnpkg/core` → `tar` | 7.5.24 | Renovate pins `@yarnpkg/core` 4.9.3, which requires `tar ^7.5.3` |
| `cacache` → `glob` | 13.0.7 | Renovate pins `cacache` 20.0.4, which requires `glob ^13.0.0` |
| `cacache` → `glob` → `minimatch` | 10.2.6 | The retained glob series requires `minimatch ^10.2.2` |

These were also the constraints in the latest upstream Renovate release at that
observation. The nested tar entry was high severity; glob and minimatch were
moderate. The validator ships Yarn archive helpers and a cacache implementation.
Its read-only configuration/extraction scope did not establish that every affected
path was unreachable. Dependency Review correctly blocked that graph; no advisory
exclusion, gate exemption or risk waiver was introduced.

### Reviewed validator compatibility repair

The repaired validator lock uses two exact, parent-scoped npm overrides:
`@yarnpkg/core@4.9.3` receives `tar 8.1.10`, and `renovate@45.43.6` receives
`cacache 21.0.2`. The resulting locked graph has zero reported vulnerabilities in
the actual npm audit. The workflow retains the audit JSON and fails on moderate
or higher findings; a successful audit remains specific to the checked graph and
observation time. Dependency Review and the other security checks remain enabled.

Tar 8 changes the parser and entry-body APIs, so an unadapted override is not a
compatible repair. `migrate-native-dependencies.mjs` makes two reviewed changes
to the installed Yarn package. It updates `tgzUtils.js` to iterate `tar.entries`
and read file bodies through `Readable.fromWeb`. The archive filtering, path
mapping, permissions and timestamps are unchanged. It also replaces the published
compressed worker bundle, which contained a separate copy of the old parser, with
a loader for Yarn's unchanged `Worker.js`. This resolves the worker's installed
path at runtime and retains the existing WorkerPool dispatch. Direct extraction,
the default worker and the asynchronous pool consequently use the migrated adapter.

The adapter follows the narrow API substitutions in the open, unmerged contributor
[Yarn proposal #7369](https://github.com/yarnpkg/berry/pull/7369), reviewed at
`b6d6a547186dc3800fd9ca9c39112202c632a148`, associated with
[issue #7364](https://github.com/yarnpkg/berry/issues/7364). The installed worker
loader change is local. This is explicitly a locally patched Yarn package, not an
unmodified or newly released upstream version. The
[tar 8 migration contract](https://github.com/isaacs/node-tar/blob/v8.1.10/README.md#migrating-from-version-7)
describes the parser/body change. The adapter retains default parsing policy;
qualification covers ordinary supported archives without claiming identical
behavior for every damaged or unsupported input.

`yarn-tar8-migration.json` records the exact versions, upstream source revision,
both original and patched file hashes, and the unchanged `Worker.js` and
`TaskPool.js` hashes. The installer resolves dependency versions through their
actual parent packages. It validates every version and source file before changing
either module, rejects unexpected paths or nonregular files, and accepts a repeated
installation only when the resulting bytes match the reviewed hashes. Six tests
check exact installation, idempotence and rejection of altered source, output and
worker contracts. These tests run immediately after a fresh `npm ci`.

The seven compatibility tests exercise six combinations of ordinary raw/gzip
archives and direct/default-worker/asynchronous extraction, plus Renovate's actual
file-cache implementation. Archive bytes and expected snapshots are retained in
`fixtures/ordinary-archive.json`; they cover files, directories, ordinary symlinks,
Unicode and long paths, duplicate-file order, prefix stripping, modes and safe
timestamps. The cache test verifies a retained cache produced with cacache 20,
new writes, missing and expired entries, streamed metadata, garbage collection,
removal and verification. Cacache 21 retains those interfaces and requires a newer
[Node engine](https://github.com/npm/cacache/blob/v21.0.2/package.json); the pinned
Node 24.24.0 runner satisfies it. Ten native Renovate tests additionally verify
configuration policy, extraction and updater coverage, including both overrides.
The compatibility module uses `node:test` through a direct Node invocation because
Yarn forwards process flags to its workers; the test runner's process isolation
flags are not valid worker arguments. All seven checks retain failing exit status.

The workflow keeps lifecycle scripts disabled apart from the existing explicit
RE2 rebuild. It retains the audit, installation manifest, native observations and
compatibility observations together. Updates still need the explicit merge policy.
Remove the Yarn override and both local modifications together when a released
upstream archive adapter and published worker use a fixed supported tar API and
the same compatibility, native and audit checks pass. Remove the cache override
when Renovate directly requires a fixed compatible cache dependency chain.

Manual upgrades remain available for urgent fixes or unavailable update metadata,
with applicable lockfile changes and the same verification evidence.

The spelling gate excludes the generated native-validator `node_modules` directory
so that `make check` remains usable after installing the locked native harness.
Authored validator source, policy tests and documentation remain in the gate;
package integrity, installed audit and native binary verification remain enforced
by the native workflow and the required development-inclusive lock audit.
