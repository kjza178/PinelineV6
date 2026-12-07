"""Soát lại 2026-11-29 B8: job XONG ngoài hàng chờ («Chạy tự động», /start, làm lại 1 bước) vẫn đăng kênh đã gán."""
from __future__ import annotations

import threading

import server

DONE = {s: {"status": "done"} for s in ("download", "asr", "translate", "tts", "mux")}


def _run(monkeypatch, tmp_path, data):
    monkeypatch.setattr(server, "WORK_ROOT", tmp_path)
    (tmp_path / "j1").mkdir()
    server._PUB_DONE_SEEN.clear()
    calls = []
    import services.yt_publish as yp
    import agents.auto_publisher as ap
    monkeypatch.setattr(yp, "publish_on_done", lambda j: calls.append(("targets", j)) or ["UC1"])
    monkeypatch.setattr(ap, "enqueue_publish", lambda j, **k: calls.append(("auto", j)) or {"ok": True})
    started = []
    real = threading.Thread

    def sync_thread(target=None, **k):
        t = real(target=target, **k)
        started.append(t)
        return t
    monkeypatch.setattr(server.threading, "Thread", sync_thread)
    server._publish_on_done_hook(tmp_path / "j1", data)
    for t in started:
        t.join(5)
    return calls


def test_assigned_channel_published_when_done(tmp_path, monkeypatch):
    data = {"stages": DONE, "publish_to": {"accounts": [{"id": "UC1"}]}}
    assert _run(monkeypatch, tmp_path, data) == [("targets", "j1")]
    server._publish_on_done_hook(tmp_path / "j1", data)          # ghi tiếp khi vẫn Xong → không gọi lại
    assert len(server._PUB_DONE_SEEN) == 1


def test_not_done_or_no_target_does_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "auto_publish_on", lambda: False)
    assert _run(monkeypatch, tmp_path, {"stages": {**DONE, "mux": {"status": "running"}},
                                        "publish_to": {"accounts": [{"id": "UC1"}]}}) == []


def test_auto_publish_switch_without_targets(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "auto_publish_on", lambda: True)
    assert _run(monkeypatch, tmp_path, {"stages": DONE}) == [("auto", "j1")]


def test_delete_job_removes_publish_queue_records(tmp_path, monkeypatch):
    import json
    import agents.auto_publisher as ap
    monkeypatch.setattr(server, "WORK_ROOT", tmp_path / "work")
    monkeypatch.setattr(ap, "DATA_DIR", tmp_path / "data")
    (tmp_path / "data").mkdir()
    wd = tmp_path / "work" / "dj"
    wd.mkdir(parents=True)
    (wd / "manifest.json").write_text(json.dumps({"stages": {}}), encoding="utf-8")
    monkeypatch.setattr(server, "_delete_block_reason", lambda j: None, raising=False)
    ap._enqueue_job_record("dj", account_id="UC1")
    ap._enqueue_job_record("other", account_id="UC1")
    server.delete_job("dj")
    assert [it["job_id"] for it in ap._read_publish_queue()] == ["other"]
