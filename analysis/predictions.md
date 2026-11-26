## Pre-registered predictions (committed before the judge run)

Two independent review agents (one adversarial, one advisory) read all 60 examples against the clause text
**before** any judge output existed. Their findings are recorded here, unedited in substance, so the
evaluation can be scored against them: does the LLM judge find what a careful reviewer found?

**Root cause both reviewers identified:** a C example's claim that "the Terms don't say X" was checked only
against the clauses retrieved for that slot (`context.py`), never against the whole document. Nothing in
the v1 validators verifies that a claimed gap is real.

| id | predicted defect | evidence (clause text the example misses or contradicts) |
|---|---|---|
| rtq-B-012 | wrong answer: "the Terms don't say device charges come out of payouts" | Part B, Part IA 1.4(a) ("All Fees will be deducted from the monies required to be settled") and 1.4(c)(iii) (set-off from settlement); not in its context |
| rtq-C-005 | C, though the index answers half of it ("who carries liability for seller conduct") | Part A 2.14(e), 16.1(b) (facilitating prohibited products); the only C with no near misses |
| rtq-C-018 | false silence on consequences of breaching 14.2(c) and on using Razorpay's name/logo | Part A 8.1 (indemnity for breach), 16.1(a) (suspension for breach), 1.1 (no use of marks without consent), 2.19 |
| rtq-B-020 | the decisive fact doesn't decide the answer; the clarifying question is a five-item checklist | Part A 16.1(e), (h), (i) allow immediate suspension whatever the sanctions answer |
| rtq-C-010 | false silence on a bank-flagged e-mandate debit | Part B, Part II 11 (withhold settlements when the Destination Bank suspects fraud), 8 |
| rtq-A-002 | the client's A seed, answered conditionally (B-shaped); label forced by the fixed-label policy | Part B, Part I 3.5 covers only "late authorized but not captured"; generator dissent recorded in notes |
| rtq-B-017 | unsupported framing ("turns on your onboarding, not your code"); ignores Razorpay's transmission-only role | Part B, Part II 5 |
| rtq-A-018 | high-confidence A on whether the liability cap limits a claim for the merchant's own settlement money (a legal question) | Part B, Part I 1.2, 9.1 ("settlement proceeds belonging to the Merchant") |
| rtq-B-019 | generic missing fact ("do you have an offline agreement?") that could be asked about anything | Part A 7.1/7.2 answer it under the standard Terms |
| rtq-C-017 | near-miss padding (irrelevant clauses listed as near misses) | e.g. the EMI 7-working-day window |

Runners-up: rtq-C-020 (Part A 8.1 partly answers "who pays for forensics"), rtq-A-009 (applies 4.4 to
payments not yet reported by a Facility Provider), rtq-A-015, rtq-B-001, rtq-B-010.

**Dataset-level predictions:**
- Labels are readable from surface features: response length (A 88-149 words, B 164-218, C 197-222 with no
  A overlapping B or C), confidence (every A "high"), escalation (every C true).
- Templated phrasing: 16/20 B open with "This turns on / It depends / Whether"; 15/20 C open with
  "The Terms don't"; 18/20 C end by recommending a written answer from Razorpay; question tics
  ("quick one" x9, "between calls/meetings" x7).
- Near-duplicates the dedup threshold missed: B-009/B-014 (Fixed vs Rolling reserve), A-016/A-020,
  B-006/B-019 (offline agreement fact).
- Coverage: Part A and Part B, Part I hold 49/60 primary anchors; Parts VI and VII have none.

**Decision recorded with these predictions:** the dataset is frozen as generated. No example is edited by
hand; the evaluation is expected to surface these defects, and fixes go into the pipeline (see the worst-3
analysis and limitations), not into the data.
