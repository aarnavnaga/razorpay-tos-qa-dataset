## Limitations and what v2 changes

**Measurement**

- **Half the verdicts are replayed v1 verdicts.** The 26 kept examples were judged in v1, and the identical
  request is served from the cache, so they pass by construction. Judged fresh, the 28 new examples pass at A
  2/4, B 11/17, C 7/7. Counted over all 34 regenerated slots, with a slot that shipped nothing counted as a fail,
  judge pass barely moves (19 to 20). The gains are in the strictest bar (8 to 15), blind agreement and false
  silence.
- **The blind call repeats the gate.** The gate's blind call and the evaluation's use the same prompt and context,
  on Opus and on Sonnet. Post-gate blind agreement (49/54) is therefore partly selection, and the rubric pass is
  the independent number. The gate's silence audit is likewise the evaluation's audit run earlier, so "2/75
  addressed" is measured after filtering on that check.
- **The feedback turn trains to the check.** The generator is shown why the gate failed it. Of the 8 examples
  that shipped after that turn, 3 are clean, against 11 of 14 new examples that passed the gate first time. All 3
  rescued from a failed blind call fail the rubric.
- **The judge is noisy at the threshold.** Re-judged, 17/21 got the same pass/fail, but chance agreement is 75%
  because most examples pass: Cohen's kappa on pass/fail is 0.24, and weighted kappa on the overall score is
  0.47. Per-category counts move by one or two between runs.
- **The judge misses omissions.** It passed 5 of the 10 defects confirmed against the clause text. Three of the
  five omit a clause that changes what the user should do. Its corruption test (50/50, 48/50 paired) uses
  template defects that are added, not missing, and has no type for the real failure modes (a B branch that
  overclaims, a missed deadline clause).
- **No human labels.** The clause-text reviews were done by Claude models (the building agent and an adversarial
  reviewer, who read 47 of 54 examples), not by a lawyer. `analysis/human_audit.csv` holds 15 seeded rows. Fill
  `human_pass`, and `python -m rtq report` adds judge-vs-human agreement.

**The data**

- **B is the weak category.** 8 of 17 B examples are clean, below the brief's 15 per category if only clean
  examples count (`python -m rtq export --split clean` gives 39 examples: A 16, B 8, C 15). The failure is
  branches that say more than the Terms do: `only`, `just a ticket`, `if the Facility Providers charge`.
- **Deadline duties go missing.** The clause window is built from the anchor's neighbourhood and cross-references.
  A duty triggered by the facts of the case (12.3's 24-hour notice in an incident, 3.4's 3-day reconciliation
  window in a claim) is in neither, and the judge's question-based search doesn't find it either.
- **External law.** The Terms defer to RBI and NPCI circulars, tax statutes and the gaming Act, none of which is
  in the corpus. One C answer (`rtq-C-008`) makes a false claim about the Income Tax Act, 2025, and nothing checks
  such claims.
- **Two brief seeds ship over the gate's objection.** `rtq-B-001` (the gate read it as A) and `rtq-B-002` (read as
  C) keep the brief's B label, with the finding in `notes`. SEED-A2 and SEED-C1 were relabelled because the
  current text changes the answer; B1 and B2 were not, because the Terms still support a B reading.
- **Templates a model could learn instead of the judgment:**
  - 15 of 17 B responses open by framing a dependency ("turns on", "depends on"), and 15 say "either way".
  - B has exactly one question mark and A and C none, so punctuation alone separates the labels.
  - 16 of 17 C responses send the user to Razorpay for a written answer; only three name another resolver first
    (the NPCI circular, counsel, a tax advisor).
  - `confidence` and `escalate_to_human` track the label. They are metadata outside `messages`, so an SFT run on
    `messages` never sees them, but they shouldn't be used as targets.
- **Narrow question shapes.** Only 1 of the 47 generated questions is under 25 words, and tics repeat ("quick one",
  "between calls"). There are no out-of-scope, pushback, mixed B+C or wrong-premise questions, and every B
  follow-up reply picks one branch cleanly.
- **Coverage.** 144 of 560 clauses are cited, and Parts IB, V and VII anchor nothing. There are 142 topic tags for
  54 examples, with near-duplicates.
- **Training format.** As shipped, `messages` asks a model to recall the Terms. The rag export
  (`python -m rtq export --format rag`) puts the generator's clause window in the system turn, but that window
  contains every cited clause, in order, and its size tracks the label. A real retriever's windows, with misses,
  are needed before training a retrieval-grounded assistant on it. Two responses say "the clauses we have", which
  reads oddly in the SFT format.

**The run**

- **The batch backend runs on agents, not API calls.** No API key was used. Claude agents answered each request
  file, so temperature and seed were requested but not enforced, requests in a shard share context, worker
  isolation is an instruction rather than a sandbox, and `fulfilled_by` records the model the orchestrator
  launched. Two integrity failures were caught and re-run:
  - one silence worker answered the wrong claim IDs;
  - 10 of 204 judge replies were malformed or about a different example.

  Only the format check is in `judge.run`; the content-alignment check that found the misplaced replies was run by
  hand. `--backend anthropic` re-runs everything as independent calls, but it is tested only against a stub.
- **The validators were calibrated on the data they pass.** There is no held-out set.

**v2, in priority order**

1. Reject on the first gate failure and draw a fresh anchor instead of giving feedback. Give the gate its own
   prompt, so the evaluation's blind call is independent.
2. Before generation, retrieve clauses with deadline or duty signals that match the question's facts. Add
   `names_triggered_deadlines` and `external_law_claim` to the rubric, and audit exclusivity words ("only", "no
   other") like gap claims.
3. Re-judge kept examples under a new tag; add corruption types for missing clauses and branch overclaims;
   calibrate against 30 lawyer-labelled examples.
4. A B top-up run until 15 B examples are clean, with minimal pairs (the same scenario written as A, B and C) and
   varied question shapes.
5. Let the gate relabel brief seeds.
6. A real retriever for the rag export, with retrieval-miss examples.
