"""Assemble the clause context a generation (or judge) request sees.

Priority order, filled until the character budget runs out:
1. anchor clauses (with all their sub-items)
2. their parent clause, if the anchor is a sub-item
3. clauses the anchors cross-reference ("subject to clause 2.1 ...")
4. the rest of the anchor's section (B and C need the neighbouring rules to build branches
   or to state what *is* known)
5. definitions whose defined term appears in the anchors
6. lexically related clauses from elsewhere in the document (TF-IDF), which is how a C example
   about suspension finds the reserve and termination-withholding rules
"""
from __future__ import annotations

import re


def _defs_used(text: str, index: dict[str, dict]) -> list[str]:
    out = []
    for cid, r in index.items():
        if r["kind"] != "definition":
            continue
        m = re.match(r'^[“"]\s*([^”"]+?)\s*[”"]', r["own_text"])
        if m and len(m.group(1)) > 3 and re.search(rf"\b{re.escape(m.group(1))}\b", text):
            out.append(cid)
    return out


def assemble(anchor_ids: list[str], category: str, index: dict[str, dict], max_chars: int,
             extra_ids: list[str] | None = None) -> list[str]:
    order: list[str] = []

    def add(cid):
        if cid and cid in index and cid not in order and index[cid]["kind"] != "section":
            order.append(cid)

    for a in anchor_ids:
        add(a)
    for x in extra_ids or []:  # designer-specified context (scenario seeds) ranks right after the anchors
        add(x)
    for a in anchor_ids:
        p = index[a].get("parent")
        if p and index[p]["kind"] != "section":
            add(p)
    for a in anchor_ids:
        for x in index[a].get("xrefs", []):
            for cid in x["resolved"]:
                if index[cid]["kind"] == "section":
                    for ch in index[cid]["children"]:
                        add(ch)
                else:
                    add(cid)
    if category in ("B", "C"):
        for a in anchor_ids:
            sec = f"{index[a]['part']}.{index[a]['section']}"
            if sec in index:
                for ch in index[sec]["children"]:
                    add(ch)
    anchor_text = " ".join(index[a]["text"] for a in anchor_ids)
    for d in _defs_used(anchor_text, index)[:3]:
        add(d)
    if category in ("B", "C"):  # near misses first: clauses elsewhere that state a number/duration
        for a in anchor_ids:
            for cid in index[a].get("related_quantified", [])[: (4 if category == "C" else 2)]:
                add(cid)
    k = 2 if category == "A" else 4
    for a in anchor_ids:
        for cid in index[a].get("related", [])[:k]:
            add(cid)

    # Drop descendants of clauses already included in full (their text is inside the parent's).
    kept = []
    for cid in order:
        if cid in anchor_ids or cid in (extra_ids or []):
            kept.append(cid)
            continue
        anc = index[cid].get("parent")
        covered = False
        while anc:
            if anc in order:
                covered = True
                break
            anc = index[anc].get("parent")
        if not covered:
            kept.append(cid)

    out, used = [], 0
    for cid in kept:
        n = len(index[cid]["text"]) + 120
        if out and used + n > max_chars:
            continue
        out.append(cid)
        used += n
    return out


def allowed_ids(ids: list[str], index: dict[str, dict]) -> list[str]:
    """Context clauses plus every sub-item rendered inside them (each shown with its own ID)."""
    out = []

    def walk(cid):
        if cid not in out:
            out.append(cid)
        for ch in index[cid].get("children", []):
            walk(ch)

    for cid in ids:
        walk(cid)
    return out


def render(ids: list[str], index: dict[str, dict]) -> str:
    blocks = []
    for cid in ids:
        r = index[cid]
        where = r["part_title"]
        if r.get("section_title"):
            where += f" > {r['section']}. {r['section_title']}"
        lines = [f"=== [{cid}] {r['label']}", f"(in: {where})", r["own_text"]]

        def walk(parent, depth):
            kids = sorted(index[parent].get("children", []), key=lambda k: index[k]["order"])
            for k in kids:
                lines.append("  " * depth + f"[{k}] {index[k]['own_text']}")
                walk(k, depth + 1)

        walk(cid, 1)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
