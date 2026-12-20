# Repository controls and recovery

The machine-readable policy in `.github/repository-controls.json` is the reviewed
settings contract for this sole-maintainer repository. `AGENTS.md`, `SECURITY.md`,
and `CONTRIBUTING.md` link here rather than maintaining separate lists of checks.

## Validate in one command

```bash
make repository-controls
```

The command performs read-only requests to GitHub and writes
`artifacts/repository-controls.json`. It verifies the default branch, merge
preferences, applied ruleset identity, force-push and deletion protection, strict
required checks, conversation resolution, CodeQL thresholds, and zero mandatory
approvals. Added rules, duplicate rules, and removed checks are drift.

The receipt includes the observed main commit, observation time, full observation
hash, checker and policy hashes, and the local source identity. An uncommitted
checkout is explicitly marked dirty. A receipt qualifies only the named policy
controls at its observation time; it is not scientific or release qualification.

GitHub's public API hides some fields, including bypass actors and merge
preferences. An existing authorised `GITHUB_TOKEN` may expose them. The checker
does not request credentials or broaden permissions: hidden fields and failed
requests produce `unverified` and a nonzero exit, rather than assumed defaults.

To replay a complete observation collected through an existing authorised
connector:

```bash
make repository-controls SNAPSHOT=/approved/observation.json
```

The JSON observation has five fields: `captured_at` (UTC ISO timestamp),
`repository` (repository response), `branch` (main branch response),
`applied_rules` (the complete rules-for-main response), and `rulesets` (the full
definitions of all applied rulesets). Use GitHub's
[repository rules API](https://docs.github.com/en/rest/repos/rules) and retain all
pages. Observations older than 24 hours, future-dated observations, missing source
identities, and incomplete pages cannot pass. Replay receipts are labelled
`snapshot`; the command does not claim they were collected live.

The authenticated observation and resulting receipt retained with SEC-023 are
point-in-time evidence. Refresh them when assessing drift; do not treat the
committed copy as a perpetual assertion that settings remain unchanged.

## Sole-maintainer recovery

Repair a failed workflow or policy discrepancy in an ordinary branch, run the
applicable locked checks, and use a protected pull request with resolved review
threads. Refresh a stale candidate against current main and rerun its checks.
There is no second-maintainer, Code Owner, or last-push approval requirement.
Do not force-push main, disable a required check, add a bypass actor, or increase
token permissions to bypass an unavailable control observation.

Account-only security features remain separate from this repository-policy
receipt. The historical observation in `SECURITY.md` must not be promoted to a
fresh verification of secret-scanning features that the current API omits.

## Coverage and scientific inputs

The native test producer retains the existing 89% branch-aware coverage gate.
Only its isolated publisher receives `id-token: write`, authenticates to Codecov
with short-lived OIDC, and uploads the exact verified numeric artifact. It has
read-only repository access, no source checkout, no static upload credential, no
plugins, and no file discovery. Provider acceptance must be tied to the measured
commit and retained separately from an upload job's success.

`make check` still includes scientific materialisation. A fresh checkout needs
the approved frozen input files identified by `make scientific-inputs`; see the
[restoration runbook](scientific-inputs.md). Missing inputs remain a
concrete prerequisite, and the repository-control command does not waive it.
