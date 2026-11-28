"""Model calls through the Anthropic Messages API (needs ANTHROPIC_API_KEY).

Every call is an ``LLMRequest``. Its key is sha256 over everything that can change the output (model, system
prompt, messages, temperature, max_tokens, seed), so each response in the run's call log is traceable to the exact
prompt that produced it. The API takes no seed: it is recorded, not enforced. Within one run, an identical request
is sent once and its answer reused; nothing is kept between runs, so every run makes new calls.
"""
from __future__ import annotations

import hashlib
import json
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

    def params(self) -> dict:
        """The Messages API parameters (no seed: the API has none)."""
        return {"model": self.model, "max_tokens": self.max_tokens, "temperature": self.temperature,
                "system": self.system, "messages": self.messages}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class AnthropicBackend:
    name = "anthropic"

    def __init__(self):
        import anthropic

        self.client = anthropic.Anthropic(max_retries=4)

    def complete(self, req: LLMRequest) -> tuple[str, dict]:
        resp = self.client.messages.create(**req.params())
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        return text, {"backend": self.name, "fulfilled_by": resp.model, "request_id": getattr(resp, "id", None),
                      "usage": {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens},
                      "stop_reason": resp.stop_reason}


class LLM:
    def __init__(self, backend=None):
        self.backend = backend or AnthropicBackend()
        self.records: dict[str, dict] = {}  # this run's calls, by request key
        self.stats = {"calls": 0, "reused": 0}

    def complete(self, req: LLMRequest) -> dict:
        key = req.key()
        if key in self.records:
            self.stats["reused"] += 1
            return self.records[key]
        t0 = time.time()
        content, info = self.backend.complete(req)
        self.stats["calls"] += 1
        self.records[key] = {"key": key, "model": req.model, "purpose": req.purpose, "temperature": req.temperature,
                             "seed": req.seed, "content": content, "created_at": _now(),
                             "latency_s": round(time.time() - t0, 2), **info}
        return self.records[key]

    def get(self, key: str) -> dict | None:
        return self.records.get(key)


def write_manifest(records: list[dict], path: Path):
    """The run's call log: one line per model call, request hash -> response hash, model and timing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        for r in sorted(records, key=lambda x: x["purpose"]):
            f.write(json.dumps({
                "request_sha256": r["key"], "purpose": r["purpose"], "requested_model": r["model"],
                "temperature_requested": r["temperature"], "seed_requested": r["seed"],
                "fulfilled_by": r.get("fulfilled_by"),
                "response_sha256": hashlib.sha256(r["content"].encode()).hexdigest(),
                "created_at": r.get("created_at"), "latency_s": r.get("latency_s"),
            }, ensure_ascii=False) + "\n")
