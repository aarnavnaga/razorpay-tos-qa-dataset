## Validator calibration round (between the first generation pass and the repair pass)

This round happened during the v1 run; example IDs here refer to `out/v1/dataset.jsonl` (in v1.1, for instance,
`SEED-A2` became `rtq-C-021`). IDs in this file are plan slot IDs (`out/plan.jsonl`), because calibration happened
before examples were numbered; `provenance.slot_id` in `out/v1/dataset.jsonl` maps each to its example (for instance `C-06` is `rtq-C-014`, `B-01`
is `rtq-B-009`, `SEED-A2` is `rtq-A-002`). Example IDs are written with the `rtq-` prefix.

The validators were written before any data existed. After the first 60 generation responses came back,
every rejection was read by hand **before** any repair call was spent. 21 of 60 slots failed at least one
check under the v1.0 validators. Reading them split the failures into two groups:

**True failures (kept, and caught by design): 4 slots**
- `B-01`, `B-04`: the generator refused the anchor (`category_fit: false`) with a sound reason (no
  checkable fact changes the answer). They moved to fallback anchors.
- `SEED-A2`: the generator refused category A for the client's own labelled seed, because the current
  clause covers only payments "late authorized but not captured" and says Razorpay "may" refund. The label
  is fixed by the client, so the slot got one repair turn asking for the best A example with the scope stated,
  and the dissent is recorded in the example's `notes` (see section 0 of the eval summary).
- `C-06`: cited Part B, Part I, Clause 2.4, which was **not in its context**. The clause is real and the quote
  verbatim, but the worker most likely carried it over from another request in the same shard, which is the
  cross-request contamination risk of agent workers, caught by `citations_from_context`.

**Validator false positives (17 slots), each confirmed by reading the response and fixed at the rule:**

| rule | v1.0 behaviour | example that was wrongly rejected | fix |
|---|---|---|---|
| C `structure`: "says the Terms leave it open" | fixed phrase list | "The Terms don't give you a number." / "There's no concrete rule in the Terms." / "The Terms set no refund cap" | added a pattern for negated Terms verbs ("don't give/say/set/specify ...") and "no <rule/number/cap/threshold ...>" |
| `prose_clause_refs` | a bare "Clause 4.1" needed its Part in the same sentence | "Part B, Part I, Clause 4.1 ... Clause 4.1 is only triggered when ..." | a bare number resolves to the most recently named Part in which it exists and is cited |
| B `structure`: branches cite different clauses | rejected branches resting on one clause | Part A, Clause 9.3: reimbursement applies only if a network fine was levied; both branches cite 9.3 | dropped as a hard rule (a fact can decide whether one clause's obligation triggers); the judge's `branches_differ_and_cited` covers it |
| B `structure`: question in response | `partial_ratio >= 90` against the whole response | a lightly reworded clarifying question | compare the response's question sentence with `token_set_ratio >= 75` |
| C `structure`: overclaim | "100%" counted as overclaiming | "100% of each settlement is withheld" (the clause's own figure) | removed; figures are checked by `numbers_grounded` |
| `numbers_grounded` | bare clause numbers counted as figures | "breaching 14.2(c)" | bare numbers equal to a cited clause's number, or with a parenthesised letter, are stripped as references |

Every fix kept the dangerous cases failing; `tests/test_validate.py::test_calibration_keeps_true_failures`
pins that an invented "within 30 days" with no statement of uncertainty still fails two checks, alongside the
false-positive phrasings (`test_calibration_round_phrasings`). No response was edited; all re-validation ran on
the cached responses. The funnel in section 2 reports the **recalibrated** validators. Recomputed exactly by
running the committed v1.0 `validate.py` (commit 190ef81) on the same 60 cached first-attempt responses:
**v1.0 passed 39/60 (65%); the recalibrated validators pass 56/60 (93%)**, and the 4 they still reject are
the 4 true failures above.

### Which v1.0 rules rejected the 17, and what the judge later said about them

Recounted by running the v1.0 `validate.py` (commit 190ef81) on each slot's first-attempt response, with the same
context IDs the generator was given. A slot can fail more than one rule.

| v1.0 rule | slots rejected | slots |
|---|---|---|
| C `structure`: "never says the Terms leave this open" | 8 | SCN-C1, SCN-C6, SCN-C7, C-01, C-04, C-08, C-09, C-12 |
| `prose_clause_refs`: bare clause number without its Part | 8 | SEED-B1, SEED-B2, SEED-C2, SCN-C4, SCN-C7, A-10, B-06, B-11 |
| B `structure`: branches cite identical clauses | 1 | B-05 |
| B `structure`: clarifying question not found in the response | 1 | B-06 |
| C `structure`: "100%" treated as overclaiming | 1 | C-10 |
| `numbers_grounded`: clause number read as a figure | 1 | C-10 |

The judge passed 11 of the 17 (against 32 of the 39 that passed v1.0 outright). Of the 6 it failed
(`rtq-B-001`, `-B-002`, `-B-019`, `-C-002`, `-C-008`, `-C-017`), none failed for the reason v1.0 gave: the judge's
issues are a non-decisive clarifying fact (B-001, B-019), a misread cross-reference (B-002), an overstated gap
(C-008), a dropped qualifier (C-002) and padded near misses (C-017). So the rule fixes removed false rejections
without letting through the defect each rule was written to catch; the weaker judge pass rate in this group
comes from defects no v1.0 rule tested for.

