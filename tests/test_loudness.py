"""engines/loudness.py (loudnorm giới hạn theo đỉnh) + scripts/audio_ab_test.py (2026-12-02)."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from engines import loudness as L  # noqa: E402

SR = 48000
CONF = {"on": True, "target": -14.0, "tp": -1.5, "max_gr": 1.0}
need_ff = pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None, reason="cần ffmpeg")


def test_plan_capped_by_peak():
    pl = L.plan({"lufs": -22.0, "peak_db": -0.7, "p999_db": -1.0}, CONF)
    # muốn +8 dB, nhưng trần mẫu −2.5 + 1 dB limiter − (−1.0) = −0.5 dB
    assert pl["want_db"] == 8.0 and pl["room_db"] == -0.5 and pl["gain_db"] == -0.5
    assert pl["capped_by_peak"] and "GIỚI HẠN THEO ĐỈNH" in L.describe(pl)


def test_plan_uncapped_when_peaks_low():
    pl = L.plan({"lufs": -20.0, "peak_db": -12.0, "p999_db": -12.0}, CONF)
    assert pl["gain_db"] == 6.0 and not pl["capped_by_peak"] and pl["out_lufs_est"] == -14.0


def test_plan_clamps_and_skip():
    assert L.plan({"lufs": -60.0, "peak_db": -40.0, "p999_db": -40.0}, CONF)["gain_db"] == L.GAIN_MAX
    assert L.plan({"lufs": 0.0, "peak_db": -1.0, "p999_db": -1.0}, CONF)["gain_db"] == L.GAIN_MIN
    sk = L.plan({"lufs": -14.1, "peak_db": -6.0, "p999_db": -6.0}, CONF)
    assert sk["skip"]


def test_config_from_keys(monkeypatch):
    vals = {"RENDER_LOUDNORM": "1", "RENDER_LOUDNORM_I": "-16", "RENDER_LOUDNORM_TP": "0", "RENDER_LOUDNORM_MAX_GR": "9"}
    monkeypatch.setattr("core.config.get", lambda k, d=None: vals.get(k, d))
    c = L.config()
    assert c == {"on": True, "target": -16.0, "tp": -0.5, "max_gr": 3.0}      # TP ≤ −0.5, MAX_GR ≤ 3
    vals["RENDER_LOUDNORM"] = "0"
    assert L.signature(L.config()) == {"v": 1, "on": False}


def _speechy(sec=10, seed=2):
    rng = np.random.default_rng(seed)
    t = np.arange(sec * SR) / SR
    syl = (t * 4.5).astype(int)
    ph = (t * 4.5) % 1.0
    env = np.where(ph < 0.02, ph / 0.02, np.exp(-(ph - 0.02) * 6)) * rng.uniform(0.3, 1.0, syl.max() + 1)[syl]
    x = env * (np.sin(2 * np.pi * 150 * t) + 0.5 * np.sin(2 * np.pi * 450 * t) + 0.3 * np.sin(2 * np.pi * 1200 * t))
    return (x / np.abs(x).max()).astype(np.float32)


@need_ff
def test_normalize_respects_peak_ceiling(tmp_path):
    import audio_diag as A
    x = _speechy()
    sf.write(tmp_path / "quiet.wav", np.stack([x * 0.1] * 2, 1), SR, subtype="PCM_24")   # đỉnh −20 dBFS
    sf.write(tmp_path / "hot.wav", np.stack([x * 0.95] * 2, 1), SR, subtype="PCM_24")    # đỉnh −0.4 dBFS
    q = L.normalize(tmp_path / "quiet.wav", tmp_path / "q.wav", CONF)
    h = L.normalize(tmp_path / "hot.wav", tmp_path / "h.wav", CONF)
    assert q["applied"] and q["gain_db"] > 5 and not q["capped_by_peak"]
    assert h["capped_by_peak"] and h["gain_db"] < 1
    for src, f in (("quiet.wav", "q.wav"), ("hot.wav", "h.wav")):
        r = A.analyze(tmp_path / f)
        assert r["sample_peak_dbfs"] <= -2.4 and r["mau_cat_cung"] == 0
        # limiter chỉ chặn ≤ 1 dB trên 0.1 % khối to nhất → «sát trần» không tăng vọt như kiểu tăng thẳng (≈ +20 %)
        assert r["pct_bi_limiter_de"] - A.analyze(tmp_path / src)["pct_bi_limiter_de"] < 8


@need_ff
def test_render_mix_signature_has_loudness():
    from engines import render as R
    src = (ROOT / "engines" / "render.py").read_text(encoding="utf-8")
    assert 'sig["loudness"] = _loudness.signature(loud_conf)' in src and "_loudness.normalize(tmp" in src
    assert R._loudness is L


def test_pick_window_densest(tmp_path):
    import audio_ab_test as T
    rows = [{"start": s, "end": s + 2} for s in (5, 300, 303, 306, 309, 312, 900)]
    (tmp_path / "tts_fit.json").write_text(json.dumps(rows), encoding="utf-8")
    assert 290 <= T.pick_window(tmp_path, 30) <= 300
    assert T.pick_window(tmp_path / "none", 30) == 0.0


@need_ff
def test_ab_run_on_fake_job(tmp_path):
    import audio_ab_test as T
    wd = tmp_path / "job"
    wd.mkdir()
    x = _speechy(12)
    sf.write(wd / "dub_fit.wav", x * 0.9, SR, subtype="PCM_24")
    bg = np.sin(2 * np.pi * 110 * np.arange(12 * SR) / SR).astype(np.float32) * 0.4
    sf.write(tmp_path / "bg.wav", np.stack([bg, bg], 1), SR)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x64:r=5:d=12",
                    "-i", str(tmp_path / "bg.wav"), "-shortest", "-c:v", "libx264", "-c:a", "aac",
                    str(wd / "source.mp4")], check=True)
    (wd / "tts_fit.json").write_text(json.dumps([{"start": 1, "end": 9}]), encoding="utf-8")
    (wd / "manifest.json").write_text(json.dumps({"queue_opts": {"audio_mode": "duck"}}), encoding="utf-8")
    before = sorted(p.name for p in wd.iterdir())
    out = tmp_path / "ab"
    res = T.run(wd, out, dur=8)
    assert [r["ban"] for r in res] == ["0_tron_tho", "1_cu_kieu_V2", "2_moi", "3_moi_to_hon", "4_moi_giong_nhanh", "5_giong_nguyen", "6_giong_ro"]
    for r in res:
        assert (out / f"{r['ban']}.wav").is_file() and (out / f"{r['ban']}.m4a").is_file()
    assert "Sát trần" in (out / "report.txt").read_text(encoding="utf-8")
    assert sorted(p.name for p in wd.iterdir()) == before          # không ghi gì vào job


def test_main_without_job_picks_latest(tmp_path, monkeypatch):
    import audio_ab_test as T
    root = tmp_path / "work"
    for name, t in (("old_job", 100), ("new_job", 200), ("no_dub", 300)):
        (root / name).mkdir(parents=True)
        if name != "no_dub":
            f = root / name / "dub_fit.wav"
            f.write_bytes(b"x")
            import os
            os.utime(f, (t, t))
    monkeypatch.setattr(T, "work_roots", lambda: [root])
    assert [d.name for d in T.candidate_jobs()] == ["new_job", "old_job"]
    assert T.resolve_job("old") == root / "old_job" and T.resolve_job("job") is None
    seen = {}
    monkeypatch.setattr(T, "run", lambda wd, out, *a, **k: seen.setdefault("wd", wd))
    assert T.main([]) == 0 and seen["wd"] == root / "new_job"
    assert T.main(["--list"]) == 0
    assert T.main(["khong_co"]) == 1


def test_voice_fx_key(monkeypatch):
    from engines import render as R
    for mode, want in (("off", "anull"), ("light", "highpass=f=75"), ("", R.VOICE_FX["full"]), ("xyz", R.VOICE_FX["full"])):
        monkeypatch.setattr(R, "cfg", lambda k, d=None, _m=mode: _m if k == "RENDER_VOICE_FX" else d)
        assert R.voice_fx_chain() == want


def test_demucs_model_keys(monkeypatch):
    from engines import separate as S
    vals = {}
    monkeypatch.setattr("core.config.get", lambda k, d=None: vals.get(k, d))
    monkeypatch.delenv("DEMUCS_MODEL", raising=False)
    monkeypatch.delenv("DEMUCS_SHIFTS", raising=False)
    assert S.demucs_model() == ("htdemucs", 1)                     # mặc định như cũ
    vals.update(DEMUCS_MODEL="htdemucs_ft", DEMUCS_SHIFTS="3")
    assert S.demucs_model() == ("htdemucs_ft", 3)
    vals.update(DEMUCS_MODEL="bậy", DEMUCS_SHIFTS="99")
    assert S.demucs_model() == ("htdemucs", 5)


def test_audio_bitrate_key(monkeypatch):
    from engines import loudness as L
    for raw, want in [("", "384k"), (None, "384k"), ("320k", "320k"), ("256", "256k"),
                      ("64k", "128k"), ("999k", "512k"), ("abc", "384k")]:
        monkeypatch.setattr("core.config.get", lambda k, d=None, _r=raw: _r if k == "RENDER_AUDIO_BITRATE" else d)
        assert L.audio_bitrate() == want, raw
    a = L.aac_args("384k")
    assert a[a.index("-c:a") + 1] == "aac" and a[a.index("-profile:a") + 1] == "aac_low"
    assert a[a.index("-ar") + 1] == "48000" and a[a.index("-ac") + 1] == "2"


def test_aac_args_encode_real(tmp_path):
    """ffmpeg chấp nhận đúng bộ tham số; ra AAC-LC 48 kHz stereo."""
    import subprocess
    from engines import loudness as L
    out = tmp_path / "o.m4a"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=1:sample_rate=24000",
                    *L.aac_args("384k"), str(out)], check=True)
    info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,profile,sample_rate,channels",
                           "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout.strip()
    assert info.split(",")[:4] == ["aac", "LC", "48000", "2"], info
