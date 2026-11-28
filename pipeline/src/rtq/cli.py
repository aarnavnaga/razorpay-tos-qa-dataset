"""Command line entry point: python -m rtq <stage> [options]."""
from __future__ import annotations

import argparse
import json
import secrets
from pathlib import Path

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


def _index(cfg: Config):
    from .parse import load_index

    p = cfg.path("clause_index")
    if not p.exists():
        raise SystemExit("clause index missing: run `python -m rtq ingest` first")
    return load_index(p)


def cmd_plan(cfg: Config, args):
    from .plan import build_plan, write_plan

    slots = build_plan(cfg, _index(cfg))
    write_plan(slots, cfg.path("out_dir") / "plan.jsonl")
    print(f"[plan] {len(slots)} slots from seed {cfg.seed} -> out/plan.jsonl")
    return slots


def cmd_generate(cfg: Config, args):
    from . import generate
    from .llm import LLM

    slots = cmd_plan(cfg, args)
    summary = generate.run(cfg, LLM(), slots, _index(cfg))
    print(f"[generate] {json.dumps(summary)}")


def cmd_judge(cfg: Config, args):
    from . import judge
    from .llm import LLM

    ds = cfg.eval_dataset
    if not ds.exists():
        raise SystemExit(f"no dataset at {ds}")
    examples = [json.loads(line) for line in ds.read_text().splitlines() if line.strip()]
    summary = judge.run(cfg, LLM(), examples, _index(cfg))
    print(f"[judge] {json.dumps(summary)}")


def cmd_report(cfg: Config, args):
    from . import report, summary

    report.build(cfg)
    path = summary.build(cfg)
    print(f"[report] wrote {path.relative_to(cfg.root)}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="rtq", description="Razorpay ToS Q&A dataset pipeline")
    p.add_argument("--config", default=None, help="path to pipeline.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("snapshot", help="capture razorpay.com/terms with headless Chromium").set_defaults(fn=cmd_snapshot)
    s = sub.add_parser("ingest", help="parse the snapshot into the clause index and check it against the lock")
    s.add_argument("--update-lock", action="store_true", help="accept the current page as the new pin")
    s.add_argument("--allow-drift", action="store_true", help="continue when the Terms wording differs from the lock")
    s.set_defaults(fn=cmd_ingest)
    for name, fn, help_ in [("plan", cmd_plan, "write the plan for a run"),
                            ("generate", cmd_generate, "plan, write, check and re-check a new dataset (calls the API)")]:
        s = sub.add_parser(name, help=help_)
        s.add_argument("--seed", type=int, default=None, help="the run's seed (default: a new random one)")
        s.set_defaults(fn=fn)
    for name, fn, help_ in [("judge", cmd_judge, "judge every example in a JSONL (calls the API)"),
                            ("report", cmd_report, "turn the judgments into out/eval_summary.md")]:
        s = sub.add_parser(name, help=help_)
        s.add_argument("--dataset", default=None, help="the JSONL to grade (default: the one generate last wrote)")
        s.set_defaults(fn=fn)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    cfg = Config.load(args.config)
    if args.cmd in ("plan", "generate"):
        cfg.use_seed(args.seed if args.seed is not None else secrets.randbelow(2**31))
    if getattr(args, "dataset", None):
        cfg.raw["eval_dataset"] = str(Path(args.dataset).resolve())
    args.fn(cfg, args)
    return 0
