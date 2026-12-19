# Restore scientific validation inputs

`make check` regenerates the distributional equity, resilience, and optimisation reports from
four frozen aggregate Parquet files in the ignored `data/derived/` directory. A clean checkout
contains their receipts and published reports but does not contain these inputs. The source
freeze permits approved local use; it does not permit adding the files to Git, a public release,
a dashboard, or a shared evidence bundle.

The authoritative byte identities are in `data/public/scientific-inputs-manifest.json`. The
manifest checks each digest against its existing committed report. Its recorded row counts are
provenance metadata; the restore command verifies exact file bytes rather than accepting a
same-shaped replacement.

| Required filename | Recorded rows | SHA256 |
| --- | ---: | --- |
| `national-demand-cells.parquet` | 2,313 | `e198e77eae3ec9d5d9afe94fd9c2bb829e2fc877aede36bc4a3101fb4a5e7785` |
| `route-matrix.parquet` | 43,947 | `9dcb9cba37de8d2e7c332d8799daefb61a641fc5437e98e3416e95c21282190b` |
| `sa2-ethnicity.parquet` | 13,878 | `95388ad0ef9e44cb76ee75e22e4c62e546823fceab733841afe1b94d61cfd67f` |
| `sa2-vehicle-access.parquet` | 2,313 | `93dbc6b31dd919cc569e7fd55b01cb854aa0b0c3622717e15efa2dff28789b14` |

## Check and restore

Use the locked Python 3.14 environment. Inspect all missing or mismatched inputs without writes:

```bash
uv run python scripts/restore_scientific_inputs.py --check
```

The diagnostic lists each required path and its expected digest. `make check` performs this same
byte verification before any scientific materializer writes a report and validates the cross-report
contract again after generation. If an approved owner-held
backup contains the originals, assemble a separate directory containing exactly the four files
above, with those filenames directly inside it. Keep other inputs and receipts outside that
directory. Restore with:

```bash
uv run python scripts/restore_scientific_inputs.py --source /approved/frozen-scientific-inputs
make check
```

The command performs no network request. It validates the entire supplied directory and every
existing destination before creating any missing input. Unexpected entries, missing files,
symlinks, and wrong hashes fail the operation. Existing matching files are retained without
rewriting; existing mismatched files are preserved and require a separate owner decision.
Validated bytes are staged locally and installed without overwriting any destination. A late
installation failure removes only files created by that attempt. The command never edits
scientific reports, receipts, or the manifest.

For a source-only checkout, the following command verifies the committed manifest and report
references. It explicitly reports that scientific input bytes were not checked; it does not
replace `--check`, report regeneration, or `make check`:

```bash
uv run python scripts/restore_scientific_inputs.py --manifest-only
```

## If the originals are unavailable

The documented materialization pipeline is available, but replay requires the frozen source
inputs and routing engine. A current source download is not automatically the frozen version.

| Output | Existing materialization path and prerequisites |
| --- | --- |
| Population denominator | `materialize_stats_nz_population.py` consumes the approved `POPES_SUB_004 1.0` CSV. The recorded CSV SHA256 is `a5a786c53d1cc228a86d2e132ea5debbd594e0c5b80151911a57316afe0cf36a`; the captured Parquet SHA256 is `a530fe911950f05f98c1c3c49c8de901d0796285ce2e616457a67a76f71964f2`. |
| Ethnicity, vehicle access, demographic allocation | `materialize_sa2_census_stratifiers.py` joins the frozen population denominator to official 2023 Census SA2 data. It can replay saved JSON pages with `--snapshot-dir`. |
| National demand cells | `materialize_national_demand_cells.py` joins demographic allocation, official true-centroid routing points, the frozen urban/rural classification, the NZDep derivative, and the committed national calibration. The upstream scripts are `materialize_sa2_true_centroids.py`, `materialize_sa2_rurality.py`, and `materialize_sa2_deprivation.py`. |
| National route matrix | Follow [the routing runbook](national-routing.md) with the frozen PBF and pinned OSRM container. `materialize_route_costs.py` uses official aggregate origins and the public service census; no straight-line or public demo-server substitution is valid. |

The NZDep workbook's required SHA256 is
`9a7392a72f6412399ce44fc4d7ae84fd816514f31e4eb03327d298407d1b0f2a`.
The pinned `new-zealand-260723.osm.pbf` is 400,231,615 bytes with SHA256
`2356424989e598f8eadb40cff52e9ec98da4440fdc5132f01954c24c85da4a5b`.
Source receipts under `data/public/receipts/input-freeze/` record rights, attribution, source
versions, and the available canonical Arrow table fingerprints. Decision records DEC-016 through
DEC-023 preserve the approved local-use and modelling boundaries.

The historical population run `30068260658` and routing run `30240382950` no longer return
downloadable Actions artifacts. The routing workflow retained its artifact for 14 days; Actions
retention is not a durable input backup. The public release deliberately excludes these inputs.
At the recovery check, the pinned PBF URL returned HTTP 404 and the population API returned
HTTP 401 without a subscription key. The unchanged NZDep workbook was retrievable and matched
its recorded digest. These observations identify recovery dependencies, not permission to use
new credentials, a different network vintage, substitute data, or new rights.

When replay changes a file's byte hash, preserve the candidate outside `data/derived/` for
separate source and scientific reconciliation. Writer-version changes may alter Parquet bytes
even when a canonical table fingerprint matches. The restore command intentionally requires the
recorded byte identity and does not approve a new freeze. Retain a verified copy in an approved
owner-controlled local backup so future clean checkouts do not depend on expired CI artifacts.

## Recovery observation on 19 December 2026

The owner reported that no local copy is available. Recovery checks covered the
available Git commit trees, relevant retained Actions and release archive contents,
current Actions cache metadata, the connected Hugging Face repositories and
recorded Space revisions, and saved-file metadata. No copy matching the required
frozen inputs was recovered. This is a bounded observation of accessible storage,
not a claim that no copy could exist elsewhere.

The existing scientific workstream
[#116](https://github.com/edithatogo/closer-to-whom/issues/116) retains this
reproducibility dependency. Software tests, repository-control verification and a
coverage upload cannot establish that the national scientific reports can be
regenerated. A new source vintage would need explicit source and scientific
reconciliation; the restore command does not silently create a replacement freeze.

## Verify the source before reconstruction

Both the frozen routing and frozen national-analysis workflows verify the newly downloaded
population CSV and its Parquet derivative before using either for origins, demand, or strata:

```bash
uv run python scripts/check_frozen_source.py population \
  --csv artifacts/source/population.csv \
  --parquet data/derived/stats-nz-population.parquet
```

The expected identities come from `latest_sa2_capture` in the committed population receipt.
The older top-level capture is a different historical acquisition and is not the SA2 baseline.
A missing file, incomplete receipt, or different byte hash stops the workflow. Matching row
counts, geography codes, or column names cannot override a mismatch. The command prints an
identity receipt on success and does not write inputs or update source records.

The routing workflow also checks the PBF SHA256 against the committed network freeze before
building its graph. Size and MD5 remain secondary cross-checks:

```bash
uv run python scripts/check_frozen_source.py pbf --input data/raw/osrm/new-zealand-260723.osm.pbf
```

The successful 19 December population capture is a separate candidate. Its 2,313-area shape
matches the old quality report, but its CSV and Parquet digests differ and the same recorded
49-area fallback subtotal is 3,210 rather than 3,220. It must therefore fail these frozen-source
checks. This comparison concerns the specified subset, not a national population change.

A complete new national replay also needs the population-weighted routing sensitivity,
facility registry, and cost-parameter receipt. The four-file `make check` prerequisite alone
does not establish that the five CTW-050 reports were regenerated. Historical CTW-050 and
later distributional reports record different route captures; their identities remain distinct.

## Evaluate a separate source candidate

The manual `scientific-input-candidate.yml` workflow requires `confirm=CANDIDATE` on exact
`main` in a public repository. It uses a standard free Ubuntu runner with a 120-minute bound.
It does not publish, modify the source freeze, or write into the historical input/report paths.

The fixed population producer is run `50475590635`, artifact `17305027120`, source commit
`c935f57bdc551f33d46cf77dbd0e32911e25d15d`. The complete ZIP digest and all seven member
digests must match before extraction. The workflow uses only the existing repository token
with Actions read permission; no Stats NZ credential or new credential is required.

The separate road source is `new-zealand-261218.osm.pbf`, 407,662,662 bytes, with SHA256
`7f44329359c4ed4154184efba5b0669b49a087f59277b97a68d0a4679f8d1aad` and provider MD5
`80a40be5e85c34484424ace254d48260`. The helper checks these pins before graph construction.
The original OSRM image and native materializers remain in use.

Candidate outputs are confined to `artifacts/scientific-input-candidate/`. The final receipt
requires both complete, unique, finite baseline and spatial origin-destination matrices,
the declared engine/version, and no approximate routes. It binds all retained files and verifies
that tracked freezes, reports, assumptions, and source records did not change. Geographic query
provenance excludes access tokens; response bytes containing a token are refused.

The uploaded artifact retains source captures, intermediate inputs, both matrices, notices
and provenance. The large PBF and generated graph remain in runner temporary storage and are
excluded. Actions retention is 14 days; retain required source and candidate bytes in approved
owner-controlled storage before expiry. The pinned population artifact itself expires on
2 January 2027. A retained copy can still be checked locally against its original receipt;
a future workflow needs a separately recorded, permitted retrieval location.

After stopping OSRM to release graph memory, the workflow regenerates the complete demand
and strata pipeline in a temporary detached worktree. It produces all five main reports,
the treatment-delivery scenario register and the four scientific extensions from the same
candidate input set. The native scientific validator runs after generation, followed by
independent verification of core and extension source hashes. Numeric comparisons also record
added or removed rows, categorical choices and null/type changes; missing historical data
is never inferred.

The scientific artifact retains source captures, derived inputs, all generated reports and
candidate sidecars. Exact rurality geometry is retained for source replay. The raw NZDep
workbook remains in the temporary worktree and is excluded from the artifact. Each completed
input stage is recorded; failure preserves partial inputs and newly generated reports without
mislabeling untouched historical reports as regenerated results. Native report wording is
preserved alongside explicit candidate provenance and qualification notices.

This candidate evaluation does not run or pass the original frozen-input `make check` path.
No replacement freeze is approved by the workflow, and issue #116 remains open until its
recorded acceptance is resolved.
