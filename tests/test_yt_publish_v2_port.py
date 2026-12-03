"""2026-12-03: port từ V2 — mô tả/tiêu đề có «<>» (invalidDescription) + chống đăng trùng khi chết sau khi đăng xong."""
from __future__ import annotations

import json

import agents.auto_publisher as ap


def test_sanitize_strips_angle_brackets_and_literal_newlines():
    t = ap._sanitize_youtube_text("Phim <hay> (Full >12h)\\nDòng 2\n\n\n\nDòng 3")
    assert "<" not in t and ">" not in t
    assert t == "Phim hay (Full 12h)\nDòng 2\n\nDòng 3"
    assert len(ap._sanitize_youtube_text("a\n" * 4000, 5000)) <= 5000


def test_resume_done_marker_reuses_video(tmp_path):
    v = tmp_path / "output.mp4"
    v.write_bytes(b"x" * 100)
    sess = tmp_path / "sess.json"
    sess.write_text(json.dumps({"uri": "https://upload/x", "created": 0}), encoding="utf-8")
    ap._resume_mark_done(sess, "VID123")

    class _Req:                      # không được gọi HTTP khi đã có video_id
        http = None
    assert ap._resume_attach(_Req(), sess, v) == {"id": "VID123"}
    ap.resume_finish({"resume_session": str(sess)})
    assert not sess.exists()
    ap.resume_finish({})             # không có phiên → không lỗi


def test_is_pid_alive_rejects_bad_pid():
    assert ap.is_pid_alive(0) is False
    assert ap.is_pid_alive(-5) is False
