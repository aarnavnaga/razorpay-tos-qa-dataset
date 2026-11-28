# Razorpay Terms Q&A dataset

A training dataset for an AI assistant that answers an engineering team's questions about the
[Razorpay Terms of Use](https://razorpay.com/terms). For every question, the assistant has to pick the right move:

- **A:** answer it and cite the clause;
- **B:** ask one specific question, when the answer depends on a fact the user hasn't given;
- **C:** say honestly that the Terms don't settle it.

**Video (2 minutes):** VIDEO_LINK_HERE

| what | where |
|---|---|
| the dataset: 54 examples (20 A, 17 B, 17 C) | [`dataset.jsonl`](dataset.jsonl) |
| the evaluation: scoring dimensions, results (39 of 54 pass every check), the three worst examples and how to fix them | [`eval_summary.md`](eval_summary.md) |
| the script that generates the dataset | [`pipeline/generate_dataset.sh`](pipeline/generate_dataset.sh) |
| the script that evaluates it | [`pipeline/evaluate_dataset.sh`](pipeline/evaluate_dataset.sh) |
| the code behind both | `pipeline/src/rtq/`, with prompts in `pipeline/prompts/`, settings in `pipeline/config/` and 36 tests in `pipeline/tests/` |
| inputs the code reads | `pipeline/data/` (hashes pinning my copy of the Terms, and the first pass's kept examples), `pipeline/analysis/` (my hand review of the examples and the worst three) and `pipeline/.cache/llm/` (the saved model responses, which make both scripts replay exactly) |

## Setup

You need Python 3.10 or newer.

```bash
cd pipeline
pip install -e ".[dev,snapshot,anthropic]"
python -m playwright install chromium
```

Razorpay's Terms aren't included, since the text is theirs. The first run downloads the page with a headless
browser, so you need a network connection the first time.

## Run

There are two ways to run it.

**Make a new dataset.** Give a live model (set `ANTHROPIC_API_KEY`) and a new seed:

```bash
cd pipeline
./generate_dataset.sh anthropic 42                            # writes ../dataset_seed42.jsonl
./evaluate_dataset.sh anthropic ../dataset_seed42.jsonl       # writes ../eval_summary_seed42.md
```

Every new seed is a new run: a new plan, new personas and writing styles, and new model calls, so you get new
questions and answers. The clauses they cover change less, because the planner picks the clauses that fit each
category best and the 22 fixed scenarios (including the brief's own questions) always run.

The grader needs only a JSONL file and the Terms, so it can grade any dataset, not just one this pipeline made. My
hand review (the confirmed defects and the worst three in `pipeline/analysis/`) is used only when the file is the one I
reviewed, checked by its sha256. For any other file, the summary lists the judge's three lowest-scoring examples where
the hand-written worst three would be.

**Rebuild the dataset I submitted.** No arguments, no API key:

```bash
cd pipeline
./generate_dataset.sh     # rebuilds ../dataset.jsonl
./evaluate_dataset.sh     # rebuilds ../eval_summary.md
python -m pytest -q       # the 36 tests
```

This makes no model calls. The 364 model responses from my run (one per call) are saved in `.cache/llm/`, under a
hash of the exact request that produced each one, and the scripts read them back. The output matches the submitted
files byte for byte, which is how you can check that this code produced this dataset without paying for a single
call. Each script takes under a minute. If you run only `./evaluate_dataset.sh`, the summary leaves out one paragraph,
what the pre-ship retry did, because that needs generation's record of which round each example passed.

A fresh run saves its responses the same way, so running the same seed again replays it, and only a new seed makes
new calls.

## How the dataset is generated: `generate_dataset.sh`

| step | command | what happens | writes (in `pipeline/`) |
|---|---|---|---|
| 1. Download | `python -m rtq snapshot` | Headless Chromium opens razorpay.com/terms and records each clause number the way the page shows it ("3(d)"), not just the way the Terms cite it ("3.4"). | `data/snapshot/` |
| 2. Parse | `python -m rtq ingest` | The page becomes 560 clauses. Each ID includes its Part, because `A.3.4` (daily reconciliation) and `B.I.3.4` (fees after a refund) are different rules. The copy is checked against my pinned hashes, and the run stops if Razorpay has changed the page. | `data/derived/clauses.jsonl` |
| 3. Plan | `python -m rtq plan` | Picks 66 example slots: the brief's 7 seed questions, 15 hand-written scenarios, and 44 clauses ranked by what they contain (numbers and prohibitions suit A, conditions suit B, discretion and references to outside rules suit C). Each slot gets a category, an anchor clause, the clauses the writer may see, and a persona and writing style. | `out/plan.jsonl` |
| 4. Write | `python -m rtq generate` | For each slot, Claude Opus 5.5 first checks that the category fits the clause (if not, the slot moves to a backup clause), then writes the example as JSON: question, answer, cited quotes, and the B or C block. | |
| 5. Check in code | (part of `generate`) | Every quote must appear word for word in the clause it cites; every clause must exist and be one the writer saw; every number must appear in a cited clause or the question; A asks nothing; B asks exactly one question and cites each outcome. A failure gets one repair turn with the error list, then is dropped. | |
| 6. Re-check before shipping | (part of `generate`) | Two more Opus calls per example. One labels it A, B or C from the question and clauses alone, and must match. The other tests every "the Terms don't say" claim against the whole document, and must find none answered elsewhere. A failure gets one retry, then is dropped; the brief's own seed questions always ship, with any objection noted. | `out/dataset.jsonl`, copied to `../dataset.jsonl` |

Step 6 is a filter on what goes into the dataset, not the evaluation: the evaluation below uses a different model.
The dataset is built in two passes. The second pass keeps the first pass's 26 clean examples unchanged
(`pipeline/data/first_pass/`) and rewrites the slots listed in `pipeline/analysis/v11_redo.json`, which gave the
other 28. The committed run made 69 writing calls and 91 re-check calls.

## How the dataset is evaluated: `evaluate_dataset.sh`

| step | command | what happens | writes (in `pipeline/`) |
|---|---|---|---|
| 7. Judge | `python -m rtq judge` | Claude Sonnet 5.5, a different model from the writer, judges every example: five scores from 1 to 5 plus a checklist and flags, a blind A/B/C label from the question and clauses alone, and a check of every "the Terms don't say" claim against the whole document. To test the judge itself, it also scores 50 deliberately broken copies and judges 21 examples twice. | `out/judgments.jsonl` |
| 8. Report | `python -m rtq report` | Turns the judgments into the evaluation summary, and marks each example clean or flagged. | `out/eval_summary.md`, copied to `../eval_summary.md`; `out/quality.jsonl` |

The input is one JSONL file (`../dataset.jsonl` unless you pass another) plus the Terms, which the judge treats as
ground truth.

The committed run made 204 judge calls. The scoring dimensions, the pass rule and the results are in
[`eval_summary.md`](eval_summary.md).

## The output: `dataset.jsonl`

Each line is one JSON object: an engineer's question with its answer key attached. The fields are what a compliance
assistant needs to get right:

- **proof for every claim:** the clause, with its exact words;
- **which version of the Terms it was true for:** a fingerprint of every clause it quotes;
- **for B, what to ask:** and what each answer changes;
- **for C, what is still useful:** what is known, who can settle the rest, and what to do meanwhile;
- **when to bring in a person:** a risk level and an escalation flag.

Here is a real record, `rtq-A-001`, trimmed down:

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
I pinned both.

| output | deterministic? | why |
|---|---|---|
| the Terms page | **no** | Razorpay can edit it at any time. My capture (26 November 2026) is pinned by hashes in `pipeline/data/snapshot/snapshot.lock.json`. If the live page has changed, step 2 stops and lists the changed clauses, because an example citing a changed clause may no longer be true. |
| the parsed clauses | yes | a pure function of the captured page |
| the plan | yes | driven by the seeds below |
| the examples, the re-checks, the judge's scores | **no**, on a fresh run | A hosted model can answer the same request differently, even at temperature 0. So every response is saved under a hash of its request, and a replay reads those files back. That is what makes the rerun exact, not the sampling settings. |
| the code checks and the evaluation summary | yes | code over the files above |

The committed run used no API key. Each model request was written to a file and answered by a Claude agent on my
plan (Opus 5.5 for writing and re-checking, Sonnet 5.5 for judging). So temperature and seed were recorded but not
enforced, and requests answered by the same agent (up to 5) shared its context.

## Seeds

There is one global seed, `20261125`, in [`pipeline/config/pipeline.yaml`](pipeline/config/pipeline.yaml). A fresh
run replaces it with the seed you pass. Every other seed is derived from it by hashing (`sha256` of the parts, mod 2^31).

| where | seed | what it decides |
|---|---|---|
| planning (`pipeline/src/rtq/plan.py`) | `20261125`, or the seed you pass to `generate_dataset.sh` | the small random tie-break when ranking candidate clauses |
| | `sha256(seed:persona:<category>)`, `sha256(seed:style:<category>)` | which persona and writing style each question gets |
| | `sha256(seed:target_words:<slot>)` | the target answer length for each example written in this run |
| writing (`pipeline/src/rtq/generate.py`) | `sha256(seed:generate:<slot>:<anchor clauses>:<attempt>)` | the seed sent with each writing request |
| judging (`pipeline/src/rtq/judge.py`) | `sha256(seed:rubric:<example>:<tag>)`, `sha256(seed:blind:<example>:<tag>)`, `sha256(seed:silence:<first claim>)` | the seed sent with each judge request; the step-6 re-checks use the same ones with the tag `gate-<round>` |
| judge testing (`pipeline/src/rtq/judge.py`) | `sha256(seed:corruptions)`, `sha256(seed:stability)` | which examples get deliberately broken copies, and which get judged twice |

The Anthropic API doesn't take a seed, so for Claude calls the seed only becomes part of the cache key and the saved
record. The order in which requests were split between agents comes from the request count, not the seed; it never
changes what a request asks.
