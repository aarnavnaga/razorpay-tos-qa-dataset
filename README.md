# Razorpay Terms Q&A: a citation-verified synthetic training set

A pipeline that builds training data for a compliance assistant answering an Indian fintech engineering team's
questions about **Razorpay's Payments: Terms and Conditions** (effective 1 January 2026), in three behaviours:

| category | the assistant should | operational test used everywhere (generator, validators, judge) |
|---|---|---|
| **A** clear answer | answer directly and cite the clause | a careful reader of the clauses alone would give the same answer, no missing fact, no judgment call |
| **B** clarification required | ask **one** specific question and say how each answer changes the outcome | one checkable fact from the user settles it, and each value leads to a different cited rule |
| **C** genuine ambiguity | say the Terms don't settle it, state what *is* known (and the near misses), say who can resolve it | no fact from the user would settle it: silent, discretionary, external reference, undefined term, conflicting, drafting defect, or scope gap |

**Deliverables:** [`out/dataset.jsonl`](out/dataset.jsonl) (54 examples), [`out/eval_summary.md`](out/eval_summary.md)
(LLM-as-judge evaluation), [`analysis/worst3.md`](analysis/worst3.md) (the three worst examples), this pipeline
(`src/rtq`, one entry point: [`run_pipeline.sh`](run_pipeline.sh)), video link: [`SUBMISSION.md`](SUBMISSION.md).

## Verdict

This is v1.1. v1 (tag `v1.0`, frozen in `out/v1/`) was generated, judged and picked apart: its worst examples
were confident answers that missed a clause in another Part, B questions whose clarifying fact didn't change the
answer, and "the Terms don't say" claims the Terms do address. v1.1 fixes the pipeline, keeps the 26 v1 examples
that passed every check byte for byte, regenerates the other 28, and adds a **generation-time gate**: before an
example ships, an independent blind A/B/C call must agree with its label and a full-document audit must find
none of its gap claims addressed elsewhere. The evaluation runs on a different model (Sonnet 5.5) from the gate
(Opus 5.5), so the numbers below are not the gate grading itself.

C is now the most reliable label and A is close; B is still the weak category, but its failure has moved from
"the question doesn't matter" to "a branch says more than the Terms do". By the strictest bar (judge pass, blind
agreement, no defect confirmed against the clause text), 44/54 are clean: A 17/20, B 10/17, C 17/17.

| | v1 (60 examples) | **v1.1 (54 examples)** |
|---|---|---|
| judge pass (every dimension >= 4, no flag, no failed checklist item) | 45/60: A 19/20, B 11/20, C 15/20 | **46/54**: A 18/20, B 11/17, C 17/17 |
| blind A/B/C call agrees (the judge sees only the question and the clauses) | 45/60: A 16/20, B 9/20, C 20/20 | **49/54**: A 19/20, B 13/17, C 17/17 |
| strictest bar | 34/60 | **44/54** |
| the 28 regenerated slots, judge pass | 14/28 (their v1 versions) | **20/28** (9 fixed, 3 newly failing) |
| "the Terms don't say" claims the full-document audit marked addressed | 13/107 claims; 4 examples with a real false gap, 2 partial | **2/75**; both wrong flags on review, 0 real |
| response length, words (A / B / C) | 88-149 / 164-218 / 197-222 (barely overlap) | 98-143 / 130-233 / 131-222 |

**How far to trust the judge.** It caught 50/50 injected defects across 10 types (48/50 counting only copies
whose clean original didn't already trip the check; 5 per type), with a false-positive control on the 54 clean
originals. Re-judged, 17/21 examples got the same pass/fail and 19/21 the same blind call; dimension scores agree
exactly 62-71% of the time and within one point 95-100%, so single pass/fail calls at the margin are noisy. 10 of
204 judge replies came back malformed or about a different example; they were caught, quarantined and re-run
(section "How the shipped run was executed"). Every signal here, the clause-text reviews included, comes from a
Claude model; there are no human labels yet.

The dataset is as generated: no example was edited by hand. The 8 candidates the gate rejected twice are in
`out/rejected.jsonl` with the gate's findings; two of the brief's own questions ship over the gate's objection,
with the finding in `notes` (see below).

## The brief's seed questions against today's Terms

The brief warned the Terms had changed. They had, enough to move two seeds to a different category:

| seed | brief says | current Terms | label |
|---|---|---|---|
| A1 fee on refund | Part A, 3.4 | **Part B, Part I, 3.4** (rendered 3(d)); Part A 3.4 is now reconciliation | A |
| A2 uncaptured UPI | Part A, 3.5 | Part B, Part I, 3.5: only payments *late authorized* and not captured, and Razorpay *may* auto-refund within five days; nothing for other uncaptured payments | **A -> C** (v1.1) |
| B1 unauthorised card use | Part A, 4.1 | Part B, Part I, 4.1, in addition to Part A 16 | B (gate read it as A; shipped with the finding) |
| B2 fraud already settled | 4.2 / 4.3 / 4.5 | same numbers, Part B, Part I; 4.3 is "subject to" 4.2, so 4.2 governs every settled fraud | B (gate read it as C; shipped with the finding) |
| C1 real-money gaming | Section 9, Letter of Undertaking | **LoU gone.** Part A 14.10 prohibits real money online gaming (Promotion and Regulation of Online Gaming Act, 2025); 17(xiv) lists gaming | **C -> A** |
| C2 hold after suspension | Clause 16.1 | still no maximum for suspension; the 120-day periods (Part B, Part I 2.4 and 9.2.5(b)) cover termination and reserves only | C |

The brief's third CTO question ("let users collect payments via our platform") is included as a B seed. A2 and
C1 were relabelled because the current text changes the answer. B1 and B2 keep the brief's label because the
Terms still support a B reading, but the gate and the blind judge disagree, and B2 is worst example #3: that
policy is the first thing I'd change.

## What an example looks like

Each record carries the label, the gold answer with verbatim-quoted citations, the category block (B's question
and branches, C's knowns and unknowns), and `messages` in chat format. B examples have a second turn: the user
answers the clarifying question and the assistant gives the resolved answer. Shortened (`out/dataset.jsonl` has
the full records):

**A, `rtq-A-001`.** *"We refunded a customer their full payment. Do we still have to pay Razorpay their processing fee?"*
> Yes. Razorpay PA's fee stays payable on that payment even though you refunded it in full. Part B, Part I, Clause 3.4 says Razorpay PA fees are always applicable and payable on each Transaction irrespective of whether you've refunded it to the customer, ...

**B, `rtq-B-004`.** *"finance just pinged me that roughly 10% of every Razorpay settlement has been held back since last week ... when do we actually get that money back??"*
> When that money comes back depends on what Razorpay's email set up. ... Does the email call it a Rolling Reserve, a Fixed Reserve, or a notice of termination? Rolling Reserve: each withheld slice is held for the Hold Period ... (Clause 9.2.2(i)(a)). Fixed Reserve: ... released only after the later of ... the end of the 120-day Tail Period ...

> *User:* just opened it, it's a Rolling Reserve. ...
> *Assistant:* Then it comes back in slices, not all at once. Each amount withheld is retained for the Hold Period, counted from the date it was withheld ...

**C, `rtq-C-001`.** *"Razorpay suspended our account under Clause 16. How long can they hold our funds?"*
> The Terms set no time limit on this. Part A, Clause 16.1 lets Razorpay PA immediately suspend Services and settlement of monies to you ... but states no maximum period and no release condition. ... The fixed periods elsewhere cover other cases: 120-day Withholding Term ... (Part B, Part I, Clause 2.4) ...

**Training formats.** `messages` is SFT-ready, and the gold answer cites clauses the model is expected to know.
For a retrieval-grounded assistant, `python -m rtq export --format rag` writes the same examples with the clause
window the generator saw in the system turn (to `out/export/`, gitignored because it contains Razorpay's text).

## Quick start

```bash
pip install -e ".[dev,snapshot,anthropic]"      # Python >= 3.10
python -m playwright install chromium

./run_pipeline.sh             # the whole pipeline, in order, replaying the committed response cache (no API key)
```

`run_pipeline.sh` runs the stages below; each is also a command on its own:

```bash
python -m rtq snapshot        # capture razorpay.com/terms with headless Chromium (needs network; Terms text is not in git)
python -m rtq ingest          # parse into 560 clauses; verify against data/snapshot/snapshot.lock.json
python -m rtq plan            # 66 slots: category, anchor, clause window (v1.1: keep / redo / reserve per slot)
python -m rtq generate --backend replay   # generate, validate, repair, gate -> out/dataset.jsonl
python -m rtq judge --backend replay      # judge passes -> out/judgments.jsonl
python -m rtq report          # -> out/eval_summary.md, out/eval_metrics.json
python -m pytest -q           # 35 tests (4 need the snapshot): parser rules, validators, gate checks, backends, export
python -m rtq export --format rag   # optional: training export with the clause window in the system turn

./run_pipeline.sh anthropic   # or live: new samples, new numbers (needs ANTHROPIC_API_KEY)
```

`--backend replay` rebuilds the shipped plan, dataset, judgments and report byte for byte from
`.cache/llm/responses/` (verified from a fresh clone plus the snapshot). It needs the parsed clauses, so
`snapshot` and `ingest` run first, and the Terms page unchanged since the pinned capture (26 November 2026). If
Razorpay has edited it, `ingest` stops and writes `out/drift_report.json` listing the changed clauses;
`--allow-drift` continues, and every example whose cited clause changed is detectable through its per-citation
`clause_sha256`. The v1 run is reproducible from tag `v1.0`. The live `anthropic` backend is tested against a
stub client and the `openai` backend is untested; the shipped run used the batch backend described below.

## Determinism and seeds

| stage | deterministic? | how |
|---|---|---|
| the live Terms page | **no** | Razorpay can edit it at any time; `ingest` compares every capture with the pins below and reports drift clause by clause |
| snapshot | pinned | `snapshot.lock.json`: `page_text_sha256` (wording), `parse_sha256` (parser output), `annotated_html_sha256` (markup), `annotate_js_sha256` (script) |
| ingest, signals, near misses | yes | pure functions of the snapshot |
| plan | yes, seeded | `random.Random(seed)` for score jitter; persona and style rotation seeded by `sha256(seed:persona:cat)` and `sha256(seed:style:cat)` |
| generation, gate, judging | **no** (LLM) | made reproducible by a content-addressed cache: key = sha256(model, system, messages, temperature, max_tokens, seed); `--backend replay` rebuilds outputs byte-for-byte |
| validators, dedup, corruptions, v1.1 checks, report | yes | corruptions and the stability sample are seeded by `sha256(seed:corruptions)` / `sha256(seed:stability)`; the v1.1 `blind_disagrees` and `silence_unverified` checks read cached judge outputs |
| batch sharding (which requests share a worker) | yes | seeded shuffle under shard constraints; it changes who answered, never a cache key |

Global seed: `20261125` (`config/pipeline.yaml`). Per-request seeds: `sha256(seed:generate:slot:anchors:attempt)`,
`sha256(seed:rubric:example:tag)`, `sha256(seed:blind:example:tag)`, `sha256(seed:silence:batch)` (the gate uses
the same with tag `gate-<round>`), all mod 2^31. The v1.1 keep/redo split is a committed file
(`analysis/v11_redo.json`), and reserve slots draw their target lengths from the global seed.
The Anthropic API takes no seed, so the seed only enters the cache key and the record; OpenAI receives it
(documented as best-effort). Hosted models aren't bitwise reproducible even at temperature 0, which is why
reproducibility comes from the cache, not from sampling settings.

## How the shipped run was executed

No API key was used: the run stayed inside the account's plan. The pipeline ran with `--backend batch`: it wrote
each LLM request to a file (also exportable as Anthropic Message Batches JSONL: `python -m rtq batch-export`),
and fresh Claude agents answered them. **Claude Opus 5.5** wrote the examples (69 calls) and ran the gate (91
calls); **Claude Sonnet 5.5** was the judge (204 calls). Workers saw only opaque `system` + `messages` files under
a fixed contract ([`scripts/WORKER_PROMPT.md`](scripts/WORKER_PROMPT.md)). Every call is in
`out/llm_manifest_{generate,gate,judge}.jsonl` with `sampling_enforced: false`: temperature and seed were
requested, not applied, and requests in one shard (1-5) share an agent's context.

Agent workers make mistakes an API doesn't, so judge outputs are checked before use, and the checks fired:

- one silence-audit worker answered the wrong claim IDs; the claim-ID check stops the run;
- 10 of 204 judge replies were malformed (8) or about a different example (2); `judge.run` now rejects any reply
  without the shape its request asked for, and a content-alignment check (each reply against every example's
  text) flagged the 2 misplaced ones. Its 14 other flags were read by hand and are false positives: short blind
  replies cite clauses rather than repeat the question.

Every bad reply is kept in `out/quarantine/` and was re-run in shards of 1-5 requests. `--backend anthropic` re-runs
everything as independent API calls.

## Pipeline

```
razorpay.com/terms ──snapshot──> annotated HTML (CSS-rendered clause markers recorded)      [deterministic]
  └─ingest──> 560 clauses, Part-qualified IDs, cross-refs, signals, near misses           [deterministic]
     └─plan──> 66 slots: 7 brief seeds, 15 scenario seeds, 44 signal-planned (6 reserves)  [deterministic, seeded]
        │      v1.1: 28 keep (v1 example ships byte for byte), 32 redo, 6 reserve
        └─generate──> one LLM call per redo slot (plan-first JSON)                         [LLM, 69 calls]
           └─validate──> deterministic checks ──fail──> 1 repair turn                       [deterministic]
              │                         └─"anchor can't support it"─> fallback anchor
              └─gate──> blind A/B/C + full-document silence audit on every candidate        [LLM, 91 calls]
                 │      fail ──> 1 feedback turn (new) or regenerate (kept) ──> gate again
                 │      fail again ──> rejected; planned slot re-anchors; reserves fill gaps
                 └─> out/dataset.jsonl
                    └─judge──> blind A/B/C, rubric + checklist, silence audit, corruptions, stability  [LLM, 204 calls]
                       └─report──> out/eval_summary.md                                      [deterministic]
```

**1. Snapshot and ingest.** The page draws clause numbers with CSS counters: Part B, Part I renders the
refund-fee clause as "3(d)", but the Terms' own cross-references call it "clause 3.4". `annotate.js` records
every list item's rendered marker in the browser, so the parser can rebuild both. Clause IDs are Part-qualified
(`B.I.3.4`, alias `B.I.3(d)`; `A.16.1(c)`; `A.DEF.chargeback`) because the same number means different things in
different Parts: `A.3.4` is daily reconciliation, `B.I.3.4` is "fees payable even after a refund". Tables,
paragraph-level `(i)/(a)` items, clauses split by `<br><br>`, and the one out-of-sequence number in the source
(Part A prints "14.1.1" after 14.10) are handled and pinned by tests.

**2. Plan.** Slots come from three sources (`provenance.origin`): the brief's seed questions re-grounded in the
current Terms; hand-written scenario seeds for cross-Part B and C cases (`config/scenarios.yaml`); and anchors
ranked by deterministic signals (numbers and prohibitions for A, conditionals for B, discretion, external
references and money holds without a duration for C), weighted toward topics an engineering team actually asks
about. Parts that don't apply to an Indian merchant (Part IB: merchants based outside India; SNRR accounts) are
never signal-planned anchors; one scenario seed anchors on Part IB on purpose, to test that scope gap. Each slot's
clause context is fixed at plan time: anchors, the Part's scope clause, cross-references, the section
neighbourhood, and for C the **near misses** (other money-hold powers, and clauses that do carry a duration).

**3. Generate.** One call per slot. The model must first apply the category test to the anchor (`category_fit`);
refusing is allowed and sends the slot to a fallback anchor instead of forcing a fake B or C. Then: scenario,
question, citations with verbatim quotes, the category block, the response. v1.1 adds what v1's worst examples
called for: the clause window pulls in the scope and coverage clauses of every other Part it touches (`context.py`
`part_scope`); B must pass a branch-outcome test (write the answer under each value of the fact; if the core
answer doesn't change, it isn't B) and add a follow-up turn with the user's reply and the resolved answer; generic
facts ("is there a separate agreement?") are rejected; target lengths overlap across categories, stock openings
are banned, and escalation follows risk rather than category.

**4. Validate.** Deterministic checks, each aimed at a failure that would make a compliance assistant dangerous:
every cited clause exists and was in the context; every quote is a verbatim span of the cited clause; every
clause number written in prose names its Part, exists and is cited; every number in the answer appears in a cited
clause or the question; the anchor is cited; A doesn't ask, B asks exactly one specific question and every branch
cites a clause, C says the Terms leave it open, names its near misses and doesn't overclaim; questions don't
parrot clause text or use the Terms' defined vocabulary; near-duplicates are dropped within a category. A failing
example gets one repair turn with the validator report, then is rejected. The validators were recalibrated once,
on the v1 data, before any repair call ([`analysis/validator_calibration.md`](analysis/validator_calibration.md)).
v1.1 adds B checks: a follow-up turn whose branch exists and whose answer cites that branch's clause and asks
nothing, branch cross-references consistent with what the cited clauses say they are "subject to", and no
generic facts.

**4b. Gate (v1.1).** Every candidate, including the kept v1 examples, gets a blind A/B/C call and a
full-document silence audit, on Opus 5.5. It ships only if the blind call matches its label and no gap claim is
addressed elsewhere. A new example that fails gets one feedback turn with the findings and the cited clauses (the
generator may keep a claim if it names the clause and says why it doesn't settle the point); a kept example that
fails is regenerated. A second failure is rejected, the slot tries its fallback anchors, and reserves fill any
category that drops below 15. The brief's own questions always ship, with the finding in `notes`. Results:
`out/gate.jsonl`; the eval summary's section 2 has the rounds.

**5. Judge.** A different model from the generator (Sonnet 5.5 judging Opus 5.5), four passes:
- a **blind** A/B/C call from the question and a label-neutral clause context (no answer, no label, no gold citations);
- a **rubric** pass: five 1-5 dimensions with anchored descriptions and reasoning written before each score, a
  yes/no checklist per category, hard flags, the most serious issue with a severity, and any clause the example
  should have used (the judge also gets a whole-document search on the question, so it can see what the author missed);
- a **silence audit**: each "the Terms don't say X" claim (every C `unknown`, plus response sentences two gap patterns find) checked against the full Terms, not the window;
- **calibration**: 50 corrupted copies of shipped examples, 5 for each of 10 defect types (from an easy cross-Part
  citation swap to a neighbouring-clause swap and a single "may" hardened into "will"), the same detection
  predicates run on the 54 clean originals as a false-positive control, and 21 examples re-judged for stability.

Before v1 was judged, two review agents read all 60 v1 examples against the clause text and committed the defects
they expected ([`analysis/predictions.md`](analysis/predictions.md), commit `e0ccc3b`); v1's judge caught 9 of 10
(about 3 by chance). Every predicted defect sat in a slot v1.1 regenerated; section 7 of the summary follows each
one.

## Dataset schema

One JSON object per line ([`out/dataset.jsonl`](out/dataset.jsonl)); validated by `rtq.schema.Example`.

| field | what it is for |
|---|---|
| `id`, `category`, `expected_behavior` | the label, and the behaviour it implies |
| `question`, `asker{persona, style}` | the user turn and who asked it |
| `gold.response` | the target assistant turn |
| `gold.short_answer` (A) | the answer in under 15 words |
| `gold.clarification` (B) | `question`, `missing_fact`, `how_to_find_it`, `holds_either_way`, `why_it_matters`, `branches[{if, then, clause_ids}]` |
| `gold.ambiguity` (C) | `type`, `known[{statement, clause_ids}]`, `unknown`, `why_unresolvable`, `near_misses_checked`, `who_can_resolve`, `interim_posture`, `next_steps`, `external_references` |
| `gold.citations[]` | `clause_id`, `label` (as a user would cite it), `shown_as` (as the page renders it), verbatim `quote`, `role` (primary / supporting / limiting), `supports`, `clause_sha256` |
| `gold.confidence`, `escalate_to_human`, `risk_level` | routing signals for a deployed assistant |
| `gold.followup` (B) | `user_reply` (the answer to the clarifying question), `branch` (which branch it selects), `response` (the resolved answer) |
| `messages` | ready-to-train chat format: system, user, assistant (B: plus the user's reply and the resolved answer) |
| `source` | URL, effective date, capture time, wording and parse hashes |
| `provenance` | origin, slot, anchors, the exact context clause IDs, generator model/backend/seed/request hash/prompt hash, attempts |
| `validation` | every deterministic check with pass/fail and detail |
| `notes` | seed re-grounding notes, recorded generator dissent, and any gate finding a brief seed shipped over |

## Why Razorpay's text is not in this repo

The Terms are Razorpay's copyrighted text. The repo commits hashes that pin the exact snapshot, a clause catalog
with IDs, labels and signals but no text, and short verbatim quotes inside dataset citations. Request bodies,
which embed clause text, are not committed; only responses are. `python -m rtq snapshot` fetches the page and
`ingest` checks it against the pins.

## Limitations

The full list, with what v2 changes, is in [`analysis/limitations.md`](analysis/limitations.md). In short: B is
still the weak category, now because branches overclaim, which the gate can't see; the shipped set is filtered,
so its pass rate is not the generator's; two brief seeds ship over the gate's objection; the clause-text review
covered only flagged examples, so the strictest bar is an upper bound; single pass/fail calls are noisy at the
margin (17/21 stable); sampling was requested, not enforced, and the judge shares a vendor with the generator; and
there are no human labels yet ([`analysis/human_audit.csv`](analysis/human_audit.csv) holds 15 seeded v1.1 rows
for a reviewer).

## Repository layout

```
config/pipeline.yaml      seed, models, budgets, thresholds          config/scenarios.yaml  scenario seeds
prompts/                  generator, assistant, judge prompts        scripts/               batch worker protocol
src/rtq/annotate.js       in-browser clause-marker capture           src/rtq/parse.py       HTML -> clause tree
src/rtq/signals.py        signal mining, TF-IDF                      src/rtq/plan.py        seeded slot plan
src/rtq/context.py        clause context per slot                    src/rtq/generate.py    generate/repair/re-anchor
src/rtq/validate.py       deterministic checks                       src/rtq/judge.py       judge passes, corruptions
src/rtq/llm.py            cache + anthropic/openai/batch/replay      src/rtq/report.py      eval summary
src/rtq/audit_v11.py      v1 worst-3 checks, re-run on v1.1          src/rtq/export.py      sft / rag training exports
run_pipeline.sh           the whole pipeline in order                tests/                 35 tests
data/snapshot/            lock + capture metadata (no Terms text)    data/clause_catalog.jsonl  IDs, labels, signals
out/                      plan, dataset, gate, rejected, judgments, manifests, eval summary; out/v1/ = frozen v1
.cache/llm/responses/     committed response cache (replay)          analysis/              worst 3, limitations, reviews
```

## How this was built

Each stage was reviewed by two separate agents before moving on, one adversarial and one advisory; their findings
(parser bugs, validator false positives, a judge context that leaked labels) are fixed and pinned by tests. After
v1 was judged, three adversarial and three advisory agents reviewed the result against the brief; v1.1 is their
findings, implemented (`analysis/v11_redo.json` lists every regenerated slot and why). The code, prompts and
analysis were written with Claude (Opus 5.5) as a coding agent, which the brief allows.
