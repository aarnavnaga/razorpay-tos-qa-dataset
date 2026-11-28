# Razorpay Terms Q&A dataset

This repo builds a training dataset for an AI assistant that answers an engineering team's questions about the
[Razorpay Terms of Use](https://razorpay.com/terms). For every question, the assistant has to pick the right move:

- **A:** answer it and cite the clause;
- **B:** ask one specific question, when the answer depends on a fact the user hasn't given;
- **C:** say honestly that the Terms don't settle it.

| what | where |
|---|---|
| the dataset: 54 examples (20 A, 17 B, 17 C) | [`out/dataset.jsonl`](out/dataset.jsonl) |
| the script | [`run_pipeline.sh`](run_pipeline.sh), which runs the code in [`src/rtq/`](src/rtq/) |
| the evaluation: what each model does, how the judge scores, how good the dataset is | [`out/eval_summary.md`](out/eval_summary.md) |
| the three worst examples | [`analysis/worst3.md`](analysis/worst3.md) |
| every field explained, and the pipeline in depth | [`docs/schema.md`](docs/schema.md), [`docs/pipeline.md`](docs/pipeline.md) |

## Setup

You need Python 3.10 or newer.

```bash
git clone https://github.com/aarnavnaga/razorpay-tos-qa-dataset
cd razorpay-tos-qa-dataset
pip install -e ".[dev,snapshot,anthropic]"
python -m playwright install chromium
```

Razorpay's Terms aren't stored in this repo, since the text is theirs. The first run downloads the page with a
headless browser, so you need a network connection the first time.

## Run

```bash
./run_pipeline.sh
```

This runs every step in order and takes under a minute. It doesn't call any model. Instead it replays the model
responses saved in `.cache/llm/`, and rebuilds the same plan, dataset, judgments and evaluation summary that are
committed here, byte for byte.

To run one step at a time:

| command | what it does | writes |
|---|---|---|
| `python -m rtq snapshot` | downloads razorpay.com/terms with headless Chromium | `data/snapshot/` |
| `python -m rtq ingest` | splits the page into 560 clauses and checks it against the version I pinned | `data/derived/` |
| `python -m rtq plan` | decides, for each example, its category, the clause it's about, and which clauses the model gets to see | `out/plan.jsonl` |
| `python -m rtq generate` | writes each example with Claude Opus 5.5 and checks it in code. Before an example ships, separate Opus calls re-check its category and any "the Terms don't say" claims | `out/dataset.jsonl` |
| `python -m rtq judge` | scores every example with Claude Sonnet 5.5 | `out/judgments.jsonl` |
| `python -m rtq report` | turns the scores into the evaluation summary, plus a longer diagnostic report | `out/eval_summary.md`, `out/eval_details.md` |
| `python -m pytest` | runs the 35 tests | |

To generate new examples instead of replaying, set `ANTHROPIC_API_KEY` and run `./run_pipeline.sh anthropic`.
That makes real model calls, so the examples and the scores will differ from the committed ones.

Two optional extras:

- **No network?** `python -m pytest` still runs 31 of the 35 tests; the other 4 need the downloaded Terms.
- **Training file of the clean examples only:** `python -m rtq export --format rag --split clean` writes the
  39 examples that pass every check, with the relevant clauses included in each, to `out/export/`.

## The dataset and its schema

Each line of `out/dataset.jsonl` is one question with its answer key attached. I designed the fields around what
a compliance assistant has to get right:

- **Proof for every claim.** Each answer cites the clause with its exact words, so nothing rests on the model's
  memory.
- **Which version of the Terms it was true for.** Razorpay edits the page, so every citation carries a
  fingerprint of the clause it quotes.
- **For B, what to ask and why it matters.** The question back, where the user can find the answer, and what the
  outcome is for each possible answer.
- **For C, what is still useful.** What the Terms do say, what they don't, who can settle it, and what to do
  meanwhile.
- **When to bring in a person.** A risk level and an escalation flag.
- **A paper trail.** Enough to trace any example back to the exact clauses and model request that produced it.

Here is a real record, `rtq-A-001`, trimmed down, with a note on each field:

```
{
  "id": "rtq-A-001",
  "category": "A_clear_answer",                  # A, B or C
  "expected_behavior": "answer_with_citation",   # what the assistant should do for this category
  "question": "We refunded a customer their full payment. Do we still have to pay Razorpay their processing fee?",
  "asker": {"persona": ..., "style": ...},       # who is asking, and in what tone
  "topics": ["fees", "refunds"],

  "gold": {                                      # the answer key
    "short_answer": "Yes, Razorpay PA fees remain payable even on fully refunded transactions.",
    "response": "Yes. Razorpay PA's fee stays payable on that payment even though ...",   # the full ideal reply
    "citations": [{                              # the proof, one entry per claim
      "clause_id": "B.I.3.4",                    # which clause; the Part is part of the ID
      "shown_as": "3(d)",                        # how the website numbers it
      "quote": "Razorpay PA fees shall always be applicable and payable by You on each Transaction irrespective of whether You have refunded the same to Your customer",
      "role": "primary",                         # the main proof, a supporting detail, or an exception that narrows it
      "supports": "fee payable even after full refund",   # which claim in the answer this quote backs
      "clause_sha256": "fd3527..."               # fingerprint of the clause: if Razorpay edits it, this row is out of date
    }],
    "confidence": "high", "risk_level": "low", "escalate_to_human": false
  },

  "messages": [...],     # the same exchange in the chat format a fine-tuning run reads
  "source": {...},       # which copy of the Terms it came from, and when it was downloaded
  "provenance": {...},   # how it was made: the clauses the model saw, the model, the request
  "validation": {...},   # the result of each code check, e.g. "quotes_verbatim": passed
  "notes": ...           # anything unusual, in plain English
}
```

B and C examples add the fields their behaviour needs:

- **`clarification` (B):** the one question to ask, the missing fact, where to find it, what holds either way,
  and `branches`, the outcome for each possible answer with its own citations. In `rtq-B-010`, the question is
  "were these orders prepaid or cash on delivery?": prepaid means the ₹1.8L isn't recoverable, and COD means it
  can be claimed if Razorpay's conditions are met.
- **`followup` (B):** the user's reply ("they're all COD"), which branch it picks, and the resolved answer.
- **`ambiguity` (C):** what kind of gap it is, what is known (cited), what is unknown, the clauses that look like
  answers but aren't, who can resolve it, and what to do in the meantime. In `rtq-C-001`, the Terms let Razorpay
  suspend settlements but set no maximum, and the 120-day periods elsewhere cover termination and reserves, not
  suspension.

[`docs/schema.md`](docs/schema.md) describes every field.

**How good it is.** 39 of the 54 examples pass every check: the judge passes them, a blind re-classification
agrees with the label, and reading them against the clause text found no defect. That's 16 of 20 A, 8 of 17 B
and 15 of 17 C. B is the weak spot, because its branches sometimes claim more than the Terms say.
[`out/quality.jsonl`](out/quality.jsonl) tags every example, so you can drop the flagged ones before training.
The full evaluation, including how far the judge itself can be trusted, is in
[`out/eval_summary.md`](out/eval_summary.md).

## The pipeline

Six stages, each a command that writes files the next one reads:

1. **Snapshot.** Playwright downloads the page and records each clause number the way the page shows it
   ("3(d)"), alongside the way the Terms cite it ("3.4").
2. **Ingest.** The page becomes 560 clauses whose IDs include the Part, because `A.3.4` (daily reconciliation)
   and `B.I.3.4` (fees after a refund) are different clauses. The result is pinned by hash.
3. **Plan.** Each example gets a category, the clause it's about, and the clauses the model may see. The brief's
   seed questions are included, re-checked against today's Terms. Two changed category: uncaptured UPI is now C
   and real-money gaming is now A (section 5 of the evaluation summary).
4. **Generate.** Claude Opus 5.5 writes each example, and may refuse a category the clause can't support. Code,
   not a model, then checks that every quote is verbatim, every clause exists and every number appears in the
   cited text or the question; a failure gets one repair try. Before an example ships, separate Opus calls re-classify it blind
   and test each "the Terms don't say" claim against the whole document.
5. **Judge.** Claude Sonnet 5.5, a different model, does four things:
   - scores each example on five dimensions plus a checklist;
   - re-classifies it blind;
   - checks its gap claims against the whole document;
   - is tested on 50 deliberately broken copies, and judges 21 examples a second time to check it is consistent.
6. **Report.** Writes the evaluation summary and the full diagnostics.

The design choices that matter most:

- **Code checks before model checks,** because they are cheap and certain.
- **A different model judges** from the one that writes.
- **Every model response is cached,** so the whole run reproduces.

Section 1 of [`out/eval_summary.md`](out/eval_summary.md) lists every model call: what it sees, what it returns,
how many calls it made and what it measured in this run. [`docs/pipeline.md`](docs/pipeline.md) covers each stage in
depth, plus how the committed run was executed.

## What's deterministic, and what isn't

Everything the code does on its own is deterministic. Two things aren't: the model calls, and Razorpay's website.
I pinned both.

| output | deterministic? | why |
|---|---|---|
| the Terms page | **no** | Razorpay can edit it at any time. My capture (26 November 2026) is pinned by hashes of its text and its parse in `data/snapshot/snapshot.lock.json`. If the live page has changed, `ingest` stops and lists the changed clauses, because an example that cites a changed clause may no longer be true. |
| the parsed clauses | yes | a pure function of the captured page |
| the plan | yes | driven by the seeds below |
| the examples, the pre-ship check, the judge's scores | **no**, on a fresh run | A hosted model can answer the same request differently, even at temperature 0. So every response is saved under a hash of its request, and a replay reads those files back. That is what makes the rerun exact, not the sampling settings. |
| the code checks and the evaluation summary | yes | code over the files above |

**How the committed run was made.** I didn't use an API key. The pipeline wrote each model request to a file, and
a Claude agent running on my plan answered it: Opus 5.5 for writing and checking examples, Sonnet 5.5 for
judging. That has two consequences:

- temperature and seed were recorded in each request but not enforced;
- requests answered by the same agent (up to 5 at a time) shared its context.

Every call is listed in `out/llm_manifest_generate.jsonl`, `out/llm_manifest_gate.jsonl` and
`out/llm_manifest_judge.jsonl`.

## Seeds

There is one global seed, `20261125`, in [`config/pipeline.yaml`](config/pipeline.yaml). Every other seed is
derived from it by hashing (`sha256` of the parts, mod 2^31), so changing it changes the whole plan.

| where | seed | what it decides |
|---|---|---|
| planning (`src/rtq/plan.py`) | `20261125` | the small random tie-break when ranking candidate clauses for each example |
| | `sha256(seed:persona:<category>)` and `sha256(seed:style:<category>)` | which engineer persona and writing style each question gets |
| | `sha256(seed:target_words:<slot>)` | the target answer length for each regenerated example |
| writing examples (`src/rtq/generate.py`) | `sha256(seed:generate:<slot>:<anchor clauses>:<attempt>)` | the seed sent with each generation request |
| judging (`src/rtq/judge.py`) | `sha256(seed:rubric:<example>:<tag>)`, `sha256(seed:blind:<example>:<tag>)`, `sha256(seed:silence:<first claim>)` | the seed sent with each judge request; the pre-ship check uses the same ones with the tag `gate-<round>` |
| judge calibration (`src/rtq/judge.py`) | `sha256(seed:corruptions)` and `sha256(seed:stability)` | which examples get deliberately broken copies, and which get judged a second time |

A few things to know about these:

- **Claude ignores the seed.** The Anthropic API doesn't take one, so for Claude calls the seed only becomes part
  of the cache key and the saved record. The OpenAI backend does send it.
- **The human-audit sample** in `analysis/human_audit.csv` was drawn once, from `sha256(seed:human_audit:v1.1)`,
  and committed.
- **Batch splitting isn't seeded.** How requests were divided between agents depends on the number of requests,
  not on the seed. It never changes what a request asks, only which requests shared an agent.
