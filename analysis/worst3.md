## The three worst examples

**How they were picked.** Candidates: every example the judge failed, every example where the blind call
disagrees with the label, and every defect the reviewers pre-registered, plus their runners-up (27 in all). Each was read against the
clause text, then ranked by the cost of acting on the answer as written: a confident wrong answer beats a hedged
one, which beats a weak clarifying question. All ten confirmed defects are in `analysis/confirmed_defects.json`.

**1. `rtq-A-018` (A, planned).** Wrong: tells finance ₹40L of stuck collections is claimable only up to one
month's fees (Part A, 7.2), though Part B, Part I, 1.2 says Razorpay "shall settle" and 9.1 calls reserves the
merchant's money. Stage: context.py. Cause: neither clause was in the window. Catch: fail on blind disagreement
(it said C).

**2. `rtq-A-009` (A, planned).** Wrong: "No, Razorpay PA won't absorb any of it", though Part B, Part VIII covers
fraud chargebacks on cards issued outside India, up to ₹20 lakh, for enrolled merchants: a B. Stage: context.py.
Cause: it pulled in Part VIII's liability clause, not its coverage clauses. Catch: blind disagreement (it said B).

**3. `rtq-B-002` (B, assignment seed).** Wrong: it says the RBI route in Part B, Part I, Clause 4.2 applies only
without a chargeback, yet 4.2 covers every settled fraud and 4.3 is "subject to clause 4.2". Stage: plan.py.
Cause: the hand-written seed hint encoded that split, and no validator reads cross-references. Catch:
`branch_xref_consistency`.

| | rubric judge | blind call | first raised by |
|---|---|---|---|
| `rtq-A-018` | **passed** (overall 4, minor issue) | C | the pre-registered reviewers |
| `rtq-A-009` | **passed** (overall 4, minor issue) | B | the blind judge; a reviewer runner-up |
| `rtq-B-002` | failed (overall 2, major issue) | C | the rubric judge |

**What the three say about the pipeline.** Two are confident A answers that the rubric judge passed, and in both
the answer-changing clause sat in another Part, outside the clause window that `context.py` built. The blind pass
caught both, so the rubric change is to make a blind disagreement a review gate instead of a statistic: it fires
on 15 of 60 examples, 8 of them judge-passed (section 10). The code change is to pull a Part's scope and coverage
clauses into the window whenever any of its clauses is there. The third came from my own seed hint, which no
validator could have caught because none reads cross-references; `branch_xref_consistency` now does. These checks
were written after reading these examples, so their hits here are regression tests, not evidence that they
generalise.

**Also bad, ranked just below.** `rtq-A-002` is labelled A by the fixed-label policy for the brief's seeds,
overriding a generator that had refused the label (it said the case fits neither a clean A nor a clean B; the blind judge said C); the
answer itself states the limits correctly, so it misleads less. `rtq-B-019` asks a clarifying question (is there a
signed offline agreement?) that fits any question when Part A 7.1 and 7.2 already answer it; `generic_fact` is a
cheap filter for that pattern, and the judge's `branches_differ_and_cited` check caught it.

**The most common failure: false silence.** The full-document audit marked 13 "the Terms don't say" claims in 9
examples as addressed elsewhere. Read against the clause text, 4 of those examples have a real false gap and 2 a
partial one; 3 were wrong flags, each in an example that already discusses the clause the auditor cites
(analysis/silence_review.json). For example, `rtq-B-012` says device charges can't come out of payouts, but Part
B, Part IA, Clause 1.4(a) deducts all Fees, Device rentals included, from settlements. Same root cause as #1 and
#2: a gap claim was only ever checked against the local window. The v2 fix is to run the silence audit at
generation time.

**B is the weakest category.** Judge pass is 11/20 and blind agreement 9/20, against 19/20 and 16/20 for A and
15/20 and 20/20 for C. Its main failure is a clarifying fact that doesn't change the answer (`rtq-B-001`, `-006`,
`-019`). The judge is also lenient here: it passed `rtq-B-015` while writing that the central answer "does not
depend on the clarifying fact".
