# Clinical safety and pathway governance

This is a service-configuration model, not a medicine-administration protocol. Clinical feasibility is represented through explicit pathway constraints reviewed before publication.

## Hard constraints

- medicine, indication, formulation, and funding status are pathway specific;
- IV trastuzumab, standalone SC trastuzumab, and fixed-dose pertuzumab–trastuzumab are not interchangeable labels;
- initial or higher-risk administrations remain in an appropriately capable setting where required;
- SC home scenarios are healthcare-professional administered, not self-administration;
- resuscitation, observation, cold-chain, prescribing, pharmacy, documentation, and escalation requirements are retained;
- concurrent chemotherapy, cardiac monitoring, oncology review, investigations, and other non-localisable visits remain in the course burden;
- safety and regulatory feasibility are never weighted away through MCDA.

## Clinical review gate

Before publication, every pathway record requires:

1. source freeze date;
2. indication and funding status;
3. loading and maintenance schedule;
4. administration and observation resources;
5. initial and subsequent setting rules;
6. concomitant treatment and monitoring visits;
7. explicit community/home feasibility state;
8. clinical reviewer and date;
9. unresolved ambiguity log.

## Captured product constraints and course-resource limits

Treatment-register schema `1.1.0` materializes the existing
[`clinical-pathway-evidence.yaml`](https://github.com/edithatogo/closer-to-whom/blob/f405739c655025801f997d6e7d836eefb58d754b/data/public/clinical-pathway-evidence.yaml)
as a distinct `source_product_constraints` section. Scenario rows refer to those
constraints by pathway ID. This is a projection of the frozen product evidence,
not a new clinical review or a treatment-administration protocol.

The projection preserves the original schedule field names and values. In particular,
the IV subsequent-administration field retains its loading-dose-tolerated condition;
the SC administration range remains a range; and the PHESGO loading and maintenance
administration and observation fields remain separate. The model neither averages
those values nor sums them into complete visit or setting times. When the frozen
record does not contain an observation duration, the output labels it as not captured;
it does not insert zero minutes.

Each product retains its captured indication, route, funding context, source IDs, and
healthcare-professional and reaction-management constraints. The standalone SC funding
state remains unknown, including the qualification that a negative Schedule search is
not proof of non-funding. Outpatient permission is not promoted to evidence of home or
community capability. The dated source record supplies captured context, not a claim
about current funding eligibility or local service capability.

Full-course administration counts, full-course on-site minutes, setting-specific on-site
minutes, and patient/provider travel remain explicitly `not_estimated`, with null values.
The existing `resource_profiles` retain their separate `synthetic_clinical_fixture_only`
labels and demo pathway IDs. Product timings do not turn those synthetic course profiles
into national treatment-mix, staffing, resource-use, or travel estimates.

The generator fingerprints the clinical evidence, scenario catalogue, and assumptions.
It accepts only the existing clinical-evidence bytes; a changed capture requires a
separate reconciliation. Validation compares projected constraints with that frozen
record, checks scenario references and unknown states, and rejects numeric changes,
lost conditionality, unlabelled synthetic profiles, or inferred full-course requirements.
Compatibility recognition of the exact historical `1.0.0` register does not qualify it
against this new product-constraint projection contract.
