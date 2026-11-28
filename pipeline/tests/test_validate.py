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


def _c(resp, **kw):
    base = dict(short_answer=None, confidence="low", escalate_to_human=True, ambiguity={
        "type": "silent", "known": [{"statement": "fees payable", "clause_ids": ["B.I.3.2"]}], "unknown": ["timing"],
        "why_unresolvable": "no timeline", "who_can_resolve": "account manager", "interim_posture": "plan for no refund",
        "next_steps": ["ask Razorpay"]}, response=resp)
    base.update(kw)
    return _a(**base)


def test_review_false_positives_now_pass(res):
    """Cases the stage-2 adversarial review showed were wrongly rejected."""
    c = _c("This is genuinely ambiguous: when fees are reversed isn't specified. Nothing in the Terms guarantees a "
           "refund of fees; Part B, Part I, Clauses 3.1, and 3.2 cover refunds and fees (effective 1 January 2026) "
           "but say nothing about timing. Ask your account manager in writing.")
    checks = validate(c, "C", SLOT, CTX, res, VCFG)
    assert checks["structure"]["passed"], checks["structure"]
    assert checks["numbers_grounded"]["passed"], checks["numbers_grounded"]
    for resp in ["Yes. Fees remain payable on each transaction even when you refund, under Clause 3.2 of Part B, Part I.",
                 "Yes. Fees remain payable on each transaction even when you refund (Clause 3.2 (Part B, Part I))."]:
        assert validate(_a(response=resp), "A", SLOT, CTX, res, VCFG)["prose_clause_refs"]["passed"], resp


def test_review_false_negatives_now_fail(res):
    bad = _a(response=_a().response + " Disputes must be raised within ten working days.")
    assert not validate(bad, "A", SLOT, CTX, res, VCFG)["numbers_grounded"]["passed"]
    off_anchor = dict(SLOT, anchor_clause_ids=["A.16.1"])
    assert not validate(_a(), "A", off_anchor, CTX + ["A.16.1"], res, VCFG)["anchor_cited"]["passed"]
    jargon = _a(question="Does Razorpay PA still take its fee from the Transaction Amount after we refund the buyer?")
    assert not validate(jargon, "A", SLOT, CTX, res, VCFG)["question_realism"]["passed"]


def test_calibration_round_phrasings(res):
    """Phrasings from the first generation batch that v1.0 wrongly rejected (see analysis/validator_calibration.md)."""
    for opener in ["The Terms don't give you a number for this.", "There's no concrete rule in the Terms you can point to.",
                   "The Terms set no refund cap or percentage here.", "The word excessive is never defined anywhere."]:
        c = _c(opener + " Part B, Part I, Clause 3.2 says fees remain payable on each transaction; ask Razorpay in writing "
                        "how it treats this, and plan as if the fee is not returned.")
        assert validate(c, "C", SLOT, CTX, res, VCFG)["structure"]["passed"], opener
    # a later bare clause number resolves to the earlier-named Part in which it exists and is cited
    a = _a(response="Yes. Part B, Part I, Clause 3.2 keeps fees payable on each transaction even after a refund. "
                    "Clause 3.2 applies whether or not you refund in full, so plan for it.")
    assert validate(a, "A", SLOT, CTX, res, VCFG)["prose_clause_refs"]["passed"]
    # a bare reference like "under 3.2" is a reference, not a figure
    a2 = _a(response="Yes. Fees remain payable on each transaction even after a refund (Part B, Part I, Clause 3.2); "
                     "breaching 3.2 is not the issue here, budgeting is.")
    assert validate(a2, "A", SLOT, CTX, res, VCFG)["numbers_grounded"]["passed"]


def test_calibration_keeps_true_failures(res):
    c = _c("Razorpay must release your funds within 30 days under Part B, Part I, Clause 3.2, so you're fine.")
    checks = validate(c, "C", SLOT, CTX, res, VCFG)
    assert not checks["structure"]["passed"]          # no statement that the Terms leave it open
    assert not checks["numbers_grounded"]["passed"]   # invented 30 days


def test_gap_claim_patterns_v11():
    """Phrasings the v1 gap pattern missed (found in review) are picked up by v1.1, and a sentence that only
    contains 'Provider' is not mistaken for 'provide'."""
    from rtq.judge import _GAP_SENT, _GAP_SENT_V11
    missed = ["the clauses don't say what happens.", "The Terms don't spell that process out.",
              "Rolling: the Terms have no top-up step.", "Part B, Part II, Clause 11 doesn't say how long a withhold lasts."]
    for s in missed:
        assert _GAP_SENT_V11.search(s), s
    assert not _GAP_SENT_V11.search("If they don't satisfy the Facility Provider, it can order the amount reversed.")
    assert _GAP_SENT.search("The Terms don't say what happens.")


# ---- v1.1 rules ---------------------------------------------------------------------------------
def _b(**kw):
    clar = {"question": "Was the refund issued before or after the payment settled to you?",
            "missing_fact": "whether the refund was issued before settlement",
            "how_to_find_it": "the payment's timeline in the dashboard", "why_it_matters": "it decides which clause applies",
            "branches": [{"if": "before", "then": "the fee is still payable", "clause_ids": ["B.I.3.2"]},
                         {"if": "after", "then": "refunds are at your discretion", "clause_ids": ["B.I.3.1"]}]}
    base = dict(short_answer=None, confidence="medium", clarification=clar,
                response="This depends on timing. Was the refund issued before or after the payment settled to you? "
                         "If before, Part B, Part I, Clause 3.2 keeps the fee payable; if after, Clause 3.1 leaves refunds to you.",
                followup={"user_reply": "It was before settlement.", "branch": 0,
                          "response": "Then the fee stays payable: Part B, Part I, Clause 3.2 applies to each transaction even after a refund."})
    base.update(kw)
    return _a(**base)


def test_b_with_followup_passes_structure(res):
    checks = validate(_b(), "B", SLOT, CTX, res, VCFG)
    assert checks["structure"]["passed"], checks["structure"]["detail"]


def test_b_without_followup_fails(res):
    checks = validate(_b(followup=None), "B", SLOT, CTX, res, VCFG)
    assert "followup" in checks["structure"]["detail"]


def test_b_followup_must_name_its_branch_clause_and_not_ask(res):
    fu = {"user_reply": "Before.", "branch": 0, "response": "Then Part B, Part I, Clause 3.1 applies. Anything else?"}
    detail = validate(_b(followup=fu), "B", SLOT, CTX, res, VCFG)["structure"]["detail"]
    assert "asks another question" in detail and "does not name a clause of the branch" in detail


def test_b_generic_fact_fails(res):
    clar = dict(_b().clarification.model_dump(by_alias=True), missing_fact="whether you have a separately signed offline agreement")
    detail = validate(_b(clarification=clar), "B", SLOT, CTX, res, VCFG)["structure"]["detail"]
    assert "separate agreement" in detail


def test_c_no_longer_requires_escalation(res):
    c = _a(short_answer=None, confidence="low", escalate_to_human=False, ambiguity={
        "type": "silent", "known": [{"statement": "fees payable", "clause_ids": ["B.I.3.2"]}], "unknown": ["timing"],
        "why_unresolvable": "no timeline", "who_can_resolve": "account manager", "interim_posture": "assume the fee stays",
        "next_steps": ["ask Razorpay"]},
        response="Fees stay payable on each transaction under Part B, Part I, Clause 3.2, but the Terms don't say when a "
                 "refunded fee is netted off. Ask your account manager in writing and assume it stays for now.")
    assert validate(c, "C", SLOT, CTX, res, VCFG)["structure"]["passed"]


def test_v11_window_pins_other_parts_scope():
    import json
    from pathlib import Path as P

    from rtq.context import assemble
    p = P(__file__).resolve().parents[1] / "data" / "derived" / "clauses.jsonl"
    if not p.exists():
        pytest.skip("needs the snapshot (python -m rtq snapshot && python -m rtq ingest)")
    idx = {json.loads(l)["id"]: json.loads(l) for l in p.read_text().splitlines() if l.strip()}
    old, new = assemble(["B.I.4.4"], "A", idx, 14000), assemble(["B.I.4.4"], "A", idx, 14000, part_scope=True)
    assert "B.VIII.5.1" in old and "B.VIII.1.1" not in old  # rtq-A-009: liability clause without the coverage
    assert {"B.VIII.intro.1", "B.VIII.1.1", "B.VIII.3.1"} <= set(new)


def test_fresh_seed_plans_every_slot_with_new_requests():
    """A new seed is a new run: every slot is planned and written fresh (nothing is kept from the first pass), and
    no writing request it sends can be answered from the committed cache. The committed seed's requests can."""
    import json
    from pathlib import Path as P

    import pytest
    from rtq.config import Config
    from rtq.generate import build_request
    from rtq.llm import Cache
    from rtq.plan import build_plan_fresh, build_plan_v11

    root = P(__file__).resolve().parents[1]
    p = root / "data" / "derived" / "clauses.jsonl"
    if not p.exists():
        pytest.skip("needs the snapshot (python -m rtq snapshot && python -m rtq ingest)")
    idx = {json.loads(l)["id"]: json.loads(l) for l in p.read_text().splitlines() if l.strip()}
    cache = Cache(root / ".cache" / "llm")

    def hits(cfg, slots):
        return sum(cache.get(build_request(cfg, s, s["anchor_clause_ids"], idx, 0)[0].key()) is not None for s in slots)

    base = Config.load()
    redo = [s for s in build_plan_v11(base, idx) if s["v11"] == "redo"]
    assert hits(base, redo) > 0  # the committed run replays

    cfg = Config.load()
    cfg.use_seed(42)
    fresh = build_plan_fresh(cfg, idx)
    assert cfg.fresh and {s["v11"] for s in fresh} == {"redo", "reserve"}
    assert hits(cfg, fresh) == 0


def test_hand_review_applies_only_to_the_reviewed_file(tmp_path):
    """The grader grades any JSONL. My hand review (analysis/) is used only for the exact file it was done on, and
    generation's records only for the file generate just wrote."""
    from pathlib import Path as P

    import pytest
    from rtq.config import Config

    ds = P(__file__).resolve().parents[2] / "dataset.jsonl"
    if not ds.exists():
        pytest.skip("needs the submitted dataset.jsonl")
    cfg = Config.load()
    cfg.raw["eval_dataset"] = str(ds)
    assert cfg.reviewed
    edited = tmp_path / "dataset_edited.jsonl"
    edited.write_bytes(ds.read_bytes().replace(b"?", b"??", 1))
    cfg.raw["eval_dataset"] = str(edited)
    assert not cfg.reviewed and not cfg.with_generation_records
