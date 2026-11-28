"""Training exports of the shipped dataset.

`sft` is `messages` as shipped: the model must already know the Terms. `rag` puts the clause window the
generator saw (provenance.context_clause_ids) into the system turn, so the target answer is grounded in text the
model can read. The clause text comes from the local snapshot (data/derived/clauses.jsonl), which is not
redistributed, so the rag export is written under out/export/, which is gitignored. `--split clean` drops every
example out/quality.jsonl flags (judge fail, blind disagreement or a defect confirmed against the clause text).
"""
from __future__ import annotations

import json
from pathlib import Path

from .config import Config
from .context import render

RAG_HEADER = "\n\nRelevant clauses of the Terms (the only text you may rely on):\n\n"


def export(cfg: Config, index: dict, fmt: str, split: str = "all") -> Path:
    """split='clean' keeps only examples out/quality.jsonl marks clean (judge pass, blind agreement, no confirmed defect)."""
    ds = [json.loads(l) for l in (cfg.root / "out" / "dataset.jsonl").read_text().splitlines() if l.strip()]
    if split == "clean":
        q = {json.loads(l)["id"]: json.loads(l) for l in (cfg.root / "out" / "quality.jsonl").read_text().splitlines() if l.strip()}
        ds = [e for e in ds if q.get(e["id"], {}).get("tier") == "clean"]
    out = cfg.root / "out" / "export"
    out.mkdir(parents=True, exist_ok=True)
    path = out / (f"{fmt}.jsonl" if split == "all" else f"{fmt}_{split}.jsonl")
    with path.open("w") as f:
        for e in ds:
            msgs = [dict(m) for m in e["messages"]]
            if fmt == "rag":
                ids = [c for c in e["provenance"]["context_clause_ids"] if c in index]
                missing = set(e["provenance"]["context_clause_ids"]) - set(ids)
                if missing:
                    raise SystemExit(f"{e['id']}: clauses not in the index (Terms changed?): {sorted(missing)}")
                msgs[0]["content"] = msgs[0]["content"] + RAG_HEADER + render(ids, index)
            f.write(json.dumps({"id": e["id"], "category": e["category"], "messages": msgs}, ensure_ascii=False) + "\n")
    return path
