"""2026-12-03 (port V2 2026-12-02): Aurora 500 «message you submitted was too long» không còn bị thử lại."""
from __future__ import annotations

import pytest

from engines import cloud_retry


def test_classify_too_long_is_not_retried():
    e = RuntimeError('500 {"error":"The message you submitted was too long, please edit it and resubmit."}')
    assert cloud_retry.classify_cloud_retry(e) is None
    assert cloud_retry.classify_cloud_retry(RuntimeError("503 Service Unavailable")) == "transient"
    assert cloud_retry.classify_cloud_retry(RuntimeError("DeepSeek 402 (no-retry): Insufficient Balance")) is None


def test_chatgpt_500_too_long_raises_no_retry(monkeypatch):
    import engines.llm as llm

    calls = []

    class _R:
        status_code = 500
        text = '{"error":"The message you submitted was too long"}'

    def _post(*a, **k):
        calls.append(1)
        return _R()
    monkeypatch.setattr(llm.requests, "post", _post)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm, "_chatgpt_settings", lambda: (["http://aurora.test/v1"], "", "gpt-6"))
    with pytest.raises(llm.LLMUnavailable, match="no-retry"):
        llm._chatgpt_chat("chatgpt/gpt-6", [{"role": "user", "content": "x"}], 0.2, 1000, False, 3, 30)
    assert len(calls) == 1
