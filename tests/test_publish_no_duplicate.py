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
