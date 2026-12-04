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


# ── 2026-12-01: Hongguo 2 bản mới — engine native hongguo-engine.exe ──
def _native(d: Path) -> Path:
    d.mkdir(parents=True)
    (d / "hongguo-engine.exe").write_bytes(b"x")
    return d


def test_native_engine_detected_and_cmd(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    lib = tmp_path / "Lib"
    lib.mkdir()
    monkeypatch.setattr(machine, "library_dir", lambda: lib)
    e = _native(tmp_path / "Local" / "HongguoWinUI" / "current" / "engine")
    assert rpc.engine_dir() == e and rpc.helper_available() and rpc.is_native()
    cmd = rpc._engine_cmd(e)
    assert cmd[0] == str(e / "hongguo-engine.exe")
    # 2026-12-03 (engine 3.0.21 khoá engine.lock): data RIÊNG Pineline, không chung với app
    data = Path(cmd[cmd.index("--data") + 1])
    assert data.parent == tmp_path / "Roaming" and data.name.startswith("HongguoDownloader-pineline-")
    assert cmd[cmd.index("--save-folder") + 1] == str(lib)
    log = Path(cmd[cmd.index("--log") + 1]).name
    assert log.startswith(rpc.NATIVE_LOG_PREFIX + "-") and log.endswith(".log")     # log theo instance + cổng


def test_reap_never_matches_apps_own_engine():
    app_engine = [r"C:\Users\A\AppData\Local\HongguoWinUI\current\engine\hongguo-engine.exe", "--data",
                  r"%APPDATA%\HongguoDownloader", "--log", r"%APPDATA%\HongguoDownloader\logs\engine-native.log"]
    ours = app_engine[:-1] + [r"C:\Users\A\AppData\Roaming\HongguoDownloader\logs\engine-native-pineline.log"]
    assert not rpc._is_helper_cmdline(app_engine)
    assert rpc._is_helper_cmdline(ours)


def test_native_detected_from_running_app(tmp_path, monkeypatch):
    import sys
    import types
    _env(monkeypatch, tmp_path)
    e = _native(tmp_path / "Khac" / "engine")

    class P:
        def __init__(self, info):
            self.info = info
    procs = [P({"name": "hongguo-engine.exe", "exe": str(e / "hongguo-engine.exe"), "cmdline": []})]
    monkeypatch.setitem(sys.modules, "psutil", types.SimpleNamespace(process_iter=lambda attrs=None: procs))
    assert rpc.engine_dir() == e


def test_native_cmd_follows_engine_json_and_app_save_folder(tmp_path, monkeypatch):
    """Port V2: tham số theo engine.json của app; --save-folder = saveFolder thật của app; --log = log riêng Pineline."""
    import json
    _env(monkeypatch, tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("PINELINE_INSTANCE", "v6")
    monkeypatch.delenv("HG_NATIVE_LOG_NAME", raising=False)
    e = _native(tmp_path / "Local" / "HongguoWinUI" / "current" / "engine")
    (e / "engine.json").write_text(json.dumps({"args": ["--data", "%APPDATA%\\HongguoDownloader", "--save-folder",
                                                        "%USERPROFILE%\\Videos\\Hongguo", "--log", "x.log", "--foo"]}),
                                   encoding="utf-8")
    data = tmp_path / "Roaming" / "HongguoDownloader"
    data.mkdir(parents=True)
    (data / "settings.json").write_text(json.dumps({"saveFolder": "D:\\Lib"}), encoding="utf-8")
    cmd = rpc._engine_cmd(e)
    pdata = Path(cmd[cmd.index("--data") + 1])                     # --data của engine.json → data riêng Pineline
    assert pdata.name.startswith("HongguoDownloader-pineline-v6-")
    assert (pdata / "settings.json").is_file()                     # chép settings app lần đầu
    assert cmd[cmd.index("--save-folder") + 1] == "D:\\Lib"
    assert "--foo" in cmd and "x.log" not in cmd
    assert Path(cmd[cmd.index("--log") + 1]).name.startswith("engine-native-pineline-v6-")


def test_native_data_override_and_prepended(tmp_path, monkeypatch):
    """engine.json không có --data → vẫn thêm --data riêng; HG_PINELINE_DATA ghi đè."""
    import json
    _env(monkeypatch, tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("HG_PINELINE_DATA", str(tmp_path / "PData"))
    e = _native(tmp_path / "Local" / "HongguoWinUI" / "current" / "engine")
    (e / "engine.json").write_text(json.dumps({"args": ["--log", "x.log"]}), encoding="utf-8")
    cmd = rpc._engine_cmd(e)
    assert cmd[cmd.index("--data") + 1] == str(tmp_path / "PData")
    assert Path(cmd[cmd.index("--log") + 1]).parent == tmp_path / "PData" / "logs"


def test_reap_machine_wide_spares_other_instance_engine(monkeypatch):
    """Dọn máy không được giết engine của V2/instance khác (log khác, cha còn sống)."""
    import os
    monkeypatch.setattr(rpc, "native_log_path",
                        lambda: rpc.Path(r"C:\x\logs\engine-native-pineline-v6-8806.log"))
    v2 = ["hongguo-engine.exe", "--log", r"C:\x\logs\engine-native-pineline.log"]
    mine = ["hongguo-engine.exe", "--log", r"C:\x\logs\engine-native-pineline-v6-8806.log"]
    me = os.getpid()
    alive_parent = os.getppid()
    assert not rpc._reapable_foreign(v2, alive_parent, me)
    assert not rpc._reapable_foreign(v2, me, me)          # sai log → không đụng, dù là con
    assert rpc._reapable_foreign(mine, me, me)
    assert not rpc._reapable_foreign(mine, alive_parent, me)   # của instance mình nhưng cha khác còn sống
    assert rpc._reapable_foreign(mine, 999_999_999, me)        # mồ côi thật
    java_v2 = ["java", "-cp", r"C:\HongguoWinUI\x.jar", "MainKt"]
    assert not rpc._reapable_foreign(java_v2, alive_parent, me)
