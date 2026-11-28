# Razorpay Terms Q&A dataset: Hyde AI Builder take-home

Aarnav Nagabhirava

This ZIP holds the four things the brief asks for, one per folder:

| | the brief asks for | where it is |
|---|---|---|
| 1 | a script that generates the dataset, with a README covering setup, run instructions, determinism and seeds | [`1_script/`](1_script/). Start with [`1_script/README.md`](1_script/README.md); `./run_pipeline.sh` runs the whole pipeline. |
| 2 | the JSONL dataset: at least 45 examples, at least 15 per category, with a schema I designed | [`2_dataset/dataset.jsonl`](2_dataset/dataset.jsonl): 54 examples (20 A, 17 B, 17 C). [`schema.md`](2_dataset/schema.md) explains every field, and [`quality.jsonl`](2_dataset/quality.jsonl) marks each example clean or flagged. |
| 3 | an LLM-as-judge evaluation (scoring dimensions, a run, a summary) and the 3 worst examples | [`3_evaluation/eval_summary.md`](3_evaluation/eval_summary.md): what each model does, how the judge scores, the results, how far to trust the judge, the three worst examples and one change for v2. [`judgments.jsonl`](3_evaluation/judgments.jsonl) has every raw judge reply. |
| 4 | the 2-minute video | [`4_video.md`](4_video.md) |

**The result in one line:** 39 of the 54 examples pass every check: A 16/20, B 8/17, C 15/17.

The files in `2_dataset/` and `3_evaluation/` are copies of what the script writes to `1_script/out/` (the schema
is `1_script/docs/schema.md`). Rerunning the script rebuilds them byte for byte. File paths written in code style
inside those documents, such as `analysis/limitations.md`, are relative to `1_script/`.
