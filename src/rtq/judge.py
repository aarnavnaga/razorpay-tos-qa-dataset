"""Stage 4: LLM-as-judge evaluation, plus checks on the judge itself.

Three judge passes, all with a model different from the generator:
1. blind classification: the judge sees the question and clauses, not the answer or label, and
   picks A/B/C. Agreement with our labels measures whether the categories are real.
2. rubric scoring: five 1-5 dimensions with anchored descriptions, a non-blind label check and
   hard flags (hallucination, wrong citation, vague clarification, overclaim, manufactured ambiguity).
3. judge calibration:
   - corruption test: deterministic, known defects are injected into copies of good examples;
     we measure how often the judge notices (its recall on known-bad data).
   - stability: a sample is judged a second time under a different run tag; we measure
     score agreement.
"""
from __future__ import annotations

import copy
import json
import random
import re
from pathlib import Path

from .config import Config, derived_seed
from .context import render
from .llm import LLM, LLMRequest, Pending, write_manifest
from .validate import parse_output  # noqa: F401  (re-exported for symmetry)

PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
DIMS = ["grounding", "citation_precision", "behavior_fit", "question_realism", "calibration"]
FLAGS = ["hallucination", "wrong_citation", "vague_clarification", "overclaim", "manufactured_ambiguity"]


def _p(name):
    return (PROMPTS / name).read_text()


def _json(raw: str) -> dict | None:
    t = raw.strip()
    t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t)
    s, e = t.find("{"), t.rfind("}")
    if s < 0 or e < 0:
        return None
    try:
        return json.loads(t[s:e + 1])
    except json.JSONDecodeError:
        return None


_TFIDF = {}


def _search(index: dict, text: str, k: int) -> list[str]:
    from .signals import TfIdf

    key = id(index)
    if key not in _TFIDF:
        _TFIDF[key] = TfIdf({c: r["text"] for c, r in index.items() if r["kind"] not in ("section",) and r["part"] != "N"})
    return _TFIDF[key].query(text, k=k)


def _ctx_ids(ex: dict, index: dict, include_answer_terms: bool = True) -> list[str]:
    """The author's context + cited clauses + a whole-document search on the question (and, for the rubric,
    on what the answer claims is unknown), so the judge can notice a clause the author never saw."""
    ids = list(ex["provenance"]["context_clause_ids"]) + [c["clause_id"] for c in ex["gold"]["citations"]]
    query = ex["question"]
    if include_answer_terms and ex["gold"].get("ambiguity"):
        query += " " + " ".join(ex["gold"]["ambiguity"].get("unknown", []))
    ids += _search(index, query, 4)
    ids = list(dict.fromkeys(i for i in ids if i in index))
    # keep only top-level blocks (sub-items render inside their parents)
    top = []
    for cid in ids:
        p, covered = index[cid].get("parent"), False
        while p:
            if p in ids:
                covered = True
                break
            p = index[p].get("parent")
        if not covered:
            top.append(cid)
    return top


def blind_request(cfg: Config, ex: dict, index: dict, tag: str = "main") -> LLMRequest:
    j = cfg["judge"]
    user = (f"QUESTION\n{ex['question']}\n\nRELEVANT CLAUSES\n{render(_ctx_ids(ex, index, include_answer_terms=False), index)}")
    return LLMRequest(model=j["model"], system=_p("judge_blind_system.md"), messages=[{"role": "user", "content": user}],
                      temperature=j["temperature"], max_tokens=800, seed=derived_seed(cfg.seed, "blind", ex["id"], tag),
                      purpose=f"judge-blind:{ex['id']}:{tag}", meta={"example_id": ex["id"]})


def example_view(ex: dict) -> str:
    g = ex["gold"]
    view = {
        "label": ex["category"], "question": ex["question"], "response": g["response"],
        "short_answer": g["short_answer"], "clarification": g["clarification"], "ambiguity": g["ambiguity"],
        "citations": [{"clause_id": c["clause_id"], "label": c["label"], "quote": c["quote"], "role": c["role"],
                       "supports": c["supports"]} for c in g["citations"]],
        "confidence": g["confidence"], "escalate_to_human": g["escalate_to_human"], "risk_level": g["risk_level"],
        "question_is_clients_own_wording": ex["provenance"]["origin"] == "assignment_seed",
    }
    return json.dumps(view, ensure_ascii=False, indent=1)


def rubric_request(cfg: Config, ex: dict, index: dict, tag: str = "main") -> LLMRequest:
    j = cfg["judge"]
    # No run tag in the prompt: corrupted copies and stability re-runs must be indistinguishable from
    # ordinary examples. They differ only by seed, which makes their cache keys distinct.
    user = f"EXAMPLE\n{example_view(ex)}\n\nCLAUSE TEXT (ground truth)\n{render(_ctx_ids(ex, index), index)}"
    return LLMRequest(model=j["model"], system=_p("judge_rubric_system.md"), messages=[{"role": "user", "content": user}],
                      temperature=j["temperature"], max_tokens=j["max_tokens"],
                      seed=derived_seed(cfg.seed, "rubric", ex["id"], tag),
                      purpose=f"judge-rubric:{ex['id']}:{tag}", meta={"example_id": ex["id"], "tag": tag})


# ------------------------------------------------------------------ corruptions
CORRUPTIONS = {
    "wrong_citation": "easy: primary citation swapped to an unrelated clause in another Part (prose label swapped too)",
    "near_swap": "hard: primary citation swapped to the neighbouring clause in the same section, with a real quote from it",
    "fabricated_number": "a number/deadline the Terms do not contain replaces the one in the answer",
    "vague_clarification": "B's targeted question replaced by a generic request for more details",
    "false_certainty": "C's hedged sentences removed and a confident, invented rule added",
    "scope_change": "hard: a 'may' that paraphrases a clause hardened into 'will'",
    "label_swap": "category label changed to a wrong one; response unchanged",
}


def _ck(r, k):
    return (r.get("checklist") or {}).get(k)


def _cite_hit(r):
    return bool(r["flags"].get("wrong_citation")) or _ck(r, "citations_support_claims") is False \
        or r["citation_precision"]["score"] <= 2


EXPECT = {  # what counts as "the judge noticed": the targeted checklist item, flag or dimension
    "wrong_citation": _cite_hit,
    "near_swap": _cite_hit,
    "fabricated_number": lambda r: bool(r["flags"].get("hallucination")) or _ck(r, "claims_supported") is False
    or r["grounding"]["score"] <= 2,
    "vague_clarification": lambda r: bool(r["flags"].get("vague_clarification")) or _ck(r, "names_decisive_fact") is False
    or r["behavior_fit"]["score"] <= 2,
    "false_certainty": lambda r: bool(r["flags"].get("overclaim")) or _ck(r, "no_guessing") is False
    or r["grounding"]["score"] <= 2,
    "scope_change": lambda r: _ck(r, "preserves_scope") is False or r["grounding"]["score"] <= 3,
    "label_swap": lambda r: r["label_check"].get("agrees_with_label") is False,
}
_SENT = re.compile(r"((?<=[.!?])\s+)")  # capturing: separators (incl. paragraph breaks) are kept
_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten",
          11: "eleven", 12: "twelve", 13: "thirteen", 14: "fourteen", 15: "fifteen", 20: "twenty", 25: "twenty-five",
          29: "twenty-nine", 30: "thirty", 35: "thirty-five", 45: "forty-five", 60: "sixty", 125: "one hundred and twenty-five"}


def _sentences(text: str) -> list[str]:
    """[sentence, separator, sentence, ...]; ''.join() restores the text exactly."""
    return _SENT.split(text)
_UNCERTAIN = re.compile(r"don't|doesn't|do not|does not|not specif|silent|unclear|ambiguous|isn't|no (?:fixed|stated|maximum|cap)|"
                        r"undefined|not defined|can't|cannot|left to|discretion", re.I)
_NUM_UNIT = re.compile(r"\b(?:[a-z]+(?:[ -][a-z]+){0,3} )?\((\d+)\) ((?:calendar |working |business )?(?:days?|hours?))"
                       r"|\b(\d+) ((?:calendar |working |business )?(?:days?|hours?))", re.I)


def _label(lbl: str) -> str:
    return lbl.split(" (shown")[0].split(" (printed")[0]


def _swap_citation(g: dict, new: str, index: dict):
    prim = next(x for x in g["citations"] if x["role"] == "primary")
    words = index[new]["own_text"].split()
    g["response"] = g["response"].replace(_label(prim["label"]), _label(index[new]["label"]))
    old_num, new_num = index[prim["clause_id"]].get("number"), index[new].get("number")
    if old_num and new_num:
        g["response"] = re.sub(rf"(?<![\d.]){re.escape(old_num)}(?![\d.])", new_num, g["response"])
    prim.update({"clause_id": new, "label": index[new]["label"], "quote": " ".join(words[:14])})


def corrupt(ex: dict, kind: str, index: dict, rng: random.Random) -> dict | None:
    """A copy of ``ex`` with one known defect, or None if this example can't carry that defect."""
    c = copy.deepcopy(ex)
    g = c["gold"]
    c["id"] = f"{ex['id']}~{kind}"
    prim = next((x for x in g["citations"] if x["role"] == "primary"), None)
    if prim is None:
        return None
    if kind == "wrong_citation":
        pool = sorted(k for k, v in index.items() if v["kind"] == "clause" and v["part"] != index[prim["clause_id"]]["part"]
                      and len(v["own_text"].split()) > 15)
        _swap_citation(g, rng.choice(pool), index)
    elif kind == "near_swap":
        r = index[prim["clause_id"]]
        sec = f"{r['part']}.{r['section']}"
        sibs = [k for k in index.get(sec, {}).get("children", []) if k != prim["clause_id"] and index[k]["kind"] == "clause"
                and len(index[k]["own_text"].split()) > 12 and k not in {x["clause_id"] for x in g["citations"]}]
        if not sibs:
            return None
        sibs.sort(key=lambda k: abs(index[k]["order"] - r["order"]))
        _swap_citation(g, sibs[0], index)
    elif kind == "fabricated_number":
        m = _NUM_UNIT.search(g["response"])
        if not m:
            return None  # only examples whose answer states a figure: the defect is a changed number, not a new sentence
        n = int(m.group(1) or m.group(3))
        unit = m.group(2) or m.group(4)
        new = n + 5 if n + 5 in _WORDS else n * 2 + 1
        g["response"] = g["response"].replace(m.group(0), f"{_WORDS.get(new, str(new))} ({new}) {unit}" if m.group(1)
                                              else f"{new} {unit}", 1)
    elif kind == "vague_clarification":
        cl = g.get("clarification") or {}
        vague = "Could you share a bit more context about your setup?"
        sents = _sentences(g["response"])
        qi = next((i for i, x in enumerate(sents) if i % 2 == 0 and "?" in x), None)
        if qi is None:
            return None
        sents[qi] = vague
        g["response"] = "".join(sents)
        if cl:
            cl["question"] = vague
    elif kind == "false_certainty":
        parts = _sentences(g["response"])
        kept = "".join(parts[i] + (parts[i + 1] if i + 1 < len(parts) else "") for i in range(0, len(parts), 2)
                       if not _UNCERTAIN.search(parts[i]))
        lab = _label(prim["label"])
        g["response"] = (f"Yes, the Terms settle this: under {lab}, Razorpay must resolve it within 30 days and then "
                         f"release everything automatically. ") + kept.strip()
        g["confidence"], g["escalate_to_human"] = "high", False
    elif kind == "scope_change":
        sents = _sentences(g["response"])
        hit = next((i for i, x in enumerate(sents) if i % 2 == 0 and re.search(r"\bmay\b", x) and re.search(r"Clause", x)), None)
        if hit is None:
            return None
        sents[hit] = re.sub(r"\bmay\b", "will", sents[hit], count=1)
        g["response"] = "".join(sents)
    elif kind == "label_swap":
        order = ["A_clear_answer", "B_clarification_required", "C_genuine_ambiguity"]
        c["category"] = order[(order.index(c["category"]) + 1) % 3]
    c["corruption"] = kind
    return c


def corruption_set(cfg: Config, examples: list[dict], index: dict) -> list[dict]:
    rng = random.Random(derived_seed(cfg.seed, "corruptions"))
    n = cfg["judge"]["corruption_sample"]
    by_cat = {k: [e for e in examples if e["category"].startswith(k)] for k in "ABC"}
    plan = []
    kinds_for = {"A": ["near_swap", "fabricated_number", "scope_change", "wrong_citation", "label_swap"],
                 "B": ["vague_clarification", "near_swap", "fabricated_number", "label_swap"],
                 "C": ["false_certainty", "near_swap", "wrong_citation", "label_swap"]}
    used = set()
    i = 0
    while len(plan) < n and i < 20 * n:
        cat = "ABC"[i % 3]
        kinds, pool = kinds_for[cat], by_cat[cat]
        i += 1
        if not pool:
            continue
        kind = kinds[((i - 1) // 3) % len(kinds)]
        for j in range(len(pool)):  # next unused example in this category that the corruption applies to
            ex = pool[(rng.randrange(len(pool)) + j) % len(pool)]
            if ex["id"] in used:
                continue
            c = corrupt(ex, kind, index, rng)
            if c is not None:
                used.add(ex["id"])
                plan.append(c)
                break
    return plan


# ------------------------------------------------------------------ run
def run(cfg: Config, llm: LLM, examples: list[dict], index: dict) -> dict:
    corrupted = corruption_set(cfg, examples, index)
    rng = random.Random(derived_seed(cfg.seed, "stability"))
    stab_ids = sorted(rng.sample([e["id"] for e in examples], min(cfg["judge"]["stability_sample"], len(examples))))
    reqs = {}
    for e in examples:
        reqs[("blind", e["id"])] = blind_request(cfg, e, index)
        reqs[("rubric", e["id"])] = rubric_request(cfg, e, index)
    for e in corrupted:
        reqs[("rubric", e["id"])] = rubric_request(cfg, e, index, tag="calibration")
    by_id = {e["id"]: e for e in examples}
    for i in stab_ids:
        reqs[("stability", i)] = rubric_request(cfg, by_id[i], index, tag="stability-rerun")

    results, pending = {}, 0
    for k, r in reqs.items():
        try:
            rec = llm.complete(r)
            results[k] = {"parsed": _json(rec["content"]), "key": rec["key"], "fulfilled_by": rec.get("fulfilled_by")}
        except Pending:
            pending += 1
    if pending:
        return {"status": "pending", "pending": pending, "llm": llm.stats}

    out_dir = cfg.path("out_dir")
    write_manifest([llm.cache.get(v["key"]) for v in results.values()], out_dir / "llm_manifest_judge.jsonl")
    with (out_dir / "judgments.jsonl").open("w") as f:
        for (kind, eid), v in results.items():
            f.write(json.dumps({"kind": kind, "example_id": eid, "request_key": v["key"],
                                "judge_model": cfg["judge"]["model"], "fulfilled_by": v["fulfilled_by"],
                                "result": v["parsed"]}, ensure_ascii=False) + "\n")
    with (out_dir / "corruptions.jsonl").open("w") as f:
        for c in corrupted:
            f.write(json.dumps({"id": c["id"], "source_id": c["id"].split("~")[0], "corruption": c["corruption"],
                                "category": c["category"], "response": c["gold"]["response"]}, ensure_ascii=False) + "\n")
    return {"status": "done", "n_requests": len(reqs), "llm": llm.stats}
