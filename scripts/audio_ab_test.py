"""audio_ab_test.py — THỬ THỰC TẾ âm thanh trên 1 job thật: xuất nhiều bản nghe A/B + số đo (2026-12-02).

Chạy:  scripts\\audio_ab_test.bat                      (tự chọn job mới nhất đã có giọng Việt)
       scripts\\audio_ab_test.bat --list               (liệt kê job dùng được)
       scripts\\audio_ab_test.bat <tên job | thư mục job> [--start 600] [--dur 120]
       python scripts/audio_ab_test.py <thư mục job> [--start GIÂY] [--dur GIÂY] [--out THƯ_MỤC]

Không đụng job: chỉ ĐỌC (video nguồn, dub_fit.wav, no_vocals.wav…, opts của job) và ghi vào
scratch/audio_ab/<tên job>/ (hoặc --out). Đoạn thử mặc định = đoạn <dur> giây NHIỀU THOẠI NHẤT (theo tts_fit.json).

Các bản xuất (cùng 1 đoạn, cùng chế độ âm nền của job):
  0_tron_tho.wav         bản trộn V6 hiện tại, CHƯA chuẩn hoá độ to (đối chứng)
  1_cu_kieu_V2.wav       duck cũ (attack 5 ms) + loudnorm cũ: tăng thẳng tới −14 LUFS rồi alimiter −1.5 (kiểu V2 rè)
  2_moi.wav              duck mềm + loudnorm GIỚI HẠN THEO ĐỈNH (limiter chặn ≤ 1 dB) — mặc định V6 bây giờ
  3_moi_to_hon.wav       như 2 nhưng cho limiter chặn ≤ 2 dB (RENDER_LOUDNORM_MAX_GR=2) — to hơn chút
  4_moi_giong_nhanh.wav  như 2 + nén giọng bắt nhanh (attack 3 ms) → đỉnh giọng thấp hơn, còn chỗ tăng độ to
  5_giong_nguyen.wav     như 2 nhưng KHÔNG xử lý giọng (RENDER_VOICE_FX=off) — giọng TTS giữ nguyên chất
  6_giong_ro.wav         như 5 + giọng to hơn (RENDER_DUB_VOL 1.6) + nền nhỏ hơn (orig_vol ×0.7): nền hết rè → rè do
                         nền (no_vocals Demucs sót giọng / tiếng gốc hỏng); giọng vừa tai → đặt 2 khoá đó
Mỗi bản kèm .m4a (AAC 192k như video thật). Cuối cùng in bảng: LUFS, đỉnh thật, «đỉnh sát trần» (rè ≥ 10 %),
mẫu cắt cứng; ghi report.txt + report.json. Nghe bằng tai nghe ở các mốc trong report → chọn bản ưng.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

OLD_DUCK = {"duck_bgm": "sidechaincompress=threshold=0.02:ratio=14:attack=5:release=220",
            "duck": "sidechaincompress=threshold=0.02:ratio=12:attack=5:release=280"}
VO_FULL = "highpass=f=75,treble=g=-1.8:f=6500,acompressor=threshold=0.14:ratio=2.2:attack=12:release=160:makeup=1.12"
VO_COMP = "acompressor=threshold=0.14:ratio=2.2:attack=12:release=160:makeup=1.12"
VO_COMP_FAST = "acompressor=threshold=0.14:ratio=2.5:attack=3:release=160:knee=4:makeup=1.12"


def _ff(args: list[str], cwd: Path | None = None) -> None:
    r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-nostdin", "-loglevel", "error"] + args,
                       cwd=str(cwd) if cwd else None, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg lỗi: {(r.stderr or '').strip()[-500:]}")


def pick_window(wd: Path, dur: float) -> float:
    """Giây bắt đầu của đoạn <dur> s có NHIỀU THOẠI nhất (tts_fit.json → tts.json). Không có → 0."""
    for name in ("tts_fit.json", "tts.json"):
        try:
            rows = json.loads((wd / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        segs = sorted((float(r.get("start") or 0), float(r.get("end") or 0)) for r in rows if isinstance(r, dict))
        segs = [(a, b) for a, b in segs if b > a]
        if not segs:
            continue
        # lưới 1 s: số giây có thoại mỗi ô → cửa sổ trượt (O(n), phim vài nghìn câu vẫn tức thì)
        import numpy as np
        n = int(segs[-1][1]) + 2
        grid = np.zeros(n)
        for a, b in segs:
            ia, ib = int(a), int(b)
            if ia == ib:
                grid[ia] += b - a
            else:
                grid[ia] += ia + 1 - a
                grid[ia + 1:ib] += 1.0
                grid[ib] += b - ib
        w = max(1, int(dur))
        cs = np.r_[0.0, np.cumsum(grid)]
        sums = cs[w:] - cs[:-w] if len(cs) > w else cs[-1:] - cs[:1]
        best_t = float(int(np.argmax(sums)))
        best_t = next((a for a, _ in segs if a >= best_t), best_t)    # bắt đầu ngay trước câu đầu tiên của cửa sổ
        return max(0.0, best_t - 1.0)
    return 0.0


def job_audio_opts(wd: Path) -> tuple[str, float, float]:
    from core import job_opts
    o = job_opts.render_kwargs(job_opts.for_job(wd))
    return o["audio_mode"], float(o["voice_vol"]), float(o["orig_vol"])


def build_mix_cmd(wd: Path, video: Path, dub: Path, mode: str, voice_vol: float, orig_vol: float,
                  start: float, dur: float, out: Path, *, old_duck: bool = False, fast_voice: bool = False,
                  voice_fx: str = "full", dub_vol: float | None = None, orig_scale: float = 1.0) -> tuple[list[str], str]:
    from engines import render as R
    cmd: list[str] = ["-i", str(video)]
    orig_chain, orig_dv = R.voice_fx_chain, R.dub_volume
    R.voice_fx_chain = lambda: R.VOICE_FX[voice_fx]          # so sánh cố định, không theo config máy
    if dub_vol is not None:
        R.dub_volume = lambda: dub_vol
    try:
        af, used = R._build_audio_filter(cmd, wd, dub, wd / "no_vocals.wav", wd / "vocals.wav", mode, voice_vol,
                                         round(orig_vol * orig_scale, 3))
    finally:
        R.voice_fx_chain, R.dub_volume = orig_chain, orig_dv
    if not af:
        raise RuntimeError("job không có giọng Việt (dub) → không có gì để thử")
    if old_duck:
        for new_mode, old in OLD_DUCK.items():
            if used.startswith(new_mode):
                af = af.replace(R.DUCK_SC, old)
    if fast_voice:
        af = af.replace(VO_COMP, VO_COMP_FAST)
    # -i tương đối (theo thư mục job) → tuyệt đối; cắt đoạn bằng -ss trước MỖI input
    args: list[str] = []
    i = 0
    while i < len(cmd):
        if cmd[i] == "-i":
            p = Path(cmd[i + 1])
            args += ["-ss", f"{start:.3f}", "-i", str(p if p.is_absolute() else (wd / p).resolve())]
            i += 2
        else:
            args.append(cmd[i])
            i += 1
    args += ["-filter_complex", af, "-map", "[aout]", "-vn", "-t", f"{dur:.3f}",
             "-c:a", "pcm_s24le", "-ar", "48000", "-ac", "2", str(out)]
    return args, used


def v2_old_loudnorm(src: Path, dst: Path) -> dict:
    """Loudnorm cũ của V2 (2026-11-13): gain = −14 − I (kẹp −6..+10), alimiter 0.841 — KHÔNG nhìn đỉnh."""
    from engines import loudness as L
    meas = L.measure(src)
    gain = max(-6.0, min(10.0, -14.0 - meas["lufs"]))
    _ff(["-i", str(src), "-af", f"volume={gain:.2f}dB,alimiter=limit=0.841:attack=5:release=80:level=0",
         "-c:a", "pcm_s24le", "-ar", "48000", str(dst)])
    return {**meas, "gain_db": round(gain, 2)}


def run(wd: Path, out_dir: Path, start: float | None = None, dur: float = 120.0,
        video: Path | None = None, mode: str | None = None) -> list[dict]:
    from engines import loudness as L
    from engines import render as R
    from engines.source_preflight import resolve_source_video
    import audio_diag as A

    wd = Path(wd).resolve()
    video = Path(video) if video else resolve_source_video(wd)
    if not video or not Path(video).is_file():
        raise RuntimeError("không thấy video nguồn của job")
    dub = R._pick_dub(wd)
    if not dub:
        raise RuntimeError("job chưa có dub_fit.wav / dub_tts.wav (chạy TTS trước)")
    a_mode, vv, ov = job_audio_opts(wd)
    mode = mode or a_mode
    start = pick_window(wd, dur) if start is None else float(start)
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[ab] job {wd.name} · chế độ {mode} · đoạn {start:.0f}s → {start + dur:.0f}s · ra {out_dir}", flush=True)

    base = L.config()
    variants = [
        ("0_tron_tho", dict(), None),
        ("1_cu_kieu_V2", dict(old_duck=True), "v2"),
        ("2_moi", dict(), {**base, "on": True, "max_gr": 1.0}),
        ("3_moi_to_hon", dict(), {**base, "on": True, "max_gr": 2.0}),
        ("4_moi_giong_nhanh", dict(fast_voice=True), {**base, "on": True, "max_gr": 1.0}),
        ("5_giong_nguyen", dict(voice_fx="off"), {**base, "on": True, "max_gr": 1.0}),
        ("6_giong_ro", dict(voice_fx="off", dub_vol=1.6, orig_scale=0.7), {**base, "on": True, "max_gr": 1.0}),
    ]
    results = []
    for name, mix_kw, norm in variants:
        raw = out_dir / f"_{name}.raw.wav"
        args, used = build_mix_cmd(wd, video, dub, mode, vv, ov, start, dur, raw, **mix_kw)
        _ff(args, cwd=out_dir)
        final = out_dir / f"{name}.wav"
        note = ""
        if norm == "v2":
            info = v2_old_loudnorm(raw, final)
            note = f"tăng thẳng {info['gain_db']:+.1f} dB"
        elif isinstance(norm, dict):
            pl = L.normalize(raw, final, norm)
            if not pl["applied"]:
                raw.replace(final)
            note = (f"gain {pl['gain_db']:+.1f} dB" + (" (giới hạn theo đỉnh)" if pl["capped_by_peak"] else ""))
        else:
            raw.replace(final)
            note = "không chuẩn hoá"
        raw.unlink(missing_ok=True)
        _ff(["-i", str(final), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(final.with_suffix(".m4a"))])
        r = A.analyze(final.with_suffix(".m4a"), top=4)
        r.update({"ban": name, "che_do": used, "ghi_chu": note, "ket_luan": A.verdict(r)})
        results.append(r)
        print(f"  ✓ {name}: {r['lufs']} LUFS · {note}", flush=True)
    _report(out_dir, wd, start, dur, mode, results)
    return results


def _fmt_t(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def _report(out_dir: Path, wd: Path, start: float, dur: float, mode: str, results: list[dict]) -> None:
    lines = [f"Thử âm thanh — job {wd.name}", f"Đoạn: {_fmt_t(start)} → {_fmt_t(start + dur)} trong phim (mốc dưới đây tính từ đầu ĐOẠN)",
             f"Chế độ âm nền: {mode}", "",
             f"{'Bản':22s} {'LUFS':>6s} {'Đỉnh thật':>9s} {'Sát trần':>8s} {'Cắt':>5s}  Ghi chú",
             "-" * 86]
    for r in results:
        lines.append(f"{r['ban']:22s} {r['lufs']!s:>6s} {r['true_peak_dbtp']!s:>9s} {r['pct_bi_limiter_de']:>7.1f}% "
                     f"{r['mau_cat_cung']:>5d}  {r['ghi_chu']}")
    lines += ["", "Đọc bảng: «Sát trần» ≥ 10 % = limiter đè liên tục → rè; sạch ≈ 2–5 %. LUFS gần −14 = to như YouTube;",
              "−18…−16 vẫn ổn; < −20 là nhỏ. Đỉnh thật nên ≤ −1.0.", ""]
    for r in results:
        lines.append(f"[{r['ban']}] " + " · ".join(r["ket_luan"]))
        if r["moc_te_nhat"]:
            lines.append("    nghe ở: " + ", ".join(w["t"] for w in r["moc_te_nhat"]))
    lines += ["", "Nghe bằng tai nghe, so 1 ↔ 2 (rè), rồi 2 ↔ 3 ↔ 4 (độ to), 2 ↔ 5 (giọng giữ nguyên), 5 ↔ 6 (nền nhỏ hơn có hết rè không, giọng đủ to chưa). Ưng bản nào báo lại để đặt làm mặc định."]
    text = "\n".join(lines)
    (out_dir / "report.txt").write_text(text, encoding="utf-8")
    (out_dir / "report.json").write_text(json.dumps({"job": wd.name, "start": start, "dur": dur, "mode": mode,
                                                     "results": results}, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
    print("\n" + text)


def work_roots() -> list[Path]:
    """Thư mục work: instance đang dùng (PINELINE_INSTANCE, mặc định v6) → env → ROOT/work."""
    roots: list[Path] = []
    try:
        from core import instance as I
        inst = I._default_instance()
        if inst is not None:
            roots.append(Path(inst.work_root))
        roots.append(I.work_root_now(ROOT / "work"))
    except Exception as e:  # noqa: BLE001
        print(f"[ab] không đọc được instance: {e}", file=sys.stderr)
    roots.append(ROOT / "work")
    out: list[Path] = []
    for r in roots:
        if r.is_dir() and r.resolve() not in [o.resolve() for o in out]:
            out.append(r)
    return out


def candidate_jobs(limit: int = 20) -> list[Path]:
    """Job có dub_fit.wav / dub_tts.wav (đã TTS), mới nhất trước."""
    found: list[tuple[float, Path]] = []
    for root in work_roots():
        for d in root.iterdir():
            if not d.is_dir():
                continue
            dub = next((d / n for n in ("dub_fit.wav", "dub_tts.wav") if (d / n).is_file()), None)
            if dub is not None:
                found.append((dub.stat().st_mtime, d))
    found.sort(key=lambda x: -x[0])
    return [d for _, d in found[:limit]]


def resolve_job(arg: str) -> Path | None:
    """Đường dẫn → dùng luôn; tên job (hoặc một phần tên) → tìm trong thư mục work."""
    p = Path(arg)
    if p.is_dir():
        return p
    for root in work_roots():
        if (root / arg).is_dir():
            return root / arg
    hits = [d for d in candidate_jobs(500) if arg.lower() in d.name.lower()]
    return hits[0] if len(hits) == 1 else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Xuất các bản nghe thử A/B âm thanh từ 1 job thật")
    ap.add_argument("job_dir", nargs="?", default="", help="tên job hoặc thư mục job (bỏ trống = job mới nhất có giọng Việt)")
    ap.add_argument("--list", action="store_true", help="liệt kê các job dùng được rồi thoát")
    ap.add_argument("--start", type=float, default=None, help="giây bắt đầu (mặc định: đoạn nhiều thoại nhất)")
    ap.add_argument("--dur", type=float, default=120.0, help="độ dài đoạn thử (giây)")
    ap.add_argument("--out", default="", help="thư mục ra (mặc định scratch/audio_ab/<job>)")
    ap.add_argument("--mode", default="", help="ép chế độ âm nền (mặc định: theo job)")
    a = ap.parse_args(argv)
    if a.list or not a.job_dir:
        jobs = candidate_jobs()
        if not jobs:
            print(f"[ab] không thấy job nào có dub_fit.wav trong: {', '.join(map(str, work_roots())) or '(không có thư mục work)'}",
                  file=sys.stderr)
            return 1
        if a.list:
            print("Job dùng được (mới nhất trước):")
            for d in jobs:
                print(f"  {d.name}    ({d})")
            print("Chạy: scripts\\audio_ab_test.bat <tên job>")
            return 0
        wd = jobs[0]
        print(f"[ab] không ghi job → dùng job mới nhất đã có giọng Việt: {wd.name}\n"
              f"     (job khác: scripts\\audio_ab_test.bat --list)", flush=True)
    else:
        wd = resolve_job(a.job_dir)
        if wd is None:
            print(f"[ab] không thấy job «{a.job_dir}» (hoặc trùng nhiều job) — xem: scripts\\audio_ab_test.bat --list",
                  file=sys.stderr)
            return 1
    out = Path(a.out) if a.out else ROOT / "scratch" / "audio_ab" / wd.resolve().name
    try:
        run(wd, out, a.start, a.dur, mode=a.mode or None)
    except RuntimeError as e:
        print(f"[ab] LỖI: {e}", file=sys.stderr)
        return 1
    print(f"\nMở thư mục nghe: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
