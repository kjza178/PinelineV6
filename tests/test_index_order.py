"""bughunt 2026-11-29 A1 — gốc «job xong vẫn báo đang chạy»: index (SSE) không được giữ bản «running» cũ."""
from __future__ import annotations

import json
import os
import time

from state import job_state as js
from state.index import JobIndex
from state.watcher import ManifestWatcher as Watcher


def _w(wd, data):
    wd.mkdir(parents=True, exist_ok=True)
    (wd / "manifest.json").write_text(json.dumps(data), encoding="utf-8")


def test_late_hook_with_stale_data_still_shows_disk_state(tmp_path, monkeypatch):
    idx = JobIndex()
    idx.bind(tmp_path)
    monkeypatch.setattr(js, "_index", idx)
    wd = tmp_path / "j1"
    _w(wd, {"stages": {"mux": {"status": "done"}}})                     # W2 (xong) đã nằm trên đĩa
    js._index_hook(wd, {"stages": {"mux": {"status": "running"}}})   # hook của W1 (cũ) đến SAU
    assert idx.get("j1")["status"] != "running"


def test_watcher_rereads_same_tick_write(tmp_path):
    idx = JobIndex()
    idx.bind(tmp_path)
    wd = tmp_path / "j1"
    _w(wd, {"stages": {"mux": {"status": "running"}}})
    w = Watcher(tmp_path, index=idx)
    w._extra.add("j1")
    st = (wd / "manifest.json").stat()
    w.scan_once()
    assert idx.get("j1")["status"] == "running"
    _w(wd, {"stages": {"mux": {"status": "done"}}})                     # ghi lại cùng tick đồng hồ (mtime trùng)
    os.utime(wd / "manifest.json", ns=(st.st_atime_ns, st.st_mtime_ns))
    w.scan_once()
    assert idx.get("j1")["status"] != "running"


def test_sweep_resyncs_index_when_disk_not_running(tmp_path, monkeypatch):
    import server
    from state import index as idxmod
    monkeypatch.setattr(server, "WORK_ROOT", tmp_path)
    _w(tmp_path / "s1", {"stages": {"mux": {"status": "done"}}})
    monkeypatch.setattr(idxmod.index, "list", lambda: [{"job_id": "s1", "status": "running", "running_stage": "mux"}])
    applied = []
    monkeypatch.setattr(idxmod.index, "apply", lambda j, d: applied.append(j))
    monkeypatch.setattr(server.job_queue, "queue_state", lambda: {"current": None})
    monkeypatch.setattr(server, "_job_lineage_busy", lambda j: None)
    monkeypatch.setattr(server, "_job_proc_alive", lambda j: False)
    out = server._stale_running_sweep_once()
    assert applied == ["s1"] and "đồng bộ lại" in out[0]
