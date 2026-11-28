"""Deterministic signal mining over clauses.

Signals point the planner at clauses likely to support each category:
- A (clear answer): concrete numbers/deadlines, or explicit obligations and prohibitions.
- B (clarification): conditional structure ("if", "where", "subject to", "unless").
- C (genuine ambiguity): discretionary language, references to external regulation,
  or a hold/suspension power with no stated duration.
They only rank candidates. The generator then confirms or rejects the category for each
anchor (``category_fit``), and the validator and judge check the result.
"""
from __future__ import annotations

import math
import re
from collections import Counter

_UNIT = r"(?:calendar |working |business |escrow bank working )?(?:days?|hours?|months?|years?)\b"
PATTERNS = {
    # digits before a unit ("7 days", "3 (three) days"), or a parenthesised figure after words
    # ("one hundred and twenty (120) days", "twenty-four (24) hours"), money, percentages.
    "number": re.compile(
        rf"\b\d+\s*(?:\([a-z\- ]+\)\s*)?{_UNIT}|\(\d+\)\s*(?:[A-Za-z]+\s+){{0,3}}?{_UNIT}"
        r"|\b\d+(?:\.\d+)?\s?%|\bper cent\b|\bper annum\b|\bD\+\d+",
        re.I,
    ),
    "money": re.compile(r"(?:\bINR|\u20b9|\bRs\.?)\s?\d[\d,]*|\blakhs?\b|\bLakhs?\b"),  # case-sensitive on purpose
    "conditional": re.compile(r"\b(?:if|where|unless|subject to|provided that|in the event|in case|only if|until|wherever)\b", re.I),
    "discretion": re.compile(
        r"sole discretion|absolute (?:right|discretion)|at its discretion|deems? fit|reasonabl[ey]|"
        r"is of the opinion|in its opinion|sole opinion|reserves the right|at any time|sole satisfaction|as it may determine|"
        r"(?<!amended )from time to time",
        re.I,
    ),
    "external": re.compile(
        r"\bRBI\b|\bNPCI\b|circular|notification|Master Direction|\bAct\b|[Gg]uidelines|FEMA|Income Tax|"
        r"Card (?:Network|Association|Payment Network) Rules|Applicable Laws?|regulator",
    ),
    "prohibition": re.compile(
        r"shall not|must not|prohibited|not permitted|not be permitted|not allowed|no settlement shall|"
        r"under any circumstance|in no event|irrespective of|shall always|solely rests",
        re.I,
    ),
    "obligation": re.compile(r"\bshall\b|\bmust\b|\bis required to\b", re.I),
    # a power to hold money: the verb must govern settlements/funds/payments (not "retain records")
    "hold": re.compile(
        r"\b(?:suspend|withh[eo]ld|hold|retain|stop|freez)\w*\s+(?:[\w/()-]+\s+){0,5}?"
        r"(?:settlements?|funds?|monies|money|reserve|payments?|amounts?|transaction amounts?)\b|set[ -]off",
        re.I,
    ),
}

TOPICS = {
    "fees_pricing": r"\bfees?\b|\bMDR\b|pricing|platform fee|technology fee|Fee Credits",
    "tax_invoicing": r"\bGST\b|\bTDS\b|\btax(?:es)?\b|invoice|Form 131|Section 19",
    "refunds": r"\brefund",
    "chargebacks_disputes": r"chargeback|\bdisput",
    "fraud_risk": r"fraud|unauthori[sz]ed|risk score|suspicious|high-risk",
    "settlements": r"settle|Escrow Account|settlement timeline",
    "reserves_holds": r"\breserve|withh[eo]ld|hold period|tail period|set[ -]off",
    "kyc_onboarding": r"\bKYC\b|due diligence|CKYC|onboard",
    "suspension_termination": r"suspen|terminat",
    "prohibited_business": r"prohibited|real money|gaming|gambling",
    "marketplace_platform": r"marketplace|sub-merchant|third party|on behalf of|master merchant|payment aggregator",
    "cross_border": r"cross-border|PA-CB|PA - CB|international|currency|foreign|SNRR|\bLRS\b|export|import",
    "recurring_payments": r"e-mandate|mandate|subscription|recurring|\bAFA\b",
    "data_privacy_security": r"personal data|privacy|store card|card data|tokeni|data breach|security|Customer Data|consent",
    "liability_indemnity": r"\bliab|indemnif|warrant",
    "devices_offline": r"\bDevices?\b|\bPOS\b|soundbox|offline",
    "regulatory": r"\bRBI\b|\bNPCI\b|Applicable Laws|guidelines|regulat|Card Network",
    "products_programs": r"Optimizer|Magic Checkout|\bRTO\b|Razorpay Review|Superior|partner program|TokenHQ|Customisable Templates",
    "general_legal": r"laws of India|jurisdiction|assign|waiver|force majeure|intellectual property|advertis",
}
_TOPIC_RE = {k: re.compile(v, re.I) for k, v in TOPICS.items()}


def signals(text: str) -> dict:
    s = {k: len(p.findall(text)) for k, p in PATTERNS.items()}
    s["number"] += s.pop("money")
    s["silent_duration_hold"] = int(s["hold"] > 0 and s["number"] == 0)
    s["words"] = len(text.split())
    return s


def topics(text: str, section_title: str | None) -> list[str]:
    blob = f"{section_title or ''} {text}"
    scored = [(len(r.findall(blob)), k) for k, r in _TOPIC_RE.items()]
    scored = [x for x in scored if x[0] > 0]
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [k for _, k in scored[:3]]


def category_scores(s: dict) -> dict:
    """Rough priors in [0, 1]. Long clauses are penalised for A (hard to be unambiguous)."""
    w = max(s["words"], 1)
    length_pen = 1.0 if w <= 120 else 120 / w
    a = min(1.0, 0.45 * min(s["number"], 2) + 0.25 * min(s["prohibition"], 1) + 0.1 * min(s["obligation"], 2)) * length_pen
    a *= 0.6 if s["discretion"] else 1.0
    b = min(1.0, 0.3 * min(s["conditional"], 3) + 0.15 * min(s["hold"], 1) + 0.1 * min(s["number"], 1))
    c = min(1.0, 0.3 * min(s["discretion"], 2) + 0.25 * min(s["external"], 2) + 0.35 * s["silent_duration_hold"])
    return {"A": round(a, 3), "B": round(b, 3), "C": round(c, 3)}


# ---- a tiny deterministic TF-IDF for "related clause" retrieval -------------------------
_TOKEN = re.compile(r"[a-z][a-z\-]{2,}")
_STOP = set(
    "the and for any you your shall such with that this which under from have will has been are not its other "
    "per all may any upon into than then those these such being their there where whether including".split()
)


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


class TfIdf:
    def __init__(self, docs: dict[str, str]):
        self.tf = {k: Counter(_tokens(v)) for k, v in docs.items()}
        df = Counter()
        for c in self.tf.values():
            df.update(c.keys())
        n = len(docs)
        self.idf = {t: math.log((n + 1) / (d + 1)) + 1 for t, d in df.items()}
        self.vec = {k: self._norm({t: f * self.idf[t] for t, f in c.items()}) for k, c in self.tf.items()}

    @staticmethod
    def _norm(v: dict) -> dict:
        z = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / z for t, x in v.items()}

    def query(self, text: str, k: int = 5, exclude: set[str] | None = None) -> list[str]:
        """Search the whole document with free text (used by the judge to find clauses the author missed)."""
        tf = Counter(_tokens(text))
        q = self._norm({t: f * self.idf[t] for t, f in tf.items() if t in self.idf})
        exclude = exclude or set()
        sims = [(k_, sum(w * v.get(t, 0.0) for t, w in q.items())) for k_, v in self.vec.items() if k_ not in exclude]
        sims = [x for x in sims if x[1] > 0]
        sims.sort(key=lambda x: (-x[1], x[0]))
        return [k_ for k_, _ in sims[:k]]

    def score(self, a: str, b: str) -> float:
        va, vb = self.vec[a], self.vec[b]
        return sum(w * vb.get(t, 0.0) for t, w in va.items())

    def similar(self, key: str, k: int = 5, exclude: set[str] | None = None) -> list[tuple[str, float]]:
        q = self.vec[key]
        exclude = exclude or set()
        sims = []
        for other, v in self.vec.items():
            if other == key or other in exclude:
                continue
            s = sum(w * v.get(t, 0.0) for t, w in q.items())
            if s > 0:
                sims.append((other, round(s, 4)))
        sims.sort(key=lambda x: (-x[1], x[0]))
        return sims[:k]
