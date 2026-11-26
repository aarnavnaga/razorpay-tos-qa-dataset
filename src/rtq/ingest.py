"""Stage 1: snapshot -> clause index (+ signals) -> lock check."""
from __future__ import annotations

import json
from pathlib import Path

from .config import Config
from .parse import content_sha256, parse_file, write_index
from .signals import TfIdf, category_scores, signals, topics
from .snapshot import verify, write_lock


def build_index(cfg: Config, update_lock: bool = False) -> list[dict]:
    html = cfg.path("snapshot_html")
    if not html.exists():
        raise SystemExit(
            f"Snapshot not found at {html}.\n"
            "Run `python -m rtq snapshot` (needs `pip install playwright && playwright install chromium`)."
        )
    recs, warnings = parse_file(html)
    for w in warnings:
        print(f"[parse] warning: {w}")
    content_sha = content_sha256(recs)

    lock_path = cfg.path("snapshot_lock")
    if update_lock or not lock_path.exists():
        meta_p = html.with_name("capture_meta.json")
        meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
        write_lock(lock_path, meta, html, content_sha, len(recs))
        print(f"[ingest] wrote lock {lock_path.relative_to(cfg.root)} content_sha256={content_sha[:16]}")
    else:
        ok, msg = verify(lock_path, html, content_sha, recs, cfg.path("clause_index"))
        print(f"[ingest] {msg}")
        if not ok:
            raise SystemExit("Terms wording differs from the locked snapshot. Re-run with --update-lock to accept.")

    tfidf = TfIdf({r["id"]: r["text"] for r in recs if r["kind"] != "section"})
    for r in recs:
        s = signals(r["own_text"] if r["kind"] != "section" else "")
        r["signals"] = s
        r["topics"] = topics(r["text"], r["section_title"])
        r["category_prior"] = category_scores(s)
        r["related"] = [k for k, _ in tfidf.similar(r["id"], k=6)] if r["id"] in tfidf.vec else []
    write_index(recs, cfg.path("clause_index"))

    catalog = cfg.path("clause_catalog")
    with catalog.open("w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps({
                "id": r["id"], "label": r["label"], "kind": r["kind"], "part": r["part"],
                "section": r["section"], "section_title": r["section_title"], "parent": r["parent"],
                "aliases": r["aliases"], "topics": r["topics"], "category_prior": r["category_prior"],
                "signals": r["signals"], "xrefs": [x["resolved"] for x in r["xrefs"]],
            }, ensure_ascii=False) + "\n")
    print(f"[ingest] {len(recs)} clauses -> {cfg.path('clause_index').relative_to(cfg.root)}")
    return recs
