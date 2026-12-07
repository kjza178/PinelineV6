"""B7 (2026-11-29): model suy luận — phần «suy nghĩ» không được lấy làm câu trả lời."""
import pytest

from engines.providers import _openai


@pytest.fixture
def msg(monkeypatch):
    box = {}
    monkeypatch.setattr(_openai, "chat_message", lambda *a, **k: box["m"])
    return box


def test_think_block_stripped(msg):
    msg["m"] = {"content": "<think>để xem nào… tên là gì</think>\nTiên Nghịch"}
    assert _openai.chat_text(None, "x", []) == "Tiên Nghịch"


def test_reasoning_only_text_raises(msg):
    msg["m"] = {"content": "", "reasoning_content": "Người dùng muốn một tên phim… tôi nghĩ"}
    with pytest.raises(Exception, match="chỉ trả phần suy nghĩ"):
        _openai.chat_text(type("P", (), {"label": "P"})(), "x", [])


def test_reasoning_json_salvaged(msg):
    msg["m"] = {"content": "", "reasoning_content": 'nháp {"a": 1} … cuối cùng: {"lines": [{"i": 1}]}'}
    assert _openai.chat_text(None, "x", [], json_mode=True) == '{"lines": [{"i": 1}]}'
