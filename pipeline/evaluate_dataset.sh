#!/usr/bin/env bash
# Deliverable 2: LLM-as-judge evaluation of the dataset that ./generate_dataset.sh last wrote.
#
#   ./evaluate_dataset.sh             after a rebuild: replay the saved judge responses (no API key, no model calls)
#                                     -> ../eval_summary.md, byte for byte
#   ./evaluate_dataset.sh anthropic   after a fresh run: new judge calls (needs ANTHROPIC_API_KEY)
#                                     -> ../eval_summary_seed<seed>.md
set -euo pipefail
BACKEND="${1:-replay}"
cd "$(dirname "$0")"

[ -f out/dataset.jsonl ] || { echo "run ./generate_dataset.sh first"; exit 1; }
SEED=$(python -c 'import json; r = json.load(open("out/run.json")); print(r["seed"] if r.get("fresh") else "")')
if [ -n "$SEED" ] && [ "$BACKEND" = replay ]; then
  echo "the last run was fresh (seed $SEED), so the judge needs a model to call: ./evaluate_dataset.sh anthropic"; exit 1
fi

python -m rtq judge --backend "$BACKEND"                             # 7. Claude Sonnet 5.5 judges every example
python -m rtq report                                                 # 8. turn the judgments into the summary

DEST=../eval_summary${SEED:+_seed$SEED}.md
cp out/eval_summary.md "$DEST"
echo "wrote $DEST"
