## The three worst examples (v1.1)

**1. `rtq-A-016` (A; judge passed).** Wrong: a week-old credential-stuffing incident. It settles who reverses the
debit but never mentions Part A, 12.3: notify Razorpay within 24 hours of suspected unauthorised access. Stage:
context.py. Cause: 12.3 wasn't in the clause window, and the judge's search missed it. Catch: a
`names_triggered_deadlines` rubric item.

**2. `rtq-A-018` (A).** Wrong: it sizes a claim for a settlement-file error caught two days late using only 7.2's
proportional cut, but Part A, 3.4 bars reconciliation claims reported more than three days after settlement.
Stage: context.py. Cause: the same: 3.4 was outside the window. Catch: retrieve deadline clauses matching the
question's facts (signals.py already tags durations).

**3. `rtq-C-008` (C; judge passed).** Wrong: it tells a team building a payout engine that Section 393 of the
Income Tax Act, 2025 covers only Razorpay's fees. In fact 393(1) replaced 194O for e-commerce TDS from April 2026.
Stage: generate. Cause: nothing checks claims about law outside the corpus. Catch: an `external_law_claim` judge
flag.

| | rubric judge | blind call | first raised by |
|---|---|---|---|
| `rtq-A-016` | **passed** (overall 4) | A | adversarial clause-text review |
| `rtq-A-018` | failed (overall 3), for a lesser omission (A.7.1) | A | adversarial clause-text review |
| `rtq-C-008` | **passed** (overall 4) | C | adversarial clause-text review, confirmed by web search |

**What the three say about the pipeline.** None of the three was caught by any automated check. Two passed the
judge, and the third failed for a lesser reason. All three are omissions or claims the evaluation can't see. In
#1 and #2 the deciding clause is a time-bound duty triggered by the facts of the case, not by the topic of the
question. So it was missing from both the generator's window and the judge's whole-document search, which
retrieves on the question's words. #3 is a confident statement about a statute the corpus doesn't contain. The
cheapest fixes are a retrieval pass for duties with deadlines, and a judge flag for external-law claims.

**Also bad, ranked just below.** Branches that say more than the Terms do, all in B:

- `rtq-B-001`: settlements can be suspended "only on" a Part A 16.1 ground, ignoring reserves and Facility Provider holds.
- `rtq-B-018`: a fiat remittance corridor is "just a support ticket", missing Part A 17(xlv).
- `rtq-B-009`: chargebacks come off settlements only "if the Facility Providers charge" Razorpay; Part B, Part I 2.1 deducts on receipt.

`rtq-B-002` ships as B even though the pre-ship check read it as C.

**How they were picked.** Ten defects are confirmed against the clause text (analysis/confirmed_defects.json),
from two passes:

- I read every flagged example: 12, made up of judge failures, blind disagreements and addressed gap claims.
- An adversarial reviewer read 47 of 54 in full, and I checked each of its findings against the text.

The ten were ranked by the cost of acting on the answer as written. The judge passed 5 of the 10. The first run's worst
three are in out/v1/worst3.md; all three were regenerated, and none of those defects survives.
