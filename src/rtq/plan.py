"""Stage 2: a seeded, deterministic plan of example slots.

Each slot fixes: category, anchor clause, topic, persona and writing style. Anchors are ranked by
the signal priors from signals.py, weighted by how often a fintech engineering team actually asks
about that topic (``TOPIC_SALIENCE``) and by Part (core payment-aggregation terms over niche
programmes). Selection walks topics round-robin so one topic cannot dominate, caps anchors per
section, and never reuses an anchor within a category. The same seed always yields the same plan.

The six seed questions from the assignment are included as fixed slots, re-grounded in the
current Terms (see ``ASSIGNMENT_SEEDS`` and README "Seed drift").
"""
from __future__ import annotations

import json
import random
import re
from collections import Counter, defaultdict

import yaml

from .config import Config, derived_seed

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
TOPIC_SALIENCE = {
    "fees_pricing": 1.0, "refunds": 1.0, "chargebacks_disputes": 1.0, "fraud_risk": 1.0, "settlements": 1.0,
    "suspension_termination": 1.0, "reserves_holds": 0.9, "prohibited_business": 0.9, "marketplace_platform": 0.9,
    "kyc_onboarding": 0.8, "data_privacy_security": 0.8, "cross_border": 0.75, "recurring_payments": 0.7,
    "tax_invoicing": 0.6, "liability_indemnity": 0.6, "regulatory": 0.6, "devices_offline": 0.5,
    "products_programs": 0.4, "general_legal": 0.4,
}
PART_WEIGHT = {"A": 1.0, "B.I": 1.0, "B.IB": 0.8, "B.II": 0.65, "B.IV": 0.65, "B.IA": 0.6, "B.III": 0.5,
               "B.VI": 0.45, "B.VIII": 0.45, "B.VII": 0.35, "B.V": 0.3}

# The assignment's seed questions, re-grounded in the Terms effective 1 Jan 2026.
ASSIGNMENT_SEEDS = [
    {"slot_id": "SEED-A1", "category": "A", "anchor_clause_ids": ["B.I.3.4"], "topic": "refunds",
     "fixed_question": "We refunded a customer their full payment. Do we still have to pay Razorpay their processing fee?",
     "note": "Assignment cites 'Part A, Clause 3.4'; in the current Terms this is Part B, Part I, Clause 3.4 (rendered 3(d)). Part A, Clause 3.4 is now daily reconciliation."},
    {"slot_id": "SEED-A2", "category": "A", "anchor_clause_ids": ["B.I.3.5"], "topic": "refunds",
     "fixed_question": "A customer paid via UPI but we never captured the payment. What happens to their money?",
     "note": "Now Part B, Part I, Clause 3.5 (rendered 3(e)); it applies to payments authorised late and not captured."},
    {"slot_id": "SEED-B1", "category": "B", "anchor_clause_ids": ["B.I.4.1"], "topic": "fraud_risk",
     "fixed_question": "A customer says their card was used without their permission. Can Razorpay hold our settlement money?",
     "extra_context_ids": ["B.I.2.1", "B.I.2.2", "A.DEF.chargeback"],
     "note": "Now Part B, Part I, Clause 4.1 (rendered 4(a)); it operates in addition to Part A, Clause 16."},
    {"slot_id": "SEED-B2", "category": "B", "anchor_clause_ids": ["B.I.4.2", "B.I.4.3", "B.I.4.5"], "topic": "fraud_risk",
     "fixed_question": "A fraudulent transaction happened and Razorpay already settled the money to us. What happens now?",
     "extra_context_ids": ["B.I.2.1", "B.I.2.2", "B.I.2.3", "A.DEF.chargeback"],
     "note": "Now Part B, Part I, Clauses 4.2, 4.3 and 4.5; 4.5 names NPCI/2022-23/RMD/001."},
    {"slot_id": "SEED-C1", "category": "A", "anchor_clause_ids": ["A.14.10", "A.17(xiv)"], "topic": "prohibited_business",
     "fixed_question": "We're building a real-money gaming feature. Can we use Razorpay to collect payments for it?",
     "note": "RECATEGORISED C -> A. The assignment's Section 9 gaming terms and Letter of Undertaking are gone. "
             "Part A, Clause 14.10 now prohibits using the Services for real money online gaming as defined under the "
             "Promotion and Regulation of Online Gaming Act, 2025, and Part A, Clause 17(xiv) lists gaming/gambling as prohibited."},
    {"slot_id": "SEED-C2", "category": "C", "anchor_clause_ids": ["A.16.1"], "topic": "suspension_termination",
     "fixed_question": "Razorpay suspended our account under Clause 16. How long can they hold our funds?",
     "extra_context_ids": ["B.I.2.4", "B.I.2.5", "B.I.9.2.3", "B.I.9.2.5", "A.16.3"],
     "note": "Still C. Part A, Clause 16.1 sets no maximum hold; known adjacent rules (Part B, Part I, Clause 2.4 withholding "
             "after a termination notice; Clause 9.2.5 reserve tail period) cover termination and reserves, not suspension."},
]


DEFINITIONAL = re.compile(r'^[\u201c"][^\u201d"]{2,60}[\u201d"]\s*(?:shall\s+)?means?\b|^[\u201c"][^\u201d"]{2,60}[\u201d"]\s*(?:shall have|is an?)\b', re.I)


def _eligible(r: dict) -> bool:
    if r["kind"] not in ("clause", "item") or r["part"] in ("N", "B.V"):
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
    """Planner diversity bucket: the numbered section when the Part has section headers; otherwise
    the sub-heading group or the whole Part (Parts IA, IB, II, III, IV, VII have no section headers)."""
    if r["section"] and f"{r['part']}.{r['section']}" in index and index[f"{r['part']}.{r['section']}"]["kind"] == "section":
        return (r["part"], r["section"])
    return (r["part"], r.get("group") or "_part")


def load_scenarios(cfg: Config, index: dict) -> list[dict]:
    p = cfg.root / "config" / "scenarios.yaml"
    out = []
    for s in yaml.safe_load(p.read_text()) or []:
        for cid in s["anchor_clause_ids"] + s.get("extra_context_ids", []):
            if cid not in index:
                raise SystemExit(f"scenarios.yaml: {s['slot_id']} references unknown clause {cid}")
        out.append({"origin": "scenario_seed", "fixed_question": None, "note": None, **s,
                    "hint": " ".join((s.get("hint") or "").split())})
    return out


def build_plan(cfg: Config, index: dict[str, dict]) -> list[dict]:
    pc = cfg["plan"]
    rng = random.Random(cfg.seed)
    slots: list[dict] = []
    used: dict[str, set] = defaultdict(set)
    fixed = []
    if pc.get("include_assignment_seeds", True):
        fixed += [{**s, "origin": "assignment_seed"} for s in ASSIGNMENT_SEEDS]
    fixed += load_scenarios(cfg, index)
    used_any: set[str] = set()  # a planned anchor serves one category only
    for s in fixed:
        slots.append(s)
        used_any.update(s["anchor_clause_ids"])
        for a in s["anchor_clause_ids"]:
            used[s["category"]].update({a, index[a].get("parent")} - {None})

    for cat in "ABC":
        need = pc["per_category"] - sum(1 for s in slots if s["category"] == cat)
        cands = [r for r in index.values() if _eligible(r) and r["category_prior"][cat] > 0.15]
        scored = sorted(((_score(r, cat, rng), r["id"]) for r in cands), key=lambda x: (-x[0], x[1]))
        by_topic: dict[str, list[str]] = defaultdict(list)
        for _, cid in scored:
            by_topic[(index[cid]["topics"] or ["general_legal"])[0]].append(cid)
        # Topic quotas proportional to salience (largest-remainder rounding), so core payment topics
        # get more examples than niche programmes, and every topic with candidates can appear.
        topics_avail = sorted(by_topic, key=lambda t: (-TOPIC_SALIENCE.get(t, 0.3), t))
        weights = {t: TOPIC_SALIENCE.get(t, 0.3) for t in topics_avail}
        z = sum(weights.values())
        raw = {t: need * w / z for t, w in weights.items()}
        quota = {t: int(raw[t]) for t in topics_avail}
        for t in sorted(topics_avail, key=lambda t: (-(raw[t] - quota[t]), -weights[t], t))[: need - sum(quota.values())]:
            quota[t] += 1
        per_section = Counter()
        for s in slots:
            if s["category"] == cat:
                per_section[_bucket(index[s["anchor_clause_ids"][0]], index)] += 1
        picked = []

        def take(t, limit):
            n = 0
            for cid in by_topic[t]:
                if n >= limit or len(picked) >= need:
                    break
                r = index[cid]
                sec = _bucket(r, index)
                fam = {cid, r.get("parent")}
                if fam & used[cat] or cid in used_any or per_section[sec] >= pc["max_per_section"]:
                    continue
                picked.append((cid, t))
                used[cat].update(x for x in fam if x)
                used_any.add(cid)
                per_section[sec] += 1
                n += 1
            return n

        for t in topics_avail:
            take(t, quota[t])
        for t in topics_avail:  # back-fill if caps left a shortfall
            if len(picked) >= need:
                break
            take(t, need - len(picked))
        # Fallback anchors (same topic, unused) in case the generator says an anchor can't support the category.
        fb_used: set[str] = set()
        for i, (cid, t) in enumerate(picked, 1):
            fbs = [c for c in by_topic[t] if c not in used[cat] and c not in fb_used and c not in used_any
                   and index[c].get("parent") not in used[cat]][:2]
            fb_used.update(fbs)
            slots.append({"slot_id": f"{cat}-{i:02d}", "category": cat, "anchor_clause_ids": [cid], "topic": t,
                          "fallback_anchor_ids": fbs, "origin": "planned", "fixed_question": None, "note": None})

    # Persona and style: a seeded rotation, so every category gets a spread.
    for cat in "ABC":
        cs = [s for s in slots if s["category"] == cat]
        p_order = PERSONAS[:]
        s_order = STYLES[:]
        random.Random(derived_seed(cfg.seed, "persona", cat)).shuffle(p_order)
        random.Random(derived_seed(cfg.seed, "style", cat)).shuffle(s_order)
        for i, s in enumerate(cs):
            s["persona"] = p_order[i % len(p_order)]
            s["style"] = s_order[i % len(s_order)]
            s["seed"] = derived_seed(cfg.seed, "generate", s["slot_id"])
    return slots


def write_plan(slots: list[dict], path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        for s in slots:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
