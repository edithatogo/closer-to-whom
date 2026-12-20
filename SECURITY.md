# Security policy

## Reporting a vulnerability

Report security, privacy, data-licence, or provenance concerns privately through
[GitHub Security Advisories](https://github.com/edithatogo/closer-to-whom/security/advisories/new).
Do not include confidential payloads, health-service data, credentials, or live Healthpoint
responses in a public issue or pull request.

Please include the affected revision, a minimal reproducible description, and the impact. We aim to
acknowledge a report within 7 days, provide an initial assessment within 14 days, and coordinate a
fix or public disclosure timeline with the reporter. Do not test against production services or
attempt to access data outside the public aggregate scope.

Supported releases are the latest tagged release and `main`. The project intentionally fails closed
on live Healthpoint data, unknown redistribution rights, secrets, and prohibited data paths.

## Repository-control evidence

The current branch and merge policy is declared in
[the repository controls contract](.github/repository-controls.json). Its
[read-only validation and recovery procedure](docs/operations/repository-controls.md)
records the observed main revision, source and policy hashes, drift, and unavailable
fields. A public API response can hide bypass and merge preferences; missing values
must remain unverified. The validator never changes GitHub settings.

Preserve zero mandatory human approvals and the strict automated checks. Codecov
OIDC is confined to the publisher that downloads and validates a data artifact
without checking out repository code. No static Codecov token is required.

## Historical account-feature observation

As of 2026-07-21, the public repository reports secret scanning, push protection,
and Dependabot security updates as enabled. GitHub reports non-provider secret-pattern
scanning and secret validity checks as disabled/unavailable at the current account or
plan capability; this repository does not represent those controls as enabled.

The repository owner (`edithatogo`) is the enablement owner. The exact request is:
"Enable secret-scanning non-provider patterns and secret validity checks for
edithatogo/closer-to-whom, or enable the GitHub account/organisation plan capability
that makes those repository controls available." Until GitHub confirms that change,
the local secret scan, least-privilege workflows, and dependency checks remain
enforceable controls. The dated account observation above is not a fresh
attestation of features that the current read-only API cannot expose.
