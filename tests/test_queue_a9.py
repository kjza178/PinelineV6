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
