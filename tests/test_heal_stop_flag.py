"""agent_watch (heal level=safe) không được tự reset job người dùng đã bấm Dừng (.stop)."""
import json

import agents.agent_heal as H


def _job(tmp_path, stop: bool):
    w = tmp_path / "j1"
    w.mkdir()
    (w / "source.mp4").write_bytes(b"x")
    (w / "asr.json").write_text(json.dumps([{"i": 0, "zh": "你好", "start": 0, "end": 1}]), encoding="utf-8")
    (w / "manifest.json").write_text(json.dumps({"job_id": "j1", "stages": {
        "download": {"status": "done"}, "asr": {"status": "done"},
        "translate": {"status": "failed", "error": "RuntimeError: boom"},
        "tts": {"status": "pending"}, "mux": {"status": "pending"}}}), encoding="utf-8")
    if stop:
        (w / ".stop").write_text("1", encoding="utf-8")
    return w


def test_stopped_job_has_no_safe_actions(tmp_path):
    _job(tmp_path, stop=True)
    d = H.diagnose_job(tmp_path, "j1")
    assert d["ok"] and d["actions_safe"] == []
    assert any(a["action"] == "reset_state" for a in d["actions_aggressive"])


def test_failed_job_without_stop_still_safe(tmp_path):
    _job(tmp_path, stop=False)
    d = H.diagnose_job(tmp_path, "j1")
    assert any(a["action"] == "reset_state" for a in d["actions_safe"])
