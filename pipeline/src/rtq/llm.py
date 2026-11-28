"""LLM access with a content-addressed cache and pluggable backends.

Every call is an ``LLMRequest``. Its cache key is sha256 over everything that can change the
output: model, system prompt, messages, temperature, max_tokens and seed. A cached response
is reused forever, so a re-run with the same inputs is byte-identical even though the
underlying model is not deterministic.

Backends:
- ``anthropic``: live Messages API (needs ANTHROPIC_API_KEY). The API takes no seed; the
  seed is still part of the key and recorded.
- ``openai``: live Chat Completions (needs OPENAI_API_KEY). ``seed`` is passed through;
  OpenAI documents it as best-effort, and we record ``system_fingerprint``.
- ``batch``: file exchange, like a Batch API. Unfulfilled requests are written to
  ``runs/batch/requests/<key>.json``; anything that fulfils them (a batch job, a worker
  process, another machine) writes ``runs/batch/responses/<key>.json``. Re-running the
  stage picks the responses up. See scripts/BATCH_WORKER.md.
- ``replay``: cache only. Fails loudly on a miss. This is how a grader rebuilds the shipped
  dataset with no API key.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class LLMRequest:
    model: str
    system: str
    messages: list[dict]
    temperature: float
    max_tokens: int
    seed: int | None = None
    purpose: str = ""                     # e.g. "generate:A-07", "judge:rtq-0012"; not hashed
    meta: dict = field(default_factory=dict)  # not hashed

    def key(self) -> str:
        body = {
            "model": self.model, "system": self.system, "messages": self.messages,
            "temperature": self.temperature, "max_tokens": self.max_tokens, "seed": self.seed,
        }
        return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def batch_params(self) -> dict:
        """Exactly the `params` object of an Anthropic Message Batches request (no seed: the API has none)."""
        return {"model": self.model, "max_tokens": self.max_tokens, "temperature": self.temperature,
                "system": self.system, "messages": self.messages}

    def to_json(self) -> dict:
        return {
            "key": self.key(), "model": self.model, "system": self.system, "messages": self.messages,
            "temperature": self.temperature, "max_tokens": self.max_tokens, "seed": self.seed,
            "purpose": self.purpose, "meta": self.meta,
            "anthropic_batch_request": {"custom_id": self.key(), "params": self.batch_params()},
        }


class Pending(Exception):
    """The request was queued for out-of-band fulfilment (batch backend)."""


class CacheMiss(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Cache:
    """responses/<k[:2]>/<k>.json holds the response side only (committed to git).
    requests/<k>.json holds the full prompt for debugging (gitignored: embeds clause text)."""

    def __init__(self, root: Path):
        self.root = root

    def _rp(self, key: str) -> Path:
        return self.root / "responses" / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict | None:
        p = self._rp(key)
        return json.loads(p.read_text()) if p.exists() else None

    def put(self, req: LLMRequest, content: str, info: dict) -> dict:
        key = req.key()
        rec = {"key": key, "model": req.model, "purpose": req.purpose, "temperature": req.temperature,
               "seed": req.seed, "content": content, "created_at": _now(), **info}
        p = self._rp(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec, ensure_ascii=False, indent=1))
        rq = self.root / "requests" / f"{key}.json"
        rq.parent.mkdir(parents=True, exist_ok=True)
        rq.write_text(json.dumps(req.to_json(), ensure_ascii=False, indent=1))
        return rec


class AnthropicBackend:
    name = "anthropic"

    def __init__(self):
        import anthropic  # optional dependency

        self.client = anthropic.Anthropic(max_retries=4)

    def complete(self, req: LLMRequest) -> tuple[str, dict]:
        resp = self.client.messages.create(**req.batch_params())
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        return text, {"backend": self.name, "fulfilled_by": resp.model, "request_id": getattr(resp, "id", None),
                      "usage": {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens},
                      "stop_reason": resp.stop_reason}


class OpenAIBackend:
    name = "openai"

    def __init__(self):
        import openai  # optional dependency

        self.client = openai.OpenAI(max_retries=4)

    def complete(self, req: LLMRequest) -> tuple[str, dict]:
        resp = self.client.chat.completions.create(
            model=req.model, messages=[{"role": "system", "content": req.system}, *req.messages],
            temperature=req.temperature, max_tokens=req.max_tokens, seed=req.seed,
        )
        return resp.choices[0].message.content or "", {
            "backend": self.name, "fulfilled_by": resp.model, "system_fingerprint": resp.system_fingerprint,
            "usage": {"input_tokens": resp.usage.prompt_tokens, "output_tokens": resp.usage.completion_tokens},
        }


class BatchBackend:
    name = "batch"

    def __init__(self, batch_dir: Path):
        self.req_dir = batch_dir / "requests"
        self.resp_dir = batch_dir / "responses"
        self.req_dir.mkdir(parents=True, exist_ok=True)
        self.resp_dir.mkdir(parents=True, exist_ok=True)

    def _fulfilment(self) -> dict:
        """Who fulfilled what: runs/batch/responses/_fulfilment_<worker>.jsonl, written by `rtq batch-record`."""
        info = {}
        for p in sorted(self.resp_dir.glob("_fulfilment_*.jsonl")):
            for line in p.read_text().splitlines():
                if line.strip():
                    r = json.loads(line)
                    info[r["key"]] = r
        return info

    def complete(self, req: LLMRequest) -> tuple[str, dict]:
        key = req.key()
        rp = self.resp_dir / f"{key}.json"
        if rp.exists():
            r = json.loads(rp.read_text())
            if r.get("key") != key:
                raise ValueError(f"response file {rp} has mismatched key")
            return r["content"], {"backend": self.name, "fulfilled_by": r.get("fulfilled_by", r.get("model")),
                                  "worker": r.get("worker"), "fulfilled_at": r.get("fulfilled_at")}
        tp = self.resp_dir / f"{key}.txt"  # raw assistant text, as written by a worker
        if tp.exists():
            meta = self._fulfilment().get(key)
            if meta is None:
                raise Pending(key)  # written but not yet recorded: don't cache an unattributed response
            return tp.read_text(), {"backend": self.name, "fulfilled_by": meta["fulfilled_by"],
                                    "worker": meta["worker"], "fulfilled_at": meta["fulfilled_at"]}
        qp = self.req_dir / f"{key}.json"
        if not qp.exists():
            qp.write_text(json.dumps(req.to_json(), ensure_ascii=False, indent=1))
        raise Pending(key)


class ReplayBackend:
    name = "replay"

    def complete(self, req: LLMRequest) -> tuple[str, dict]:
        raise CacheMiss(f"{req.purpose} ({req.key()[:12]}) is not in the cache; replay cannot call a model")


def make_backend(name: str, batch_dir: Path):
    if name == "anthropic":
        return AnthropicBackend()
    if name == "openai":
        return OpenAIBackend()
    if name == "batch":
        return BatchBackend(batch_dir)
    if name == "replay":
        return ReplayBackend()
    raise ValueError(f"unknown backend {name}")


class LLM:
    def __init__(self, cache: Cache, backend):
        self.cache = cache
        self.backend = backend
        self.stats = {"cache_hits": 0, "calls": 0, "pending": 0}
        self.pending_keys: list[str] = []

    def complete(self, req: LLMRequest) -> dict:
        hit = self.cache.get(req.key())
        if hit is not None:
            self.stats["cache_hits"] += 1
            return hit
        t0 = time.time()
        try:
            content, info = self.backend.complete(req)
        except Pending:
            self.stats["pending"] += 1
            self.pending_keys.append(req.key())
            raise
        info["latency_s"] = round(time.time() - t0, 2)
        self.stats["calls"] += 1
        return self.cache.put(req, content, info)

    def complete_many(self, reqs: list[LLMRequest]) -> tuple[dict[str, dict], list[str]]:
        """Returns ({key: cache record}, [pending keys]). Never raises Pending."""
        done, pending = {}, []
        for r in reqs:
            try:
                done[r.key()] = self.complete(r)
            except Pending as p:
                pending.append(str(p))
        return done, pending


def write_manifest(records: list[dict], path: Path):
    """One line per LLM call used in a run: request hash -> response hash, model and timing. Committed to
    git with the response cache, so every shipped output is traceable to an exact prompt."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        for r in sorted(records, key=lambda x: x["purpose"]):
            f.write(json.dumps({
                "request_sha256": r["key"], "purpose": r["purpose"], "requested_model": r["model"],
                "temperature_requested": r["temperature"], "seed_requested": r["seed"],
                "backend": r.get("backend"), "fulfilled_by": r.get("fulfilled_by"), "worker": r.get("worker"),
                "sampling_enforced": r.get("backend") in ("anthropic", "openai"),
                "response_sha256": hashlib.sha256(r["content"].encode()).hexdigest(),
                "fulfilled_at": r.get("fulfilled_at") or r.get("created_at"),
            }, ensure_ascii=False) + "\n")


def default_backend_name() -> str:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    return "replay"
