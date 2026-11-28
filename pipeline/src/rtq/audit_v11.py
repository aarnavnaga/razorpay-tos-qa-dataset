"""Extra checks written after reading the worst examples of the first round. `validate.py` enforces the two
deterministic ones on every example; `blind_disagrees` reads a blind A/B/C call.

- branch_xref_consistency: a B branch cites a clause that is "subject to" another clause, while that other
  clause is presented as applying only in a different branch (rtq-B-002: 4.3 is "Subject to clause 4.2").
- blind_disagrees: the blind judge, which sees only the question and the clauses, picks a different category
  than the label.
- generic_fact: a B example whose decisive fact is one you could ask about almost any question: a branch
  rests only on a precedence/override clause, or the fact is "is there a separate signed agreement".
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
