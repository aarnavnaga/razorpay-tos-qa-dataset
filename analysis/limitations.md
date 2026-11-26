## Limitations and what v2 changes

- **B is the weak category, and the evaluation says so.** Judge pass is 11/20 for B against 19/20 for A and
  15/20 for C. The blind judge agreed with 9/20 B labels: it read 5 as directly answerable and 6 as genuinely
  open. The main defect is a clarifying fact that doesn't change the answer. Three of the seven assignment seeds
  (A2, B2, the CTO's third question) also get a different blind call than their shipped label.
- **"The Terms don't say" was only checked locally at generation time.** The full-document silence audit marked
  12 gap claims in 8 examples as addressed elsewhere. On manual review, 4 of those examples contain a real false
  gap, 2 a partial one, and 2 were flagged wrongly (analysis/silence_review.json). The audit ran after the dataset was frozen; v2
  runs it before an example ships.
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
  caught one likely carry-over: `C-06` cited B.I.2.4, which was not in its context but was in the context of
  `B-12` in the same shard. One judge worker answered the wrong claim IDs; a claim-ID check caught it, the
  response is kept in out/quarantine/, and the batch was re-run. `--backend anthropic` re-runs everything as
  independent calls.
- **One judge family.** Generator (Claude Opus 5.5) and judge (Claude Sonnet 5.5) are different models from the
  same vendor, so shared blind spots are possible. The corruption test bounds misses on known defects, not
  shared misreadings of the Terms. A cross-vendor judge (`--backend openai`) is wired in but was not run.
- **No human labels.** Judge quality is measured against injected defects, against itself (stability) and
  against defects two review agents pre-registered before the run. `analysis/human_audit.csv` holds 15 seeded
  examples; fill `human_pass` and `python -m rtq report` adds judge-vs-human agreement.
- **Single document.** The Terms defer to RBI and NPCI circulars and to tax statutes whose text isn't in the
  corpus, so those questions are C by construction.
- **B is single-turn.** A B example ends at the clarifying question plus conditional answers, without the
  user's reply and the resolved answer.

**v2, in priority order:** (1) enforce the v1.1 checks and run the silence audit at generation time, routing
what they flag to regeneration or review; (2) for B, require that the answer changes between branches, and
reject generic facts (does a separate agreement exist?); (3) a held-out slice for validator changes, and
length-matched, varied responses across categories; (4) multi-turn B examples; (5) the referenced RBI and
NPCI circulars as a second corpus; (6) a cross-vendor judge calibrated on 30 lawyer-labelled examples.
