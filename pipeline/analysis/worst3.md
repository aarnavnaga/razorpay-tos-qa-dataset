# The three worst examples

Picked from the 10 defects found by reading examples against the clause text (`pipeline/analysis/confirmed_defects.json`),
ranked by the harm of acting on the answer as written.

**1. `rtq-A-016` (A; the judge passed it).** Wrong: a week-old credential-stuffing incident. The answer settles who
reverses the debit but never mentions Part A, 12.3: notify Razorpay within 24 hours of suspected unauthorised
access. Stage: context (`pipeline/src/rtq/context.py`). Cause: 12.3 wasn't in the clause window, and the judge's search
missed it too. Catch: a `names_triggered_deadlines` rubric item.

**2. `rtq-A-018` (A; the judge failed it, for a lesser reason).** Wrong: it sizes a claim for a settlement-file error
caught two days late using only 7.2's proportional cut, but Part A, 3.4 bars reconciliation claims reported more
than three days after settlement. Stage: context. Cause: 3.4 was outside the window. Catch: retrieve deadline
clauses that match the question's facts (`pipeline/src/rtq/signals.py` already tags durations).

**3. `rtq-C-008` (C; the judge passed it).** Wrong: it tells a team building a payout engine that Section 393 of the
Income Tax Act, 2025 covers only Razorpay's fees. In fact 393(1) replaced 194O for e-commerce TDS from April 2026.
Stage: generate (`pipeline/src/rtq/generate.py`). Cause: nothing checks claims about law outside the Terms. Catch: an
`external_law_claim` judge flag.

None of the three was caught automatically. In #1 and #2 the deciding clause is a deadline triggered by the facts of
the case, not by the words of the question, so neither the writer's clause window nor the judge's search found it.
