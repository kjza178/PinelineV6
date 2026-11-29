"""B2 (2026-11-29): 1 lô bị từ chối (400 kiểm duyệt / 413) không được làm model chính «chết» 10 phút cho mọi lô."""
import json

import pytest

import engines.cloud_retry as cloud_retry
import engines.llm as llm
from engines.translate_simple import cfg, stage_review


class _HTTPErr(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.response = type("R", (), {"status_code": code})()


class _Env:
    exc = None
    used: list = []


@pytest.fixture
def env(monkeypatch):
    e = _Env()
    monkeypatch.setattr(cloud_retry, "call_with_cloud_retry", lambda fn, **k: fn())
    monkeypatch.setattr(cfg, "fallback_models", lambda p=None: ["fb/x"])
    used = []

    def chat(msgs, model=None, **kw):
        used.append(model)
        if model == "main/x" and "BAD" in msgs[-1]["content"]:
            raise e.exc
        return json.dumps({"lines": [{"i": 1, "vi": "Câu", "conf": 0.9}]})
    monkeypatch.setattr(llm, "chat", chat)
    e.used = used
    return e


@pytest.mark.parametrize("exc", [
    _HTTPErr(400, "Content Exists Risk: data_inspection_failed"),
    _HTTPErr(413, "Request Entity Too Large"),
    RuntimeError("This model's maximum context length is 65536 tokens"),
])
def test_lot_rejection_does_not_kill_model(env, exc):
    env.exc = exc
    out = stage_review.call_llm("sys", "BAD", {1}, model="main/x")
    assert out and env.used == ["main/x", "fb/x"]
    assert not stage_review._is_dead("main/x")
    env.used.clear()
    stage_review.call_llm("sys", "ok", {1}, model="main/x")
    assert env.used == ["main/x"]              # lô sau vẫn dùng model chính


@pytest.mark.parametrize("exc", [
    _HTTPErr(402, "Insufficient Balance"),
    _HTTPErr(401, "invalid api key"),
    _HTTPErr(400, "Model Not Exist"),
])
def test_model_wide_error_still_marks_dead(env, exc):
    env.exc = exc
    stage_review.call_llm("sys", "BAD", {1}, model="main/x")
    assert stage_review._is_dead("main/x")


@pytest.mark.parametrize("exc,lot", [
    (_HTTPErr(400, "Access denied, please make sure your account is in good standing"), False),   # review R7
    (_HTTPErr(400, "Invalid max_tokens value, the valid range is [1, 8192]"), False),
    (RuntimeError("model x chỉ trả phần suy nghĩ, không có câu trả lời"), True),                     # review R4
])
def test_review_classification(exc, lot):
    assert stage_review.lot_specific(exc) is lot
