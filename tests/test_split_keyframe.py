"""C2 (2026-11-29): chia part bằng `-ss … -c copy` lùi về keyframe → part sau bắt đầu sớm hơn mốc → bản Full lặp vài
giây ở chỗ nối, mốc ASR part sau lệch. Nay mốc cắt dời về đúng keyframe, `start` của part = thời điểm thật."""
import json
import shutil
import subprocess

import pytest

from engines import split_parts as sp

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="cần ffmpeg")


def _video(tmp_path, sec=60, gop_s=10):
    p = tmp_path / "src.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc=size=160x90:rate=25:duration={sec}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={sec}",
        "-c:v", "libx264", "-preset", "ultrafast", "-g", str(25 * gop_s), "-keyint_min", str(25 * gop_s),
        "-sc_threshold", "0", "-c:a", "aac", "-shortest", str(p),
    ], check=True)
    return p


def _vdur(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration",
                        "-of", "json", str(p)], capture_output=True, text=True)
    return float(json.loads(r.stdout)["streams"][0]["duration"])


def test_snap_to_keyframe(tmp_path):
    v = _video(tmp_path)
    assert sp.snap_to_keyframe(v, 33.0) == pytest.approx(30.0, abs=0.05)
    assert sp.snap_to_keyframe(v, 30.0) == pytest.approx(30.0, abs=0.05)


def test_split_parts_no_overlap(tmp_path, monkeypatch):
    v = _video(tmp_path)
    monkeypatch.setattr(sp, "calculate_part_plan", lambda total, th=None: [(0.0, 33.0), (33.0, total)])
    monkeypatch.setattr(sp, "find_best_cut_point", lambda *a, **k: 33.0)
    monkeypatch.setattr(sp, "assert_enough_space_for_split", lambda *a, **k: None)
    res = sp.split_video_to_parts(v, tmp_path / "parts")
    parts = res if isinstance(res, list) else res.get("parts")
    d1, d2 = _vdur(parts[0]["file"]), _vdur(parts[1]["file"])
    # tổng thời lượng part = nguồn (không lặp đoạn nào)
    assert d1 + d2 == pytest.approx(60.0, abs=0.2)
    # mốc start của part 2 = thời điểm thật part 2 bắt đầu trong nguồn
    assert parts[1]["start"] == pytest.approx(60.0 - d2, abs=0.1)
    assert parts[0]["end"] == pytest.approx(parts[1]["start"], abs=0.001)
