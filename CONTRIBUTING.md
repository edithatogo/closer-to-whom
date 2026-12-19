# Contributing

Use a Conductor track and conventional commits. Read `AGENTS.md`, update machine contracts before prose, add risk-appropriate tests, and retain public-data and claim boundaries.

```bash
uv sync --locked --all-extras
uv run pre-commit install --install-hooks
make check
```

Pull requests must state the decision or research question affected, assumptions changed, source and licence impact, clinical/equity impact, tests added, reproducibility result, and whether generated outputs changed.

## Repository assurance

This is a sole-maintainer repository. Ordinary pull requests require the automated
checks and resolved conversations, with zero mandatory approving reviews and no Code
Owner or last-push approval. The exact reviewed controls, recovery procedure, and
one-command drift check are documented in
[Repository controls](docs/operations/repository-controls.md).

Run `make scientific-inputs` before the full local check when preparing a new
checkout. It reports missing frozen inputs; it does not substitute demonstration
data or skip scientific validation. Follow the
[scientific input restoration runbook](docs/operations/scientific-inputs.md)
to restore an existing approved bundle.

Coverage authentication uses short-lived GitHub OIDC in an isolated publisher after
the native test job passes. Keep its exact artifact and source verification intact;
an upload success alone is insufficient to qualify provider processing.
