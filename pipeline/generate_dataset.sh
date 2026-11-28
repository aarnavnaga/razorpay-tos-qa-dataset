#!/usr/bin/env bash
# Deliverable 1: generate the dataset.
#
#   ./generate_dataset.sh                 rebuild the committed dataset from the saved model responses in .cache/llm/
#                                         (no API key, no model calls) -> ../dataset.jsonl, byte for byte
#   ./generate_dataset.sh anthropic 42    a fresh run: a new plan from seed 42 and new model calls (needs
#                                         ANTHROPIC_API_KEY) -> ../dataset_seed42.jsonl. Any new seed gives a new dataset;
#                                         re-running the same seed replays it from the cache.
#
# Run from this folder after: pip install -e ".[dev,snapshot,anthropic]" && python -m playwright install chromium
set -euo pipefail
BACKEND="${1:-replay}"
SEED="${2:-}"
cd "$(dirname "$0")"
if [ -n "$SEED" ] && [ "$BACKEND" = replay ]; then
  echo "a fresh run needs a model to call: ./generate_dataset.sh anthropic $SEED"; exit 1
fi

[ -f data/snapshot/terms_annotated.html ] || python -m rtq snapshot   # 1. download razorpay.com/terms (headless Chromium)
python -m rtq ingest                                                 # 2. parse into 560 clauses; stop if the page changed
python -m rtq ${SEED:+--seed $SEED} plan                             # 3. plan 66 example slots
python -m rtq ${SEED:+--seed $SEED} generate --backend "$BACKEND"    # 4-6. write (Opus), check in code, re-check before shipping

DEST=../dataset${SEED:+_seed$SEED}.jsonl
cp out/dataset.jsonl "$DEST"
echo "wrote $DEST"
