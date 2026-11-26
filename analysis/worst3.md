## The three worst examples

**How they were picked.** Ranked by judge pass/fail, then the severity of the judge's most serious issue, then
the composite score (the order in section 9), with at most one per root cause. Each was confirmed against the
clause text. The deterministic part of each fix exists as code and was run on all 60 shipped examples (section 10).

**1. `rtq-B-002` (B, assignment seed).** Wrong: it says the RBI route in Part B, Part I, Clause 4.2 applies only
without a chargeback, yet 4.2 covers every settled fraud and 4.3 is "subject to clause 4.2". Stage: plan.py.
Cause: the hand-written seed hint encoded that split, and no validator reads cross-references. Catch:
`branch_xref_consistency`.
<br>_Judge: overall 2/5, major; failed claims_supported, preserves_scope, branches_differ_and_cited._

**2. `rtq-A-002` (A, assignment seed).** Wrong: labelled a clear answer, but Clause 3.5 covers only
late-authorized payments (unstated in the question), and the refund is only a "may". Stage: generate.py.
Cause: the seed fixed-label policy overrode the generator's refusal of A. Catch: `dissent_gate` keeps a dissented
label only if the blind judge agrees (it said C).
<br>_Judge: overall 2/5, major; failed claims_supported, answer_in_first_sentence; also missed Part B, Part I, Clause 1.7 (debited but failed payments)._

**3. `rtq-B-019` (B, planned).** Wrong: its clarifying question (a signed offline agreement?) fits any
question, and Part A, Clauses 7.1 and 7.2 answer this one: no lost profits, liability capped at one month's
fees. Stage: plan.py, context.py. Cause: B planned on an outright answer; related clauses offered A.16.2. Catch: gate
shipping on the judge's `branches_differ_and_cited`, which failed here.
<br>_Judge: overall 2/5, major; flag vague_clarification; failed names_decisive_fact, branches_differ_and_cited. `generic_fact` (section 10) is a cheap deterministic pre-filter for the same defect._

**What the three share.** Two came from human design inputs (a seed hint and a fixed-label policy), not from the
model. The deterministic validators missed all three, because they check form (citations exist, quotes match,
numbers are grounded) and not legal logic. The LLM judge caught them. The v1.1 checks in section 10 were written from these examples, so their
hits here are regression tests, not evidence that they generalise.

**The most common failure, just outside the worst three: false silence.** The full-document audit marked 12
"the Terms don't say" claims in 8 examples as addressed elsewhere. A manual check confirmed a real false gap in 4
of those examples and a partial one in 2. For example, `rtq-B-012` says device charges can't come out of payouts, but Part B, Part IA, Clause
1.4(a) deducts all Fees, Device rentals included, from settlements. Two were flagged wrongly: each already
discusses the clause the auditor cites (analysis/silence_review.json). Root cause:
context.py builds a local window, and a gap claim was only ever checked against that window. The v2 fix is to run
the silence audit at generation time and send what it flags for review.

**B is the weakest category.** Judge pass is 11/20 and blind agreement 9/20, against 19/20 and 16/20 for A and
15/20 and 20/20 for C. Its main failure is a "decisive fact" that doesn't change the answer (`rtq-B-001`, `-006`,
`-019`). The v1 generation prompt and validators did not test for this.
