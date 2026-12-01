"""2026-12-01: thư mục engine Hongguo 2 — khoá HG2_ENGINE_DIR > env HG_ENGINE_DIR > tự dò (không còn cứng 1 chỗ)."""
from pathlib import Path

import core.machine as machine
import agents.hongguo_rpc as rpc


def _engine(d: Path) -> Path:
    (d / "runtime" / "bin").mkdir(parents=True)
    (d / "runtime" / "bin" / "java.exe").write_bytes(b"x")
    (d / "lib").mkdir()
    (d / "lib" / "helper.jar").write_bytes(b"x")
    return d


def _env(monkeypatch, tmp_path, key=None):
    for k in ("HG2_ENGINE_DIR", "HG_ENGINE_DIR", "ProgramFiles", "ProgramFiles(x86)"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setattr(machine, "setting", lambda k, d=None: (key or "") if k == "HG2_ENGINE_DIR" else (d or ""))


def test_default_location(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path)
    e = _engine(tmp_path / "Local" / "HongguoWinUI" / "current" / "engine")
    assert rpc.engine_dir() == e and rpc.helper_available()


def test_autodetect_versioned_install(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path)
    e = _engine(tmp_path / "Local" / "HongguoWinUI" / "app-2.3.1" / "engine")
    assert rpc.engine_dir() == e and rpc.helper_available()


def test_setting_wins_and_reports_its_path(tmp_path, monkeypatch):
    e = _engine(tmp_path / "D" / "Hongguo" / "engine")
    _env(monkeypatch, tmp_path, key=str(e))
    _engine(tmp_path / "Local" / "HongguoWinUI" / "current" / "engine")
    assert rpc.engine_dir() == e
    _env(monkeypatch, tmp_path, key=str(tmp_path / "sai"))
    assert rpc.engine_dir() == tmp_path / "sai" and not rpc.helper_available()


def test_missing_message_points_to_settings(tmp_path, monkeypatch):
    import pytest

    import agents.hongguo_bridge as hg
    _env(monkeypatch, tmp_path)
    with pytest.raises(RuntimeError, match="Engine Hongguo 2"):
        hg._use_rpc()


def test_paths_snapshot_shows_found(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path)
    e = _engine(tmp_path / "Local" / "HongguoWinUI" / "current" / "engine")
    snap = machine.paths_snapshot()
    assert snap["HG2_ENGINE_DIR"]["found"] == str(e) and snap["HG2_ENGINE_DIR"]["value"] == ""


def test_detect_from_running_app_process(tmp_path, monkeypatch):
    """App Hongguo 2 đang mở ở chỗ cài lạ (vd WindowsApps) → dò theo tiến trình java.exe của engine."""
    import sys
    import types
    _env(monkeypatch, tmp_path)
    e = _engine(tmp_path / "WindowsApps" / "Hongguo_2.4_x64" / "engine")

    class P:
        def __init__(self, info):
            self.info = info
    procs = [P({"name": "chrome.exe", "exe": "C:/x/chrome.exe", "cmdline": []}),
             P({"name": "java.exe", "exe": str(e / "runtime" / "bin" / "java.exe"),
                "cmdline": ["java.exe", "-cp", "lib\\\\*", "com.hongguo.helper.MainKt"]})]
    monkeypatch.setitem(sys.modules, "psutil", types.SimpleNamespace(process_iter=lambda attrs=None: procs))
    assert rpc.engine_dir() == e and rpc.helper_available()
