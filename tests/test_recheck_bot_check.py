"""2026-12-04: recheck kênh test bị YouTube hỏi «không phải robot» khi đọc trang xem → trước ghi «unknown» + xoá hẹn giờ
(lượt test sau upload lại phim). Nay: hỏi YouTube API; API không kết luận → hẹn kiểm lại, tối đa BOT_RECHECK_MAX lần."""
from __future__ import annotations

import pytest

import engines.check_block as cb
import tools.test_channel as tc

BOT = "Đăng nhập để xác nhận bạn không phải là robot"


def test_is_bot_check():
    assert cb.is_bot_check(BOT)
    assert cb.is_bot_check("Sign in to confirm you’re not a bot")
    assert not cb.is_bot_check("Video này ở chế độ riêng tư")


class _Req:
    def __init__(self, res):
        self.res = res

    def execute(self):
        if isinstance(self.res, Exception):
            raise self.res
        return self.res


class _YT:
    def __init__(self, res):
        self.res = res

    def videos(self):
        return self

    def list(self, **kw):
        return _Req(self.res)


def _item(**kw):
    return {"items": [{"status": kw.get("status", {"uploadStatus": "processed"}),
                       "processingDetails": kw.get("proc", {"processingStatus": "succeeded"}),
                       "contentDetails": kw.get("content", {})}]}


def test_api_verdict():
    assert tc.api_verdict(_YT(_item()), "v")["status"] == "clean"
    assert tc.api_verdict(_YT(_item(content={"regionRestriction": {"blocked": ["VN", "US"]}})), "v")["status"] == "partially_blocked"
    assert tc.api_verdict(_YT(_item(content={"regionRestriction": {"blocked": ["X"] * 210}})), "v")["status"] == "blocked"
    assert tc.api_verdict(_YT(_item(status={"rejectionReason": "copyright"})), "v")["status"] == "blocked"
    assert tc.api_verdict(_YT(_item(status={"uploadStatus": "uploaded"}, proc={"processingStatus": "processing"})), "v")["status"] == "processing"
    assert tc.api_verdict(_YT({"items": []}), "v") is None
    assert tc.api_verdict(_YT(RuntimeError("quota")), "v") is None
    assert tc.api_verdict(None, "v") is None


@pytest.fixture
def db(monkeypatch):
    store = {"F": {"name": "F", "test_yt_id": "vid1", "status": "testing", "reason": ""},
             "G": {"name": "G", "test_yt_id": "vid2", "status": "testing", "reason": ""}}
    monkeypatch.setattr(tc, "_BOT_COOLDOWN_UNTIL", [0.0])

    def upsert(name, **kw):
        store[name].update({k: v for k, v in kw.items() if v is not None})
        return store[name]

    monkeypatch.setattr(tc.film_db, "get_library_block", lambda n: dict(store.get(n) or {}) or None)
    monkeypatch.setattr(tc.film_db, "upsert_library_block", upsert)
    monkeypatch.setattr(tc.check_block, "check_youtube_block",
                        lambda v, **k: {"status": "unknown", "bot_check": True, "reason": BOT, "url": "u"})
    return store


def test_bot_check_uses_api(db, monkeypatch):
    monkeypatch.setattr(tc, "get_read_service", lambda: _YT(_item()))
    r = tc.recheck_single("F")
    assert r["status"] == "clean" and db["F"]["status"] == "clean" and db["F"]["recheck_at"] == ""


def test_bot_check_reschedules_then_gives_up(db, monkeypatch):
    monkeypatch.setattr(tc, "get_read_service", lambda: None)
    for i in range(1, tc.BOT_RECHECK_MAX + 1):
        r = tc.recheck_single("F")
        assert r["status"] == "processing"
        assert db["F"]["status"] == "testing" and db["F"]["recheck_at"]          # vẫn hẹn → không bị upload lại
        assert f"lần {i}/{tc.BOT_RECHECK_MAX}" in db["F"]["reason"]
    r = tc.recheck_single("F")
    assert r["status"] == "unknown" and db["F"]["recheck_at"] == ""
    assert "xem tay" in db["F"]["reason"]


def test_non_bot_unknown_unchanged(db, monkeypatch):
    monkeypatch.setattr(tc.check_block, "check_youtube_block",
                        lambda v, **k: {"status": "unknown", "reason": "Không thể phát (ERROR)"})
    monkeypatch.setattr(tc, "get_read_service", lambda: pytest.fail("không được gọi API"))
    assert tc.recheck_single("F")["status"] == "unknown"


def test_check_youtube_block_flags_bot(monkeypatch):
    import io
    import json
    import urllib.error

    pr = {"playabilityStatus": {"status": "LOGIN_REQUIRED", "reason": BOT}}
    html = f"<script>var ytInitialPlayerResponse = {json.dumps(pr, ensure_ascii=False)};</script>"

    class _Resp(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(req, timeout=0):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "oembed" in url:
            raise urllib.error.HTTPError(url, 401, "x", {}, None)
        return _Resp(html.encode("utf-8"))

    monkeypatch.setattr(cb.urllib.request, "urlopen", fake_open)
    r = cb.check_youtube_block("dQw4w9WgXcQ")
    assert r["status"] == "unknown" and r["bot_check"] is True


def test_bot_cooldown_skips_watch_page_for_rest_of_batch(db, monkeypatch):
    """Test hàng loạt: phim đầu bị hỏi robot → các phim sau KHÔNG đọc trang xem nữa (đỡ bị YouTube chặn lâu hơn), hỏi API."""
    calls = []

    def watch(v, **k):
        calls.append(v)
        return {"status": "unknown", "bot_check": True, "reason": BOT, "url": "u"}

    monkeypatch.setattr(tc.check_block, "check_youtube_block", watch)
    monkeypatch.setattr(tc, "get_read_service", lambda: _YT(_item()))
    assert tc.recheck_single("F")["status"] == "clean"
    assert tc.recheck_single("G")["status"] == "clean"
    assert calls == ["vid1"]
