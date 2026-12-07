"""C2 (2026-11-29): chia part bằng `-ss … -c copy` lùi về keyframe → part sau bắt đầu sớm hơn mốc → bản Full lặp vài
giây ở chỗ nối, mốc ASR part sau lệch. Nay mốc cắt dời về đúng keyframe, `start` của part = thời điểm thật."""
import json
import shutil
import subprocess

import pytest

from engines import split_parts as sp

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="cần ffmpeg")


def _video(tmp_path, sec=60, gop_s=10, ext="mp4", rate="25", preset="ultrafast"):
    p = tmp_path / f"src.{ext}"
    g = str(int(round(float(eval(rate)) * gop_s)))
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc=size=160x90:rate={rate}:duration={sec}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={sec}",
        "-c:v", "libx264", "-preset", preset, "-g", g, "-keyint_min", g,
        "-sc_threshold", "0", "-c:a", "aac", "-shortest", str(p),
    ], check=True)
    return p


def _vdur(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration",
                        "-of", "json", str(p)], capture_output=True, text=True)
    st = json.loads(r.stdout)["streams"][0]
    if "duration" in st:
        return float(st["duration"])
    return sp.probe_duration(p)            # MKV: không có duration ở stream → thời lượng container


def test_snap_to_keyframe(tmp_path):
    v = _video(tmp_path)
    k = sp.snap_to_keyframe(v, 33.0)
    assert k == pytest.approx(30.0, abs=0.05) and k >= 30.0            # review R2: không làm tròn xuống dưới PTS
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


@pytest.mark.parametrize("ext,rate", [("mkv", "24000/1001"), ("mp4", "24000/1001")])
def test_split_bframes_fractional_fps_no_overlap(tmp_path, monkeypatch, ext, rate):
    """Review R2/R3: fps phân số + B-frame (preset medium) + MKV — tổng part = nguồn, start part 2 đúng."""
    v = _video(tmp_path, sec=40, gop_s=4, ext=ext, rate=rate, preset="medium")
    monkeypatch.setattr(sp, "calculate_part_plan", lambda total, th=None: [(0.0, 21.0), (21.0, total)])
    monkeypatch.setattr(sp, "find_best_cut_point", lambda *a, **k: 21.0)
    monkeypatch.setattr(sp, "assert_enough_space_for_split", lambda *a, **k: None)
    res = sp.split_video_to_parts(v, tmp_path / "parts")
    parts = res if isinstance(res, list) else res.get("parts")
    d1, d2 = _vdur(parts[0]["file"]), _vdur(parts[1]["file"])
    assert d1 + d2 == pytest.approx(_vdur(v), abs=0.15)
    assert parts[1]["start"] == pytest.approx(d1, abs=0.1)
