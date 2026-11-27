# 2-minute video script: Razorpay Terms Q&A

Six beats in 2:00, about 330 spoken words. It covers the brief's three asks in order: the models and tools, what
the evaluation revealed, and one change for v2. Every number matches `out/eval_summary.md`.

## Script

| time | on screen | say |
| --- | --- | --- |
| 0:00-0:10 | README, first screen | "I built a pipeline that turns Razorpay's live Terms into 54 training examples for an assistant that has to answer, ask a clarifying question, or flag ambiguity. 39 pass my strictest bar." |
| 0:10-0:25 | eval_summary.md, section 0 (the seed table) | "The brief warned the Terms had changed, so I re-checked every seed against the live page. Two changed category. Uncaptured UPI is now C: Part B, Part I, 3.5 covers only late-authorized payments, and the refund is only a 'may'. Real-money gaming is now A: Part A 14.10 bans it." |
| 0:25-0:55 | docs/pipeline.md, the diagram | **Models and tools.** "Playwright snapshots the page, keeping the clause numbers its CSS renders, and I parse it into 560 hash-pinned clauses. Claude Opus 5.5 writes each example plan-first, and it may refuse a category that doesn't fit. Then code, not a model, checks every citation is a verbatim quote of its clause. An Opus gate re-classifies each example blind and checks every 'the Terms are silent' claim against the whole document. Every call is cached by content hash, so a clean clone replays byte for byte." |
| 0:55-1:25 | eval_summary.md: the verdict table, then section 5 | **What the evaluation revealed.** "Claude Sonnet 5.5 judges five anchored dimensions plus a checklist. It caught all 50 defects I injected. But re-judged, its pass/fail kappa is 0.24, and it passed half the real defects a clause-by-clause review confirmed. So the judge is a filter, not ground truth. Over all 34 regenerated slots, judge pass barely moved, 19 to 20. But clean examples went from 8 to 15, and false 'silent' claims from 4 to zero. B is still the weakest: 8 of 17 clean." |
| 1:25-1:43 | analysis/worst3.md, item 1 (`rtq-A-016`) | "The worst example is a credential-stuffing incident. It correctly says who reverses the debit, but never mentions Part A 12.3: tell Razorpay within 24 hours. The judge passed it. That duty is triggered by the facts, not the topic, so neither the generator's window nor the judge's search found it." |
| 1:43-2:00 | eval_summary.md, section 2, the "Second chances" table | **One change for v2.** "Straight from the data: examples that passed my gate first time are clean 11 of 14 times; after a feedback retry, only 3 of 8. The retry teaches the model to fix the label, not the answer. So v2 rejects on the first failure and draws a fresh anchor." |

## Before you record

**Open these tabs on GitHub, in order** (github.com/aarnavnaga/razorpay-tos-qa-dataset):

1. README.md, scrolled to the top.
2. out/eval_summary.md, section 0: the seed table.
3. docs/pipeline.md, the diagram at the top.
4. out/eval_summary.md, the verdict table, with section 5 ready to scroll to.
5. analysis/worst3.md.
6. out/eval_summary.md, section 2, scrolled to the "Second chances ship weaker examples" table.

**Pace.** About 330 words in 2:00 is 165 words a minute: brisk, but fine for a technical audience. Do one timed
read-through first. Only the numbers have to be exact; everything else can be in your own words.

**If you run long, cut these first** (about 15 seconds together):

- "keeping the clause numbers its CSS renders"
- "and it may refuse a category that doesn't fit"
- the whole sentence "So the judge is a filter, not ground truth."

**If asked to expand one point.** The 'silent' claims number is the clearest example of an eval changing the
pipeline. In v1, a full-document audit found 4 examples claiming the Terms say nothing when another clause answers
the question. v1.1 runs that audit before an example ships, and none remain.
