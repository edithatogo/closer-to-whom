# Offline qualification of a retained candidate

This command evaluates a previously completed, separately identified scientific
candidate under a new committed analysis revision. It does not acquire sources,
rebuild routing, restore the historical freeze, approve replacement inputs or
publish results.

## Acceptance contract

1. Require explicit SHA256 pins for the routing and completed-science receipts.
   Validate every indexed file, both candidate boundaries, and the shared input
   lineage before creating any output.
2. Use the current clean committed analysis revision in an owned detached
   worktree. Verify prior receipt source inventories against their recorded Git
   revisions. Keep original public-source files, historical reports, the lockfile
   and runtime-relevant project configuration unchanged across analysis revisions.
   Record other source changes explicitly.
3. Copy only verified retained scientific inputs and captured stage reports. Run
   the existing analysis plan for all ten reports; perform no source acquisition.
4. Require successful source bindings and the three current product-constraint,
   cost-accounting and frontier contracts. Recognising an exact historical report
   does not satisfy these contracts.
5. Retain new native reports, hashes, logs, candidate sidecars and both parent
   receipts. Keep routing, prior-analysis and current-analysis identities separate.
   Preserve a failure receipt and partial new reports if any stage fails. Verify
   that the invoking checkout and both original input inventories remain unchanged.

The original scientific replay command and its protected-source guard remain
unchanged. This is a separate qualification path for already retained inputs.

## Run from the committed analysis checkout

Use the SHA256 identities from the previously verified receiving record. Computing
new expected pins from an unverified copy would remove the identity check's value.
The following variables stand for those already known identities and the intended
current Git commit:

```bash
uv run --locked python -m scripts.qualify_retained_scientific_candidate \
  --routing-dir /path/to/retained-routing \
  --candidate-dir /path/to/completed-scientific-candidate \
  --output /path/to/new-offline-qualification \
  --routing-receipt-sha256 "$CTW_ROUTING_RECEIPT_SHA256" \
  --candidate-receipt-sha256 "$CTW_CANDIDATE_RECEIPT_SHA256" \
  --expected-analysis-revision "$CTW_ANALYSIS_REVISION"
```

The output directory must not already exist and must be outside the invoking
repository and both input directories. No new environment is created: subprocesses
use the invoking interpreter with the detached revision's source directory. Missing
Git producer objects fail locally instead of triggering a lazy fetch.

The existing analysis plan produces ten reports in seven subprocess steps, ending
with the cross-report checker. Receipt-bound Parquets and the six captured input
reports are copied into the temporary worktree. The four captured stage snapshots
and both original receipts are retained alongside the new output. Historical
national reports are removed from the temporary worktree before execution so a
failed stage cannot retain an untouched historical report as a new result.

## Source and runtime boundaries

All indexed members of both supplied bundles are verified, including source
captures not consumed by this run. Shared routing, geography, population, facility
and cost-parameter inputs must have the same identities in both generations.
The receipt records actual file counts; the full retained continuation currently
has 359 routing members and 560 completed-science members.

The recorded producer source inventories are checked against their own Git
commits. The prior completed-analysis commit and new analysis commit must have
identical `data/public/`, historical `reports/`, `uv.lock`, `.python-version` and routing-compose
content. Runtime-relevant `pyproject.toml` tables (`project`, `build-system`,
`dependency-groups` and `tool.uv`) must also match. A lint-policy change can therefore
be admitted without changing the scientific runtime; both whole-file hashes and
every changed Git blob are recorded. Assumption metadata and analysis-code changes
remain visible in the source-change inventory.

Before any execution, the active Python major/minor must match `.python-version`.
The installed NumPy, SciPy, Polars, PyArrow, Pydantic, pydantic-core and PyYAML
versions must match their exact `uv.lock` entries. The receipt records those
versions and the interpreter executable and implementation. The SciPy MILP path
uses SciPy's bundled solver; it does not import the optional `highspy` package.

Inside the owned worktree, only the explicitly listed retained input reports and
new national reports may change among tracked files. The source checkout and both
original indexed bundles are checked again before a successful receipt is written.

## What a successful receipt means

The native checker must return all three current method statuses:

| Contract | Required status |
| --- | --- |
| Cost accounting | `current_v1_1_distinct_reimbursement_and_incomplete_perspectives` |
| Source-bound frontier | `current_v1_1_source_bound_partial_resource_frontier` |
| Treatment product constraints | `current_v1_1_source_product_constraints_not_course_estimates` |

Successful historical recognition, a passing process exit alone, or a preserved
old report does not meet these requirements. The source-binding helper must also
verify the current report inputs. The resulting status
`retained_candidate_current_methods_qualified` describes this bounded method
qualification only. Candidate sidecars retain their unapproved-candidate
designation; no frozen replacement or publication is implied.

If execution fails, the new directory retains the failure receipt, stage log and
only the newly generated partial reports. The source checkout and original input
bundles remain separate. Unit tests use tiny, explicitly synthetic bundles and
stub native report execution to test transport and acceptance boundaries; they do
not replace an actual ten-report run on the retained candidate.

## Received execution

The command completed on clean analysis revision
`70cea8b611714f142b24fe214857d71ddb7e3908` on 19 December 2026. The record
`conductor/receipts/CTW-080-current-method-candidate-2026-12-19.json` binds the
original routing producer, the previous completed candidate, the new analysis
revision and every input and output digest. All seven stages produced the ten
reports, with all three current method contracts and source bindings passing.
The qualification receipt has SHA256
`62d5c21f987610a4cf722783bf8c364ca1530a60c56afcc4089b7cab7c0bd970`.

Independent calculations checked the five configurations' incomplete cost
perspectives, every projected clinical product record and scenario reference,
and the finite frontier's objectives and removal cases directly from keyed
inputs. Shared existing numeric values across all ten reports matched the
previous corrected candidate on the same retained inputs. New fields and
categorical changes were assessed separately. This comparison does not claim
byte-identical reports or recovery of the original frozen Parquets.

The completed output retains 54 indexed files and both parent receipts; all
359 routing and 560 prior scientific members were verified before reuse. Both
prior bundles and the invoking checkout remained unchanged. The original
historical replay gate remains held. This receiving record describes the stated
analysis revision; later source changes require their own receiving checks or
an explicit, verified account of unchanged scientific implementation files.

## Verify saved outputs without regenerating them

Use `scripts.verify_retained_scientific_candidate` when the ten reports have
already been qualified and only the saved current candidate is available. This
command reads the candidate in place. It does not call the seven-stage analysis
plan, import data into a checkout, create a worktree, fetch sources or replace
historical reports. The no-argument national checker continues to recognise the
exact committed historical reports; this separate command requires all three
current contracts.

Prepare a clean checkout of the exact `analysis_source_revision` recorded in the
known qualification receipt. This is the **original analysis source**, not a claim
that the new verifier generated those reports. The received candidate above uses
`70cea8b611714f142b24fe214857d71ddb7e3908`. In a clone containing only the squash merge,
that earlier commit may need explicit preparation from the preserved PR reference
before going offline. The verifier itself never fetches missing Git objects.

Run from the checkout containing the new verifier, using its locked environment
and an independently known receipt digest:

```bash
make retained-scientific-verify \
  CANDIDATE=/path/to/saved-current-candidate \
  RECEIPT_SHA256="$CTW_QUALIFIED_RECEIPT_SHA256" \
  SOURCE_ROOT=/path/to/clean-original-analysis-checkout \
  RECEIPT=/path/to/new-verification-receipt.json
```

The equivalent module invocation accepts `--candidate-dir`, `--receipt-sha256`,
`--source-root` and optional `--receipt`. With no receipt output path, it prints
the result only. An output receipt must be a new file outside both input
directories and outside the verifier checkout's scientific `data/public`,
`data/derived` and `reports` trees. Ordinary `artifacts/` metadata remains allowed.

Verification checks every indexed current member, all ten reports and their ten
candidate sidecars, the embedded parent receipt identities, and the 19 consumed
input bindings. It verifies producer source inventories against the recorded Git
objects, the clean original analysis revision, the recorded source compatibility
and qualifier hash, and the active locked scientific runtime. It then applies the
existing current contracts and source-binding checks to the explicit candidate
paths. The output records the new verifier and helper hashes separately from the
original analysis revision. Imported model validators and their loaded package
dependencies must match that selected producer's source bytes. The active Python
patch version, implementation, family pin and seven package versions must match
the qualification receipt as well as the lock; the executable's installation path
may differ. Both candidate bytes and tracked analysis-source files are checked
again before success.

The received current candidate contains 54 indexed members. Its separately saved
`README.md` is observed and preserved but is not in the original pinned inventory;
the output lists it as unindexed metadata, without scientific validation. The two
embedded parent receipts preserve their original 359- and 560-member inventories,
but those full parent bundles are not required or reverified here. The result
therefore explicitly records `full_parent_inventory_reverification: false`.

Status `retained_current_candidate_verified_without_regeneration` confirms
integrity and current-contract verification of previously qualified outputs. It
does not establish another analysis run, numerical recalculation, full parent
data revalidation, historical frozen-input replay, replacement-freeze approval,
publication or empirical qualification. Synthetic unit fixtures exercise the
transport and refusal boundaries; they do not supply national data or replace
verification of the actual retained candidate.
