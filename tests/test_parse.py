import json
from pathlib import Path

import pytest

from rtq.parse import Parser, content_sha256, parse_file
from rtq.textnorm import for_match

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "mini_terms.html"
SNAPSHOT = ROOT / "data" / "snapshot" / "terms_annotated.html"
LOCK = ROOT / "data" / "snapshot" / "snapshot.lock.json"


def _idx(html: str):
    p = Parser(html).run()
    return {c.id: c for c in p.clauses.values()}, p.warnings


# ---- rules, on a synthetic fixture (runs without Razorpay's text) -----------------------
def test_fixture_rules():
    idx, warnings = _idx(FIXTURE.read_text())
    assert warnings == []
    # Part A prints its numbers; we keep them, and strip them from the stored text.
    assert idx["A.3.1"].own_text.startswith("Fees shall be charged")
    assert "$" not in idx["A.3.1"].own_text  # React comment markers are dropped
    # Lettered items under a literal clause are its children.
    assert idx["A.16.1(b)"].parent == "A.16.1"
    assert "authorities" in idx["A.16.1"].text  # parent text includes children
    # Roman list directly under a section header.
    assert idx["A.17(ii)"].own_text.startswith("Gaming")
    # Part B lettered items are dotted, the way the Terms cross-reference them.
    assert idx["B.I.3.2"].shown_as == "3(b)"
    assert "B.I.3(b)" in idx["B.I.3.2"].aliases
    # A lettered run that restarts at "a" nests under the item ending in ":".
    assert idx["B.I.4.2(a)"].parent == "B.I.4.2"
    assert idx["B.I.4.2(b)"].own_text == "You shall not store card data."
    # Decimal list items as clauses, with true DOM nesting.
    assert idx["B.II.2(b)"].parent == "B.II.2"
    # Definitions and preamble.
    assert "A.DEF.chargeback" in idx
    assert idx["A.intro.2"].own_text.startswith("Please read")
    # Footer notices are their own part.
    assert idx["N.intro.1"].part == "N"


def test_fixture_xrefs():
    idx, _ = _idx(FIXTURE.read_text())
    from rtq.parse import resolve_xrefs

    refs = resolve_xrefs(idx["B.I.4.1"], idx)
    resolved = [r for x in refs for r in x["resolved"]]
    assert resolved == ["B.I.3.2", "A.16"]


def test_for_match_folds_typography():
    assert for_match("“Chargeback”  shall mean ") == for_match('"chargeback" shall mean')
    assert for_match("five (5) days.") == for_match("Five (5) days")


# ---- the real snapshot (skipped when it has not been captured locally) -----------------
needs_snapshot = pytest.mark.skipif(not SNAPSHOT.exists(), reason="run `python -m rtq snapshot` first")


@needs_snapshot
def test_snapshot_matches_lock():
    recs, warnings = parse_file(SNAPSHOT)
    lock = json.loads(LOCK.read_text())
    assert warnings == []
    assert len(recs) == lock["n_clauses"]
    assert content_sha256(recs) == lock["content_sha256"]


@needs_snapshot
def test_snapshot_seed_clauses():
    recs, _ = parse_file(SNAPSHOT)
    idx = {r["id"]: r for r in recs}
    ids = [r["id"] for r in recs]
    assert len(ids) == len(set(ids))
    expect = {
        "B.I.3.4": "irrespective of whether You have refunded",
        "B.I.3.5": "auto-refund to the customer within five (5) days",
        "B.I.4.1": "entitled to suspend settlements to You during the pendency",
        "B.I.4.2": "DBR.No.Leg.BC.78/09.07.005/2017-18",
        "B.I.4.3": "results in a Chargeback",
        "B.I.4.5": "fraud amount thresholds",
        "A.14.10": "real money online gaming",
        "A.16.1": "immediately suspend Services and settlement",
        "B.I.2.4": "notice of termination",
    }
    for cid, frag in expect.items():
        assert frag in idx[cid]["text"], cid
    assert len(idx["A.16.1"]["children"]) == 10
    assert idx["B.I.3.4"]["shown_as"] == "3(d)"
    resolved = [r for x in idx["B.I.4.1"]["xrefs"] for r in x["resolved"]]
    assert resolved == ["B.I.2.1", "B.I.2.2", "A.16"]
    for r in recs:  # structural invariants
        if r["parent"]:
            assert r["parent"] in idx
            assert r["own_text"] in idx[r["parent"]]["text"]
