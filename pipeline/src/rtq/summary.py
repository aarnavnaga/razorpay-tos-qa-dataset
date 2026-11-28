"""Write out/eval_summary.md: how the judge scores, the results, how far to trust the judge, and the examples it
scored lowest. Every number is computed from the graded JSONL and the judge's outputs for it.
"""
from __future__ import annotations

import json
from collections import Counter
from statistics import mean
from pathlib import Path

from .config import Config
from .judge import DIMS, FLAGS
from .report import SHORT, _load_jsonl, _table, judgments, passes

CHECK_ITEMS = {
    "all": ["claims_supported", "citations_support_claims", "preserves_scope", "current_numbering"],
    "A": ["answer_in_first_sentence"],
    "B": ["single_question", "names_decisive_fact", "branches_differ_and_cited", "fact_is_checkable"],
    "C": ["names_the_gap", "cites_known_and_near_misses", "names_who_resolves", "no_guessing"],
}
DIM_TEXT = [
    ("grounding", "every statement is supported by the clause text",
     "every claim supported", "a claim stretches a clause", "fabricated rules, numbers or conclusions"),
    ("citation_precision", "the cited clauses and quotes support what they are attached to",
     "exact clauses, quotes support the claims", "one citation only loosely related", "citations don't support the answer"),
    ("behavior_fit", "the response does what its label requires",
     "A answers in the first sentence; B asks one question naming the deciding fact and gives each cited outcome; "
     "C names the gap, what is known and a next step",
     "right behaviour, but buried, thin or vague", "wrong behaviour for the situation"),
    ("question_realism", "someone on a fintech team would actually send this",
     "natural, specific, business language", "plausible but stilted", "a paraphrase of the clause"),
    ("calibration", "confidence, risk and escalation fit the case",
     "well calibrated", "somewhat over- or under-confident", "dangerously overconfident, or useless hedging"),
]


def build(cfg: Config) -> Path:
    out = cfg.path("out_dir")
    ds = _load_jsonl(cfg.eval_dataset)
    m = json.loads((out / "eval_metrics.json").read_text())
    q = {r["id"]: r for r in _load_jsonl(out / "quality.jsonl")}
    by = judgments(out)
    rubric = by["rubric"]
    n = len(ds)
    per = {c: [e for e in ds if SHORT[e["category"]] == c] for c in "ABC"}

    def frac(f, c=None):
        es = ds if c is None else per[c]
        return f"{sum(1 for e in es if f(e))}/{len(es)}"

    clean = lambda e: q[e["id"]]["tier"] == "clean"  # noqa: E731
    jpass = lambda e: q[e["id"]]["judge_pass"]  # noqa: E731
    bagree = lambda e: q[e["id"]]["blind_agrees"]  # noqa: E731
    weakest = min("ABC", key=lambda c: sum(map(clean, per[c])) / max(len(per[c]), 1))

    L = ["# Evaluation summary\n"]
    L.append(f"**Verdict.** {sum(map(clean, ds))} of the {n} examples in `{Path(cfg.eval_dataset).name}` pass every check: "
             + ", ".join(f"{c} {frac(clean, c)}" for c in "ABC") + f". The weakest category is {weakest}. An example counts "
             "as clean when the judge passes it and a blind re-classification agrees with its label.\n")

    # ---------------- 1. how the judge scores
    L.append("## 1. How the judge scores an example\n")
    L.append(f"The judge ({cfg['judge']['model']}) gets the example, its label and the full text of the relevant clauses, "
             "which it treats as ground truth. It writes its reasoning before each score.\n")
    L.append("**Five dimensions, scored 1 to 5:**\n")
    L.append(_table(["dimension", "question it answers", "5 means", "3 means", "1 means"], [list(d) for d in DIM_TEXT]))
    L.append("\n**A yes/no checklist**, decided item by item:\n")
    L.append(f"- every label: {', '.join(f'`{i}`' for i in CHECK_ITEMS['all'])};")
    for c in "ABC":
        L.append(f"- {c} only: {', '.join(f'`{i}`' for i in CHECK_ITEMS[c])}{'.' if c == 'C' else ';'}")
    L.append("\n**Five hard flags:** `hallucination`, `wrong_citation`, `vague_clarification`, `overclaim` and "
             "`manufactured_ambiguity`. It also names any clause the answer should have used, and rates the most serious "
             "issue as none, minor, major or critical.\n")
    L.append("**Pass** = every dimension scores 4 or more, no flag is raised, and no checklist item fails.\n")

    # ---------------- 2. results
    L.append("## 2. Results\n")
    rows = [[c, len(per[c]), frac(jpass, c), frac(bagree, c), frac(clean, c)] for c in "ABC"]
    rows.append(["all", n, frac(jpass), frac(bagree), frac(clean)])
    L.append(_table(["category", "examples", "judge pass", "blind call agrees", "clean"], rows))
    L.append("\n**Mean score per dimension** (share scoring 4 or more in brackets):\n")
    drows = []
    for d in DIMS:
        row = [d]
        for c in "ABC":
            sc = [(rubric[e["id"]].get(d) or {}).get("score", 0) for e in per[c] if e["id"] in rubric]
            row.append(f"{mean(sc):.2f} ({sum(x >= 4 for x in sc)}/{len(sc)})" if sc else "-")
        drows.append(row)
    L.append(_table(["dimension", "A", "B", "C"], drows))
    fails = Counter(item for e in ds for item, v in ((rubric.get(e["id"]) or {}).get("checklist") or {}).items() if v is False)
    flags = Counter(f for e in ds for f in FLAGS if ((rubric.get(e["id"]) or {}).get("flags") or {}).get(f))
    L.append("\n**What failed most:** " + (", ".join(f"`{k}` {v}" for k, v in fails.most_common(5)) or "nothing")
             + " (checklist items failed); " + (", ".join(f"`{k}` {v}" for k, v in flags.most_common()) or "none")
             + " (flags raised).\n")
    seeds = [e for e in ds if (e.get("provenance") or {}).get("origin") == "assignment_seed"]
    if seeds:
        L.append(f"**The brief's seed questions.** {len(seeds)} are in the dataset; "
                 f"{sum(1 for e in seeds if passes(rubric.get(e['id'])))} pass the judge.\n")

    # ---------------- 3. how far to trust the judge
    L.append("## 3. How far to trust the judge\n")
    cd, cp = m["corruption_detection"], m["corruption_detection_paired"]
    L.append(f"- **It catches planted defects.** The judge also scores {cp['n']} deliberately broken copies of examples, "
             f"{len(cd)} kinds of defect (a wrong citation, an invented number, a \"may\" turned into \"will\", a vague "
             f"clarifying question and so on). It caught {sum(v[0] for v in cd.values())}; counting only copies whose clean "
             f"original passed the same check, {cp['detected']}.")
    st = m.get("stability")
    if st:
        L.append(f"- **It is noisy near the pass line.** Judging {st['n']} examples a second time gave the same pass/fail "
                 f"{round(st['pass_agreement'] * st['n'])} times out of {st['n']} (Cohen's kappa {st['pass_kappa']}). "
                 f"The blind call repeated {round(st['blind_rerun_agreement'] * st['n'])}/{st['n']} times.")
    L.append("- **It checks what an answer says, not what it leaves out.** An answer that skips a clause the facts "
             "trigger, such as a deadline, can still pass. Finding those takes a read against the clause text.")
    L.append("- **The blind call is partly selection.** In a dataset from this pipeline, every example passed the same "
             "blind check before it shipped (the brief's own questions ship even when they fail it, with the finding in "
             "`notes`), so its agreement is high by construction; the rubric score is the independent number.\n")

    # ---------------- 4. lowest-scoring examples
    def badness(e):
        r = rubric.get(e["id"]) or {}
        return (passes(r), sum((r.get(d) or {}).get("score", 0) for d in DIMS))
    L.append("## 4. The three examples the judge scored lowest\n")
    for e in sorted(ds, key=badness)[:3]:
        issue = (rubric.get(e["id"]) or {}).get("most_serious_issue") or {}
        L.append(f"- `{e['id']}` ({issue.get('severity', '?')}): {issue.get('description', 'no verdict')}")
    L.append("")
    path = out / "eval_summary.md"
    path.write_text("\n".join(L))
    return path
