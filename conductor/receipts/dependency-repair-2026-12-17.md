# Dependency repair qualification — 2026-12-17

Track: SEC-020-harness-and-supply-chain-hardening. Scope: PR #249 and the
remaining dependency audit findings that block its integration.

## Acceptance criteria

Regenerate the affected lock records with the native uv resolver against public
PyPI, preserve the supported Python 3.14 contract and provenance bytes,
and retain hashes and tool versions. The candidate must pass the unchanged
repository quality/governance gate and security audit. Final approval and merge
require all applicable Actions on the exact committed candidate and current base.

## Implementation and verification plan

A temporary PR-only job uses read-only repository permissions to upgrade the ten
packages implicated by the existing audit or this security PR. It installs the
frozen result, checks lock portability, runs `make check`, and audits the resulting
environment. It retains the complete generated lock, diff, native hash and tool
metadata as review evidence. It has no write token, automatic commit, deployment,
publication, owner attestation or scientific acceptance action.

The existing audit at PR head ae6f12848ab310769311c0bf25a1ef1e335100a3 found
14 advisories in eight remaining packages after the filelock/virtualenv repair.
Some orjson entries advertised no fixed version in that result. A generated
candidate is therefore not evidence that the advisory gate has passed: any
remaining finding stays a blocker.

The preferred option is a targeted native regeneration, which preserves ordinary
constraints and limits unrelated dependency churn. Hand-editing lock records
would not establish a resolved environment; disabling the audit would remove the
acceptance condition. The local execution workspace is offline, so hosted Actions
is the available native execution route. No local test success is claimed.

## Native candidate and serializer repair

The hosted preparation ran at `67a83f534ac3cd5ace92e68f4bd4bc56a00b7d6d`
in [run 49926681406](https://github.com/edithatogo/closer-to-whom/actions/runs/49926681406).
Its complete uv-generated lock was retained as artifact 17059425580 and recovered
from the 176 logged byte chunks; SHA-256
`ca15113956447367a56ec5463f1b7e1bcbe94797f5936fc9f355afa295d4e588`
matched the native receipt. The hosted candidate passed 180 tests, lint and type
checks, then correctly rejected the stale Conductor test count of 179. Its audit
step did not run after that failure. A separate native resolution and audit
still found four unpatched orjson advisories.

The single provenance wrapper now calls the public `pydantic_core.to_json` API,
using the already locked Pydantic core package. Its direct dependency is explicit.
Recursive key ordering, ISO date strings, null nonfinite floats and the historical
64-bit integer bounds preserve the documented JSON/YAML fingerprint inputs.
Unsupported objects and non-string keys still fail. No orjson API or decoder is
retained. This is a bounded replacement; no general orjson API compatibility is
claimed.

[The byte comparison receipt](dependency-serializer-compatibility-2026-12-17.json)
records the previous orjson 3.11.9 encoder, the exact Pydantic core 2.46.4
replacement and twelve fixture groups. It includes all five current assumption
YAML files, their combined relative-path fingerprint, Unicode, date and numerical
boundaries, and a reproducible corpus sampled from 20,000 floating-point bit
patterns. All compared bytes match. Three regression tests retain fixed output
bytes, the sampled float digest and invalid-input rejection without importing the
removed package. The mechanical Conductor test count is now the actually collected
183; historical release and scientific receipts are unchanged.

Native uv 0.13.15 regenerated the final lock on CPython 3.14.11. It contains 144
records and no orjson package, with SHA-256
`65d19e976efa7dcf9638cf03fab9b7368394749811eafd9d90e99217950f9dca`.
The targeted certifi, filelock, mkdocs-material, msgpack, pip, setuptools, urllib3
and Werkzeug fixes are retained, as is virtualenv 21.18.1. Public-PyPI lock
portability passed. No audit suppression or exception was added.

## Verification and remaining gates

The frozen native environment audit reported zero known vulnerabilities across
142 public packages; the local project itself is not published on PyPI and was
reported as unauditable by pip-audit. The isolated final suite passed all 183 tests
with 89.58% branch-inclusive coverage against the unchanged 89% floor. Ruff
formatting/lint and mypy passed. The old and replacement encoders matched on the
retained byte fixtures.

The full local `make check` is not claimed to pass. Local Pyright processes were
terminated with exit 247; a bounded 256 MB attempt explicitly exhausted its heap.
An independent remaining-target run passed the tests and early contracts, then
stopped at the unavailable frozen `national-demand-cells.parquet` input. No
substitute dataset or refreshed publication receipt is included. A concurrent
coverage attempt was also killed; its isolated rerun passed with bounded
numerical-library threads. These limitations remain visible alongside the actual
successes.

The temporary preparation workflow is removed. Ordinary required Actions must
now qualify the actual committed candidate and current base before approval and
merge; receiving-main verification remains separate. Production, clinical,
source-rights and publication authority remain unchanged.
