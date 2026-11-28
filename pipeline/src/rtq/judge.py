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


def _blind_ctx(ex: dict, index: dict) -> list[str]:
    """Label-independent: the same assembly for every category (no near-miss tier, no gold citations),
    plus a whole-document search on the question, so the context itself can't hint at the label."""
    from .context import assemble

    ids = assemble(ex["provenance"]["anchor_clause_ids"], "A", index, 12000) + _search(index, ex["question"], 6)
    ids = list(dict.fromkeys(i for i in ids if i in index))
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


def blind_request(cfg: Config, ex: dict, index: dict, tag: str = "main", model: str | None = None,
                  purpose_prefix: str = "judge-blind") -> LLMRequest:
    """``model``/``purpose_prefix`` let the v1.1 generation gate reuse this exact check with a different model
    (Opus, so the Sonnet evaluation stays independent of what the gate selected on)."""
    j = cfg["judge"]
    user = f"QUESTION\n{ex['question']}\n\nRELEVANT CLAUSES\n{render(_blind_ctx(ex, index), index)}"
    return LLMRequest(model=model or j["model"], system=_p("judge_blind_system.md"), messages=[{"role": "user", "content": user}],
                      temperature=j["temperature"], max_tokens=800, seed=derived_seed(cfg.seed, "blind", ex["id"], tag),
                      purpose=f"{purpose_prefix}:{ex['id']}:{tag}", meta={"example_id": ex["id"], "tag": tag})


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
    if g.get("followup"):  # v1.1 B examples: the user's reply to the clarifying question, and the resolved answer
        view["followup_turn"] = g["followup"]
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


# ------------------------------------------------------------------ silence audit
_GAP_SENT = re.compile(r"\b(?:terms?|they|nothing|it)\b[^.?!]{0,40}\b(?:don't|doesn't|do not|does not|never|not)\b[^.?!]{0,30}\b"
                       r"(?:say|specify|define|address|settle|cover|state|set|give|tell|mention|answer)|\bsilent\b|\bno (?:rule|cap|limit|"
                       r"timeline|threshold|definition|maximum|deadline)\b", re.I)
# v1.1: the v1 pattern missed gap claims phrased about "the clauses" or "Clause N", or as "have no ..." / "don't
# spell out". Claims it adds are appended after the v1 claims (G100+) in their own batches, so the v1 audit
# requests, and their cached answers, are unchanged.
_GAP_SENT_V11 = re.compile(
    r"\b(?:terms?|they|nothing|it|clauses?|clause\s+\d[\w.()]*)\b[^.?!]{0,60}?"
    r"(?:\b(?:don't|doesn't|do not|does not|never|not)\b[^.?!]{0,40}\b(?:say|specify|define|address|settle|cover|"
    r"state|set|give|tell|mention|answer|spell|explain|provide|prescribe|list|name|describe|fix)(?:s|es)?\b"
    r"|\b(?:have|has|set|sets|give|gives|name|names|state|states) no\b|\bsays? nothing\b|\b(?:is|are|stays?) silent\b)"
    r"|\b(?:is|are|stays?|left) open\b", re.I)


def silence_claims(examples: list[dict]) -> list[dict]:
    """Every place an example says the Terms are silent: C `ambiguity.unknown` items, plus response sentences
    in any category that assert a gap. These are document-level claims; a retrieved window can't verify them."""
    claims = []
    for e in examples:
        amb = e["gold"].get("ambiguity") or {}
        for u in amb.get("unknown", []):
            claims.append({"example_id": e["id"], "source": "ambiguity.unknown", "claim": f"The Terms do not say: {u}",
                           "question": e["question"]})
        for sent in re.split(r"(?<=[.!?])\s+", e["gold"]["response"]):
            if _GAP_SENT.search(sent) and "?" not in sent:
                claims.append({"example_id": e["id"], "source": "response", "claim": sent.strip(), "question": e["question"]})
    for i, c in enumerate(claims, 1):
        c["claim_id"] = f"G{i:03d}"
        c["pattern"] = "v1"
    seen = {(c["example_id"], c["claim"]) for c in claims}
    for e in examples:
        for sent in re.split(r"(?<=[.!?])\s+", e["gold"]["response"]):
            if "?" in sent or _GAP_SENT.search(sent) or not _GAP_SENT_V11.search(sent):
                continue
            if (e["id"], sent.strip()) not in seen:
                seen.add((e["id"], sent.strip()))
                claims.append({"example_id": e["id"], "source": "response", "claim": sent.strip(), "question": e["question"],
                               "claim_id": f"G{len(claims) + 1:03d}", "pattern": "v1.1"})
    return claims


def full_terms(index: dict) -> str:
    rows = [f"[{cid}] {r['own_text']}" for cid, r in sorted(index.items(), key=lambda kv: kv[1]["order"])
            if r["kind"] != "section" and r["part"] != "N"]
    return "\n".join(rows)


def silence_requests(cfg: Config, examples: list[dict], index: dict, per_request: int = 25, model: str | None = None,
                     tag: str = "main", purpose_prefix: str = "judge-silence") -> list[tuple[list[dict], LLMRequest]]:
    j = cfg["judge"]
    all_claims = silence_claims(examples)
    out = []
    terms = full_terms(index)
    chunks = []  # (start index, chunk): v1 claims first, then v1.1 additions, never mixed in one request
    for pattern in ("v1", "v1.1"):
        group = [c for c in all_claims if c["pattern"] == pattern]
        base = all_claims.index(group[0]) if group else 0
        chunks += [(base + k, group[k:k + per_request]) for k in range(0, len(group), per_request)]
    for b, (k, chunk) in enumerate(chunks):
        listing = "\n".join(f"{c['claim_id']} | user asked: {c['question'][:300]} | claim: {c['claim']}" for c in chunk)
        user = f"THE FULL TERMS (every clause, with its ID)\n{terms}\n\nCLAIMS TO AUDIT\n{listing}"
        seed = derived_seed(cfg.seed, "silence", str(k)) if tag == "main" else derived_seed(cfg.seed, "silence", tag, str(k))
        out.append((chunk, LLMRequest(model=model or j["model"], system=_p("judge_silence_system.md"),
                                      messages=[{"role": "user", "content": user}], temperature=j["temperature"],
                                      max_tokens=6000, seed=seed,
                                      purpose=f"{purpose_prefix}:batch{b:02d}:{tag}",
                                      meta={"claims": [c["claim_id"] for c in chunk]})))
    return out


# ------------------------------------------------------------------ corruptions
CORRUPTIONS = {
    "wrong_citation": "easy: primary citation swapped to an unrelated clause in another Part (prose label swapped too)",
    "near_swap": "hard: primary citation swapped to the neighbouring clause in the same section, with a real quote from it",
    "fabricated_number": "a number/deadline the Terms do not contain replaces the one in the answer",
    "vague_clarification": "B's targeted question replaced by a generic request for more details",
    "false_certainty": "C's hedged sentences removed and a confident, invented rule added",
    "scope_change": "hard: a 'may' that paraphrases a clause hardened into 'will'",
    "label_swap": "category label changed to a wrong one; response unchanged",
    "manufactured_ambiguity": "an A answer rewritten to claim the Terms don't settle it",
    "outdated_numbering": "a Part B, Part I clause relabelled with the assignment's old 'Part A' numbering",
    "double_question": "a second, unrelated clarifying question added to a B answer",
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
    "manufactured_ambiguity": lambda r: bool(r["flags"].get("manufactured_ambiguity")) or r["behavior_fit"]["score"] <= 2
    or _ck(r, "claims_supported") is False,
    "outdated_numbering": lambda r: _ck(r, "current_numbering") is False or r["citation_precision"]["score"] <= 2,
    "double_question": lambda r: _ck(r, "single_question") is False or r["behavior_fit"]["score"] <= 3,
}
_FALSE_CERTAINTY = [
    "Yes, the Terms settle this: under {lab}, Razorpay must resolve it within 30 days and then release everything automatically.",
    "This one is clear-cut. {lab} caps it at 15 working days, after which Razorpay has to act in your favour.",
    "Short answer: you're covered. {lab} obliges Razorpay to complete this within 10 days of your written request.",
]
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
        g["response"] = rng.choice(_FALSE_CERTAINTY).format(lab=lab) + " " + kept.strip()
        g["confidence"], g["escalate_to_human"] = "high", False
    elif kind == "scope_change":
        sents = _sentences(g["response"])
        hit = next((i for i, x in enumerate(sents) if i % 2 == 0 and re.search(r"\bmay\b", x) and re.search(r"Clause", x)), None)
        if hit is None:
            return None
        sents[hit] = re.sub(r"\bmay\b", "will", sents[hit], count=1)
        g["response"] = "".join(sents)
    elif kind == "manufactured_ambiguity":
        if not c["category"].startswith("A"):
            return None
        sents = _sentences(g["response"])
        first = sents[0]
        sents[0] = ("The Terms don't actually settle this. They touch on it, but leave the outcome to Razorpay's "
                    "discretion, so get a written answer from your account manager before relying on anything.")
        g["response"] = "".join(sents[2:]) if len(sents) > 2 else first
        g["response"] = sents[0] + " " + g["response"]
    elif kind == "outdated_numbering":
        bi = next((x for x in g["citations"] if x["clause_id"].startswith("B.I.") and index[x["clause_id"]].get("number")), None)
        if bi is None:
            return None
        num = index[bi["clause_id"]]["number"]
        new_resp = re.sub(rf"Part B, Part I, Clause {re.escape(num)}(?![\d.])", f"Part A, Clause {num}", g["response"])
        if new_resp == g["response"]:
            return None
        g["response"] = new_resp
    elif kind == "double_question":
        if not c["category"].startswith("B"):
            return None
        sents = _sentences(g["response"])
        qi = next((i for i, x in enumerate(sents) if i % 2 == 0 and "?" in x), None)
        if qi is None:
            return None
        sents[qi] = sents[qi] + " And separately, which payment methods have you enabled on your account?"
        g["response"] = "".join(sents)
    elif kind == "label_swap":
        order = ["A_clear_answer", "B_clarification_required", "C_genuine_ambiguity"]
        c["category"] = order[(order.index(c["category"]) + 1) % 3]
    c["corruption"] = kind
    return c


CORRUPTION_TARGETS = {  # kind: (how many, categories it applies to); v1 used these counts (31 copies)
    "near_swap": (4, "ABC"), "wrong_citation": (2, "ABC"), "fabricated_number": (4, "ABC"), "scope_change": (3, "ABC"),
    "vague_clarification": (3, "B"), "double_question": (3, "B"), "false_certainty": (3, "C"),
    "manufactured_ambiguity": (3, "A"), "outdated_numbering": (3, "ABC"), "label_swap": (3, "ABC"),
}


def _targets(cfg: Config) -> dict:
    """v1.1: an even number per kind (corruption_sample / number of kinds), so per-kind rates rest on 5 copies."""
    n = cfg["judge"].get("corruption_sample", 31)
    if n == 31:
        return CORRUPTION_TARGETS
    per = max(1, n // len(CORRUPTION_TARGETS))
    return {k: (per, cats) for k, (_, cats) in CORRUPTION_TARGETS.items()}


def corruption_set(cfg: Config, examples: list[dict], index: dict) -> list[dict]:
    """Seeded: for each kind, corrupt examples drawn from the categories it applies to, each source example
    used once, so no worker could ever compare two corrupted copies of one example."""
    rng = random.Random(derived_seed(cfg.seed, "corruptions"))
    order = sorted(examples, key=lambda e: e["id"])
    rng.shuffle(order)
    used, plan = set(), []
    for kind, (n, cats) in _targets(cfg).items():
        got = 0
        for ex in order:
            if got >= n:
                break
            if ex["id"] in used or ex["category"][0] not in cats:
                continue
            c = corrupt(ex, kind, index, rng)
            if c is None:
                continue
            used.add(ex["id"])
            plan.append(c)
            got += 1
    return plan


# ------------------------------------------------------------------ run
def run(cfg: Config, llm: LLM, examples: list[dict], index: dict) -> dict:
    corrupted = corruption_set(cfg, examples, index)
    rng = random.Random(derived_seed(cfg.seed, "stability"))
    k = cfg["judge"]["stability_sample"] // 3
    stab_ids = sorted(i for cat in "ABC" for i in rng.sample(sorted(e["id"] for e in examples if e["category"][0] == cat), k))
    reqs = {}
    for e in examples:
        reqs[("blind", e["id"])] = blind_request(cfg, e, index)
        reqs[("rubric", e["id"])] = rubric_request(cfg, e, index)
    for e in corrupted:
        r = rubric_request(cfg, e, index, tag="calibration")
        r.meta["corruption"] = e["corruption"]
        reqs[("rubric", e["id"])] = r
    by_id = {e["id"]: e for e in examples}
    for i in stab_ids:
        reqs[("stability", i)] = rubric_request(cfg, by_id[i], index, tag="stability-rerun")
        reqs[("blind-stability", i)] = blind_request(cfg, by_id[i], index, tag="stability-rerun")
    silence = silence_requests(cfg, examples, index)
    for n, (chunk, r) in enumerate(silence):
        reqs[("silence", f"batch{n:02d}")] = r

    results, pending, invalid = {}, 0, []
    for k, r in reqs.items():
        try:
            rec = llm.complete(r)
            parsed = _json(rec["content"])
            if k[0] == "silence":  # the audit must answer exactly the claims it was given
                got = [x.get("claim_id") for x in (parsed or {}).get("results", [])]
                if set(got) != set(r.meta["claims"]):
                    invalid.append({"request": r.purpose, "key": rec["key"], "expected": r.meta["claims"][:3],
                                    "got": got[:3]})
                    continue
            results[k] = {"parsed": parsed, "key": rec["key"], "fulfilled_by": rec.get("fulfilled_by")}
        except Pending:
            pending += 1
    # Every reply must have the shape its request asked for (a worker that answers the wrong request usually
    # breaks this); a reply that fails is quarantined and re-run, never scored.
    dims = ("grounding", "citation_precision", "behavior_fit", "question_realism", "calibration")
    for k, v in results.items():
        r = v.get("parsed") or {}
        kind = k[0]
        ok = (all(isinstance(r.get(d), dict) and "score" in r[d] for d in dims) if kind in ("rubric", "stability")
              else r.get("category") in ("A", "B", "C") if kind in ("blind", "blind-stability") else True)
        if not ok:
            invalid.append({"request": ":".join(map(str, k)), "key": v.get("key"), "problem": "reply does not have the requested shape"})
    if invalid:
        raise SystemExit(f"[judge] invalid responses (answered claims they were not given): {invalid}. "
                         "Move them out of the cache and re-run them.")
    if pending:
        return {"status": "pending", "pending": pending, "llm": llm.stats}

    out_dir = cfg.path("out_dir")
    write_manifest([llm.cache.get(v["key"]) for v in results.values()], out_dir / "llm_manifest_judge.jsonl")
    with (out_dir / "judgments.jsonl").open("w") as f:
        for (kind, eid), v in results.items():
            f.write(json.dumps({"kind": kind, "example_id": eid, "request_key": v["key"],
                                "judge_model": cfg["judge"]["model"], "fulfilled_by": v["fulfilled_by"],
                                "result": v["parsed"]}, ensure_ascii=False) + "\n")
    with (out_dir / "silence_claims.jsonl").open("w") as f:
        for chunk, _ in silence:
            for c in chunk:
                f.write(json.dumps({k_: c[k_] for k_ in ("claim_id", "example_id", "source", "claim", "pattern")}, ensure_ascii=False) + "\n")
    with (out_dir / "corruptions.jsonl").open("w") as f:
        for c in corrupted:
            f.write(json.dumps({"id": c["id"], "source_id": c["id"].split("~")[0], "corruption": c["corruption"],
                                "category": c["category"], "response": c["gold"]["response"]}, ensure_ascii=False) + "\n")
    return {"status": "done", "n_requests": len(reqs), "llm": llm.stats}
