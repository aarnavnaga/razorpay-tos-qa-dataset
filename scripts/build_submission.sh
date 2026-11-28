#!/usr/bin/env bash
# Builds the submission ZIP with the brief's four deliverables at the top level:
#
#   razorpay-tos-qa-submission/
#     README.md        what is where
#     1_script/        the pipeline (git archive of HEAD)
#     2_dataset/       dataset.jsonl, quality.jsonl, schema.md
#     3_evaluation/    eval_summary.md, judgments.jsonl
#     4_video.md       the video link
#
# Every file comes from the same commit (HEAD), so the copies in 2_dataset/ and 3_evaluation/ always match
# 1_script/out/. Usage: scripts/build_submission.sh [output dir, default dist/]
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="${1:-dist}"
NAME=razorpay-tos-qa-submission
DIR="$OUT/$NAME"
rm -rf "$DIR" "$OUT/$NAME.zip"
mkdir -p "$DIR/1_script" "$DIR/2_dataset" "$DIR/3_evaluation"

git archive HEAD | tar -x -C "$DIR/1_script"
show() { git show "HEAD:$1"; }
show submission/README.md   > "$DIR/README.md"
show submission/4_video.md  > "$DIR/4_video.md"
show out/dataset.jsonl      > "$DIR/2_dataset/dataset.jsonl"
show out/quality.jsonl      > "$DIR/2_dataset/quality.jsonl"
show out/judgments.jsonl    > "$DIR/3_evaluation/judgments.jsonl"
# the two documents link to files beside them in the repo; point those links into 1_script/
show docs/schema.md | sed -e 's#(\.\./out/dataset\.jsonl)#(dataset.jsonl)#g' -e 's#(\.\./out/quality\.jsonl)#(quality.jsonl)#g' \
                          -e 's#(\.\./src/#(../1_script/src/#g' > "$DIR/2_dataset/schema.md"
show out/eval_summary.md | sed -e 's#(eval_details\.md)#(../1_script/out/eval_details.md)#g' > "$DIR/3_evaluation/eval_summary.md"

(cd "$OUT" && zip -qr -X "$NAME.zip" "$NAME")
echo "wrote $OUT/$NAME.zip ($(unzip -l "$OUT/$NAME.zip" | tail -1 | awk '{print $2}') files)"
