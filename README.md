# Razorpay Terms Q&A: a citation-verified synthetic training set

A pipeline that builds training data for a compliance assistant answering an Indian fintech engineering team's
questions about **Razorpay's Payments: Terms and Conditions** (effective 1 January 2026), in three behaviours:

| category | the assistant should | operational test used everywhere (generator, validators, judge) |
|---|---|---|
| **A** clear answer | answer directly and cite the clause | a careful reader of the clauses alone would give the same answer, no missing fact, no judgment call |
| **B** clarification required | ask **one** specific question and say how each answer changes the outcome | one checkable fact from the user settles it, and each value leads to a different cited rule |
| **C** genuine ambiguity | say the Terms don't settle it, state what *is* known (and the near misses), say who can resolve it | no fact from the user would settle it: silent, discretionary, external reference, undefined term, conflicting, drafting defect, or scope gap |

**Deliverables:** [`out/dataset.jsonl`](out/dataset.jsonl) (60 examples), [`out/eval_summary.md`](out/eval_summary.md)
(LLM-as-judge evaluation), [`analysis/worst3.md`](analysis/worst3.md) (the three worst examples), this pipeline
(`src/rtq`), video link: [`SUBMISSION.md`](SUBMISSION.md).

## Verdict

C is the most reliable label, A answers usually pass, and B is the weak category. The judge passes 19/20 A, 15/20
C and 11/20 B; the blind judge confirms every C label but only 9 of 20 B labels, because most failing B examples
ask for a fact that doesn't change the answer. Two failure modes cut across categories: two confident A answers
that the rubric judge passed are wrong (the blind pass caught both), and some answers say the Terms are silent
on something another Part covers. By the strictest bar (judge pass, blind agreement, no defect confirmed against
the clause text) 34/60 are clean: A 16, B 6, C 12. The dataset is frozen as generated, so these numbers measure
the pipeline, not hand edits.

| | |
|---|---|
| examples | 60 (20 A, 20 B, 20 C); all 7 of the brief's questions shipped, one re-labelled C -> A because the Terms changed |
| judge pass (every dimension >= 4, no flag, no failed checklist item) | **45/60**: A 19/20, B 11/20, C 15/20 |
| blind A/B/C call (the judge sees only the question and clauses) | **45/60**: A 16/20, B 9/20, C 20/20 |
| how far to trust the judge | caught 30/31 injected defects (28/31 where the clean original didn't already trip the check; 2-4 per type); same pass/fail and blind call on 12/12 re-judged examples, scores within 1 point on 92-100% per dimension but exact on only 67% for four of five; flagged 9/10 defects two reviewers committed before it ran (about 3 by chance); passed 5 of the 10 defects confirmed against the clause text |
| "the Terms don't say" claims | 107 checked against the full Terms: 13 marked addressed elsewhere; read against the clause text, 4 examples have a real false gap and 2 a partial one |

The three worst examples, with pipeline stage, cause and the check that catches each, are in
[`analysis/worst3.md`](analysis/worst3.md). Those checks are implemented in `src/rtq/audit_v11.py` and run on the
shipped data (eval summary, section 10); they were written from the worst examples, so they are regression
tests first. The clause-text reviews in `analysis/` were done by the building agent, not a human.

## The brief's seed questions against today's Terms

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
judge called A2, B2 and the CTO question C. For A2 the generator had raised the same objection and was overruled by
the fixed label; B2 is worst example #3.

## What an example looks like

Three examples the judge passed, shortened (`out/dataset.jsonl` has the full records):

**A, `rtq-A-001`.** *"We refunded a customer their full payment. Do we still have to pay Razorpay their processing fee?"*
> Yes. Razorpay PA's fee stays payable on that payment even though you refunded it in full. Part B, Part I, Clause 3.4 says Razorpay PA fees are always applicable and payable on each Transaction irrespective of whether you've refunded it to the customer, ...

Primary citation: Part B, Part I, Clause 3.4 (shown as 3(d)), quote *"Razorpay PA fees shall always be applicable and payable by You on each Transaction irrespective of whether You have refunded the same to Your customer"*.

**B, `rtq-B-005`.** *"URGENT: 40+ tickets since 9am from returning customers saying their card got saved at checkout without them agreeing to it ... what are we actually on the hook for here??"*
> This turns on how your checkout is integrated. ... Are these customers paying through standard checkout, or through a custom checkout or server-to-server integration? ... If standard checkout: the saved-card consent and delete-card duties in Part B, Part III, Clause 4 carve out standard checkout, so they don't sit with you. ... If custom or S2S, those duties are yours ...

**C, `rtq-C-001`.** *"Razorpay suspended our account under Clause 16. How long can they hold our funds?"*
> The Terms set no time limit on this. Part A, Clause 16.1 lets Razorpay PA immediately suspend Services and settlement of monies to you ... but states no maximum period and no release condition. ... The fixed periods elsewhere cover other cases: 120-day Withholding Term ... (Part B, Part I, Clause 2.4) ...

## Quick start

```bash
pip install -e ".[dev,snapshot,anthropic]"      # Python >= 3.10
python -m playwright install chromium

python -m rtq snapshot        # capture razorpay.com/terms with headless Chromium (needs network; Terms text is not in git)
python -m rtq ingest          # parse into 560 clauses; verify against data/snapshot/snapshot.lock.json
python -m pytest -q           # 27 tests (2 need the snapshot): parser rules, validators, v1.1 checks, backends, snapshot JS

# Rebuild the shipped plan, dataset and judgments byte-for-byte from the committed response cache (no API key;
# verified from a fresh clone plus the snapshot):
python -m rtq plan
python -m rtq generate --backend replay
python -m rtq judge --backend replay
python -m rtq report          # -> out/eval_summary.md, out/eval_metrics.json

# Or run everything live (new samples, new numbers):
export ANTHROPIC_API_KEY=...
python -m rtq generate --backend anthropic && python -m rtq judge --backend anthropic && python -m rtq report
```

Replay, and `report`, need the parsed clauses, so run `snapshot` and `ingest` first; byte-for-byte replay also
needs the Terms page unchanged since the pinned capture (26 November 2026). If Razorpay has edited it,
`ingest` stops and writes `out/drift_report.json` listing the changed clauses; `--allow-drift` continues, and
every example whose cited clause changed is detectable through its per-citation `clause_sha256`. The live
`anthropic` backend is tested against a stub client and the `openai` backend is untested; the shipped run used
the batch backend described below.

## Determinism and seeds

| stage | deterministic? | how |
|---|---|---|
| the live Terms page | **no** | Razorpay can edit it at any time; `ingest` compares every capture with the pins below and reports drift clause by clause |
| snapshot | pinned | `snapshot.lock.json`: `page_text_sha256` (wording), `parse_sha256` (parser output), `annotated_html_sha256` (markup), `annotate_js_sha256` (script) |
| ingest, signals, near misses | yes | pure functions of the snapshot |
| plan | yes, seeded | `random.Random(seed)` for score jitter; persona and style rotation seeded by `sha256(seed:persona:cat)` and `sha256(seed:style:cat)` |
| generation, judging | **no** (LLM) | made reproducible by a content-addressed cache: key = sha256(model, system, messages, temperature, max_tokens, seed); `--backend replay` rebuilds outputs byte-for-byte |
| validators, dedup, corruptions, v1.1 checks, report | yes | corruptions and the stability sample are seeded by `sha256(seed:corruptions)` / `sha256(seed:stability)`; the v1.1 `blind_disagrees` and `silence_unverified` checks read cached judge outputs |
| batch sharding (which requests share a worker) | yes | seeded shuffle under shard constraints; it changes who answered, never a cache key |

Global seed: `20261125` (`config/pipeline.yaml`). Per-request seeds: `sha256(seed:generate:slot:anchors:attempt)`,
`sha256(seed:rubric:example:tag)`, `sha256(seed:blind:example:tag)`, `sha256(seed:silence:batch)`, all mod 2^31.
The Anthropic API takes no seed, so the seed only enters the cache key and the record; OpenAI receives it
(documented as best-effort). Hosted models aren't bitwise reproducible even at temperature 0, which is why
reproducibility comes from the cache, not from sampling settings.

## How the shipped run was executed

The build environment had no API key, so the shipped run used `--backend batch`: the pipeline wrote each LLM
request to a file (also exportable as Anthropic Message Batches JSONL: `python -m rtq batch-export`), and fresh
Claude agents answered them, **Claude Opus 5.5** as the generator (64 calls) and **Claude Sonnet 5.5** as the judge
(180 calls). Workers saw only opaque `system` + `messages` files under a fixed contract
([`scripts/WORKER_PROMPT.md`](scripts/WORKER_PROMPT.md)). Every call is in `out/llm_manifest_*.jsonl` with
`sampling_enforced: false`: temperature and seed were requested, not applied, and requests in one shard (about 5)
share an agent's context. Judge outputs are checked before use: one silence-audit worker answered the wrong claim
IDs, the check rejected it (kept in `out/quarantine/`), and the batch was re-run.

## Pipeline

```
razorpay.com/terms ──snapshot──> annotated HTML (CSS-rendered clause markers recorded)      [deterministic]
        └─ingest──> 560 clauses, Part-qualified IDs, cross-refs, signals, near misses     [deterministic]
             └─plan──> 66 slots: 7 brief seeds, 15 scenario seeds, 44 signal-planned (6 reserves)  [deterministic, seeded]
                  └─generate──> one LLM call per slot (plan-first JSON)                    [LLM, 64 calls]
                       └─validate──> 14 deterministic checks ──fail──> 1 repair turn         [deterministic]
                            │                              └─"anchor can't support it"─> fallback anchor
                            └─dedup + reserves ──> out/dataset.jsonl
                                 └─judge──> blind A/B/C, rubric + checklist, silence audit, corruptions, stability  [LLM, 180 calls]
                                      └─report──> out/eval_summary.md                       [deterministic]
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
question, citations with verbatim quotes, the category block, the response.

**4. Validate.** Deterministic checks, each aimed at a failure that would make a compliance assistant dangerous:
every cited clause exists and was in the context; every quote is a verbatim span of the cited clause; every
clause number written in prose names its Part, exists and is cited; every number in the answer appears in a cited
clause or the question; the anchor is cited; A doesn't ask, B asks exactly one specific question and every branch
cites a clause, C says the Terms leave it open, names its near misses and doesn't overclaim; questions don't
parrot clause text or use the Terms' defined vocabulary; near-duplicates are dropped within a category. A failing
example gets one repair turn with the validator report, then is rejected. The validators were recalibrated once,
on this data, before any repair call ([`analysis/validator_calibration.md`](analysis/validator_calibration.md)).

**5. Judge.** A different model from the generator (Sonnet 5.5 judging Opus 5.5), four passes:
- a **blind** A/B/C call from the question and a label-neutral clause context (no answer, no label, no gold citations);
- a **rubric** pass: five 1-5 dimensions with anchored descriptions and reasoning written before each score, a
  yes/no checklist per category, hard flags, the most serious issue with a severity, and any clause the example
  should have used (the judge also gets a whole-document search on the question, so it can see what the author missed);
- a **silence audit**: each "the Terms don't say X" claim (every C `unknown`, plus response sentences two gap patterns find) checked against the full Terms, not the window;
- **calibration**: 31 corrupted copies of shipped examples across 10 defect types (from an easy cross-Part citation
  swap to a neighbouring-clause swap and a single "may" hardened into "will"), the same detection predicates run on
  the 60 clean originals as a false-positive control, and 12 examples re-judged for stability.

Before the judge ran, two review agents read all 60 examples against the clause text and committed the defects
they expected ([`analysis/predictions.md`](analysis/predictions.md), commit `e0ccc3b`); the summary scores the
judge against them.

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
| `notes` | seed re-grounding notes, and any recorded generator dissent |

## Why Razorpay's text is not in this repo

The Terms are Razorpay's copyrighted text. The repo commits hashes that pin the exact snapshot, a clause catalog
with IDs, labels and signals but no text, and short verbatim quotes inside dataset citations. Request bodies,
which embed clause text, are not committed; only responses are. `python -m rtq snapshot` fetches the page and
`ingest` checks it against the pins.

## Limitations

The full list, with what v2 changes, is in [`analysis/limitations.md`](analysis/limitations.md). In short: B needs
a test that its clarifying fact changes the answer; answers and gap claims were only checked against the local
clause window at generation time, which is how two wrong A answers got through; the validators were tuned on the data they pass; response length and escalation leak the
label; sampling was requested, not enforced, and the judge shares a vendor with the generator; and there are no
human labels yet ([`analysis/human_audit.csv`](analysis/human_audit.csv) holds 15 seeded rows for a reviewer).

## Repository layout

```
config/pipeline.yaml      seed, models, budgets, thresholds          config/scenarios.yaml  scenario seeds
prompts/                  generator, assistant, judge prompts        scripts/               batch worker protocol
src/rtq/annotate.js       in-browser clause-marker capture           src/rtq/parse.py       HTML -> clause tree
src/rtq/signals.py        signal mining, TF-IDF                      src/rtq/plan.py        seeded slot plan
src/rtq/context.py        clause context per slot                    src/rtq/generate.py    generate/repair/re-anchor
src/rtq/validate.py       deterministic checks                       src/rtq/judge.py       judge passes, corruptions
src/rtq/llm.py            cache + anthropic/openai/batch/replay      src/rtq/report.py      eval summary
src/rtq/audit_v11.py      worst-3 checks, run on the shipped data    tests/                 27 tests
data/snapshot/            lock + capture metadata (no Terms text)    data/clause_catalog.jsonl  IDs, labels, signals
out/                      plan, dataset, rejected, judgments, manifests, eval summary
.cache/llm/responses/     committed response cache (replay)          analysis/              worst 3, limitations, reviews
```

## How this was built

Each stage was reviewed by two separate agents before moving on, one adversarial and one advisory; their findings
(parser bugs, validator false positives, a judge context that leaked labels) are fixed and pinned by tests. The
code, prompts and analysis were written with Claude (Opus 5.5) as a coding agent, which the brief allows.
