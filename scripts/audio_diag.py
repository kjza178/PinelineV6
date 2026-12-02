"""audio_diag.py — tìm xem tiếng RÈ/VỠ sinh ra ở bước nào của job (2026-12-02).

Chạy:  python scripts/audio_diag.py <thư mục job> [--top 8]
       (chạy được cho job của V2/V4/V5/V6 — cùng tên file; chỉ ĐỌC, không ghi gì vào job)

Đo lần lượt các bước có trong job:
  dub_fit.wav (giọng Việt đã ghép) → mixed_audio.wav (trộn nền + duck + limiter) → output*.mp4 (bản cuối)
Mỗi file: độ to (LUFS), đỉnh thật (dBTP), đỉnh mẫu, số mẫu CẮT CỨNG (|x| ≥ 0.999 hoặc đỉnh bằng phẳng ≥ 3 mẫu),
và «% thời gian bị limiter đè» (khối 50 ms có đỉnh dồn sát trần của file — dấu hiệu limiter làm việc liên tục
= méo/rè), kèm các mốc giây tệ nhất để mở nghe.
Đọc kết luận: bước ĐẦU TIÊN có cắt cứng / bị đè nhiều là nơi sinh ra rè.

Thêm (2026-12-02): soi TỪNG CÂU TTS (tts.json) — rè/vỡ «ở một số đoạn» thường do vài câu TTS lỗi chứ không do ffmpeg:
  - cắt đỉnh  : câu TTS có mẫu ≥ 0.999 / đỉnh phẳng (model gen quá to → vỡ ngay trong file câu);
  - nhám      : độ nhám khung có cao độ (engines.clone_tts._roughness) > max(0.06, 1.8 × trung vị) = giọng rè/méo;
  - đầu/đuôi cụt: 3 ms đầu/cuối còn biên độ > 0.05 (TTS dừng giữa âm → «tặc» ở ranh giới câu).
Mỗi câu nghi lỗi in mốc giờ trong video (theo tts_fit.json) + lời thoại để mở nghe / đọc lại câu đó.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

SR = 48000
BLOCK = SR // 20                       # 50 ms
CHUNK = SR * 20                        # đọc từng 20 s — phim dài vài giờ không ngốn RAM
NEAR_CEIL_DB = 0.5                     # khối có đỉnh trong 0.5 dB dưới «trần» (p99 đỉnh khối) = đang chạm trần
# Hiệu chuẩn (2026-12-02, tín hiệu thử): file không qua limiter ≈ 2–3 %; limiter chặn 3–8 dB ≈ 22–25 %.
PINNED_WARN, PINNED_BAD = 5.0, 10.0
ACTIVE = 10 ** (-30 / 20)              # chỉ tính khối có tiếng (> −30 dBFS)


def _channels(path: Path) -> int:
    """Số kênh gốc (1/2) — KHÔNG ép mono→stereo (ffmpeg hạ −3 dB khi upmix → đỉnh đo sai)."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=channels",
                            "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=60)
        return 1 if int((r.stdout or "2").strip().splitlines()[0]) == 1 else 2
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as e:
        print(f"[audio_diag] ffprobe {path.name}: {e} → coi là stereo", file=sys.stderr)
        return 2


def _ffmpeg_stream(path: Path):
    ch = _channels(path)
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-vn", "-map", "0:a:0",
                          "-f", "f32le", "-acodec", "pcm_f32le", "-ac", str(ch), "-ar", str(SR), "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    need = CHUNK * ch * 4
    while True:
        buf = p.stdout.read(need)
        if not buf:
            break
        a = np.frombuffer(buf[: len(buf) // 8 * 8], dtype=np.float32).reshape(-1, ch)
        yield a
    err = p.stderr.read().decode("utf-8", "replace")
    if p.wait() != 0:
        raise RuntimeError(f"ffmpeg đọc {path.name} lỗi: {err.strip()[-300:]}")


def _ebur128(path: Path) -> tuple[float | None, float | None]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(path), "-vn", "-map", "0:a:0",
                        "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    i = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    tp = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", r.stderr)
    return (float(i[-1]) if i else None), (float(tp[-1]) if tp else None)


def _flat_tops(a: np.ndarray) -> int:
    """Số đoạn ≥ 3 mẫu liên tiếp bằng hệt nhau ở biên độ lớn — chữ ký của cắt cứng (clipping)."""
    n = 0
    for ch in a.T:
        big = np.abs(ch) > 0.5
        same = np.r_[False, (np.diff(ch) == 0) & big[1:]]
        run = same[1:] & same[:-1]
        n += int(np.count_nonzero(run & ~np.r_[False, run[:-1]]))
    return n


def analyze(path: Path, top: int = 8) -> dict:
    blocks: list[float] = []
    clip_hits: list[int] = []
    peak = 0.0
    n_clip = n_flat = n_samples = 0
    for a in _ffmpeg_stream(path):
        n_samples += len(a)
        peak = max(peak, float(np.abs(a).max()) if len(a) else 0.0)
        hard = np.abs(a).max(1) >= 0.999
        n_clip += int(hard.sum())
        n_flat += _flat_tops(a)
        k = len(a) // BLOCK
        if k:
            blk = np.abs(a[: k * BLOCK]).max(1).reshape(k, BLOCK)
            blocks.extend(blk.max(1).tolist())
            clip_hits.extend(hard[: k * BLOCK].reshape(k, BLOCK).sum(1).tolist())
    lufs, tp = _ebur128(path)
    b = np.asarray(blocks, dtype=np.float64)
    act = b > ACTIVE
    # «trần» = phân vị 99 của đỉnh khối có tiếng (không dùng đỉnh tuyệt đối: AAC vọt 0.5 dB làm lệch)
    ceil = float(np.percentile(b[act], 99)) * 10 ** (-NEAR_CEIL_DB / 20) if act.any() else 1.0
    pinned = act & (b >= ceil)
    pct_pinned = 100.0 * pinned.sum() / max(1, act.sum())
    # mốc tệ nhất: cửa sổ 1 s có nhiều khối chạm trần / mẫu cắt cứng nhất
    per_s = 20
    nsec = len(b) // per_s
    worst: list[dict] = []
    if nsec:
        score = (pinned[: nsec * per_s].reshape(nsec, per_s).sum(1)
                 + 5 * (np.asarray(clip_hits[: nsec * per_s]) > 0).reshape(nsec, per_s).sum(1))
        for s in np.argsort(-score)[:top]:
            if score[s] <= 0:
                break
            worst.append({"t": f"{int(s) // 3600:d}:{int(s) % 3600 // 60:02d}:{int(s) % 60:02d}",
                          "khoi_cham_tran": int(pinned[s * per_s:(s + 1) * per_s].sum()),
                          "mau_cat": int(sum(clip_hits[s * per_s:(s + 1) * per_s]))})
        worst.sort(key=lambda w: w["t"])
    return {"file": path.name, "dur_s": round(n_samples / SR, 1), "lufs": lufs, "true_peak_dbtp": tp,
            "sample_peak_dbfs": round(20 * np.log10(max(peak, 1e-9)), 2),
            "mau_cat_cung": n_clip, "doan_dinh_phang": n_flat,
            "pct_bi_limiter_de": round(float(pct_pinned), 2), "moc_te_nhat": worst}


def verdict(r: dict) -> list[str]:
    out = []
    if r["mau_cat_cung"] or r["doan_dinh_phang"] > 20:
        out.append(f"CẮT CỨNG: {r['mau_cat_cung']} mẫu ≥0.999, {r['doan_dinh_phang']} đỉnh phẳng → rè chắc chắn sinh ở bước này hoặc trước.")
    p = r["pct_bi_limiter_de"]
    if p >= PINNED_BAD:
        out.append(f"Đỉnh dồn sát trần {p}% thời gian có tiếng → limiter đè liên tục = méo/rè nghe rõ (sạch ≈ 2–3%).")
    elif p >= PINNED_WARN:
        out.append(f"Đỉnh dồn sát trần {p}% → limiter làm việc nhiều, có thể nghe gắt ở chỗ to (sạch ≈ 2–3%).")
    tp = r["true_peak_dbtp"]
    if tp is not None and tp > -1.0:
        out.append(f"Đỉnh thật {tp} dBTP > −1 → khi YouTube nén lại dễ vỡ (alimiter chỉ chặn đỉnh MẪU, không chặn đỉnh thật).")
    if r["lufs"] is not None and r["lufs"] < -20 and not r["file"].startswith("dub_") \
            and not r.get("nguon"):
        out.append(f"Nhỏ: {r['lufs']} LUFS (YouTube ~ −14) — tăng giọng/duck sâu hơn, đừng tăng bằng limiter.")
    return out or ["Sạch: không cắt cứng, limiter gần như không làm việc."]


def _is_source(r: dict) -> bool:
    return bool(r.get("nguon"))


def stage_summary(results: list[dict], clips: dict | None = None) -> str:
    """Bước ĐẦU TIÊN có cắt cứng / bị đè nặng = nơi sinh ra rè (câu TTS lỗi xếp trước cả dub_fit)."""
    bad = (clips or {}).get("bad") or []
    hard = [b for b in bad if any(w.startswith(("cắt đỉnh", "nhám")) for w in b["ly_do"])]
    if hard:
        return (f"Rè/vỡ từ TTS: {len(hard)} câu lỗi ngay trong file câu (cắt đỉnh / nhám) — không phải do ffmpeg. "
                f"Đọc lại các câu đó (nút «Đọc lại câu» trong chi tiết job).")
    for r in results:
        if r["mau_cat_cung"] or r["doan_dinh_phang"] > 20 or r["pct_bi_limiter_de"] >= PINNED_BAD:
            if _is_source(r):
                return (f"Rè CÓ SẴN trong tiếng gốc ({r['file']}) — chế độ duck trộn nguyên tiếng gốc vào nền: "
                        f"chạy «Tách giọng» (Demucs) để duck dùng no_vocals.wav, hoặc đổi chế độ âm nền.")
            return f"Rè bắt đầu ở: {r['file']}"
    return "Không bước nào cắt cứng / bị limiter đè nặng — nếu vẫn nghe rè, nghe các mốc trên (có thể do duck nền hoặc giọng TTS)."


CLIP_ROUGH_ABS, CLIP_ROUGH_REL = 0.06, 1.8          # = clone_tts.fix_glitches


def _hms(t: float) -> str:
    t = int(max(0.0, t))
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def scan_clips(wd: Path, rough: bool = True) -> dict:
    """Soi từng clip TTS của job. Trả {"n": số câu, "bad": [{i, t, vi, ly_do}], "median_rough": …}."""
    import soundfile as sf
    try:
        clips = json.loads((wd / "tts.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"n": 0, "bad": [], "median_rough": None}
    fit = {}
    try:
        fit = {int(r["i"]): float(r["start"]) for r in json.loads((wd / "tts_fit.json").read_text(encoding="utf-8"))}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    rough_fn = None
    if rough:
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
            from engines.clone_tts import _roughness as rough_fn
        except Exception as e:  # noqa: BLE001
            print(f"[audio_diag] không đo được độ nhám ({e}) → bỏ phần nhám", file=sys.stderr)
    rows, scores = [], {}
    for c in clips:
        f = Path(str(c.get("audio") or ""))
        if not f.is_absolute() and (wd / f).is_file():
            f = wd / f
        elif not f.is_file() and (wd / "tts" / f.name).is_file():
            f = wd / "tts" / f.name                     # job chép sang máy/ổ khác: đường dẫn cũ trong tts.json
        if not f.is_file():
            continue
        try:
            a, sr = sf.read(str(f), dtype="float32", always_2d=True)
        except (OSError, RuntimeError) as e:
            print(f"[audio_diag] đọc {f.name} lỗi: {e}", file=sys.stderr)
            continue
        a = np.abs(a).max(1)
        if not len(a):
            continue
        why = []
        n_clip = int((a >= 0.999).sum())
        if n_clip:
            why.append(f"cắt đỉnh {n_clip} mẫu")
        edge = max(1, int(sr * 0.003))
        if a[:edge].max() > 0.05:
            why.append("đầu cụt")
        if a[-edge:].max() > 0.05:
            why.append("đuôi cụt")
        i = int(c.get("i", -1))
        if rough_fn is not None:
            try:
                scores[i] = float(rough_fn(f))
            except Exception as e:  # noqa: BLE001
                print(f"[audio_diag] nhám {f.name}: {e}", file=sys.stderr)
        rows.append((i, fit.get(i, float(c.get("start") or 0)), str(c.get("vi") or ""), why))
    med = float(np.median(list(scores.values()))) if scores else None
    thr = max(CLIP_ROUGH_ABS, (med or 0) * CLIP_ROUGH_REL)
    bad = []
    for i, t, vi, why in rows:
        if i in scores and scores[i] > thr:
            why = why + [f"nhám {scores[i]:.3f} (ngưỡng {thr:.3f})"]
        if why:
            bad.append({"i": i, "t": _hms(t), "t_s": round(t, 2), "vi": vi[:80], "ly_do": why})
    bad.sort(key=lambda b: b["t_s"])
    return {"n": len(rows), "bad": bad, "median_rough": None if med is None else round(med, 4)}


def sentence_at(wd: Path, hms: str) -> str:
    """Lời thoại đang phát ở mốc h:mm:ss (tts_fit.json) — để biết mốc rè thuộc câu nào."""
    try:
        h, m, s_ = (int(x) for x in hms.split(":"))
        t = h * 3600 + m * 60 + s_ + 0.5
        for r in json.loads((wd / "tts_fit.json").read_text(encoding="utf-8")):
            if float(r["start"]) - 0.5 <= t <= float(r["end"]) + 0.5:
                return f"câu {r.get('i')}: {str(r.get('vi') or '')[:60]}"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Tìm bước sinh tiếng rè trong job Pineline")
    ap.add_argument("job_dir")
    ap.add_argument("--top", type=int, default=8, help="số mốc giây tệ nhất mỗi file")
    ap.add_argument("--json", action="store_true", help="in JSON (cho máy đọc)")
    ap.add_argument("--no-clips", action="store_true", help="không soi từng câu TTS")
    ap.add_argument("--no-rough", action="store_true", help="soi câu nhưng bỏ đo độ nhám (nhanh hơn)")
    a = ap.parse_args(argv)
    wd = Path(a.job_dir)
    files = []
    try:                                            # audio NGUỒN (tiếng gốc) — rè có sẵn trong phim gốc?
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from engines.source_preflight import resolve_source_video
        src = resolve_source_video(wd)
        if src:
            files.append(Path(src))
    except Exception as e:  # noqa: BLE001
        print(f"[audio_diag] không tìm được video nguồn: {e}", file=sys.stderr)
    files += [wd / n for n in ("no_vocals.wav", "dub_fit.wav", "dub_tts.wav", "mixed_audio.wav")]
    files += sorted(wd.glob("output*.mp4"))
    files = [f for f in files if f.is_file()]
    clips = {"n": 0, "bad": []}
    if not a.no_clips and (wd / "tts.json").is_file():
        print("… soi từng câu TTS", file=sys.stderr, flush=True)
        clips = scan_clips(wd, rough=not a.no_rough)
    if not files and not clips["n"]:
        print(f"Không thấy dub_fit.wav / mixed_audio.wav / output*.mp4 / tts.json trong {wd}", file=sys.stderr)
        return 2
    results = []
    for f in files:
        print(f"… đo {f.name}", file=sys.stderr, flush=True)
        try:
            r = analyze(f, a.top)
        except (RuntimeError, OSError) as e:
            print(f"[audio_diag] {f.name}: {e}", file=sys.stderr)
            continue
        r["nguon"] = f.name not in ("no_vocals.wav", "dub_fit.wav", "dub_tts.wav", "mixed_audio.wav") \
            and not f.name.startswith("output")
        r["ket_luan"] = verdict(r)
        results.append(r)
    if a.json:
        print(json.dumps({"files": results, "clips": clips, "summary": stage_summary(results, clips)},
                         ensure_ascii=False, indent=1))
        return 0
    for r in results:
        print(f"\n== {r['file']}  ({r['dur_s']} s)")
        print(f"   độ to {r['lufs']} LUFS · đỉnh thật {r['true_peak_dbtp']} dBTP · đỉnh mẫu {r['sample_peak_dbfs']} dBFS")
        print(f"   cắt cứng {r['mau_cat_cung']} mẫu · đỉnh phẳng {r['doan_dinh_phang']} · đỉnh sát trần {r['pct_bi_limiter_de']}%")
        for line in r["ket_luan"]:
            print(f"   → {line}")
        if r["moc_te_nhat"]:
            print("   mốc nên nghe:")
            for w in r["moc_te_nhat"]:
                where = sentence_at(wd, w["t"])
                print(f"     {w['t']} (chạm trần {w['khoi_cham_tran']}, cắt {w['mau_cat']}){'  ← ' + where if where else ''}")
    if clips["n"]:
        bad = clips["bad"]
        print(f"\n== Từng câu TTS: {clips['n']} câu, {len(bad)} câu nghi lỗi"
              + (f" (trung vị nhám {clips['median_rough']})" if clips.get("median_rough") is not None else ""))
        for b in bad[: a.top * 5]:
            print(f"   {b['t']}  câu {b['i']}: {', '.join(b['ly_do'])}  — {b['vi']}")
        if len(bad) > a.top * 5:
            print(f"   … còn {len(bad) - a.top * 5} câu (xem --json)")
    print(f"\n>>> {stage_summary(results, clips)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
