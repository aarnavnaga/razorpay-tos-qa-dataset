"""v1.1 checks: the fixes proposed in the worst-3 analysis, implemented and run against the shipped
(frozen) dataset. They are reported, not enforced, so the v1 dataset and its evaluation stay exactly as
generated. They were written after reading the worst examples, so a hit on those is a regression test; where
else a check fires is what says whether it generalises. `blind_disagrees` and `silence_unverified` read judge
outputs (the blind call and the silence audit); the other two are deterministic.

- branch_xref_consistency: a B branch cites a clause that is "subject to" another clause, while that other
  clause is presented as applying only in a different branch (rtq-B-002: 4.3 is "Subject to clause 4.2").
- blind_disagrees: the blind judge, which sees only the question and the clauses, picks a different category
  than the label. The rubric judge passed two confident wrong A answers that this catches (rtq-A-009, rtq-A-018);
  as a gate it sends the example to review instead of shipping it.
- generic_fact: a B example whose decisive fact is one you could ask about almost any question: a branch
  rests only on a precedence/override clause, or the fact is "is there a separate signed agreement" (rtq-B-019).
- silence_unverified: a "the Terms don't say" claim that the full-document audit found addressed elsewhere
  (rtq-B-012, rtq-C-018); the generation-time fix is to run the same audit before an example ships.
"""
from __future__ import annotations

import re

GENERIC_FACT_CLAUSES = {"A.16.2"}  # "a separately executed offline agreement prevails"
GENERIC_FACT_TEXT = re.compile(r"offline agreement|separate(?:ly)? (?:signed|executed) (?:agreement|contract)|signed contract", re.I)


def branch_xref_consistency(ex: dict, index: dict) -> str | None:
    cl = ex["gold"].get("clarification")
    if not cl:
        return None
    branches = [set(b["clause_ids"]) for b in cl["branches"]]
    for i, b in enumerate(branches):
        for cid in b:
            r = index.get(cid)
            if not r:
                continue
            for x in r.get("xrefs", []):
                if f"ubject to {x['raw']}" not in r["own_text"]:
                    continue
                for y in x["resolved"]:
                    elsewhere = [j for j, o in enumerate(branches) if j != i and y in o]
                    if y not in b and elsewhere:
                        return (f"branch {i + 1} relies on {cid}, which is subject to {y}, but {y} is presented as "
                                f"applying only in branch {elsewhere[0] + 1}")
    return None


def blind_disagrees(ex: dict, blind_call: str | None) -> str | None:
    if blind_call and blind_call != ex["category"][0]:
        extra = " (the generator also dissented)" if "Generator dissent" in (ex.get("notes") or "") else ""
        return f"labelled {ex['category'][0]}, blind judge says {blind_call}{extra}"
    return None


def generic_fact(ex: dict) -> str | None:
    cl = ex["gold"].get("clarification")
    if not cl:
        return None
    for b in cl["branches"]:
        if b["clause_ids"] and set(b["clause_ids"]) <= GENERIC_FACT_CLAUSES:
            return f"a branch rests only on {sorted(b['clause_ids'])}, a precedence clause that applies to any question"
    if GENERIC_FACT_TEXT.search(cl.get("missing_fact", "")):
        return "the decisive fact is whether a separate agreement exists, which can be asked about any question"
    return None


def run(examples: list[dict], index: dict, blind: dict, silence_flagged: set[str]) -> dict[str, dict[str, str]]:
    out = {}
    for e in examples:
        hits = {}
        for name, fn in (("branch_xref_consistency", lambda: branch_xref_consistency(e, index)),
                         ("blind_disagrees", lambda: blind_disagrees(e, (blind.get(e["id"]) or {}).get("category"))),
                         ("generic_fact", lambda: generic_fact(e))):
            msg = fn()
            if msg:
                hits[name] = msg
        if e["id"] in silence_flagged:
            hits["silence_unverified"] = "a claimed gap is addressed elsewhere in the Terms (silence audit)"
        if hits:
            out[e["id"]] = hits
    return out
