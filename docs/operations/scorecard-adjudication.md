# Scorecard alert adjudication

The canonical remediation record is [repository-standards #55][issue55]. The
[SEC-022 track][track] covers publication, retained evidence and immutable workflow references.
Scorecard measures dated repository signals. Its numeric score does not replace the required
tests, dependency audit, security checks, scientific evidence or release gates.

## Verified baseline: 18 December 2026

The [consolidated evidence receipt][baseline] preserves the complete raw report and publication
retry evidence from [run 49968438277, attempt 2][baseline-run],
[analysis job 155177985413][baseline-job]. The report was generated at
`2026-12-18T13:44:38Z` for main revision `d5d728abf3482ec52c333bcb4900f136d89f802b`,
using Scorecard `v5.5.0` at engine commit `c395761df6afe1a69e476bc60a013a94bcbc153f`.
It reports **6.8/10**. All 18 check scores match the 17 December scan of the same source;
that repeat-measurement delta is **0.0**, not a post-repair result.

Computation and GitHub SARIF processing succeeded. Public Scorecard publication failed four
attempts with HTTP 400: the publisher's workflow verification could not establish membership of
CodeQL revision `1ad29ea4a422cce9a242a9fae469541dcd08addc` in
`github/codeql-action/upload-sarif`. The failure is a recorded publisher verification rejection;
it is not evidence that the upstream repository was compromised. The green workflow did not
establish that a current public API or badge result was available.

Pinned-Dependencies, Token-Permissions, Dangerous-Workflow, Security-Policy, SAST, CI-Tests,
Dependency-Update-Tool, Vulnerabilities, Binary-Artifacts and License each scored **10** in this
report. These observations do not waive the independent dependency audit or other required checks.

## Residual decisions

The owner retains the single-person operating model in
[DEC-012 and DEC-033][decisions]. The observed [main-high-assurance ruleset][ruleset]
requires pull requests, resolved review threads and strict automated checks; it blocks deletion
and force pushes. Required approving reviews are zero, CODEOWNERS and last-push approval are
disabled, and there are no bypass actors. The required contexts are `full`,
`test-matrix (3.14)`, `contracts`, `review`, `python-audit`, `codeql` and `CodeQL`.

| Check | Baseline score | Decision and remaining limitation |
| --- | ---: | --- |
| Branch-Protection | 4 | Preserve the documented solo-maintainer model and existing protection. Mandatory reviewer controls are not added solely to raise the score. This is an explicit governance exception, not maximal branch protection. |
| Code-Review | 0 | Retain zero mandatory human approvals and the automated gates. Agent review is advisory and does not become a second human approval. |
| Contributors | 3 | The contributor/organisation signal reflects the project's operating model. Do not add nominal contributors or organisations to improve it. |
| Fuzzing | 0 | The existing Hypothesis/fuzz workflow is not recognised by this check. Keep its tests; defer another external fuzzing integration unless the input and risk profile justify it. Do not describe this signal as fixed. |
| Signed-Releases | 0 | The historical signed-tag/release record does not establish that Scorecard recognises artifact signatures or provenance. Revisit artifact verification at the next separately authorised release. |
| Packaging | -1 | A supported package-publishing workflow was not detected. Existing release assets do not justify a new registry publication solely for this check; `-1` is an unavailable check result, not a pass. |
| CII-Best-Practices | 0 | Registration and criterion attestations remain a separate evidence task. Another repository's badge does not apply here. |
| Maintained | 5 | Retain the measured activity observation. Do not create artificial commits or issues to change it. |

Reassess these decisions when the maintainer model, distributed artifacts, input exposure or
required controls change. They do not dismiss any newly detected native alert, approve a new
release, or close the wider security and testing work in issues
[#186](https://github.com/edithatogo/closer-to-whom/issues/186),
[#187](https://github.com/edithatogo/closer-to-whom/issues/187) and
[#188](https://github.com/edithatogo/closer-to-whom/issues/188).

## SEC-022 implementation

[Grouped Actions PR #260][receiver] succeeds [PR #241][previous-receiver], which Dependabot
closed without merging. The four-file recovery patch retained in
[comment 7842384362][recovery] was not applied to #241. The receiving base now includes the
separate Codecov work from PR #259 at `15d4f30869be545f03ebd76ca686ac42f3872d0e`.
Its evidence and acceptance remain separate from this Scorecard remediation.

The three bounded owner actions are:

1. Receive the grouped update using official CodeQL revision
   [`ae92842b0e1a71cb1096410484456aebdbfe6541`][codeql-pin] and Scorecard Action
   [`23f22cd43608bae7a1f1fa2603d7314dee9538a5`][scorecard-pin] (`v2.6.0`). Both official
   upstream commits returned valid verified signatures, and the
   [upload-sarif manifest][sarif-manifest] was read at the exact CodeQL revision. Upstream
   verification does not itself establish acceptance by the public Scorecard publisher.
2. Retain `results.json` and `results.sarif` together in one SHA-pinned, 30-day Actions artifact,
   including after a publication failure. Use the action's native
   [`fail_on_publish_error` input and publication outputs][scorecard-manifest]. A permanent
   publisher rejection must fail; the documented network/408/429/5xx retry-and-warning behaviour
   still requires inspection of `results_published` and `publication_status`.
3. Validate actual YAML job and step `uses` fields, including named steps and reusable workflows,
   and run that validator before the independent dependency audit in PR CI. Preserve valid local
   paths and digest references without interpreting shell text as workflow configuration.

**Local candidate verification: 19 December 2026.** The locked Python 3.14.11 environment passed
280 tests and 35 subtests with 89.58% application coverage, lint, type, workflow and governance
checks. `make check` passed its test and schema stages before reaching the existing missing
`data/derived/national-demand-cells.parquet` prerequisite. The [SEC-022 receipt][receipt] retains
the full gate outcome and source/log hashes. Historical Codecov evidence remains unchanged.

## Received verification: 19 December 2026

PR #260 merged normally to `478f3cfec60d8a162b856ba4fc3fa9827a38525a`, with all seven required
checks and 14 checks overall passing. Pages deployment was correctly skipped on the PR.
The received tree `2535c27a53e99bf8209ee09c3ed51f789f3bb27e` matches the locally qualified tree.
The signed GitHub merge retained zero mandatory human approvals and unchanged protections.

[The fresh main-push scan][received-run], attempt 1, generated its report at
`2026-12-19T08:26:28Z` using Scorecard `v5.7.0` at engine commit
`d7552fb3cdc05e9f6426177d3328887304fce554`. Its source is exactly the received main revision.
The overall score is **6.8/10**, a **0.0** delta. Maintained changed from **5 to 6**; the other
17 check scores are unchanged. The engine changed from v5.5.0, so this comparison does not
attribute the activity change solely to repository edits.

Computation, artifact retention and GitHub SARIF processing all succeeded in
[analysis job 155713496161][received-job]. The downloaded [artifact 17300213300][received-artifact]
contains exactly `results.json` and `results.sarif`; its ZIP SHA-256 is
`74775fa039d6e9d18c169b5ab386cff59ce0b57ff706066b15585eb0ee5ff189`.
The receipt records both file hashes and the 30-day retention expiry of 18 January 2027.

Public publication is independently verified: an HTTPS GET of the [public Scorecard API][public-api]
returned **HTTP 200**, with the same source revision, report timestamp, engine, score and all
18 checks as the downloaded artifact. The runner logs confirm that publication outputs were set
but omit their values; the receipt does not invent an unobserved POST status or output value.
The earlier permanent HTTP 400 rejection is resolved for this received scan.

SEC-022 is complete for this bounded remediation. [The consolidated receipt][receipt] preserves
both raw reports, all check deltas, official pin verification, local and hosted evidence and the
public API verification. The residual decisions above remain applicable, with Maintained now 6.
The existing missing derived-input gate, Codecov follow-up, scientific work and release acceptance
retain their separate ownership. [Issue #55][issue55] is the reconciliation record for this delivery.

## Historical adjudication: July 2026

The earlier record states that alerts from the pre-hardening main baseline were individually
reviewed on 21 July 2026 and dismissed with comments in GitHub. Its rationale cited full action
pins, digest-pinned Python images, hash-locked `uv 0.11.29` bootstrap requirements, the private
advisory route in [SECURITY.md][security-policy], a Python 3.14 Hypothesis workflow, and the
solo-maintainer review exceptions. Those versioned statements describe that historical decision.
In particular, the later Fuzzing score of zero does not support a current claim that adding the
Hypothesis workflow resolved Scorecard recognition.

Future source-specific scans remain authoritative for their measured signals. Each new alert
requires a fix or an individual, evidence-backed disposition. This document is not a blanket
suppression rule and does not change scanner thresholds or branch protection.

[issue55]: https://github.com/edithatogo/repository-standards/issues/55
[track]: https://github.com/edithatogo/closer-to-whom/blob/main/conductor/tracks/SEC-022-scorecard-remediation.yaml
[baseline]: https://github.com/edithatogo/repository-standards/issues/55#issuecomment-7842274395
[baseline-run]: https://github.com/edithatogo/closer-to-whom/actions/runs/49968438277/attempts/2
[baseline-job]: https://github.com/edithatogo/closer-to-whom/actions/runs/49968438277/job/155177985413
[decisions]: https://github.com/edithatogo/closer-to-whom/blob/15d4f30869be545f03ebd76ca686ac42f3872d0e/conductor/decisions/decision-log.yaml
[ruleset]: https://github.com/edithatogo/closer-to-whom/rules/18829292
[receiver]: https://github.com/edithatogo/closer-to-whom/pull/260
[previous-receiver]: https://github.com/edithatogo/closer-to-whom/pull/241
[recovery]: https://github.com/edithatogo/closer-to-whom/pull/241#issuecomment-7842384362
[codeql-pin]: https://github.com/github/codeql-action/commit/ae92842b0e1a71cb1096410484456aebdbfe6541
[scorecard-pin]: https://github.com/ossf/scorecard-action/commit/23f22cd43608bae7a1f1fa2603d7314dee9538a5
[sarif-manifest]: https://github.com/github/codeql-action/blob/ae92842b0e1a71cb1096410484456aebdbfe6541/upload-sarif/action.yml
[scorecard-manifest]: https://github.com/ossf/scorecard-action/blob/23f22cd43608bae7a1f1fa2603d7314dee9538a5/action.yaml
[security-policy]: https://github.com/edithatogo/closer-to-whom/blob/main/SECURITY.md

[receipt]: https://github.com/edithatogo/closer-to-whom/blob/main/conductor/receipts/SEC-022-scorecard-remediation-2026-12-19.json

[received-run]: https://github.com/edithatogo/closer-to-whom/actions/runs/50465170796
[received-job]: https://github.com/edithatogo/closer-to-whom/actions/runs/50465170796/job/155713496161
[received-artifact]: https://github.com/edithatogo/closer-to-whom/actions/runs/50465170796/artifacts/17300213300
[public-api]: https://api.scorecard.dev/projects/github.com/edithatogo/closer-to-whom
