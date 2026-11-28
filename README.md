# Razorpay Terms Q&A dataset

A training dataset for an AI assistant that answers an engineering team's questions about the
[Razorpay Terms of Use](https://razorpay.com/terms). For every question, the assistant has to pick the right move:

- **A:** answer it and cite the clause;
- **B:** ask one specific question, when the answer depends on a fact the user hasn't given;
- **C:** say honestly that the Terms don't settle it.

**Video (2 minutes):** https://youtu.be/LKDE_qj26rM

| what | where |
|---|---|
| the dataset: 54 examples (20 A, 17 B, 17 C) | [`dataset.jsonl`](dataset.jsonl) |
| the evaluation: scoring dimensions, results (39 of 54 clean after my review), the three worst examples and how to fix them | [`eval_summary.md`](eval_summary.md) |
| the script that generates a new dataset | [`pipeline/generate_dataset.sh`](pipeline/generate_dataset.sh) |
| the script that grades any dataset file | [`pipeline/evaluate_dataset.sh`](pipeline/evaluate_dataset.sh) |
| the code behind both | `pipeline/src/rtq/`, with prompts in `pipeline/prompts/`, settings and the fixed scenarios in `pipeline/config/`, the hashes that pin the Terms in `pipeline/data/snapshot/`, and 35 tests in `pipeline/tests/` (4 skip until the Terms have been downloaded) |

## Setup

You need Python 3.10 or newer.

```bash
cd pipeline
pip install -e ".[dev,snapshot]"
python -m playwright install chromium
export ANTHROPIC_API_KEY=...
```

Razorpay's Terms aren't included, since the text is theirs. The first run downloads the page with a headless
browser, so you need a network connection the first time.

## Run

```bash
cd pipeline
./generate_dataset.sh                            # a new dataset -> ../dataset_seed<seed>.jsonl
./evaluate_dataset.sh ../dataset_seed<seed>.jsonl  # grade it -> ../dataset_seed<seed>_eval.md
python -m pytest -q                              # the tests (no API key needed)
```

Each run of `generate_dataset.sh` draws a new seed and makes new model calls, so you get a new dataset: new personas
and writing styles, and new questions and answers. Pass a seed (`./generate_dataset.sh 42`) to repeat a plan. The
clauses the examples cover change less than the questions do, because the planner picks the clauses that fit each
category best and the 22 fixed scenarios (including the brief's own questions) always run. A run makes roughly
200 writing and re-check calls on Opus 5.5.

`evaluate_dataset.sh` grades any dataset file. It reads only that file and the Terms, and makes about 200 judge calls
on Sonnet 5.5. Its summary lists the judge's three lowest-scoring examples; the three worst in my
[`eval_summary.md`](eval_summary.md) come from my own read against the clause text, which no script does.

**The submitted dataset.** `dataset.jsonl` is this pipeline's output, from a run in two rounds: after evaluating the
first round, I tightened the rules and rewrote the weakest slots (28 of the 54 examples) and kept the other 26, which
the judge had passed. The plan aims for 20 per category; B and C ended at 17 after the checks dropped the examples
that failed. The model calls went through my Claude plan rather than the API (Opus 5.5 to write and re-check, Sonnet
5.5 to judge): each record's `provenance.generator.backend` is `batch`, meaning a Claude agent answered a request
file, so temperature and seeds were recorded but not enforced. `provenance.pipeline_version` gives the round: `1.0.0`
for the first, `1.1.0` for the second (the `notes` call them v1 and v1.1). Sections 1 to 4 of `eval_summary.md` are the
evaluation script's output on this file; section 5 is my hand review.

**The brief's seed questions, re-checked.** The brief warned that the Terms had changed, so I checked each seed
against the live page. Two answers changed category: the uncaptured-UPI question is now C (Part B, Part I, 3.5 now
covers only late-authorized payments, and the refund is a "may"), and the real-money-gaming question is now A (Part A,
14.10 prohibits it). The rest keep the brief's labels; where the re-check disagreed (B1, B2), the record's `notes` say
so. Each seed record's `notes` explain its call.

## How the dataset is generated: `generate_dataset.sh`

| step | command | what happens | writes (in `pipeline/`) |
|---|---|---|---|
| 1. Download | `python -m rtq snapshot` | Headless Chromium opens razorpay.com/terms and records each clause number the way the page shows it ("3(d)"), not just the way the Terms cite it ("3.4"). | `data/snapshot/` |
| 2. Parse | `python -m rtq ingest` | The page becomes 560 clauses. Each ID includes its Part, because `A.3.4` (daily reconciliation) and `B.I.3.4` (fees after a refund) are different rules. The copy is checked against my pinned hashes, and the run stops if Razorpay has changed the page. | `data/derived/clauses.jsonl` |
| 3. Plan | (part of `generate`) | Picks 66 example slots: the brief's 6 labelled seed questions plus the CTO's question, 15 hand-written scenarios, and 44 clauses ranked by what they contain (numbers and prohibitions suit A, conditions suit B, discretion and references to outside rules suit C). Each slot gets a category, an anchor clause, the clauses the writer may see, and a persona and writing style. | `out/plan.jsonl` |
| 4. Write | `python -m rtq generate` | For each slot, Claude Opus 5.5 first checks that the category fits the clause (if not, the slot moves to a backup clause), then writes the example as JSON: question, answer, cited quotes, and the B or C block. | |
| 5. Check in code | (part of `generate`) | Every quote must appear word for word in the clause it cites; every clause must exist and be one the writer saw; every number must appear in a cited clause or the question; A asks nothing; B asks exactly one question and cites each outcome. A failure gets one repair turn with the error list, then is dropped. | |
| 6. Re-check before shipping | (part of `generate`) | Two more Opus checks per example. A blind call labels it A, B or C from the question and clauses alone, and must match. An audit tests every "the Terms don't say" claim against the whole document (25 claims per call), and must find none answered elsewhere. A failure gets one retry, then is dropped; a planned slot that still fails tries its backup clauses, and reserve slots fill any category that comes up short. The brief's own seed questions always ship, with any objection noted. | `out/dataset.jsonl`, copied to `../dataset_seed<seed>.jsonl` |

Step 6 is a filter on what goes into the dataset, not the evaluation: the evaluation below uses a different model.

## How the dataset is evaluated: `evaluate_dataset.sh`

| step | command | what happens | writes (in `pipeline/`) |
|---|---|---|---|
| 7. Judge | `python -m rtq judge` | Claude Sonnet 5.5, a different model from the writer, judges every example: five scores from 1 to 5 plus a checklist and flags, a blind A/B/C label from the question and clauses alone, and a check of every "the Terms don't say" claim against the whole document. To test the judge itself, it also scores 50 deliberately broken copies and judges 21 examples twice. | `out/judgments.jsonl` |
| 8. Report | `python -m rtq report` | Turns the judgments into the evaluation summary, and marks each example clean (the judge passes it and the blind label agrees) or flagged. | `out/eval_summary.md`, copied next to the graded file as `<name>_eval.md`; `out/quality.jsonl` |

The input is one JSONL file plus the Terms, which the judge treats as ground truth. The scoring dimensions, the pass
rule and the results are in [`eval_summary.md`](eval_summary.md).

## The output: `dataset.jsonl`

Each line is one JSON object: an engineer's question with its answer key attached. The fields are what a compliance
assistant needs to get right:

- **proof for every claim:** the clause, with its exact words;
- **which version of the Terms it was true for:** a fingerprint of every clause it quotes;
- **for B, what to ask:** and what each answer changes;
- **for C, what is still useful:** what is known, who can settle the rest, and what to do meanwhile;
- **when to bring in a person:** a risk level and an escalation flag.

IDs are numbered per category, and skip the numbers of examples that were dropped. Here is a real record,
`rtq-A-001`, trimmed down:

```
{
  "id": "rtq-A-001",
  "category": "A_clear_answer",                  # A, B or C
  "expected_behavior": "answer_with_citation",   # what the assistant should do
  "question": "We refunded a customer their full payment. Do we still have to pay Razorpay their processing fee?",
  "asker": {"persona": ..., "style": ...},       # who is asking, and in what tone
  "topics": ["fees", "refunds"],

  "gold": {                                      # the answer key
    "short_answer": "Yes, Razorpay PA fees remain payable even on fully refunded transactions.",
    "response": "Yes. Razorpay PA's fee stays payable on that payment even though ...",   # the full ideal reply
    "citations": [{                              # one entry per claim
      "clause_id": "B.I.3.4",                    # which clause; the Part is part of the ID
      "shown_as": "3(d)",                        # how the website numbers it
      "quote": "Razorpay PA fees shall always be applicable and payable by You on each Transaction irrespective of whether You have refunded the same to Your customer",
      "role": "primary",                         # the main proof, a supporting detail, or an exception that narrows it
      "supports": "fee payable even after full refund",   # which claim this quote backs
      "clause_sha256": "fd3527..."               # fingerprint of the clause: if Razorpay edits it, this row is out of date
    }],
    "confidence": "high", "risk_level": "low", "escalate_to_human": false
  },

  "messages": [...],     # the same exchange in the chat format a fine-tuning run reads
  "source": {...},       # which copy of the Terms it came from, and when it was downloaded
  "provenance": {...},   # how it was made: the clauses the writer saw, the model, the request
  "validation": {...},   # the result of each code check in step 5
  "notes": ...           # anything unusual, in plain English
}
```

B and C examples add one block each:

- **`clarification` (B):** the one question to ask, the missing fact, where to find it, what holds either way, and
  `branches`, the outcome for each possible answer with its own citations. A `followup` holds the user's reply and the
  resolved answer.
- **`ambiguity` (C):** the kind of gap, what is known (cited), what is unknown, the clauses that look like answers but
  aren't, who can resolve it, and what to do in the meantime.

## What's deterministic, and what isn't

Everything the code does on its own is deterministic. Two things aren't: the model calls, and Razorpay's website.

| output | deterministic? | why |
|---|---|---|
| the Terms page | **no** | Razorpay can edit it at any time. My capture (26 November 2026) is pinned by hashes in `pipeline/data/snapshot/snapshot.lock.json`. If the live page has changed, step 2 stops, because an example citing a changed clause may no longer be true. `python -m rtq ingest --update-lock` accepts the new page. |
| the parsed clauses | yes | a pure function of the captured page |
| the plan | yes, for a given seed | the seed decides it (below); a new seed gives a new plan |
| the examples, the re-checks, the judge's scores | **no** | A hosted model can answer the same request differently, even at temperature 0, so two runs with the same seed still write different examples, and grading the same file twice can give different scores. Every call is logged in `out/llm_manifest_*.jsonl` with a hash of its exact request and of the response. |
| the code checks and the report | yes | code over the files above |

## Seeds

Generation draws a new seed for every run (or takes the one you pass). The judge uses the fixed seed `20261125` in
[`pipeline/config/pipeline.yaml`](pipeline/config/pipeline.yaml), so it picks the same examples to break and to repeat
for a given file. Every other seed is derived from one of these by hashing (`sha256` of the parts, mod 2^31).

| where | seed | what it decides |
|---|---|---|
| planning (`pipeline/src/rtq/plan.py`) | the run's seed | the small random tie-break when ranking candidate clauses |
| | `sha256(seed:persona:<category>)`, `sha256(seed:style:<category>)` | which persona and writing style each question gets |
| | `sha256(seed:target_words:<slot>)` | the target answer length for each example |
| writing (`pipeline/src/rtq/generate.py`) | `sha256(seed:generate:<slot>:<anchor clauses>:<attempt>)` | the seed sent with each writing request; the step-6 re-checks use the judging formulas below with the run's seed and the tag `gate-<round>` |
| judging (`pipeline/src/rtq/judge.py`) | `sha256(20261125:rubric:<example>:<tag>)`, `sha256(20261125:blind:<example>:<tag>)`, `sha256(20261125:silence:<first claim>)` | the seed sent with each judge request |
| judge testing (`pipeline/src/rtq/judge.py`) | `sha256(20261125:corruptions)`, `sha256(20261125:stability)` | which examples get deliberately broken copies, and which get judged twice |

The Anthropic API doesn't take a seed, so the request seeds are recorded in the call log, not enforced.
