"""Hàng đăng YouTube không đăng trùng / không đăng nhầm kênh (bughunt 2026-11-29 D1–D4).
DATA_DIR / ROOT tạm; _publish_job_internal giả (không gọi YouTube)."""
from __future__ import annotations

import json

import pytest

import agents.auto_publisher as ap


@pytest.fixture
def pub(tmp_path, monkeypatch):
    monkeypatch.setattr(ap, "DATA_DIR", tmp_path / "data")
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(ap, "ROOT", tmp_path)
    monkeypatch.setattr(ap.film_db, "sync_one", lambda j: None)
    monkeypatch.setattr(ap, "_oversized_youtube_reasons", lambda *a, **k: [])
    monkeypatch.setattr(ap, "_quota_until", 0.0)
    calls = []

    def fake(job_id, privacy=None, schedule_hours=None, force=False, account_id=None):
        calls.append((job_id, account_id, privacy, force))
        return {"ok": True}
    monkeypatch.setattr(ap, "_publish_job_internal", fake)
    (tmp_path / "work" / "J1").mkdir(parents=True)
    return calls


def test_assigned_channel_published_once_not_again_on_default(pub):
    ap._enqueue_job_record("J1", force=True, account_id="chB", privacy="private")
    ap._drain_publish_queue_loop()
    assert pub == [("J1", "chB", "private", True)]          # trước: thêm ('J1', None, …) → đăng lần 2 kênh ★
    assert ap._read_publish_queue() == []


def test_scan_keeps_record_channel_and_privacy(pub, monkeypatch):
    monkeypatch.setattr(ap, "load_config", lambda: {"enabled": True})
    monkeypatch.setattr(ap, "_collect_and_enqueue_done_jobs", lambda: [])
    ap._enqueue_job_record("J1", account_id="chB", privacy="private", schedule_hours=3)
    assert ap._scan_and_publish_impl() == 1
    ap._drain_thread.join(timeout=10)
    assert pub == [("J1", "chB", "private", False)]          # trước: publish_job(J1) trần → kênh ★, privacy cấu hình


def test_quota_hit_stops_and_cools_down(pub, monkeypatch):
    def limit(job_id, **k):
        pub.append(job_id)
        return {"ok": False, "stop_queue": True, "upload_limit_exceeded": True}
    monkeypatch.setattr(ap, "_publish_job_internal", limit)
    ap._enqueue_job_record("J1", account_id="chB")
    ap._enqueue_job_record("J2", account_id="chB")
    ap._drain_publish_queue_loop()
    assert pub == ["J1"] and len(ap._read_publish_queue()) == 2
    ap._drain_publish_queue_async()                          # vòng quét: đang nghỉ do hết hạn mức → không chạy
    assert pub == ["J1"]


def test_already_uploaded_on_channel_never_reuploaded_even_forced(tmp_path, monkeypatch):
    monkeypatch.setattr(ap, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(ap, "ROOT", tmp_path)
    wd = tmp_path / "work" / "J1"
    wd.mkdir(parents=True)
    (wd / "manifest.json").write_text(json.dumps({"yt_uploads": {"chB": "https://youtu.be/x"}}), encoding="utf-8")
    monkeypatch.setattr(ap.film_db, "sync_one", lambda j: None)
    monkeypatch.setattr(ap.film_db, "get", lambda j: {"job_id": j})
    monkeypatch.setattr(ap, "load_config", lambda: {"enabled": True})
    r = ap._publish_job_internal("J1", force=True, account_id="chB")
    assert r.get("already_uploaded") and r["yt_url"] == "https://youtu.be/x"


def test_scan_skips_jobs_with_assigned_channels(tmp_path, monkeypatch):
    monkeypatch.setattr(ap, "DATA_DIR", tmp_path / "data")
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(ap, "ROOT", tmp_path)
    for j, data in (("A", {"publish_to": {"accounts": [{"id": "chB"}]}}), ("B", {}), ("C", {"yt_uploads": {"x": "u"}})):
        (tmp_path / "work" / j).mkdir(parents=True)
        (tmp_path / "work" / j / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(ap.film_db, "sync", lambda: None)
    monkeypatch.setattr(ap.film_db, "query", lambda status=None, limit=50: [] if status == "uploading" else
                        [{"job_id": j, "work_exists": True} for j in ("A", "B", "C")])
    got = [f["job_id"] for f in ap._collect_and_enqueue_done_jobs()]
    assert got == ["B"] and [it["job_id"] for it in ap._read_publish_queue()] == ["B"]


def test_d5_restart_resumes_queue_and_unsticks(pub, tmp_path, monkeypatch):
    """D5: restart giữa lúc đăng — hàng đăng còn bản ghi → khởi động chạy tiếp, bỏ dấu «uploading» kẹt."""
    (tmp_path / "work" / "J1" / "manifest.json").write_text(json.dumps({"upload_status": "uploading", "stages": {}}),
                                                            encoding="utf-8")
    monkeypatch.setattr(ap, "is_job_uploading", lambda j: False)
    ap._enqueue_job_record("J1", account_id="chB", privacy="unlisted")
    assert ap.resume_queue_on_startup() == 1
    ap._drain_thread.join(timeout=10)
    assert pub == [("J1", "chB", "unlisted", False)]
    m = json.loads((tmp_path / "work" / "J1" / "manifest.json").read_text(encoding="utf-8"))
    assert m.get("upload_status") != "uploading"


def test_d9_skip_pressed_between_parts_takes_effect(tmp_path, monkeypatch):
    """D9: bấm «Bỏ qua» giữa 2 phần (hoặc lúc sinh tiêu đề) — trước bị upload_to_youtube xoá cờ → vẫn đăng tiếp."""
    monkeypatch.setattr(ap, "ROOT", tmp_path)
    (tmp_path / "work" / "J1").mkdir(parents=True)
    (tmp_path / "work" / "J1" / "manifest.json").write_text(json.dumps({"stages": {}}), encoding="utf-8")
    monkeypatch.setattr(ap, "update_auto_state", lambda **k: {})
    monkeypatch.setattr(ap, "touch_active_locks", lambda: None)
    sent = []

    def fake_upload(video_path=None, **kw):
        sent.append(video_path)
        ap._skip_current.set()            # người dùng bấm Bỏ qua lúc phần 1 vừa đăng xong
        return {"ok": True, "yt_url": f"https://youtu.be/v{len(sent)}"}

    def fake_check():
        if ap._skip_current.is_set():
            raise ap.UploadSkipped("bỏ qua")
    monkeypatch.setattr(ap, "upload_to_youtube", fake_upload)
    monkeypatch.setattr(ap, "_check_skip", fake_check)
    ap._skip_current.clear()
    parts = [{"part": 1, "path": "p1.mp4"}, {"part": 2, "path": "p2.mp4"}]
    with pytest.raises(ap.UploadSkipped):
        ap._upload_split("J1", parts, title="T", desc="D", tags=[], thumb_path=None, privacy="private",
                         publish_at=None, account_id="chA", category_id="24")
    assert sent == ["p1.mp4"]                 # phần 2 không đăng
    ap._skip_current.clear()


def test_d9_upload_does_not_clear_skip_flag():
    ap._skip_current.set()
    with pytest.raises(ap.UploadSkipped):
        ap._check_skip()
    assert ap._skip_current.is_set()
    ap._skip_current.clear()


def test_d6_lost_token_never_falls_back_to_other_channel(tmp_path, monkeypatch):
    from services import yt_accounts
    monkeypatch.setattr(yt_accounts, "has", lambda a: False)
    monkeypatch.setattr(yt_accounts, "get", lambda a: {"id": a, "title": "Kênh B"})
    monkeypatch.setattr(ap, "YT_DIR", tmp_path)
    (tmp_path / "token.json").write_text("{}", encoding="utf-8")       # token kênh KHÁC (yt_uploader cũ)
    with pytest.raises(FileNotFoundError, match="mất đăng nhập"):
        ap.get_youtube_service("chB")


def test_d12_second_channel_fail_not_stuck_uploading(pub, tmp_path):
    wd = tmp_path / "work" / "J1"
    (wd / "manifest.json").write_text(json.dumps({"stages": {}, "yt_url": "https://youtu.be/a",
                                                  "upload_status": "uploading"}), encoding="utf-8")
    ap._revert_job_to_done("J1", "kênh 2: quota")
    m = json.loads((wd / "manifest.json").read_text(encoding="utf-8"))
    assert m["upload_status"] == "uploaded" and "kênh 2" in m["upload_error"]


def test_d10_rerender_drops_old_part_links(tmp_path, monkeypatch):
    monkeypatch.setattr(ap, "ROOT", tmp_path)
    wd = tmp_path / "work" / "J1"
    wd.mkdir(parents=True)
    (wd / "manifest.json").write_text(json.dumps({"stages": {}, "yt_upload_parts": {
        "chA": {"_total": 2, "_sig": "old", "1": "https://youtu.be/old1"}}}), encoding="utf-8")
    monkeypatch.setattr(ap, "update_auto_state", lambda **k: {})
    monkeypatch.setattr(ap, "touch_active_locks", lambda: None)
    sent = []
    monkeypatch.setattr(ap, "upload_to_youtube",
                        lambda video_path=None, **k: sent.append(video_path) or {"ok": True, "yt_url": f"u/{video_path}"})
    ap._skip_current.clear()
    parts = [{"part": 1, "path": "p1"}, {"part": 2, "path": "p2"}]
    r = ap._upload_split("J1", parts, title="T", desc="D", tags=[], thumb_path=None, privacy="private",
                         publish_at=None, account_id="chA", category_id="24", src_sig="new")
    assert sent == ["p1", "p2"] and r["part_urls"] == ["u/p1", "u/p2"]     # trước: giữ old1, chỉ đăng p2
    cur = json.loads((wd / "manifest.json").read_text(encoding="utf-8"))["yt_upload_parts"]["chA"]
    assert cur["_sig"] == "new" and cur["1"] == "u/p1"


def test_b9_oversized_refusal_dequeues(pub, monkeypatch):
    monkeypatch.setattr(ap, "_oversized_youtube_reasons", lambda *a, **k: ["> 12 h"])
    monkeypatch.setattr(ap.film_db, "get", lambda j: {})
    ap._enqueue_job_record("J1", account_id="chB")
    r = ap.publish_job("J1", account_id="chB")
    assert r.get("refused_oversized") and ap._read_publish_queue() == []     # trước: kẹt items[0] mãi


def test_r5_drain_skips_other_instance_records(pub):
    ap._enqueue_job_record("KHAC", account_id="chB")       # job của instance khác (không có trong work root này)
    ap._enqueue_job_record("J1", account_id="chB")
    ap._drain_publish_queue_loop()
    assert [c[0] for c in pub] == ["J1"]
    assert [it["job_id"] for it in ap._read_publish_queue()] == ["KHAC"]   # giữ nguyên cho instance kia
