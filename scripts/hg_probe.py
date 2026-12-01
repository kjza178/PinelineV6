"""hg_probe.py — điều tra bản Hongguo 2 (HongguoWinUI) đang cài: phiên bản, engine, và engine còn hiểu lệnh nào.

Dùng khi app Hongguo 2 tự cập nhật và Pineline báo lỗi Hongguo (2026-12-01: engine đổi từ java + helper.jar sang
hongguo-engine.exe native).

    python scripts\\hg_probe.py            # đầy đủ (khởi động engine của Pineline, thử lệnh ĐỌC)
    python scripts\\hg_probe.py --no-rpc   # chỉ xem file / phiên bản / log, không chạy engine

Chỉ ĐỌC: không thêm/huỷ tải, không đổi cài đặt, không đụng license (prove/clear), không phát video. Engine của chính
app Hongguo 2 không bị đụng tới (Pineline chạy engine riêng, log engine-native-pineline.log). License key trong log
được che. Kết quả in ra màn hình và ghi scratch\\hg_probe_<giờ>.txt — gửi file đó để đối chiếu.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_LINES: list[str] = []
_KEY_RE = re.compile(r"HG-[A-Z0-9]{4,6}(?:-[A-Z0-9]{4,6}){2,}", re.I)

# Lệnh ĐỌC thử với engine (method, params). Lệnh GHI Pineline dùng chỉ liệt kê, KHÔNG gọi.
READ_METHODS: list[tuple[str, dict]] = [
    ("app.hello", {}),
    ("license.status", {}),
    ("settings.get", {}),
    ("downloads.snapshot", {}),
    ("library.get", {}),
    ("feed.page", {}),
    ("rank.page", {}),
    ("search.page", {"query": "test", "q": "test"}),
]
DISCOVER_METHODS = ["rpc.discover", "system.listMethods", "app.methods", "app.capabilities", "app.info", "app.version"]
WRITE_METHODS_USED = [
    "downloads.add", "downloads.retry", "downloads.cancelAll", "downloads.remove", "downloads.clearFinished",
    "settings.update", "library.refresh", "library.updateInfo", "library.downloadNewSeasons",
    "license.challenge", "license.prove", "license.clear", "playback.prepare", "playback.stop", "playback.ended",
    "series.detail", "series.seasons", "series.qualities", "covers.get", "links.resolve", "rank.more",
]


def out(s: str = "") -> None:
    s = _KEY_RE.sub("HG-****", str(s))
    print(s, flush=True)
    _LINES.append(s)


def _short(v, n: int = 300) -> str:
    try:
        s = json.dumps(v, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        s = str(v)
    return s if len(s) <= n else s[:n] + f"… (+{len(s) - n} ký tự)"


def _file_version(p: Path) -> str:
    if os.name != "nt" or not p.is_file():
        return ""
    ps = f"$v=(Get-Item -LiteralPath '{p}').VersionInfo; \"$($v.ProductVersion) | file $($v.FileVersion) | $($v.ProductName)\""
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=20,
                           encoding="utf-8", errors="replace")
        return (r.stdout or "").strip()
    except (OSError, subprocess.SubprocessError) as e:
        return f"(không đọc được: {e})"


def _mtime(p: Path) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime))
    except OSError:
        return "?"


def section_install() -> Path | None:
    out("== 1. Bản cài Hongguo 2 ==")
    from core import machine
    import agents.hongguo_rpc as rpc
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    root = local / "HongguoWinUI"
    out(f"Thư mục app: {root}  (có: {root.is_dir()})")
    if root.is_dir():
        for p in sorted(root.iterdir(), key=lambda x: x.name.lower()):
            kind = "thư mục" if p.is_dir() else f"{p.stat().st_size:,} B"
            out(f"  {p.name:<40} {kind:<14} sửa {_mtime(p)}")
    for exe in (root / "current" / "HongguoWinUI.exe", root / "HongguoWinUI.exe"):
        if exe.is_file():
            out(f"Phiên bản app  ({exe.name}): {_file_version(exe) or '?'}  · sửa {_mtime(exe)}")
    ed = rpc.engine_dir()
    out(f"Engine Pineline dùng: {ed}")
    out(f"  loại: {'native (hongguo-engine.exe)' if rpc.is_native(ed) else ('java (helper.jar)' if rpc.helper_available(ed) else 'KHÔNG THẤY')}")
    nat = ed / "hongguo-engine.exe"
    if nat.is_file():
        out(f"  hongguo-engine.exe: {_file_version(nat) or '?'} · {nat.stat().st_size:,} B · sửa {_mtime(nat)}")
    if ed.is_dir():
        out("  Nội dung engine (2 cấp):")
        for p in sorted(ed.rglob("*")):
            rel = p.relative_to(ed)
            if len(rel.parts) > 2:
                continue
            size = f"{p.stat().st_size:,} B" if p.is_file() else "<thư mục>"
            out(f"    {str(rel):<60} {size}")
        for name in ("version.txt", "VERSION", "version.json", "build.json", "release.json", "CHANGELOG.md",
                     "RELEASES", "manifest.json"):
            for base in (ed, ed.parent):
                f = base / name
                if f.is_file() and f.stat().st_size < 20000:
                    out(f"  --- {f} ---")
                    for ln in f.read_text(encoding="utf-8", errors="replace").splitlines()[:40]:
                        out("    " + ln)
    try:
        cands = machine.hongguo_engine_candidates()
        out(f"Chỗ tự dò: {', '.join(str(c) for c in cands[:6])}")
    except Exception as e:  # noqa: BLE001
        out(f"Tự dò lỗi: {e}")
    return ed if ed.is_dir() else None


def section_processes() -> None:
    out("\n== 2. Tiến trình Hongguo đang chạy ==")
    try:
        import psutil
    except ImportError:
        out("(không có psutil)")
        return
    for pr in psutil.process_iter(["pid", "ppid", "name", "cmdline"]):
        try:
            name = (pr.info.get("name") or "")
            if "hongguo" in name.lower() or any("hongguo" in str(a).lower() for a in (pr.info.get("cmdline") or [])):
                out(f"  pid {pr.info['pid']} (cha {pr.info['ppid']}) {name}: {' '.join(pr.info.get('cmdline') or [])}")
        except Exception:  # noqa: BLE001
            continue


def section_logs() -> None:
    out("\n== 3. Log engine ==")
    data = Path(os.environ.get("APPDATA", "")) / "HongguoDownloader"
    logs = data / "logs"
    out(f"Thư mục dữ liệu app: {data}  (có: {data.is_dir()})")
    if not logs.is_dir():
        out("  (không có thư mục logs)")
        return
    files = sorted(logs.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)[:6]
    for f in files:
        out(f"  {f.name:<45} {f.stat().st_size:,} B · sửa {_mtime(f)}")
    for f in files[:2]:
        if f.is_file():
            out(f"  --- 40 dòng cuối {f.name} ---")
            try:
                tail = f.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
            except OSError as e:
                tail = [f"(không đọc được: {e})"]
            for ln in tail:
                out("    " + ln[:300])


def section_rpc() -> None:
    out("\n== 4. Engine còn hiểu lệnh nào (chỉ lệnh ĐỌC) ==")
    import agents.hongguo_rpc as rpc
    try:
        t0 = time.time()
        rpc._ensure_unlocked()
        out(f"Khởi động engine OK ({time.time() - t0:.1f}s) · engine.ready: {'có' if rpc.note('engine.ready') is not None else 'KHÔNG'}")
        ready = rpc.note("engine.ready")
        if ready is not None:
            out(f"  engine.ready: {_short(ready)}")
    except Exception as e:  # noqa: BLE001
        out(f"KHÔNG khởi động được engine: {type(e).__name__}: {e}")
        out(f"  stderr cuối: {_short(rpc._stderr_tail[-10:], 1500)}")
        return
    for m, params in READ_METHODS + [(d, {}) for d in DISCOVER_METHODS]:
        try:
            res = rpc.call(m, params, timeout=20)
            keys = sorted(res.keys()) if isinstance(res, dict) else type(res).__name__
            out(f"  OK   {m:<22} khoá: {_short(keys, 200)}")
            if m in ("app.hello", "license.status") or m in DISCOVER_METHODS:
                out(f"       → {_short(res, 800)}")
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "code", None)
            tag = "ĐỔI TÊN / BỎ?" if code == -32601 or "not found" in str(e).lower() else "LỖI"
            out(f"  {tag:<4} {m:<22} code={code} {str(e)[:200]}")
    notes = sorted(getattr(rpc, "_notes", {}).keys())
    out(f"  Thông báo engine đã gửi: {notes}")
    out(f"  Lệnh GHI Pineline dùng (KHÔNG thử): {', '.join(WRITE_METHODS_USED)}")
    try:
        rpc.stop()
        out("  Đã tắt engine của Pineline (engine của app không đụng tới).")
    except Exception as e:  # noqa: BLE001
        out(f"  tắt engine lỗi: {e}")


def main() -> int:
    out(f"Hongguo probe — {time.strftime('%Y-%m-%d %H:%M:%S')} — {ROOT}")
    section_install()
    section_processes()
    section_logs()
    if "--no-rpc" not in sys.argv:
        section_rpc()
    dst = ROOT / "scratch" / f"hg_probe_{time.strftime('%Y%m%d_%H%M%S')}.txt"
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text("\n".join(_LINES) + "\n", encoding="utf-8")
        print(f"\nĐã ghi {dst} — gửi file này để đối chiếu.")
    except OSError as e:
        print(f"\nKhông ghi được file kết quả: {e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
