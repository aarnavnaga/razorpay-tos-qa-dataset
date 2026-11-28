#!/usr/bin/env bash
# Deliverable 1: generate the dataset -> ../dataset.jsonl
#
#   ./generate_dataset.sh            replay the saved model responses in .cache/llm/ (no API key, no model calls);
#                                    rebuilds ../dataset.jsonl byte for byte
#   ./generate_dataset.sh anthropic  fresh model calls (needs ANTHROPIC_API_KEY); new examples
#
# Run from this folder after: pip install -e ".[dev,snapshot,anthropic]" && python -m playwright install chromium
set -euo pipefail
BACKEND="${1:-replay}"
cd "$(dirname "$0")"

[ -f data/snapshot/terms_annotated.html ] || python -m rtq snapshot  # 1. download razorpay.com/terms (headless Chromium)
python -m rtq ingest                                                # 2. parse into 560 clauses; stop if the page changed
python -m rtq plan                                                  # 3. plan 66 example slots
python -m rtq generate --backend "$BACKEND"                         # 4-6. write (Opus), check in code, re-check before shipping
cp out/dataset.jsonl ..
echo "wrote ../dataset.jsonl"
