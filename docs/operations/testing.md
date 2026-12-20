# Verification and test strategy

The harness follows a risk-based test pyramid plus independent release gates.

## Test layers

- unit tests for formulas, validators, and transforms;
- Hypothesis property tests for non-negativity, monotonicity, conservation, assignment, and optimisation bounds;
- metamorphic tests for scale invariance, facility dominance, and route/cost transformations;
- Arrow schema and source/assumption contract tests;
- end-to-end synthetic pipeline tests;
- golden digests for stable fixtures;
- JAX-versus-NumPy differential tests;
- Mojo canary and differential suite when installed;
- package build, clean-wheel install, CLI, dashboard, and container smoke tests;
- double-build reproducibility checks;
- privacy, licence, secret, claim-boundary, workflow, and generated-file drift checks;
- dependency vulnerability, SBOM, and workflow static analysis where tools are available.

## Failure semantics

Required gates fail closed. Optional integrations are recorded as unavailable, not silently skipped as passed. Release receipts distinguish pass, fail, skipped-not-installed, and not-applicable.

## Coverage

Coverage is a floor, not the quality measure. Publication-critical logic also needs property or differential evidence and explicit invariants.

## Native mutation tool upgrades

The exact release accepted by `scripts/check_mutation.py` is qualified separately
from the `mutation` dependency group. A Renovate version bump therefore stops at
the inventory guard until the new engine has been exercised on the declared
cohort. Keep this guard exact when updating the dependency.

For an upgrade, review the upstream instrumentation, selected operators, runner,
and JSON report changes, and verify the published package hashes. Test the
proposed guard in an isolated worktree on the locked Python 3.14 environment:

1. Install with `uv sync --locked --extra dev --extra geo --group mutation`.
2. Run the bounded suites twice with the deterministic settings in
   `.github/workflows/quality-frontier.yml`.
3. Run both native controls: the boundary test must kill both comparison mutants,
   while the deliberately weak test must kill one and retain one survivor.
4. Run the complete declared optimisation cohort with the same workflow commands,
   five-minute pull-request budget, 100-mutant cap, 30-second per-mutant timeout,
   zero pardons, and 80 percent genuine-kill floor.

Retain the source and lock hashes, exact toolchain, native reports, command logs,
and local gate results before accepting the new guard. Preserve the original
failed run and distinguish local qualification from the eventual receiving-head
workflow result. Timeouts, errors, incomplete reports, and unknown outcomes
continue to fail the lane.
