"""The validators must pass good examples and catch each class of defect they exist for."""
from dataclasses import asdict
from pathlib import Path

import pytest

from rtq.parse import Parser
from rtq.schema import GenOutput
from rtq.validate import ClauseResolver, all_passed, validate

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "mini_terms.html"
VCFG = {"min_quote_words": 3, "max_quote_words": 30, "leak_ngram": 8, "max_response_words": 260}


@pytest.fixture(scope="module")
def res():
    p = Parser(FIXTURE.read_text()).run()
    return ClauseResolver({c.id: asdict(c) for c in p.clauses.values()})


def _a(**kw):
    base = {
        "category_fit": {"fits": True, "reason": "explicit rule"},
        "scenario": "finance lead refunded an order",
        "question": "We refunded an order in full yesterday, do we still pay Razorpay for that transaction?",
        "citations": [{"clause_id": "B.I.3.2", "quote": "Fees remain payable on each Transaction irrespective of refund",
                       "role": "primary", "supports": "fee still payable"}],
        "short_answer": "Yes, the fee is still payable.",
        "clarification": None, "ambiguity": None,
        "response": "Yes. Under Part B, Part I, Clause 3.2, fees remain payable on each transaction even when you refund "
                    "the customer, so a full refund does not reverse the fee. Budget for it in your refund flows.",
        "confidence": "high", "escalate_to_human": False, "risk_level": "low", "topic_tags": ["refunds"],
    }
    base.update(kw)
    return GenOutput.model_validate(base)


SLOT = {"anchor_clause_ids": ["B.I.3.2"], "fixed_question": None}
CTX = ["B.I.3.1", "B.I.3.2"]


def test_good_a_passes(res):
    checks = validate(_a(), "A", SLOT, CTX, res, VCFG)
    assert all_passed(checks), {k: v for k, v in checks.items() if not v["passed"]}


def test_quote_not_in_clause_fails(res):
    bad = _a(citations=[{"clause_id": "B.I.3.2", "quote": "fees are refunded along with the customer payment",
                         "role": "primary", "supports": "x"}])
    assert not validate(bad, "A", SLOT, CTX, res, VCFG)["quotes_verbatim"]["passed"]


def test_unknown_clause_and_prose_ref_fail(res):
    bad = _a(response=_a().response.replace("Clause 3.2", "Clause 3.9"))
    checks = validate(bad, "A", SLOT, CTX, res, VCFG)
    assert not checks["prose_clause_refs"]["passed"]


def test_invented_number_fails(res):
    bad = _a(response=_a().response + " Refunds settle within 7 days.")
    assert not validate(bad, "A", SLOT, CTX, res, VCFG)["numbers_grounded"]["passed"]


def test_question_leak_fails(res):
    bad = _a(question="Under clause 3.2, do fees remain payable on each Transaction irrespective of refund?")
    assert not validate(bad, "A", SLOT, CTX, res, VCFG)["question_realism"]["passed"]


def test_vague_b_fails(res):
    b = _a(short_answer=None, confidence="medium", clarification={
        "question": "Could you share more details?", "missing_fact": "x", "how_to_find_it": "dashboard", "why_it_matters": "y",
        "branches": [{"if": "a", "then": "b", "clause_ids": ["B.I.3.2"]}, {"if": "c", "then": "d", "clause_ids": ["B.I.3.1"]}]},
        response="It depends. Could you share more details? Then I can say what Part B, Part I, Clause 3.2 means for you.")
    checks = validate(b, "B", SLOT, CTX, res, VCFG)
    assert "generic" in checks["structure"]["detail"]


def test_c_overclaim_and_no_uncertainty_fail(res):
    c = _a(short_answer=None, confidence="low", escalate_to_human=True, ambiguity={
        "type": "silent", "known": [{"statement": "fees payable", "clause_ids": ["B.I.3.2"]}], "unknown": ["timing"],
        "why_unresolvable": "no timeline", "who_can_resolve": "account manager", "interim_posture": "assume no refund",
        "next_steps": ["ask Razorpay"]},
        response="Razorpay will definitely return the fee. Part B, Part I, Clause 3.2 covers fees on each transaction "
                 "and refunds, and nothing else matters here for your team or for your customers at all.")
    checks = validate(c, "C", SLOT, CTX, res, VCFG)
    assert not checks["structure"]["passed"]
    assert "overclaiming" in checks["structure"]["detail"]
    assert "never says" in checks["structure"]["detail"]


def test_unqualified_clause_ref_fails(res):
    bad = _a(response="Yes. Fees remain payable on each transaction even when you refund (Clause 3.2). Plan for it.")
    checks = validate(bad, "A", SLOT, CTX, res, VCFG)
    assert not checks["prose_clause_refs"]["passed"]
    ok = _a(response="Yes. Under Part B, Part I, Clauses 3.1 and 3.2, refunds are at your discretion and fees remain "
                     "payable on each transaction even when you refund the customer.",
            citations=_a().citations + [{"clause_id": "B.I.3.1", "quote": "Refunds are at Your discretion",
                                         "role": "supporting", "supports": "refund discretion"}])
    assert validate(ok, "A", SLOT, CTX, res, VCFG)["prose_clause_refs"]["passed"]
