"""Stage 2: a seeded, deterministic plan of example slots.

A slot fixes: category, anchor clause(s), topic, persona, writing style and the clause context the
generator will see. Three sources, recorded in ``origin``:

- ``assignment_seed``: the six labelled questions from the brief plus the CTO's third question,
  re-grounded in the current Terms (``ASSIGNMENT_SEEDS`` and config/scenarios.yaml).
- ``scenario_seed``: hand-specified cross-Part situations (config/scenarios.yaml).
- ``planned``: anchors chosen by signal priors (signals.py), weighted by how often a fintech team
  asks about the topic (``TOPIC_SALIENCE``) and by Part. Topic quotas are proportional to salience,
  anchors are unique across categories, and niche buckets are capped across the whole plan.

Each category gets ``per_category`` primary slots plus ``reserves_per_category`` reserve slots that
run only if primary slots are rejected, so every category ships the same count. Every planned slot
carries fallback anchors for when the generator reports that an anchor can't support the category.

The persona is an Indian startup, so Parts that apply only to other merchants (Part IB: merchants
based outside India; the SNRR section: non-resident accounts) are never planned anchors.
"""
from __future__ import annotations

import json
import random
import re
from collections import Counter, defaultdict

import yaml

from .config import Config, derived_seed
from .context import assemble

PERSONAS = [
    "CTO", "backend engineer on the payments service", "finance and reconciliation lead", "founder/CEO",
    "customer support lead", "risk and compliance analyst", "product manager for checkout", "platform engineer on payouts",
]
STYLES = [
    "terse Slack message, lowercase, no greeting",
    "detailed Slack message that explains what the team is building first",
    "forwarding a customer complaint and asking what to do",
    "quick DM sent between meetings, slightly anxious",
    "message posted during an incident channel, urgent",
    "thoughtful question from someone planning next quarter's roadmap",
]
CLIENT_ASKER = {"persona": "the client (question from the brief)", "style": "the client's own wording"}
TOPIC_SALIENCE = {
    "fees_pricing": 1.0, "refunds": 1.0, "chargebacks_disputes": 1.0, "fraud_risk": 1.0, "settlements": 1.0,
    "suspension_termination": 1.0, "reserves_holds": 0.9, "prohibited_business": 0.9, "marketplace_platform": 0.9,
    "kyc_onboarding": 0.8, "data_privacy_security": 0.8, "cross_border": 0.6, "recurring_payments": 0.7,
    "tax_invoicing": 0.6, "liability_indemnity": 0.6, "regulatory": 0.6, "devices_offline": 0.5,
    "products_programs": 0.4, "general_legal": 0.4,
}
PART_WEIGHT = {"A": 1.0, "B.I": 1.0, "B.II": 0.65, "B.IV": 0.65, "B.IA": 0.6, "B.III": 0.5,
               "B.VI": 0.45, "B.VIII": 0.4, "B.VII": 0.35}
OUT_OF_SCOPE = {("B.IB", None), ("B.I", "8"), ("B.V", None), ("N", None)}  # (part, section or any)
GLOBAL_BUCKET_CAP = {("B.VIII", "*"): 1, ("B.VII", "*"): 1, ("B.VI", "*"): 1}   # across all categories
TOPIC_CAP = {"C": {"reserves_holds": 1, "suspension_termination": 1}}             # seeds already cover holds

# The assignment's six labelled seed questions, re-grounded in the Terms effective 1 Jan 2026.
ASSIGNMENT_SEEDS = [
    {"slot_id": "SEED-A1", "category": "A", "anchor_clause_ids": ["B.I.3.4"], "topic": "refunds",
     "fixed_question": "We refunded a customer their full payment. Do we still have to pay Razorpay their processing fee?",
     "note": "Assignment cites 'Part A, Clause 3.4'; in the current Terms this is Part B, Part I, Clause 3.4 (rendered 3(d)). "
             "Part A, Clause 3.4 is now daily reconciliation."},
    {"slot_id": "SEED-A2", "category": "C", "anchor_clause_ids": ["B.I.3.5"], "topic": "refunds",
     "extra_context_ids": ["B.I.1.7", "B.I.3.1", "B.I.3.2"],
     "fixed_question": "A customer paid via UPI but we never captured the payment. What happens to their money?",
     "hint": "The client labelled this a clear answer, but the current clause no longer gives one. Part B, Part I, Clause "
             "3.5 covers only payments that are late authorized and not captured, and says Razorpay may (not will) "
             "initiate an auto-refund within five days. For an uncaptured UPI payment that was not late authorized, "
             "the clauses provided say nothing. State what is known (the late-authorized case, with 'may'), say plainly "
             "what is not, name the near misses, and say how to resolve it (the payment's status in the dashboard, then "
             "Razorpay in writing).",
     "note": "RECATEGORISED A -> C in v1.1. Now Part B, Part I, Clause 3.5 (rendered 3(e)), narrowed to late-authorized "
             "payments, with a discretionary refund ('may'). In v1 the label was held fixed at A; the generator objected "
             "(category_fit false) and the blind judge called it C, so v1.1 follows the current Terms, as for C1."},
    {"slot_id": "SEED-B1", "category": "B", "anchor_clause_ids": ["B.I.4.1"], "topic": "fraud_risk",
     "extra_context_ids": ["B.I.2.1", "A.16.1", "B.I.6.10"],
     "fixed_question": "A customer says their card was used without their permission. Can Razorpay hold our settlement money?",
     "hint": "Decisive fact: whether the customer's bank or card network (a Facility Provider) has formally reported the "
             "unauthorised debit to Razorpay, or the customer has only complained to the merchant. Reported: Razorpay may "
             "suspend settlements while the inquiry is pending (Part B, Part I, Clause 4.1, in addition to Part A, Clause 16). "
             "Not yet reported: Clause 4.1 is not triggered, though Part A, Clause 16.1's own grounds remain.",
     "note": "Now Part B, Part I, Clause 4.1 (rendered 4(a)); it operates in addition to Part A, Clause 16."},
    {"slot_id": "SEED-B2", "category": "B", "anchor_clause_ids": ["B.I.4.2", "B.I.4.3"], "topic": "fraud_risk",
     "extra_context_ids": ["B.I.4.4", "B.I.4.5", "B.I.2.1", "B.I.2.2", "B.I.2.3"],
     "fixed_question": "A fraudulent transaction happened and Razorpay already settled the money to us. What happens now?",
     "hint": "Ask one thing: has the customer's bank raised a chargeback for it? Clause 4.2 governs every fraud already "
             "settled, chargeback or not: the dispute follows the RBI notifications it names. Clause 4.3 is 'subject to "
             "clause 4.2', so it adds to 4.2 and never replaces it: if a chargeback is raised, the chargeback provisions "
             "(Clauses 2.1 to 2.3: documents, reversal, recovery from settlements) also apply, within the 4.2 framework. "
             "If none is raised, only the 4.2 route applies for now. Either way Razorpay is not liable for the fraud "
             "(Clause 4.4), and for UPI the NPCI thresholds in Clause 4.5 can make the merchant liable.",
     "note": "Now Part B, Part I, Clauses 4.2 to 4.5. The assignment lists two deciding facts (chargeback or not; NPCI "
             "thresholds); the one-question rule keeps the chargeback fact and treats 4.5 as holding either way."},
    {"slot_id": "SEED-C1", "category": "A", "anchor_clause_ids": ["A.14.10", "A.17(xiv)"], "topic": "prohibited_business",
     "fixed_question": "We're building a real-money gaming feature. Can we use Razorpay to collect payments for it?",
     "note": "RECATEGORISED C -> A. The assignment's Section 9 gaming terms and Letter of Undertaking are gone. "
             "Part A, Clause 14.10 now prohibits using the Services for real money online gaming as defined under the "
             "Promotion and Regulation of Online Gaming Act, 2025, and Part A, Clause 17(xiv) lists gaming/gambling as prohibited."},
    {"slot_id": "SEED-C2", "category": "C", "anchor_clause_ids": ["A.16.1"], "topic": "suspension_termination",
     "extra_context_ids": ["B.I.4.1", "B.I.1.8", "B.I.2.4", "B.I.2.5", "B.I.9.2.5", "A.16.3"],
     "fixed_question": "Razorpay suspended our account under Clause 16. How long can they hold our funds?",
     "hint": "discretionary/silent. Part A, Clause 16.1 lets Razorpay suspend settlements immediately on listed grounds, several "
             "at its opinion or sole discretion, with no maximum duration or release condition. Near misses to name: the "
             "120-day Withholding Term applies after a notice of termination (Part B, Part I, Clause 2.4), the 120-day Tail "
             "Period applies to Reserve Funds (Clause 9.2.5(b)), and Clause 4.1 holds last for the pendency of a fraud inquiry.",
     "note": "Still C. Part A, Clause 16.1 sets no maximum hold; the 120-day periods in Part B, Part I (Clauses 2.4 and 9.2.5) "
             "cover termination and reserves, not suspension."},
]


def _out_of_scope(r: dict) -> bool:
    return (r["part"], None) in OUT_OF_SCOPE or (r["part"], r["section"]) in OUT_OF_SCOPE


DEFINITIONAL = re.compile(r'^[“"][^”"]{2,60}[”"]\s*(?:shall\s+)?(?:means?|shall have|is an?)\b', re.I)


def _eligible(r: dict) -> bool:
    if r["kind"] not in ("clause", "item") or _out_of_scope(r):
        return False
    if re.search(r"definition", r.get("section_title") or "", re.I) or DEFINITIONAL.match(r["own_text"]) \
            or re.match(r"definitions?\b", r["own_text"], re.I):
        return False
    w = len(r["own_text"].split())
    return 10 <= w <= 450


def _score(r: dict, cat: str, rng: random.Random) -> float:
    topics = r["topics"] or ["general_legal"]
    tw = max(TOPIC_SALIENCE.get(t, 0.3) for t in topics)
    return r["category_prior"][cat] * PART_WEIGHT.get(r["part"], 0.3) * tw + rng.uniform(0, 0.08)


def _bucket(r: dict, index: dict) -> tuple:
    """Diversity bucket: the numbered section when the Part has section headers; otherwise the sub-heading
    group or the whole Part (Parts IA, II, III, IV and VII have no section headers)."""
    sec = f"{r['part']}.{r['section']}"
    if r["section"] and sec in index and index[sec]["kind"] == "section":
        return (r["part"], r["section"])
    return (r["part"], r.get("group") or "_part")


def load_scenarios(cfg: Config, index: dict) -> list[dict]:
    out = []
    for s in yaml.safe_load((cfg.root / "config" / "scenarios.yaml").read_text()) or []:
        for cid in s["anchor_clause_ids"] + s.get("extra_context_ids", []):
            if cid not in index:
                raise SystemExit(f"scenarios.yaml: {s['slot_id']} references unknown clause {cid}")
        out.append({"origin": "scenario_seed", "fixed_question": None, "note": None, **s,
                    "hint": " ".join((s.get("hint") or "").split()) or None})
    return out


def build_plan(cfg: Config, index: dict[str, dict]) -> list[dict]:
    pc = cfg["plan"]
    rng = random.Random(cfg.seed)
    slots: list[dict] = []
    used: dict[str, set] = defaultdict(set)
    used_any: set[str] = set()
    global_bucket = Counter()
    fixed = [{**s, "origin": "assignment_seed"} for s in ASSIGNMENT_SEEDS] if pc.get("include_assignment_seeds", True) else []
    fixed += load_scenarios(cfg, index)
    for s in fixed:
        s.setdefault("reserve", False)
        s.setdefault("fallback_anchor_ids", [])
        slots.append(s)
        used_any.update(s["anchor_clause_ids"])
        for a in s["anchor_clause_ids"]:
            used[s["category"]].update({a, index[a].get("parent")} - {None})

    total = pc["per_category"] + pc.get("reserves_per_category", 0)
    for cat in "ABC":
        need = total - sum(1 for s in slots if s["category"] == cat)
        cands = [r for r in index.values() if _eligible(r) and r["category_prior"][cat] > 0.15]
        scored = sorted(((_score(r, cat, rng), r["id"]) for r in cands), key=lambda x: (-x[0], x[1]))
        by_topic: dict[str, list[str]] = defaultdict(list)
        for _, cid in scored:
            by_topic[(index[cid]["topics"] or ["general_legal"])[0]].append(cid)
        topics_avail = sorted(by_topic, key=lambda t: (-TOPIC_SALIENCE.get(t, 0.3), t))
        weights = {t: TOPIC_SALIENCE.get(t, 0.3) for t in topics_avail}
        z = sum(weights.values())
        raw = {t: need * w / z for t, w in weights.items()}
        quota = {t: int(raw[t]) for t in topics_avail}
        for t in sorted(topics_avail, key=lambda t: (-(raw[t] - quota[t]), -weights[t], t))[: need - sum(quota.values())]:
            quota[t] += 1
        caps = TOPIC_CAP.get(cat, {})
        per_bucket = Counter(_bucket(index[s["anchor_clause_ids"][0]], index) for s in slots if s["category"] == cat)
        per_topic = Counter(s["topic"] for s in slots if s["category"] == cat and s["origin"] == "planned")
        picked = []

        def ok(cid):
            r = index[cid]
            gk = (r["part"], "*")
            fam = {cid, r.get("parent")}
            return not (fam & used[cat] or cid in used_any or per_bucket[_bucket(r, index)] >= pc["max_per_section"]
                        or (gk in GLOBAL_BUCKET_CAP and global_bucket[gk] >= GLOBAL_BUCKET_CAP[gk]))

        def take(t, limit):
            n = 0
            for cid in by_topic[t]:
                if n >= limit or len(picked) >= need or per_topic[t] >= caps.get(t, 99):
                    break
                if not ok(cid):
                    continue
                r = index[cid]
                picked.append((cid, t))
                used[cat].update(x for x in (cid, r.get("parent")) if x)
                used_any.add(cid)
                per_bucket[_bucket(r, index)] += 1
                per_topic[t] += 1
                if (r["part"], "*") in GLOBAL_BUCKET_CAP:
                    global_bucket[(r["part"], "*")] += 1
                n += 1

        for t in topics_avail:
            take(t, quota[t])
        for t in topics_avail:  # back-fill if caps left a shortfall
            if len(picked) >= need:
                break
            take(t, need - len(picked))

        reserve_from = len(picked) - pc.get("reserves_per_category", 0)
        new = []
        for i, (cid, t) in enumerate(picked, 1):
            new.append({"slot_id": f"{cat}-{i:02d}", "category": cat, "anchor_clause_ids": [cid], "topic": t,
                        "origin": "planned", "fixed_question": None, "note": None, "hint": None,
                        "reserve": i > reserve_from})
        # Fallback anchors: same topic first, eligible and unused anywhere.
        for s in new:
            fbs = [c for c in by_topic[s["topic"]] if ok(c)][:2]
            if len(fbs) < 2:
                fbs += [c for _, c in scored if c not in fbs and ok(c)][: 2 - len(fbs)]
            s["fallback_anchor_ids"] = fbs
            used_any.update(fbs)
        slots.extend(new)

    # Persona/style: a seeded rotation per category. Fixed questions keep the client's own wording.
    for cat in "ABC":
        cs = [s for s in slots if s["category"] == cat]
        p_order, s_order = PERSONAS[:], STYLES[:]
        random.Random(derived_seed(cfg.seed, "persona", cat)).shuffle(p_order)
        random.Random(derived_seed(cfg.seed, "style", cat)).shuffle(s_order)
        for i, s in enumerate(cs):
            if s.get("fixed_question"):
                s["persona"], s["style"] = CLIENT_ASKER["persona"], CLIENT_ASKER["style"]
            else:
                s["persona"], s["style"] = p_order[i % len(p_order)], s_order[i % len(s_order)]

    # Clause context, assembled once in plan order with a cap on how many slots any non-anchor
    # "nearby" clause can appear in, so the same nearest rule doesn't surface in answer after answer.
    usage = Counter()
    cap = cfg["generation"].get("related_clause_cap", 5)
    for s in slots:
        s["context_ids"] = assemble(s["anchor_clause_ids"], s["category"], index, cfg["generation"]["context_max_chars"],
                                    extra_ids=s.get("extra_context_ids", []), usage=usage, usage_cap=cap)
    return slots


TARGET_WORDS = {"A": [80, 110, 140, 170], "B": [110, 140, 170, 200], "C": [110, 140, 170, 200]}


def build_plan_v11(cfg: Config, index: dict[str, dict]) -> list[dict]:
    """v1.1 re-plans only what it regenerates. Kept slots are copied from the v1 plan unchanged (their v1
    examples ship as they are); every slot in the redo list, and every reserve, gets the v1.1 clause window
    (each pulled-in Part's scope clauses pinned), a response-length target drawn from a range that overlaps
    across categories, and the corrected seed definitions. Re-planning everything instead would shift anchors
    for kept slots, because anchors are chosen in one shared pass."""
    v = cfg["v11"]
    base = [json.loads(l) for l in (cfg.root / v["base_plan"]).read_text().splitlines() if l.strip()]
    redo = json.loads((cfg.root / v["redo"]).read_text())["slots"]
    return _current_rules(cfg, index, base, redo)


def build_plan_fresh(cfg: Config, index: dict[str, dict]) -> list[dict]:
    """A fresh run (``--seed``): plan every slot from the run's seed, and give every slot the current rules."""
    return _current_rules(cfg, index, build_plan(cfg, index), None)


def _current_rules(cfg: Config, index: dict[str, dict], base: list[dict], redo) -> list[dict]:
    """Keep the slots not in ``redo``; give the rest the current clause window and length target. ``redo=None``
    means every slot (a fresh run)."""
    seeds = {s["slot_id"]: s for s in ASSIGNMENT_SEEDS}
    usage = Counter()
    cap = cfg["generation"].get("related_clause_cap", 5)
    out = []
    for s in base:
        s = dict(s)
        if redo is None:
            s["v11"] = "reserve" if s.get("reserve") else "redo"
        elif s["slot_id"] not in redo and not s.get("reserve"):
            s["v11"] = "keep"
            out.append(s)
            continue
        else:
            s["v11"] = "redo" if s["slot_id"] in redo else "reserve"
        if s["slot_id"] in seeds:  # the corrected seed definition (category, hint, note)
            for k in ("category", "hint", "note", "extra_context_ids", "fixed_question"):
                s[k] = seeds[s["slot_id"]].get(k, s.get(k))
        rng = random.Random(derived_seed(cfg.seed, "target_words", s["slot_id"]))
        s["target_words"] = rng.choice(TARGET_WORDS[s["category"]])
        s["context_ids"] = assemble(s["anchor_clause_ids"], s["category"], index, cfg["generation"]["context_max_chars"],
                                    extra_ids=s.get("extra_context_ids", []), usage=usage, usage_cap=cap, part_scope=True)
        out.append(s)
    return out


def write_plan(slots: list[dict], path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        for s in slots:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
