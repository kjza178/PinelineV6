"""2026-12-01: kênh test — trình duyệt chặn 127.0.0.1 → dán địa chỉ trang lỗi (có code=, state=) để hoàn tất đăng nhập."""
import pytest

import tools.test_channel as tc
from services import test_channel_setup as tcs

URL = ("http://127.0.0.1:8806/test-channel/callback?state=proj_1&iss=https://accounts.google.com"
       "&code=4/0ABC-gia-lap&scope=email%20https://www.googleapis.com/auth/youtube.upload&authuser=0&prompt=consent")


def test_pasted_url_finishes_right_project(monkeypatch):
    seen = {}
    monkeypatch.setattr(tc, "finish_oauth", lambda code, redirect, project_id=None: seen.update(
        code=code, redirect=redirect, pid=project_id) or {"ok": True, "channel_title": "Kênh test"})
    r = tcs.finish_from_pasted(URL, "http://127.0.0.1:8806/test-channel/callback")
    assert r["ok"] and seen == {"code": "4/0ABC-gia-lap", "redirect": "http://127.0.0.1:8806/test-channel/callback",
                                "pid": "proj_1"}


def test_bad_pastes_explained():
    with pytest.raises(ValueError, match="code="):
        tcs.finish_from_pasted("http://127.0.0.1:8806/test-channel/callback?state=proj_1", "r")
    with pytest.raises(ValueError, match="KÊNH ĐĂNG PHIM"):
        tcs.finish_from_pasted("http://x/cb?state=yt-abc&code=1", "r")
    with pytest.raises(ValueError, match="Google báo lỗi"):
        tcs.finish_from_pasted("http://x/cb?error=access_denied&state=proj_1", "r")
