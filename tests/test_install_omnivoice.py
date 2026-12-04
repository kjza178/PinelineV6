"""2026-11-30: scripts/install/install_omnivoice.py — dùng lại môi trường OmniVoice đang chạy (không cài đè),
tải sẵn model Việt + Anh, ghi OMNI_MODEL_EN; check_env nhận model đã tải."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import core.config as cfg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "install"))
import install_omnivoice as io_  # noqa: E402


def test_reuses_working_env_and_downloads_both(tmp_path, monkeypatch):
    f = tmp_path / "pineline.config.json"
    py = tmp_path / "omni" / "python.exe"
    py.parent.mkdir()
    py.write_text("")
    f.write_text(json.dumps({"OMNI_PY": str(py)}), encoding="utf-8")
    monkeypatch.setattr(cfg, "_cfg_file", f)
    monkeypatch.setattr(cfg, "_CFG", {})
    monkeypatch.setattr(cfg, "_cfg_mtime", 0.0)
    monkeypatch.delenv("OMNI_PY", raising=False)
    monkeypatch.delenv("OMNI_MODEL_EN", raising=False)
    cfg._load_cfg(force=True)
    monkeypatch.setattr(io_, "detect_gpu", lambda: True)
    monkeypatch.setattr(io_, "_probe", lambda p: (True, "2.7.0 True"))
    made, pipped, got = [], [], []
    monkeypatch.setattr(io_, "create_venv", lambda d: made.append(d))
    monkeypatch.setattr(io_, "pip_install", lambda *a, **k: pipped.append(a))
    monkeypatch.setattr(io_, "_download", lambda p, mid: got.append(mid) or True)
    assert io_.main(["--no-test"]) == 0
    assert made == [] and pipped == []                                  # không cài đè môi trường đang chạy
    assert got == ["splendor1811/omnivoice-vietnamese", "k2-fsa/OmniVoice"]
    d = json.loads(f.read_text(encoding="utf-8"))
    assert d["OMNI_MODEL_EN"] == "k2-fsa/OmniVoice" and d["OMNI_DEVICE"] == "cuda" and d["OMNI_PY"] == str(py)


def test_check_env_sees_cached_model(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import check_env
    snap = tmp_path / "hub" / "models--k2-fsa--OmniVoice" / "snapshots" / "abc"
    assert not check_env._hf_cached(str(tmp_path), "k2-fsa/OmniVoice")
    snap.mkdir(parents=True)
    assert check_env._hf_cached(str(tmp_path), "k2-fsa/OmniVoice")
