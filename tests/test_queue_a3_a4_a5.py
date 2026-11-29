"""Đợt 2 (2026-11-29) — hàng chờ / Dừng: A3, A4, A5."""
import json
from pathlib import Path

import pytest

import server


class _SyncExecutor:
    def submit(self, fn, *a, **k):
        fn(*a, **k)


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "WORK_ROOT", tmp_path)
    monkeypatch.setattr(server.job_queue, "WORK_ROOT", tmp_path)
    server._STOP_JOBS.clear()
    server._STAGE_BUSY.clear()
    server._STOPPING.clear()
    yield
    server._STOP_JOBS.clear()
    server._STAGE_BUSY.clear()
    server._STOPPING.clear()


def _job(tmp_path: Path, job_id="job-a3", extra=None) -> Path:
    wd = tmp_path / job_id
    wd.mkdir()
    data = {"request": {"url": "https://example.invalid/v", "target": "vi"}, "stages": {}}
    data.update(extra or {})
    (wd / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
    return wd


def test_a3_url_start_keeps_claim_through_gpu(tmp_path, monkeypatch):
    wd = _job(tmp_path)
    seen = {}
    monkeypatch.setattr(server, "_dl", _SyncExecutor())
    monkeypatch.setattr(server, "_gpu", _SyncExecutor())
    monkeypatch.setattr(server, "download_video", lambda url, w, **k: (w / "source.mp4").write_bytes(b"v"))
    monkeypatch.setattr(server, "_find_video", lambda w: None)   # chưa có video lúc bấm Chạy
    monkeypatch.setattr(server, "_process_gpu", lambda jid, t: seen.setdefault("busy", server._job_any_busy(jid)))
    out = server.start_job("job-a3")
    assert out == {"started": True}
    assert seen["busy"] == "__all__"          # lúc dịch chạy vẫn còn claim → quét heal không đụng
    assert server._job_any_busy("job-a3") is None


def test_a4_restart_after_stop_waits_for_old_thread(tmp_path, monkeypatch):
    import threading
    import time
    _job(tmp_path, "job-a4")
    assert server._claim_stage("job-a4", "__all__")          # lượt cũ đang chạy
    server._stop_job("job-a4")
    assert server._job_any_busy("job-a4") is None            # UI/heal không coi là bận
    # luồng cũ chưa thoát → lượt mới không cướp claim (đợi ngắn rồi chịu)
    assert not server._claim_stage("job-a4", "__all__", wait=0.2)

    def _old_exits():
        time.sleep(0.3)
        assert server._check_stopped("job-a4")               # cờ Dừng còn nguyên cho luồng cũ
        server._release_stage("job-a4", "__all__")
    t = threading.Thread(target=_old_exits)
    t.start()
    assert server._claim_stage("job-a4", "__all__", wait=3)   # đợi luồng cũ nhả rồi mới nhận
    t.join()
    assert server._job_any_busy("job-a4") == "__all__"        # claim mới còn nguyên
    server._release_stage("job-a4", "__all__")


def test_a4_hung_old_thread_released_after_grace(tmp_path, monkeypatch):
    _job(tmp_path, "job-a4b")
    assert server._claim_stage("job-a4b", "asr")
    server._stop_job("job-a4b")
    server._STOPPING["job-a4b"] -= server._STOP_GRACE_SEC + 1
    assert server._claim_stage("job-a4b", "__all__", wait=0)
    assert server._job_any_busy("job-a4b") == "__all__"


def test_a5_stop_parent_stops_parts_and_rerun_clears(tmp_path):
    _job(tmp_path, "par", {"split_info": {"sub_job_ids": ["par_p01", "par_p02"]}})
    p1 = _job(tmp_path, "par_p01", {"request": {"parent_job_id": "par"}, "stages": {"asr": {"status": "running"}}})
    _job(tmp_path, "par_p02", {"request": {"parent_job_id": "par"}, "stages": {"asr": {"status": "pending"}}})
    server._stop_job("par")
    assert "par_p01" in server._STOP_JOBS and server._check_stopped("par_p02")
    st = json.loads((p1 / "manifest.json").read_text(encoding="utf-8"))["stages"]["asr"]["status"]
    assert st == "pending"                                    # về Chờ, không failed / running
    server._clear_stop("par")                                 # chạy lại job cha
    assert not server._check_stopped("par_p01") and not server._check_stopped("par_p02")


def test_a7_waits_for_background_merge(tmp_path, monkeypatch):
    import threading
    import time
    wd = _job(tmp_path, "par7")
    with server._SPLIT_MERGE_LOCK:
        server._SPLIT_MERGE_QUEUED.add("par7")

    def _finish():
        time.sleep(0.3)
        with server._SPLIT_MERGE_LOCK:
            server._SPLIT_MERGE_QUEUED.discard("par7")
    threading.Thread(target=_finish).start()
    t0 = time.time()
    assert server._wait_split_merge("par7", wd, poll=0.05)
    assert time.time() - t0 >= 0.25
    assert not server._wait_split_merge("par7", wd, poll=0.05)     # không ghép → không đợi


def test_a8_run_job_already_in_paused_queue_resumes(tmp_path, monkeypatch):
    _job(tmp_path, "job-a8")
    q = server.job_queue
    monkeypatch.setattr(q, "_ensure_worker_unlocked", lambda: None)
    monkeypatch.setattr(q, "_save", lambda: None)
    with q._lock:
        q._q[:] = ["job-a8"]
        q._paused = {"reason": "3 job lỗi liên tiếp", "ts": 0}
    try:
        r = server.api_queue_jobs_add(server.JobQueueReq(job_ids=["job-a8"], skip_done=False))
        assert r.get("resumed_from_pause") is True and q._paused is None
    finally:
        with q._lock:
            q._q[:] = []
            q._paused = None


def test_e7_delete_refuses_seat_holder_and_dequeues(tmp_path, monkeypatch):
    _job(tmp_path, "jdel")
    _job(tmp_path, "jseat")
    q = server.job_queue
    monkeypatch.setattr(q, "_save", lambda: True)
    with q._lock:
        q._q[:] = ["jdel"]
        q._current = "jseat"
    try:
        r = server.delete_job("jseat")
        assert getattr(r, "status_code", 200) == 409 and (tmp_path / "jseat").is_dir()
        r = server.delete_job("jdel")
        assert r["deleted"] == "jdel" and "jdel" not in q._q
    finally:
        with q._lock:
            q._q[:] = []
            q._current = None
