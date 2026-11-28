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
- **What catches it:** when a question mentions a delay, also pull in the clauses that set time limits. `pipeline/src/rtq/signals.py` already detects durations in clause text.

### 3. `rtq-C-008`: gets the tax law wrong (the judge passed it)

- **What's wrong:** A marketplace asks which TDS section to build its payout engine on. The answer says Section 393 of the Income Tax Act, 2025 covers only Razorpay's fees. In fact, 393(1) replaced 194O as the e-commerce TDS rule in April 2026, so it's exactly the section they need.
- **Where:** generate step (`pipeline/src/rtq/generate.py`).
- **Why:** The Terms cite Section 393 only in the clause on fees (Part A, 3.5). The writer turned "the Terms use it for fees" into "the law only covers fees," and nothing checks claims about outside law.
- **What catches it:** a judge flag for any claim about what a law outside the Terms says.

### Root causes and fixes

**1. Clauses are found by matching words, not by what the situation triggers (#1, #2).** A hack triggers a breach deadline, and a late catch triggers a claim deadline. Neither question used those words, so neither the writer nor the judge pulled the clause.
**Fix:** tag every clause that sets a deadline or a precondition. Add those clauses whenever the question's facts match, such as a breach, a delay or a dispute. This is the highest-yield change: it fixes two of the three, for both the writer and the judge.

**2. The judge has the writer's blind spots.** It reads the writer's clauses plus a similar word search, so it checks what an answer says, not what it leaves out. That's how it passed 5 of the 10 confirmed defects.
**Fix:** give the judge its own search over the full Terms. Then test it with a new corruption that deletes the deciding clause from a correct answer. All ten current corruption types change what an answer says. None tests an answer that simply leaves out the deciding clause.

**3. Nothing checks claims about law outside the Terms (#3).** The judge treats the Terms as the whole truth, so it can't see a wrong statement about the Income Tax Act.
**Fix:** have the writer phrase these as "the Terms cite X for Y," never "X only covers Y." Add a judge flag for any claim about outside law.
