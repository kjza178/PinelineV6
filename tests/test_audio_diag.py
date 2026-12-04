"""scripts/audio_diag.py + duck mềm trong render (2026-12-02, điều tra «render xong âm thanh rè»)."""
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                                reason="cần ffmpeg/ffprobe")

SR = 48000


def _speechy(sec=12, seed=1):
    rng = np.random.default_rng(seed)
    t = np.arange(sec * SR) / SR
    ph = (t * 4.5) % 1.0
    syl = (t * 4.5).astype(int)                                          # mỗi âm tiết một độ to ngẫu nhiên
    env = np.where(ph < 0.02, ph / 0.02, np.exp(-(ph - 0.02) * 6)) * rng.uniform(0.3, 1.0, syl.max() + 1)[syl]
    x = env * (np.sin(2 * np.pi * 150 * t) + 0.5 * np.sin(2 * np.pi * 450 * t) + 0.3 * np.sin(2 * np.pi * 1200 * t))
    return (x / np.abs(x).max()).astype(np.float32)


def test_clean_vs_limited_vs_clipped(tmp_path):
    import audio_diag
    x = _speechy()
    sf.write(tmp_path / "clean.wav", x * 0.95, SR, subtype="FLOAT")
    sf.write(tmp_path / "clip.wav", np.clip(x * 2.0, -1, 1), SR, subtype="PCM_16")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp_path / "clean.wav"), "-af",
                    "volume=8dB,alimiter=limit=0.841:attack=5:release=80:level=0", "-c:a", "pcm_f32le",
                    str(tmp_path / "lim.wav")], check=True)
    clean = audio_diag.analyze(tmp_path / "clean.wav")
    lim = audio_diag.analyze(tmp_path / "lim.wav")
    clip = audio_diag.analyze(tmp_path / "clip.wav")
    assert clean["mau_cat_cung"] == 0 and clean["pct_bi_limiter_de"] < audio_diag.PINNED_WARN
    assert lim["mau_cat_cung"] == 0 and lim["pct_bi_limiter_de"] >= audio_diag.PINNED_BAD
    assert clip["mau_cat_cung"] > 0 or clip["doan_dinh_phang"] > 20
    assert not any(v.startswith(("CẮT", "Đỉnh dồn")) for v in audio_diag.verdict(clean))
    # bước đầu tiên hỏng là nơi báo
    assert audio_diag.stage_summary([clean, lim, clip]).endswith("lim.wav")


def test_mono_peak_not_attenuated(tmp_path):
    import audio_diag
    sf.write(tmp_path / "dub_fit.wav", _speechy() * 0.9, SR, subtype="PCM_24")
    r = audio_diag.analyze(tmp_path / "dub_fit.wav")
    assert abs(r["sample_peak_dbfs"] - 20 * np.log10(0.9)) < 0.1      # không bị hạ −3 dB do upmix


def test_main_reads_job_dir(tmp_path, capsys):
    import audio_diag
    sf.write(tmp_path / "mixed_audio.wav", np.stack([_speechy() * 0.5] * 2, 1), SR, subtype="PCM_24")
    assert audio_diag.main([str(tmp_path), "--json"]) == 0
    assert "mixed_audio.wav" in capsys.readouterr().out
    assert audio_diag.main([str(tmp_path / "khong_co")]) == 2


def test_duck_is_soft(tmp_path, monkeypatch):
    """duck / duck_bgm: attack ≥ 20 ms + knee — attack 5 ms làm nền giật & méo theo cao độ giọng."""
    from engines import render as R
    sf.write(tmp_path / "bgm.wav", np.zeros((SR, 2), np.float32), SR)
    monkeypatch.setattr(R, "pick_bgm", lambda job_key=None: tmp_path / "bgm.wav")
    dub = tmp_path / "dub_fit.wav"
    sf.write(dub, np.zeros(SR, np.float32), SR)
    for mode in ("duck", "duck_bgm"):
        af, _ = R._build_audio_filter([], tmp_path, dub, tmp_path / "nv.wav", tmp_path / "v.wav", mode, 0.25, 0.28)
        assert R.DUCK_SC in af
        assert "attack=5:" not in af.split("sidechaincompress")[1].split("[")[0]
    assert "attack=25" in R.DUCK_SC and "knee=" in R.DUCK_SC


def test_scan_clips_finds_bad_sentences(tmp_path):
    import json
    import audio_diag
    rng = np.random.default_rng(0)
    clean = _speechy(3, seed=5) * 0.5
    f = int(SR * 0.03)
    clean[:f] *= np.linspace(0, 1, f)
    clean[-f:] *= np.linspace(1, 0, f)
    bad = {"6": np.clip(clean * 4, -1, 1),                                                   # cắt đỉnh
           "7": clean + np.where(np.abs(clean) > 0.05, rng.standard_normal(len(clean)) * 0.15, 0),  # nhám
           "8": np.r_[clean[:-SR // 10], np.full(SR // 10, 0.3, np.float32)]}                # đuôi cụt (dừng giữa âm)
    (tmp_path / "tts").mkdir()
    rows, t = [], 0.0
    for i in range(9):
        a = bad.get(str(i), clean).astype(np.float32)
        p = tmp_path / "tts" / f"seg_{i:04d}.wav"
        sf.write(p, a, SR, subtype="PCM_16")
        rows.append({"i": i, "start": t, "end": t + 3, "audio": f"Z:/may_khac/tts/seg_{i:04d}.wav", "vi": f"câu {i}"})
        t += 3.5
    (tmp_path / "tts.json").write_text(json.dumps(rows), encoding="utf-8")
    (tmp_path / "tts_fit.json").write_text(json.dumps(rows), encoding="utf-8")
    r = audio_diag.scan_clips(tmp_path)
    got = {b["i"]: " ".join(b["ly_do"]) for b in r["bad"]}
    assert r["n"] == 9 and set(got) == {6, 7, 8}
    assert "cắt đỉnh" in got[6] and "nhám" in got[7] and "đuôi cụt" in got[8]
    assert audio_diag.stage_summary([], r).startswith("Rè/vỡ từ TTS: 2 câu")
    assert audio_diag.sentence_at(tmp_path, "0:00:25") == "câu 7: câu 7"


def test_edge_fades_long_on_abrupt_tail():
    from engines.assemble import _edge_fades
    x = np.ones(SR, np.float32) * 0.3
    y = _edge_fades(x.copy(), SR)
    assert y[0] == 0 and y[-1] == 0
    assert y[-int(SR * 0.02)] < 0.3 * 0.9          # đuôi cụt → fade 25 ms (6 ms thì chỗ này còn nguyên 0.3)
    z = np.r_[np.ones(SR, np.float32) * 0.3, np.zeros(SR // 50, np.float32)]   # đã tắt (20 ms lặng) → fade 6 ms
    w = _edge_fades(z.copy(), SR)
    assert abs(w[SR - 10] - 0.3) < 1e-6                                       # tiếng không bị fade


def test_source_stage_blamed_first(tmp_path):
    import audio_diag
    src = {"file": "source.mp4", "nguon": True, "mau_cat_cung": 50, "doan_dinh_phang": 0, "pct_bi_limiter_de": 3.0}
    mix = {"file": "mixed_audio.wav", "mau_cat_cung": 0, "doan_dinh_phang": 0, "pct_bi_limiter_de": 20.0}
    assert audio_diag.stage_summary([src, mix]).startswith("Rè CÓ SẴN trong tiếng gốc")
    assert audio_diag.stage_summary([dict(src, mau_cat_cung=0), mix]) == "Rè bắt đầu ở: mixed_audio.wav"
