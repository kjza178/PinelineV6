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


def test_add_channel_clones_client_into_new_entry(tmp_path, monkeypatch):
    """2026-12-01: nhiều kênh test dùng chung 1 OAuth client — mỗi mục = 1 token = 1 kênh."""
    import json
    monkeypatch.setattr(tc, "DATA_DIR", tmp_path)
    monkeypatch.setattr(tc, "PROJECTS_FILE", tmp_path / "projects.json")
    (tmp_path / "projects.json").write_text(json.dumps([{"id": "proj_1", "name": "Acc A", "client_id": "1-x.apps.googleusercontent.com",
                                                         "client_secret": "s"}]), encoding="utf-8")
    r = tcs.add_channel("proj_1")
    r2 = tcs.add_channel("proj_1")
    projs = json.loads((tmp_path / "projects.json").read_text(encoding="utf-8"))
    assert [p["id"] for p in projs] == ["proj_1", "proj_2", "proj_3"]
    assert r["name"] == "Acc A — kênh 2" and r2["name"] == "Acc A — kênh 3"
    assert {p["client_id"] for p in projs} == {"1-x.apps.googleusercontent.com"}
    with pytest.raises(ValueError):
        tcs.add_channel("khong_co")


def test_test_video_never_deleted(monkeypatch):
    """Không bao giờ xoá video test (cần kiểm lại sau 5 phút + tự xem lại)."""
    import inspect
    src = inspect.getsource(tc.run_full_test_for_season)
    assert "delete_test_video(video_id)" not in src


def test_heal_stuck_testing(tmp_path, monkeypatch):
    """2026-12-01: «Đang test…» mà CHƯA có video (đăng hỏng giữa chừng) quá 20 phút → về «Chưa test»; phim đã có video
    test giữ nguyên «đang test» chờ recheck; phim lượt hàng loạt đang xử lý không đụng."""
    import core.film_db as fdb
    monkeypatch.setattr(fdb, "DB_PATH", tmp_path / "films.db")
    fdb.upsert_library_block(name="Ket", status="testing", reason="Đang upload…")
    fdb.upsert_library_block(name="CoVideo", status="testing", reason="chờ 5p", test_yt_id="vid1", test_yt_url="u")
    fdb.upsert_library_block(name="DangLam", status="testing", reason="Đang upload…")
    with fdb._lock, fdb.connect() as con:      # giả lập đã 1 giờ trước
        con.execute("UPDATE library_blocks SET updated_at='2000-01-01T00:00:00Z'")
    monkeypatch.setitem(tc.BATCH_STATE, "running", True)
    monkeypatch.setitem(tc.BATCH_STATE, "current_raw", "DangLam")
    assert tc.heal_stuck_testing() == ["Ket"]
    blocks = fdb.list_library_blocks()
    assert blocks["Ket"]["status"] == "unknown" and "gián đoạn" in blocks["Ket"]["reason"]
    assert blocks["CoVideo"]["status"] == "testing" and blocks["DangLam"]["status"] == "testing"
