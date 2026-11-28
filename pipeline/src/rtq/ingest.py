"""Stage 1: snapshot -> clause index (+ signals) -> lock check."""
from __future__ import annotations

import hashlib
import json

from .config import Config
from .parse import content_sha256, parse_file, write_index
from .signals import TfIdf, category_scores, signals, topics
from .snapshot import verify, write_lock


def build_index(cfg: Config, update_lock: bool = False, allow_drift: bool = False) -> list[dict]:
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
        v = verify(lock_path, html, content_sha, recs, cfg.path("clause_catalog"))
        print(f"[ingest] snapshot check: {v['status']} {'; '.join(v['messages'])}")
        if v["status"] in ("wording_changed", "parser_changed"):
            report = cfg.path("out_dir") / "drift_report.json"
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(json.dumps(v, indent=2))
            print(f"[ingest] {len(v['changed'])} changed, {len(v['added'])} added, {len(v['removed'])} removed clauses "
                  f"-> {report.relative_to(cfg.root)}")
            if v["status"] == "wording_changed" and not allow_drift:
                raise SystemExit("Razorpay's wording changed since the locked snapshot, so examples quoting a changed clause "
                                 "may no longer be true. Re-run with --allow-drift to continue anyway, or accept the new page "
                                 "with `python -m rtq ingest --update-lock`.")
            if v["status"] == "parser_changed" and not allow_drift:
                raise SystemExit("Parser output changed. Run the tests, then `python -m rtq ingest --update-lock`.")

    tfidf = TfIdf({r["id"]: r["text"] for r in recs if r["kind"] not in ("section", "intro") or r["part"] != "N"})
    by_id = {r["id"]: r for r in recs}

    def family(cid):
        fam, p = {cid}, by_id[cid]["parent"]
        while p:
            fam.add(p)
            p = by_id[p]["parent"]
        stack = list(by_id[cid]["children"])
        while stack:
            k = stack.pop()
            fam.add(k)
            stack.extend(by_id[k]["children"])
        return fam

    for r in recs:
        # List items inherit their parent's lead-in ("16.1 Razorpay may suspend ... in the event:")
        # and their section heading ("PROHIBITED PRODUCTS AND SERVICES"); without it, "(xiv) Gaming/gambling"
        # carries no prohibition signal at all.
        ctx = r["own_text"] if r["kind"] != "section" else ""
        if r["kind"] == "item":
            par = by_id.get(r["parent"]) if r["parent"] else None
            ctx = f"{r['section_title'] or ''}. {par['own_text'] if par and par['kind'] != 'section' else ''} {ctx}"
        s = signals(ctx)
        r["signals"] = s
        r["topics"] = topics(r["text"], r["section_title"])
        r["category_prior"] = category_scores(s)
        # Related = similar clauses from OTHER sections (the planner already adds the anchor's own section).
        same_section = {k for k, v in by_id.items() if (v["part"], v["section"]) == (r["part"], r["section"])}
        exclude = family(r["id"]) | same_section | {k for k, v in by_id.items() if v["kind"] in ("section", "definition") or v["part"] == "N"}
        r["related"] = [k for k, _ in tfidf.similar(r["id"], k=6, exclude=exclude)] if r["id"] in tfidf.vec else []
        r["_exclude"] = exclude
    # "Near misses" for C: similar clauses elsewhere that DO state a number/duration. A claim that the
    # Terms are silent must survive contact with these (e.g. suspension vs the 120-day termination withholding).
    for r in recs:
        exclude = r.pop("_exclude", set())
        if r["id"] not in tfidf.vec:
            r["related_quantified"] = []
            continue
        cand = [k for k in by_id if k in tfidf.vec and k not in exclude]
        sig = lambda k: by_id[k]["signals"]  # noqa: E731
        if r["signals"]["hold"]:
            # A power to hold money: other money holds, those that DO carry a duration first, then those without.
            tiers = [[k for k in cand if sig(k)["hold"] and sig(k)["number"]],
                     [k for k in cand if sig(k)["hold"] and not sig(k)["number"]],
                     [k for k in cand if sig(k)["number"] and not sig(k)["hold"]]]
        else:
            tiers = [[k for k in cand if sig(k)["number"]]]
        ranked = []
        for tier in tiers:
            ranked += sorted((k for k in tier if tfidf.score(r["id"], k) > 0.02), key=lambda k: (-tfidf.score(r["id"], k), k))
        r["related_quantified"] = ranked[:4]
    write_index(recs, cfg.path("clause_index"))

    catalog = cfg.path("clause_catalog")
    with catalog.open("w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps({
                "id": r["id"], "label": r["label"], "kind": r["kind"], "part": r["part"],
                "section": r["section"], "section_title": r["section_title"], "parent": r["parent"],
                "aliases": r["aliases"], "topics": r["topics"], "category_prior": r["category_prior"],
                "signals": r["signals"], "xrefs": [x["resolved"] for x in r["xrefs"]],
                "text_sha256": hashlib.sha256(r["own_text"].encode()).hexdigest(),
            }, ensure_ascii=False) + "\n")
    print(f"[ingest] {len(recs)} clauses -> {cfg.path('clause_index').relative_to(cfg.root)}")
    return recs
