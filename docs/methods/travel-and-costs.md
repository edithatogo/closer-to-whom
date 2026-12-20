# Travel, time, and cost estimation

## Travel

For each routing point and eligible site, retain road-network distance and time by time-of-day scenario. Where public timetable data support it, calculate public transport door-to-door time including access walk, waiting, transfers, and ferry components. Route engine, graph date, traffic assumption, query time, and cache fingerprint are part of the result provenance.

The offline great-circle/circuity engine exists only for software tests and early prototyping.

## Course burden

Travel is accumulated over the clinically meaningful course, including administrations and any reviews, investigations, cardiac monitoring, or concurrent-treatment visits affected by the configuration.

## Cost perspectives

- patient out-of-pocket: marginal vehicle running costs, parking, tolls, fares, accommodation, less reimbursement;
- patient and whānau: direct cost plus patient and companion time;
- payer: travel assistance and commissioned transport;
- provider: staff, vehicle, mobile-service, cold-chain, supplies, observation, and failed visits;
- societal: resource costs and time, excluding transfers such as reimbursement.

All prices retain a price year and analysis-date validity check. Gross travel burden, reimbursement, and net out-of-pocket burden are shown separately.

### Distinct national ledgers and incomplete perspectives

Capacity/cost report schema `1.1.0` implements the distinct-ledger criterion in CTW-080c
and issue 119. It retains seven ledger identities:

| Ledger | Accounting treatment | Available evidence and result |
| --- | --- | --- |
| `patient_direct` | Financial expenditure | Vehicle expenditure, direct treatment fees, and accommodation expenditure remain unknown. The vehicle resource proxy is not substituted for observed out-of-pocket spending. |
| `patient_other_transport` | Financial expenditure | Public transport fares and parking remain unestimated. Reimbursement policy does not supply actual national fare or parking data. |
| `whanau_time` | Time resources | Travel and caregiving time costs remain unestimated. No companion behaviour or national time valuation is inferred. |
| `reimbursement` | Transfer from payer to recipient | Captured NTA mileage and accommodation rates/caps are reported as parameter evidence. National eligibility, uptake, reimbursable journeys, nights, and payment totals remain unknown. |
| `provider` | Resources | Provider travel vehicles and staff time remain unestimated; no service capability, staffing, or travel pattern is inferred. |
| `facility` | Resources | Facility overhead and treatment-drug resource costs remain unestimated; neither capacity nor a national treatment mix is assumed. |
| `patient_vehicle_resource` | Resource-cost scenario | The existing distance-times-K01 calculation is retained as a bounded scenario subtotal, separate from patient expenditure. |

The reimbursement evidence is the captured Health New Zealand NTA receipt
[`candidate.healthnz-nta-2024.json`](https://github.com/edithatogo/closer-to-whom/blob/f405739c655025801f997d6e7d836eefb58d754b/data/public/receipts/input-freeze/candidate.healthnz-nta-2024.json),
retrieved on 24 July 2026, with an effective date of 1 April 2024. The materializer checks
K02, K04, and K05 against that receipt, preserving its recorded NZD/km or NZD/night
units. The parameter values are 0.34 per kilometre, a 140 per-night accommodation cap,
and 35 per night for friends/whānau accommodation. These are captured policy metadata;
they do not establish current applicability, actual expenditure, or a national transfer
amount. The receipt hash and the cost-parameter and assumption fingerprints accompany
each new report. Source-rights records remain unchanged.

Both the materializer and current-report validator compare the projected parameter
records with the source-checked assumption records, including the values, bounds,
units, source IDs, and explanatory metadata. The captured IRD and NTA receipt bytes
must match their existing fingerprints. NTA receipt paths, dates, and claim boundaries
are compared with the capture itself: retaining the original input hashes while
altering a projected value or source label is rejected. Each vehicle subtotal must
also reconcile to its declared distance multiplied by captured K01. The validator's
optional `source_root` relocates these same records; it does not accept a different
source vintage.

Each alternative configuration has five perspectives: patient, whānau, payer, provider,
and societal resources. Every perspective remains **incomplete**, with `total_nzd: null`.
The societal-resource perspective exposes the available vehicle scenario as
`known_subtotal_nzd`; the other known subtotals are null because their represented
amounts are wholly unknown. A known zero is distinct from a missing value. Supplying a
partial subtotal does not turn omitted treatment, time, accommodation, fare, parking,
or provider components into zero-cost activities.

The existing vehicle calculation uses one return journey per expected course. It does
not multiply by a treatment visit schedule and does not estimate a full treatment
course. The new `journey_scope` field states this explicitly. Synthetic clinical
workload envelopes remain separate illustrative calculations and do not supply a
national treatment mix or visit multiplier for the travel-cost scenario.

### Transfers, overlap, and arithmetic qualification

Reimbursement is a positive payer outflow and a negative recipient transfer. It does
not add to societal resource use. Direct financial expenditure and the resources
underlying that expenditure are separate views; adding a fare, its underlying transport
resource cost, and its reimbursement would count overlapping quantities. Alternative
configurations are also separate counterfactuals, not additive cost categories.

The reusable `CostComponent` and `CostSummary` contracts preserve those distinctions.
`summarize_cost_components` rejects repeated component identities and non-finite
amounts. A resource-only summary excludes transfers and financial-expenditure views,
and a total remains null while any included component is unknown. Signed transfers
preserve a recipient credit even if it exceeds the represented expenditure. For a
synthetic example with expense 30 and assistance 50, the recipient balance is −20 and
the payer outflow is 50; their combined financial balance is 30. This qualifies
arithmetic only and makes no claim about NTA eligibility or actual payments.

The older `calculate_course_burden` interface retains its non-negative burden convention:
it floors recipient direct outlay at zero. Its patient/whānau output and payer output
therefore must not be added as a financial reconciliation when assistance exceeds the
represented expenses. Its societal output is a total of its explicitly supplied
cost subset, not a complete national economic total. The new national ledgers do not
use that legacy interface or its illustrative default inputs to fill evidence gaps.

The current validator requires schema `1.1.0` and all seven ledgers, all five incomplete
perspectives, explicit null totals, transfer classification, and the declared journey
scope. Compatibility with the committed `1.0.0` report is confined to its exact
content fingerprint. Recognition of that historical report does not meet the new
distinct-reimbursement criterion; changing a version label or removing required new
fields cannot trigger a permissive fallback.

Empirical completion still requires source-backed treatment and visit schedules;
mode-specific journeys, fares and parking; reimbursement eligibility and uptake;
accommodation use; patient and whānau time and expenditure; and provider/facility
resource quantities and unit costs. The report does not supply these quantities,
claim operational feasibility, or replace the historical scientific freeze.
