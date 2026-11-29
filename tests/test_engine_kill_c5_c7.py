"""C5 + C7 (2026-11-29)."""
import os
import subprocess
import sys
import time

import psutil
import pytest


def test_c5_kill_engine_tree_kills_grandchild():
    import server
    code = ("import subprocess,sys,time;"
            "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
            "print(p.pid,flush=True);time.sleep(60)")
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    gpid = int(proc.stdout.readline())
    try:
        server._kill_engine_tree(proc, "job-c5")
        proc.wait(timeout=10)
        t0 = time.time()
        while psutil.pid_exists(gpid) and time.time() - t0 < 5:
            try:
                if psutil.Process(gpid).status() == psutil.STATUS_ZOMBIE:
                    break
            except psutil.NoSuchProcess:
                break
            time.sleep(0.1)
        alive = psutil.pid_exists(gpid) and psutil.Process(gpid).status() != psutil.STATUS_ZOMBIE
        assert not alive, "tiến trình cháu (Demucs/ffmpeg) còn sống"
    finally:
        try:
            psutil.Process(gpid).kill()
        except psutil.NoSuchProcess:
            pass


def test_c7_demucs_gets_tqdm(tmp_path, monkeypatch):
    from engines import separate
    monkeypatch.setenv("TQDM_DISABLE", "1")
    seen = {}

    class _P:
        stdout = iter(())
        returncode = 1

        def wait(self, *a, **k):
            return 1

        def poll(self):
            return 1

    def fake_popen(cmd, **kw):
        seen["env"] = kw.get("env")
        return _P()
    monkeypatch.setattr(separate.subprocess, "Popen", fake_popen)
    from core.manifest import Manifest
    (tmp_path / "manifest.json").write_text("{}", encoding="utf-8")
    with pytest.raises(Exception):
        separate._run_demucs_on_file(tmp_path / "a.wav", tmp_path / "out", "cpu", tmp_path, Manifest(tmp_path))
    assert seen["env"] is not None and "TQDM_DISABLE" not in seen["env"]
