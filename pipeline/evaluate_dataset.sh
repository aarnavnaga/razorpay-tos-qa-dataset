#!/usr/bin/env bash
# Deliverable 2: LLM-as-judge evaluation. It needs only a dataset JSONL and the Terms.
#
#   ./evaluate_dataset.sh                                   grade ../dataset.jsonl, replaying the saved judge responses
#                                                           (no API key) -> ../eval_summary.md, byte for byte
#   ./evaluate_dataset.sh anthropic ../dataset_seed42.jsonl grade any JSONL with new judge calls (needs ANTHROPIC_API_KEY)
#                                                           -> ../eval_summary_seed42.md
set -euo pipefail
BACKEND="${1:-replay}"
if [ -n "${2:-}" ]; then DATASET="$(cd "$(dirname "$2")" && pwd)/$(basename "$2")"; fi
cd "$(dirname "$0")"
DATASET="${DATASET:-$(cd .. && pwd)/dataset.jsonl}"
[ -f "$DATASET" ] || { echo "no dataset at $DATASET"; exit 1; }

[ -f data/snapshot/terms_annotated.html ] || python -m rtq snapshot  # the Terms are the judge's ground truth
python -m rtq ingest
python -m rtq judge --backend "$BACKEND" --dataset "$DATASET"      # 7. Claude Sonnet 5.5 judges every example
python -m rtq report --dataset "$DATASET"                          # 8. turn the judgments into the summary

NAME=$(basename "$DATASET" .jsonl)
SUFFIX=${NAME#dataset}
[ "$SUFFIX" != "$NAME" ] || SUFFIX="_$NAME"
DEST=../eval_summary$SUFFIX.md
cp out/eval_summary.md "$DEST"
echo "wrote $DEST"
