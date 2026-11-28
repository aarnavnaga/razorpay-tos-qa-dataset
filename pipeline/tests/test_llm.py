"""The backend sends exactly the Messages API params; a run sends an identical request once and keeps nothing."""
import sys
import types

from rtq.llm import LLM, LLMRequest, write_manifest


def _req(**kw):
    base = dict(model="claude-opus-5-5", system="sys", messages=[{"role": "user", "content": "hi"}],
                temperature=0.5, max_tokens=50, seed=7, purpose="t")
    base.update(kw)
    return LLMRequest(**base)


def test_key_depends_on_prompt_not_metadata():
    assert _req().key() == _req(purpose="other", meta={"x": 1}).key()
    assert _req().key() != _req(temperature=0.6).key()
    assert _req().key() != _req(seed=8).key()


def _stub(monkeypatch, calls):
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


def test_anthropic_backend_sends_messages_params_and_logs_each_call(monkeypatch, tmp_path):
    calls = []
    _stub(monkeypatch, calls)
    llm = LLM()
    r = _req()
    assert llm.complete(r)["content"] == "ok"
    assert calls == [r.params()]
    assert llm.complete(r)["content"] == "ok"   # an identical request within the run is sent once
    assert len(calls) == 1 and llm.stats == {"calls": 1, "reused": 1}
    write_manifest(list(llm.records.values()), tmp_path / "log.jsonl")
    assert (tmp_path / "log.jsonl").read_text().count("\n") == 1


def test_a_new_run_calls_the_model_again(monkeypatch):
    calls = []
    _stub(monkeypatch, calls)
    LLM().complete(_req())
    LLM().complete(_req())
    assert len(calls) == 2
