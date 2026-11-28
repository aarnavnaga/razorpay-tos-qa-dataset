"""Steps 4-6: write each example, check it in code, re-check it before it ships, and assemble the dataset.

Per slot (``run_slot``):
  attempt 0 -> category_fit false (read from the raw JSON, before schema checks): try the slot's next
                 fallback anchor (max 2); assignment/scenario seeds have none and are reported as rejected
            -> validators pass: keep
            -> otherwise: one repair turn with the validator report (``repair_attempts``)
  repair still failing -> rejected (out/rejected.jsonl, with every failed check)

Then the pre-ship re-check (``run``): every candidate gets two Opus checks, a blind A/B/C call from the question
and clauses alone and a full-document audit of every "the Terms don't say" claim. A failure gets one feedback turn
and one more check; a planned slot that still fails tries its backup anchors, and reserve slots fill any category
that ends up short of ``per_category``. The brief's own questions always ship, with any objection in ``notes``.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from rapidfuzz import fuzz

from .config import Config, derived_seed
from .context import allowed_ids, assemble, render
from .llm import LLM, LLMRequest, write_manifest
from .schema import BEHAVIOR, CATEGORY_CODE, Example
from .textnorm import for_match
from .validate import ClauseResolver, all_passed, failure_feedback, parse_output, validate

PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
MAX_REANCHOR = 2


def _prompt(name: str) -> str:
    return (PROMPTS / name).read_text()


def prompt_sha() -> str:
    h = hashlib.sha256()
    for n in ("generate_system.md", "generate_user.md"):
        h.update(_prompt(n).encode())
    return h.hexdigest()


def build_request(cfg: Config, slot: dict, anchors: list[str], index: dict, attempt,
                  history: list[dict] | None = None) -> tuple[LLMRequest, list[str]]:
    g = cfg["generation"]
    if anchors == slot["anchor_clause_ids"] and slot.get("context_ids"):
        ctx = slot["context_ids"]  # assembled once by the planner (with the cross-slot reuse cap)
    else:
        ctx = assemble(anchors, slot["category"], index, g["context_max_chars"], extra_ids=slot.get("extra_context_ids", []),
                       part_scope=bool(slot.get("part_scope")))
    fixed = ""
    if slot.get("fixed_question"):
        fixed = (f"\nUse this exact user question, word for word, as \"question\": {slot['fixed_question']!r}\n"
                 "(It comes from the client's own list. Write the best response the current Terms support.)\n")
    hint = ""
    if slot.get("hint"):
        hint = ("\nScenario brief from the dataset designer (build the example on this; verify every detail "
                f"against the clause text and ignore anything the clauses don't support):\n{slot['hint']}\n")
    user = _prompt("generate_user.md").format(hint_block=hint,
        category_code=CATEGORY_CODE[slot["category"]], topic=slot["topic"], persona=slot["persona"],
        style=slot["style"], anchor_ids=", ".join(anchors), fixed_question_block=fixed,
        target_words=slot.get("target_words", 140),
        context=render(ctx, index),
    )
    messages = [{"role": "user", "content": user}] + (history or [])
    req = LLMRequest(
        model=g["model"], system=_prompt("generate_system.md"), messages=messages,
        temperature=g["temperature"], max_tokens=g["max_tokens"],
        seed=derived_seed(cfg.seed, "generate", slot["slot_id"], ",".join(anchors), str(attempt)),
        purpose=f"generate:{slot['slot_id']}:{','.join(anchors)}:a{attempt}",
        meta={"slot_id": slot["slot_id"], "category": slot["category"], "topic": slot["topic"], "attempt": attempt},
    )
    return req, allowed_ids(ctx, index)


def run_slot(cfg: Config, llm: LLM, slot: dict, index: dict, res: ClauseResolver) -> dict:
    """Returns {"status": "passed"|"rejected", ...}."""
    vcfg = cfg["validation"]
    anchor_options = [slot["anchor_clause_ids"]] + [[a] for a in slot.get("fallback_anchor_ids", [])][:MAX_REANCHOR]
    trail = []
    for anchors in anchor_options:
        history: list[dict] = []
        for attempt in range(cfg["generation"]["repair_attempts"] + 1):
            req, ctx_ids = build_request(cfg, slot, anchors, index, attempt, history)
            rec = llm.complete(req)
            if _refused(rec["content"]):  # the generator says this anchor can't honestly support the category
                trail.append({"anchors": anchors, "attempt": attempt, "request_key": rec["key"],
                              "failed": {"category_fit": _refusal_reason(rec["content"])}})
                if slot["origin"] == "assignment_seed" and attempt < cfg["generation"]["repair_attempts"]:
                    # The client's own labelled seed: the label is fixed, never silently dropped. Record the
                    # generator's dissent and ask for the best example under that label, scope stated plainly.
                    dissent = _refusal_reason(rec["content"])
                    history = history + [
                        {"role": "assistant", "content": rec["content"]},
                        {"role": "user", "content": "This question and its category come from the client's own labelled list, "
                         "so the category is fixed. Write the best example the current Terms support under that category: "
                         "set category_fit.fits to true, put your reservation in category_fit.reason, and state the clause's "
                         "exact scope and conditions in the response. Return the complete JSON object."},
                    ]
                    slot = {**slot, "_dissent": dissent}
                    continue
                break
            out, err = parse_output(rec["content"])
            s2 = {**slot, "anchor_clause_ids": anchors}
            checks = ({"schema": {"passed": False, "detail": err}} if out is None
                      else {"schema": {"passed": True, "detail": ""}, **validate(out, slot["category"], s2, ctx_ids, res, vcfg)})
            trail.append({"anchors": anchors, "attempt": attempt, "request_key": rec["key"],
                          "failed": {k: v["detail"] for k, v in checks.items() if not v["passed"]}})
            if all_passed(checks):
                return {"status": "passed", "out": out, "checks": checks, "rec": rec, "anchors": anchors,
                        "dissent": slot.get("_dissent"), "history": history,
                        "context_ids": ctx_ids, "attempts": len(trail), "trail": trail}
            if attempt == cfg["generation"]["repair_attempts"]:
                return {"status": "rejected", "trail": trail}  # a failed repair is final; no anchor-hopping
            history = history + [
                {"role": "assistant", "content": rec["content"]},
                {"role": "user", "content": "Your example failed these automatic checks:\n" + failure_feedback(checks)
                 + "\n\nFix every issue and return the complete JSON object again, following all the original rules."},
            ]
    return {"status": "rejected", "trail": trail}


def _raw_json(content: str) -> dict | None:
    t = content.strip()
    s, e = t.find("{"), t.rfind("}")
    try:
        return json.loads(t[s:e + 1]) if s >= 0 and e > s else None
    except json.JSONDecodeError:
        return None


def _refused(content: str) -> bool:
    d = _raw_json(content)
    return bool(d) and isinstance(d.get("category_fit"), dict) and d["category_fit"].get("fits") is False


def _refusal_reason(content: str) -> str:
    return str((_raw_json(content) or {}).get("category_fit", {}).get("reason", ""))[:1200]


def to_example(cfg: Config, slot: dict, r: dict, index: dict, lock: dict, ex_id: str) -> Example:
    out = r["out"]
    res = ClauseResolver(index)
    cits = []
    for c in out.citations:
        cid = res.canon(c.clause_id)
        cits.append({"clause_id": cid, "label": index[cid]["label"], "shown_as": index[cid].get("shown_as"),
                     "quote": c.quote, "role": c.role, "supports": c.supports,
                     "clause_sha256": hashlib.sha256(index[cid]["own_text"].encode()).hexdigest()})
    cat = CATEGORY_CODE[slot["category"]]
    rec = r["rec"]
    assistant_system = _prompt("assistant_system.md").strip()
    msgs = [{"role": "system", "content": assistant_system}, {"role": "user", "content": out.question},
            {"role": "assistant", "content": out.response}]
    if out.followup:
        msgs += [{"role": "user", "content": out.followup.user_reply}, {"role": "assistant", "content": out.followup.response}]
    return Example(
        id=ex_id, category=cat, expected_behavior=BEHAVIOR[cat], question=out.question,
        asker={"persona": slot["persona"], "style": slot["style"]},
        topics=sorted(set([slot["topic"], *out.topic_tags]))[:6],
        gold={"response": out.response, "short_answer": out.short_answer, "clarification": out.clarification,
              "ambiguity": out.ambiguity, "citations": cits, "followup": out.followup, "confidence": out.confidence,
              "escalate_to_human": out.escalate_to_human, "risk_level": out.risk_level},
        messages=msgs,
        source={"document": "Razorpay Payments: Terms and Conditions", "url": lock["url"],
                "effective": lock.get("banner_effective"), "captured_at_utc": lock.get("captured_at_utc"),
                "page_text_sha256": lock["page_text_sha256"], "parse_sha256": lock["parse_sha256"]},
        provenance={"origin": slot["origin"], "slot_id": slot["slot_id"], "anchor_clause_ids": r["anchors"],
                    "context_clause_ids": r["context_ids"], "scenario": out.scenario,
                    "designer_hint": slot.get("hint"),
                    "category_fit_reason": out.category_fit.reason, "attempts": r["attempts"],
                    "generator": {"model": rec["model"], "backend": rec.get("backend", ""),
                                  "fulfilled_by": rec.get("fulfilled_by"),
                                  "sampling_enforced": rec.get("backend") == "anthropic",
                                  "temperature": rec["temperature"],
                                  "seed": rec["seed"], "request_key": rec["key"],
                                  "prompt_id": "generate", "prompt_sha256": prompt_sha()},
                    "pipeline_version": cfg["pipeline_version"]},
        validation=r["checks"],
        notes=((slot.get("note") or "") + (f" Generator dissent on the label before the repair turn: {r['dissent']}"
                                           if r.get("dissent") else "")) or None,
    )


def dedup(examples: list[Example], threshold: int) -> tuple[list[Example], list[tuple[Example, str]]]:
    """Within a category: near-identical questions (token_sort_ratio, which unlike token_set_ratio doesn't
    score a short question contained in a longer one as 100), and B examples that turn on the same fact."""
    kept, dropped = [], []
    for e in examples:
        q = for_match(e.question)
        same = [k for k in kept if k.category == e.category]
        dup = next((k for k in same if fuzz.token_sort_ratio(q, for_match(k.question)) >= threshold), None)
        if dup is None and e.gold.clarification:
            mf = for_match(e.gold.clarification.missing_fact)
            dup = next((k for k in same if k.gold.clarification and
                        fuzz.token_sort_ratio(mf, for_match(k.gold.clarification.missing_fact)) >= threshold), None)
        if dup:
            dropped.append((e, f"near-duplicate of {dup.id}"))
        else:
            kept.append(e)
    return kept, dropped


# ====================================================================== the pre-ship re-check
from . import judge as _judge  # noqa: E402


def _gate_requests(cfg: Config, exs: list[dict], index: dict, tag: str) -> dict:
    g = cfg["gate"]
    reqs = {("blind", e["id"]): _judge.blind_request(cfg, e, index, tag=f"gate-{tag}", model=g["model"],
                                                     purpose_prefix="gate-blind") for e in exs}
    for n, (chunk, r) in enumerate(_judge.silence_requests(cfg, exs, index, per_request=g["silence_per_request"],
                                                          model=g["model"], tag=f"gate-{tag}", purpose_prefix="gate-silence")):
        reqs[("silence", f"{tag}-{n:02d}")] = (chunk, r)
    return reqs


def _run_gate(cfg: Config, llm: LLM, exs: list[dict], index: dict, tag: str) -> dict | None:
    """Returns {example_id: {"pass": bool, "blind": X, "blind_reason": str, "silence": [findings]}}."""
    reqs = _gate_requests(cfg, exs, index, tag)
    out = {e["id"]: {"blind": None, "blind_reason": "", "silence": [], "keys": []} for e in exs}
    for k, v in reqs.items():
        chunk, r = v if k[0] == "silence" else (None, v)
        rec = llm.complete(r)
        parsed = _judge._json(rec["content"]) or {}
        if k[0] == "blind":
            out[k[1]]["blind"] = parsed.get("category")
            out[k[1]]["blind_reason"] = parsed.get("reasoning", "")
            out[k[1]]["keys"].append(rec["key"])
        else:
            got = {x.get("claim_id"): x for x in parsed.get("results", [])}
            if set(got) != {c["claim_id"] for c in chunk}:
                raise SystemExit(f"[gate] {r.purpose}: the audit answered claims it was not given ({sorted(got)[:3]}...)")
            for c in chunk:
                x = got[c["claim_id"]]
                out[c["example_id"]]["keys"].append(rec["key"])
                if x.get("verdict") == "addressed":
                    out[c["example_id"]]["silence"].append({"claim": c["claim"], "clause_ids": x.get("clause_ids", []),
                                                            "explanation": x.get("explanation", "")})
    by_id = {e["id"]: e for e in exs}
    for i, v in out.items():
        v["pass"] = v["blind"] == by_id[i]["category"][0] and not v["silence"]
    return out


def _feedback(v: dict, ex: dict, index: dict) -> tuple[str, list[str]]:
    lines, add = ["An independent check of your example found problems:"], []
    if v["blind"] and v["blind"] != ex["category"][0]:
        lines.append(f"- A reviewer who saw only the question and the clauses (not your answer) chose category {v['blind']}, "
                     f"not {ex['category'][0]}. Their reasoning: {v['blind_reason']}")
    for f in v["silence"]:
        ids = [c for c in f["clause_ids"] if c in index]
        add += ids
        lines.append(f"- You wrote: \"{f['claim']}\". A full-document audit says this is addressed by {', '.join(ids) or 'other clauses'}: "
                     f"{f['explanation']}")
    add = list(dict.fromkeys(add))
    if add:
        lines.append("\nThe clauses the audit cites follow; you may now cite them.\n\n" + render(add, index))
    lines.append("\nRewrite the example so it is correct against the whole document and its category is the one a careful "
                 "reader would choose. The checks can be wrong: if you are sure a cited clause does not actually settle "
                 "the point, keep your claim, but name that clause in the response and say precisely why it does not "
                 "settle it. If the category no longer fits, set category_fit.fits to false and explain why. "
                 "Return the complete JSON object, following all the original rules.")
    return "\n".join(lines), add


def _feedback_turn(cfg: Config, llm: LLM, slot: dict, r: dict, v: dict, ex: dict, index: dict, res: ClauseResolver) -> dict:
    msg, add = _feedback(v, ex, index)
    history = (r.get("history") or []) + [{"role": "assistant", "content": r["rec"]["content"]}, {"role": "user", "content": msg}]
    req, ctx_ids = build_request(cfg, slot, r["anchors"], index, "gate1", history)
    rec = llm.complete(req)
    trail = r["trail"] + [{"anchors": r["anchors"], "attempt": "gate1", "request_key": rec["key"], "failed": {}}]
    if _refused(rec["content"]):
        trail[-1]["failed"] = {"category_fit": _refusal_reason(rec["content"])}
        return {"status": "rejected", "trail": trail}
    ctx_ids = list(dict.fromkeys(ctx_ids + allowed_ids(add, index)))
    out, err = parse_output(rec["content"])
    s2 = {**slot, "anchor_clause_ids": r["anchors"]}
    checks = ({"schema": {"passed": False, "detail": err}} if out is None
              else {"schema": {"passed": True, "detail": ""}, **validate(out, slot["category"], s2, ctx_ids, res, cfg["validation"])})
    trail[-1]["failed"] = {k: x["detail"] for k, x in checks.items() if not x["passed"]}
    if not all_passed(checks):
        return {"status": "rejected", "trail": trail}
    return {**r, "status": "passed", "out": out, "checks": checks, "rec": rec, "context_ids": ctx_ids,
            "attempts": len(trail), "trail": trail, "history": history}


def _dump(e: Example) -> str:
    d = json.loads(e.model_dump_json(by_alias=True))
    if d["gold"].get("followup") is None:
        d["gold"].pop("followup", None)
    return json.dumps(d, ensure_ascii=False)


def run(cfg: Config, llm: LLM, slots: list[dict], index: dict) -> dict:
    res = ClauseResolver(index)
    lock = json.loads(cfg.path("snapshot_lock").read_text())
    out_dir = cfg.path("out_dir")
    out_dir.mkdir(parents=True, exist_ok=True)
    order = [s["slot_id"] for s in slots]
    by_slot = {s["slot_id"]: s for s in slots}
    status: dict[str, dict] = {}
    rounds: dict[str, dict] = {}
    gate_keys: list[str] = []

    def new_id(slot):
        taken = {x["id"] for x in status.values() if x.get("id")}
        n = 1
        while f"rtq-{slot['category']}-{n:03d}" in taken:
            n += 1
        return f"rtq-{slot['category']}-{n:03d}"

    def write(sid):
        r = run_slot(cfg, llm, by_slot[sid], index, res)
        r["id"] = new_id(by_slot[sid])
        status[sid] = r

    def gate_round(tag, sids):
        exs = [json.loads(_dump(to_example(cfg, by_slot[sid], status[sid], index, lock, status[sid]["id"]))) for sid in sids]
        g = _run_gate(cfg, llm, exs, index, tag) if exs else {}
        rounds[tag] = {status[sid]["id"]: {"slot_id": sid, **{k: v for k, v in g[status[sid]["id"]].items() if k != "keys"}}
                       for sid in sids}
        for sid in sids:
            gate_keys.extend(g[status[sid]["id"]]["keys"])
        return {sid: (g[status[sid]["id"]], ex) for sid, ex in zip(sids, exs)}

    def finding(v):
        return f"blind call {v['blind']}" + (f"; {len(v['silence'])} gap claim(s) addressed elsewhere" if v["silence"] else "")

    # ---- 1. write every planned slot (reserves wait)
    for s in slots:
        if not s.get("reserve"):
            write(s["slot_id"])

    # ---- 2. re-check round 0 on every example that passed the code checks
    r0 = gate_round("r0", [sid for sid in order if status.get(sid, {}).get("status") == "passed"])
    # ---- 3. one feedback turn for each failure
    redo1 = []
    for sid, (v, ex) in r0.items():
        if v["pass"]:
            status[sid]["gate"] = "r0"
            continue
        s, prev = by_slot[sid], status[sid]
        r = _feedback_turn(cfg, llm, s, prev, v, ex, index, res)
        r["id"] = prev["id"]
        if r["status"] == "rejected" and s["origin"] == "assignment_seed":
            # The brief's own questions always ship: keep the version that passed validation and record that
            # the re-check disagreed and the generator, shown the finding, would not keep the label.
            why = r["trail"][-1]["failed"]
            status[sid] = {**prev, "trail": r["trail"], "gate": "failed-shipped", "gate_r0": {k: x for k, x in v.items() if k != "keys"},
                           "gate_note": f" Pre-ship re-check: {finding(v)} (label {s['category']}). Shown the finding, the "
                                        "generator also declined the label: " + str(why.get("category_fit") or why)[:400]}
            continue
        r["gate_r0"] = {k: x for k, x in v.items() if k != "keys"}
        status[sid] = r
        redo1.append(sid)
    # ---- 4. re-check round 1
    r1 = gate_round("r1", [sid for sid in redo1 if status[sid]["status"] == "passed"])
    for sid, (v, ex) in r1.items():
        if v["pass"]:
            status[sid]["gate"] = "r1"
        elif by_slot[sid]["origin"] == "assignment_seed":  # the brief's questions ship, with the finding recorded
            status[sid]["gate"] = "failed-shipped"
            status[sid]["gate_note"] = f" Pre-ship re-check: still flagged after one feedback turn ({finding(v)})."
        else:
            status[sid]["status"] = "rejected"
            status[sid]["gate_r1"] = {k: x for k, x in v.items() if k != "keys"}
    # ---- 5a. a rejected planned slot tries its unused backup anchors (written fresh, checked once, no feedback turn)
    repl = []
    for sid in order:
        r, s = status.get(sid), by_slot[sid]
        if not r or r["status"] != "rejected" or s["origin"] != "planned" or s.get("reserve"):
            continue
        tried = {tuple(t["anchors"]) for t in r.get("trail", [])}
        left = [a for a in s.get("fallback_anchor_ids", []) if (a,) not in tried]
        if not left:
            continue
        by_slot[sid] = {**s, "anchor_clause_ids": [left[0]], "fallback_anchor_ids": left[1:], "context_ids": None}
        r2 = run_slot(cfg, llm, by_slot[sid], index, res)
        r2["id"], r2["trail"] = r["id"], r.get("trail", []) + r2.get("trail", [])
        status[sid] = r2
        repl.append(sid)
    rf = gate_round("reanchor", [sid for sid in repl if status[sid]["status"] == "passed"])
    for sid, (v, ex) in rf.items():
        if v["pass"]:
            status[sid]["gate"] = "reanchor"
        else:
            status[sid]["status"] = "rejected"
            status[sid]["gate_reanchor"] = {k: x for k, x in v.items() if k != "keys"}
    # ---- 5b. reserves for categories that came up short, checked once (no feedback turn)
    target = cfg["plan"]["per_category"]
    shipped = Counter(by_slot[sid]["category"] for sid, r in status.items() if r["status"] == "passed")
    want = []
    for cat in "ABC":
        want += [s["slot_id"] for s in slots if s["category"] == cat and s.get("reserve")][:max(target - shipped[cat], 0)]
    for sid in want:
        write(sid)
    rr = gate_round("reserve", [sid for sid in want if status[sid]["status"] == "passed"])
    for sid, (v, ex) in rr.items():
        if v["pass"]:
            status[sid]["gate"] = "reserve"
        else:
            status[sid]["status"] = "rejected"
            status[sid]["gate_reserve"] = {k: x for k, x in v.items() if k != "keys"}

    # ---- write the dataset and the run's records
    exs = []
    for sid in order:
        r = status.get(sid)
        if r and r["status"] == "passed":
            e = to_example(cfg, by_slot[sid], r, index, lock, r["id"])
            if r.get("gate_note"):
                e.notes = (e.notes or "") + r["gate_note"]
            exs.append(e)
    kept, dropped = dedup(exs, cfg["validation"]["dedup_threshold"])
    with (out_dir / "dataset.jsonl").open("w") as f:
        for e in kept:
            f.write(_dump(e) + "\n")
    (out_dir / "generation_trail.json").write_text(json.dumps(
        {k: {"status": v["status"], "trail": v.get("trail", []), "gate": v.get("gate")} for k, v in status.items()},
        indent=1, ensure_ascii=False))
    used = [llm.get(t["request_key"]) for r in status.values() for t in r.get("trail", [])]
    write_manifest([u for u in used if u], out_dir / "llm_manifest_generate.jsonl")
    write_manifest([u for u in (llm.get(k) for k in dict.fromkeys(gate_keys)) if u], out_dir / "llm_manifest_gate.jsonl")
    with (out_dir / "gate.jsonl").open("w") as f:
        for tag, d in rounds.items():
            for eid, v in d.items():
                f.write(json.dumps({"round": tag, "example_id": eid, **v}, ensure_ascii=False) + "\n")
    with (out_dir / "rejected.jsonl").open("w") as f:
        for sid in order:
            r = status.get(sid)
            if r and r["status"] == "rejected":
                gate = r.get("gate_r1") or r.get("gate_reanchor") or r.get("gate_reserve")
                f.write(json.dumps({"slot_id": sid, "category": by_slot[sid]["category"],
                                    "reason": "failed the re-check" if gate else "failed validation", "gate": gate,
                                    "trail": r.get("trail", [])}, ensure_ascii=False) + "\n")
        for e, why in dropped:
            f.write(json.dumps({"slot_id": e.provenance.slot_id, "category": e.category, "reason": why,
                                "question": e.question}, ensure_ascii=False) + "\n")
    by_cat = Counter(e.category[0] for e in kept)
    seeds_lost = [s["slot_id"] for s in slots if s["origin"] == "assignment_seed" and status.get(s["slot_id"], {}).get("status") != "passed"]
    short = {c: by_cat[c] for c in "ABC" if by_cat[c] < 15}
    if short or seeds_lost:
        print(f"[generate] WARNING: categories below 15: {short}; the brief's questions not shipped: {seeds_lost}")
    return {"examples": len(kept), "by_category": dict(by_cat), "counts": dict(Counter(r["status"] for r in status.values())),
            "seeds_not_shipped": seeds_lost, "dropped_dupes": len(dropped),
            "recheck": {tag: dict(Counter("pass" if v["pass"] else "fail" for v in d.values())) for tag, d in rounds.items()},
            "llm": llm.stats}
