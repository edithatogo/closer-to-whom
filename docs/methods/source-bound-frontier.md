# Frontier from retained aggregate inputs

CTW-080d extends the existing proxy frontier with an independently checkable comparison
over the declared candidate networks. Acceptance requires all four objectives below to
come from the same keyed demand and route inputs, with their actual source hashes.

| Dimension | Objective, minimised | Interpretation |
| --- | --- | --- |
| Access | Expected-course-weighted mean one-way minutes | Potential geographic access under the recorded route model. |
| Equity | Largest weighted mean among the five known NZDep quintiles | An ecological distributional objective; unknown deprivation remains separately reported. |
| Resources | Round-trip vehicle resource scenario, NZD | Twice the selected one-way kilometres times expected-course weights and frozen K01; one modelled round trip per expected course, not total treatment cost or patient expenditure. |
| Resilience | Largest increase in weighted mean after removing one selected site | Hypothetical rerouting on the same route matrix; no outage probability, capacity response or operational guarantee. |

Candidate networks comprise the exact/coverage selections, retained robust selections,
and existing greedy configurations. Identical site sets are evaluated once and retain
all their generating labels. Nearest-time assignments break ties by sorted facility ID.
The result is non-dominated within this evaluated set; it is not a claim to enumerate the
global multiobjective frontier across every possible network.

One-site networks have no remaining destination after their only site is removed. Their
resilience value is null and they are explicitly excluded from the four-objective
comparison, with the reason retained. Unknown deprivation contributes to access, resource
and resilience calculations, but is excluded from the quintile maximum and reported with
its actual weight. All five quintiles must have positive recorded weight. No missing
component becomes zero. Clinical capability and observed capacity remain unknown.

The resource dimension is explicitly incomplete: facility, staffing, patient and whānau
time, and other transport resource costs are unestimated. A network that dominates on
the four available objectives cannot therefore be called a least-cost service design.
In particular, an all-site network may dominate when only vehicle resources are valued;
the output must retain that result and the absent infrastructure costs, without inventing
costs to create a trade-off. Reimbursement is a transfer and is not an extra resource cost.

## Verification contract

- Reject duplicate demand IDs, duplicate route pairs, missing or foreign origins,
  incomplete route grids, invalid weights and non-finite/negative route values before
  reshaping or solving.
- Reconstruct hand-calculable access, quintile, distance and site-removal results from
  keyed synthetic inputs; verify tied-route assignment and unknown-group accounting.
- Verify the retained and dominated sets independently by pairwise comparison, including
  equal vectors, duplicated site sets, and a single-site exclusion.
- Bind the demand, routes, cost parameters and greedy report. Reject a greedy report
  whose own core receipt identifies different inputs.
- Reject a malformed new frontier in the national scientific validator, while retaining
  the exact historical report as historical evidence.
- Evaluate the new output privately using the retained candidate, preserve the earlier
  candidate and all historical reports, and retain the complete verification receipt.

The existing travel-dispersion/site-count/uniform-stress proxy frontier remains labelled
separately for compatibility. It cannot satisfy this source-bound four-dimension contract.
