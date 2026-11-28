#!/usr/bin/env bash
# Deliverable 1: generate a new dataset (needs ANTHROPIC_API_KEY).
#
#   ./generate_dataset.sh       a new run with a random seed -> ../dataset_seed<seed>.jsonl
#   ./generate_dataset.sh 42    the same, with seed 42 (the plan is the same for the same seed; the model's writing isn't)
#
# Run from this folder after: pip install -e ".[dev,snapshot]" && python -m playwright install chromium
set -euo pipefail
cd "$(dirname "$0")"
SEED="${1:-$(python -c 'import secrets; print(secrets.randbelow(2**31))')}"

[ -f data/snapshot/terms_annotated.html ] || python -m rtq snapshot   # 1. download razorpay.com/terms (headless Chromium)
python -m rtq ingest                                                 # 2. parse into 560 clauses; stop if the page changed
python -m rtq generate --seed "$SEED"                                # 3. plan 66 slots; 4-6. write (Opus), check, re-check

DEST="../dataset_seed$SEED.jsonl"
cp out/dataset.jsonl "$DEST"
echo "wrote $DEST"
