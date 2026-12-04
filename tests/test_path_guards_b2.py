"""Đợt 2 bảo mật: tên thư mục/thumbnail lấy từ request không được thoát khỏi thư mục gốc."""
import pytest

from agents.agent_feeder import _is_child_dir_name


def test_child_dir_name(tmp_path):
    (tmp_path / "Phim A").mkdir()
    assert _is_child_dir_name(tmp_path, "Phim A")
    assert _is_child_dir_name(tmp_path, "斗破苍穹 第1季")
    for bad in ("..", ".", "", "a/../..", "..\\x", "C:\\Windows", "a/b", "x\0y"):
        assert not _is_child_dir_name(tmp_path, bad), bad


def test_fetch_poster_rejects_paths():
    import agents.hongguo_bridge as hg
    for bad in ("../../etc", "a\\..\\b", ".."):
        with pytest.raises(FileNotFoundError):
            hg.fetch_poster(bad)


def test_canva_thumb_only_basename():
    src = open("http_routes/routes_uploader_settings.py", encoding="utf-8").read()
    assert "THUMB_DIR / Path(" in src and ".name" in src.split("THUMB_DIR / Path(")[1][:80]


def test_oauth_callback_escapes_error(monkeypatch):
    import http_routes.routes_films as RF

    class _Req:
        headers = {"host": "127.0.0.1:8806"}

    def boom(*a, **k):
        raise RuntimeError("<script>alert(1)</script>")
    monkeypatch.setattr(RF.test_channel, "finish_oauth", boom)
    r = RF.tc_callback(_Req(), code="c", state="p1")
    body = r.body.decode("utf-8")
    assert "<script>alert" not in body and "&lt;script&gt;" in body
