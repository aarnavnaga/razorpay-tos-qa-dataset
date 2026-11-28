#!/usr/bin/env bash
# Deliverable 2: LLM-as-judge evaluation of any dataset JSONL (needs ANTHROPIC_API_KEY). It reads only that file
# and the Terms.
#
#   ./evaluate_dataset.sh ../dataset_seed42.jsonl    -> ../dataset_seed42_eval.md
set -euo pipefail
[ -n "${1:-}" ] || { echo "usage: ./evaluate_dataset.sh <dataset.jsonl>"; exit 1; }
DATASET="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
cd "$(dirname "$0")"

[ -f data/snapshot/terms_annotated.html ] || python -m rtq snapshot  # the Terms are the judge's ground truth
python -m rtq ingest
python -m rtq judge --dataset "$DATASET"                           # 7. Claude Sonnet 5.5 judges every example
python -m rtq report --dataset "$DATASET"                          # 8. turn the judgments into the summary

DEST="${DATASET%.jsonl}_eval.md"
cp out/eval_summary.md "$DEST"
echo "wrote $DEST"
