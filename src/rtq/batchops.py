"""Sharding unfulfilled batch requests into isolated worker folders, and collecting the results.

A worker folder holds only opaque files ``req_NN.json`` = {"system", "messages"}: no cache key, purpose,
slot id, example id or label, so a worker can't tell an original from its corrupted copy, a stability
re-run from a first pass, or which category the pipeline expects. The orchestrator keeps the mapping
(runs/batch/shard_maps/<shard>.json) and copies ``resp_NN.txt`` back to responses/<key>.txt.

Sharding constraints:
- generation: at most ``per_cat`` requests of one category and no two requests on the same topic per shard
- judging: all requests about one example (blind, rubric, stability re-run, corrupted copies) go to
  different shards, so no worker sees two views of the same example
"""
from __future__ import annotations

import json
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def _base_example(meta: dict) -> str | None:
    eid = meta.get("example_id")
    return eid.split("~")[0] if eid else None


def make_shards(batch_dir: Path, out_root: Path, prefix: str, size: int, per_cat: int = 2) -> list[str]:
    reqs = []
    pend_p = batch_dir / "pending.json"
    wanted = set(json.loads(pend_p.read_text())) if pend_p.exists() else None  # only what the latest run needs
    done = {p.stem for p in (batch_dir / "responses").glob("*.txt")} | {p.stem for p in (batch_dir / "responses").glob("*.json")}
    for p in sorted((batch_dir / "requests").glob("*.json")):
        r = json.loads(p.read_text())
        if r["key"] not in done and r["purpose"].startswith(prefix.split("-")[0]) and (wanted is None or r["key"] in wanted):
            reqs.append(r)
    reqs.sort(key=lambda r: r["purpose"])
    shards: list[list[dict]] = []

    def fits(shard, r):
        if len(shard) >= size:
            return False
        if r["purpose"].startswith("judge-silence") or any(x["purpose"].startswith("judge-silence") for x in shard):
            return False  # whole-document audits are large: one per worker
        m = r.get("meta", {})
        kind = m.get("corruption")
        if kind and any(x.get("meta", {}).get("corruption") == kind for x in shard):
            return False  # at most one corruption of a kind per worker
        base = _base_example(m)
        if base and any(_base_example(x.get("meta", {})) == base for x in shard):
            return False
        cat = m.get("category")
        if cat and Counter(x.get("meta", {}).get("category") for x in shard)[cat] >= per_cat:
            return False
        topic = m.get("topic")
        if topic and any(x.get("meta", {}).get("topic") == topic for x in shard):
            return False
        return True

    import random as _random

    rng = _random.Random(len(reqs))
    rng.shuffle(reqs)  # mix originals, corruptions and re-runs; order within a shard carries no signal
    for r in reqs:
        target = next((s for s in shards if fits(s, r)), None)
        if target is None:
            target = []
            shards.append(target)
        target.append(r)

    maps = batch_dir / "shard_maps"
    maps.mkdir(parents=True, exist_ok=True)
    names = []
    existing = len(list(maps.glob(f"{prefix}-*.json")))
    for i, shard in enumerate(shards):
        name = f"{prefix}-{existing + i:02d}"
        d = out_root / name
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        mapping = {}
        for j, r in enumerate(shard, 1):
            fn = f"req_{j:02d}"
            (d / f"{fn}.json").write_text(json.dumps({"system": r["system"], "messages": r["messages"]}, ensure_ascii=False, indent=1))
            mapping[fn] = r["key"]
        (maps / f"{name}.json").write_text(json.dumps({"dir": str(d), "requests": mapping}, indent=1))
        names.append(name)
    return names


def collect(batch_dir: Path, shard: str, worker: str, model: str) -> tuple[int, int]:
    m = json.loads((batch_dir / "shard_maps" / f"{shard}.json").read_text())
    d = Path(m["dir"])
    resp_dir = batch_dir / "responses"
    resp_dir.mkdir(parents=True, exist_ok=True)
    rec = resp_dir / f"_fulfilment_{worker}.jsonl"
    n = 0
    with rec.open("a") as f:
        for pos, (fn, key) in enumerate(sorted(m["requests"].items()), 1):
            src = d / fn.replace("req_", "resp_")
            src = src.with_suffix(".txt")
            if not src.exists() or (resp_dir / f"{key}.txt").exists():
                continue
            shutil.copyfile(src, resp_dir / f"{key}.txt")
            ts = datetime.fromtimestamp(src.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            f.write(json.dumps({"key": key, "fulfilled_by": model, "worker": worker, "shard": shard,
                                "position": pos, "fulfilled_at": ts}) + "\n")
            n += 1
    return n, len(m["requests"])
