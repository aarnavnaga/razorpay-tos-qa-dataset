#!/usr/bin/env bash
# Builds the submission ZIP from the committed repo (HEAD), leaving out everything .gitattributes marks
# export-ignore: notes a grader doesn't need, and outputs the pipeline regenerates.
# Usage: pipeline/scripts/build_submission.sh [output dir, default dist/ at the repo root]
set -euo pipefail
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"   # git archive must run from the repo root
OUT="${1:-dist}"
NAME=razorpay-tos-qa-submission
mkdir -p "$OUT"
rm -f "$OUT/$NAME.zip"
git archive --format=zip --prefix="$NAME/" -o "$OUT/$NAME.zip" HEAD
echo "wrote $OUT/$NAME.zip ($(unzip -l "$OUT/$NAME.zip" | tail -1 | awk '{print $2}') files)"
