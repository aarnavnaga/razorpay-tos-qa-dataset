## Limitations and what v2 changes

- **Answers were only checked against their own clause window.** Two confident A answers that the rubric judge
  passed are wrong because the deciding clause sat in another Part: `rtq-A-018` (a stuck ₹40L settlement treated
  as capped at one month's fees, missing Part B, Part I, 1.2 and 9.1) and `rtq-A-009` (no mention of Part B, Part
  VIII's fraud cover for foreign-issued cards). The blind pass caught both; the rubric pass did not. Of the 10
  defects confirmed against the clause text (analysis/confirmed_defects.json), the rubric judge passed 5.

- **B is the weak category, and the evaluation says so.** Judge pass is 11/20 for B against 19/20 for A and
  15/20 for C. The blind judge agreed with 9/20 B labels: it read 5 as directly answerable and 6 as genuinely
  open. The main defect is a clarifying fact that doesn't change the answer, and the judge is lenient about it:
  it passed `rtq-B-015` while writing that the central answer doesn't depend on the clarifying fact, and passed
  three B examples (`rtq-B-010`, `-013`, `-015`) that the blind judge read as A. Three of the seven assignment
  seeds (A2, B2, the CTO's third question) also get a different blind call than their shipped label.
- **"The Terms don't say" was only checked locally at generation time.** The full-document silence audit marked
  13 of 107 gap claims, in 9 examples, as addressed elsewhere. Read against the clause text, 4 of those examples
  contain a real false gap, 2 a partial one, and 3 were wrong flags (analysis/silence_review.json). The 78
  "partly" verdicts were not reviewed, and one of them hides a partial false gap (`rtq-C-020` misses Part A 8.1).
  The v1 gap pattern also missed claims phrased about "the clauses" or "Clause N"; the v1.1 pattern adds 8, audited
  in their own batch. The audit ran after the dataset was frozen; v2 runs it before an example ships.
- **The validators were calibrated on the data they now pass.** 17 of the 60 slots failed validators v1.0 for
  rule bugs, not content, and passed once the rules were fixed (analysis/validator_calibration.md). There was no
  held-out set. The judge passes that group at a lower rate (11/17) than the 39 first-pass examples (32/39). None
  of the 6 failures is the defect the tripped rule targets, but the group is weaker, and without a held-out
  set that can't be fully separated from fitting the rules to this data.
- **The label can partly be read off surface features.** Response length barely overlaps across categories
  (A 88-149 words, B 164-218, C 197-222), every C example escalates to a human, and 15 of 20 C responses open
  with "The Terms don't". A model trained on this set could learn those cues instead of the judgment.
- **Agent-fulfilled batch, not API calls.** No API key existed in the build environment. Temperature and seed
  were requested but not enforced, and requests in one shard (about 5) share a worker's context. The validator
  caught one likely carry-over: the slot that became `rtq-C-014` cited B.I.2.4, which was not in its context but
  was in the context of the slot that became `rtq-B-020`, in the same shard. It was repaired before shipping. One judge worker answered the wrong claim IDs; a claim-ID check caught it, the
  response is kept in out/quarantine/, and the batch was re-run. `--backend anthropic` re-runs everything as
  independent calls.
- **One judge family.** Generator (Claude Opus 5.5) and judge (Claude Sonnet 5.5) are different models from the
  same vendor, so shared blind spots are possible. The corruption test bounds misses on known defects, not
  shared misreadings of the Terms. A cross-vendor judge (`--backend openai`) is wired in but was not run.
- **No human labels.** Judge quality is measured against injected defects, against itself (stability) and
  against defects two review agents pre-registered before the run. The clause-text reviews in analysis/ were done
  by the building agent (Claude), so they are model judgments too. `analysis/human_audit.csv` holds 15 seeded
  examples; fill `human_pass` and `python -m rtq report` adds judge-vs-human agreement.
- **Single document.** The Terms defer to RBI and NPCI circulars and to tax statutes whose text isn't in the
  corpus, so those questions are C by construction.
- **B is single-turn.** A B example ends at the clarifying question plus conditional answers, without the
  user's reply and the resolved answer.

**v2, in priority order:** (1) treat a blind disagreement as a review gate, pull each Part's scope and coverage
clauses into the window when any of its clauses is there, and run the silence audit at generation time; (2) for B, require that the answer changes between branches, and
reject generic facts (does a separate agreement exist?); (3) a held-out slice for validator changes, and
length-matched, varied responses across categories; (4) multi-turn B examples; (5) the referenced RBI and
NPCI circulars as a second corpus; (6) a cross-vendor judge calibrated on 30 lawyer-labelled examples.
