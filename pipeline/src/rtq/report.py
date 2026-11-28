"""Stage 5: build out/eval_details.md (+ eval_metrics.json, quality.jsonl); summary.py then writes the short out/eval_summary.md from the dataset, trail and judgments.

Every number in the summary is computed here from committed files, so `python -m rtq report`
reproduces the summary exactly. The hand-written analysis of the three worst examples lives in
the hand-written worst-3 section of out/eval_summary.md (summary.py) when present.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from statistics import mean

from .config import Config
from .judge import CORRUPTIONS, DIMS, EXPECT, FLAGS

CATS = ["A_clear_answer", "B_clarification_required", "C_genuine_ambiguity"]
SHORT = {"A_clear_answer": "A", "B_clarification_required": "B", "C_genuine_ambiguity": "C"}
CHECKLIST = {
    "all": ["claims_supported", "citations_support_claims", "preserves_scope", "current_numbering"],
    "A": ["answer_in_first_sentence"],
    "B": ["single_question", "names_decisive_fact", "branches_differ_and_cited", "fact_is_checkable"],
    "C": ["names_the_gap", "cites_known_and_near_misses", "names_who_resolves", "no_guessing"],
}


def _load_jsonl(p):
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def _kappa(a: list[int], b: list[int], weighted: bool = False, k: int = 5) -> float | None:
    n = len(a)
    if n == 0:
        return None
    cats = list(range(1, k + 1))
    w = (lambda i, j: ((i - j) ** 2) / ((k - 1) ** 2)) if weighted else (lambda i, j: 0.0 if i == j else 1.0)
    obs = sum(w(x, y) for x, y in zip(a, b)) / n
    pa, pb = Counter(a), Counter(b)
    exp = sum(w(i, j) * pa[i] * pb[j] for i in cats for j in cats) / (n * n)
    return None if exp == 0 else round(1 - obs / exp, 3)


def passes(r: dict) -> bool:
    if not r:
        return False
    dims_ok = all((r.get(d) or {}).get("score", 0) >= 4 for d in DIMS)
    flags_ok = not any((r.get("flags") or {}).get(f) for f in FLAGS)
    ck_ok = not any(v is False for v in (r.get("checklist") or {}).values())
    return dims_ok and flags_ok and ck_ok


def composite(r: dict) -> float:
    if not r:
        return -99
    dims = [(r.get(d) or {}).get("score", 0) for d in DIMS]
    n_flags = sum(bool((r.get("flags") or {}).get(f)) for f in FLAGS)
    n_ck = sum(v is False for v in (r.get("checklist") or {}).values())
    return round(mean(dims) + 0.5 * min(dims) + 0.5 * r.get("overall", 0) - 1.0 * n_flags - 0.5 * n_ck, 3)


def _table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


GROUP_LABELS = {"v1_0_first_pass": "passed validators v1.0 on the first attempt",
                "rescued_by_recalibration": "failed v1.0, passes after the rule fixes (no regeneration)",
                "needed_llm_repair_or_reanchor": "needed an LLM repair turn or a new anchor"}


def _silence_line(v1d, metrics):
    """False-silence before and after: the v1.1 gate's main target."""
    try:
        m1 = json.loads((v1d / "eval_metrics.json").read_text()).get("silence_audit", {})
    except (OSError, ValueError):
        return ""
    m2 = metrics.get("silence_audit", {})
    if not m1 or not m2:
        return ""
    def parts(m):
        mr = m.get("manual_review", {})
        return (m["verdicts"].get("addressed", 0), m["claims"], len(m.get("examples_with_false_silence", [])),
                mr.get("examples", {}).get("real", 0), mr.get("examples", {}).get("partial", 0))
    a1, n1, e1, r1, p1 = parts(m1)
    a2, n2, e2, r2, p2 = parts(m2)
    metrics["v1_vs_v11"]["false_silence"] = {"v1": {"addressed_claims": a1, "claims": n1, "confirmed_examples": r1, "partial_examples": p1},
                                             "v1.1": {"addressed_claims": a2, "claims": n2, "confirmed_examples": r2, "partial_examples": p2}}
    return (f"\n**False silence, the gate's main target.** The full-document audit marked {a1}/{n1} \"the Terms don't say\" claims "
            f"as addressed elsewhere in v1 ({e1} examples; on clause-text review {r1} had a real false gap and {p1} a partial one) "
            f"and {a2}/{n2} in v1.1 ({e2} examples; {r2} real, {p2} partial). Same Sonnet auditor, same prompt; the gate ran the "
            f"audit on Opus before shipping.\n")


def _clip(s, n):
    """Shorten to at most n characters at a word boundary, marking the cut."""
    s = (s or "").replace("|", "/").strip()
    if len(s) <= n:
        return s
    return s[:n].rsplit(" ", 1)[0].rstrip(",;:") + " (...)"


def _pct(x, n):
    return f"{100 * x / n:.0f}%" if n else "n/a"


def _cat_stats(ds: list[dict], rubric: dict, blind: dict, confirmed: set, addressed: set) -> dict:
    """Per-category quality numbers, computed the same way for v1 and v1.1 so the two can be compared."""
    out = {}
    for c in CATS + ["all"]:
        es = [e for e in ds if c == "all" or e["category"] == c]
        jp = [e for e in es if passes(rubric.get(e["id"]))]
        ba = [e for e in es if (blind.get(e["id"]) or {}).get("category") == e["category"][0]]
        strict = [e for e in jp if e in ba and e["id"] not in confirmed and e["id"] not in addressed]
        w = [len(e["gold"]["response"].split()) for e in es]
        out[c if c == "all" else SHORT[c]] = {
            "n": len(es), "judge_pass": len(jp), "blind_agree": len(ba), "strict": len(strict),
            "words": (min(w), max(w)) if w else (0, 0),
            "escalate": sum(e["gold"]["escalate_to_human"] for e in es),
            "terms_dont_opening": sum(bool(re.match(r"the terms (?:don't|do not|doesn't)", e["gold"]["response"].lower().replace("’", "'"))) for e in es),
            "mean_overall": round(mean(rubric[e["id"]]["overall"] for e in es if rubric.get(e["id"])), 2) if es else 0,
        }
    return out


def build(cfg: Config, index: dict):
    out = cfg.path("out_dir")
    ds = _load_jsonl(out / "dataset.jsonl")
    plan = _load_jsonl(out / "plan.jsonl")
    trail = json.loads((out / "generation_trail.json").read_text()) if (out / "generation_trail.json").exists() else {}
    rejected = _load_jsonl(out / "rejected.jsonl")
    js = _load_jsonl(out / "judgments.jsonl")
    lock = json.loads(cfg.path("snapshot_lock").read_text())
    by = defaultdict(dict)
    for j in js:
        by[j["kind"]][j["example_id"]] = j["result"]
    rubric, blind, stab = by["rubric"], by["blind"], by["stability"]
    exs = {e["id"]: e for e in ds}
    metrics: dict = {}
    L = []
    APPX = []  # run-hygiene checks, printed after the main story

    # ---------------- header
    gen_backends = Counter(e["provenance"]["generator"]["backend"] for e in ds)
    judge_fb = Counter(j.get("fulfilled_by") for j in js)
    L.append("# Evaluation details\n")
    L.append("The full diagnostic report. The short version, with the verdict, the judge's rubric and the three worst examples, is [`eval_summary.md`](eval_summary.md).\n")
    L.append(f"Generated by `python -m rtq report` from committed outputs. Pipeline {cfg['pipeline_version']}, seed {cfg.seed}.\n")
    L.append(_table(["item", "value"], [
        ["Terms snapshot", f"{lock['url']} ({lock.get('banner_effective')}), captured {lock.get('captured_at_utc')}"],
        ["wording pin (page_text_sha256)", f"`{lock['page_text_sha256'][:16]}`"],
        ["generator", f"{cfg['generation']['model']}; " + ", ".join(f"{v} examples via the {k} backend" for k, v in gen_backends.items())],
        ["judge", f"{cfg['judge']['model']}; " + ", ".join(f"{v} calls fulfilled by {k}" for k, v in judge_fb.items())],
        ["examples", f"{len(ds)} ({', '.join(f'{SHORT[c]}={sum(e['category'] == c for e in ds)}' for c in CATS)})"],
    ]))

    # ---------------- headline (filled after the sections compute their metrics; placeholder index)
    headline_at = len(L)
    L.append("")
    ba_at = len(L)  # v1 -> v1.1 comparison, filled at the end
    L.append("")

    # ---------------- seed re-grounding
    L.append("\n## 0. The assignment's seed questions against the current Terms\n")
    seed_rows = []
    for e in ds:
        if e["provenance"]["origin"] != "assignment_seed":
            continue
        prim = list(dict.fromkeys(c["label"] for c in e["gold"]["citations"] if c["role"] == "primary"))
        b = (blind.get(e["id"]) or {}).get("category", "?")
        seed_rows.append([e["provenance"]["slot_id"], SHORT[e["category"]], "; ".join(prim[:2]), b, _clip(e.get("notes"), 200)])
    if seed_rows:
        L.append(_table(["seed", "shipped as", "primary clause(s)", "judge blind call", "what changed"], seed_rows))
    lost = [p["slot_id"] for p in plan if p.get("origin") == "assignment_seed" and p["slot_id"] not in
            {e["provenance"]["slot_id"] for e in ds}]
    if lost:
        L.append(f"\nAssignment seeds that did not survive validation: {', '.join(lost)} (see out/rejected.jsonl).")

    # ---------------- composition
    L.append("\n## 1. Dataset composition\n")
    orig = Counter((SHORT[e["category"]], e["provenance"]["origin"]) for e in ds)
    parts = Counter(index[c["clause_id"]]["part"] for e in ds for c in e["gold"]["citations"] if c["role"] == "primary")
    rows = []
    for c in CATS:
        es = [e for e in ds if e["category"] == c]
        if not es:
            continue
        words = [len(e["gold"]["response"].split()) for e in es]
        cites = [len(e["gold"]["citations"]) for e in es]
        rows.append([SHORT[c], len(es), orig[(SHORT[c], "assignment_seed")], orig[(SHORT[c], "scenario_seed")],
                     orig[(SHORT[c], "planned")], f"{mean(words):.0f}", f"{mean(cites):.1f}"])
    L.append(_table(["cat", "n", "assignment seeds", "scenario seeds", "planned", "mean response words",
                     "mean citations"], rows))
    openings = [" ".join(re.findall(r"[a-z']+", e["gold"]["response"].lower())[:3]) for e in ds]
    qopen = [" ".join(re.findall(r"[a-z']+", e["question"].lower())[:3]) for e in ds]
    metrics["opening_diversity"] = round(len(set(openings)) / max(len(ds), 1), 3)
    metrics["question_opening_diversity"] = round(len(set(qopen)) / max(len(ds), 1), 3)
    L.append(f"\nPrimary citations by Part: {', '.join(f'{k}: {v}' for k, v in sorted(parts.items()))}. "
             f"Distinct response openings (first three words): {len(set(openings))}/{len(ds)}; "
             f"distinct question openings: {len(set(qopen))}/{len(ds)}.")

    # ---------------- validator funnel
    L.append("\n## 2. Deterministic validation funnel\n")
    L.append("Every slot is generated once; failures get one repair turn with the validator report; "
             "if the generator says the anchor can't support the category, the slot moves to a fallback anchor.\n")
    fail_checks = Counter()
    for t in trail.values():
        for x in t["trail"]:
            for k in x["failed"]:
                fail_checks[k] += 1
    plan_cat = {p["slot_id"]: p["category"] for p in plan}
    trail = {k: v for k, v in trail.items() if v["status"] != "kept"}  # v1.1: kept v1 examples were not generated again
    rows = []
    for cat in "ABC":
        n = sum(1 for sid in trail if plan_cat.get(sid) == cat)
        p1 = sum(1 for sid, t in trail.items() if plan_cat.get(sid) == cat and t["trail"] and not t["trail"][0]["failed"])
        pf = sum(1 for sid, t in trail.items() if plan_cat.get(sid) == cat and t["status"] == "passed")
        ra = sum(1 for sid, t in trail.items() if plan_cat.get(sid) == cat and len({tuple(x["anchors"]) for x in t["trail"]}) > 1)
        dd = sum(1 for r in rejected if r.get("reason", "").startswith("near-duplicate") and SHORT.get(r["category"], r["category"]) == cat)
        fin = sum(1 for e in ds if SHORT[e["category"]] == cat)
        rows.append([cat, n, f"{p1} ({_pct(p1, n)})", ra, f"{pf} ({_pct(pf, n)})", dd, fin])
    if cfg.get("v11"):
        kept_by_cat = Counter(SHORT[e["category"]] for e in ds if e["provenance"]["pipeline_version"].startswith("1.0"))
        rows = [r[:4] + [r[4], r[5], f"{r[6]} ({kept_by_cat.get(r[0], 0)} kept + {r[6] - kept_by_cat.get(r[0], 0)} new)"] for r in rows]
        L.append("v1.1: rows count only the slots generated in this run (kept v1 examples were not generated again). "
                 "\"shipped\" is after the gate as well as the validators; \"final\" adds the kept examples.\n")
        L.append(_table(["cat", "slots generated", "pass 1st attempt", "re-anchored", "shipped", "dropped as near-dupes", "final"], rows))
    else:
        L.append(_table(["cat", "slots", "pass 1st attempt", "re-anchored", "pass after repair", "dropped as near-dupes", "final"], rows))
    attempts = sum(len(t["trail"]) for t in trail.values())
    L.append(f"\nLLM generation calls: {attempts}. Check failures across all attempts (an attempt can fail several): "
             + ", ".join(f"`{k}` {v}" for k, v in fail_checks.most_common()) + ".")
    metrics["validator_fail_counts"] = dict(fail_checks)
    gate = _load_jsonl(out / "gate.jsonl") if (out / "gate.jsonl").exists() else []
    gate_tail_at = None
    if gate:
        L.append("\n**The v1.1 gate.** Before an example may ship it must pass two checks on Opus 5.5 (not the Sonnet judge "
                 "used below, so the evaluation is not the instrument the gate selected on): a blind A/B/C call that agrees "
                 "with its label, and a full-document audit that finds none of its \"the Terms don't say\" claims addressed "
                 "elsewhere. A new example that fails gets one feedback turn (the findings, plus the clauses the audit cited); "
                 "a kept v1 example that fails is regenerated; whatever fails again is rejected, except the brief's own "
                 "questions, which ship with the finding in `notes`.\n")
        kept_ids = {e["id"] for e in ds if e["provenance"]["pipeline_version"].startswith("1.0")}
        names = {"r0": "round 0: every candidate", "r1": "round 1: after feedback or regeneration",
                 "reanchor": "backup anchors for rejected slots", "reserve": "reserves"}
        rows = []
        for tag in ("r0", "r1", "reanchor", "reserve"):
            gs = [g for g in gate if g["round"] == tag]
            if not gs:
                continue
            fails = [g for g in gs if not g["pass"]]
            bl = sum(1 for g in fails if g["blind"] != g["example_id"][4])
            si = sum(1 for g in fails if g["silence"])
            k_fail = sum(1 for g in fails if g.get("candidate", "kept v1" if g["example_id"] in kept_ids else "new") == "kept v1")
            rows.append([names[tag], len(gs), len(gs) - len(fails), len(fails), bl, si, k_fail])
        L.append(_table(["gate round", "checked", "passed", "failed", "failed: blind call", "failed: gap addressed", "failed: kept v1 examples"], rows))
        shipped_flagged = [e["id"] for e in ds if "v1.1 gate:" in (e.get("notes") or "")]
        rej = [r for r in rejected if r.get("reason") == "failed the gate"]
        metrics["gate"] = {"rounds": {r[0]: {"checked": r[1], "passed": r[2]} for r in rows}, "rejected": len(rej),
                           "shipped_flagged": shipped_flagged}
        gm = out / "llm_manifest_gate.jsonl"
        if gm.exists():
            gr = _load_jsonl(gm)
            gc = Counter(r["purpose"].split(":")[0] for r in gr)
            L.append(f"\nGate calls: {len(gr)} ({gc.get('gate-blind', 0)} blind, {gc.get('gate-silence', 0)} silence audit), "
                     f"requested from {', '.join(sorted({r['requested_model'] for r in gr}))} (out/llm_manifest_gate.jsonl).")
        gate_tail_at = len(L)
        L.append("")
        L.append(f"\nRejected by the gate: {len(rej)}" + (f" ({', '.join(r['slot_id'] for r in rej)})" if rej else "")
                 + ". The brief's questions shipped despite a gate finding: "
                 + (", ".join(f"`{i}`" for i in shipped_flagged) or "none") + ".")

    # ---------------- judge scores
    L.append("\n## 3. LLM-as-judge scores\n")
    L.append("Five dimensions scored 1-5 against anchored rubrics (prompts/judge_rubric_system.md), with reasoning "
             "written before each score, plus a yes/no checklist and hard flags. **Pass** = every dimension >= 4, "
             "no flag, no failed checklist item. The judge is a different model from the generator, and it sees the "
             "author's clause context plus a whole-document search on the question, so it can catch a clause the author missed.\n")
    L.append(_table(["dimension", "5 looks like", "1 looks like"], [
        ["grounding", "every statement supported by the clause text", "invented rules, numbers or conclusions"],
        ["citation_precision", "exact clauses; quotes support their claims", "citations don't support the answer"],
        ["behavior_fit", "A answers first; B one fact-naming question + cited branches; C names the gap, the knowns and who resolves",
         "wrong answer, vague question, or a confident guess"],
        ["question_realism", "natural, specific, business language", "paraphrase of the clause, clause numbers, legal jargon"],
        ["calibration", "confidence, risk and escalation fit the case", "dangerously overconfident or uselessly hedged"],
    ]))
    L.append("")
    rows = []
    for c in CATS + ["all"]:
        ids = [e["id"] for e in ds if c == "all" or e["category"] == c]
        rs = [rubric[i] for i in ids if rubric.get(i)]
        if not rs:
            continue
        row = [SHORT.get(c, "all"), len(rs)] + [f"{mean(r[d]['score'] for r in rs):.2f}" for d in DIMS]
        row += [f"{mean(r['overall'] for r in rs):.2f}", f"{sum(passes(r) for r in rs)}/{len(rs)}"]
        rows.append(row)
    L.append(_table(["cat", "n"] + DIMS + ["overall", "pass"], rows))
    metrics["pass_rate"] = round(sum(passes(rubric.get(e["id"])) for e in ds) / max(len(ds), 1), 3)
    sev_c = Counter(((rubric.get(e["id"]) or {}).get("most_serious_issue") or {}).get("severity", "?") for e in ds)
    msc = [(e["id"], (rubric.get(e["id"]) or {}).get("missed_settling_clause")) for e in ds
           if (rubric.get(e["id"]) or {}).get("missed_settling_clause")]
    metrics["severity"] = dict(sev_c)
    L.append("\nMost serious issue per example (judge): " + ", ".join(f"{k} {sev_c.get(k, 0)}" for k in ("none", "minor", "major", "critical"))
             + (f". The judge named a clause the example should have used in {len(msc)} examples: "
                + ", ".join(f"`{i}` ({c})" for i, c in msc) if msc else "") + ".")
    fl = Counter(f for e in ds for f in FLAGS if ((rubric.get(e["id"]) or {}).get("flags") or {}).get(f))
    L.append("\nFlags raised on the shipped dataset: " + (", ".join(f"`{k}` {v}" for k, v in fl.most_common()) or "none") + ".")
    ck_rows = []
    clean = [rubric[e["id"]] for e in ds if rubric.get(e["id"])]  # the shipped examples only, not corrupted copies
    for group, items in CHECKLIST.items():
        for it in items:
            vals = [(r.get("checklist") or {}).get(it) for r in clean]
            vals = [v for v in vals if v is not None]
            if vals:
                ck_rows.append([group, f"`{it}`", f"{sum(vals)}/{len(vals)}"])
    L.append("\nChecklist (true / applicable):\n")
    L.append(_table(["applies to", "item", "true"], ck_rows))

    # ---------------- label validity
    L.append("\n## 4. Are the categories real? Blind classification\n")
    L.append("The judge sees only the question and the clauses (no answer, no label) and picks A/B/C. "
             "Rows: our label. Columns: the judge's blind call.\n")
    cm = Counter()
    for e in ds:
        b = blind.get(e["id"]) or {}
        cm[(SHORT[e["category"]], b.get("category", "?"))] += 1
    rows = [[f"**{r}**"] + [cm[(r, c)] for c in "ABC"] + [cm[(r, "?")]] for r in "ABC"]
    L.append(_table(["label \\ blind", "A", "B", "C", "unparsed"], rows))
    agree = sum(cm[(k, k)] for k in "ABC")
    nl = sum(1 for e in ds if (rubric.get(e["id"]) or {}).get("label_check", {}).get("agrees_with_label"))
    metrics["blind_agreement"] = round(agree / max(len(ds), 1), 3)
    called = Counter((blind.get(e["id"]) or {}).get("category") for e in ds)
    prec = {c: sum(1 for e in ds if (blind.get(e["id"]) or {}).get("category") == SHORT[c] == SHORT[e["category"]]) for c in CATS}
    metrics["blind_precision"] = {SHORT[c]: f"{prec[c]}/{called.get(SHORT[c], 0)}" for c in CATS}
    L.append("\nRead by column, the blind judge leans to C: when it says C it matches the label "
             f"{prec[CATS[2]]}/{called.get('C', 0)} times (A {prec[CATS[0]]}/{called.get('A', 0)}, B {prec[CATS[1]]}/{called.get('B', 0)}). "
             )
    L.append(f"\nBlind agreement: **{agree}/{len(ds)} ({_pct(agree, len(ds))})**. "
             f"Non-blind label check (the judge sees the answer and the label): {nl}/{len(ds)} agree.")

    # ---------------- judge calibration
    L.append("\n## 5. Can the judge be trusted? Calibration\n")
    corr = _load_jsonl(out / "corruptions.jsonl")
    rubric_clean = [e["id"] for e in ds if rubric.get(e["id"])]
    det = defaultdict(lambda: [0, 0])
    paired = defaultdict(int)  # hit on the copy AND the predicate does not already fire on its clean original
    corr_rows = []
    for c in corr:
        r = rubric.get(c["id"])
        if not r:
            continue
        hit = bool(EXPECT[c["corruption"]](r))
        orig = rubric.get(c["id"].split("~")[0])
        clean_fires = bool(orig and EXPECT[c["corruption"]](orig))
        det[c["corruption"]][0] += hit
        det[c["corruption"]][1] += 1
        paired[c["corruption"]] += hit and not clean_fires
        corr_rows.append((c, hit, r))
    rows = [[f"`{k}`", CORRUPTIONS[k], f"{v[0]}/{v[1]}", f"{paired[k]}/{v[1]}"] for k, v in det.items()]
    tot = sum(v[0] for v in det.values()), sum(v[1] for v in det.values())
    ptot = sum(paired.values())
    metrics["corruption_detection"] = {k: v for k, v in det.items()}
    metrics["corruption_detection_paired"] = {"detected": ptot, "n": tot[1]}
    L.append("**Corruption test.** Known defects are injected into copies of shipped examples "
             "(src/rtq/judge.py `corrupt`); the judge scores them blind to the fact that they are corrupted. "
             "Detection = the targeted checklist item, flag or dimension fires. Paired detection also requires that it "
             "does not already fire on the clean original, so a hit can't be explained by a defect the example already had.\n")
    L.append(_table(["corruption", "what changes", "detected", "paired detection"], rows))
    _per = sorted({v[1] for v in det.values()}) if det and all(isinstance(v, (list, tuple)) for v in det.values()) else []
    _per_s = (f"{_per[0]}" if len(_per) == 1 else f"{_per[0]}-{_per[-1]}") if _per else "a few"
    L.append(f"\nOverall detection: **{tot[0]}/{tot[1]} ({_pct(*tot)})**; paired: **{ptot}/{tot[1]}**. With {_per_s} copies "
             f"per type, the per-type rates are indicative only.")
    missed = [c for c, hit, _ in corr_rows if not hit]
    if missed:
        L.append("Missed: " + ", ".join(f"`{c['id']}`" for c in missed) + ".")
    # false-positive control: the same predicates applied to the clean (uncorrupted) originals
    fp_rows = []
    only_cat = {"vague_clarification": "B", "double_question": "B", "false_certainty": "C", "manufactured_ambiguity": "A"}
    for kind in det:
        pool = [e for e in ds if rubric.get(e["id"]) and (kind not in only_cat or SHORT[e["category"]] == only_cat[kind])]
        fired = sum(bool(EXPECT[kind](rubric[e["id"]])) for e in pool)
        fp_rows.append([f"`{kind}`", f"{det[kind][0]}/{det[kind][1]}",
                        f"{fired}/{len(pool)}" + (f" ({only_cat[kind]} only)" if kind in only_cat else "")])
    metrics["false_positive_baseline"] = {r[0].strip("`"): r[2] for r in fp_rows}
    L.append(f"\n**False-positive control.** The same detection predicate applied to the clean originals (for a corruption "
             "that only applies to one category, that category's originals); a predicate that fires often on clean data "
             "would make detection meaningless. Where a predicate also fires on clean examples (right column), a detection is "
             "evidence the judge reacted, not proof it saw the specific defect; paired detection is the stricter number.\n")
    L.append(_table(["predicate", "fires on corrupted copies", "fires on clean originals"], fp_rows))

    pairs = [(rubric[i], stab[i]) for i in stab if rubric.get(i) and stab.get(i)]
    if pairs:
        exact = {d: sum(a[d]["score"] == b[d]["score"] for a, b in pairs) / len(pairs) for d in DIMS}
        within1 = {d: sum(abs(a[d]["score"] - b[d]["score"]) <= 1 for a, b in pairs) / len(pairs) for d in DIMS}
        flag_agree = sum(all(bool((a.get("flags") or {}).get(f)) == bool((b.get("flags") or {}).get(f)) for f in FLAGS)
                         for a, b in pairs)
        same_pass = sum(passes(a) == passes(b) for a, b in pairs)
        sev_same = sum((a.get("most_serious_issue") or {}).get("severity") == (b.get("most_serious_issue") or {}).get("severity")
                       for a, b in pairs)
        bl_pairs = [(blind[i], by["blind-stability"][i]) for i in by["blind-stability"] if blind.get(i) and by["blind-stability"].get(i)]
        bl_same = sum(a.get("category") == b.get("category") for a, b in bl_pairs)
        metrics["stability"] = {"n": len(pairs), "exact": exact, "within1": within1, "pass_agreement": same_pass / len(pairs),
                                "flag_agreement": flag_agree / len(pairs), "blind_rerun_agreement": bl_same / max(len(bl_pairs), 1),
                                "overall_kappa_w": _kappa([a["overall"] for a, _ in pairs], [b["overall"] for _, b in pairs], weighted=True)}
        pa_ = [int(passes(a)) for a, _ in pairs]
        pb_ = [int(passes(b)) for _, b in pairs]
        po = same_pass / len(pairs)
        pe = (sum(pa_) / len(pa_)) * (sum(pb_) / len(pb_)) + (1 - sum(pa_) / len(pa_)) * (1 - sum(pb_) / len(pb_))
        k_pass = round((po - pe) / (1 - pe), 2) if pe < 1 else None
        metrics["stability"]["pass_kappa"] = k_pass
        per_cat = Counter(i[4] for i in by["stability"])
        L.append(f"\n**Stability.** {len(pairs)} examples ({', '.join(f'{c} {per_cat[c]}' for c in 'ABC')}) were judged a second "
                 f"time by a different worker, blind classification included. Pass/fail agreed on {same_pass}/{len(pairs)}, but "
                 f"most examples pass, so chance agreement is already {pe:.0%}: Cohen's kappa on pass/fail is {k_pass}, and "
                 f"weighted kappa on the overall score is {metrics['stability']['overall_kappa_w']}. All five flags agreed on "
                 f"{flag_agree}/{len(pairs)}, severity of the most serious issue on {sev_same}/{len(pairs)}, and the blind "
                 f"A/B/C call on {bl_same}/{len(bl_pairs)}. Read single pass/fail calls near the threshold as noisy; "
                 f"scores within one point say little when most scores are 4 or 5.\n")
        L.append(_table(["dimension", "exact agreement", "within 1 point"],
                        [[d, f"{100 * exact[d]:.0f}%", f"{100 * within1[d]:.0f}%"] for d in DIMS]))

    # ---------------- silence audit
    claims = {c["claim_id"]: c for c in _load_jsonl(out / "silence_claims.jsonl")}
    verdicts = {}
    for k, v in by["silence"].items():
        for r in (v or {}).get("results", []):
            verdicts[r["claim_id"]] = r
    if claims:
        cnt = Counter(v.get("verdict") for v in verdicts.values())
        bad_ids = [cid for v in verdicts.values() for cid in v.get("clause_ids", []) if cid not in index]
        per_ex = defaultdict(list)
        for cid, v in verdicts.items():
            if v.get("verdict") == "addressed":
                per_ex[claims[cid]["example_id"]].append((cid, v))
        metrics["silence_audit"] = {"claims": len(claims), "verdicts": dict(cnt), "examples_with_false_silence": sorted(per_ex),
                                    "unknown_clause_ids_cited_by_auditor": bad_ids}
        L.append("\n## 6. Silence audit: are the \"Terms don't say\" claims true?\n")
        n11 = sum(1 for c in claims.values() if c.get("pattern") == "v1.1")
        L.append(f"{len(claims)} claims that the Terms are silent (every `ambiguity.unknown` item, plus response sentences "
                 f"in any category that a gap pattern finds; {n11} of them come from the v1.1 pattern added after review, "
                 f"in their own batch) were checked by the judge against the **full** Terms, not the retrieved window. "
                 f"Verdicts: addressed {cnt.get('addressed', 0)}, partly {cnt.get('partly', 0)}, silent {cnt.get('silent', 0)}"
                 f"{', unparsed ' + str(len(claims) - len(verdicts)) if len(claims) > len(verdicts) else ''}. "
                 f"{len(per_ex)} of {len(set(c['example_id'] for c in claims.values()))} examples that claim a gap contain at "
                 f"least one gap the auditor found addressed elsewhere in the document"
                 + (f" (auditor cited {len(bad_ids)} non-existent clause IDs, ignored)" if bad_ids else "") + ".\n")
        rp = cfg.root / "analysis" / "silence_review.json"
        review = {k: v for k, v in json.loads(rp.read_text()).items() if not k.startswith("_")} if rp.exists() else {}
        rows = []
        for eid, lst in sorted(per_ex.items()):
            for cid, v in lst:
                m = review.get(cid, {})
                rows.append([f"`{eid}`", cid, _clip(claims[cid]["claim"], 110), ", ".join(v.get("clause_ids", [])[:3]),
                             m.get("verdict", "not reviewed"), _clip(m.get("note"), 170)])
        if rows:
            L.append(_table(["example", "claim", "claimed gap", "auditor: addressed by", "clause-text check", "why"], rows))
        if review:
            mv = Counter(review[c]["verdict"] for c in review)
            ex_v = {}
            for c, m in review.items():
                rank = {"real": 2, "partial": 1, "auditor_error": 0}[m["verdict"]]
                ex_v[m["example"]] = max(ex_v.get(m["example"], -1), rank)
            ev = Counter({2: "real", 1: "partial", 0: "auditor_error"}[r] for r in ex_v.values())
            metrics["silence_audit"]["manual_review"] = {"claims": dict(mv), "examples": dict(ev),
                                                         "confirmed_examples": sorted(e for e, r in ex_v.items() if r == 2)}
            L.append(f"\nClause-text check of all {len(review)} 'addressed' verdicts (analysis/silence_review.json; done by the building agent, not a human): real {mv.get('real', 0)}, "
                     f"partial {mv.get('partial', 0)}, auditor error {mv.get('auditor_error', 0)}. By example: "
                     f"{ev.get('real', 0)} contain a confirmed false gap, {ev.get('partial', 0)} a partial one, and "
                     f"{ev.get('auditor_error', 0)} were flagged wrongly. "
                     + ("Both wrong flags are the auditor resolving the very ambiguity the example names (a 'may', an "
                        "ambiguous list item), " if cfg.get("v11") else
                        "The auditor over-flags most when the example already discusses the clause it cites, ")
                     + "so its 'addressed' verdict is a lead for review, not a label.\n")

    # ---------------- pre-registered predictions vs judge
    pred_p = cfg.root / "analysis" / "predictions.md"
    v1_dir = out / "v1"
    if pred_p.exists() and cfg.get("v11") and (v1_dir / "dataset.jsonl").exists():
        txt = pred_p.read_text()
        predicted = list(dict.fromkeys(re.findall(r"\| (rtq-[ABC]-\d{3}) \|", txt.split("Runners-up")[0])))
        v1_slot = {e["id"]: e["provenance"]["slot_id"] for e in _load_jsonl(v1_dir / "dataset.jsonl")}
        now = {e["provenance"]["slot_id"]: e for e in ds}
        rows = []
        for pid in predicted:
            e = now.get(v1_slot.get(pid))
            if e is None:
                rows.append([f"`{pid}`", v1_slot.get(pid, "?"), "not shipped", "-", "-"])
                continue
            regen = not e["provenance"]["pipeline_version"].startswith("1.0")
            rows.append([f"`{pid}`", v1_slot[pid], f"`{e['id']}`" + (" (regenerated)" if regen else " (kept)"),
                         "pass" if passes(rubric.get(e["id"])) else "fail", (blind.get(e["id"]) or {}).get("category", "?")])
        L.append("\n## 7. The reviewers' predicted defects: where they went\n")
        L.append("Before v1 was judged, two review agents committed the 10 defects they expected (analysis/predictions.md, "
                 "commit `e0ccc3b`); the v1 evaluation flagged 9 of them (out/v1/eval_summary.md, section 7). Every one sat in "
                 "a slot v1.1 regenerated. Their v1.1 versions, judged by the same Sonnet judge:\n")
        L.append(_table(["v1 defect", "slot", "v1.1 example", "v1.1 judge", "v1.1 blind call"], rows))
    elif pred_p.exists():
        txt = pred_p.read_text()
        table_part = txt.split("Runners-up")[0]
        predicted = list(dict.fromkeys(re.findall(r"\| (rtq-[ABC]-\d{3}) \|", table_part)))
        judge_failed = {e["id"] for e in ds if not passes(rubric.get(e["id"]))}
        severe = {e["id"] for e in ds if ((rubric.get(e["id"]) or {}).get("most_serious_issue") or {}).get("severity") in ("major", "critical")}
        sa = metrics.get("silence_audit", {})  # count only manually confirmed false gaps when the review exists
        silence_hit = set(sa["manual_review"]["confirmed_examples"] if "manual_review" in sa else sa.get("examples_with_false_silence", []))
        rows = []
        for pid in predicted:
            r = rubric.get(pid) or {}
            rows.append([f"`{pid}`", "yes" if pid in judge_failed else "no",
                         (r.get("most_serious_issue") or {}).get("severity", "?"),
                         r.get("missed_settling_clause") or "-", "yes" if pid in silence_hit else "no"])
        caught = sum(1 for pid in predicted if pid in judge_failed or pid in severe or pid in silence_hit)
        flagged_all = {e["id"] for e in ds} & (judge_failed | severe | silence_hit)
        base = len(predicted) * len(flagged_all) / max(len(ds), 1)
        metrics["predictions_caught"] = {"caught": caught, "predicted": len(predicted), "flagged_overall": len(flagged_all),
                                         "expected_by_chance": round(base, 1)}
        L.append("\n## 7. Did the judge find what the reviewers found?\n")
        L.append("Before the judge ran, two review agents read all 60 examples against the clause text and committed their "
                 "findings (analysis/predictions.md, commit `e0ccc3b`). This scores the automated evaluation against them.\n")
        L.append(_table(["predicted defect", "judge: fail", "judge: severity", "judge: missed clause", "silence audit: confirmed false gap"], rows))
        runners = list(dict.fromkeys(re.findall(r"(rtq-[ABC]-\d{3})", txt.split("Runners-up")[1].split("\n\n")[0]))) if "Runners-up" in txt else []
        r_caught = [pid for pid in runners if pid in judge_failed or pid in severe or pid in silence_hit]
        metrics["predictions_caught"]["runners_up"] = {"caught": len(r_caught), "listed": len(runners)}
        L.append(f"\nThe automated evaluation (rubric fail, major/critical severity, or a confirmed silence-audit gap) flagged **{caught}/{len(predicted)}** "
                 f"of the pre-registered defects. Base rate: the same signals flag {len(flagged_all)}/{len(ds)} examples overall, so "
                 f"flagging that many at random would catch about {base:.0f} of {len(predicted)}. Judge failures not predicted by the reviewers: "
                 + (", ".join(f"`{i}`" for i in sorted(judge_failed - set(predicted))) or "none") + "."
                 + (f" The reviewers' runners-up: {len(r_caught)}/{len(runners)} flagged"
                    + (f" ({', '.join(f'`{i}`' for i in r_caught)})" if r_caught else "") + "." if runners else ""))
    cd_p = cfg.root / "analysis" / "confirmed_defects.json"
    confirmed = {k: v for k, v in json.loads(cd_p.read_text()).items() if not k.startswith("_")} if cd_p.exists() else {}
    metrics["confirmed_defects"] = sorted(confirmed)
    if confirmed:
        missed_by_judge = [i for i in confirmed if passes(rubric.get(i))]
        if cfg.get("v11"):
            L.append(f"\n**Confirmed defects.** {len(confirmed)} defects are confirmed against the clause text "
                     f"(analysis/confirmed_defects.json, which also records the {len(json.loads(cd_p.read_text()).get('_reviewed_not_confirmed', {}))} "
                     f"flagged examples reviewed and not confirmed); the rubric judge passed {len(missed_by_judge)} of them. Only flagged "
                     "examples were reviewed, so the strictest bar is an upper bound.\n")
            L.append(_table(["example", "judge", "blind call", "defect", "first raised by"],
                             [[f"`{i}`", "pass" if passes(rubric.get(i)) else "fail", (blind.get(i) or {}).get("category", "?"),
                               _clip(confirmed[i]["defect"], 300), confirmed[i]["found_by"]] for i in sorted(confirmed)]))
        else:
            L.append(f"\n**Confirmed defects the rubric judge passed.** {len(confirmed)} defects are confirmed against the clause "
                     f"text (analysis/confirmed_defects.json); the rubric judge passed {len(missed_by_judge)} of them:\n")
            L.append(_table(["example", "blind call", "defect", "first raised by"],
                             [[f"`{i}`", (blind.get(i) or {}).get("category", "?"), _clip(confirmed[i]["defect"], 420), confirmed[i]["found_by"]]
                              for i in missed_by_judge]))
            L.append("\nThe two A answers were both caught by the blind pass, which is why the v1.1 gate in section 10 treats "
                     "any blind disagreement as a reason to review before shipping. The C answers are false or partial gaps, "
                     "which only the silence audit or a reader with the whole document finds.")

    # ---------------- surface leakage
    L.append("\n## 8. Dataset-level checks\n")
    rows = []
    for c in CATS:
        es = [e for e in ds if e["category"] == c]
        w = [len(e["gold"]["response"].split()) for e in es]
        conf = Counter(e["gold"]["confidence"] for e in es)
        esc = sum(e["gold"]["escalate_to_human"] for e in es)
        op = Counter(" ".join(re.findall(r"[a-z']+", e["gold"]["response"].lower())[:3]) for e in es).most_common(1)[0]
        rows.append([SHORT[c], f"{min(w)}-{max(w)}", ", ".join(f"{k} {v}" for k, v in sorted(conf.items())), f"{esc}/{len(es)}",
                     f"\"{op[0]}\" x{op[1]}"])
    L.append("**Can the label be read off surface features?** If response length, confidence or escalation alone separate "
             "the categories, a model trained on this data can learn the shortcut instead of the judgment.\n")
    L.append(_table(["cat", "response words", "confidence", "escalate", "most common opening"], rows))
    groups_p = cfg.root / "analysis" / "validator_v10_groups.json"
    if groups_p.exists() and not cfg.get("v11"):
        g = json.loads(groups_p.read_text())
        slot_to_id = {e["provenance"]["slot_id"]: e["id"] for e in ds}
        rows = []
        for name, slots_ in g.items():
            ids = [slot_to_id[x] for x in slots_ if x in slot_to_id and rubric.get(slot_to_id[x])]
            if ids:
                rows.append([GROUP_LABELS.get(name, name.replace("_", " ")), len(ids), f"{sum(passes(rubric[i]) for i in ids)}/{len(ids)}",
                             f"{mean(rubric[i]['overall'] for i in ids):.2f}"])
        L.append("\n**Did the validator recalibration let bad examples through?** Judge results by validator history "
                 "(analysis/validator_calibration.md):\n")
        L.append(_table(["group", "n", "judge pass", "mean overall"], rows))

    # ---------------- independence check across worker shards
    fulfil = {r["request_sha256"]: r for r in _load_jsonl(out / "llm_manifest_generate.jsonl")}  # committed, unlike runs/
    by_shard = defaultdict(list)
    for e in ds:
        f = fulfil.get(e["provenance"]["generator"]["request_key"])
        if f and f.get("worker") and rubric.get(e["id"]):
            by_shard[f["worker"]].append(rubric[e["id"]]["overall"])
    if len(by_shard) > 2:
        means = sorted((round(mean(v), 2), k, len(v)) for k, v in by_shard.items())
        metrics["overall_by_generation_shard"] = {k: m for m, k, _ in means}
        sd = (sum((m - mean(x[0] for x in means)) ** 2 for m, _, _ in means) / len(means)) ** 0.5
        APPX.append(f"\n**Worker independence.** Each generation worker (one shard of about 5 requests, sharing one agent's "
                 f"context) is a possible shared-context effect. Mean judge `overall` per worker ranges from {means[0][0]} "
                 f"({means[0][1]}, n={means[0][2]}) to {means[-1][0]} ({means[-1][1]}, n={means[-1][2]}) across "
                 f"{len(by_shard)} workers (sd of worker means {sd:.2f}). Repair and feedback turns ran in their own small shards, "
                 f"so a low worker mean can reflect the hardest slots as much as the worker.")
    audit = cfg.root / "analysis" / "human_audit.csv"
    if audit.exists():
        import csv

        rows = [r for r in csv.DictReader(audit.open()) if (r.get("human_pass") or "").strip()]
        if rows:
            agree = sum((r["human_pass"].strip().lower() in ("1", "y", "yes", "true")) == passes(rubric.get(r["id"]))
                        for r in rows)
            metrics["human_judge_agreement"] = agree / len(rows)
            L.append(f"\n**Human audit.** {len(rows)} examples labelled by hand (analysis/human_audit.csv): "
                     f"the judge's pass/fail matches the human call on {agree}/{len(rows)}.")

    # ---------------- worst
    L.append("\n## 9. Lowest-scoring examples\n")
    SEV = {"critical": 0, "major": 1, "minor": 2, "none": 3}
    ranked = sorted(ds, key=lambda e: (passes(rubric.get(e["id"])),
                                       SEV.get(((rubric.get(e["id"]) or {}).get("most_serious_issue") or {}).get("severity"), 4),
                                       composite(rubric.get(e["id"])), e["id"]))
    rows = []
    for e in ranked[:8]:
        r = rubric.get(e["id"]) or {}
        fl = [f for f in FLAGS if (r.get("flags") or {}).get(f)]
        ck = [k for k, v in (r.get("checklist") or {}).items() if v is False]
        sev = (r.get("most_serious_issue") or {})
        rows.append([f"`{e['id']}`", SHORT[e["category"]], sev.get("severity", "?"), composite(r), r.get("overall"),
                     ", ".join(fl + ck) or "-", _clip(sev.get("description") or r.get("one_line_verdict"), 170)])
    L.append(_table(["id", "cat", "severity", "composite", "overall", "flags / failed checks", "judge: most serious issue"], rows))
    metrics["worst_ids"] = [e["id"] for e in ranked[:8]]
    # ---------------- v1.1 checks (the worst-3 fixes, implemented and run on the frozen data)
    from . import audit_v11

    silence_flagged = set(metrics.get("silence_audit", {}).get("examples_with_false_silence", []))
    v11 = audit_v11.run(ds, index, blind, silence_flagged)
    metrics["v1_1_checks"] = v11
    if cfg.get("v11"):
        L.append("\n## 10. The v1 worst-3 checks, re-run on the v1.1 data\n")
        L.append(f"The four checks written from the v1 worst examples (src/rtq/audit_v11.py), run on all {len(ds)} shipped "
                 "examples. `branch_xref_consistency` and `generic_fact` are now generation-time validators, so zero hits is "
                 "by construction. `blind_disagrees` and `silence_unverified` read this evaluation's Sonnet judge, while "
                 "the generation-time gate ran on Opus: their hits are examples the gate passed that the independent judge "
                 "still disputes, which is what an independent check is for.\n")
    else:
        L.append("\n## 10. The fixes, implemented and run against the shipped data\n")
        L.append(f"Each check named in the worst-3 analysis exists as code (src/rtq/audit_v11.py) and was run on all {len(ds)} shipped "
                 "examples; two are deterministic, and two read judge outputs (the blind call, the silence audit). It is reported, not enforced, so the v1 dataset and its evaluation stay as generated. "
                 "The checks were written from the worst examples, so their hits on those are regression tests; what they say "
                 "about recall is where else they fire.\n")
    rows = []
    for name in ("branch_xref_consistency", "blind_disagrees", "generic_fact", "silence_unverified"):
        ids = sorted(i for i, h in v11.items() if name in h)
        jf = [i for i in ids if not passes(rubric.get(i))]
        cf = [i for i in ids if i in set(metrics.get("confirmed_defects", []))]
        rows.append([f"`{name}`", ", ".join(f"`{i}`" for i in ids) or "-", f"{len(jf)}/{len(ids)}", f"{len(cf)}/{len(ids)}"])
    L.append(_table(["v1.1 check", "fires on", "judge failed", "confirmed defect"], rows))

    wp = cfg.root / "analysis" / "worst3.md"
    if wp.exists():
        L.append("\n" + wp.read_text().strip())
    lp = cfg.root / "analysis" / "limitations.md"
    if lp.exists():
        L.append("\n" + lp.read_text().strip())

    if cfg.get("v11") and (out / "v1" / "dataset.jsonl").exists():
        v1d = out / "v1"
        ds1 = _load_jsonl(v1d / "dataset.jsonl")
        j1 = defaultdict(dict)
        for j in _load_jsonl(v1d / "judgments.jsonl"):
            j1[j["kind"]][j["example_id"]] = j["result"]
        c1 = {k for k in json.loads((v1d / "confirmed_defects.json").read_text()) if not k.startswith("_")} \
            if (v1d / "confirmed_defects.json").exists() else set()
        A1 = _cat_stats(ds1, j1["rubric"], j1["blind"], c1, set())
        A2 = _cat_stats(ds, rubric, blind, set(metrics.get("confirmed_defects", [])), set())
        metrics["v1_vs_v11"] = {"v1": A1, "v11": A2}

        def row(name, f):
            return [name] + [f"{f(A1[k])} -> {f(A2[k])}" for k in ("A", "B", "C", "all")]
        T = [row("judge pass", lambda x: f"{x['judge_pass']}/{x['n']}"),
             row("blind call agrees with the label", lambda x: f"{x['blind_agree']}/{x['n']}"),
             row("strictest bar (both, and no confirmed defect)", lambda x: f"{x['strict']}/{x['n']}"),
             row("mean judge overall (1-5)", lambda x: f"{x['mean_overall']}"),
             row("response words (min-max)", lambda x: f"{x['words'][0]}-{x['words'][1]}"),
             row("escalated to a human", lambda x: f"{x['escalate']}/{x['n']}"),
             row("opens with \"The Terms don't\"", lambda x: f"{x['terms_dont_opening']}")]
        kept_n = sum(1 for e in ds if e["provenance"]["pipeline_version"].startswith("1.0"))
        keep_slots = sum(1 for p in _load_jsonl(out / "plan.jsonl") if p.get("v11") == "keep")
        BA = ["\n## What v1.1 changed, and did it work?\n",
              f"The {keep_slots} v1 A and C examples that passed every check (judge pass, blind agreement, no confirmed defect) were "
              f"planned as keeps. Every B example was regenerated, the clean ones too, because v1.1 B examples carry a follow-up "
              f"turn; so were the A and C examples that failed a check (analysis/v11_redo.json lists each slot and why). "
              f"Every candidate, kept or new, then had to pass the gate described in section 2: {kept_n} kept examples passed and "
              f"ship byte for byte, and {keep_slots - kept_n} failed and were regenerated like any other slot. Both versions are "
              "judged by the same Sonnet 5.5 judge with the same rubric.\n",
              _table(["", "A", "B", "C", "all"], T),
              _silence_line(v1d, metrics),
              "\nThe whole-dataset numbers include a selection effect: kept examples were chosen because the v1 judge passed "
              "them. The fair comparison is slot by slot on what was regenerated:\n"]
        v1_by_slot = {e["provenance"]["slot_id"]: e for e in ds1}
        rows, better, worse = [], 0, 0
        for e in ds:
            if e["provenance"]["pipeline_version"].startswith("1.0"):
                continue
            old = v1_by_slot.get(e["provenance"]["slot_id"])
            p0 = passes(j1["rubric"].get(old["id"])) if old else None
            p1 = passes(rubric.get(e["id"]))
            better += bool(p1 and p0 is False)
            worse += bool(p0 and not p1)
            rows.append([e["provenance"]["slot_id"], f"`{old['id']}`" if old else "(new slot)",
                         ("pass" if p0 else "fail") + f", blind {(j1['blind'].get(old['id']) or {}).get('category', '?')}" if old else "-",
                         f"`{e['id']}`", ("pass" if p1 else "fail") + f", blind {(blind.get(e['id']) or {}).get('category', '?')}"])
        regen_pass = sum(1 for r in rows if r[4].startswith("pass"))
        old_pass = sum(1 for r in rows if r[2].startswith("pass"))
        metrics["regenerated"] = {"n": len(rows), "v1_pass": old_pass, "v11_pass": regen_pass, "fixed": better, "broke": worse}
        BA.append(f"Regenerated slots: {len(rows)}. Judge pass went from {old_pass} (their v1 versions) to {regen_pass}; "
                  f"{better} failing slots now pass, and {worse} slots that passed in v1 now fail.\n")
        # all regenerated slots, including those that shipped nothing in v1.1 (counted as a fail)
        conf2 = set(metrics.get("confirmed_defects", []))
        ds_new_by_slot = {e["provenance"]["slot_id"]: e for e in ds if not e["provenance"]["pipeline_version"].startswith("1.0")}
        kept_slots = {e["provenance"]["slot_id"] for e in ds if e["provenance"]["pipeline_version"].startswith("1.0")}

        def strict1(x):
            return passes(j1["rubric"].get(x["id"])) and (j1["blind"].get(x["id"]) or {}).get("category") == x["id"][4] and x["id"] not in c1

        def strict2(x):
            return passes(rubric.get(x["id"])) and (blind.get(x["id"]) or {}).get("category") == x["id"][4] and x["id"] not in conf2
        allslots = [sl for sl in v1_by_slot if sl not in kept_slots]
        nothing = sorted(sl for sl in allslots if sl not in ds_new_by_slot)
        aj0 = sum(passes(j1["rubric"].get(v1_by_slot[sl]["id"])) for sl in allslots)
        aj1 = sum(passes(rubric.get(ds_new_by_slot[sl]["id"])) for sl in allslots if sl in ds_new_by_slot)
        as0 = sum(strict1(v1_by_slot[sl]) for sl in allslots)
        as1 = sum(strict2(ds_new_by_slot[sl]) for sl in allslots if sl in ds_new_by_slot)
        metrics["regenerated_all_slots"] = {"n": len(allslots), "shipped_nothing": nothing, "judge_pass": [aj0, aj1], "strict": [as0, as1]}
        BA.append(f"\nThe rows above leave out the {len(nothing)} regenerated slots that shipped nothing in v1.1 ({', '.join(nothing)}). "
                  f"Counted over all {len(allslots)} regenerated slots that had a v1 example, with a slot that shipped nothing "
                  f"counted as a fail, judge pass goes from {aj0} to {aj1} and the strictest bar from {as0} to {as1}. The judge-pass "
                  "gain is small; the gain is in the strictest bar, blind agreement and false silence.\n")
        BA.append(_table(["slot", "v1 example", "v1 judge", "v1.1 example", "v1.1 judge"], rows))
        L[ba_at] = "\n".join(BA)
        # which v1.1 verdicts are fresh, and which are v1's replayed from the cache (same example, same request)
        k1 = {(j["kind"], j["request_key"]) for j in _load_jsonl(v1d / "judgments.jsonl")}
        replayed = sorted({j["example_id"] for j in _load_jsonl(out / "judgments.jsonl")
                           if j["kind"] == "rubric" and (j["kind"], j["request_key"]) in k1 and "~" not in j["example_id"]})
        fresh = [e for e in ds if e["id"] not in set(replayed)]
        metrics["fresh_verdicts"] = {"replayed_from_v1": replayed,
                                     "fresh": {c: [sum(passes(rubric.get(e["id"])) for e in fresh if e["category"] == c),
                                                   sum(1 for e in fresh if e["category"] == c)] for c in CATS}}

    # ---------------- headline
    fp = sum(1 for e in ds if any((rubric.get(e["id"]) or {}).get("flags", {}).get(f) for f in FLAGS))
    n_slots = len(trail)
    first = sum(1 for t in trail.values() if t["trail"] and not t["trail"][0]["failed"])
    det_n = sum(v[1] for v in metrics.get("corruption_detection", {}).values())
    det_k = sum(v[0] for v in metrics.get("corruption_detection", {}).values())
    cat_counts = ", ".join(f"{SHORT[c]} {sum(1 for e in ds if e['category'] == c)}" for c in CATS)
    per = []
    both_n = strict_n = 0
    for c in CATS:
        es = [e for e in ds if e["category"] == c]
        jp = [e for e in es if passes(rubric.get(e["id"]))]
        ba = [e for e in es if (blind.get(e["id"]) or {}).get("category") == SHORT[c]]
        both = [e for e in jp if e in ba]
        both_n += len(both)
        clean_ = [e for e in both if e["id"] not in set(metrics.get("confirmed_defects", []))]
        strict_n += len(clean_)
        per.append([SHORT[c], len(es), f"{len(jp)}/{len(es)}", f"{len(ba)}/{len(es)}", f"{len(both)}/{len(es)}", f"{len(clean_)}/{len(es)}"])
    metrics["judge_pass_and_blind_agree"] = both_n
    # which gate round shipped each example, against its final quality
    if cfg.get("v11") and gate_tail_at is not None:
        slot_of = {e["id"]: e["provenance"]["slot_id"] for e in ds}
        shipped_in = {}
        for g in gate:
            if g["pass"] and slot_of.get(g["example_id"]) == g.get("slot_id"):
                shipped_in[g["example_id"]] = (g["round"], g.get("candidate", "new"))
        conf_now = set(metrics.get("confirmed_defects", []))

        def clean_(e):
            return passes(rubric.get(e["id"])) and (blind.get(e["id"]) or {}).get("category") == SHORT[e["category"]] and e["id"] not in conf_now
        groups = [("kept v1, passed round 0", lambda r: r == ("r0", "kept v1")),
                  ("new, passed round 0", lambda r: r == ("r0", "new")),
                  ("new, passed after the feedback turn", lambda r: r and r[0] == "r1"),
                  ("new, from a backup anchor or reserve", lambda r: r and r[0] in ("reanchor", "reserve")),
                  ("brief seed shipped over a gate failure", lambda r: r is None)]
        grow, gm = [], {}
        for name, f in groups:
            es = [e for e in ds if f(shipped_in.get(e["id"]))]
            k = sum(clean_(e) for e in es)
            gm[name] = [k, len(es)]
            grow.append([name, len(es), f"{k}/{len(es)}"])
        metrics["clean_by_gate_round"] = gm
        L[gate_tail_at] = ("\n**Second chances ship weaker examples.** Final quality (judge pass, blind agreement, no confirmed defect) "
                           "by how each example got through the gate:\n\n"
                           + _table(["shipped as", "examples", "clean"], grow)
                           + "\n\nThe kept row carries v1 verdicts that were selected to pass, so compare the new rows with each other. "
                           "The feedback turn shows the generator why it failed, so it can fix the label without fixing the "
                           "answer. v2 should reject on the first gate failure and draw a fresh anchor instead.")
    # per-record quality, so a consumer can filter before training (the dataset itself stays as generated)
    conf_all = set(metrics.get("confirmed_defects", []))
    replayed_ = set((metrics.get("fresh_verdicts") or {}).get("replayed_from_v1", []))
    with (out / "quality.jsonl").open("w") as fq:
        for e in ds:
            r = rubric.get(e["id"]) or {}
            jp, bc = passes(r), (blind.get(e["id"]) or {}).get("category")
            fq.write(json.dumps({
                "id": e["id"], "category": SHORT[e["category"]], "judge_pass": jp, "judge_overall": r.get("overall"),
                "flags": sorted(f for f in FLAGS if (r.get("flags") or {}).get(f)),
                "blind_call": bc, "blind_agrees": bc == SHORT[e["category"]], "confirmed_defect": e["id"] in conf_all,
                "verdicts": "v1, replayed" if e["id"] in replayed_ else "fresh",
                "tier": "clean" if jp and bc == SHORT[e["category"]] and e["id"] not in conf_all else "flagged"},
                ensure_ascii=False) + "\n")
    metrics["strict_bar"] = strict_n
    kinds = metrics.get("corruption_detection", {})
    lo = min((v[1] for v in kinds.values()), default=0)
    hi = max((v[1] for v in kinds.values()), default=0)
    P = {r[0]: r for r in per}
    pc = metrics.get("predictions_caught", {})
    st = metrics.get("stability", {})
    conf = set(metrics.get("confirmed_defects", []))
    cpass = {c: [e["id"] for e in ds if e["category"] == c and e["id"] in conf and passes(rubric.get(e["id"]))] for c in CATS}
    S = {r[0]: r for r in per}
    rg = metrics.get("regenerated")
    gt = metrics.get("gate", {})
    v = [f"The judge passes {sum(passes(rubric.get(e['id'])) for e in ds)}/{len(ds)} examples (A {P['A'][2]}, B {P['B'][2]}, "
         f"C {P['C'][2]}), and the blind call agrees with the label on A {P['A'][3]}, B {P['B'][3]}, C {P['C'][3]}. "
         f"By the strictest bar (judge pass, blind agreement, and no defect confirmed on clause-text review), "
         f"{strict_n}/{len(ds)} are clean: A {S['A'][5]}, B {S['B'][5]}, C {S['C'][5]}."]
    fv = metrics.get("fresh_verdicts")
    if fv:
        fr = fv["fresh"]
        v.append(f"Read those with one caveat: the {len(fv['replayed_from_v1'])} kept v1 examples carry their v1 verdicts (same "
                 f"example, same request, served from the cache), and they were kept because those verdicts passed. Judged fresh, "
                 f"the {sum(x[1] for x in fr.values())} new examples pass at "
                 + ", ".join(f"{SHORT[c]} {fr[c][0]}/{fr[c][1]}" for c in CATS) + ".")
    ra = metrics.get("regenerated_all_slots")
    if ra:
        v.append(f"Across all {ra['n']} regenerated slots that had a v1 example (a slot that shipped nothing counts as a fail), "
                 f"judge pass went from {ra['judge_pass'][0]} to {ra['judge_pass'][1]} and the strictest bar from "
                 f"{ra['strict'][0]} to {ra['strict'][1]} (section \"What v1.1 changed\").")
    if gt and gt.get("rounds"):
        r0 = next(iter(gt["rounds"].values()))
        v.append(f"The blind call is the same request the gate made on Opus, run on Sonnet, so its post-gate agreement is "
                 f"partly selection: before the gate, {r0['checked'] - r0['passed']} of {r0['checked']} candidates failed the gate. "
                 "The rubric pass is the independent number.")
    if gt:
        v.append(f"Every shipped example passed the generation-time gate or, for the brief's own questions, ships with the "
                 f"gate's objection recorded ({len(gt.get('shipped_flagged', []))}); {gt.get('rejected', 0)} candidates were rejected.")
    v.append(f"The judge's numbers are as trustworthy as its calibration: it caught {det_k}/{det_n} injected defects "
             f"({metrics['corruption_detection_paired']['detected']}/{det_n} counting only copies whose clean original didn't "
             f"already trip the check; {lo if lo == hi else f'{lo}-{hi}'} copies per type) and gave the same pass/fail on "
             f"{round(st.get('pass_agreement', 0) * st.get('n', 0))}/{st.get('n', 0)} re-judged examples.")
    if pc.get("expected_by_chance") is not None:
        v.append(f"It flagged {pc['caught']}/{pc['predicted']} defects two reviewers committed before it ran (about "
                 f"{pc['expected_by_chance']:.0f} expected by chance).")
    v.append("Every signal here, the clause-text reviews in analysis/ included, comes from a Claude model; there are no human labels yet.")
    L[headline_at] = ("\n**Verdict.** " + " ".join(v) + "\n\n"
                      + _table(["cat", "n", "judge pass", "blind call agrees", "both", "both, and no confirmed defect"],
                               per + [["all", len(ds), f"{sum(passes(rubric.get(e['id'])) for e in ds)}/{len(ds)}",
                                       f"{sum((blind.get(e['id']) or {}).get('category') == SHORT[e['category']] for e in ds)}/{len(ds)}",
                                       f"{both_n}/{len(ds)}", f"{strict_n}/{len(ds)}"]])
                      + f"\n\nAlso: {_pct(first, n_slots)} of {n_slots} slots passed the deterministic validators on the first "
                      f"attempt; {fp} examples carry a hard judge flag."
                      + "\n\n**How an example is scored** (anchors and checklist in section 3). The rubric judge scores five "
                      "dimensions from 1 to 5, writing its reasoning before each score: grounding (every statement supported by "
                      "the clause text), citation precision (exact clauses, quotes that support the claim), behaviour fit (A "
                      "answers first; B asks one fact-naming question and gives cited branches; C names the gap, the knowns and "
                      "who resolves it), question realism, and calibration (confidence, risk and escalation fit the case). It "
                      "also answers a yes/no checklist per category, raises five hard flags (hallucination, wrong citation, vague "
                      "clarification, overclaim, manufactured ambiguity) and names any clause the answer should have used. "
                      "**Pass** = every dimension >= 4, no flag, no failed checklist item.")

    if APPX:
        L.append("\n## Appendix: run hygiene\n")
        L.extend(APPX)
    (out / "eval_metrics.json").write_text(json.dumps(metrics, indent=2))
    path = out / "eval_details.md"
    path.write_text("\n".join(L) + "\n")
    return path
