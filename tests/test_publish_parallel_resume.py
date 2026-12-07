"""2026-11-30: đăng YouTube SONG SONG (1 video nhiều kênh, nhiều video 1 kênh) + ĐĂNG TIẾP (resume) sau khi đứt."""
from __future__ import annotations

import json
import threading
import time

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
    monkeypatch.setattr(ap, "_default_v6_account", lambda: "UCdef")
    monkeypatch.setattr(ap, "upload_concurrency", lambda: 3)
    for j in ("J1", "J2", "J3"):
        (tmp_path / "work" / j).mkdir(parents=True)
    return tmp_path


def _slow_internal(monkeypatch, log, hold=0.6):
    lock = threading.Lock()
    live = {"now": 0, "max": 0}

    def fake(job_id, privacy=None, schedule_hours=None, force=False, account_id=None):
        with lock:
            live["now"] += 1
            live["max"] = max(live["max"], live["now"])
        log.append((job_id, account_id))
        time.sleep(hold)
        with lock:
            live["now"] -= 1
        return {"ok": True}
    monkeypatch.setattr(ap, "_publish_job_internal", fake)
    return live


def test_one_video_many_channels_in_parallel(pub, monkeypatch):
    log = []
    live = _slow_internal(monkeypatch, log)
    for acc in ("UC1", "UC2", "UC3"):
        ap._enqueue_job_record("J1", account_id=acc, force=True)
    ap._drain_publish_queue_loop()
    assert sorted(log) == [("J1", "UC1"), ("J1", "UC2"), ("J1", "UC3")]
    assert live["max"] == 3        # 3 kênh upload CÙNG LÚC (đếm trực tiếp — không đo giờ: máy CI Windows chậm làm chập chờn)
    assert ap._read_publish_queue() == []


def test_many_videos_one_channel_capped(pub, monkeypatch):
    monkeypatch.setattr(ap, "upload_concurrency", lambda: 2)
    log = []
    live = _slow_internal(monkeypatch, log, hold=0.4)
    for j in ("J1", "J2", "J3"):
        ap._enqueue_job_record(j, account_id="UC1", force=True)
    ap._drain_publish_queue_loop()
    assert sorted(j for j, _ in log) == ["J1", "J2", "J3"] and live["max"] == 2     # không vượt «cùng lúc» = 2


def test_same_pair_never_twice_concurrently(pub, monkeypatch):
    log = []
    _slow_internal(monkeypatch, log, hold=0.5)
    ts = [threading.Thread(target=ap.publish_job, args=("J1",), kwargs={"account_id": "UC1", "force": True})
          for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert log == [("J1", "UC1")]


def test_skip_only_targeted_upload(pub, monkeypatch):
    seen = {}

    def fake(job_id, account_id=None, **k):
        for _ in range(100):                       # ~5 s: đủ rộng cho runner Windows chậm khởi động luồng
            try:
                ap._check_skip()
            except ap.UploadSkipped:
                seen[(job_id, account_id)] = "skipped"
                return {"ok": False, "skipped": True}
            time.sleep(0.05)
        seen[(job_id, account_id)] = "done"
        return {"ok": True}
    monkeypatch.setattr(ap, "_publish_job_internal", fake)
    ts = [threading.Thread(target=ap.publish_job, args=(j,), kwargs={"account_id": "UC1", "force": True})
          for j in ("J1", "J2")]
    for t in ts:
        t.start()
    # Đợi tới khi lượt J1 thật sự đang đăng (đã đăng ký khoá bỏ qua) thay vì ngủ cố định 0,3 s —
    # CI Windows có lần luồng chưa vào kịp → request_skip_upload trả ok=False (chập chờn).
    deadline = time.time() + 4.0
    while time.time() < deadline:
        with ap._lock:
            if any(k.split("|", 1)[0] == "J1" for k in ap._skip_keys):
                break
        time.sleep(0.02)
    r = ap.request_skip_upload("J1")
    for t in ts:
        t.join()
    assert r["ok"] and seen == {("J1", "UC1"): "skipped", ("J2", "UC1"): "done"}


# ───── đăng tiếp ─────
class _Resp(dict):
    def __init__(self, status, headers=None):
        super().__init__(headers or {})
        self.status = status


class _Http:
    def __init__(self, status, rng=None, body=b""):
        self.status, self.rng, self.body, self.calls = status, rng, body, []

    def request(self, uri, method=None, headers=None):
        self.calls.append((uri, method, headers))
        return _Resp(self.status, {"range": self.rng} if self.rng else {}), self.body


class _Req:
    def __init__(self, http):
        self.http, self.resumable_uri, self.resumable_progress = http, None, 0


def _sess(pub, video, created=None):
    sess = ap._resume_path(video, "UC1")
    ap._resume_save(sess, "https://upload.youtube/sess-1", video, "UC1", "Phim")
    if created is not None:
        d = json.loads(sess.read_text(encoding="utf-8"))
        d["created"] = created
        sess.write_text(json.dumps(d), encoding="utf-8")
    return sess


def test_resume_continues_from_server_offset(pub):
    video = pub / "v.mp4"
    video.write_bytes(b"x" * 5000)
    sess = _sess(pub, video)
    req = _Req(_Http(308, rng="bytes=0-2999"))
    assert ap._resume_attach(req, sess, video) is None
    assert req.resumable_uri == "https://upload.youtube/sess-1" and req.resumable_progress == 3000
    assert req.http.calls[0][2]["Content-Range"] == "bytes */5000"


def test_resume_finished_session_returns_video(pub):
    video = pub / "v.mp4"
    video.write_bytes(b"x" * 10)
    sess = _sess(pub, video)
    got = ap._resume_attach(_Req(_Http(200, body=json.dumps({"id": "abc"}).encode())), sess, video)
    assert got == {"id": "abc"}                                   # đã xong phía YouTube → không tải lại (không trùng)


def test_resume_expired_or_changed_file_starts_fresh(pub):
    video = pub / "v.mp4"
    video.write_bytes(b"x" * 10)
    sess = _sess(pub, video, created=time.time() - 8 * 24 * 3600)
    req = _Req(_Http(308, rng="bytes=0-5"))
    assert ap._resume_attach(req, sess, video) is None and req.resumable_uri is None and not sess.exists()
    sess2 = _sess(pub, video)
    assert ap._resume_attach(_Req(_Http(404)), sess2, video) is None and not sess2.exists()
    video.write_bytes(b"y" * 11)                                   # file đổi (render lại) → khoá phiên khác
    assert ap._resume_path(video, "UC1") != sess2


def test_concurrent_dispatchers_never_publish_twice(pub, monkeypatch):
    """CI 2026-12-01: 2 bộ điều phối chạy cùng lúc (publish_job xong tự gọi drain) → 1 cặp đăng 2 lần."""
    log = []
    _slow_internal(monkeypatch, log, hold=0.3)
    monkeypatch.setattr(ap, "_drain_publish_queue_async", lambda *a, **k: threading.Thread(
        target=ap._drain_publish_queue_loop, daemon=True).start())          # như thật: luồng drain thứ 2
    for acc in ("UC1", "UC2", "UC3"):
        ap._enqueue_job_record("J1", account_id=acc, force=True)
    ts = [threading.Thread(target=ap._drain_publish_queue_loop) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    time.sleep(1.5)
    assert sorted(log) == [("J1", "UC1"), ("J1", "UC2"), ("J1", "UC3")]
