"""B8 (2026-11-29): Trợ lý AI với nhà tùy chỉnh không hỗ trợ tools → lùi về giao thức text (không lỗi mỗi lượt)."""
import agents.agent_core as ac
from engines import providers


def test_fallback_to_text_protocol_and_remembered(monkeypatch):
    calls = {"native": 0, "text": 0}
    monkeypatch.setattr(providers, "resolve", lambda m: ("prov", "bare"))

    def native(*a, **k):
        calls["native"] += 1
        raise RuntimeError("400 Bad Request: tools is not supported for this model")
    monkeypatch.setattr(providers, "chat_message", native)
    monkeypatch.setattr(ac, "_chat_turn_text_protocol",
                        lambda msgs, model=None, via_llm=False: calls.__setitem__("text", calls["text"] + 1) or {"content": "ok"})
    ac._NO_NATIVE_TOOLS.discard("my/x")
    assert ac._chat_turn_model([], True, "my/x") == {"content": "ok"}
    assert ac._chat_turn_model([], True, "my/x") == {"content": "ok"}
    assert calls == {"native": 1, "text": 2}           # lượt 2 không gọi native nữa
    ac._NO_NATIVE_TOOLS.discard("my/x")
