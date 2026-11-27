## The three worst examples (v1.1)

**How they were picked.** Candidates: every v1.1 example the judge failed (8), every blind disagreement (5) and every
example with a gap claim the silence auditor marked addressed (2), 13 in all. Each was read against the clause text
(analysis/confirmed_defects.json records the 3 confirmed and the 7 reviewed but not confirmed), then ranked by the
cost of acting on the answer as written. The v1 worst three (`rtq-A-018`, `rtq-A-009`, `rtq-B-002`) are in
out/v1/worst3.md; all three slots were regenerated and none of those defects survives.

**1. `rtq-B-001` (B, brief seed).** Wrong: the resolved answer says that, without a bank report, Razorpay can
suspend settlements "only on" a Part A, 16.1 ground, ignoring reserves (Part B, Part I, 9) and Facility Provider
holds (6.11). Stage: generate. Cause: exclusivity claims are never audited. Catch: route "only"/"no other" claims
through the silence audit.

**2. `rtq-B-018` (B, planned).** Wrong: the fiat branch tells a cross-border remittance app the complaint is
"just a support ticket", missing Part A, 17(xlv) (unlicensed money-transfer businesses), which applies whatever the
rail. Stage: generate. Cause: the branch rule checks that branches differ, not that each holds up. Catch: a
per-branch overclaim check in the gate.

**3. `rtq-B-002` (B, brief seed).** Wrong: label. With no chargeback, the answer is that Part B, Part I, 4.2
defers to RBI notifications the Terms don't reproduce: a C branch. The gate, the blind judge and the generator
all said C. Stage: plan. Cause: the brief's labels are fixed, and the gate's objection ships as a note. Catch: let
the gate relabel seeds.

| | rubric judge | blind call | first raised by |
|---|---|---|---|
| `rtq-B-001` | failed (overall 3, `overclaim`) | B | the rubric judge; the gate's blind call (A) |
| `rtq-B-018` | failed (overall 3, `overclaim`) | C | the rubric judge |
| `rtq-B-002` | failed (overall 3) | C | the gate's blind call; the blind judge |

**What the three say about the pipeline.** All three are B. The v1 failure (a clarifying fact that doesn't change
the answer) is mostly gone; v1.1's B failure is a branch that says more than the Terms do. All four `overclaim`
flags on the shipped data are B branches (`rtq-B-001`, `-008`, `-012`, `-018`), and clause-text review confirms two
of them. The gate can't see these, because it checks the label and the gap claims, not the branches. Two of the
three are brief seeds that the gate failed and the seed policy shipped anyway; that policy is the cheapest thing
to change.

**Also reviewed, not confirmed.** `rtq-B-012` and `rtq-B-008` fail the judge on branch overclaims that don't hold
up against the text: 1.3(h)(xi) covers loss "caused to Razorpay PA", which damage to a device the merchant owns is
not, and 2.14(c) does bar third parties from using the merchant's account. `rtq-A-018` and `rtq-A-021` fail on
completeness (an omitted A.7.1 exclusion, a dropped qualifier) with the core answer right.
