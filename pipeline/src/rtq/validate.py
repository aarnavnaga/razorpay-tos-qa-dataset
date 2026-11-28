"""Deterministic validators. Each check returns (passed, detail); an example ships only if all pass.

The point of this layer is to catch, without an LLM, the failures that would make a compliance
assistant dangerous: citations to clauses that don't exist, quotes that aren't in the clause,
numbers that appear nowhere in the Terms, clause numbers invented in prose, and B/C examples
that don't actually behave like B/C.
"""
from __future__ import annotations

import json
import re

from pydantic import ValidationError
from rapidfuzz import fuzz

from .schema import GenOutput
from .textnorm import for_match, word_count

VAGUE_CLARIFY = re.compile(
    r"(tell|share|provide|give|send) (me |us )?(a bit |some )?(more )?(details|context|information|info)\b"
    r"|more (details|context|information)|can you elaborate|could you elaborate|what do you mean|anything else",
    re.I,
)
UNCERTAINTY_MARKERS = [
    "not specif", "silent", "doesn't say", "does not say", "doesn't specify", "does not specify", "unclear",
    "not defined", "doesn't define", "does not define", "no fixed", "not stated", "isn't stated",
    "doesn't settle", "does not settle", "don't settle", "do not settle", "doesn't address", "does not address",
    "don't say", "do not say", "don't specify", "do not specify", "don't define", "do not define", "no maximum",
    "no stated", "not set out", "left to", "not determined", "doesn't determine", "does not determine",
    "don't determine", "do not determine", "no definition", "isn't defined", "not addressed", "no timeline",
    "ambiguous", "uncertain", "isn't specified", "is not specified", "not spelled out", "doesn't spell out",
    "does not spell out", "don't spell out", "unresolved", "open question", "can't be settled", "cannot be settled",
    "doesn't resolve", "does not resolve", "don't resolve", "no threshold", "no cap", "not defined",
]
# Saying the Terms leave it open, the way people actually phrase it ("The Terms don't give you a number",
# "There's no concrete rule in the Terms"). A confident answer contains none of these.
UNCERTAINTY_RE = re.compile(
    r"\b(?:terms?|they|it|this clause|that clause|the clause|nothing)\s+(?:don't|doesn't|do not|does not|won't|can't|cannot|never)\s+"
    r"(?:\w+\s+)?(?:give|say|specify|tell|set|state|define|answer|settle|address|fix|cap|cover|determine|spell|put|provide|"
    r"resolve|list|name|include|explain|limit|mention|guarantee)"
    r"|\b(?:there's no|there is no|there are no|sets? no|gives? no|no|without any)\s+(?:[\w-]+\s+){0,2}?"
    r"(?:rule|number|timeline|date|deadline|threshold|cap|limit|standard|definition|criteria|"
    r"criterion|figure|maximum|duration|period|test|measure|percentage)s?\b|\bnever defined\b",
    re.I)
OVERCLAIM = re.compile(r"\b(definitely|certainly|guarantee[sd]?|for sure|rest assured|no risk)\b", re.I)
NEGATION = re.compile(r"\b(no|not|nothing|never|without|cannot|can't|isn't|doesn't|don't|won't|neither|nor)\b|n't\b", re.I)
DEFINED_TERMS = re.compile(
    r"\b(Facility Providers?|Escrow Account|Permissible Deductions|Razorpay PA|Chargeback Request|Transaction Amount|"
    r"Payment Instrument|Reserve Schedule|Hold Period|Withholding Term|Stipulated Percentage|Chargeback Documents|"
    r"Group Entities|Card Payment Network Rules)\b")
EFFECTIVE_DATE = re.compile(r"\b(?:1(?:st)?\s+January,?\s+2026|January\s+0?1,?\s+2026|01\.01\.2026)\b", re.I)
WORD_NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
             "ten": 10, "eleven": 11, "twelve": 12, "fourteen": 14, "fifteen": 15, "twenty": 20, "thirty": 30,
             "forty-five": 45, "forty": 40, "sixty": 60, "ninety": 90}
WORD_NUM_UNIT = re.compile(
    r"\b(" + "|".join(sorted(WORD_NUMS, key=len, reverse=True)) + r")\s+(?:\(\d+\)\s+)?(?:calendar\s+|working\s+|business\s+)?"
    r"(?:days?|hours?|weeks?|months?|years?)\b", re.I)
_NUM = r"\d+(?:\.\d+)*(?:\([a-z0-9]+\))*"
_PART = r"Part\s+A|Part\s+B,?\s+Part\s+[IVX]+[AB]?|Part\s+[IVX]+[AB]?"
CLAUSE_REF = re.compile(
    rf"(?P<part>{_PART})?[,\s]*"
    rf"\b[Cc]lauses?\s+(?P<nums>{_NUM}(?:(?:\s*,\s*(?:and\s+|or\s+)?|\s+(?:and|or|to|through)\s+|\s*[-\u2013]\s*){_NUM})*)"
    rf"(?:\s*(?:of|in|under)\s+(?:the\s+)?(?P<part_after>{_PART})|\s*\((?P<part_paren>{_PART})\))?"
)
PART_MENTION = re.compile(r"Part\s+A\b|Part\s+B,?\s+Part\s+[IVX]+[AB]?\b|Part\s+[IVX]+[AB]?\b")
NUM_TOKEN = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)(?![\w])")
LEAK_TERMS = re.compile(r"\b(clause|part [ab]\b|sub-clause|section \d)", re.I)


def parse_output(raw: str) -> tuple[GenOutput | None, str]:
    txt = raw.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", txt)
    start, end = txt.find("{"), txt.rfind("}")
    if start < 0 or end < 0:
        return None, "no JSON object found"
    try:
        data = json.loads(txt[start:end + 1])
    except json.JSONDecodeError as e:
        return None, f"invalid JSON: {e}"
    try:
        return GenOutput.model_validate(data), ""
    except ValidationError as e:
        return None, "schema: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:6])


class ClauseResolver:
    def __init__(self, index: dict[str, dict]):
        self.index = index
        self.alias = {a: cid for cid, c in index.items() for a in c.get("aliases", [])}

    def canon(self, cid: str) -> str | None:
        cid = cid.strip()
        if cid in self.index:
            return cid
        return self.alias.get(cid)

    def resolve_ref(self, part: str | None, num: str, default_parts: list[str]) -> str | None:
        parts = []
        if part:
            p = re.sub(r"\s+", " ", part.replace(",", "")).strip()
            if p == "Part A":
                parts = ["A"]
            else:
                m = re.search(r"Part ([IVX]+[AB]?)$", p)
                parts = [f"B.{m.group(1)}"] if m else []
        for pp in parts or default_parts:
            c = self.canon(f"{pp}.{num}")
            if c:
                return c
        return None


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in NUM_TOKEN.findall(text)}


def _ngrams(tokens: list[str], n: int) -> set[tuple]:
    return {tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1)}


def validate(out: GenOutput, category: str, slot: dict, context_ids: list[str], res: ClauseResolver, vcfg: dict) -> dict:
    checks: dict[str, tuple[bool, str]] = {}
    idx = res.index
    resp = out.response

    checks["category_fit"] = (out.category_fit.fits, "" if out.category_fit.fits else out.category_fit.reason[:200])

    # ---- structure per category
    problems = []
    if category == "A":
        if out.clarification or out.ambiguity:
            problems.append("A must not carry clarification/ambiguity blocks")
        if not (out.short_answer or "").strip():
            problems.append("A needs short_answer")
        if "?" in resp:
            problems.append("A response asks a question")
        if out.confidence != "high":
            problems.append("A confidence must be high")
    elif category == "B":
        cl = out.clarification
        if cl is None or out.ambiguity:
            problems.append("B needs clarification block and no ambiguity block")
        else:
            if cl.question.count("?") != 1 or not cl.question.strip().endswith("?"):
                problems.append("clarifying question must be one sentence ending in a single '?'")
            if resp.count("?") != 1:
                problems.append(f"response must ask exactly one question (found {resp.count('?')} '?')")
            asked = next((x for x in re.split(r"(?<=[.!?])\s+", resp) if "?" in x), "")
            if fuzz.token_set_ratio(for_match(cl.question), for_match(asked)) < 75:
                problems.append("the question in the response is not the clarifying question")
            if VAGUE_CLARIFY.search(cl.question):
                problems.append("clarifying question is generic")
            if len(cl.branches) < 2:
                problems.append("need >=2 branches")
            # Branches may rest on the same clause when the fact decides whether its obligation is triggered
            # (e.g. Part A 9.3 applies only if a network fine was levied); the judge checks that outcomes differ.
            if any(not b.clause_ids for b in cl.branches):
                problems.append("every branch must cite the clause it rests on")
            # v1.1: the two defects behind v1's weakest B examples, now enforced (see audit_v11.py)
            from . import audit_v11

            canon = {"gold": {"clarification": {"missing_fact": cl.missing_fact, "branches": [
                {"clause_ids": [res.canon(i) or i for i in b.clause_ids]} for b in cl.branches]}}}
            for fn in (lambda: audit_v11.branch_xref_consistency(canon, idx), lambda: audit_v11.generic_fact(canon)):
                msg = fn()
                if msg:
                    problems.append(msg)
            fu = out.followup
            if fu is None:
                problems.append("B needs a followup turn (the user's reply and the resolved answer)")
            elif not 0 <= fu.branch < len(cl.branches):
                problems.append(f"followup.branch {fu.branch} is not a branch index")
            else:
                if "?" in fu.response:
                    problems.append("the resolved answer in followup asks another question")
                if CLAUSE_REF.search(fu.user_reply) or PART_MENTION.search(fu.user_reply):
                    problems.append("the user's follow-up reply cites the Terms; users don't talk like that")
                want = set()
                for i in cl.branches[fu.branch].clause_ids:
                    c = res.canon(i)
                    if c:
                        want |= {c, idx[c].get("parent")} | set(idx[c].get("children", []))
                named = set()
                for m in CLAUSE_REF.finditer(fu.response):
                    part = m.group("part") or m.group("part_after") or m.group("part_paren")
                    prior = [part] if part else PART_MENTION.findall(resp + " " + fu.response[:m.start()])[-1:]
                    for num in re.findall(_NUM, m.group("nums")):
                        for p_ in prior:
                            named.add(res.resolve_ref(p_, num, []))
                if not (named & want):
                    problems.append("the resolved answer does not name a clause of the branch it resolves to")
    elif category == "C":
        am = out.ambiguity
        if am is None or out.clarification:
            problems.append("C needs ambiguity block and no clarification block")
        low = resp.lower().replace("’", "'")
        if not any(m in low for m in UNCERTAINTY_MARKERS) and not UNCERTAINTY_RE.search(low):
            problems.append("response never says the Terms leave this open")
        for m in OVERCLAIM.finditer(resp):
            if not NEGATION.search(resp[max(0, m.start() - 40):m.start()]):
                problems.append(f"overclaiming language: {m.group(0)!r}")
                break
        # v1 required escalate_to_human for every C; v1.1 sets escalation by risk (it was a label give-away)
        if out.confidence == "high":
            problems.append("C confidence cannot be high")
        if am is not None:
            for nm in am.near_misses_checked:
                cid = res.canon(nm)
                num = idx[cid].get("number") if cid else None
                if num and not re.search(rf"(?<![\d.]){re.escape(num)}(?![\d.])", resp):
                    problems.append(f"near miss {nm} is listed but not named in the response")
    checks["structure"] = (not problems, "; ".join(problems))

    # ---- citations
    ctx = set(context_ids)
    missing, outside, bad_quotes, lengths = [], [], [], []
    cited = set()
    for c in out.citations:
        cid = res.canon(c.clause_id)
        if cid is None:
            missing.append(c.clause_id)
            continue
        cited.add(cid)
        if cid not in ctx:
            outside.append(cid)
        q = for_match(c.quote)
        if q not in for_match(idx[cid]["text"]):
            where = [k for k, v in idx.items() if v["kind"] != "section" and q and q in for_match(v["own_text"])]
            bad_quotes.append(f"{c.clause_id}: quote not in clause" + (f" (found in {where[:2]})" if where else " (not in document)"))
        n = word_count(c.quote)
        if not (vcfg["min_quote_words"] <= n <= vcfg["max_quote_words"]):
            lengths.append(f"{c.clause_id}: {n} words")
    other_ids = []
    if out.clarification:
        other_ids += [i for b in out.clarification.branches for i in b.clause_ids]
    if out.ambiguity:
        other_ids += [i for k in out.ambiguity.known for i in k.clause_ids] + list(out.ambiguity.near_misses_checked)
    missing += [i for i in other_ids if res.canon(i) is None]
    checks["citations_exist"] = (not missing and bool(out.citations), f"unknown ids: {missing}" if missing else ("no citations" if not out.citations else ""))
    checks["citations_from_context"] = (not outside, f"cited outside provided context: {outside}" if outside else "")
    checks["quotes_verbatim"] = (not bad_quotes, "; ".join(bad_quotes))
    checks["quote_length"] = (not lengths, "; ".join(lengths))
    checks["has_primary_citation"] = (any(c.role == "primary" for c in out.citations), "")
    anchor_family = set()
    for a in slot["anchor_clause_ids"]:
        anchor_family |= {a, idx[a].get("parent")} | set(idx[a].get("children", []))
    checks["anchor_cited"] = (bool(cited & anchor_family), "" if cited & anchor_family else
                              f"none of the anchor clauses {slot['anchor_clause_ids']} is cited")

    # ---- clause numbers written in prose must exist and be among the cited clauses (or their family)
    family = set()
    for cid in cited:
        family.add(cid)
        p = idx[cid].get("parent")
        while p:
            family.add(p)
            p = idx[p].get("parent")
        family.update(idx[cid].get("children", []))
    near = set(res.canon(i) for i in (out.ambiguity.near_misses_checked if out.ambiguity else []) if res.canon(i))
    bad_refs = []
    full = resp + ("\n" + out.followup.response if out.followup else "")  # v1.1: the follow-up turn is checked too
    for m in CLAUSE_REF.finditer(full):
        part = m.group("part") or m.group("part_after") or m.group("part_paren")
        prior = [] if part else PART_MENTION.findall(full[:m.start()])
        for num in re.findall(_NUM, m.group("nums")):
            if not part and not prior:
                bad_refs.append(f"'Clause {num}' has no Part (the same number exists in several Parts)")
                continue
            if part:
                cid = res.resolve_ref(part, num, [])
            else:
                # A bare "Clause 3.6" refers to an earlier-named Part, as a reader would take it: the most
                # recent one in which that clause exists and is cited.
                cands = [res.resolve_ref(p_, num, []) for p_ in reversed(prior)]
                cid = next((c for c in cands if c and (c in family or c in near)), next((c for c in cands if c), None))
            if cid is None:
                bad_refs.append(f"{part} Clause {num} does not exist")
            elif cid not in family and cid not in near:
                bad_refs.append(f"{cid} mentioned but not cited")
    checks["prose_clause_refs"] = (not bad_refs, "; ".join(bad_refs))

    # ---- every number in the response must come from a cited clause (its own text, sub-items and parent
    # lead-in), a near miss the response names, or the user's question. Whole ancestor sections are NOT
    # allowed: a citation to one clause of Part A section 2 must not license every number in that section.
    def _own_tree(cid):
        txt = [idx[cid]["text"]]
        p = idx[cid].get("parent")
        if p and idx[p]["kind"] != "section":
            txt.append(idx[p]["own_text"])
        return " ".join(txt)

    stripped = CLAUSE_REF.sub(" ", full)
    stripped = EFFECTIVE_DATE.sub(" ", stripped)
    stripped = re.sub(r"\((?:shown as )?\d+\([a-z]+\)\)|\b\d+(?:\.\d+)*(?:\([a-z0-9]+\))+", " ", stripped)
    for cid in cited | family | near:  # bare clause numbers ("breaching 14.2(c)", "under 9.2.3") are references, not figures
        num = idx[cid].get("number")
        if num and "." in num:
            stripped = re.sub(rf"(?<![\d.]){re.escape(num)}(?![\d.])", " ", stripped)
    sources = [out.question] + ([out.followup.user_reply] if out.followup else []) + [_own_tree(c) for c in cited | near]
    allowed = set().union(*(_numbers(t) for t in sources))
    allowed_words = " ".join(sources).lower()
    stray = sorted(n for n in _numbers(stripped) if n not in allowed)
    for m in WORD_NUM_UNIT.finditer(stripped):
        w = m.group(1).lower()
        if w not in allowed_words and str(WORD_NUMS[w]) not in allowed:
            stray.append(m.group(0))
    checks["numbers_grounded"] = (not stray, f"numbers not in cited clauses or question: {stray}" if stray else "")

    # ---- question realism (assignment seed questions are the client's own wording: exempt)
    qp = []
    if not slot.get("fixed_question") and DEFINED_TERMS.search(out.question):
        qp.append(f"question uses the Terms' defined vocabulary ({DEFINED_TERMS.search(out.question).group(0)!r}); users don't talk like that")
    if not slot.get("fixed_question") and LEAK_TERMS.search(out.question):
        qp.append(f"question mentions Terms structure ({LEAK_TERMS.search(out.question).group(0)!r})")
    qtok = for_match(out.question).split()
    for aid in ([] if slot.get("fixed_question") else slot["anchor_clause_ids"]):
        if _ngrams(qtok, vcfg["leak_ngram"]) & _ngrams(for_match(idx[aid]["text"]).split(), vcfg["leak_ngram"]):
            qp.append(f"question copies an {vcfg['leak_ngram']}-word run from {aid}")
    qn = word_count(out.question)
    if not (6 <= qn <= 140):
        qp.append(f"question length {qn} words")
    checks["question_realism"] = (not qp, "; ".join(qp))

    rn = word_count(resp)
    checks["response_length"] = (25 <= rn <= vcfg["max_response_words"], f"{rn} words")

    if slot.get("fixed_question"):
        same = fuzz.ratio(for_match(out.question), for_match(slot["fixed_question"])) >= 95
        checks["fixed_question_kept"] = (same, "" if same else "assignment seed question was altered")

    return {k: {"passed": bool(v[0]), "detail": v[1]} for k, v in checks.items()}


def all_passed(checks: dict) -> bool:
    return all(c["passed"] for c in checks.values())


def failure_feedback(checks: dict) -> str:
    lines = [f"- {k}: {v['detail'] or 'failed'}" for k, v in checks.items() if not v["passed"]]
    return "\n".join(lines)
