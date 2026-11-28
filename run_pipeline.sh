#!/usr/bin/env bash
# Runs the whole pipeline, end to end, in order. This is the "script" that generates the dataset.
#
#   ./run_pipeline.sh            replay: rebuild the shipped plan, dataset, judgments and report byte for byte
#                                from the committed response cache (no API key, no model calls)
#   ./run_pipeline.sh anthropic  live: new model calls (needs ANTHROPIC_API_KEY); new samples, new numbers
#   ./run_pipeline.sh batch      write every model call to runs/batch/requests for an external batch to answer
#
# Needs: pip install -e ".[dev,snapshot,anthropic]" && python -m playwright install chromium
# The Terms text is not in git: the first step captures it from razorpay.com/terms (network needed once).
# Byte-for-byte replay needs the page unchanged since the pinned capture; if Razorpay has edited it, ingest
# stops and lists the changed clauses (see README, "Determinism and seeds").
set -euo pipefail
BACKEND="${1:-replay}"
cd "$(dirname "$0")"

[ -f data/snapshot/terms_annotated.html ] || python -m rtq snapshot   # capture the Terms (headless Chromium)
python -m rtq ingest                                                 # 560 clauses; verified against the lock
python -m rtq plan                                                   # slots: category, anchor, clause window
python -m rtq generate --backend "$BACKEND"                          # generate, validate, repair, gate -> out/dataset.jsonl
python -m rtq judge --backend "$BACKEND"                             # LLM-as-judge passes -> out/judgments.jsonl
python -m rtq report                                                 # -> out/eval_summary.md, out/eval_details.md, out/eval_metrics.json
python -m pytest -q
echo "done: out/dataset.jsonl, out/eval_summary.md"
