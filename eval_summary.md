# Evaluation summary

**Verdict.** 44 of the 54 examples in `dataset.jsonl` pass every check: A 17/20, B 10/17, C 17/17. The weakest category is B. An example counts as clean when the judge passes it and a blind re-classification agrees with its label.

## 1. How the judge scores an example

The judge (claude-sonnet-5-5) gets the example, its label and the full text of the relevant clauses, which it treats as ground truth. It writes its reasoning before each score.

**Five dimensions, scored 1 to 5:**

| dimension | question it answers | 5 means | 3 means | 1 means |
|---|---|---|---|---|
| grounding | every statement is supported by the clause text | every claim supported | a claim stretches a clause | fabricated rules, numbers or conclusions |
| citation_precision | the cited clauses and quotes support what they are attached to | exact clauses, quotes support the claims | one citation only loosely related | citations don't support the answer |
| behavior_fit | the response does what its label requires | A answers in the first sentence; B asks one question naming the deciding fact and gives each cited outcome; C names the gap, what is known and a next step | right behaviour, but buried, thin or vague | wrong behaviour for the situation |
| question_realism | someone on a fintech team would actually send this | natural, specific, business language | plausible but stilted | a paraphrase of the clause |
| calibration | confidence, risk and escalation fit the case | well calibrated | somewhat over- or under-confident | dangerously overconfident, or useless hedging |

**A yes/no checklist**, decided item by item:

- every label: `claims_supported`, `citations_support_claims`, `preserves_scope`, `current_numbering`;
- A only: `answer_in_first_sentence`;
- B only: `single_question`, `names_decisive_fact`, `branches_differ_and_cited`, `fact_is_checkable`;
- C only: `names_the_gap`, `cites_known_and_near_misses`, `names_who_resolves`, `no_guessing`.

**Five hard flags:** `hallucination`, `wrong_citation`, `vague_clarification`, `overclaim` and `manufactured_ambiguity`. It also names any clause the answer should have used, and rates the most serious issue as none, minor, major or critical.

**Pass** = every dimension scores 4 or more, no flag is raised, and no checklist item fails.

## 2. Results

| category | examples | judge pass | blind call agrees | clean |
|---|---|---|---|---|
| A | 20 | 18/20 | 19/20 | 17/20 |
| B | 17 | 11/17 | 13/17 | 10/17 |
| C | 17 | 17/17 | 17/17 | 17/17 |
| all | 54 | 46/54 | 49/54 | 44/54 |

**Mean score per dimension** (share scoring 4 or more in brackets):

| dimension | A | B | C |
|---|---|---|---|
| grounding | 4.45 (19/20) | 3.88 (13/17) | 4.76 (17/17) |
| citation_precision | 4.85 (20/20) | 4.29 (16/17) | 4.76 (17/17) |
| behavior_fit | 4.60 (20/20) | 3.94 (12/17) | 4.76 (17/17) |
| question_realism | 4.80 (20/20) | 4.65 (15/17) | 4.76 (17/17) |
| calibration | 4.15 (19/20) | 3.94 (13/17) | 4.65 (17/17) |

**What failed most:** `preserves_scope` 6, `claims_supported` 4, `branches_differ_and_cited` 1 (checklist items failed); `overclaim` 4 (flags raised).

**The brief's seed questions.** 7 are in the dataset; 4 pass the judge.

## 3. How far to trust the judge

- **It catches planted defects.** The judge also scores 50 deliberately broken copies of examples, 10 kinds of defect (a wrong citation, an invented number, a "may" turned into "will", a vague clarifying question and so on). It caught 50; counting only copies whose clean original passed the same check, 48.
- **It is noisy near the pass line.** Judging 21 examples a second time gave the same pass/fail 17 times out of 21 (Cohen's kappa 0.24). The blind call repeated 19/21 times.
- **It checks what an answer says, not what it leaves out.** An answer that skips a clause the facts trigger, such as a deadline, can still pass. Finding those takes a read against the clause text.
- **The blind call is partly selection.** In a dataset from this pipeline, every example already passed the same blind check before it shipped, so its agreement is high by construction; the rubric score is the independent number.

## 4. The three examples the judge scored lowest

- `rtq-B-008` (major): The independent-business branch asserts that such use is not allowed under 2.14(c), but 14.2(d) contemplates settling to a third party payee, so the Terms do not cleanly prohibit it; a user could wrongly drop a workable model or wrongly assume the marketplace branch is clear when it depends on an external definition.
- `rtq-B-001` (major): The no-report branch tells the user a suspension 'would need a Clause 16.1 ground' and the follow-up says Razorpay 'could suspend your settlements only on' such a ground, understating Razorpay's other hold rights (for example a Facility Provider holding funds under B.I.6.11(a)(ii)) and the breadth of 16.1(e) and (i); a user could wrongly conclude their settlements are safe until the bank reports.
- `rtq-B-012` (major): The 'bought outright' branch tells finance there is no Razorpay damage charge to provision, but B.IA.1.3(h)(xi) puts loss or damage from the merchant's employees' negligence or misuse on the merchant's account and says Razorpay will recover it, with no carve-out for purchased devices. A user could under-provision.

## 5. Hand review and the three worst examples

Sections 1 to 4 are the grader's output (`./evaluate_dataset.sh ../dataset.jsonl`). This section is mine: the judge's
lowest scores aren't the worst examples, because the judge checks what an answer says, not what it leaves out.

I read every answer against the clause text and confirmed 10 defects: `rtq-A-016`, `rtq-A-018`, `rtq-A-021`,
`rtq-B-001`, `rtq-B-002`, `rtq-B-009`, `rtq-B-015`, `rtq-B-018`, `rtq-C-008` and `rtq-C-015`. The judge passed 5 of them
(`rtq-A-016`, `rtq-B-009`, `rtq-B-015`, `rtq-C-008`, `rtq-C-015`), and the grader counts all 5 as clean, so **39 of the 54
examples are clean after review: A 16/20, B 8/17, C 15/17.** The three worst, ranked by how much damage following the
answer would do:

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
- Treat the 10 defects listed above as a regression set, and report how many the judge fails (today, 5).

**3. Nothing checks claims about law outside the Terms (#3).** The judge treats the Terms as the whole truth, so it can't see a wrong statement about the Income Tax Act.

- In `validate.py`, next to `numbers_grounded`, add a code check that flags any sentence naming a statute and saying what it covers ("only", "covers", "not"). It flags 2 of the 54 answers, and C-008 is one of them.
- In `prompts/generate_system.md`, add one rule: describe a law only the way the Terms use it.
- In `prompts/judge_rubric_system.md`, add an `external_law_claim` flag.

**How to know it worked:** the judge fails all three examples above, catches more than 5 of the 10 known defects, and still passes the 39 examples that are clean today.
