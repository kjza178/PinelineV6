"""F6 (2026-11-29): gộp job feeder — 1 phần copy lỗi → encode lại TẤT CẢ (không trộn copy + encode)."""
import shutil
import subprocess

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="cần ffmpeg")


def _vid(p, sec=2):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=size=160x90:rate=25:duration={sec}",
                    "-f", "lavfi", "-i", f"sine=duration={sec}", "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", "-shortest", str(p)], check=True)
    return p


def test_copy_failure_reencodes_all_parts(tmp_path, monkeypatch):
    import agents.agent_feeder as fd
    a, b = _vid(tmp_path / "a.mp4"), _vid(tmp_path / "b.mp4")
    real = subprocess.run
    seen = []

    class _Bad:
        returncode, stdout, stderr = 1, "", "giả lập lỗi"

    def fake(cmd, *k, **kw):
        if "mpegts" in cmd:                                # ép bỏ đường TS lossless
            return _Bad()
        out = cmd[-1]
        if "copy" in cmd and str(out).endswith("norm_0001.mp4"):
            return _Bad()                                  # phần 2 copy lỗi
        seen.append(("copy" if "-c:v" in cmd and cmd[cmd.index("-c:v") + 1] == "copy" else "enc", str(out)))
        return real(cmd, *k, **kw)
    monkeypatch.setattr(fd._hg(), "_pick_h264_encoder", lambda *a, **k: ["-c:v", "libx264", "-preset", "ultrafast"])
    monkeypatch.setattr(subprocess, "run", fake)
    r = fd._concat_videos_smart([a, b], tmp_path / "out.mp4")
    assert r["ok"], r
    assert r["parts_copied"] == 0 and r["parts_reencoded"] == 2       # trước: 1 copy + 1 encode
