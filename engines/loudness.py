"""engines/loudness.py — chuẩn hoá độ to bản trộn, GIỚI HẠN THEO ĐỈNH (2026-12-02).

Vì sao (docs/fixes/2026-12-02-render-audio-re.md): kiểu V2 cũ tăng thẳng tới −14 LUFS (+5–8 dB) rồi alimiter
chặn → limiter đè ~20 % thời gian = RÈ. Ở đây mức tăng bị chặn bởi ĐỈNH của bản trộn:

    gain = min( đích_LUFS − I ,  trần_mẫu + MAX_GR − đỉnh_p99.9 )      kẹp [−6, +10] dB

  - đỉnh_p99.9: phân vị 99.9 của đỉnh khối 50 ms (một cú gõ lẻ không kéo cả phim nhỏ đi);
  - trần_mẫu = TP_đích − 1 dB: alimiter chặn đỉnh MẪU, đỉnh thật vọt thêm ~1 dB (đo: «−1.5 dBTP» ra −0.5);
  - MAX_GR: limiter chỉ được chặn tối đa ngần này dB trên 0.1 % khối to nhất (mặc định 1.0).
→ Bản trộn đỉnh cao/độ to thấp sẽ KHÔNG đạt −14 LUFS: thà nhỏ hơn một chút còn hơn rè. Muốn to hơn mà sạch:
tăng giọng (RENDER_DUB_VOL) / giảm nền — `scripts/audio_diag.py` cho biết đang thiếu bao nhiêu.

Khoá pineline.config.json (cùng tên V2): RENDER_LOUDNORM (1/0), RENDER_LOUDNORM_I (−14), RENDER_LOUDNORM_TP (−1.5),
RENDER_LOUDNORM_MAX_GR (1.0, kẹp 0–3).

Encode cuối (2026-12-03): `aac_args()` — AAC-LC 48 kHz stereo, bitrate RENDER_AUDIO_BITRATE (mặc định 384k,
khuyến nghị YouTube cho stereo; kẹp 128k–512k). Trước đây 128k (video 2M) / 192k.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path

import numpy as np

BLOCK_SEC = 0.05
PEAK_PCT = 99.9
GAIN_MIN, GAIN_MAX = -6.0, 10.0
SKIP_DB = 0.3                         # |gain| nhỏ hơn → giữ nguyên file (không thêm pass)
TP_MARGIN_DB = 1.0


AUDIO_BITRATE_DEFAULT = "384k"
AUDIO_BITRATE_MIN, AUDIO_BITRATE_MAX = 128, 512


def audio_bitrate() -> str:
    """RENDER_AUDIO_BITRATE: "384k" | "320" | 256… → "<n>k" kẹp 128–512. Sai/trống → 384k (có log)."""
    from core.config import get as cfg
    raw = str(cfg("RENDER_AUDIO_BITRATE", "") or "").strip().lower()
    if not raw:
        return AUDIO_BITRATE_DEFAULT
    m = re.fullmatch(r"(\d+)\s*k?", raw)
    if not m:
        print(f"[loudness] RENDER_AUDIO_BITRATE={raw!r} không hợp lệ → {AUDIO_BITRATE_DEFAULT}", flush=True)
        return AUDIO_BITRATE_DEFAULT
    n = min(AUDIO_BITRATE_MAX, max(AUDIO_BITRATE_MIN, int(m.group(1))))
    return f"{n}k"


def aac_args(abit: str | None = None) -> list[str]:
    """Tham số encode audio cuối cho MP4 (một nguồn cho render + tách part)."""
    return ["-c:a", "aac", "-profile:a", "aac_low", "-b:a", abit or audio_bitrate(),
            "-ar", "48000", "-ac", "2"]


def _num(key: str, default: float) -> float:
    from core.config import get as cfg
    raw = cfg(key, "")
    try:
        return float(raw) if str(raw).strip() else default
    except (TypeError, ValueError):
        print(f"[loudness] {key}={raw!r} không phải số → dùng {default}", flush=True)
        return default


def config() -> dict:
    from core.config import get as cfg
    on = str(cfg("RENDER_LOUDNORM", "1") or "1").strip().lower() not in ("0", "off", "false", "no")
    return {"on": on, "target": _num("RENDER_LOUDNORM_I", -14.0),
            "tp": min(-0.5, _num("RENDER_LOUDNORM_TP", -1.5)),
            "max_gr": max(0.0, min(3.0, _num("RENDER_LOUDNORM_MAX_GR", 1.0)))}


def measure(path: Path) -> dict:
    """I (LUFS, ffmpeg ebur128) + đỉnh mẫu tối đa + phân vị 99.9 đỉnh khối 50 ms (đọc từng khối, không ngốn RAM)."""
    import soundfile as sf
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(path), "-vn",
                        "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr or "")
    lufs = float(found[-1]) if found else None
    if r.returncode != 0 or lufs is None:
        raise RuntimeError(f"đo LUFS {Path(path).name} lỗi: {(r.stderr or '').strip()[-300:]}")
    info = sf.info(str(path))
    blk = max(1, int(info.samplerate * BLOCK_SEC))
    peaks: list[np.ndarray] = []
    for a in sf.blocks(str(path), blocksize=blk * 400, dtype="float32", always_2d=True):
        m = np.abs(a).max(1)
        k = len(m) // blk
        if k:
            peaks.append(m[: k * blk].reshape(k, blk).max(1))
        if len(m) > k * blk:
            peaks.append(np.array([m[k * blk:].max()], dtype=np.float32))
    p = np.concatenate(peaks) if peaks else np.zeros(1, np.float32)
    db = lambda v: 20 * math.log10(max(float(v), 1e-9))  # noqa: E731
    loud = p[p > 10 ** (-40 / 20)]
    return {"lufs": lufs, "peak_db": round(db(p.max()), 2),
            "p999_db": round(db(np.percentile(loud if len(loud) else p, PEAK_PCT)), 2)}


def plan(meas: dict, conf: dict | None = None) -> dict:
    conf = conf or config()
    ceil_db = conf["tp"] - TP_MARGIN_DB
    want = conf["target"] - meas["lufs"]
    room = ceil_db + conf["max_gr"] - meas["p999_db"]
    gain = max(GAIN_MIN, min(GAIN_MAX, min(want, room)))
    capped = room < min(want, GAIN_MAX)
    return {**meas, "target": conf["target"], "tp": conf["tp"], "max_gr": conf["max_gr"],
            "ceil_db": round(ceil_db, 2), "want_db": round(want, 2), "room_db": round(room, 2),
            "gain_db": round(gain, 2), "capped_by_peak": capped,
            "out_lufs_est": round(meas["lufs"] + gain, 1), "skip": abs(gain) < SKIP_DB and meas["peak_db"] <= ceil_db}


def af(pl: dict) -> str:
    lim = 10 ** (pl["ceil_db"] / 20)
    return f"volume={pl['gain_db']:.2f}dB,alimiter=limit={lim:.4f}:attack=5:release=80:level=0"


def describe(pl: dict) -> str:
    s = (f"độ to {pl['lufs']:.1f} LUFS, đỉnh p99.9 {pl['p999_db']:+.1f} dBFS → gain {pl['gain_db']:+.1f} dB "
         f"(≈ {pl['out_lufs_est']:.1f} LUFS, trần {pl['ceil_db']:.1f} dBFS)")
    if pl["capped_by_peak"]:
        s += (f" · GIỚI HẠN THEO ĐỈNH: muốn {pl['want_db']:+.1f} dB nhưng chỉ còn chỗ {pl['room_db']:+.1f} dB"
              f" — muốn to hơn mà không rè: tăng RENDER_DUB_VOL / giảm nền")
    return s


def normalize(src: Path, dst: Path, conf: dict | None = None) -> dict:
    """Đo src → ghi dst (pcm_s24le 48 kHz) đã chuẩn hoá. Trả plan (+ "applied"). skip → dst không được tạo."""
    conf = conf or config()
    pl = plan(measure(src), conf)
    if pl["skip"]:
        return {**pl, "applied": False}
    r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(src),
                        "-af", af(pl), "-c:a", "pcm_s24le", "-ar", "48000", "-rf64", "auto", str(dst)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"chuẩn hoá độ to lỗi: {(r.stderr or '').strip()[-300:]}")
    return {**pl, "applied": True}


def signature(conf: dict | None = None) -> dict:
    """Đưa vào chữ ký bản trộn: đổi cấu hình → trộn lại."""
    c = conf or config()
    return {"v": 1, **c} if c["on"] else {"v": 1, "on": False}


def write_report(path: Path, pl: dict) -> None:
    try:
        path.write_text(json.dumps(pl, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as e:
        print(f"[loudness] không ghi được {path.name}: {e}", flush=True)
