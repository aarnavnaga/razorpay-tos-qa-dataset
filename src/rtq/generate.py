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


def build_request(cfg: Config, slot: dict, anchors: list[str], index: dict, attempt: int,
                  history: list[dict] | None = None) -> tuple[LLMRequest, list[str]]:
    g = cfg["generation"]
    if anchors == slot["anchor_clause_ids"] and slot.get("context_ids"):
        ctx = slot["context_ids"]  # assembled once by the planner (with the cross-slot reuse cap)
    else:
        ctx = assemble(anchors, slot["category"], index, g["context_max_chars"], extra_ids=slot.get("extra_context_ids", []))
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
                        "dissent": slot.get("_dissent"),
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
    return Example(
        id=ex_id, category=cat, expected_behavior=BEHAVIOR[cat], question=out.question,
        asker={"persona": slot["persona"], "style": slot["style"]},
        topics=sorted(set([slot["topic"], *out.topic_tags]))[:6],
        gold={"response": out.response, "short_answer": out.short_answer, "clarification": out.clarification,
              "ambiguity": out.ambiguity, "citations": cits, "confidence": out.confidence,
              "escalate_to_human": out.escalate_to_human, "risk_level": out.risk_level},
        messages=[{"role": "system", "content": assistant_system}, {"role": "user", "content": out.question},
                  {"role": "assistant", "content": out.response}],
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
                                  "seed": rec["seed"], "request_key": rec["key"], "prompt_id": "generate_v1",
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
