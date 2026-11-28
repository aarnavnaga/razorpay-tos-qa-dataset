# The three worst examples

These three come from the 10 defects I found by checking answers against the clause text (`pipeline/analysis/confirmed_defects.json`). They're ranked by how much damage following the answer would do.

### 1. `rtq-A-016`: misses a 24-hour breach deadline (the judge passed it)

- **What's wrong:** A customer's account was hacked. The answer is right that the refund is the merchant's problem. It never says the merchant had 24 hours to report the breach to Razorpay (Part A, 12.3), and that deadline has probably passed.
- **Where:** context step (`pipeline/src/rtq/context.py`).
- **Why:** The writer only sees clauses that match the question's words, and the question asked about refunds.
- **What catches it:** a judge check: "Does the answer flag every deadline the facts trigger?"

### 2. `rtq-A-018`: misses a 3-day claim deadline (the judge failed it, but for a smaller issue)

- **What's wrong:** A settlement error was caught late. The answer explains how to size the claim. It misses that Razorpay isn't liable for discrepancies reported more than three days after settlement (Part A, 3.4), so the claim could be barred outright.
- **Where:** context step.
- **Why:** Same as #1. The question asked who was at fault, so the time-limit clause never came up.
- **What catches it:** always give the writer the deadline clauses that best match the question (step 1 below).

### 3. `rtq-C-008`: gets the tax law wrong (the judge passed it)

- **What's wrong:** A marketplace asks which TDS section to build its payout engine on. The answer says Section 393 of the Income Tax Act, 2025 covers only Razorpay's fees. In fact, 393(1) replaced 194O as the e-commerce TDS rule in April 2026, so it's exactly the section they need.
- **Where:** generate step (`pipeline/src/rtq/generate.py`).
- **Why:** The Terms cite Section 393 only in the clause on fees (Part A, 3.5). The writer turned "the Terms use it for fees" into "the law only covers fees," and nothing checks claims about outside law.
- **What catches it:** a judge flag for any claim about what a law outside the Terms says.

### Root causes and next steps

Fix the judge first (steps 2 and 3), so it can measure whether the generation fix (step 1) worked.

**1. Clauses are found by matching the question's words, not by what the situation triggers (#1, #2).** A hack triggers a breach deadline, and a late catch triggers a claim deadline. Neither question used those words, so the clause never reached the writer.

- In `signals.py`, tag clauses that set a reporting deadline: a duration plus a verb like "notify", "report" or "within". A rough version of this finds 12 clauses in the Terms.
- In `context.py`, always add the 5 deadline clauses that best match the question. I tested this on the two misses: it ranks A.12.3 third and A.3.4 fifth.

**2. The judge has the writer's blind spots.** It reads the writer's clauses plus a 4-result search over the whole Terms. That search ranks A.12.3 and A.3.4 below 40th, so the judge checks what an answer says, not what it leaves out. It passed 5 of the 10 confirmed defects.

- In `judge.py` (`_ctx_ids`), give the judge the same 5 deadline clauses. Add a `names_triggered_deadlines` item to the rubric checklist.
- Add an `omitted_deadline` corruption: delete the deadline sentence and its citation from a clean answer. The existing pairing check scores it, and no current corruption tests a missing clause.
- Treat the 10 confirmed defects as a regression set, and report how many the judge fails (today, 5).

**3. Nothing checks claims about law outside the Terms (#3).** The judge treats the Terms as the whole truth, so it can't see a wrong statement about the Income Tax Act.

- In `validate.py`, next to `numbers_grounded`, add a code check that flags any sentence naming a statute and saying what it covers ("only", "covers", "not"). It flags 2 of the 54 answers, and C-008 is one of them.
- In `prompts/generate_system.md`, add one rule: describe a law only the way the Terms use it.
- In `prompts/judge_rubric_system.md`, add an `external_law_claim` flag.

**How to know it worked:** the judge fails all three examples above, catches more than 5 of the 10 known defects, and still passes the 39 examples that are clean today.
