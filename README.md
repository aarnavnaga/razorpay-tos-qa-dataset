# Razorpay Terms Q&A: a citation-verified synthetic training set

A pipeline that builds training data for a compliance assistant answering an Indian fintech team's
questions about **Razorpay's Payments: Terms and Conditions** (effective 1 January 2026), in three behaviours:

| category | the assistant should | operational test used everywhere (generator, validators, judge) |
|---|---|---|
| **A** clear answer | answer directly and cite the clause | a careful reader of the clauses alone would give the same answer, no missing fact, no judgment call |
| **B** clarification required | ask **one** specific question and say how each answer changes the outcome | one checkable fact from the user settles it, and each value leads to a different cited rule |
| **C** genuine ambiguity | say the Terms don't settle it, state what *is* known (and the near misses), say who can resolve it | no fact from the user would settle it: silent, discretionary, external reference, undefined term, conflicting, drafting defect, or scope gap |

**Deliverables:** [`out/dataset.jsonl`](out/dataset.jsonl) (the dataset), [`out/eval_summary.md`](out/eval_summary.md)
(LLM-as-judge evaluation), [`analysis/worst3.md`](analysis/worst3.md) (the three worst examples, also at the end
of the summary), this pipeline (`src/rtq`), video link: _see submission_.

## Results of the shipped run

| | |
|---|---|
| examples | 60: 20 A, 20 B, 20 C; all 7 of the brief's questions shipped, one re-labelled C -> A because the Terms changed |
| deterministic validators | 56/60 passed on the first attempt; 4 needed one repair turn or a new anchor; none dropped |
| judge pass (every dimension >= 4, no flag, no failed checklist item) | **45/60**: A 19/20, B 11/20, C 15/20; most serious issue: none 7, minor 44, major 9, critical 0 |
| blind A/B/C call (judge sees question + clauses only) | **45/60**: A 16/20, B 9/20, C 20/20 |
| judge calibration: injected defects | 30/31 caught across 10 defect types; the same predicates fire on 0-15% of clean examples |
| judge calibration: re-judging 12 examples | pass/fail 12/12, blind call 12/12, every score within 1 point on 11/12 or 12/12 |
| silence audit (99 "the Terms don't say" claims checked against the full Terms) | 12 marked addressed elsewhere; on manual review 4 examples have a real false gap, 2 a partial one, 2 were wrong flags |
| defects two reviewers pre-registered before the judge ran | 9/10 caught by the automated evaluation |

**Reading it.** A and C are strong: C labels are never confused by the blind judge, and A answers almost
always pass. B is the weak category: the blind judge read 5 of the 20 B questions as directly answerable and 6
as genuinely open, and the most common defect is a clarifying fact that doesn't change the answer. The second
failure mode is false silence: an answer says the Terms don't cover something that another Part does. Both are
analysed in [`analysis/worst3.md`](analysis/worst3.md), and the check that would catch each is implemented in
`src/rtq/audit_v11.py` and run on the shipped data (eval summary, section 10). The dataset itself is frozen as
generated: no example was hand-edited after generation, so the evaluation measures the pipeline, not my edits.

## Quick start

```bash
pip install -e ".[dev,snapshot,anthropic]"      # Python >= 3.10
python -m playwright install chromium

python -m rtq snapshot        # capture razorpay.com/terms with headless Chromium (Terms text is not in git)
python -m rtq ingest          # parse into 560 clauses; verify against data/snapshot/snapshot.lock.json
python -m pytest -q           # 27 tests: parser rules, validators, v1.1 checks, backends, snapshot JS

# Rebuild the shipped plan, dataset and judgments byte-for-byte from the committed response cache (no API key;
# verified from a fresh clone):
python -m rtq plan
python -m rtq generate --backend replay
python -m rtq judge --backend replay
python -m rtq report          # -> out/eval_summary.md, out/eval_metrics.json

# Or run everything live (new samples, new numbers):
export ANTHROPIC_API_KEY=...
python -m rtq generate --backend anthropic && python -m rtq judge --backend anthropic && python -m rtq report
```

If Razorpay has edited the Terms since the pinned snapshot, `ingest` stops and writes
`out/drift_report.json` listing the changed clauses; `--allow-drift` continues, and every example whose cited
clause changed is detectable through its per-citation `clause_sha256`.

## Pipeline

```
razorpay.com/terms ──snapshot──> annotated HTML (CSS-rendered clause markers recorded)      [deterministic]
        └─ingest──> 560 clauses, Part-qualified IDs, cross-refs, signals, near misses     [deterministic]
             └─plan──> 66 slots: 7 brief seeds, 15 scenario seeds, 44 signal-planned (6 reserves)  [deterministic, seeded]
                  └─generate──> one LLM call per slot (plan-first JSON)                    [LLM]
                       └─validate──> 14 deterministic checks ──fail──> 1 repair turn         [deterministic]
                            │                              └─"anchor can't support it"─> fallback anchor
                            └─dedup + reserves ──> out/dataset.jsonl
                                 └─judge──> blind A/B/C, rubric + checklist, silence audit, corruptions, stability  [LLM, 179 calls]
                                      └─report──> out/eval_summary.md                       [deterministic]
```

**1. Snapshot and ingest.** The page draws clause numbers with CSS counters: Part B, Part I renders the
refund-fee clause as "3(d)", but the Terms' own cross-references call it "clause 3.4". `annotate.js` records
every list item's rendered marker in the browser, so the parser can rebuild both. Clause IDs are
Part-qualified (`B.I.3.4`, alias `B.I.3(d)`; `A.16.1(c)`; `A.DEF.chargeback`) because the same number means
different things in different Parts: `A.3.4` is daily reconciliation, `B.I.3.4` is "fees payable even after a
refund". Tables, paragraph-level `(i)/(a)` items, clauses split by `<br><br>`, and the one out-of-sequence
number in the source (Part A prints "14.1.1" after 14.10) are handled and pinned by tests.

**2. Plan.** Slots come from three sources (`provenance.origin`): the brief's seed questions re-grounded in the
current Terms; hand-specified scenario seeds for cross-Part B/C cases (`config/scenarios.yaml`); and anchors
ranked by deterministic signals (numbers and prohibitions for A, conditionals for B, discretion, external
references and money holds without a duration for C), weighted toward topics a fintech engineering team
actually asks about. Parts that don't apply to an Indian merchant (Part IB: merchants based outside India;
SNRR accounts) are never signal-planned anchors; one scenario seed anchors on Part IB on purpose, to test that
scope gap. Each slot's clause context is fixed at plan time: anchors, the Part's
scope clause, cross-references, the section neighbourhood, and for C the **near misses** (other money-hold
powers and clauses that do carry a duration), because "the Terms are silent" is a claim about the whole document.

**3. Generate.** One call per slot. The model must first apply the category test to the anchor
(`category_fit`); refusing is allowed and sends the slot to a fallback anchor instead of forcing a fake B or C.
Then: scenario, question, citations with verbatim quotes, the category block, the response.

**4. Validate.** Deterministic checks, each targeting a failure that would make a compliance assistant
dangerous: every cited clause exists and was in the context; every quote is a verbatim span of the cited
clause; every clause number written in prose names its Part, exists and is cited; every number in the answer
appears in a cited clause or the question; the anchor is cited; A doesn't ask, B asks exactly one non-generic
question with branches resting on different clauses, C says the Terms leave it open, names its near misses and
doesn't overclaim; questions don't parrot clause text or use the Terms' defined vocabulary; near-duplicates are
dropped within a category. A failing example gets one repair turn with the validator report, then is rejected.

**5. Judge.** A different model from the generator (Sonnet 5.5 judging Opus 5.5), four passes:
- a **blind** A/B/C call from the question and a label-neutral clause context (no answer, no label, no gold citations);
- a **rubric** pass: five 1-5 dimensions with anchored descriptions and reasoning written before each score, a
  yes/no checklist per category, hard flags, the most serious issue with a severity, and any clause the example
  should have used (the judge also gets a whole-document search on the question, so it can see what the author missed);
- a **silence audit**: every "the Terms don't say X" claim is checked against the full Terms, not the window;
- **calibration**: 31 corrupted copies of shipped examples across 10 defect types (from an easy cross-Part
  citation swap to a neighbouring-clause swap and a single "may" hardened into "will"), the same detection
  predicates run on the 60 clean originals as a false-positive control, and 12 examples re-judged for stability.

Before the judge ran, two review agents read all 60 examples against the clause text and committed the defects
they expected (analysis/predictions.md, commit `e0ccc3b`); the summary scores the judge against them.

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
| `messages` | ready-to-train chat format: system, user, assistant |
| `source` | URL, effective date, capture time, wording and parse hashes |
| `provenance` | origin, slot, anchors, the exact context clause IDs, generator model/backend/seed/request hash/prompt hash, attempts |
| `validation` | every deterministic check with pass/fail and detail |
| `notes` | seed re-grounding notes |

## The assignment's seed questions against today's Terms

The brief warned the Terms had changed. They had, enough to move one seed to a different category:

| seed | brief says | current Terms | label |
|---|---|---|---|
| A1 fee on refund | Part A, 3.4 | **Part B, Part I, 3.4** (rendered 3(d)); Part A 3.4 is now reconciliation | A |
| A2 uncaptured UPI | Part A, 3.5 | Part B, Part I, 3.5: only payments *late authorized* and not captured; Razorpay *may* auto-refund within five days | A (scope narrowed) |
| B1 unauthorised card use | Part A, 4.1 | Part B, Part I, 4.1, in addition to Part A 16 | B |
| B2 fraud already settled | 4.2 / 4.3 / 4.5 | same numbers, Part B, Part I; one question kept (chargeback raised?), 4.5 treated as holding either way | B |
| C1 real-money gaming | Section 9, Letter of Undertaking | **LoU gone.** Part A 14.10 prohibits real money online gaming (Promotion and Regulation of Online Gaming Act, 2025); 17(xiv) lists gaming | **C -> A** |
| C2 hold after suspension | Clause 16.1 | still no maximum for suspension; the 120-day periods (Part B, Part I 2.4 and 9.2.5(b)) cover termination and reserves only | C |

The brief's third CTO question ("let users collect payments via our platform") is included as a B seed. The blind
judge called A2, B2 and the CTO question C; section 0 of the eval summary shows why, and A2's generator recorded the
same objection (worst example #2).

## Determinism and seeds

| stage | deterministic? | how |
|---|---|---|
| the live Terms page | **no** | Razorpay can edit it at any time; `ingest` compares every capture with the pins below and reports drift clause by clause |
| snapshot | pinned | `snapshot.lock.json`: `page_text_sha256` (wording), `parse_sha256` (parser output), `annotated_html_sha256` (markup), `annotate_js_sha256` (script) |
| ingest, signals, near misses | yes | pure functions of the snapshot |
| plan | yes, seeded | `random.Random(seed)` for score jitter; persona and style rotation seeded by `sha256(seed:persona:cat)` and `sha256(seed:style:cat)` |
| generation, judging | **no** (LLM) | made reproducible by a content-addressed cache: key = sha256(model, system, messages, temperature, max_tokens, seed); `--backend replay` rebuilds outputs byte-for-byte |
| validators, dedup, corruptions, v1.1 checks, report | yes | corruptions and the stability sample are seeded by `sha256(seed:corruptions)` / `sha256(seed:stability)`; the v1.1 `dissent_gate` reads the cached blind call |
| batch sharding (which requests share a worker) | yes | seeded shuffle under shard constraints; it changes who answered, never a cache key |

Global seed: `20261125` (`config/pipeline.yaml`). Per-request seeds: `sha256(seed:generate:slot:anchors:attempt)`,
`sha256(seed:rubric:example:tag)`, `sha256(seed:blind:example:tag)`, `sha256(seed:silence:batch)`, all mod 2^31. The Anthropic API takes no
seed, so the seed only enters the cache key and the record; OpenAI receives it (documented as best-effort).
Hosted models aren't bitwise reproducible even at temperature 0, which is why reproducibility comes from the cache, not from sampling settings.

## How the shipped run was executed (read this)

The build environment had no API key, so the shipped run used `--backend batch`: the pipeline wrote each
LLM request to a file (also exportable as Anthropic Message Batches JSONL: `python -m rtq batch-export`), and
fresh Claude agents fulfilled them, **Claude Opus 5.5** as the generator and **Claude Sonnet 5.5** as the judge.
Workers received only opaque `system`+`messages` files (no IDs, labels or purposes) under a strict contract
([`scripts/WORKER_PROMPT.md`](scripts/WORKER_PROMPT.md), [`scripts/BATCH_WORKER.md`](scripts/BATCH_WORKER.md)).
Every call is recorded in `out/llm_manifest_*.jsonl` (request hash -> response hash, model, worker,
time, `sampling_enforced: false`), and the response cache is committed. Judge outputs are checked before use:
one silence-audit worker answered the wrong claim IDs, the check rejected it (kept in `out/quarantine/`), and
the batch was re-run. Consequences: temperature and seed were
requested but not enforced; requests in one shard (about 5) share an agent's context. The judge is a different
model from the generator but from the same vendor. One command with an API key re-runs everything live.

## Why Razorpay's text is not in this repo

The Terms are Razorpay's copyrighted text. The repo commits hashes that pin the exact snapshot, a clause
catalog with IDs, labels and signals but no text, and short verbatim quotes inside dataset citations.
`python -m rtq snapshot` fetches the page and `ingest` checks it against the pins.

## Repository layout

```
config/pipeline.yaml      seed, models, budgets, thresholds          config/scenarios.yaml  scenario seeds
prompts/                  generator, assistant, judge prompts        scripts/               batch worker protocol
src/rtq/annotate.js       in-browser clause-marker capture           src/rtq/parse.py       HTML -> clause tree
src/rtq/signals.py        signal mining, TF-IDF                      src/rtq/plan.py        seeded slot plan
src/rtq/context.py        clause context per slot                    src/rtq/generate.py    generate/repair/re-anchor
src/rtq/validate.py       deterministic checks                       src/rtq/judge.py       judge passes, corruptions
src/rtq/llm.py            cache + anthropic/openai/batch/replay      src/rtq/report.py      eval summary
data/snapshot/            lock + capture metadata (no Terms text)    data/clause_catalog.jsonl  IDs, labels, signals
out/                      plan, dataset, rejected, judgments, manifests, eval summary
.cache/llm/responses/     committed response cache (replay)          analysis/              worst 3, limitations,
src/rtq/audit_v11.py      the worst-3 fixes, run on shipped data                                 calibration, reviews
```

## How this was built

Each stage was reviewed by two independent agents before moving on: an adversarial reviewer (find what's
wrong, reproduce it) and an advisor (strategy, what a grader will look for). The reviews changed the build
materially: they caught roman numerals past 39, a swallowed clause and wrong nesting in the parser; a number
regex that missed "one hundred and twenty (120) days" (which would have made C answers about holds false);
Part IB anchors that don't apply to an Indian merchant; validator false positives and negatives (reproduced,
now regression tests); corruption copies the judge could recognise from a run tag; judge context that
couldn't see clauses the author missed, or leaked the label to the blind pass; and a report that counted
corrupted copies in the checklist statistics. The defects the reviewers expected were committed before the judge
ran, so the evaluation could be scored against them rather than read after the fact.

The code, prompts and analysis were written with Claude (Opus 5.5) as a coding agent, which the brief allows; the
reviewers were separate agents that hadn't seen the work being produced.

## Limitations

The full list, with what v2 changes, is in [`analysis/limitations.md`](analysis/limitations.md). The ones that
matter most:

- **B needs a redesign**, not more samples: a "decisive fact" must change the answer, which v1 never tested.
- **Gap claims were checked locally**: generation only verified "the Terms don't say" against the clause window;
  the full-document audit found 4 examples where that was false.
- **The validators were tuned on the data they pass**, with no held-out set (analysis/validator_calibration.md).
- **Surface cues leak the label**: response length barely overlaps across categories, and every C answer escalates.
- **Sampling wasn't enforced**: agents fulfilled the requests, so temperature and seed were recorded, not applied,
  and the judge shares a vendor with the generator. One command with an API key re-runs it as independent calls.
- **No human labels yet**: `analysis/human_audit.csv` holds 15 seeded examples for a lawyer to mark.
