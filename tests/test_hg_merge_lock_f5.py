"""F5 (2026-11-29): hai hàng gộp không gộp cùng 1 bộ một lúc (khoá theo thư mục)."""
import threading


def test_second_merge_of_same_folder_refused(tmp_path, monkeypatch):
    import agents.hongguo_bridge as hg
    folder = tmp_path / "BoA"
    folder.mkdir()
    started, release = threading.Event(), threading.Event()

    def slow(f, on_pct=None):
        started.set()
        release.wait(5)
        return {"ok": True}
    monkeypatch.setattr(hg, "_merge_series_copy", slow)
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("a", hg.merge_series_copy(folder)))
    t.start()
    assert started.wait(5)
    r2 = hg.merge_series_normalized(folder)
    release.set()
    t.join()
    assert out["a"]["ok"] and not r2["ok"] and "đang được gộp" in r2["error"]
    monkeypatch.setattr(hg, "_merge_series_normalized", lambda f, p=None, w=None: {"ok": True})
    assert hg.merge_series_normalized(folder)["ok"]            # xong lượt trước → gộp được


def test_f9_ffmpeg_timeout_returns_error(monkeypatch):
    import subprocess

    import agents.hongguo_bridge as hg
    monkeypatch.setenv("HG_MERGE_TIMEOUT_SEC", "1")

    def slow(*a, **k):
        raise subprocess.TimeoutExpired(a[0], k.get("timeout"))
    monkeypatch.setattr(hg.subprocess, "run", slow)
    r = hg._run_ff(["ffmpeg", "-i", "x"])
    assert r.returncode != 0 and "quá" in r.stderr


def test_f9_preflight_lock_unlink_error_does_not_spin(tmp_path, monkeypatch):
    import os
    import time

    from engines import source_preflight as sp
    lk = sp._Lock(tmp_path, wait_sec=0.6)
    lk.p.write_text(str(os.getpid() + 999999), encoding="utf-8")       # khoá mồ côi
    monkeypatch.setattr(sp, "_lock_owner_dead", lambda p: True)
    calls = {"n": 0}
    real_unlink = type(lk.p).unlink

    def bad_unlink(self, *a, **k):
        if self == lk.p:
            calls["n"] += 1
            raise PermissionError("đang bị mở")
        return real_unlink(self, *a, **k)
    monkeypatch.setattr(type(lk.p), "unlink", bad_unlink)
    t0 = time.time()
    try:
        lk.__enter__()
    except TimeoutError:
        pass
    assert calls["n"] < 10 and time.time() - t0 >= 0.5      # trước: hàng nghìn lần / giây
