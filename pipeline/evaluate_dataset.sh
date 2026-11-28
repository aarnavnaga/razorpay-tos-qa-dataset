#!/usr/bin/env bash
# Deliverable 2: LLM-as-judge evaluation of the dataset -> ../eval_summary.md
#
#   ./evaluate_dataset.sh            replay the saved judge responses in .cache/llm/ (no API key, no model calls);
#                                    rebuilds ../eval_summary.md byte for byte
#   ./evaluate_dataset.sh anthropic  fresh judge calls (needs ANTHROPIC_API_KEY)
#
# Run ./generate_dataset.sh first: the evaluation reads its outputs in out/.
set -euo pipefail
BACKEND="${1:-replay}"
cd "$(dirname "$0")"

[ -f out/dataset.jsonl ] || { echo "run ./generate_dataset.sh first"; exit 1; }
python -m rtq judge --backend "$BACKEND"                            # 7. Claude Sonnet 5.5 judges every example
python -m rtq report                                                # 8. turn the judgments into the summary
cp out/eval_summary.md ..
echo "wrote ../eval_summary.md"
