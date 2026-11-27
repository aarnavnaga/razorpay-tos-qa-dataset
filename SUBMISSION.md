# Submission: Razorpay Terms Q&A dataset (Hyde AI Builder take-home)

**Video (2 min):** VIDEO_LINK_HERE

**Repository:** https://github.com/aarnavnaga/razorpay-tos-qa-dataset

| what the brief asks for | where it is |
|---|---|
| the script | `run_pipeline.sh` runs every stage in order (snapshot, ingest, plan, generate, judge, report, tests); the code is `src/rtq/`, prompts in `prompts/`, config in `config/`; how it works: `docs/pipeline.md` |
| the dataset (>= 45 examples, >= 15 per category, JSONL, own schema) | `out/dataset.jsonl`: 54 examples (A 20, B 17, C 17); schema explained in `docs/schema.md` (code: `src/rtq/schema.py`); per-record quality tags in `out/quality.jsonl` |
| README: setup, run, what is and isn't deterministic and why, seeds | `README.md`, sections "Setup", "Run", "What's deterministic, and what isn't" and "Seeds" |
| LLM-as-judge eval: scoring dimensions, a run, a quality summary | `out/eval_summary.md` (verdict at the top, dimensions in section 3, judge calibration in section 5); raw judge outputs in `out/judgments.jsonl` |
| the 3 worst examples (what's wrong, stage, cause, the change that catches it) | `analysis/worst3.md`, also at the end of `out/eval_summary.md` |
| video link | above |

**Five-minute path:** the README, the eval summary's verdict and section 0 (the brief's seed questions against
today's Terms: two changed category), one A, one B and one C record in `out/dataset.jsonl` (`out/quality.jsonl`
says which are clean), sections 4 and 5 of the eval summary, then `analysis/worst3.md`.

**Checking it.** With network and Playwright, `./run_pipeline.sh` rebuilds every output byte for byte from the
committed response cache. Without them, `python -m pytest` runs 31 of the 35 tests (4 need the Terms snapshot),
and every output can be read as committed.

**Versions.** This is v1.1. v1 is commit `af05928`, frozen in `out/v1/` with its own evaluation and worst three; v1.1
is what those findings changed, and the eval summary's section "What v1.1 changed, and did it work?" compares them
slot by slot.

This ZIP is `git archive` of the repository. It deliberately leaves out Razorpay's Terms text (the page snapshot,
the parsed clauses and the LLM request bodies); `python -m rtq snapshot && python -m rtq ingest` recreates them,
and `./run_pipeline.sh` then rebuilds every output byte for byte from the committed response cache.
