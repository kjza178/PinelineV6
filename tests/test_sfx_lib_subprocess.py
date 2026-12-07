"""sfx_lib.run_subprocess phải gọi đúng file engines/sfx_lib.py (gốc repo không có sfx_lib.py)."""
from pathlib import Path

import engines.sfx_lib as sfx


class _P:
    def __init__(self, cmd, **kw):
        _P.cmd = cmd
        self.stdout = iter(["[sfx] sẵn sàng\n"])
        self.returncode = 0

    def wait(self, *a, **k):
        return 0

    def poll(self):
        return 0


def test_run_subprocess_targets_existing_script(tmp_path, monkeypatch):
    monkeypatch.setattr(sfx.subprocess, "Popen", _P)
    try:
        sfx.run_subprocess(tmp_path, tmp_path / "v.mp4", 10.0)
    except Exception:  # noqa: BLE001 — chỉ quan tâm lệnh đã dựng
        pass
    script = Path(_P.cmd[2])
    assert script.is_file(), script
    assert script.name == "sfx_lib.py" and script.parent.name == "engines"
