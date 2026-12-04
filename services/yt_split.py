"""services/yt_split.py — chia video quá dài cho YouTube thành nhiều phần khi ĐĂNG (2026-11-29).

YouTube không nhận video dài hơn 12 giờ (hoặc nặng hơn 256 GB). Trước: auto_publisher TỪ CHỐI file > 11,5 h.
Nay: file dài hơn YT_SPLIT_MAX_HOURS (mặc định 11,5 h) → cắt thành N phần đều nhau (N = ceil(dài / giới hạn)),
mốc cắt dời về khoảng lặng gần nhất (±90 s, engines.split_parts.find_best_cut_point) để không cắt ngang câu thoại.
Cắt KHÔNG nén lại (ffmpeg -c copy, -ss trước -i → mỗi phần bắt đầu ở keyframe ngay trước mốc: hai phần có thể
chồng vài giây, không bao giờ hụt). File bản gốc (output.mp4) giữ nguyên.

Phần cắt nằm ở work/<job>/yt_parts/part_NN_of_MM.mp4, ghi kế hoạch vào yt_parts/plan.json (dùng lại khi đăng
kênh khác / đăng tiếp sau lỗi — chỉ cắt lại khi file gốc đổi). Upload từng phần: agents/auto_publisher.

Cấu hình (pineline.config.json / env):
  YT_AUTO_SPLIT        1 (mặc định) = tự chia; 0 = như cũ (từ chối file quá dài)
  YT_SPLIT_MAX_HOURS   giới hạn mỗi phần, mặc định 11.5 (YouTube: 12 h — để dư cho keyframe / chồng)
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

PARTS_DIR = "yt_parts"
PLAN_FILE = "plan.json"
YT_HARD_MAX_SEC = 12 * 3600
YT_MAX_BYTES = 256 * 1024 ** 3


def _cfg(key: str, default: str) -> str:
    try:
        from core.config import get
        return str(get(key, default) or default).strip()
    except Exception as e:  # noqa: BLE001
        print(f"[yt-split] đọc {key} lỗi: {e}", flush=True)
        return default


def enabled() -> bool:
    return _cfg("YT_AUTO_SPLIT", "1").lower() not in ("0", "false", "no", "off")


def max_part_sec() -> float:
    try:
        h = float(_cfg("YT_SPLIT_MAX_HOURS", "11.5"))
    except ValueError:
        h = 11.5
    return max(0.5, min(h, 11.9)) * 3600.0


def n_parts_for(duration_sec: float, size_bytes: int = 0, limit_sec: float | None = None) -> int:
    """Số phần cần để mỗi phần ≤ giới hạn thời lượng và ≤ 256 GB (lấy số lớn hơn)."""
    lim = limit_sec or max_part_sec()
    n_dur = math.ceil(float(duration_sec or 0) / lim) if duration_sec else 1
    n_size = math.ceil(int(size_bytes or 0) / (YT_MAX_BYTES * 0.95)) if size_bytes else 1
    return max(1, n_dur, n_size)


def plan_cuts(duration_sec: float, n: int, *, find_cut=None) -> list[dict]:
    """[{part, total, start, end}] — mốc đều nhau, dời về khoảng lặng gần nhất nếu có find_cut(t) → t'."""
    if n <= 1:
        return [{"part": 1, "total": 1, "start": 0.0, "end": round(float(duration_sec), 3)}]
    step = duration_sec / n
    cuts = []
    for k in range(1, n):
        t = k * step
        if find_cut is not None:
            try:
                t2 = float(find_cut(t))
                if abs(t2 - t) <= 120:          # chỉ nhận mốc lặng gần — xa quá thì giữ mốc đều
                    t = t2
            except Exception as e:  # noqa: BLE001
                print(f"[yt-split] dò khoảng lặng quanh {t:.0f}s lỗi: {e} — cắt đúng mốc", flush=True)
        cuts.append(round(t, 3))
    edges = [0.0, *cuts, round(float(duration_sec), 3)]
    return [{"part": i + 1, "total": n, "start": edges[i], "end": edges[i + 1]} for i in range(n)]


def _sig(src: Path) -> dict:
    st = src.stat()
    return {"src": str(src), "size": st.st_size, "mtime": int(st.st_mtime)}


def _read_plan(d: Path) -> dict | None:
    p = d / PLAN_FILE
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError) as e:
        print(f"[yt-split] đọc {p}: {e} — cắt lại", flush=True)
        return None


def _cut(src: Path, out: Path, start: float, end: float) -> None:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    tmp = out.with_suffix(".part.mp4")
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-to", f"{end:.3f}",
           "-i", str(src), "-map", "0", "-c", "copy", "-avoid_negative_ts", "make_zero",
           "-movflags", "+faststart", str(tmp)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=flags)
    if r.returncode != 0 or not tmp.is_file() or tmp.stat().st_size < 1024:
        try:
            tmp.unlink(missing_ok=True)
        except OSError as e:
            print(f"[yt-split] xoá file tạm {tmp}: {e}", flush=True)
        raise RuntimeError(f"ffmpeg cắt phần {out.name} lỗi (mã {r.returncode}): {(r.stderr or '')[-400:]}")
    tmp.replace(out)


def ensure_parts(work_dir: str | Path, src: str | Path, *, duration_sec: float | None = None,
                 on_progress=None) -> list[dict]:
    """Bảo đảm có các phần ≤ giới hạn của file src → [{part, total, start, end, path}].
    Ngắn hơn giới hạn → 1 phần chính là src (không cắt). Đã cắt cho đúng file này → dùng lại.
    Lỗi (ổ đầy, ffmpeg) → RuntimeError / OSError, không để lại phần dở."""
    from engines import split_parts as sp
    wd, src = Path(work_dir), Path(src)
    dur = float(duration_sec or 0) or sp.probe_duration(src)
    size = src.stat().st_size
    n = n_parts_for(dur, size)
    if n <= 1:
        return [{"part": 1, "total": 1, "start": 0.0, "end": dur, "path": str(src)}]
    d = wd / PARTS_DIR
    sig = _sig(src)
    old = _read_plan(d)
    if old and old.get("sig") == sig and old.get("limit_sec") == max_part_sec():
        parts = old.get("parts") or []
        if parts and all(Path(p["path"]).is_file() for p in parts):
            print(f"[yt-split] {wd.name}: dùng lại {len(parts)} phần đã cắt", flush=True)
            return parts
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    sp.assert_enough_space_for_split(src, d)       # cần chỗ ~ bằng file gốc (cắt không nén lại)
    plan = plan_cuts(dur, n, find_cut=lambda t: sp.find_best_cut_point(src, t))
    print(f"[yt-split] {wd.name}: video {dur / 3600:.2f} h > {max_part_sec() / 3600:.1f} h → chia {n} phần: "
          + ", ".join(f"{p['start'] / 3600:.2f}–{p['end'] / 3600:.2f} h" for p in plan), flush=True)
    try:
        for p in plan:
            out = d / f"part_{p['part']:02d}_of_{n:02d}.mp4"
            if on_progress:
                on_progress(p["part"], n)
            _cut(src, out, p["start"], p["end"])
            p["path"] = str(out)
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    (d / PLAN_FILE).write_text(json.dumps({"sig": sig, "limit_sec": max_part_sec(), "duration": dur, "parts": plan},
                                          ensure_ascii=False, indent=1), encoding="utf-8")
    return plan


def remove_parts(work_dir: str | Path) -> None:
    d = Path(work_dir) / PARTS_DIR
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
        print(f"[yt-split] đã xoá {d} (đăng xong mọi kênh)", flush=True)


def part_title(title: str, k: int, n: int, limit: int = 100) -> str:
    """«<tên> (Phần k/n)»; tên đã có «Phần …» (phần của bộ) → «<tên> (k/n)». Cắt tên cho vừa 100 ký tự YouTube."""
    import re
    suf = f" ({k}/{n})" if re.search(r"\bphần\b", title or "", re.I) else f" (Phần {k}/{n})"
    base = (title or "").strip()
    if len(base) + len(suf) > limit:
        base = base[: limit - len(suf) - 1].rstrip(" -|·,") + "…"
    return base + suf


def part_description(desc: str, k: int, n: int, prev: list[str]) -> str:
    head = f"▶ Phần {k}/{n} — phim dài hơn giới hạn 12 giờ của YouTube nên được chia thành {n} phần."
    if prev:
        head += "\n" + "\n".join(f"Phần {i + 1}: {u}" for i, u in enumerate(prev))
    return (head + "\n\n" + (desc or "")).strip()[:5000]
