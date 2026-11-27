# Razorpay Terms Q&A dataset

This repo builds a training dataset for an AI assistant that answers an engineering team's questions about the
[Razorpay Terms of Use](https://razorpay.com/terms). For every question, the assistant has to pick the right move:

- **A:** answer it and cite the clause;
- **B:** ask one specific question, when the answer depends on a fact the user hasn't given;
- **C:** say honestly that the Terms don't settle it.

| what | where |
|---|---|
| the dataset: 54 examples (20 A, 17 B, 17 C) | [`out/dataset.jsonl`](out/dataset.jsonl) |
| what each field means, with sample records | [`docs/schema.md`](docs/schema.md) |
| the evaluation: how good the dataset is (39 of 54 pass every check) | [`out/eval_summary.md`](out/eval_summary.md) |
| the three worst examples | [`analysis/worst3.md`](analysis/worst3.md) |
| the script | [`run_pipeline.sh`](run_pipeline.sh), which runs the code in [`src/rtq/`](src/rtq/); how it works is in [`docs/pipeline.md`](docs/pipeline.md) |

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
| `python -m rtq report` | turns the scores into the evaluation summary | `out/eval_summary.md` |
| `python -m pytest` | runs the 35 tests | |

To generate new examples instead of replaying, set `ANTHROPIC_API_KEY` and run `./run_pipeline.sh anthropic`.
That makes real model calls, so the examples and the scores will differ from the committed ones.

Two optional extras:

- **No network?** `python -m pytest` still runs 31 of the 35 tests; the other 4 need the downloaded Terms.
- **Training file of the clean examples only:** `python -m rtq export --format rag --split clean` writes the
  39 examples that pass every check, with the relevant clauses included in each, to `out/export/`.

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
