"""bughunt 2026-11-29 A6/C9: ghép bản Full nguyên tử — file dở không bao giờ thành output.mp4 / «Full OK»."""
from __future__ import annotations

import json
import subprocess

import pytest

from engines import split_parts as sp


def _vid(p):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=64x36:rate=5",
                    "-t", "2", "-c:v", "libx264", str(p)], check=True)
    return p


def test_merge_writes_atomically_and_keeps_old_on_failure(tmp_path, monkeypatch):
    a, b = _vid(tmp_path / "a.mp4"), _vid(tmp_path / "b.mp4")
    out = tmp_path / "output.mp4"
    out.write_bytes(b"BAN CU")
    real_run = subprocess.run

    def broken(cmd, **kw):                                  # ffmpeg chết giữa chừng: ghi dở rồi lỗi
        target = cmd[-1]
        with open(target, "wb") as f:
            f.write(b"x" * 2_000_000)
        return subprocess.CompletedProcess(cmd, 1, "", "killed")
    monkeypatch.setattr(sp.subprocess, "run", broken)
    with pytest.raises(RuntimeError):
        sp.merge_parts_to_full([a, b], out)
    assert out.read_bytes() == b"BAN CU"                    # bản cũ còn nguyên, không bị file dở đè
    assert not list(tmp_path.glob("*.partial.mp4"))
    monkeypatch.setattr(sp.subprocess, "run", real_run)
    sp.merge_parts_to_full([a, b], out)
    assert sp.probe_duration(out) == pytest.approx(4.0, abs=0.5)


def test_parent_full_ok_requires_merged_status(tmp_path, monkeypatch):
    import server
    wd = tmp_path / "p"
    wd.mkdir()
    (wd / "output.mp4").write_bytes(b"x" * 2_000_000)       # file dở của bản cũ (ghi thẳng)
    (wd / "manifest.json").write_text(json.dumps({"stages": {}, "split_info": {"sub_job_ids": ["p_p01", "p_p02"]}}),
                                      encoding="utf-8")
    assert server._parent_full_output_ok(wd, ["p_p01", "p_p02"]) is False
    (wd / "manifest.json").write_text(json.dumps({"stages": {}, "split_info": {"sub_job_ids": ["p_p01", "p_p02"],
                                                                                "status": "merged"}}), encoding="utf-8")
    assert server._parent_full_output_ok(wd, ["p_p01", "p_p02"]) is True
