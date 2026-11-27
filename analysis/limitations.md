## Limitations and what v2 changes

- **B is still the weak category.** Judge pass is 11/17 for B against 18/20 for A and 17/17 for C, and blind
  agreement 13/17. v1.1 fixed most of v1's B failure (a clarifying fact that doesn't change the answer: blind
  agreement went from 9/20 to 13/17), but every `overclaim` flag on the shipped data sits in a B branch. The gate
  checks labels and gap claims, not branches, so it can't catch this.
- **The shipped set is filtered, so its pass rate is not the generator's.** 8 candidates failed the gate twice
  and were dropped, plus 3 scenario seeds that failed validation with no fallback anchor. The report shows the
  funnel and the per-slot v1 → v1.1 table so the filtering is visible. Kept v1 examples were chosen because the v1
  judge passed them, so the whole-dataset deltas carry a selection effect; the slot-by-slot table is the fair
  comparison.
- **Two brief seeds ship over the gate's objection.** `rtq-B-001` (the gate read it as A, via Part A, 16.1) and
  `rtq-B-002` (read as C, via 4.2's deferral to RBI notifications) keep the brief's B label, with the finding in
  `notes`. SEED-A2 and SEED-C1 were relabelled because the current Terms changed the answer; B1 and B2 were not,
  because the Terms still support a B reading. That is a policy choice, and worst-3 #3 argues against it.
- **The clause-text review covers flagged examples only.** 13 examples (judge failures, blind disagreements,
  addressed gap claims) were read against the text. Judge-passed, blind-agreeing examples were not, so the
  strictest bar (44/54) is an upper bound. The 58 "partly" silence verdicts were not reviewed either.
- **The judge is near its threshold on several examples.** Re-judging 21 examples gave the same pass/fail on
  17/21; dimension scores agree exactly 62-71% of the time, and always within one point. A single pass/fail is
  noisy at the margin, so the per-category counts move by one or two between runs.
- **Agent-fulfilled batch, not API calls.** No API key was used (the run stayed inside the account's plan).
  Temperature and seed were requested but not enforced, and requests in one shard share a worker's context. Two
  integrity failures were caught: a silence worker answered the wrong claim IDs (claim-ID check), and 10 of 204
  judge replies came back malformed or about a different example (a schema check now in `judge.run`, plus a
  content-alignment check whose 14 remaining flags were read by hand and are false positives). The bad replies are
  kept in out/quarantine/ and were re-run in shards of 1-5. `--backend anthropic` re-runs everything as independent
  calls.
- **The validators were calibrated on the data they pass.** Rule bugs found in v1 were fixed against v1's
  failures, and v1.1's B rules came from v1's worst examples. There is no held-out set, so the validators' recall
  on unseen failure modes is unmeasured.
- **Surface features.** Response lengths now overlap (A 98-143 words, B 130-233, C 131-222) and only 6 of 17 C
  responses open with "The Terms don't". The `confidence` field still separates A (all high) from C (all medium),
  and escalation is 1/20, 8/17 and 15/17; both are metadata outside `messages`, so an SFT run on `messages` doesn't
  see them, but a classifier trained on the full record would.
- **One judge family.** Generator and gate (Claude Opus 5.5) and judge (Claude Sonnet 5.5) are different models from
  the same vendor, so shared blind spots are possible. The corruption test (50/50; 48/50 paired) bounds misses on
  known defects, not shared misreadings of the Terms. A cross-vendor judge (`--backend openai`) is wired in but
  was not run.
- **No human labels.** Judge quality is measured against injected defects, against itself and against defects
  two review agents pre-registered before v1 was judged. The clause-text reviews were done by the building agent,
  so they are model judgments too. `analysis/human_audit.csv` holds 15 seeded v1.1 examples; fill `human_pass` and
  `python -m rtq report` adds judge-vs-human agreement.
- **Single document.** The Terms defer to RBI and NPCI circulars and to tax statutes whose text isn't in the
  corpus, so those questions are C by construction (and `rtq-B-002`'s no-chargeback branch is one).
- **Clause text is not in `messages`.** As shipped, the gold answer cites clauses the model is expected to know,
  which suits fine-tuning on one fixed document but teaches recall, not reading. `python -m rtq export --format rag`
  writes the same examples with the generator's clause window in the system turn (out/export/, gitignored because it
  contains Razorpay's text); that is the format for a retrieval-grounded assistant. The window is the generator's,
  not a retriever's, so a production retriever would need its own evaluation.

**v2, in priority order:** (1) audit exclusivity claims ("only", "no other") like gap claims, and check each B
branch for overclaims in the gate; (2) let the gate relabel brief seeds instead of shipping a flag; (3) a held-out
slice for validator and prompt changes; (4) train and evaluate on the rag export with a real retriever's windows; (5) the referenced RBI and
NPCI circulars as a second corpus; (6) a cross-vendor judge calibrated on 30 lawyer-labelled examples.
