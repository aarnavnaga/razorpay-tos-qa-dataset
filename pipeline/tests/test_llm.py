"""The live backend sends exactly the Message Batches params; cache and batch exchange are keyed by prompt."""
import json
import sys
import types

import pytest

from rtq.llm import LLM, BatchBackend, Cache, CacheMiss, LLMRequest, Pending, ReplayBackend


def _req(**kw):
    base = dict(model="claude-opus-5-5", system="sys", messages=[{"role": "user", "content": "hi"}],
                temperature=0.5, max_tokens=50, seed=7, purpose="t")
    base.update(kw)
    return LLMRequest(**base)


def test_key_depends_on_prompt_not_metadata():
    assert _req().key() == _req(purpose="other", meta={"x": 1}).key()
    assert _req().key() != _req(temperature=0.6).key()
    assert _req().key() != _req(seed=8).key()


def test_anthropic_backend_with_stub(monkeypatch, tmp_path):
    calls = []

    class Resp:
        content = [types.SimpleNamespace(type="text", text="ok")]
        model = "claude-opus-5-5"
        id = "msg_1"
        usage = types.SimpleNamespace(input_tokens=3, output_tokens=1)
        stop_reason = "end_turn"

    class Client:
        def __init__(self, **kw):
            self.messages = types.SimpleNamespace(create=lambda **p: calls.append(p) or Resp())

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=Client))
    from rtq.llm import AnthropicBackend

    llm = LLM(Cache(tmp_path), AnthropicBackend())
    r = _req()
    assert llm.complete(r)["content"] == "ok"
    assert calls == [r.batch_params()]            # identical bytes to a Message Batches request
    assert llm.complete(r)["content"] == "ok"      # second call is a cache hit
    assert len(calls) == 1


def test_batch_roundtrip_and_replay(tmp_path):
    bd = tmp_path / "batch"
    llm = LLM(Cache(tmp_path / "cache"), BatchBackend(bd))
    r = _req()
    with pytest.raises(Pending):
        llm.complete(r)
    req_file = bd / "requests" / f"{r.key()}.json"
    assert json.loads(req_file.read_text())["anthropic_batch_request"]["params"] == r.batch_params()
    (bd / "responses" / f"{r.key()}.json").write_text(json.dumps({"key": r.key(), "content": "done", "fulfilled_by": "m"}))
    assert llm.complete(r)["content"] == "done"
    replay = LLM(Cache(tmp_path / "cache"), ReplayBackend())
    assert replay.complete(r)["content"] == "done"
    with pytest.raises(CacheMiss):
        replay.complete(_req(seed=99))
