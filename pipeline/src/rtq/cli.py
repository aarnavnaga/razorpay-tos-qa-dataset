"""Command line entry point: python -m rtq <stage> [options]."""
from __future__ import annotations

import argparse
import json

from .config import Config


def cmd_snapshot(cfg: Config, args):
    from .snapshot import capture

    meta = capture(cfg.path("snapshot_html"))
    meta_p = cfg.path("snapshot_html").with_name("capture_meta.json")
    meta_p.write_text(json.dumps(meta, indent=2) + "\n")
    print(f"[snapshot] captured {meta['url']} at {meta['fetched_at_utc']} sha256={meta['annotated_html_sha256'][:16]}")


def cmd_ingest(cfg: Config, args):
    from .ingest import build_index

    build_index(cfg, update_lock=args.update_lock, allow_drift=args.allow_drift)


def _llm(cfg: Config, backend: str):
    from .llm import LLM, Cache, make_backend

    return LLM(Cache(cfg.root / cfg["paths"]["cache_dir"]), make_backend(backend, cfg.root / cfg["paths"]["batch_dir"]))


def _index(cfg: Config):
    from .parse import load_index

    p = cfg.path("clause_index")
    if not p.exists():
        raise SystemExit("clause index missing: run `python -m rtq ingest` first")
    return load_index(p)


def _write_pending(cfg: Config, llm):
    p = cfg.root / cfg["paths"]["batch_dir"] / "pending.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(sorted(set(llm.pending_keys))))


def cmd_plan(cfg: Config, args):
    from .plan import build_plan, build_plan_fresh, build_plan_v11, write_plan

    if cfg.fresh:
        slots = build_plan_fresh(cfg, _index(cfg))
    else:
        slots = build_plan_v11(cfg, _index(cfg)) if cfg.get("v11") else build_plan(cfg, _index(cfg))
    write_plan(slots, cfg.path("out_dir") / "plan.jsonl")
    # the judge and the report read this, so they use the same seed as the run they evaluate
    (cfg.path("out_dir") / "run.json").write_text(json.dumps({"seed": cfg.seed, "fresh": cfg.fresh}) + "\n")
    print(f"[plan] {len(slots)} slots -> out/plan.jsonl" + (f" (fresh run, seed {cfg.seed})" if cfg.fresh else ""))
    return slots


def cmd_generate(cfg: Config, args):
    from . import generate

    slots = cmd_plan(cfg, args)
    llm = _llm(cfg, args.backend)
    summary = (generate.run_v11 if cfg.get("v11") else generate.run)(cfg, llm, slots, _index(cfg))
    _write_pending(cfg, llm)
    print(f"[generate] {json.dumps(summary)}")
    if summary["status"] == "pending":
        print(f"[generate] {summary['llm']['pending']} request(s) queued in {cfg['paths']['batch_dir']}/requests. "
              "Write each response to runs/batch/responses/<key>.json, then re-run this command.")
        return 3


def cmd_judge(cfg: Config, args):
    from . import judge

    ds = cfg.path("out_dir") / "dataset.jsonl"
    examples = [json.loads(line) for line in ds.read_text().splitlines()]
    llm = _llm(cfg, args.backend)
    summary = judge.run(cfg, llm, examples, _index(cfg))
    _write_pending(cfg, llm)
    print(f"[judge] {json.dumps(summary)}")
    if summary["status"] == "pending":
        print("[judge] requests queued; write each response to runs/batch/responses/<key>.json, then re-run.")
        return 3


def cmd_report(cfg: Config, args):
    from . import report

    from . import summary

    path = report.build(cfg, _index(cfg))
    print(f"[report] wrote {path.relative_to(cfg.root)}")
    path = summary.build(cfg)
    print(f"[report] wrote {path.relative_to(cfg.root)}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="rtq", description="Razorpay ToS Q&A dataset pipeline")
    p.add_argument("--config", default=None, help="path to pipeline.yaml")
    p.add_argument("--seed", type=int, default=None,
                   help="fresh run: plan and write a new dataset from this seed (needs a live backend)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("snapshot", help="capture razorpay.com/terms with headless Chromium").set_defaults(fn=cmd_snapshot)
    s = sub.add_parser("ingest", help="parse snapshot into the clause index and check the lock")
    s.add_argument("--update-lock", action="store_true", help="accept the current snapshot and parser output as the new pin")
    s.add_argument("--allow-drift", action="store_true", help="continue when the Terms wording differs from the lock")
    s.set_defaults(fn=cmd_ingest)
    sub.add_parser("plan", help="write the seeded slot plan").set_defaults(fn=cmd_plan)
    for name, fn, help_ in [("generate", cmd_generate, "generate + validate + repair the dataset"),
                            ("judge", cmd_judge, "LLM-as-judge evaluation + judge calibration")]:
        s = sub.add_parser(name, help=help_)
        s.add_argument("--backend", default=None, choices=["anthropic", "openai", "batch", "replay"])
        s.set_defaults(fn=fn)
    sub.add_parser("report", help="write out/eval_summary.md and out/eval_details.md from dataset + judgments").set_defaults(fn=cmd_report)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    cfg = Config.load(args.config)
    run = cfg.path("out_dir") / "run.json"
    if args.seed is not None:
        cfg.use_seed(args.seed)
    elif args.cmd in ("judge", "report") and run.exists() and json.loads(run.read_text()).get("fresh"):
        cfg.use_seed(json.loads(run.read_text())["seed"])  # evaluate the run that generate last wrote
    if getattr(args, "backend", "unset") is None:
        from .llm import default_backend_name

        args.backend = default_backend_name()
    rc = args.fn(cfg, args)
    if isinstance(rc, list):
        rc = 0
    return int(rc or 0)
