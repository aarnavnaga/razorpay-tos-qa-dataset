"""Assemble the clause context a generation (or judge) request sees.

Priority order, filled until the character budget runs out:
1. anchor clauses (with all their sub-items)
2. designer-specified extra clauses (scenario seeds)
3. the anchor's parent clause, if the anchor is a sub-item
4. the scope clause of the anchor's Part (who that Part applies to, e.g. Part IB 1.1 "merchants based
   outside India"), so the generator can't apply a Part to someone it doesn't cover
5. clauses the anchors cross-reference ("subject to clause 2.1 ...")
6. neighbouring clauses in the anchor's section (all of it for B/C when the section is small,
   the nearest few otherwise)
7. definitions whose defined term appears in the anchors
8. near misses (B/C): similar clauses elsewhere that state a number or duration, or another hold power.
   A C claim that "the Terms are silent" has to survive these.
9. lexically related clauses elsewhere (TF-IDF)
10. (v1.1) for every OTHER Part that any of the above pulled in: that Part's scope clause, and for an opt-in
    programme what it covers (PART_CORE). In v1 a clause from Part VIII (the Superior Program) could arrive
    without the clauses saying what the programme covers, and the generator answered as if it didn't exist
    (rtq-A-009). These are pinned: the character budget never drops them.

Items 8 and 9 are "nearby" clauses. ``usage`` counts how many slots each nearby clause has been
given to; past ``usage_cap`` it is skipped, so one clause can't dominate the dataset's answers.
"""
from __future__ import annotations

import re
from collections import Counter

SCOPE_CLAUSES = {"B.IA": "B.IA.1.1", "B.IB": "B.IB.1.1", "B.III": "B.III.1", "B.IV": "B.IV.1",
                 "B.VI": "B.VI.intro.1", "B.VII": "B.VII.intro.1", "B.VIII": "B.VIII.intro.1"}
SECTION_SCOPE = {("B.I", "8"): "B.I.8.1"}
# What an opt-in programme covers, added whenever any clause of that Part is in the window (v1.1).
PART_CORE = {"B.VIII": ["B.VIII.1.1", "B.VIII.3.1", "B.VIII.3.2"]}
BIG_SECTION = 15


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
             extra_ids: list[str] | None = None, usage: Counter | None = None, usage_cap: int = 10**6,
             part_scope: bool = False) -> list[str]:
    extra_ids = extra_ids or []
    order: list[str] = []
    nearby: set[str] = set()

    def add(cid, is_nearby=False):
        if not cid or cid not in index or cid in order or index[cid]["kind"] == "section":
            return
        if is_nearby:
            if usage is not None and usage[cid] >= usage_cap:
                return
            nearby.add(cid)
        order.append(cid)

    for a in anchor_ids:
        add(a)
    for x in extra_ids:
        add(x)
    for a in anchor_ids:
        p = index[a].get("parent")
        if p and index[p]["kind"] != "section":
            add(p)
    for a in anchor_ids:
        r = index[a]
        add(SECTION_SCOPE.get((r["part"], r["section"])) or SCOPE_CLAUSES.get(r["part"]))
    for a in anchor_ids:
        for x in index[a].get("xrefs", []):
            for cid in x["resolved"]:
                if index[cid]["kind"] == "section":
                    for ch in index[cid]["children"]:
                        add(ch)
                else:
                    add(cid)
    for a in anchor_ids:
        sec = f"{index[a]['part']}.{index[a]['section']}"
        if sec not in index or index[sec]["kind"] != "section":
            continue
        kids = sorted(index[sec]["children"], key=lambda k: index[k]["order"])
        top = a
        while index[top].get("parent") and index[top]["parent"] != sec:
            top = index[top]["parent"]
        if category in ("B", "C") and len(kids) <= BIG_SECTION:
            window = kids
        else:
            i = kids.index(top) if top in kids else 0
            span = 2 if category == "A" else 4
            window = kids[max(0, i - span): i + span + 1]
        for ch in window:
            add(ch)
    anchor_text = " ".join(index[a]["text"] for a in anchor_ids)
    for d in _defs_used(anchor_text, index)[:3]:
        add(d)
    if category in ("B", "C"):
        for a in anchor_ids:
            for cid in index[a].get("related_quantified", [])[: (4 if category == "C" else 2)]:
                add(cid, is_nearby=True)
    anchor_topics = {t for a in anchor_ids for t in index[a].get("topics", [])}
    anchor_parts = {index[a]["part"] for a in anchor_ids}
    for a in anchor_ids:
        rel = index[a].get("related", [])
        if category == "A":  # keep A focused: only related clauses in the same Part or on the same topic
            rel = [c for c in rel if index[c]["part"] in anchor_parts or anchor_topics & set(index[c].get("topics", []))][:2]
        for cid in rel[:4]:
            add(cid, is_nearby=True)

    pinned = []
    if part_scope:  # v1.1, item 10 above
        anchor_parts_all = {index[a]["part"] for a in anchor_ids}
        for p_ in sorted({index[c]["part"] for c in order} - anchor_parts_all):
            for cid in [SCOPE_CLAUSES.get(p_)] + PART_CORE.get(p_, []):
                if cid and cid in index and cid not in order:
                    order.append(cid)
                    pinned.append(cid)

    # Drop descendants of clauses already included in full (their text renders inside the parent).
    keep_always = set(anchor_ids) | set(extra_ids) | set(pinned)
    kept = []
    for cid in order:
        anc, covered = index[cid].get("parent"), False
        while anc and cid not in keep_always:
            if anc in order:
                covered = True
                break
            anc = index[anc].get("parent")
        if not covered:
            kept.append(cid)

    out, used = [], 0
    for cid in kept:
        n = len(index[cid]["text"]) + 120
        if out and used + n > max_chars and cid not in keep_always:
            continue
        out.append(cid)
        used += n
    if usage is not None:
        usage.update(c for c in out if c in nearby)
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
