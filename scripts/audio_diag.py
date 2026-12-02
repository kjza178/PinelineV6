"""audio_diag.py — tìm xem tiếng RÈ/VỠ sinh ra ở bước nào của job (2026-12-02).

Chạy:  python scripts/audio_diag.py <thư mục job> [--top 8]
       (chạy được cho job của V2/V4/V5/V6 — cùng tên file; chỉ ĐỌC, không ghi gì vào job)

Đo lần lượt các bước có trong job:
  dub_fit.wav (giọng Việt đã ghép) → mixed_audio.wav (trộn nền + duck + limiter) → output*.mp4 (bản cuối)
Mỗi file: độ to (LUFS), đỉnh thật (dBTP), đỉnh mẫu, số mẫu CẮT CỨNG (|x| ≥ 0.999 hoặc đỉnh bằng phẳng ≥ 3 mẫu),
và «% thời gian bị limiter đè» (khối 50 ms có đỉnh dồn sát trần của file — dấu hiệu limiter làm việc liên tục
= méo/rè), kèm các mốc giây tệ nhất để mở nghe.
Đọc kết luận: bước ĐẦU TIÊN có cắt cứng / bị đè nhiều là nơi sinh ra rè.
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
    if r["lufs"] is not None and r["lufs"] < -20 and not r["file"].startswith("dub_"):
        out.append(f"Nhỏ: {r['lufs']} LUFS (YouTube ~ −14) — tăng giọng/duck sâu hơn, đừng tăng bằng limiter.")
    return out or ["Sạch: không cắt cứng, limiter gần như không làm việc."]


def stage_summary(results: list[dict]) -> str:
    """Bước ĐẦU TIÊN có cắt cứng / bị đè nặng = nơi sinh ra rè."""
    for r in results:
        if r["mau_cat_cung"] or r["doan_dinh_phang"] > 20 or r["pct_bi_limiter_de"] >= PINNED_BAD:
            return f"Rè bắt đầu ở: {r['file']}"
    return "Không bước nào cắt cứng / bị limiter đè nặng — nếu vẫn nghe rè, nghe các mốc trên (có thể do duck nền hoặc giọng TTS)."


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Tìm bước sinh tiếng rè trong job Pineline")
    ap.add_argument("job_dir")
    ap.add_argument("--top", type=int, default=8, help="số mốc giây tệ nhất mỗi file")
    ap.add_argument("--json", action="store_true", help="in JSON (cho máy đọc)")
    a = ap.parse_args(argv)
    wd = Path(a.job_dir)
    files = [wd / n for n in ("dub_fit.wav", "dub_tts.wav", "mixed_audio.wav")]
    files += sorted(wd.glob("output*.mp4"))
    files = [f for f in files if f.is_file()]
    if not files:
        print(f"Không thấy dub_fit.wav / mixed_audio.wav / output*.mp4 trong {wd}", file=sys.stderr)
        return 2
    results = []
    for f in files:
        print(f"… đo {f.name}", file=sys.stderr, flush=True)
        try:
            r = analyze(f, a.top)
        except (RuntimeError, OSError) as e:
            print(f"[audio_diag] {f.name}: {e}", file=sys.stderr)
            continue
        r["ket_luan"] = verdict(r)
        results.append(r)
    if a.json:
        print(json.dumps({"files": results, "summary": stage_summary(results)}, ensure_ascii=False, indent=1))
        return 0
    for r in results:
        print(f"\n== {r['file']}  ({r['dur_s']} s)")
        print(f"   độ to {r['lufs']} LUFS · đỉnh thật {r['true_peak_dbtp']} dBTP · đỉnh mẫu {r['sample_peak_dbfs']} dBFS")
        print(f"   cắt cứng {r['mau_cat_cung']} mẫu · đỉnh phẳng {r['doan_dinh_phang']} · đỉnh sát trần {r['pct_bi_limiter_de']}%")
        for line in r["ket_luan"]:
            print(f"   → {line}")
        if r["moc_te_nhat"]:
            print("   mốc nên nghe: " + ", ".join(f"{w['t']} (chạm trần {w['khoi_cham_tran']}, cắt {w['mau_cat']})"
                                            for w in r["moc_te_nhat"]))
    print(f"\n>>> {stage_summary(results)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
