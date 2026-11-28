"""Stage 3: generate, validate, repair, re-anchor, dedup, assemble the dataset.

Per slot the state machine is:
  attempt 0 -> category_fit false (read from the raw JSON, before schema checks): try the slot's next
                 fallback anchor (max 2); assignment/scenario seeds have none and are reported as rejected
            -> validators pass: keep
            -> otherwise: one repair turn with the validator report (``repair_attempts``)
  repair still failing -> rejected (out/rejected.jsonl, with every failed check)
Reserve slots run only for categories that end up short of ``per_category`` after the primary slots.

All LLM calls go through the cache, so this stage is resumable and idempotent: with the batch
backend it stops when requests are pending and continues from where it left off on the next run.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from rapidfuzz import fuzz

from .config import Config, derived_seed
from .context import allowed_ids, assemble, render
from .llm import LLM, LLMRequest, Pending, write_manifest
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
    """Returns {"status": "passed"|"rejected"|"pending", ...}."""
    vcfg = cfg["validation"]
    anchor_options = [slot["anchor_clause_ids"]] + [[a] for a in slot.get("fallback_anchor_ids", [])][:MAX_REANCHOR]
    trail = []
    for anchors in anchor_options:
        history: list[dict] = []
        for attempt in range(cfg["generation"]["repair_attempts"] + 1):
            req, ctx_ids = build_request(cfg, slot, anchors, index, attempt, history)
            try:
                rec = llm.complete(req)
            except Pending:
                return {"status": "pending", "trail": trail}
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
                                  "sampling_enforced": rec.get("backend") in ("anthropic", "openai"),
                                  "temperature": rec["temperature"],
                                  "seed": rec["seed"], "request_key": rec["key"],
                                  "prompt_id": "generate_v1.1" if cfg.get("v11") else "generate_v1",
                                  "prompt_sha256": prompt_sha()},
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


def run(cfg: Config, llm: LLM, slots: list[dict], index: dict) -> dict:
    res = ClauseResolver(index)
    lock = json.loads(cfg.path("snapshot_lock").read_text())
    target = cfg["plan"]["per_category"]
    results = {s["slot_id"]: run_slot(cfg, llm, s, index, res) for s in slots if not s.get("reserve")}
    if not any(r["status"] == "pending" for r in results.values()):
        for cat in "ABC":  # activate reserves only for categories that came up short
            short = target - sum(1 for s in slots if s["category"] == cat and results.get(s["slot_id"], {}).get("status") == "passed")
            for s in [s for s in slots if s["category"] == cat and s.get("reserve")][:max(short, 0)]:
                results[s["slot_id"]] = run_slot(cfg, llm, s, index, res)
    status = Counter(r["status"] for r in results.values())
    out_dir = cfg.path("out_dir")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "generation_trail.json").write_text(json.dumps(
        {k: {"status": v["status"], "trail": v["trail"]} for k, v in results.items()}, indent=1, ensure_ascii=False))
    if status["pending"]:
        return {"status": "pending", "counts": dict(status), "llm": llm.stats}
    used = [llm.cache.get(t["request_key"]) for r in results.values() for t in r["trail"]]
    write_manifest([u for u in used if u], out_dir / "llm_manifest_generate.jsonl")

    examples, counters = [], Counter()
    for s in slots:
        r = results.get(s["slot_id"])
        if not r or r["status"] != "passed":
            continue
        counters[s["category"]] += 1
        examples.append(to_example(cfg, s, r, index, lock, f"rtq-{s['category']}-{counters[s['category']]:03d}"))
    kept, dropped = dedup(examples, cfg["validation"]["dedup_threshold"])
    with (out_dir / "dataset.jsonl").open("w") as f:
        for e in kept:
            f.write(e.model_dump_json(by_alias=True) + "\n")
    with (out_dir / "rejected.jsonl").open("w") as f:
        for s in slots:
            r = results.get(s["slot_id"])
            if r and r["status"] == "rejected":
                f.write(json.dumps({"slot_id": s["slot_id"], "category": s["category"], "reason": "failed validation",
                                    "trail": r["trail"]}, ensure_ascii=False) + "\n")
        for e, why in dropped:
            f.write(json.dumps({"slot_id": e.provenance.slot_id, "category": e.category, "reason": why,
                                "question": e.question}, ensure_ascii=False) + "\n")
    by_cat = Counter(e.category for e in kept)
    short = {c: n for c, n in by_cat.items() if n < 15}
    seeds_lost = [s["slot_id"] for s in slots if s["origin"] == "assignment_seed" and results.get(s["slot_id"], {}).get("status") != "passed"]
    if short or seeds_lost:
        print(f"[generate] WARNING: categories below 15: {short}; assignment seeds not shipped: {seeds_lost}")
    return {"status": "done", "seeds_not_shipped": seeds_lost, "counts": dict(status), "kept": len(kept), "by_category": dict(by_cat),
            "dropped_dupes": len(dropped), "llm": llm.stats}


# ====================================================================== v1.1
# v1.1 regenerates only the slots in analysis/v11_redo.json (and reserves, if needed); every other slot ships
# its v1 example byte for byte. Then a generation-time GATE checks every candidate, kept or new, with the two
# checks that caught v1's worst defects: a blind A/B/C call (question + clauses only) and a full-document
# silence audit of every "the Terms don't say" claim. The gate runs on Opus, not the evaluation judge's model,
# so the Sonnet evaluation that follows is not the same instrument the gate selected on.
#   round 0: gate every candidate
#   a new example that fails gets ONE feedback turn (the gate's findings, plus the clauses the audit cited, now
#   citable); a kept example that fails is regenerated from scratch. Round 1 gates those.
#   still failing: rejected (planned slots, replaced by reserves) or shipped with the finding in `notes`
#   (the brief's own questions, which must ship).
from . import judge as _judge  # noqa: E402


def _gate_requests(cfg: Config, exs: list[dict], index: dict, tag: str) -> dict:
    g = cfg["v11"]["gate"]
    reqs = {("blind", e["id"]): _judge.blind_request(cfg, e, index, tag=f"gate-{tag}", model=g["model"],
                                                     purpose_prefix="gate-blind") for e in exs}
    for n, (chunk, r) in enumerate(_judge.silence_requests(cfg, exs, index, per_request=g["silence_per_request"],
                                                          model=g["model"], tag=f"gate-{tag}", purpose_prefix="gate-silence")):
        reqs[("silence", f"{tag}-{n:02d}")] = (chunk, r)
    return reqs


def _run_gate(cfg: Config, llm: LLM, exs: list[dict], index: dict, tag: str) -> dict | None:
    """Returns {example_id: {"pass": bool, "blind": X, "blind_reason": str, "silence": [findings]}} or None if pending."""
    reqs = _gate_requests(cfg, exs, index, tag)
    out = {e["id"]: {"blind": None, "blind_reason": "", "silence": [], "keys": []} for e in exs}
    pending = False
    for k, v in reqs.items():
        chunk, r = v if k[0] == "silence" else (None, v)
        try:
            rec = llm.complete(r)
        except Pending:
            pending = True
            continue
        parsed = _judge._json(rec["content"]) or {}
        if k[0] == "blind":
            out[k[1]]["blind"] = parsed.get("category")
            out[k[1]]["blind_reason"] = parsed.get("reasoning", "")
            out[k[1]]["keys"].append(rec["key"])
        else:
            got = {x.get("claim_id"): x for x in parsed.get("results", [])}
            if set(got) != {c["claim_id"] for c in chunk}:
                raise SystemExit(f"[gate] {r.purpose}: answered claims it was not given ({sorted(got)[:3]}...); "
                                 f"move {rec['key']} out of the cache and re-run it")
            for c in chunk:
                x = got[c["claim_id"]]
                out[c["example_id"]]["keys"].append(rec["key"])
                if x.get("verdict") == "addressed":
                    out[c["example_id"]]["silence"].append({"claim": c["claim"], "clause_ids": x.get("clause_ids", []),
                                                            "explanation": x.get("explanation", "")})
    if pending:
        return None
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
    try:
        rec = llm.complete(req)
    except Pending:
        return {"status": "pending", "trail": r["trail"]}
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


def run_v11(cfg: Config, llm: LLM, slots: list[dict], index: dict) -> dict:
    res = ClauseResolver(index)
    lock = json.loads(cfg.path("snapshot_lock").read_text())
    out_dir = cfg.path("out_dir")
    out_dir.mkdir(parents=True, exist_ok=True)
    base = {}
    for line in ([] if cfg.fresh else (cfg.root / cfg["v11"]["base_dataset"]).read_text().splitlines()):
        if line.strip():
            base[json.loads(line)["provenance"]["slot_id"]] = line
    v1_ids = {sid: json.loads(l)["id"] for sid, l in base.items()}
    order = [s["slot_id"] for s in slots]
    by_slot = {s["slot_id"]: s for s in slots}
    status: dict[str, dict] = {}
    log = {"rounds": {}}

    def new_id(slot):
        old = v1_ids.get(slot["slot_id"])
        if old and old[4] == slot["category"]:
            return old
        taken = {v1_ids[k] for k in v1_ids} | {x["id"] for x in status.values() if x.get("id")}
        n = 1
        while f"rtq-{slot['category']}-{n:03d}" in taken:
            n += 1
        return f"rtq-{slot['category']}-{n:03d}"

    def pending(stage):
        (out_dir / "generation_trail.json").write_text(json.dumps(
            {k: {"status": v["status"], "trail": v.get("trail", [])} for k, v in status.items()}, indent=1, ensure_ascii=False))
        return {"status": "pending", "stage": stage, "llm": llm.stats}

    def candidate(sid, r):
        s = by_slot[sid]
        if r["status"] == "kept":
            return json.loads(base[sid])
        return json.loads(_dump(to_example(cfg, s, r, index, lock, r["id"])))

    # ---- phase 1: kept examples, and generation for the redo slots
    for s in slots:
        if s.get("v11") == "keep":
            status[s["slot_id"]] = {"status": "kept", "id": v1_ids[s["slot_id"]], "trail": []}
        elif s.get("v11") == "redo":
            r = run_slot(cfg, llm, s, index, res)
            r["id"] = new_id(s)
            status[s["slot_id"]] = r
    if any(r["status"] == "pending" for r in status.values()):
        return pending("generate")

    gate_keys: list[str] = []

    def gate_round(tag, sids):
        exs = [candidate(sid, status[sid]) for sid in sids]
        g = _run_gate(cfg, llm, exs, index, tag) if exs else {}
        if g is None:
            return None
        log["rounds"][tag] = {status[sid]["id"]: {"slot_id": sid,
                                                  "candidate": "kept v1" if status[sid]["status"] == "kept" else "new",
                                                  **{k: v for k, v in g[status[sid]["id"]].items() if k != "keys"}}
                              for sid in sids}
        for sid in sids:
            gate_keys.extend(g[status[sid]["id"]]["keys"])
        return {sid: (g[status[sid]["id"]], ex) for sid, ex in zip(sids, exs)}

    # ---- phase 2: gate round 0 on every candidate
    r0 = gate_round("r0", [sid for sid in order if status.get(sid, {}).get("status") in ("kept", "passed")])
    if r0 is None:
        return pending("gate-r0")
    # ---- phase 3: one feedback turn for failed new examples; fresh v1.1 generation for failed kept ones
    redo1 = []
    for sid, (v, ex) in r0.items():
        if v["pass"]:
            status[sid]["gate"] = "r0"
            continue
        s = by_slot[sid]
        if status[sid]["status"] == "kept":
            r = run_slot(cfg, llm, {**s, "v11": "redo"}, index, res)
            r["id"], r["from_kept"] = status[sid]["id"], True
        else:
            prev = status[sid]
            r = _feedback_turn(cfg, llm, s, prev, v, ex, index, res)
            r["id"] = prev["id"]
            if r["status"] == "rejected" and s["origin"] == "assignment_seed":
                # The brief's own questions always ship: keep the version that passed validation and record that
                # the gate disagreed and the generator, shown the finding, would not keep the label.
                why = r["trail"][-1]["failed"]
                prev = {**prev, "trail": r["trail"], "gate": "failed-shipped",
                        "gate_note": f" v1.1 gate: blind call {v['blind']} (label {s['category']})"
                                     + (f"; {len(v['silence'])} gap claim(s) addressed elsewhere" if v["silence"] else "")
                                     + ". Shown the finding, the generator also declined the label: "
                                     + str(why.get("category_fit") or why)[:400]}
                prev["gate_r0"] = {k: x for k, x in v.items() if k != "keys"}
                status[sid] = prev
                continue
        r["gate_r0"] = {k: x for k, x in v.items() if k != "keys"}
        status[sid] = r
        redo1.append(sid)
    if any(status[sid]["status"] == "pending" for sid in redo1):
        return pending("gate-feedback")
    # ---- phase 4: gate round 1
    r1 = gate_round("r1", [sid for sid in redo1 if status[sid]["status"] == "passed"])
    if r1 is None:
        return pending("gate-r1")
    for sid, (v, ex) in r1.items():
        if v["pass"]:
            status[sid]["gate"] = "r1"
        elif by_slot[sid]["origin"] == "assignment_seed":  # the brief's questions ship, with the finding recorded
            status[sid]["gate"] = "failed-shipped"
            status[sid]["gate_note"] = (f" v1.1 gate: still flagged after one feedback turn (blind call {v['blind']}"
                                        + (f"; {len(v['silence'])} gap claim(s) addressed elsewhere" if v["silence"] else "") + ").")
        else:
            status[sid]["status"] = "rejected"
            status[sid]["gate_r1"] = {k: x for k, x in v.items() if k != "keys"}
    # ---- phase 5a: a planned slot the gate or the feedback turn rejected tries its unused backup anchors
    # (fresh generation, gated once, no feedback turn): the same re-anchoring v1 used for refusals.
    repl = []
    for sid in order:
        r, s = status.get(sid), by_slot[sid]
        if not r or r["status"] != "rejected" or s["origin"] != "planned" or s.get("v11") != "redo":
            continue
        tried = {tuple(t["anchors"]) for t in r.get("trail", [])}
        left = [a for a in s.get("fallback_anchor_ids", []) if (a,) not in tried]
        if not left:
            continue
        s2 = {**s, "anchor_clause_ids": [left[0]], "fallback_anchor_ids": left[1:], "context_ids": None, "part_scope": True}
        r2 = run_slot(cfg, llm, s2, index, res)
        r2["id"], r2["replaces"] = r["id"], r.get("trail", [])
        r2["trail"] = r.get("trail", []) + r2.get("trail", [])
        status[sid] = r2
        by_slot[sid] = s2
        repl.append(sid)
    if any(status[sid]["status"] == "pending" for sid in repl):
        return pending("re-anchor")
    rf = gate_round("reanchor", [sid for sid in repl if status[sid]["status"] == "passed"])
    if rf is None:
        return pending("gate-reanchor")
    for sid, (v, ex) in rf.items():
        if v["pass"]:
            status[sid]["gate"] = "reanchor"
        else:
            status[sid]["status"] = "rejected"
            status[sid]["gate_reanchor"] = {k: x for k, x in v.items() if k != "keys"}

    # ---- phase 5b: reserves for categories that came up short, gated once (no feedback turn)
    target = cfg["plan"]["per_category"]
    shipped = Counter(by_slot[sid]["category"] for sid, r in status.items() if r["status"] in ("kept", "passed"))
    want = []
    for cat in "ABC":
        short = target - shipped[cat]
        want += [s["slot_id"] for s in slots if s["category"] == cat and s.get("v11") == "reserve"][:max(short, 0)]
    for sid in want:
        r = run_slot(cfg, llm, by_slot[sid], index, res)
        r["id"] = new_id(by_slot[sid])
        status[sid] = r
    if any(status[sid]["status"] == "pending" for sid in want):
        return pending("reserves")
    rr = gate_round("reserve", [sid for sid in want if status[sid]["status"] == "passed"])
    if rr is None:
        return pending("gate-reserve")
    for sid, (v, ex) in rr.items():
        if v["pass"]:
            status[sid]["gate"] = "reserve"
        else:
            status[sid]["status"] = "rejected"
            status[sid]["gate_reserve"] = {k: x for k, x in v.items() if k != "keys"}

    # ---- write
    (out_dir / "generation_trail.json").write_text(json.dumps(
        {k: {"status": v["status"], "trail": v.get("trail", []), "gate": v.get("gate")} for k, v in status.items()},
        indent=1, ensure_ascii=False))
    used = [llm.cache.get(t["request_key"]) for r in status.values() for t in r.get("trail", [])]
    write_manifest([u for u in used if u], out_dir / "llm_manifest_generate.jsonl")
    lines, examples = [], []
    for sid in order:
        r = status.get(sid)
        if not r or r["status"] not in ("kept", "passed"):
            continue
        if r["status"] == "kept":
            lines.append((sid, base[sid].strip()))
        else:
            e = to_example(cfg, by_slot[sid], r, index, lock, r["id"])
            if r.get("gate_note"):
                e.notes = (e.notes or "") + r["gate_note"]
            lines.append((sid, _dump(e)))
    exs = [Example.model_validate_json(l) for _, l in lines]
    kept_ex, dropped = dedup(exs, cfg["validation"]["dedup_threshold"])
    keep_ids = {e.id for e in kept_ex}
    with (out_dir / "dataset.jsonl").open("w") as f:
        for (sid, l), e in zip(lines, exs):
            if e.id in keep_ids:
                f.write(l + "\n")
    write_manifest([u for u in (llm.cache.get(k) for k in dict.fromkeys(gate_keys)) if u], out_dir / "llm_manifest_gate.jsonl")
    with (out_dir / "gate.jsonl").open("w") as f:
        for tag, d in log["rounds"].items():
            for eid, v in d.items():
                f.write(json.dumps({"round": tag, "example_id": eid, **v}, ensure_ascii=False) + "\n")
    with (out_dir / "rejected.jsonl").open("w") as f:
        for sid in order:
            r = status.get(sid)
            if r and r["status"] == "rejected":
                f.write(json.dumps({"slot_id": sid, "category": by_slot[sid]["category"],
                                    "reason": "failed the gate" if any(k in r for k in ("gate_r1", "gate_reanchor", "gate_reserve")) else "failed validation",
                                    "gate": r.get("gate_r1") or r.get("gate_reanchor") or r.get("gate_reserve"), "trail": r.get("trail", [])},
                                   ensure_ascii=False) + "\n")
        for e, why in dropped:
            f.write(json.dumps({"slot_id": e.provenance.slot_id, "category": e.category, "reason": why,
                                "question": e.question}, ensure_ascii=False) + "\n")
    by_cat = Counter(e.category[0] for e in kept_ex)
    counts = Counter(r["status"] for r in status.values())
    seeds_lost = [s["slot_id"] for s in slots if s["origin"] == "assignment_seed" and status.get(s["slot_id"], {}).get("status") not in ("kept", "passed")]
    return {"status": "done", "counts": dict(counts), "by_category": dict(by_cat), "seeds_not_shipped": seeds_lost,
            "gate": {tag: Counter("pass" if v["pass"] else "fail" for v in d.values()) for tag, d in log["rounds"].items()},
            "dropped_dupes": len(dropped), "llm": llm.stats}
