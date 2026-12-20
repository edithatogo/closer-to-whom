# QA-010: testing applicability and replay contract

Reviewed on 2026-12-19. Native runner timestamps remain unchanged in the retained evidence.

This track addresses [issue 186](https://github.com/edithatogo/closer-to-whom/issues/186)
through the existing [PR 206](https://github.com/edithatogo/closer-to-whom/pull/206).
Its original demand-row permutation invariant is preserved. These are software
qualification results on synthetic fixtures; they do not validate the national
model, clinical assumptions, public-source facts, or operational service capacity.

## Applicability

The pinned standards [archetype policy](https://github.com/edithatogo/repository-standards/blob/613422dc046d858c39866e61bea6dcab67ebdd7f/profiles/archetype-profiles.json)
requires mutation testing for high-value logic, deterministic simulation for
stateful automation, and metamorphic testing where complete oracles are costly.
The [language maintenance standard](https://github.com/edithatogo/repository-standards/blob/613422dc046d858c39866e61bea6dcab67ebdd7f/docs/language-maintenance-assurance.md)
prefers pytest-gremlins and native pytest/Hypothesis relations, with exact tool
qualification and explicit outcome denominators.

| Gap | Applicable scope | Exclusions |
| --- | --- | --- |
| Mutation | The exact location-allocation, maximal coverage, and Pareto oracle in `optimisation.py` | Other modules, third-party code, generated outputs, and native boolean/boundary/return operators are outside this initial cohort. |
| DST: deterministic simulation testing | Rurality retrieval retry budgets, cached subdivision, restart, and failure states | No distributed consensus or service failover exists here. Daylight-saving behavior is unrelated to this issue. |
| MT: metamorphic testing | Scaling, demand conservation, and relabelling of bounded numerical problems | GeMTest is unnecessary and its documented Python constraint excludes this project's locked Python 3.14. No monotonicity assumption is made about unconstrained clinical or policy outcomes. |

## Numerical relations

The property suite uses synthetic integer costs 0–20, positive integer demand
weights 1–9, at most six rows and five candidates, and scaling factors 2–7.
Each of its three generated relations has at most 40 examples; the maximum
enumeration is ten subsets. Comparisons use relative and absolute tolerance
`1e-12`. `--hypothesis-seed=186` records an explicit replay seed and the tests also
declare deterministic generation for ordinary runs.

| Transformation | Required relation |
| --- | --- |
| Scale every cost and the coverage threshold by the same positive factor | Median and center objective values scale by that factor; selected and assigned sites stay fixed; covered demand stays fixed. |
| Scale every demand weight | Median cost and covered demand scale; the center objective and chosen sites stay fixed. |
| Duplicate every demand row and split its weight equally | All three objective values and selected sites stay fixed. |
| Reverse candidate labels | Optimal objective values stay fixed and mapped assignments remain feasible. Tied optima may use different identifiers. |
| Permute the existing PR 206 fixture's demand rows | Its median and coverage objectives and selected sites stay fixed. |

An intentionally unscaled median objective fails the cost-scaling relation.
Additional concrete regressions cover zero-weight rows, an exactly exhausted
enumeration budget, inclusive thresholds, stable ties, mixed Pareto directions,
and the existing oracle's explicit `1e-12` dominance/tie tolerance.

## Deterministic retrieval schedules

The eleven offline simulation cases call the real rurality retrieval functions
with explicit responses and a recorded logical retry clock. They cover immediate
success, one or two transient failures, three exhausted attempts, terminal invalid
data, forward/reverse completion orders at worker budgets one/two, full cache
replay, partial-cache restart, capped/incomplete traversal, and invalid cached data.
Every retry trace asserts exact attempts, sixty-second request limits, and
backoffs of 0.5 then 1.0 seconds without sleeping or accessing the network.

A small test executor preserves the standard ordered `map` contract while
prescribing completion order. This qualifies orchestration and cached state
transitions; it does not qualify operating-system thread scheduling or Windows
PowerShell transport. The incomplete/capped cases also use the normal thread
executor. Synthetic features and expected counts stay inside test fixtures.

## Mutation qualification and gates

The separate `mutation` dependency group pins pytest-gremlins 1.16.0. Its locked
dependencies reuse the existing pytest 9.1.1 and coverage 7.15.1; no existing package
version or production dependency changes. The qualification uses Python 3.14.11
and Hypothesis 6.156.6. Upstream release metadata declares MIT licensing and
Python 3.14 support; local execution, rather than classifiers alone, establishes
this repository's compatibility.

The engine generates mutations and runs tests. `scripts/check_mutation.py` is a
thin inventory/report gate over its public instrumenter and native JSON output.
It does not implement mutation operators or a competing test runner. Before any
mutants run, it rejects an empty cohort, more than 100 mutants, or pardons. The
inventory records the target, operators, generated identifiers, toolchain, and
source/test/configuration/lock hashes. Report qualification requires unique
declared identifiers, every generated identifier exactly once in the result,
the exact input path set with valid and matching SHA-256 digests, matching summary
counts, and no skipped instrumentation. Collection failures, missing executing-test evidence,
timeouts, errors, and unknown outcomes cannot qualify as genuine kills.

The product threshold is at least 80% genuine test kills divided by **all generated
mutants**. Survivors and uncovered mutants remain in that denominator; no
equivalent mutants or pardons are removed. This is a scoped regression floor,
not a universal adequacy score. Raw per-mutant results remain available for review.
The threshold was declared before measurement and was not lowered after the
first run exposed 14 survivors. Contract regressions subsequently killed all 39
mutants (35 comparison and 4 arithmetic); the resulting scoped score is 39/39.

The native tool must also kill both mutations of a boundary canary. A deliberately
weak companion test must kill the reversed comparison while leaving the changed
inclusive boundary alive. A green weak-control check therefore means the tool
correctly detected its known inadequacy, not that the weak test is adequate.

## Execution and retained evidence

The [workflow](../../.github/workflows/quality-frontier.yml) runs on relevant
pull-request paths, weekly, and manually. Ordinary fast/full checks retain their
existing commands and coverage scope. The QA lane replays its 53 focused cases
twice, qualifies both native controls, and measures the declared cohort.

| Resource | Pull request | Scheduled/manual |
| --- | --- | --- |
| Mutation command wall limit | 5 minutes | 20 minutes |
| Whole job wall limit | 10 minutes | 25 minutes |
| Mutant generation limit | 100 | 100 |
| Worker / per-mutant / memory limit | One subprocess / 30 seconds / 4 GiB virtual memory | Same |
| Evidence retention | 14 days, including failed or incomplete runs | Same |

GNU `timeout` bounds the process group with a ten-second termination grace.
The supported sequential engine avoids the local executor's denied Unix-socket
forkserver path; that failed parallel attempt remains recorded separately.
The initial sequential measurement took 29.02 seconds; the completed 39/39 cohort
took 27.10 seconds. These local timings are observations, not hosted guarantees.

Reproduce from the repository root with the locked tools:

```sh
uv sync --locked --extra dev --extra geo --group mutation
HYPOTHESIS_PROFILE=ci uv run --no-sync pytest --no-cov --hypothesis-seed=186 \
  tests/unit/test_optimisation.py tests/unit/test_retrieval_simulation.py \
  tests/unit/test_mutation_report.py tests/property/test_optimisation_metamorphic.py tests/mutation
```

The workflow contains the complete inventory, native measurement, and report-gate
commands. Its artifact binds the Git source commit, package versions, replay logs
and JUnit files, native reports, inventory hashes, and threshold outcomes. The
local receipt preserves qualification and failed-attempt hashes; hosted receiving
checks and the complete project gate remain separate integration obligations.

## Hosted completion on received main

The hosted QA receiving contract completed on 2026-12-19. The
[hosted receipt](../receipts/QA-010-testing-hosted-2026-12-19.json) preserves the
source identities, native outcomes, tool versions, artifact and report hashes,
and the independent verification of both runs. The local receipt above remains
historical evidence; its broader project-gate limitation is unchanged.

| Qualification | Verified run | Outcome |
| --- | --- | --- |
| PR candidate | [50470999026](https://github.com/edithatogo/closer-to-whom/actions/runs/50470999026) | Two replays of 53 passing tests; controls qualified; 39/39 genuine product kills in 33.06 seconds |
| Manual run on received main | [50472121744](https://github.com/edithatogo/closer-to-whom/actions/runs/50472121744) | Two replays of 53 passing tests; controls qualified; 39/39 genuine product kills in 30.26 seconds |

The PR head was `6e797891cd19cf2d6c000d1b82cd5fd3ec066def`; its tested merge commit
was `84a65bff3afa727370ff9777f84d65a7f9d24d6d`. Received main and the manual checkout
were `3d5d65b12478eac52cb9c92283b5739bbbf48599`. All three revisions have tree
`d8d275cf7b3254b01bdb7e96c9e6ecb5581a0f69`. The artifacts' source records and every
required input and target hash match their exact committed source.

Each native boundary control killed both generated mutations. Each deliberately
weak control killed one mutation and retained its expected inclusive-boundary
survivor. Neither product cohort had survivors, uncovered mutants, timeouts,
errors, pardons, skipped instrumentation, or missing identifiers. The 80% minimum
threshold remains unchanged.

The manual job log records the twenty-minute mutation budget. The exact received
workflow resolves the job limit to twenty-five minutes for its observed
`workflow_dispatch` event. Both artifact ZIP digests match GitHub metadata and
uploader logs; native report and inventory digests match their gate receipts.
All job steps, including artifact upload and post-job steps, succeeded.

This observed manual run satisfies the scheduled/manual receiving requirement.
It does not claim that a weekly cron invocation has already occurred, or that
the separate scientific-input and publication gates have completed.
