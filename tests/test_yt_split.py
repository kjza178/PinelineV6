"""Video quá giới hạn 12 h của YouTube → tự chia phần khi đăng (services/yt_split + auto_publisher, 2026-11-29).
Video thử ngắn (vài giây, ffmpeg tạo) + giới hạn mỗi phần thu nhỏ; upload YouTube giả."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from services import yt_split


def test_n_parts_and_plan():
    lim = 11.5 * 3600
    assert yt_split.n_parts_for(11 * 3600, limit_sec=lim) == 1
    assert yt_split.n_parts_for(13 * 3600, limit_sec=lim) == 2
    assert yt_split.n_parts_for(30 * 3600, limit_sec=lim) == 3
    assert yt_split.n_parts_for(3600, 300 * 1024 ** 3, limit_sec=lim) == 2          # > 256 GB cũng phải chia
    plan = yt_split.plan_cuts(13 * 3600, 2, find_cut=lambda t: t + 40)               # khoảng lặng gần → dời mốc
    assert [(p["start"], p["end"]) for p in plan] == [(0.0, 6.5 * 3600 + 40), (6.5 * 3600 + 40, 13 * 3600)]
    far = yt_split.plan_cuts(13 * 3600, 2, find_cut=lambda t: t + 999)             # lặng xa quá → giữ mốc đều
    assert far[0]["end"] == 6.5 * 3600


def test_part_titles_fit_youtube():
    assert yt_split.part_title("Thần Y Trở Lại", 1, 2) == "Thần Y Trở Lại (Phần 1/2)"
    assert yt_split.part_title("Thần Y | Phần 3", 2, 2) == "Thần Y | Phần 3 (2/2)"
    long = yt_split.part_title("x" * 120, 2, 3)
    assert len(long) <= 100 and long.endswith("(Phần 2/3)")
    d = yt_split.part_description("mô tả", 2, 2, ["https://youtu.be/a"])
    assert d.startswith("▶ Phần 2/2") and "Phần 1: https://youtu.be/a" in d and d.endswith("mô tả")


def test_disabled_never_splits(monkeypatch):
    monkeypatch.setenv("YT_AUTO_SPLIT", "0")
    assert yt_split.enabled() is False
    import agents.auto_publisher as ap
    assert ap._oversized_youtube_reasons({"duration_sec": 13 * 3600}, None)          # tắt → từ chối như cũ
    monkeypatch.setenv("YT_AUTO_SPLIT", "1")
    assert ap._oversized_youtube_reasons({"duration_sec": 13 * 3600}, None) == []    # bật → không từ chối


@pytest.fixture
def video(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.fail("cần ffmpeg để test cắt phần")
    v = tmp_path / "output.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000", "-t", "6", "-g", "5",
                    "-c:v", "libx264", "-c:a", "aac", "-shortest", str(v)], check=True)
    return v


def test_ensure_parts_cuts_and_reuses(tmp_path, video, monkeypatch):
    monkeypatch.setattr(yt_split, "max_part_sec", lambda: 2.5)
    wd = tmp_path / "job"
    wd.mkdir()
    parts = yt_split.ensure_parts(wd, video)
    assert len(parts) == 3 and all((wd / "yt_parts").joinpath(f"part_0{k}_of_03.mp4").is_file() for k in (1, 2, 3))
    assert parts[0]["start"] == 0.0 and parts[-1]["end"] == pytest.approx(6.0, abs=0.2) and video.is_file()
    from engines.split_parts import probe_duration
    assert sum(probe_duration(p["path"]) for p in parts) >= 5.5                   # không hụt đoạn nào
    mt = (wd / "yt_parts" / "part_01_of_03.mp4").stat().st_mtime_ns
    assert yt_split.ensure_parts(wd, video)[0]["path"] == parts[0]["path"]       # dùng lại, không cắt lại
    assert (wd / "yt_parts" / "part_01_of_03.mp4").stat().st_mtime_ns == mt
    yt_split.remove_parts(wd)
    assert not (wd / "yt_parts").exists()


def test_short_video_single_part(tmp_path, video):
    parts = yt_split.ensure_parts(tmp_path, video)
    assert parts == [{"part": 1, "total": 1, "start": 0.0, "end": parts[0]["end"], "path": str(video)}]
    assert not (tmp_path / "yt_parts").exists()


def test_upload_split_resumes_after_failure(tmp_path, video, monkeypatch):
    import agents.auto_publisher as ap
    monkeypatch.setattr(yt_split, "max_part_sec", lambda: 2.5)
    wd = tmp_path / "work" / "j1"
    wd.mkdir(parents=True)
    (wd / "manifest.json").write_text(json.dumps({"stages": {}}), encoding="utf-8")
    monkeypatch.setattr(ap, "_work_dir", lambda jid="": tmp_path / "work" / jid)
    monkeypatch.setattr(ap, "update_auto_state", lambda **k: {})
    monkeypatch.setattr(ap, "touch_active_locks", lambda: None)
    sent, fail_on = [], {"k": 2}

    def fake_upload(video_path, title, description, tags, **kw):
        k = len(sent) + 1
        if fail_on["k"] == k:
            fail_on["k"] = 0
            return {"ok": False, "error": "mạng rớt"}
        sent.append((title, description))
        return {"ok": True, "yt_url": f"https://youtu.be/v{k}", "video_id": f"v{k}"}
    monkeypatch.setattr(ap, "upload_to_youtube", fake_upload)
    parts = ap._upload_parts_for("j1", video)
    assert len(parts) == 3
    kw = dict(title="Phim Dài", desc="mô tả", tags=[], thumb_path=None, privacy="unlisted", publish_at=None,
              account_id="UC1", category_id="24")
    r1 = ap._upload_split("j1", parts, **kw)
    assert not r1["ok"] and "phần 2/3" in r1["error"] and [t for t, _ in sent] == ["Phim Dài (Phần 1/3)"]
    r2 = ap._upload_split("j1", parts, **kw)                                     # đăng lại: tiếp từ phần 2
    assert r2["ok"] and r2["part_urls"] == ["https://youtu.be/v1", "https://youtu.be/v2", "https://youtu.be/v3"]
    assert [t for t, _ in sent] == ["Phim Dài (Phần 1/3)", "Phim Dài (Phần 2/3)", "Phim Dài (Phần 3/3)"]
    assert "Phần 1: https://youtu.be/v1" in sent[2][1] and "Phần 2: https://youtu.be/v2" in sent[2][1]
    from services import yt_publish
    info = yt_publish.split_info(json.loads((wd / "manifest.json").read_text(encoding="utf-8")))
    assert info["part_urls"] == {"UC1": r2["part_urls"]}
