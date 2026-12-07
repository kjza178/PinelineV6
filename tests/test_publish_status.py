"""2026-12-03: đăng YouTube — mọi kết quả (lỗi / xong / bỏ qua) ghi theo TỪNG (job, kênh) vào manifest + sự kiện SSE.
Trước: nhiều nhánh lỗi trả về im lặng (không log, tab YouTube của job không hiện gì)."""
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
    monkeypatch.setattr(ap, "_default_v6_account", lambda: "UCdef")
    monkeypatch.setattr(ap, "_channel_name", lambda a: {"UC1": "Tí Tí Vui Vẻ"}.get(str(a), str(a)))
    wd = tmp_path / "work" / "J1"
    wd.mkdir(parents=True)
    (wd / "manifest.json").write_text(json.dumps({"job_id": "J1", "stages": {}}), encoding="utf-8")
    got = []
    from events.bus import bus
    monkeypatch.setattr(bus, "publish", lambda t, d: got.append((t, d)))
    return wd, got


def _mf(wd):
    return json.loads((wd / "manifest.json").read_text(encoding="utf-8"))


def test_silent_error_now_recorded(pub, monkeypatch):
    wd, got = pub
    monkeypatch.setattr(ap, "_publish_job_internal",
                        lambda *a, **k: {"ok": False, "error": "Không tìm thấy job J1 trong database"})
    ap.publish_job("J1", account_id="UC1", force=True)
    st = _mf(wd)["yt_publish_status"]["UC1"]
    assert st["status"] == "error" and "database" in st["detail"] and st["channel"] == "Tí Tí Vui Vẻ"
    evs = [d["status"] for t, d in got if t == "yt.publish"]
    assert evs == ["running", "error"]


def test_success_recorded(pub, monkeypatch):
    wd, got = pub
    monkeypatch.setattr(ap, "_publish_job_internal", lambda *a, **k: {"ok": True, "yt_url": "https://youtu.be/x"})
    ap.publish_job("J1", account_id="UC1", force=True)
    st = _mf(wd)["yt_publish_status"]["UC1"]
    assert st["status"] == "ok" and "youtu.be/x" in st["detail"]


def test_exception_recorded(pub, monkeypatch):
    wd, _ = pub

    def boom(*a, **k):
        raise RuntimeError("invalid_grant: token hết hạn")
    monkeypatch.setattr(ap, "_publish_job_internal", boom)
    ap._enqueue_job_record("J1", account_id="UC1", force=True)
    ap._drain_one({"job_id": "J1", "account_id": "UC1", "force": True})
    st = _mf(wd)["yt_publish_status"]["UC1"]
    assert st["status"] == "error" and "invalid_grant" in st["detail"]


def test_job_status_exposes_publish_status_and_dead_channel(pub, monkeypatch):
    wd, _ = pub
    from services import yt_publish, yt_accounts
    monkeypatch.setattr(yt_publish, "_work_dir", lambda j: wd.parent / j)
    monkeypatch.setattr(yt_accounts, "has", lambda a: False)
    d = _mf(wd)
    d["publish_to"] = {"targets": [{"id": "UC1", "channel": "Tí Tí Vui Vẻ"}]}
    (wd / "manifest.json").write_text(json.dumps(d), encoding="utf-8")
    monkeypatch.setattr(yt_publish, "targets_of", lambda data: [{"id": "UC1", "channel": "Tí Tí Vui Vẻ"}])
    errs = []
    assert yt_publish.publish_on_done("J1", errs) == []
    assert errs and "đăng nhập" in errs[0]
    monkeypatch.setattr(ap, "_read_publish_queue", lambda: [])
    import core.job_queue as jq
    monkeypatch.setattr(jq, "is_wired_done", lambda w: True)
    s = yt_publish.job_status("J1")
    assert s["publish_status"]["UC1"]["status"] == "error"
