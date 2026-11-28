# How the pipeline works

`run_pipeline.sh` runs six stages in order. Each one is a command (`python -m rtq <stage>`) and writes files the
next stage reads, so you can rerun or inspect any step on its own.

```
razorpay.com/terms ──snapshot──> annotated HTML (CSS-rendered clause markers recorded)      [deterministic]
  └─ingest──> 560 clauses, Part-qualified IDs, cross-refs, signals, near misses           [deterministic]
     └─plan──> 66 slots: 7 brief seeds, 15 scenario seeds, 44 signal-planned (6 reserves)  [deterministic, seeded]
        │      v1.1: 28 keep (the v1 example, if it passes the gate), 32 redo, 6 reserve
        └─generate──> one LLM call per redo slot (plan-first JSON)                         [LLM, 69 calls]
           └─validate──> deterministic checks ──fail──> 1 repair turn                       [deterministic]
              │                         └─"anchor can't support it"─> fallback anchor
              └─gate──> blind A/B/C + full-document silence audit on every candidate        [LLM, 91 calls]
                 │      fail ──> 1 feedback turn (new) or regenerate (kept) ──> gate again
                 │      fail again ──> rejected; planned slot re-anchors; reserves fill gaps
                 └─> out/dataset.jsonl
                    └─judge──> blind A/B/C, rubric + checklist, silence audit, corruptions, stability  [LLM, 204 calls]
                       └─report──> out/eval_summary.md, out/eval_details.md                 [deterministic]
```

Here is what the terms in the diagram mean:

- **Slot:** one planned example: its category, its anchor clause, and the clauses the model gets to see.
- **Gate:** the pre-ship check on Opus. A blind A/B/C call must match the label, and no "the Terms don't say"
  claim may be answered elsewhere in the document.
- **Blind call:** the judge picks A, B or C from the question and clauses alone, without seeing the answer or the
  label.
- **Silence audit:** checking every "the Terms don't say" claim against the whole document.
- **Near misses:** clauses that look relevant but don't settle the question.

This is v1.1. The first version (commit `af05928`, frozen in `out/v1/`) was generated, judged and picked apart.
v1.1 keeps its 26 clean A and C examples byte for byte and regenerates everything else with the fixes below. The
full diagnostics (`out/eval_details.md`) compare the two slot by slot.

## 1. Snapshot and ingest

The page draws its clause numbers with CSS counters, so Part B, Part I renders the refund-fee clause as "3(d)",
while the Terms' own cross-references call it "clause 3.4". `annotate.js` records every list item's rendered
marker in the browser, so the parser can rebuild both.

Clause IDs are Part-qualified (`B.I.3.4`, alias `B.I.3(d)`; `A.16.1(c)`; `A.DEF.chargeback`), because the same
number means different things in different Parts: `A.3.4` is daily reconciliation, while `B.I.3.4` is "fees
payable even after a refund". The tests pin the parser's edge cases:

- tables;
- paragraph-level `(i)` and `(a)` items;
- clauses split by `<br><br>`;
- the one out-of-sequence number in the source (Part A prints "14.1.1" after 14.10).

## 2. Plan

Slots come from three sources (`provenance.origin`):

- **the brief's seed questions**, re-checked against the current Terms;
- **hand-written scenario seeds** for B and C cases that cross Parts (`config/scenarios.yaml`);
- **anchors ranked by signals** found in the text: numbers and prohibitions suggest A, conditions suggest B, and
  discretion, references to outside rules and money holds with no time limit suggest C. They are weighted toward
  topics an engineering team actually asks about.

Parts that don't apply to an Indian merchant (Part IB, for merchants based outside India, and the SNRR accounts)
are never signal-planned anchors. One scenario seed anchors on Part IB on purpose, to test that scope gap.

Each slot's clause window is fixed at plan time:

- its anchors;
- the Part's scope clause;
- cross-references;
- the section around the anchor;
- for C, the near misses (other money-hold powers, and clauses that do carry a time limit).

## 3. Generate

One call per slot. The model first applies the category test to its anchor (`category_fit`). It is allowed to
refuse, which sends the slot to a backup anchor instead of forcing a fake B or C. Then it writes the scenario, the
question, the citations with verbatim quotes, the category block and the response.

v1.1 added what v1's worst examples called for:

- **Wider windows.** The clause window pulls in the scope clauses of every other Part it touches
  (`context.py`, `part_scope`).
- **A real test for B.** B must pass a branch-outcome test: write the answer for each possible value of the missing
  fact, and if the core answer doesn't change, it isn't B. B also gets a follow-up turn with the user's reply and
  the resolved answer.
- **No generic facts.** Clarifying facts like "is there a separate agreement?" are rejected.
- **Fewer giveaways.** Target lengths overlap across categories, stock openings are banned, and escalation follows
  risk rather than category.

## 4. Validate

Code checks each example for the failures that would make a compliance assistant dangerous:

- every cited clause exists and was in the window;
- every quote is a verbatim span of the cited clause;
- every clause number in the prose names its Part, exists and is cited;
- every number in the answer appears in a cited clause or in the question;
- the anchor is cited;
- A doesn't ask a question;
- B asks exactly one specific question, and every branch cites a clause;
- C says the Terms leave it open, names its near misses and doesn't overclaim;
- questions don't copy clause text or use the Terms' defined vocabulary;
- near-duplicates within a category are dropped.

A failing example gets one repair turn with the validator report, and is then rejected. I recalibrated the
validators once, on the v1 data, before any repair call
([`analysis/validator_calibration.md`](../analysis/validator_calibration.md)).

v1.1 added checks for B:

- the follow-up turn picks a branch that exists, cites that branch's clause and asks nothing new;
- branch cross-references agree with what the cited clauses say they are "subject to";
- no generic facts.

## 4b. Gate (v1.1)

Every candidate, kept v1 examples included, gets a blind A/B/C call and a full-document silence audit on Opus 5.5.
It ships only if the blind call matches its label and no gap claim is answered elsewhere.

When an example fails:

- a new example gets one feedback turn with the findings and the cited clauses;
- a kept v1 example is regenerated;
- a second failure is rejected, the slot tries its backup anchors, and reserve slots fill any category that drops
  below 15.

The brief's own seed questions always ship, with the gate's finding recorded in `notes`. The results are in
`out/gate.jsonl`, and section 2 of `out/eval_details.md` has the rounds.

The evaluation found that the feedback turn is the weak point: examples that needed it are clean 3 times out of 8,
against 11 out of 14 for examples that passed first time. v2 rejects on the first failure instead.

## 5. Judge

A different model from the generator (Sonnet 5.5 judging Opus 5.5) runs four passes:

- **Blind call.** It picks A, B or C from the question and a label-neutral set of clauses, without the answer,
  the label or the gold citations.
- **Rubric.** Five 1-5 dimensions with anchored descriptions, reasoning written before each score, a yes/no
  checklist per category, hard flags, the most serious issue with its severity, and any clause the example should
  have used. The judge also gets a whole-document search on the question, so it can see what the author missed.
- **Silence audit.** Every "the Terms don't say X" claim (each C `unknown`, plus response sentences that two gap
  patterns find) is checked against the full Terms, not just the window.
- **Calibration.** 50 corrupted copies of shipped examples, 5 for each of 10 defect types, from an easy cross-Part
  citation swap to a single "may" hardened into "will". The same detection rules run on the clean originals as a
  false-positive control, and 21 examples are judged a second time to measure stability.

Before v1 was judged, two review agents read all 60 v1 examples against the clause text and committed the defects
they expected ([`analysis/predictions.md`](../analysis/predictions.md), commit `e0ccc3b`). v1's judge caught 9 of
the 10, where chance alone would catch about 3.

## How the committed run was executed

No API key was used. With `--backend batch` the pipeline writes each model request to a file, and a fresh Claude
agent answers it under a fixed contract ([`scripts/WORKER_PROMPT.md`](../scripts/WORKER_PROMPT.md)): Opus 5.5 for
generation (69 calls) and the gate (91 calls), Sonnet 5.5 for the judge (204 calls).

Agents make mistakes an API doesn't, and the checks caught two:

- one silence-audit agent answered the wrong claim IDs;
- 10 of the 204 judge replies were malformed or about a different example.

Both were quarantined in `out/quarantine/` and re-run. `--backend anthropic` reruns everything as independent API
calls.

## Why Razorpay's text is not in this repo

The Terms are Razorpay's copyrighted text. The repo commits:

- hashes that pin the exact snapshot;
- a clause catalog with IDs, labels and signals, but no text;
- the short verbatim quotes inside dataset citations.

Request bodies, which contain clause text, are not committed; only the responses are. `python -m rtq snapshot`
fetches the page, and `ingest` checks it against the pins.

## Repository layout

```
config/pipeline.yaml      seed, models, budgets, thresholds          config/scenarios.yaml  scenario seeds
prompts/                  generator, assistant, judge prompts        scripts/               batch worker protocol
src/rtq/annotate.js       in-browser clause-marker capture           src/rtq/parse.py       HTML -> clause tree
src/rtq/signals.py        signal mining, TF-IDF                      src/rtq/plan.py        seeded slot plan
src/rtq/context.py        clause context per slot                    src/rtq/generate.py    generate/repair/re-anchor/gate
src/rtq/validate.py       deterministic checks                       src/rtq/judge.py       judge passes, corruptions
src/rtq/llm.py            cache + anthropic/openai/batch/replay      src/rtq/report.py      eval summary
src/rtq/audit_v11.py      v1 worst-3 checks, re-run on v1.1          src/rtq/export.py      sft / rag training exports
run_pipeline.sh           the whole pipeline in order                tests/                 35 tests
data/snapshot/            lock + capture metadata (no Terms text)    data/clause_catalog.jsonl  IDs, labels, signals
out/                      plan, dataset, quality tags, gate, rejected, judgments, manifests, eval summary; out/v1/ = frozen v1
.cache/llm/responses/     committed response cache (replay)          analysis/              worst 3, limitations, reviews
docs/                     this file, the schema, the video script
```

## How this was built

Two agents reviewed each stage before I moved on, one adversarial and one advisory. Their findings (parser bugs,
validator false positives, a judge context that leaked labels) are fixed and pinned by tests.

After v1 was judged, and again on v1.1, three adversarial and three advisory review agents checked the result
against the brief and the clause text. I decided which findings to act on (`analysis/v11_redo.json` lists every
regenerated slot and why), and the final review's findings are in `out/eval_summary.md` and
[`analysis/limitations.md`](../analysis/limitations.md).

The code, prompts and analysis were written with Claude (Opus 5.5) as a coding agent; AI tools were permitted for
this take-home.
