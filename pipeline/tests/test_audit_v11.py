"""The v1.1 checks fire on the defect they target and stay quiet on a clean twin."""
from rtq import audit_v11

INDEX = {
    "X.4.2": {"own_text": "If already settled, disputes follow the RBI notifications.", "xrefs": []},
    "X.4.3": {"own_text": "Subject to clause 4.2 above, a chargeback is resolved under these Terms.",
              "xrefs": [{"raw": "clause 4.2", "resolved": ["X.4.2"]}]},
    "X.2.1": {"own_text": "Chargeback documents within three days.", "xrefs": []},
}


def _b(branches, fact="Whether a chargeback was raised"):
    return {"id": "t", "category": "B_clarification_required", "notes": None,
            "gold": {"clarification": {"missing_fact": fact, "branches": [{"if": str(i), "clause_ids": b} for i, b in enumerate(branches)]}}}


def test_branch_xref_flags_subject_to_split():
    assert audit_v11.branch_xref_consistency(_b([["X.4.3", "X.2.1"], ["X.4.2"]]), INDEX)


def test_branch_xref_quiet_when_governing_clause_in_both():
    assert audit_v11.branch_xref_consistency(_b([["X.4.3", "X.4.2"], ["X.4.2"]]), INDEX) is None


def test_generic_fact():
    assert audit_v11.generic_fact(_b([["A.16.2"], ["X.2.1"]], fact="Whether a contract exists"))
    assert audit_v11.generic_fact(_b([["X.2.1"], ["X.4.2"]], fact="Whether a separately executed offline agreement covers it"))
    assert audit_v11.generic_fact(_b([["X.2.1"], ["X.4.2"]])) is None


def test_blind_disagrees():
    ex = {"category": "A_clear_answer", "notes": "Generator dissent on the label before the repair turn: ...", "gold": {}}
    assert "dissented" in audit_v11.blind_disagrees(ex, "C")
    assert audit_v11.blind_disagrees(ex, "A") is None
    assert audit_v11.blind_disagrees({**ex, "notes": None}, "B") == "labelled A, blind judge says B"
