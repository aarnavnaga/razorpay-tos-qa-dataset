# The dataset schema

Each line of [`out/dataset.jsonl`](../out/dataset.jsonl) is one example, validated by `rtq.schema.Example`
([`src/rtq/schema.py`](../src/rtq/schema.py)).

I designed it around what a compliance assistant, and the team training it, actually needs:

- proof for every claim, down to the exact words of the clause;
- a record of which version of the Terms an answer was true for;
- for B, the question to ask and how each answer changes the outcome;
- for C, what is still known and who can settle the rest;
- enough provenance to debug any example back to the request that produced it.

## What the assistant learns from

| field | holds | why it's there |
|---|---|---|
| `category`, `expected_behavior` | A, B or C, and the behaviour that follows: answer, ask, or flag | deciding which of the three to do is the core skill |
| `question`, `asker` | the engineer's message, plus the persona and writing style it was written in | real questions are messy, and the persona keeps them varied |
| `messages` | ready-to-train chat turns: system, user, assistant. B adds the user's reply and the resolved answer | what a fine-tuning run actually reads |

## The gold answer (`gold`)

| field | holds | why it's there |
|---|---|---|
| `response`, `short_answer` | the full answer, plus a one-line verdict for A | answer first, then explain |
| `citations[]` | `clause_id` (for example `B.I.3.4`), `label` (as a person would cite it), `shown_as` (as the page renders it, for example `3(d)`), a verbatim `quote`, `role`, `supports` (which claim the quote backs), `clause_sha256` | every claim can be traced to exact words, and the hash marks the row as out of date if Razorpay edits that clause |
| `clarification` (B) | the one question, the `missing_fact`, `how_to_find_it` (dashboard, contract, integration), what `holds_either_way`, `why_it_matters`, and `branches[]`, each with its own cited outcome | proves the question matters, because the answer changes with the reply |
| `followup` (B) | the user's reply, which branch it picks, and the resolved answer | teaches the whole exchange, not just the question |
| `ambiguity` (C) | the kind of gap (`silent`, `discretionary`, `external_reference`, ...), what is `known` (cited), what is `unknown`, `why_unresolvable`, `near_misses_checked`, `who_can_resolve`, `interim_posture`, `next_steps`, `external_references` | a good C answer still gives the engineer something to do today |
| `confidence`, `risk_level`, `escalate_to_human` | routing signals | so a deployed assistant can send high-stakes answers to a person |

Three of these need a word of explanation:

- **`role`** is one of `primary`, `supporting` or `limiting`. A limiting citation is an exception that narrows
  the answer, which is often the part that matters most.
- **`near_misses_checked`** lists clauses that look relevant but don't settle the question, such as other money-hold
  powers when the question is about a suspension. It teaches the model not to grab the nearest clause with a number
  in it.
- **`interim_posture`** says what to do while waiting for an answer, for example "forecast the money as an inflow
  with no date".

## The audit trail

| field | holds | why it's there |
|---|---|---|
| `source` | the URL, effective date, capture time, and hashes of the page's wording and parse | which version of the Terms the answer was true for |
| `provenance` | where the example came from (a brief seed, a scenario seed or a planned anchor), its anchor clauses, every clause the generator saw, and the model, request hash and prompt hash | reproducible and debuggable, and it powers the training export with clauses included |
| `validation` | the pass/fail result and detail of each code check (quotes verbatim, citations exist, numbers grounded, and so on) | a consumer can see what was verified instead of trusting it |
| `notes` | seed re-grounding notes, and any objection from the pre-ship check that a brief seed shipped over | the human-readable exceptions |

The quality verdict for each example (judge pass, blind agreement, any defect confirmed against the clause text)
is in a separate file, [`out/quality.jsonl`](../out/quality.jsonl), joined on `id`. Keeping it out of the record
means the dataset stays exactly as it was generated.

## What a record looks like

Shortened (the full records are in `out/dataset.jsonl`):

**A, `rtq-A-001`.** *"We refunded a customer their full payment. Do we still have to pay Razorpay their processing fee?"*
> Yes. Razorpay PA's fee stays payable on that payment even though you refunded it in full. Part B, Part I, Clause 3.4 says Razorpay PA fees are always applicable and payable on each Transaction irrespective of whether you've refunded it to the customer, ...

**B, `rtq-B-004`.** *"finance just pinged me that roughly 10% of every Razorpay settlement has been held back since last week ... when do we actually get that money back??"*
> When that money comes back depends on what Razorpay's email set up. ... Does the email call it a Rolling Reserve, a Fixed Reserve, or a notice of termination? Rolling Reserve: each withheld slice is held for the Hold Period ... (Clause 9.2.2(i)(a)). Fixed Reserve: ... released only after the later of ... the end of the 120-day Tail Period ...

> *User:* just opened it, it's a Rolling Reserve. ...
> *Assistant:* Then it comes back in slices, not all at once. Each amount withheld is retained for the Hold Period, counted from the date it was withheld ...

**C, `rtq-C-001`.** *"Razorpay suspended our account under Clause 16. How long can they hold our funds?"*
> The Terms set no time limit on this. Part A, Clause 16.1 lets Razorpay PA immediately suspend Services and settlement of monies to you ... but states no maximum period and no release condition. ... The fixed periods elsewhere cover other cases: 120-day Withholding Term ... (Part B, Part I, Clause 2.4) ...

## Training formats

`messages` is ready for fine-tuning as is. In that form, the model is expected to know the Terms.

For an assistant that reads the clauses before answering, use `python -m rtq export --format rag`. It writes the
same examples with the generator's clauses in the system turn, to `out/export/`, which is gitignored because it
contains Razorpay's text. `--split clean` keeps only the 39 examples that pass every check.

## Two honest caveats

- **Two fields mostly repeat the label.** `confidence` and `escalate_to_human` follow the category (every A is high
  confidence, every C medium), so they carry less information than they look like they do. They sit outside
  `messages`, so a fine-tuning run never sees them.
- **The quality verdict needs a join.** It lives in `out/quality.jsonl` rather than in the record, so a consumer has
  to join the two files to filter.
