"""hongguo_rpc.py — JSON-RPC stdio client cho Hongguo WinUI 2.x helper.jar.

Không dùng HTTP :8000 (bản 1.x). Spawn engine local:

  …/HongguoWinUI/current/engine/runtime/bin/java.exe
  -cp lib\\* com.hongguo.helper.MainKt

Mỗi dòng stdin/stdout = 1 JSON-RPC 2.0 object.
"""
from __future__ import annotations

import atexit
import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

DEFAULT_ENGINE_DIR = Path(
    os.environ.get("HG_ENGINE_DIR")
    or (Path(os.environ.get("LOCALAPPDATA", "")) / "HongguoWinUI" / "current" / "engine")
)

_PROTOCOL = 2
# Bridge hot-reload marker: feed.select phải là Map→List[str]
_FEED_SELECT_AS_LIST = True
_PLAYBACK_PREPARE_V = 3

# 0 = không idle-kill (giống WinUI giữ helper sống). Mặc định 1h.
_IDLE_SEC = float(os.environ.get("HG_RPC_IDLE_SEC") or "3600")
_CALL_TIMEOUT = float(os.environ.get("HG_RPC_TIMEOUT") or "60")
# 1 = chỉ 1 MainKt Pineline trên máy (không đụng helper của HongguoWinUI.exe).
_SINGLETON = (os.environ.get("HG_HELPER_SINGLETON") or "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)

_lock = threading.RLock()
_proc: subprocess.Popen | None = None
_reader: threading.Thread | None = None
_pending: dict[int, dict[str, Any]] = {}
_notes: dict[str, Any] = {}  # method -> last params
_next_id = 1
_last_used = 0.0
_hello: dict[str, Any] | None = None
_stderr_tail: list[str] = []
_pid_file = Path(
    os.environ.get("HG_HELPER_PIDFILE")
    or (Path(os.environ.get("LOCALAPPDATA", "")) / "Pineline" / "hg_helper.pid")
)


class HgRpcError(RuntimeError):
    def __init__(self, message: str, *, code: int | None = None, data: Any = None):
        super().__init__(message)
        self.code = code
        self.data = data

    def as_dict(self) -> dict:
        d: dict[str, Any] = {"error": str(self)}
        if self.code is not None:
            d["rpc_code"] = self.code
        if self.data is not None:
            d["data"] = self.data
        return d


def engine_dir() -> Path:
    """2026-12-01: theo core.machine.hongguo_engine_dir (khoá HG2_ENGINE_DIR > env HG_ENGINE_DIR > tự dò), đọc lúc gọi.
    Không import được core (chạy rời) → mặc định cũ."""
    try:
        from core import machine
        return machine.hongguo_engine_dir()
    except Exception as e:  # noqa: BLE001
        print(f"[hongguo] dò thư mục engine lỗi: {e} → {DEFAULT_ENGINE_DIR}", flush=True)
        return Path(DEFAULT_ENGINE_DIR)


NATIVE_EXE = "hongguo-engine.exe"
# Log riêng của engine do Pineline chạy — tiền tố này cũng là dấu nhận «engine của Pineline» khi dọn tiến trình (không
# đụng engine của chính app Hongguo 2, app ghi engine-native.log). Port V2 2026-12-01: tên có instance + cổng — Engine
# 3.x khoá file log độc quyền, V2 và V6 cùng một tên → «Cannot open the log file … being used by another process».
NATIVE_LOG_PREFIX = "engine-native-pineline"
NATIVE_LOG_NAME = NATIVE_LOG_PREFIX + ".log"      # giữ tương thích (log cũ không có instance)


def _native_exe(d: Path) -> Path:
    return Path(d) / NATIVE_EXE


def is_native(edir: Path | None = None) -> bool:
    return _native_exe(Path(edir or engine_dir())).is_file()


def helper_available(edir: Path | None = None) -> bool:
    """2026-12-01: Hongguo 2 bản mới (WinUI ≥ 2.0.17 / Engine 3.x) chạy engine NATIVE (engine\\hongguo-engine.exe)
    thay cho runtime\\bin\\java.exe + lib\\helper.jar. Có một trong hai là dùng được."""
    d = Path(edir or engine_dir())
    if _native_exe(d).is_file():
        return True
    java = d / "runtime" / "bin" / "java.exe"
    jar = d / "lib" / "helper.jar"
    return java.is_file() and jar.is_file()


def _expand_engine_arg(arg: str) -> str:
    """Mở rộng %APPDATA% / %USERPROFILE% / %LOCALAPPDATA% trong args của engine.json (port V2)."""
    s = str(arg or "")
    for k in ("APPDATA", "USERPROFILE", "LOCALAPPDATA"):
        v = os.environ.get(k, "")
        s = s.replace(f"%{k}%", v).replace(f"%{k.lower()}%", v)
    return s


def _data_root() -> Path:
    return Path(os.environ.get("HG_DATA_DIR") or (Path(os.environ.get("APPDATA", "")) / "HongguoDownloader"))


def _settings_save_folder() -> str | None:
    """saveFolder THẬT của app (%APPDATA%\\HongguoDownloader\\settings.json) — ưu tiên hơn placeholder engine.json."""
    p = _data_root() / "settings.json"
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return str((data or {}).get("saveFolder") or "").strip() or None
    except (OSError, ValueError) as e:
        print(f"[hongguo] đọc {p} lỗi: {e}", flush=True)
        return None


def _inst_port() -> tuple[str, str]:
    inst = (os.environ.get("PINELINE_INSTANCE") or "v6").strip().lower() or "v6"
    try:
        from core.instance import server_port
        port = str(server_port())
    except Exception as e:  # noqa: BLE001
        print(f"[hongguo] đọc cổng instance lỗi: {e}", flush=True)
        port = (os.environ.get("PINELINE_PORT") or "0").strip()
    return inst, port


def pineline_data_root() -> Path:
    """Port V2 2026-12-03 (hg-engine-lock): --data RIÊNG của Pineline. Engine ≥ 3.0.21 khoá độc quyền
    `<data>\\engine.lock`; app Hongguo (WinUI) đang mở giữ lock của %APPDATA%\\HongguoDownloader → engine Pineline
    spawn cùng --data chết ngay («helper thoát ngay khi start … engine.lock … being used by another process»).
    Mặc định %APPDATA%\\HongguoDownloader-pineline-<instance>-<cổng>; HG_PINELINE_DATA ghi đè. Thư mục lưu phim
    (--save-folder) vẫn là Lib thật."""
    override = (os.environ.get("HG_PINELINE_DATA") or "").strip()
    if override:
        return Path(override)
    inst, port = _inst_port()
    return Path(os.environ.get("APPDATA", "")) / f"HongguoDownloader-pineline-{inst}-{port}"


def _seed_pineline_data(dst_root: Path) -> None:
    """Lần đầu: chép settings / thiết bị của app sang data riêng (không đụng downloads.json app đang khoá)."""
    try:
        (dst_root / "logs").mkdir(parents=True, exist_ok=True)
    except OSError as e:
        print(f"[hongguo] tạo {dst_root} lỗi: {e}", flush=True)
        return
    for name in ("settings.json", "device.json", "device-pool.json"):
        src, dst = _data_root() / name, dst_root / name
        try:
            if src.is_file() and not dst.is_file():
                dst.write_bytes(src.read_bytes())
        except OSError as e:
            print(f"[hongguo] chép {name} sang data Pineline lỗi: {e}", flush=True)


def native_log_path() -> Path:
    """Log engine của Pineline: …\\logs\\engine-native-pineline-<instance>-<cổng>.log (HG_NATIVE_LOG_NAME ghi đè)."""
    name = (os.environ.get("HG_NATIVE_LOG_NAME") or "").strip()
    if not name:
        inst, port = _inst_port()
        name = f"{NATIVE_LOG_PREFIX}-{inst}-{port}.log"
    return pineline_data_root() / "logs" / name


def native_save_folder(default: str = "") -> str:
    """--save-folder: HG2_SAVE_FOLDER (đặt tay) > saveFolder của app (settings.json) > tham số engine.json > LIBRARY_DIR
    (nếu có) > %USERPROFILE%\\Videos\\Hongguo."""
    try:
        from core import machine
        v = machine.setting("HG2_SAVE_FOLDER", "")
        if v:
            return v
    except Exception as e:  # noqa: BLE001
        print(f"[hongguo] đọc HG2_SAVE_FOLDER lỗi: {e}", flush=True)
    s = _settings_save_folder() or default
    if s:
        return s
    try:
        from core import machine
        lib = machine.library_dir()
        if lib and Path(lib).is_dir():
            return str(lib)
    except Exception as e:  # noqa: BLE001
        print(f"[hongguo] đọc LIBRARY_DIR lỗi: {e}", flush=True)
    return str(Path(os.environ.get("USERPROFILE", "")) / "Videos" / "Hongguo")


def native_paths() -> tuple[Path, Path, Path]:
    """(--data, --save-folder, --log) Pineline dùng khi engine.json không có."""
    return pineline_data_root(), Path(native_save_folder()), native_log_path()


def _native_cmd(d: Path) -> list[str]:
    """Port V2 2026-12-01: tham số theo engine.json của app (cùng kiểu app tự chạy engine), thay --save-folder bằng thư mục
    lưu thật và --log bằng log riêng của Pineline. Không có engine.json → --data / --save-folder / --log tự dựng."""
    args: list[str] = []
    cfg_path = Path(d) / "engine.json"
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            raw = cfg.get("args") if isinstance(cfg, dict) else None
            if isinstance(raw, list):
                args = [_expand_engine_arg(str(a)) for a in raw]
        except (OSError, ValueError) as e:
            print(f"[hongguo] đọc {cfg_path} lỗi: {e} → tham số mặc định", flush=True)
    log = native_log_path()
    data_root = pineline_data_root()
    _seed_pineline_data(data_root)
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        print(f"[hongguo] tạo thư mục log {log.parent} lỗi: {e}", flush=True)
    if not args:
        data, save, _ = native_paths()
        return [str(_native_exe(d)), "--data", str(data), "--save-folder", str(save), "--log", str(log)]
    out: list[str] = []
    i = 0
    seen_save = seen_log = seen_data = False
    while i < len(args):
        a = args[i]
        if a == "--data" and i + 1 < len(args):
            out += ["--data", str(data_root)]          # engine.lock: không dùng chung data với app
            seen_data = True
            i += 2
            continue
        if a in ("--save-folder", "--saveFolder") and i + 1 < len(args):
            out += ["--save-folder", native_save_folder(args[i + 1])]
            seen_save = True
            i += 2
            continue
        if a == "--log" and i + 1 < len(args):
            out += ["--log", str(log)]
            seen_log = True
            i += 2
            continue
        out.append(a)
        i += 1
    if not seen_data:
        out = ["--data", str(data_root), *out]
    if not seen_save:
        out += ["--save-folder", native_save_folder()]
    if not seen_log:
        out += ["--log", str(log)]
    return [str(_native_exe(d)), *out]


def _engine_cmd(d: Path) -> list[str]:
    return _native_cmd(d) if _native_exe(d).is_file() else _java_cmd(d)


def _java_cmd(d: Path) -> list[str]:
    java = d / "runtime" / "bin" / "java.exe"
    return [
        str(java),
        "-Xlog:disable",
        "-Xlog:all=warning:stderr",
        "-XX:+DisableAttachMechanism",
        "-Dhongguo.signer.dir=signer",
        "-Dhongguo.ffmpeg=ffmpeg\\ffmpeg.exe",
        "-Djna.boot.library.path=lib\\native",
        "-Djna.nosys=true",
        "-Djna.nounpack=true",
        "-Dfile.encoding=UTF-8",
        "-cp",
        "lib\\*",
        "com.hongguo.helper.MainKt",
    ]


def _on_line(line: str) -> None:
    line = (line or "").strip()
    if not line:
        return
    try:
        msg = json.loads(line)
    except json.JSONDecodeError:
        return
    if not isinstance(msg, dict):
        return
    mid = msg.get("id")
    if mid is not None and "method" not in msg:
        # response
        with _lock:
            slot = _pending.get(int(mid))
            if slot is not None:
                slot["msg"] = msg
                slot["ev"].set()
        return
    method = msg.get("method")
    if method:
        with _lock:
            _notes[str(method)] = msg.get("params") or {}


def _reader_loop(proc: subprocess.Popen) -> None:
    assert proc.stdout is not None
    try:
        for raw in proc.stdout:
            _on_line(raw)
    except Exception:  # noqa: BLE001
        pass
    finally:
        with _lock:
            for slot in _pending.values():
                if not slot["ev"].is_set():
                    slot["msg"] = {
                        "jsonrpc": "2.0",
                        "id": slot.get("id"),
                        "error": {"code": -32000, "message": "helper exited"},
                    }
                    slot["ev"].set()


def _stderr_loop(proc: subprocess.Popen) -> None:
    assert proc.stderr is not None
    try:
        for raw in proc.stderr:
            s = (raw or "").rstrip()
            if not s:
                continue
            with _lock:
                _stderr_tail.append(s)
                del _stderr_tail[:-30]
    except Exception:  # noqa: BLE001
        pass


def _write_pidfile(pid: int | None) -> None:
    try:
        _pid_file.parent.mkdir(parents=True, exist_ok=True)
        if pid and pid > 0:
            _pid_file.write_text(f"{pid}\n{os.getpid()}\n", encoding="utf-8")
        elif _pid_file.exists():
            _pid_file.unlink()
    except Exception:  # noqa: BLE001
        pass


def _is_helper_cmdline(cmdline: list[str] | str | None) -> bool:
    if not cmdline:
        return False
    s = " ".join(cmdline) if isinstance(cmdline, (list, tuple)) else str(cmdline)
    low = s.lower()
    # java cũ: MainKt trong cây HongguoWinUI. Native (2026-12-01): hongguo-engine CHỈ khi có log riêng của Pineline —
    # engine của chính app Hongguo 2 (engine-native.log) không bao giờ bị coi là helper của Pineline.
    if "hongguo-engine" in low:
        return NATIVE_LOG_PREFIX in low
    return "mainkt" in low and "hongguowinui" in low.replace("/", "\\")


def _reapable_foreign(cmdline, ppid: int, me: int) -> bool:
    """Dọn máy (only_children=False) chỉ được giết helper CỦA instance này: con mình, hoặc mồ côi (cha đã chết).
    Engine native phải mang đúng tên log của instance này — engine của V2/cây khác (log khác, cha còn sống) không đụng.
    """
    s = " ".join(cmdline) if isinstance(cmdline, (list, tuple)) else str(cmdline or "")
    low = s.lower()
    if "hongguo-engine" in low:
        try:
            own = native_log_path().name.lower()
        except Exception as e:  # noqa: BLE001
            print(f"[hongguo] không xác định được log của instance ({e}) → không dọn engine lạ", flush=True)
            return False
        if own not in low:
            return False
    if ppid == me:
        return True
    try:
        import psutil  # noqa: PLC0415
        return not (ppid and psutil.pid_exists(ppid))
    except Exception as e:  # noqa: BLE001
        print(f"[hongguo] kiểm cha pid={ppid} lỗi ({e}) → giữ nguyên", flush=True)
        return False


def reap_orphan_helpers(*, keep_pid: int | None = None, only_children: bool = True) -> int:
    """Kill MainKt Hongguo helper bị mất handle (leak). Không đụng helper của WinUI.exe.

    only_children=True: chỉ con của process hiện tại (an toàn cho server/sidecar).
    only_children=False: mọi MainKt không parent HongguoWinUI (dọn máy — dùng CLI).
    """
    try:
        import psutil  # noqa: PLC0415
    except ImportError:
        return 0
    me = os.getpid()
    killed = 0
    for p in psutil.process_iter(["pid", "ppid", "name", "cmdline"]):
        try:
            info = p.info
            pid = int(info.get("pid") or 0)
            if not pid or (keep_pid and pid == keep_pid):
                continue
            if not _is_helper_cmdline(info.get("cmdline")):
                continue
            ppid = int(info.get("ppid") or 0)
            try:
                parent_name = psutil.Process(ppid).name() if ppid else ""
            except Exception:  # noqa: BLE001
                parent_name = ""
            if parent_name.lower() == "hongguowinui.exe":
                continue
            if only_children and ppid != me:
                continue
            if not only_children and not _reapable_foreign(info.get("cmdline"), ppid, me):
                continue
            p.terminate()
            try:
                p.wait(timeout=2)
            except Exception:  # noqa: BLE001
                p.kill()
            killed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):  # type: ignore[name-defined]
            continue
        except Exception:  # noqa: BLE001
            continue
    return killed


def _kill_unlocked() -> None:
    global _proc, _reader, _hello
    proc = _proc
    _proc = None
    _reader = None
    _hello = None
    keep = None
    if proc is not None:
        keep = proc.pid
        try:
            if proc.stdin and proc.poll() is None:
                proc.stdin.write(
                    json.dumps({"jsonrpc": "2.0", "id": 0, "method": "app.shutdown", "params": {}})
                    + "\n"
                )
                proc.stdin.flush()
        except Exception:  # noqa: BLE001
            pass
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            pass
        try:
            proc.wait(timeout=3)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
    # dọn con MainKt còn sót (mất handle sau reload)
    reap_orphan_helpers(keep_pid=None, only_children=True)
    _write_pidfile(None)


def stop() -> None:
    with _lock:
        _kill_unlocked()


def _has_active_downloads_unlocked() -> bool:
    """Peek nhanh — tránh idle-kill khi đang tải (giống WinUI giữ helper)."""
    note = _notes.get("downloads.changed") or {}
    if note.get("jobs"):
        for j in note.get("jobs") or []:
            st = str((j or {}).get("state") or (j or {}).get("status") or "").lower()
            if st in ("downloading", "queued", "running", "pending", "waiting", "active", "paused"):
                return True
    return False


def _ensure_unlocked(edir: Path | None = None) -> subprocess.Popen:
    """Đảm bảo 1 helper sống. Có thể gọi ngoài lock; tự khóa đoạn mutate."""
    global _proc, _reader, _last_used, _hello, _notes
    d = Path(edir or engine_dir())
    if not helper_available(d):
        raise HgRpcError(f"không thấy Hongguo 2.x engine tại {d}")
    with _lock:
        if _proc is not None and _proc.poll() is None:
            _last_used = time.time()
            keep = _proc.pid
            _write_pidfile(keep)
        else:
            keep = None
    if keep is not None:
        # Helper đang sống — vẫn dọn orphan (tele/powershell) để giống WinUI 1 engine.
        if _SINGLETON:
            reap_orphan_helpers(keep_pid=keep, only_children=False)
        return _proc  # type: ignore[return-value]
    with _lock:
        if _proc is not None and _proc.poll() is None:
            _last_used = time.time()
            _write_pidfile(_proc.pid)
            return _proc
        _kill_unlocked()
        _notes.pop("engine.ready", None)
        cmd = _engine_cmd(d)
        print(f"[hongguo] chạy engine {'native' if _native_exe(d).is_file() else 'java'}: {' '.join(cmd[:7])}",
              flush=True)
        proc = subprocess.Popen(
            cmd,
            cwd=str(d),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            encoding="utf-8",
            errors="replace",
        )
        _proc = proc
        _reader = threading.Thread(target=_reader_loop, args=(proc,), name="hg-rpc-out", daemon=True)
        _reader.start()
        threading.Thread(target=_stderr_loop, args=(proc,), name="hg-rpc-err", daemon=True).start()
    # chờ engine.ready — KHÔNG giữ lock (reader cần lock để ghi _notes)
    deadline = time.time() + 8.0
    while time.time() < deadline:
        with _lock:
            ready = "engine.ready" in _notes
        if ready:
            break
        if proc.poll() is not None:
            with _lock:
                if _proc is proc:
                    _proc = None
            raise HgRpcError(
                "helper thoát ngay khi start"
                + (f": {_stderr_tail[-1]}" if _stderr_tail else "")
            )
        time.sleep(0.05)
    # Singleton: dọn mọi MainKt Pineline sót (powershell/tele/reload) — giữ WinUI.
    reap_orphan_helpers(keep_pid=proc.pid, only_children=not _SINGLETON)
    with _lock:
        _write_pidfile(proc.pid)
        _last_used = time.time()
    return proc


def ensure(edir: Path | None = None) -> dict[str, Any]:
    """Đảm bảo helper sống; trả app.hello (cache)."""
    global _hello
    # Spawn/wait ngoài hold-lock dài — tránh deadlock với stdout reader
    _ensure_unlocked(edir)
    if _hello:
        return dict(_hello)
    hello = call("app.hello", {})
    with _lock:
        _hello = dict(hello or {})
    return dict(_hello)


def call(method: str, params: dict | None = None, *, timeout: float | None = None) -> Any:
    """Gọi method JSON-RPC; trả `result` hoặc raise HgRpcError."""
    global _next_id, _last_used
    timeout = float(_CALL_TIMEOUT if timeout is None else timeout)
    params = dict(params or {})
    # ensure helper trước (có thể chờ engine.ready; không giữ lock)
    _ensure_unlocked()
    with _lock:
        proc = _proc
        if proc is None or proc.poll() is not None:
            raise HgRpcError("helper không sẵn sàng")
        _next_id += 1
        req_id = _next_id
        ev = threading.Event()
        _pending[req_id] = {"ev": ev, "msg": None, "id": req_id}
        line = json.dumps(
            {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params},
            ensure_ascii=False,
        )
        try:
            assert proc.stdin is not None
            proc.stdin.write(line + "\n")
            proc.stdin.flush()
        except Exception as e:  # noqa: BLE001
            _pending.pop(req_id, None)
            _kill_unlocked()
            raise HgRpcError(f"không ghi được stdin helper: {e}") from e
        _last_used = time.time()

    if not ev.wait(timeout):
        with _lock:
            _pending.pop(req_id, None)
        raise HgRpcError(f"timeout {timeout:.0f}s — {method}")

    with _lock:
        slot = _pending.pop(req_id, {}) or {}
        msg = slot.get("msg") or {}
        _last_used = time.time()

    if "error" in msg:
        err = msg.get("error") or {}
        raise HgRpcError(
            str(err.get("message") or err),
            code=err.get("code"),
            data=err.get("data"),
        )
    return msg.get("result")


def note(method: str) -> Any:
    with _lock:
        return _notes.get(method)


def license_status() -> dict:
    try:
        return dict(call("license.status", {}) or {})
    except HgRpcError:
        return {"state": "unknown"}


def ping() -> dict:
    """Shape gần hongguo_bridge.ping()."""
    try:
        hello = ensure()
        st = license_status()
        settings = call("settings.get", {}) or {}
        return {
            "ok": True,
            "backend": "rpc",
            "base": f"stdio:{engine_dir()}",
            "output_dir": settings.get("saveFolder"),
            "running": False,
            "mode": "rpc",
            "engineVersion": hello.get("engineVersion"),
            "protocol": hello.get("protocol") or _PROTOCOL,
            "capabilities": hello.get("capabilities") or [],
            "license": st.get("state"),
            "has_token": st.get("state") not in (None, "none", "unknown"),
        }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "backend": "rpc", "error": str(e)}


def _card_to_result(c: dict) -> dict:
    sid = str(c.get("id") or c.get("seriesId") or c.get("series_id") or "")
    return {
        "series_id": sid,
        "title": c.get("title") or "",
        "cover": c.get("cover") or "",
        "episode_cnt": c.get("episodes") or c.get("episode_cnt"),
        "score": c.get("score"),
        "heat": c.get("heat"),
        "tags": c.get("tags") or [],
        "remarks": c.get("remarks"),
        "intro": c.get("intro"),
    }


def search(q: str, *, page: int = 0) -> dict:
    q = (q or "").strip()
    raw = call("search.page", {"query": q, "page": int(page)}) or {}
    cards = list(raw.get("cards") or [])
    results = [_card_to_result(c) for c in cards if str(c.get("id") or "")]
    return {
        "results": results,
        "groups": [],
        "queries": [q],
        "expand": False,
        "core": "",
        "hasMore": bool(raw.get("hasMore")),
        "nextOffset": raw.get("nextOffset"),
        "searchId": raw.get("searchId"),
        "backend": "rpc",
        "raw_keys": list(raw.keys()),
    }


_RANK_CACHE: dict[tuple, dict] = {}     # (chart, board, category) → {"cards": [...], "has_more": bool, "params": {...}}


def rank(*, chart: str | None = None, board: str | None = None,
         category: str | None = None, offset: int = 0, limit: int = 100) -> dict:
    """Bảng xếp hạng: rank.page + rank.more. Helper chỉ trả ~5–10 thẻ / lần và ``offset`` của rank.page không
    phân trang → gom tuần tự bằng rank.more.

    fix 2026-11-15: trước đây cứng tối đa 100 phim, không có trang sau. Nay offset=0 → lấy lại từ đầu; offset>0 → gom
    TIẾP từ bộ nhớ đệm của bảng đó (rank.more là tuần tự trong engine) tới khi đủ offset+limit hoặc hết."""
    want = max(1, min(500, int(limit or 100)))
    off = max(0, int(offset or 0))
    key = (chart or "", board or "", category or "")
    cached = _RANK_CACHE.get(key)
    if off > 0 and cached:
        cards, has_more, more_params = cached["cards"], cached["has_more"], cached["params"]
        seen = {str(c.get("id") or "") for c in cards}
        guard = 0
        while has_more and len(cards) < off + want and guard < (want // 4 + 20):
            guard += 1
            try:
                more = call("rank.more", more_params, timeout=30) or {}
            except HgRpcError:
                break
            batch = list(more.get("cards") or [])
            has_more = bool(more.get("hasMore"))
            fresh = [c for c in batch if str(c.get("id") or "") and str(c.get("id")) not in seen]
            if not fresh:
                break
            for c in fresh:
                seen.add(str(c.get("id")))
                cards.append(c)
        cached.update(cards=cards, has_more=has_more)
        page = cards[off:off + want]
        return {"results": [_card_to_result(c) for c in page], "charts": cached.get("charts"),
                "chart": cached.get("chart"), "board": cached.get("board"),
                "hasMore": has_more or len(cards) > off + want, "nextOffset": off + len(page),
                "n": len(page), "backend": "rpc"}
    params: dict[str, Any] = {}
    if chart:
        params["chart"] = chart
    if board:
        params["board"] = board
    if category and category not in ("all", ""):
        params["category"] = category
    # trang đầu: xin nhiều; helper vẫn cắt ~8–10
    params["limit"] = want
    if offset:
        params["offset"] = int(offset)
    raw = call("rank.page", params) or {}
    cards = list(raw.get("cards") or [])
    seen: set[str] = set()
    ordered: list[dict] = []
    for c in cards:
        cid = str(c.get("id") or "")
        if not cid or cid in seen:
            continue
        seen.add(cid)
        ordered.append(c)
    has_more = bool(raw.get("hasMore"))
    chart_id = str(raw.get("chart") or chart or "")
    more_params: dict[str, Any] = {}
    if chart_id:
        more_params["chart"] = chart_id
    if board:
        more_params["board"] = board
    # gom thêm qua rank.more
    guard = 0
    while has_more and len(ordered) < want and guard < (want // 4 + 20):
        guard += 1
        try:
            more = call("rank.more", more_params, timeout=30) or {}
        except HgRpcError:
            break
        batch = list(more.get("cards") or [])
        if not batch:
            has_more = bool(more.get("hasMore"))
            break
        for c in batch:
            cid = str(c.get("id") or "")
            if not cid or cid in seen:
                continue
            seen.add(cid)
            ordered.append(c)
            if len(ordered) >= want:
                break
        has_more = bool(more.get("hasMore"))
    _RANK_CACHE[key] = {"cards": ordered, "has_more": has_more, "params": more_params,
                        "charts": raw.get("charts"), "chart": raw.get("chart"), "board": raw.get("board")}
    page = ordered[:want]
    results = [_card_to_result(c) for c in page]
    return {
        "results": results,
        "charts": raw.get("charts"),
        "chart": raw.get("chart"),
        "board": raw.get("board"),
        "nextOffset": len(page),
        "hasMore": has_more or len(ordered) > want,
        "n": len(results),
        "backend": "rpc",
    }


# Port V2 2026-12-01 — Engine 3.x (HongguoWinUI ≥ 2.0.17): feed.page NPE («Could not load catalog feed: Object reference
# not set…») → Browse bằng discover.channel (cursor) + feed.panel (facets). Bộ lọc thể loại cũ → id kênh mới.
_FEED_DISCOVER_V = 4          # port V2 94d099b: Browse mặc định channel=live (~20 thẻ / lần) thay recommend
_ENGINE_SPAWN_V = 2          # hot-reload marker: 1 = chạy hongguo-engine.exe (3.x); 2 = --data riêng (3.0.21 engine.lock)
_GENRE_TO_CHANNEL = {
    "short_play": "live", "live": "live", "live_action": "live",
    "comic_series": "motion", "motion": "motion", "comic": "motion",
    "ai_series": "find", "ai": "find", "find": "find",
    "recommend": "recommend",
    "home_live": "home_live",
    "home_motion": "home_motion",
}
# recommend chỉ ~3–6 thẻ / RPC → gom 24 thẻ ~12 s; live / motion ~20 thẻ / RPC → ~2 s.
_DEFAULT_DISCOVER_CHANNEL = "live"


def _feed_clean_select(select: dict | None) -> dict[str, list[str]]:
    """Helper JsonKt.select = Map<String, List<String>> (landpage select_items). String đơn bị bỏ qua → bọc list."""
    clean: dict[str, list[str]] = {}
    for k, v in (select or {}).items():
        if isinstance(v, (list, tuple)):
            vals = [str(x).strip() for x in v if str(x or "").strip()]
        else:
            s = str(v or "").strip()
            vals = [s] if s else []
        if vals:
            clean[str(k)] = vals
    return clean


def _discover_channel_from_select(clean: dict[str, list[str]]) -> str:
    for g in clean.get("genre") or []:
        ch = _GENRE_TO_CHANNEL.get(str(g).strip().lower())
        if ch:
            return ch
    return _DEFAULT_DISCOVER_CHANNEL


def _feed_panel_rows() -> list[dict]:
    """Engine 3.x: facets Browse tách sang feed.panel."""
    try:
        raw = call("feed.panel", {}) or {}
    except HgRpcError as e:
        print(f"[hongguo] feed.panel lỗi: {e}", flush=True)
        return []
    return list(raw.get("rows") or []) if isinstance(raw, dict) else []


def _feed_via_discover(*, clean: dict[str, list[str]], panel: bool, session_id: str, offset: int, want: int) -> dict:
    """Browse Engine 3.x: discover.channel (cursor) + feed.panel. sessionId của Pineline = nextCursor của engine."""
    channel = _discover_channel_from_select(clean)
    seen: set[str] = set()
    ordered: list[dict] = []
    has_more = True
    next_cursor = (session_id or "").strip()
    guard = 0
    while has_more and len(ordered) < want and guard < 40:
        guard += 1
        params: dict[str, Any] = {"channel": channel}
        if next_cursor:
            params["cursor"] = next_cursor
        try:
            raw = call("discover.channel", params, timeout=45) or {}
        except HgRpcError as e:
            if not ordered:
                raise
            print(f"[hongguo] discover.channel dừng sớm: {e}", flush=True)
            has_more = False
            break
        batch = list(raw.get("cards") or [])
        before = len(ordered)
        for c in batch:
            cid = str(c.get("id") or "")
            if cid and cid not in seen:
                seen.add(cid)
                ordered.append(c)
        next_cursor = str(raw.get("nextCursor") or "")
        has_more = bool(raw.get("hasMore")) and bool(next_cursor)
        if not batch or len(ordered) == before:
            break
    return {
        "results": [_card_to_result(c) for c in ordered],
        "hasMore": has_more,
        "nextOffset": int(offset) + len(ordered),
        "rows": _feed_panel_rows() if panel else [],
        "sessionId": next_cursor,
        "backend": "rpc",
        "source": "discover.channel",
        "channel": channel,
        "n": len(ordered),
    }


def feed(
    *,
    offset: int = 0,
    select: dict[str, str] | None = None,
    panel: bool = False,
    session_id: str = "",
    limit: int = 48,
) -> dict:
    """Browse landpage — feed.page (+ trang tiếp theo session). Engine 3.x: feed.page lỗi / trang đầu trống →
    discover.channel + feed.panel (port V2 2026-12-01); sessionId khi đó là cursor của engine.

    Helper cố định ~20 card/lần (limit/size bị bỏ qua). Muốn 48/100 phải
    gọi lại feed.page với sessionId + nextOffset cho đủ ``limit``.

    select: map FilterRow.type → FilterItem.id (vd genre=short_play).
    panel=True: kèm selector rows (7 facet giống WinUI 2.x) — chỉ trang đầu.
    """
    want = max(1, min(200, int(limit or 48)))
    off0 = max(0, int(offset or 0))
    clean = _feed_clean_select(select)
    params: dict[str, Any] = {"offset": off0}
    if panel:
        params["panel"] = True
    if clean:
        params["select"] = clean
    sid = (session_id or "").strip()
    if sid:
        params["sessionId"] = sid
    feed_err: Exception | None = None
    try:
        raw = call("feed.page", params) or {}
        if not isinstance(raw, dict):
            raw = {}
    except HgRpcError as e:
        feed_err, raw = e, {}
    # Engine 3.x: feed.page lỗi, hoặc trang ĐẦU trống → discover.channel (+ feed.panel)
    if feed_err is not None or (not list(raw.get("cards") or []) and not sid):
        try:
            out = _feed_via_discover(clean=clean, panel=panel, session_id=sid, offset=off0, want=want)
        except HgRpcError as e:
            if feed_err is not None:
                raise HgRpcError(f"feed.page: {feed_err}; discover.channel: {e}") from e
            raise
        if feed_err is not None:
            print(f"[hongguo] feed.page lỗi ({feed_err}) → discover.channel n={out.get('n')}", flush=True)
        return out
    seen: set[str] = set()
    ordered: list[dict] = []
    rows = list(raw.get("rows") or [])
    session = str(raw.get("sessionId") or sid or "")
    has_more = bool(raw.get("hasMore"))
    next_off = raw.get("nextOffset")
    if next_off is None:
        next_off = off0 + len(list(raw.get("cards") or []))

    def _absorb(cards: list) -> None:
        for c in cards:
            cid = str(c.get("id") or "")
            if not cid or cid in seen:
                continue
            seen.add(cid)
            ordered.append(c)

    _absorb(list(raw.get("cards") or []))
    guard = 0
    while has_more and len(ordered) < want and guard < 25:
        guard += 1
        more_params: dict[str, Any] = {
            "offset": int(next_off or 0),
            "sessionId": session,
        }
        if clean:
            more_params["select"] = clean
        try:
            more = call("feed.page", more_params, timeout=45) or {}
        except HgRpcError:
            break
        batch = list(more.get("cards") or [])
        if not batch:
            has_more = bool(more.get("hasMore"))
            break
        before = len(ordered)
        _absorb(batch)
        if more.get("sessionId"):
            session = str(more.get("sessionId") or session)
        nxt = more.get("nextOffset")
        next_off = int(nxt) if nxt is not None else int(next_off or 0) + len(batch)
        has_more = bool(more.get("hasMore"))
        if len(ordered) == before:
            break

    # fix 2026-11-15: KHÔNG cắt ordered[:want] — nextOffset đã nằm SAU mọi thẻ đã gom, cắt là mất phim
    # (mỗi trang mất ~15 phim). Trả hết thẻ đã gom; hasMore theo engine.
    return {
        "results": [_card_to_result(c) for c in ordered],
        "hasMore": has_more,
        "nextOffset": int(next_off or (off0 + len(ordered))),
        "rows": rows,
        "sessionId": session,
        "backend": "rpc",
        "n": len(ordered),
    }


def library() -> dict:
    raw = call("library.get", {}) or {}
    entries = list(raw.get("entries") or [])
    # Lần đầu helper thường trả entries=[] — đợi/refresh lấy snapshot
    if not entries:
        try:
            call("library.refresh", {}, timeout=30)
        except HgRpcError:
            pass
        deadline = time.time() + 8.0
        while time.time() < deadline:
            ch = note("library.changed") or {}
            if ch.get("entries") is not None and not ch.get("scanning"):
                entries = list(ch.get("entries") or [])
                raw = {**raw, **{k: ch.get(k) for k in ("folder", "newSeasons") if k in ch}}
                break
            time.sleep(0.2)
        if not entries:
            raw = call("library.get", {}) or {}
            entries = list(raw.get("entries") or [])
    items = []
    for e in entries:
        sid = str(e.get("seriesId") or e.get("series_id") or "")
        title = e.get("title") or ""
        folder = e.get("folder") or ""
        name = Path(folder).name if folder else title
        eps = int(e.get("episodes") or 0)
        items.append({
            "name": name,
            "series_id": sid,
            "title": title,
            "local": eps,
            "total": eps,
            "new": 0,
            "fresh": 0,
            "score": "",
            "updated": e.get("updatedAt"),
            "size": e.get("bytes") or 0,
            "poster": bool(e.get("cover")),
            "cover": e.get("cover") or "",
            "folder": folder,
        })
    note_ch = note("library.changed") or {}
    new_seasons = note_ch.get("newSeasons")
    if new_seasons is None:
        new_seasons = raw.get("newSeasons") or []
    return {
        "items": items,
        "folder": raw.get("folder") or note_ch.get("folder"),
        "newSeasons": list(new_seasons or []),
        "backend": "rpc",
    }


def library_update_info() -> dict:
    """WinUI «Update info» — library.updateInfo."""
    return call("library.updateInfo", {}) or {"ok": True}


def library_refresh() -> dict:
    call("library.refresh", {})
    # events may follow
    time.sleep(0.3)
    return library()


_ACTIVE_STATES = frozenset({
    "downloading", "queued", "running", "pending", "waiting", "active", "paused",
    "preparing", "stalled",
})
_DONE_STATES = frozenset({"done", "completed", "finished", "complete"})
_FAIL_STATES = frozenset({"failed", "error", "fail"})
_DL_STOP_V = 3  # hot-reload marker — cancel one + retry license+reprove


def _job_state(j: dict) -> str:
    return str(j.get("state") or j.get("status") or "").strip().lower()


def _folder_basename(folder: str) -> str:
    """Tên thư mục tải = tên hiển thị đúng (snapshot hay để title rỗng)."""
    try:
        name = Path(folder or "").name.strip()
    except Exception:  # noqa: BLE001
        return ""
    if not name or name in (".", ".."):
        return ""
    return name


_title_cache: dict[str, str] = {}
_cover_cache: dict[str, str] = {}


def _enrich_title_cover(sid: str, *, need_title: bool, need_cover: bool) -> tuple[str, str]:
    if not sid or (not need_title and not need_cover):
        return "", ""
    if not need_title and sid in _cover_cache:
        return "", _cover_cache.get(sid) or ""
    if not need_cover and sid in _title_cache:
        return _title_cache.get(sid) or "", ""
    try:
        raw = call("series.detail", {"id": sid}, timeout=12) or {}
    except Exception:  # noqa: BLE001
        return "", ""
    title = str(raw.get("folderName") or raw.get("title") or "").strip()
    cover = str(raw.get("cover") or "").strip()
    if title:
        _title_cache[sid] = title
    if cover:
        _cover_cache[sid] = cover
    return title, cover


def _normalize_dl_job(j: dict) -> dict:
    out = dict(j or {})
    st = _job_state(out)
    out["state"] = st
    out["status"] = st
    out["series_id"] = str(out.get("seriesId") or out.get("series_id") or "")
    folder = str(out.get("folder") or "")
    title = str(out.get("title") or "").strip()
    # Ưu tiên tên folder trên đĩa (khớp Open folder); snapshot thường title=""
    title = _folder_basename(folder) or title
    cover = str(out.get("cover") or "").strip()
    sid = out["series_id"]
    if sid and (not title or not cover):
        et, ec = _enrich_title_cover(sid, need_title=not bool(title), need_cover=not bool(cover))
        title = title or et
        cover = cover or ec
    out["title"] = title
    out["cover"] = cover
    out["quality"] = out.get("quality") or ""
    out["folder"] = folder
    out["episodes"] = int(out.get("episodes") or 0)
    out["done"] = int(out.get("done") or 0)
    out["failed"] = int(out.get("failed") or 0)
    try:
        out["progress"] = float(out.get("progress") or 0)
    except (TypeError, ValueError):
        out["progress"] = 0.0
    out["bytes"] = int(out.get("bytes") or 0)
    out["bytesPerSecond"] = int(out.get("bytesPerSecond") or out.get("bytes_per_second") or 0)
    if st in _DONE_STATES:
        out["bucket"] = "done"
    elif st in _FAIL_STATES or out["failed"] > 0 and out["done"] == 0 and st not in _ACTIVE_STATES:
        out["bucket"] = "failed"
    elif st in _ACTIVE_STATES or (0 < out["progress"] < 1 and st not in _DONE_STATES):
        out["bucket"] = "active"
    else:
        out["bucket"] = st or "other"
    return out


def status() -> dict:
    snap = call("downloads.snapshot", {}) or {}
    jobs = [_normalize_dl_job(j) for j in list(snap.get("jobs") or [])]
    active = [j for j in jobs if j.get("bucket") == "active"]
    done = [j for j in jobs if j.get("bucket") == "done"]
    failed = [j for j in jobs if j.get("bucket") == "failed"]
    bps = sum(int(j.get("bytesPerSecond") or 0) for j in jobs)
    return {
        "running": bool(active),
        "mode": "rpc",
        "series": jobs,
        "jobs": jobs,
        "active": len(active),
        "done": len(done),
        "failed": len(failed),
        "all": len(jobs),
        "bytes_per_second": bps,
        "speed_mbs": round(bps / (1024 * 1024), 1),
        "backend": "rpc",
        "source": "downloads.snapshot",
    }


def cancel() -> dict:
    """Stop all active downloads (RPC chỉ có downloads.cancelAll)."""
    return call("downloads.cancelAll", {}) or {"ok": True, "stopped": "all"}


def clear_finished() -> dict:
    return call("downloads.clearFinished", {}) or {"ok": True}


def _active_jobs_from_snap(snap: dict | None = None) -> list[dict]:
    snap = snap if snap is not None else (call("downloads.snapshot", {}) or {})
    out = []
    for j in list(snap.get("jobs") or []):
        nj = _normalize_dl_job(j)
        if nj.get("bucket") == "active":
            out.append(nj)
    return out


def cancel_download(series_id: str) -> dict:
    """Stop 1 series.

    Helper 0.3.x không có downloads.cancel(seriesId) — chỉ cancelAll.
    Cách: cancelAll rồi re-queue các job active khác (giữ quality).
    """
    sid = str(series_id or "").strip()
    if not sid:
        raise HgRpcError("series_id trống")
    snap = call("downloads.snapshot", {}) or {}
    active = _active_jobs_from_snap(snap)
    target = next((j for j in active if str(j.get("series_id") or "") == sid), None)
    if not target:
        # Không còn active — coi như đã stop
        return {
            "ok": True,
            "stopped": sid,
            "restored": 0,
            "note": "not_active",
            "backend": "rpc",
        }
    others = [j for j in active if str(j.get("series_id") or "") != sid]
    call("downloads.cancelAll", {})
    restored = 0
    if others:
        requests = []
        for j in others:
            req: dict[str, Any] = {"seriesId": str(j.get("series_id") or "")}
            q = str(j.get("quality") or "").strip()
            if q:
                req["quality"] = q
            if req["seriesId"]:
                requests.append(req)
        if requests:
            try:
                _ensure_licensed_quiet()
                call("downloads.add", {"requests": requests})
                restored = len(requests)
            except Exception as e:  # noqa: BLE001
                return {
                    "ok": True,
                    "stopped": sid,
                    "restored": 0,
                    "restore_error": str(e),
                    "backend": "rpc",
                }
    return {
        "ok": True,
        "stopped": sid,
        "restored": restored,
        "backend": "rpc",
    }


def remove_download(series_id: str) -> dict:
    """Xóa khỏi danh sách. Đang tải → stop (cancel) thay vì báo lỗi under way."""
    sid = str(series_id or "").strip()
    if not sid:
        raise HgRpcError("series_id trống")
    try:
        return call("downloads.remove", {"seriesId": sid}) or {"ok": True}
    except HgRpcError as e:
        msg = str(e).lower()
        if "under way" in msg or "cancel it instead" in msg or "cancel" in msg:
            return cancel_download(sid)
        raise


def retry_download(series_id: str) -> dict:
    """Thử lại job failed — cần license giống downloads.add."""
    sid = str(series_id or "").strip()
    if not sid:
        raise HgRpcError("series_id trống")
    _ensure_licensed_quiet()
    try:
        return call("downloads.retry", {"seriesId": sid}) or {"ok": True, "retried": sid}
    except HgRpcError as e:
        msg = str(e).lower()
        # Helper báo đang chờ licence / mất proof sau spawn lại → prove force rồi thử 1 lần
        if "licence" in msg or "license" in msg:
            try:
                import agents.hongguo_license_ensure as _lic  # noqa: PLC0415
                _lic.ensure_licensed(force=True)
                return call("downloads.retry", {"seriesId": sid}) or {"ok": True, "retried": sid}
            except HgRpcError as e2:
                raise HgRpcError(
                    f"Hongguo cần license để retry. Chi tiết: {e2}",
                    code=getattr(e2, "code", None) or -32010,
                    data={"reason": "need_license"},
                ) from e2
        raise


def _ensure_licensed_quiet() -> None:
    # 2026-11-15: không còn Hongguo 1 «classic» → không còn trường hợp cấm prove license
    try:
        import agents.hongguo_license_ensure as _lic  # noqa: PLC0415

        _lic.ensure_or_raise()
    except HgRpcError:
        raise
    except Exception as e:  # noqa: BLE001
        # Không nhét activate log dài vào message (UI alert sẽ nổ)
        msg = str(e)
        if len(msg) > 180:
            msg = msg[:180] + "…"
        raise HgRpcError(
            f"Hongguo license ensure lỗi: {msg}",
            code=-32010,
            data={"reason": "need_license"},
        ) from e


def submit(
    series_ids: list[str],
    scores: dict | None = None,
    quality: str | None = None,
) -> dict:
    ids = [str(x).strip() for x in series_ids if str(x).strip()]
    if not ids:
        raise HgRpcError("series_ids trống")
    _ensure_licensed_quiet()
    q = (quality or "").strip() or None
    if not q:
        try:
            q = str((settings_get() or {}).get("quality") or "").strip() or None
        except Exception:  # noqa: BLE001
            q = None
    requests = []
    for sid in ids:
        req: dict[str, Any] = {"seriesId": sid}
        if scores and sid in scores:
            req["score"] = scores[sid]
        if q:
            req["quality"] = q
        requests.append(req)
    try:
        return call("downloads.add", {"requests": requests}) or {}
    except HgRpcError as e:
        # license chưa inject vào helper spawn riêng
        if e.code == -32010 or "licence" in str(e).lower() or "license" in str(e).lower():
            raise HgRpcError(
                "Hongguo 2.x RPC cần license proof để tải "
                f"(license.status có thể đang 'none'). Chi tiết: {e}",
                code=e.code,
                data={"reason": "need_license", **(e.data or {} if isinstance(e.data, dict) else {})},
            ) from e
        raise


def library_download_new_seasons() -> dict:
    _ensure_licensed_quiet()
    try:
        return call("library.downloadNewSeasons", {}) or {}
    except HgRpcError as e:
        if e.code == -32010 or "key" in str(e).lower() or "proof" in str(e).lower():
            raise HgRpcError(
                "downloadNewSeasons cần Hongguo key/license proof trên helper RPC. "
                f"{e}",
                code=e.code,
                data={"reason": "need_license"},
            ) from e
        raise


def resolve_link(text: str) -> dict:
    return call("links.resolve", {"text": text}) or {}


_PLAY_ROOTS = (
    Path(r"D:\Temp\hongguo-player"),
    Path(r"D:\PinelineV2_tmp\hongguo-player"),
    Path(r"D:\PinelineV4_tmp\hongguo-player"),
    Path(r"D:\PinelineV5_tmp\hongguo-player"),
    Path(os.environ.get("TEMP") or os.environ.get("TMP") or ".") / "hongguo-player",
    Path(os.environ.get("LOCALAPPDATA") or ".") / "Temp" / "hongguo-player",
)
_play_sessions: dict[int, dict[str, Any]] = {}
# sid|ep|quality -> path (tái dùng file đã prepare — Play lần 2 gần như tức thì)
_play_cache: dict[str, str] = {}
_play_jobs: dict[str, dict[str, Any]] = {}
_PLAY_CACHE_FILE = Path(
    os.environ.get("TEMP") or os.environ.get("TMP") or r"D:\PinelineV2_tmp"
) / "hongguo_play_cache.json"
# Preview mặc định nhẹ — 1080p làm chờ hàng phút
_PREVIEW_QUALITY_DEFAULT = "480p"
_PREVIEW_QUALITY_ALLOW = frozenset({"360p", "480p", "540p", "720p"})


def _play_cache_key(series_id: str, episode: int, quality: str) -> str:
    return f"{series_id}|{int(episode)}|{(quality or '').strip().lower()}"


def _play_cache_load() -> None:
    global _play_cache
    if _play_cache:
        return
    try:
        if _PLAY_CACHE_FILE.is_file():
            raw = json.loads(_PLAY_CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                _play_cache = {str(k): str(v) for k, v in raw.items() if v}
    except Exception:  # noqa: BLE001
        _play_cache = {}


def _play_cache_save() -> None:
    try:
        _PLAY_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _PLAY_CACHE_FILE.write_text(
            json.dumps(_play_cache, ensure_ascii=False, indent=0),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001
        pass


def _preview_quality(quality: str | None) -> str:
    q = (quality or "").strip().lower()
    if q in _PREVIEW_QUALITY_ALLOW:
        return q
    # 1080p / trống → 480p (nhanh)
    return _PREVIEW_QUALITY_DEFAULT


def _play_path_allowed(p: Path) -> bool:
    try:
        rp = p.resolve()
    except OSError:
        return False
    for root in _PLAY_ROOTS:
        try:
            rr = root.resolve()
        except OSError:
            continue
        if rp == rr or rr in rp.parents:
            return True
    return False


def playback_stop(session: int | None = None) -> dict:
    """Dừng session playback (best-effort)."""
    params: dict[str, Any] = {}
    if session is not None:
        params["session"] = int(session)
    else:
        # lấy session mới nhất đã biết
        cur = note("playback.state") or {}
        if cur.get("session") is not None:
            params["session"] = int(cur["session"])
    if not params:
        return {"ok": True, "skipped": True}
    try:
        call("playback.stop", params, timeout=15)
    except HgRpcError:
        try:
            call("playback.ended", params, timeout=15)
        except HgRpcError:
            pass
    return {"ok": True, **params}


def playback_prepare(
    series_id: str,
    *,
    episode: int = 1,
    quality: str | None = None,
    timeout: float = 120.0,
    force: bool = False,
) -> dict:
    """Chuẩn bị tập xem thử qua helper (tải về hongguo-player/*.mp4).

    Cần license prove trên cùng helper. Trả ``path`` local khi ``state=ready``.
    Dùng cache đĩa nếu đã prepare cùng sid/ep/quality.
    """
    sid = str(series_id or "").strip()
    if not sid:
        raise HgRpcError("thiếu seriesId")
    ep = max(1, int(episode or 1))
    q = _preview_quality(quality)
    _play_cache_load()
    ck = _play_cache_key(sid, ep, q)
    if not force:
        cached = _play_cache.get(ck) or ""
        if cached:
            p = Path(cached)
            if p.is_file() and _play_path_allowed(p) and p.stat().st_size > 100_000:
                # session ảo âm để stream qua cache (không đụng helper session)
                sess = -abs(hash(ck)) % 1_000_000_000 or -1
                info = {
                    "ok": True,
                    "session": int(sess),
                    "path": str(p),
                    "quality": q,
                    "state": "ready",
                    "series_id": sid,
                    "episode": ep,
                    "backend": "rpc",
                    "cached": True,
                }
                _play_sessions[int(info["session"])] = info
                return info

    _ensure_licensed_quiet()
    # dừng session cũ nếu còn (tránh kẹt preparing)
    try:
        playback_stop()
    except Exception:  # noqa: BLE001
        pass
    params: dict[str, Any] = {"seriesId": sid, "episode": ep, "quality": q}
    with _lock:
        _notes.pop("playback.state", None)
    prep = call("playback.prepare", params, timeout=45) or {}
    session = int(prep.get("session") or 0)
    deadline = time.time() + max(20.0, float(timeout or 120))
    last: dict[str, Any] = {}
    while time.time() < deadline:
        st = dict(note("playback.state") or {})
        if st:
            last = st
            state = str(st.get("state") or "").lower()
            path = str(st.get("path") or "").strip()
            prog = st.get("progress")
            if state == "ready" and path:
                p = Path(path)
                if p.is_file() and _play_path_allowed(p):
                    info = {
                        "ok": True,
                        "session": int(st.get("session") or session or 0),
                        "path": str(p),
                        "quality": st.get("quality") or q,
                        "state": state,
                        "series_id": sid,
                        "episode": ep,
                        "backend": "rpc",
                        "cached": False,
                        "progress": 1.0,
                    }
                    _play_sessions[int(info["session"])] = info
                    _play_cache[ck] = str(p)
                    _play_cache_save()
                    return info
            if state == "failed":
                raise HgRpcError(
                    str(st.get("message") or "playback failed"),
                    data={"playback": st},
                )
            if prog is not None:
                last = {**st, "progress": prog}
        time.sleep(0.25)
    raise HgRpcError(
        "Tải preview quá lâu — bấm Retry (đã cache sẽ nhanh hơn)",
        data={"playback": last, "session": session},
    )


def playback_prepare_start(
    series_id: str,
    *,
    episode: int = 1,
    quality: str | None = None,
    force: bool = False,
) -> dict:
    """Chạy prepare nền — UI poll ``playback_job`` để hiện %.

    Cache hit → trả ready ngay (không spawn thread).
    """
    import uuid

    sid = str(series_id or "").strip()
    ep = max(1, int(episode or 1))
    q = _preview_quality(quality)
    _play_cache_load()
    if not force:
        ck = _play_cache_key(sid, ep, q)
        cached = _play_cache.get(ck) or ""
        if cached:
            p = Path(cached)
            if p.is_file() and _play_path_allowed(p) and p.stat().st_size > 100_000:
                sess = -abs(hash(ck)) % 1_000_000_000 or -1
                info = {
                    "ok": True,
                    "session": int(sess),
                    "path": str(p),
                    "quality": q,
                    "cached": True,
                    "series_id": sid,
                    "episode": ep,
                    "backend": "rpc",
                }
                _play_sessions[int(sess)] = info
                ticket = f"cache-{sess}"
                _play_jobs[ticket] = {
                    "status": "ready",
                    "progress": 1.0,
                    "ok": True,
                    "session": sess,
                    "url": f"/api/hg/playback/stream?session={sess}",
                    "quality": q,
                    "cached": True,
                    "local": True,
                    "backend": "rpc",
                    "free": 3,
                    "series_id": sid,
                    "episode": ep,
                }
                return {"ok": True, "ticket": ticket, **_play_jobs[ticket]}

    ticket = uuid.uuid4().hex[:12]
    _play_jobs[ticket] = {
        "status": "preparing",
        "progress": 0.0,
        "ok": False,
        "series_id": sid,
        "episode": ep,
        "quality": q,
    }

    def _run() -> None:
        try:
            # theo dõi progress từ notes trong lúc prepare
            def _watch() -> None:
                while True:
                    job = _play_jobs.get(ticket) or {}
                    if job.get("status") in ("ready", "failed"):
                        return
                    st = dict(note("playback.state") or {})
                    if st.get("progress") is not None:
                        try:
                            _play_jobs[ticket]["progress"] = float(st.get("progress") or 0)
                        except (TypeError, ValueError):
                            pass
                    time.sleep(0.3)

            threading.Thread(target=_watch, name=f"hg-pv-watch-{ticket}", daemon=True).start()
            info = playback_prepare(sid, episode=ep, quality=q, timeout=120, force=force)
            _play_jobs[ticket] = {
                "status": "ready",
                "progress": 1.0,
                "ok": True,
                "session": info["session"],
                "url": f"/api/hg/playback/stream?session={info['session']}",
                "quality": info.get("quality"),
                "cached": bool(info.get("cached")),
                "series_id": sid,
                "episode": ep,
                "local": True,
                "backend": "rpc",
                "free": 3,
            }
        except Exception as e:  # noqa: BLE001
            _play_jobs[ticket] = {
                "status": "failed",
                "progress": 0.0,
                "ok": False,
                "error": str(e),
                "series_id": sid,
                "episode": ep,
                "quality": q,
            }

    threading.Thread(target=_run, name=f"hg-pv-{ticket}", daemon=True).start()
    return {"ok": True, "ticket": ticket, "status": "preparing", "progress": 0.0, "quality": q}


def playback_job(ticket: str) -> dict:
    t = str(ticket or "").strip()
    job = _play_jobs.get(t)
    if not job:
        return {"ok": False, "status": "missing", "error": "unknown ticket"}
    out = dict(job)
    # cập nhật progress từ note nếu còn preparing
    if out.get("status") == "preparing":
        st = dict(note("playback.state") or {})
        if st.get("progress") is not None:
            try:
                out["progress"] = float(st.get("progress") or 0)
                _play_jobs[t]["progress"] = out["progress"]
            except (TypeError, ValueError):
                pass
    return out


def playback_session_path(session: int) -> Path | None:
    info = _play_sessions.get(int(session or 0))
    if not info:
        # fallback: note hiện tại
        st = dict(note("playback.state") or {})
        if int(st.get("session") or 0) == int(session) and st.get("path"):
            info = {"path": st["path"]}
    if not info:
        return None
    p = Path(str(info.get("path") or ""))
    if p.is_file() and _play_path_allowed(p):
        return p
    return None



def series_detail(series_id: str) -> dict:
    sid = str(series_id or "").strip()
    if not sid:
        raise HgRpcError("thiếu series id")
    raw = call("series.detail", {"id": sid}) or {}
    eps = raw.get("episodes")
    if isinstance(eps, list):
        episode_cnt: int | list | None = eps  # bridge normalize → int + giữ list
    elif isinstance(eps, (int, float)):
        episode_cnt = int(eps)
    else:
        episode_cnt = eps
    return {
        "series_id": str(raw.get("id") or sid),
        "title": raw.get("title"),
        "cover": raw.get("cover"),
        "intro": raw.get("intro"),
        "complete": raw.get("complete"),
        "tags": raw.get("tags"),
        "cast": raw.get("cast"),
        "episode_cnt": episode_cnt,
        "folderName": raw.get("folderName"),
        "backend": "rpc",
        "raw": raw,
    }


def series_seasons(series_id: str) -> dict:
    sid = str(series_id or "").strip()
    if not sid:
        raise HgRpcError("thiếu series id")
    raw = call("series.seasons", {"id": sid}) or {}
    seasons = []
    for s in (raw.get("seasons") or []):
        seasons.append({
            "series_id": str(s.get("id") or ""),
            "title": s.get("title") or "",
            "season": s.get("season"),
            "episodes": s.get("episodes") or 0,
            "cover": s.get("cover") or "",
            "upcoming": bool(s.get("upcoming")),
        })
    return {"series_id": sid, "seasons": seasons, "backend": "rpc"}


_DEFAULT_QUALITIES = [
    {"quality": q, "plays": True, "uses": q, "bytesPerSecond": 0}
    for q in ("1080p", "720p", "540p", "480p", "360p")
]
_SERIES_QUALITIES_FALLBACK = True


def series_qualities(series_id: str) -> dict:
    """Quality ladder mặc định.

    Không gọi RPC `series.qualities` — helper 0.3.x hay crash/timeout
    («catalog service didn't answer») → 502 + chết process. Play/Download
    chỉ cần ladder chuẩn; prepare chọn quality theo request.
    """
    sid = str(series_id or "").strip()
    if not sid:
        raise HgRpcError("thiếu series id")
    return {
        "series_id": sid,
        "qualities": list(_DEFAULT_QUALITIES),
        "backend": "rpc",
        "fallback": True,
    }



def series_related(series_id: str, limit: int = 24) -> dict:
    """Port V2: WinUI «More like this» — Engine 3.x series.related."""
    sid = str(series_id or "").strip()
    if not sid:
        raise HgRpcError("thiếu series id")
    lim = max(1, min(48, int(limit or 24)))
    raw = call("series.related", {"id": sid, "limit": lim}, timeout=20) or {}
    cards = raw.get("cards") or raw.get("results") or raw.get("items") or []
    results = []
    for c in cards:
        if not isinstance(c, dict):
            continue
        try:
            results.append(_card_to_result(c))
        except Exception as e:  # noqa: BLE001
            print(f"[hongguo] series.related: thẻ lạ ({e}) — dùng trường cơ bản", flush=True)
            sid2 = str(c.get("id") or c.get("series_id") or "")
            if sid2:
                results.append({"series_id": sid2, "title": c.get("title") or "", "cover": c.get("cover") or "",
                                "episode_cnt": c.get("episode_cnt") or c.get("episodes"), "score": c.get("score")})
    return {"series_id": sid, "results": results[:lim], "n": len(results[:lim]), "backend": "rpc"}


def settings_get() -> dict:
    return call("settings.get", {}) or {}


def settings_update(patch: dict | None = None) -> dict:
    """WinUI settings.update — params = {patch: {...}}."""
    patch = dict(patch or {})
    if not patch:
        return settings_get()
    return call("settings.update", {"patch": patch}) or settings_get()


def _idle_watch() -> None:
    global _last_used
    while True:
        time.sleep(30)
        if _IDLE_SEC <= 0:
            continue
        with _lock:
            if _proc is None or _proc.poll() is not None:
                continue
            if time.time() - _last_used <= _IDLE_SEC:
                continue
            if _has_active_downloads_unlocked():
                _last_used = time.time()
                continue
            _kill_unlocked()


def cleanup_machine_orphans() -> dict:
    """CLI/ops: kill mọi MainKt Pineline (không đụng WinUI)."""
    with _lock:
        keep = _proc.pid if (_proc is not None and _proc.poll() is None) else None
    n = reap_orphan_helpers(keep_pid=keep, only_children=False)
    return {"killed": n, "kept": keep}


threading.Thread(target=_idle_watch, name="hg-rpc-idle", daemon=True).start()
atexit.register(stop)
