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

    build_index(cfg, update_lock=args.update_lock)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="rtq", description="Razorpay ToS Q&A dataset pipeline")
    p.add_argument("--config", default=None, help="path to pipeline.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("snapshot", help="capture razorpay.com/terms with headless Chromium").set_defaults(fn=cmd_snapshot)
    s = sub.add_parser("ingest", help="parse snapshot into the clause index and check the lock")
    s.add_argument("--update-lock", action="store_true", help="accept current wording as the new pin")
    s.set_defaults(fn=cmd_ingest)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    cfg = Config.load(args.config)
    rc = args.fn(cfg, args)
    return int(rc or 0)
