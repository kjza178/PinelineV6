"""A9 (2026-11-29): instance chưa có _job_queue.json → hàng chờ rỗng (không giữ hàng chờ nạp từ cây khác)."""
import json

import core.job_queue as q


def test_load_missing_file_clears_foreign_queue(tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    (other / q._PERSIST_NAME).write_text(json.dumps({"queue": ["j-cay-khac"]}), encoding="utf-8")
    mine = tmp_path / "mine"
    mine.mkdir()
    saved = (list(q._q), dict(q._opts_by_job), q._paused)
    try:
        monkeypatch.setattr(q, "WORK_ROOT", other)
        q._load()
        assert q._q == ["j-cay-khac"]
        monkeypatch.setattr(q, "WORK_ROOT", mine)        # server đặt work root instance rồi nạp lại
        q._load()
        assert q._q == []
    finally:
        with q._lock:
            q._q[:] = saved[0]
            q._opts_by_job.clear()
            q._opts_by_job.update(saved[1])
            q._paused = saved[2]


def test_e6_any_queue_change_notifies(tmp_path, monkeypatch):
    """E6: thêm / gỡ job từ bất kỳ đường nào → hook báo hàng chờ đổi (server → SSE queue.changed)."""
    monkeypatch.setattr(q, "WORK_ROOT", tmp_path)
    (tmp_path / "jE").mkdir()
    (tmp_path / "jE" / "manifest.json").write_text(json.dumps({"stages": {}}), encoding="utf-8")
    monkeypatch.setattr(q, "_ensure_worker_unlocked", lambda: None)
    monkeypatch.setattr(q, "is_wired_done", lambda wd: False)
    got = []
    monkeypatch.setattr(q, "_change_hook", got.append)
    monkeypatch.setattr(q, "_last_sig", None)
    saved = list(q._q)
    try:
        q._q[:] = []
        q.queue_add(["jE"], opts={})
        assert got and got[-1]["queue"] == ["jE"]
        n = len(got)
        q.queue_add(["jE"], opts={})          # không đổi gì → không báo lại
        assert len(got) == n
    finally:
        with q._lock:
            q._q[:] = saved
            q._opts_by_job.pop("jE", None)
