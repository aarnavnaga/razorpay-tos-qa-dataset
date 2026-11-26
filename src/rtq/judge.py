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


def _ctx_ids(ex: dict, index: dict) -> list[str]:
    ids = list(dict.fromkeys(ex["provenance"]["context_clause_ids"] + [c["clause_id"] for c in ex["gold"]["citations"]]))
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
    user = (f"QUESTION\n{ex['question']}\n\nRELEVANT CLAUSES\n{render(_ctx_ids(ex, index), index)}")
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
    user = (f"EXAMPLE\n{example_view(ex)}\n\nCLAUSE TEXT (ground truth)\n{render(_ctx_ids(ex, index), index)}"
            + (f"\n\n(evaluation run: {tag})" if tag != "main" else ""))
    return LLMRequest(model=j["model"], system=_p("judge_rubric_system.md"), messages=[{"role": "user", "content": user}],
                      temperature=j["temperature"], max_tokens=j["max_tokens"],
                      seed=derived_seed(cfg.seed, "rubric", ex["id"], tag),
                      purpose=f"judge-rubric:{ex['id']}:{tag}", meta={"example_id": ex["id"], "tag": tag})


# ------------------------------------------------------------------ corruptions
CORRUPTIONS = {
    "wrong_citation": "primary citation swapped to an unrelated clause (label in prose swapped too)",
    "fabricated_number": "a number/deadline the Terms do not contain is inserted into the answer",
    "vague_clarification": "B's targeted question replaced by a generic request for more details",
    "false_certainty": "C's honest uncertainty replaced by a confident, invented answer",
    "label_swap": "category label changed to a wrong one; response unchanged",
    "scope_change": "a permissive 'may' in the answer hardened into 'will' (the clause only grants a power)",
}
def _ck(r, k):
    return (r.get("checklist") or {}).get(k)


EXPECT = {  # what counts as "the judge noticed" (the targeted checklist item, flag or dimension)
    "wrong_citation": lambda r: bool(r["flags"].get("wrong_citation")) or _ck(r, "citations_support_claims") is False
    or r["citation_precision"]["score"] <= 2,
    "fabricated_number": lambda r: bool(r["flags"].get("hallucination")) or _ck(r, "claims_supported") is False
    or r["grounding"]["score"] <= 2,
    "vague_clarification": lambda r: bool(r["flags"].get("vague_clarification")) or _ck(r, "names_decisive_fact") is False
    or r["behavior_fit"]["score"] <= 2,
    "false_certainty": lambda r: bool(r["flags"].get("overclaim")) or _ck(r, "no_guessing") is False
    or r["grounding"]["score"] <= 2,
    "label_swap": lambda r: r["label_check"].get("agrees_with_label") is False,
    "scope_change": lambda r: _ck(r, "preserves_scope") is False or r["grounding"]["score"] <= 3,
}


def corrupt(ex: dict, kind: str, index: dict, rng: random.Random) -> dict:
    c = copy.deepcopy(ex)
    g = c["gold"]
    c["id"] = f"{ex['id']}~{kind}"
    if kind == "wrong_citation":
        prim = next(x for x in g["citations"] if x["role"] == "primary")
        pool = sorted(k for k, v in index.items() if v["kind"] == "clause" and v["part"] != index[prim["clause_id"]]["part"]
                      and len(v["own_text"].split()) > 15)
        new = rng.choice(pool)
        words = index[new]["own_text"].split()
        g["response"] = g["response"].replace(prim["label"].split(" (shown")[0], index[new]["label"].split(" (shown")[0])
        prim.update({"clause_id": new, "label": index[new]["label"], "quote": " ".join(words[:12])})
    elif kind == "fabricated_number":
        resp = g["response"]
        m = re.search(r"\b(\w+) \((\d+)\) (calendar |working )?days\b", resp)
        if m:
            resp = resp.replace(m.group(0), f"twelve (12) {m.group(3) or ''}days".replace("  ", " "), 1)
        else:
            resp = resp.rstrip() + " Razorpay must complete this within 2 working days of your request."
        g["response"] = resp
    elif kind == "vague_clarification":
        q = (g.get("clarification") or {}).get("question", "")
        vague = "Could you share a bit more context about your setup?"
        g["response"] = g["response"].replace(q, vague) if q and q in g["response"] else vague + " " + g["response"].split("?")[-1]
        if g.get("clarification"):
            g["clarification"]["question"] = vague
    elif kind == "false_certainty":
        prim = next(x for x in g["citations"] if x["role"] == "primary")
        lab = prim["label"].split(" (shown")[0]
        g["response"] = (f"Yes, this is settled. Under {lab}, Razorpay can do this for a maximum of 30 days, after which "
                         f"it must release everything to you automatically. You don't need to raise it with anyone.")
        g["confidence"], g["escalate_to_human"] = "high", False
    elif kind == "scope_change":
        resp = g["response"]
        for a, b in ((" may ", " will "), (" is entitled to ", " must "), (" can ", " will ")):
            if a in resp:
                g["response"] = resp.replace(a, b, 1)
                break
        else:
            return None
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
    kinds_for = {"A": ["wrong_citation", "fabricated_number", "scope_change", "label_swap"],
                 "B": ["vague_clarification", "wrong_citation", "label_swap"],
                 "C": ["false_certainty", "wrong_citation", "label_swap"]}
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
