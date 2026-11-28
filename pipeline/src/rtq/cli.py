"""Command line entry point: python -m rtq <stage> [options]."""
from __future__ import annotations

import argparse
import json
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
    from .plan import build_plan, build_plan_v11, write_plan

    slots = build_plan_v11(cfg, _index(cfg)) if cfg.get("v11") else build_plan(cfg, _index(cfg))
    write_plan(slots, cfg.path("out_dir") / "plan.jsonl")
    print(f"[plan] {len(slots)} slots -> out/plan.jsonl")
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
              "Fulfil them (scripts/BATCH_WORKER.md), then re-run this command.")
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
        print("[judge] requests queued; fulfil them (scripts/BATCH_WORKER.md), then re-run.")
        return 3


def cmd_report(cfg: Config, args):
    from . import report

    from . import summary

    path = report.build(cfg, _index(cfg))
    print(f"[report] wrote {path.relative_to(cfg.root)}")
    path = summary.build(cfg)
    print(f"[report] wrote {path.relative_to(cfg.root)}")


def cmd_export(cfg: Config, args):
    from . import export

    path = export.export(cfg, _index(cfg), args.format, args.split)
    print(f"[export] wrote {path.relative_to(cfg.root)}")


def cmd_batch_status(cfg: Config, args):
    import json as _j

    bd = cfg.root / cfg["paths"]["batch_dir"]
    reqs = sorted((bd / "requests").glob("*.json")) if (bd / "requests").exists() else []
    done = {p.stem for p in (bd / "responses").glob("*.json")} | {p.stem for p in (bd / "responses").glob("*.txt")} \
        if (bd / "responses").exists() else set()
    from .llm import Cache

    cache = Cache(cfg.root / cfg["paths"]["cache_dir"])
    open_ = [p for p in reqs if p.stem not in done and cache.get(p.stem) is None]
    print(f"[batch] {len(reqs)} request files, {len(open_)} unfulfilled")
    if args.shards and open_:
        man = bd / "manifests"
        man.mkdir(exist_ok=True)
        for old in man.glob("*.txt"):
            old.unlink()
        for i in range(args.shards):
            part = open_[i::args.shards]
            if part:
                (man / f"shard_{i:02d}.txt").write_text("\n".join(str(p) for p in part) + "\n")
        print(f"[batch] wrote {min(args.shards, len(open_))} manifest(s) to {man}")
    for p in open_[: args.show]:
        print("  ", _j.loads(p.read_text())["purpose"], p.stem[:12])


def cmd_batch_record(cfg: Config, args):
    """Attribute raw worker responses (<key>.txt) in one manifest to the model/worker that wrote them."""
    import json as _j
    from datetime import datetime, timezone

    bd = cfg.root / cfg["paths"]["batch_dir"]
    keys = [Path(x).stem for x in (bd / "manifests" / f"{args.shard}.txt").read_text().split()]
    out = bd / "responses" / f"_fulfilment_{args.worker}.jsonl"
    n = 0
    with out.open("a") as f:
        for k in keys:
            tp = bd / "responses" / f"{k}.txt"
            if tp.exists():
                ts = datetime.fromtimestamp(tp.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                f.write(_j.dumps({"key": k, "fulfilled_by": args.model, "worker": args.worker, "fulfilled_at": ts}) + "\n")
                n += 1
    print(f"[batch] recorded {n}/{len(keys)} responses from {args.worker} ({args.model})")


def cmd_batch_shard(cfg: Config, args):
    from .batchops import make_shards

    names = make_shards(cfg.root / cfg["paths"]["batch_dir"], Path(args.out_root), args.prefix, args.size, args.per_cat)
    print(f"[batch] {len(names)} shard(s): {' '.join(names)}")


def cmd_batch_collect(cfg: Config, args):
    from .batchops import collect

    n, tot = collect(cfg.root / cfg["paths"]["batch_dir"], args.shard, args.worker, args.model)
    print(f"[batch] {args.shard}: collected {n}/{tot} responses from {args.worker} ({args.model})")


def cmd_batch_export(cfg: Config, args):
    """Write unfulfilled requests as Anthropic Message Batches JSONL (submit unchanged with the Batches API)."""
    import json as _j

    bd = cfg.root / cfg["paths"]["batch_dir"]
    out = bd / "message_batches.jsonl"
    n = 0
    with out.open("w") as f:
        for p in sorted((bd / "requests").glob("*.json")):
            if (bd / "responses" / p.name).exists():
                continue
            f.write(_j.dumps(_j.loads(p.read_text())["anthropic_batch_request"], ensure_ascii=False) + "\n")
            n += 1
    print(f"[batch] {n} requests -> {out}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="rtq", description="Razorpay ToS Q&A dataset pipeline")
    p.add_argument("--config", default=None, help="path to pipeline.yaml")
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
    s = sub.add_parser("export", help="training exports: sft (messages as shipped) or rag (clause window in the system turn)")
    s.add_argument("--format", choices=["sft", "rag"], default="rag")
    s.add_argument("--split", choices=["all", "clean"], default="all", help="clean: only examples out/quality.jsonl marks clean")
    s.set_defaults(fn=cmd_export)
    s = sub.add_parser("batch-record", help="attribute a worker's raw responses to the model that wrote them")
    s.add_argument("--shard", required=True)
    s.add_argument("--worker", required=True)
    s.add_argument("--model", required=True)
    s.set_defaults(fn=cmd_batch_record)
    s = sub.add_parser("batch-shard", help="split unfulfilled requests into isolated, opaque worker folders")
    s.add_argument("--prefix", required=True, help="'generate' or 'judge' (selects requests by purpose)")
    s.add_argument("--size", type=int, default=5)
    s.add_argument("--per-cat", type=int, default=2)
    s.add_argument("--out-root", default="/home/claude/shards")
    s.set_defaults(fn=cmd_batch_shard)
    s = sub.add_parser("batch-collect", help="copy a worker's responses back and attribute them")
    s.add_argument("--shard", required=True)
    s.add_argument("--worker", required=True)
    s.add_argument("--model", required=True)
    s.set_defaults(fn=cmd_batch_collect)
    sub.add_parser("batch-export", help="unfulfilled requests as Message Batches JSONL").set_defaults(fn=cmd_batch_export)
    s = sub.add_parser("batch-status", help="list unfulfilled batch requests; --shards N writes worker manifests")
    s.add_argument("--shards", type=int, default=0)
    s.add_argument("--show", type=int, default=0)
    s.set_defaults(fn=cmd_batch_status)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    cfg = Config.load(args.config)
    if getattr(args, "backend", "unset") is None:
        from .llm import default_backend_name

        args.backend = default_backend_name()
    rc = args.fn(cfg, args)
    if isinstance(rc, list):
        rc = 0
    return int(rc or 0)
