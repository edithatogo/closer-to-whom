# Dependency repair qualification — 2026-12-17

Track: SEC-020-harness-and-supply-chain-hardening. Scope: PR #249 and the
remaining dependency audit findings that block its integration.

## Acceptance criteria

Regenerate the affected lock records with the native uv resolver against public
PyPI, preserve the supported Python 3.14 contract and all dependency declarations,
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

## Current result

Pending the job for this exact branch revision. Once the candidate is retrieved
and verified, remove the temporary preparation workflow and rerun the ordinary
required checks on the actual committed lock. Keep advisory and test failures
visible; no production, clinical, source-rights or publication claim changes.
