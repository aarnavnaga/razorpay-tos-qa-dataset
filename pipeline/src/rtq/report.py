"""Step 8: turn the judge's outputs into per-example quality and the numbers the summary reports.

Reads only the graded JSONL and what `rtq judge` wrote for it (out/judgments.jsonl, out/corruptions.jsonl).
Writes out/quality.jsonl (one verdict per example, so a consumer can filter before training) and
out/eval_metrics.json; summary.py then writes out/eval_summary.md.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

from .config import Config
from .judge import DIMS, EXPECT, FLAGS

CATS = ["A_clear_answer", "B_clarification_required", "C_genuine_ambiguity"]
SHORT = {"A_clear_answer": "A", "B_clarification_required": "B", "C_genuine_ambiguity": "C"}


def _load_jsonl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def _table(headers, rows) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def passes(r: dict) -> bool:
    """The pass rule: every dimension scores 4 or more, no flag is raised, and no checklist item fails."""
    if not r:
        return False
    dims_ok = all((r.get(d) or {}).get("score", 0) >= 4 for d in DIMS)
    flags_ok = not any((r.get("flags") or {}).get(f) for f in FLAGS)
    ck_ok = not any(v is False for v in (r.get("checklist") or {}).values())
    return dims_ok and flags_ok and ck_ok


def judgments(out: Path) -> dict[str, dict[str, dict]]:
    """{kind: {example_id: result}} for kind in rubric, blind, stability, blind-stability, silence."""
    by: dict[str, dict[str, dict]] = defaultdict(dict)
    for j in _load_jsonl(out / "judgments.jsonl"):
        by[j["kind"]][j["example_id"]] = j["result"]
    return by


def build(cfg: Config) -> Path:
    out = cfg.path("out_dir")
    ds = _load_jsonl(cfg.eval_dataset)
    by = judgments(out)
    rubric, blind = by["rubric"], by["blind"]
    metrics: dict = {"dataset": str(cfg.eval_dataset), "n": len(ds)}

    # the planted-defect test: a hit counts when the targeted check fires on the broken copy; a paired hit also
    # needs it not to fire on the clean original, so a defect the example already had can't explain it
    det: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    paired: Counter = Counter()
    for c in _load_jsonl(out / "corruptions.jsonl"):
        r = rubric.get(c["id"])
        if not r:
            continue
        hit = bool(EXPECT[c["corruption"]](r))
        orig = rubric.get(c["source_id"])
        det[c["corruption"]][0] += hit
        det[c["corruption"]][1] += 1
        paired[c["corruption"]] += hit and not (orig and EXPECT[c["corruption"]](orig))
    metrics["corruption_detection"] = dict(det)
    metrics["corruption_detection_paired"] = {"detected": sum(paired.values()), "n": sum(v[1] for v in det.values())}

    # stability: the same example judged twice
    pairs = [(rubric[i], by["stability"][i]) for i in by["stability"] if rubric.get(i) and by["stability"].get(i)]
    if pairs:
        same = sum(passes(a) == passes(b) for a, b in pairs)
        pa, pb = sum(passes(a) for a, _ in pairs) / len(pairs), sum(passes(b) for _, b in pairs) / len(pairs)
        po, pe = same / len(pairs), pa * pb + (1 - pa) * (1 - pb)
        bl = [(blind[i], by["blind-stability"][i]) for i in by["blind-stability"] if blind.get(i) and by["blind-stability"].get(i)]
        metrics["stability"] = {"n": len(pairs), "pass_agreement": po,
                                "pass_kappa": round((po - pe) / (1 - pe), 2) if pe < 1 else None,
                                "blind_rerun_agreement": sum(a.get("category") == b.get("category") for a, b in bl) / max(len(bl), 1)}

    # per-example quality
    with (out / "quality.jsonl").open("w") as f:
        for e in ds:
            r = rubric.get(e["id"]) or {}
            jp, bc = passes(r), (blind.get(e["id"]) or {}).get("category")
            f.write(json.dumps({
                "id": e["id"], "category": SHORT[e["category"]], "judge_pass": jp, "judge_overall": r.get("overall"),
                "flags": sorted(f_ for f_ in FLAGS if (r.get("flags") or {}).get(f_)),
                "blind_call": bc, "blind_agrees": bc == SHORT[e["category"]],
                "tier": "clean" if jp and bc == SHORT[e["category"]] else "flagged"}, ensure_ascii=False) + "\n")
    path = out / "eval_metrics.json"
    path.write_text(json.dumps(metrics, indent=2))
    return path
