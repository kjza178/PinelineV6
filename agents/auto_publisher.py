"""
auto_publisher.py — Tự động hoá toàn trình: Sau khi render xong → Tự tạo Metadata SEO
& Thumbnail 16:9 bằng Aurora AI → Tự Upload trực tiếp ngầm lên YouTube qua API.
"""
from __future__ import annotations

try:  # machine-config 11-11: key phụ thuộc máy (cổng/thư mục) — V5/V6 core/, V4 phẳng
    from core import machine as _machine
except ImportError:  # pragma: no cover
    import machine as _machine  # type: ignore
from state import job_state as js  # V6 F1: mọi ghi manifest qua state
import json
import os
import re
import threading
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

import core.film_db as film_db
import agents.meta_studio as meta_studio

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
CONFIG_FILE = DATA_DIR / "auto_publish_config.json"
YT_DIR = _machine.yt_uploader_dir()
DEFAULT_TOKEN_FILE = YT_DIR / "accounts" / "default" / "token.json"
SHARED_CLIENT_SECRET = YT_DIR / "client_secret.json"
UPLOAD_HISTORY_FILE = YT_DIR / "upload_history.jsonl"
STATE_FILE = DATA_DIR / "auto_publish_state.json"
SCAN_LOCK_FILE = DATA_DIR / ".auto_publish_scan"
GLOBAL_PUBLISH_LOCK_FILE = DATA_DIR / ".auto_publish_global.lock"
PUBLISH_QUEUE_FILE = DATA_DIR / "auto_publish_queue.json"
QUEUE_LOCK_FILE = DATA_DIR / ".auto_publish_queue"


_DEFAULT_DATA_DIR = DATA_DIR
_DEFAULT_ROOT = ROOT


def _work_dir(job_id: str = "") -> Path:
    """Thư mục job theo work root của instance (env) — fix 2026-11-14, trước cứng ROOT/"work".
    ROOT bị đặt riêng (test monkeypatch) → giữ ROOT/"work" như cũ."""
    if ROOT != _DEFAULT_ROOT:
        base = ROOT / "work"
    else:
        from core.instance import work_root_now
        base = work_root_now(ROOT / "work")
    return base / job_id if job_id else base


def _data_path(const: Path) -> Path:
    """Đường dẫn file runtime theo DATA_DIR HIỆN TẠI.

    Các hằng *_FILE ở trên tính lúc import. Nếu DATA_DIR bị đổi sau đó (test monkeypatch, instance khác)
    mà hằng vẫn trỏ thư mục mặc định → trả file cùng tên dưới DATA_DIR mới, để không ghi nhầm vào data/
    thật. Hằng đã bị đặt riêng (không còn nằm trong thư mục mặc định) thì giữ nguyên.
    """
    if DATA_DIR != _DEFAULT_DATA_DIR and const.parent == _DEFAULT_DATA_DIR:
        return DATA_DIR / const.name
    return const


# YouTube thường từ chối video >~12h; 11.5h + 64GiB = soft refuse (auto) / confirm (manual).
YT_MAX_DURATION_SEC = 41400
YT_HUGE_SIZE_BYTES = 64 * 1024 * 1024 * 1024

_lock = threading.Lock()
_scan_lock = threading.Lock()
_active_jobs: set[str] = set()
_worker_thread: threading.Thread | None = None
_drain_thread: threading.Thread | None = None
_stop_event = threading.Event()
# port lỗi V2 11-21 (skip-scan-publish): «Bỏ qua video đang đăng» trước chỉ gọi yt_uploader → không huỷ được upload
# chạy TRONG server. Cờ này được kiểm trước mỗi đoạn upload.
_skip_current = threading.Event()      # «bỏ qua» cho luồng KHÔNG có khoá (job, kênh) — tương thích cũ

# 2026-11-30: ĐĂNG SONG SONG — mỗi lượt đăng là 1 cặp (job, kênh). Cho phép: 1 video lên nhiều kênh CÙNG LÚC và
# nhiều video lên 1 kênh cùng lúc, tối đa upload_concurrency() lượt (YT_UPLOAD_CONCURRENCY, mặc định 2).
_tl = threading.local()                 # _tl.key = khoá (job, kênh) của lượt đăng đang chạy trên luồng này
_skip_keys: dict[str, threading.Event] = {}
_ACTIVE_INFO: dict[str, dict] = {}      # khoá → {job_id, account_id, title, stage, progress}
_split_locks: dict[str, threading.Lock] = {}
_dispatch_lock = threading.Lock()      # chỉ 1 bộ điều phối hàng đăng chạy một lúc (2026-12-01)


def upload_concurrency() -> int:
    """Số lượt đăng chạy cùng lúc (cả máy). YT_UPLOAD_CONCURRENCY trong pineline.config.json (1–4, mặc định 2)."""
    try:
        from core.config import get
        v = int(float(get("YT_UPLOAD_CONCURRENCY") or 2))
    except (TypeError, ValueError):
        v = 2
    return max(1, min(v, 4))


def _key(job_id: str, account_id: str | None) -> str:
    return f"{job_id}|{account_id or '*'}"


def _cur_key() -> str | None:
    return getattr(_tl, "key", None)


def _check_skip() -> None:
    """D9: điểm kiểm «Bỏ qua video đang đăng» giữa các bước (sinh tiêu đề, ảnh bìa, cắt phần, giữa các phần)."""
    k = _cur_key()
    ev = _skip_keys.get(k) if k else None
    if (ev is not None and ev.is_set()) or (k is None and _skip_current.is_set()) or _stop_event.is_set():
        raise UploadSkipped("người dùng bỏ qua video đang đăng")


class UploadSkipped(Exception):
    """Người dùng bấm «Bỏ qua video đang đăng»."""
_active_lock_paths: set[Path] = set()

# Trạng thái tiến trình tự động (hỗ trợ liên tiến trình qua file auto_publish_state.json)
AUTO_STATE: dict[str, Any] = {
    "current_job_id": None,
    "current_title": None,
    "file_size_mb": 0,
    "current_stage": "idle",  # "metadata", "thumbnail", "uploading", "idle"
    "progress_percent": 0,
    "last_published": None,
    "last_error": None,
    "queue_count": 0,
    "queued_jobs": [],
}


def get_auto_state() -> dict[str, Any]:
    """Lấy trạng thái tiến trình tự động xuất bản (đồng bộ liên tiến trình qua file)."""
    with _lock:
        if _data_path(STATE_FILE).is_file():
            try:
                data = json.loads(_data_path(STATE_FILE).read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    AUTO_STATE.update(data)
            except Exception:
                pass
        cur = dict(AUTO_STATE)
    # Bổ sung danh sách hàng chờ từ file queue liên tiến trình
    try:
        q_items = _read_publish_queue()
        q_ids = [it["job_id"] for it in q_items if it.get("job_id") and it.get("job_id") != cur.get("current_job_id")]
        cur["queued_jobs"] = q_ids
        if q_ids:
            cur["queue_count"] = max(int(cur.get("queue_count") or 0), len(q_ids))
    except Exception:
        pass
    return cur


def update_auto_state(**kwargs) -> dict[str, Any]:
    """Cập nhật trạng thái tiến trình và ghi đồng bộ ra file cho các tiến trình khác đọc.
    Luôn đọc lại STATE_FILE trước khi merge để tiến trình phụ (sidecar) không ghi đè
    trạng thái đang upload của tiến trình chính (server).
    """
    with _lock:
        if _data_path(STATE_FILE).is_file():
            try:
                disk_data = json.loads(_data_path(STATE_FILE).read_text(encoding="utf-8"))
                if isinstance(disk_data, dict):
                    AUTO_STATE.update(disk_data)
            except Exception:
                pass
        k = _cur_key()
        if k and k in _ACTIVE_INFO:     # đăng song song: tiến độ riêng từng lượt (UI đọc active_uploads)
            info = _ACTIVE_INFO[k]
            for src, dst in (("current_stage", "stage"), ("progress_percent", "progress"), ("current_title", "title"),
                             ("file_size_mb", "size_mb")):
                if src in kwargs and kwargs[src] is not None:
                    info[dst] = kwargs[src]
        kwargs["active_uploads"] = [dict(v) for v in _ACTIVE_INFO.values()]
        AUTO_STATE.update(kwargs)
        cur = dict(AUTO_STATE)
    try:
        from core.fileio import atomic_write_json
        atomic_write_json(_data_path(STATE_FILE), cur)
    except Exception as e:  # noqa: BLE001
        print(f"[auto-publish] ghi trạng thái lỗi: {e}", flush=True)
    try:                         # 2026-11-30: UI không polling — đẩy tiến độ đăng qua SSE
        from events.bus import bus
        bus.publish("auto_publish.state", {"active_uploads": cur.get("active_uploads") or [],
                                           "queue_count": cur.get("queue_count") or 0,
                                           "last_error": cur.get("last_error")})
    except Exception as e:  # noqa: BLE001
        print(f"[auto-publish] phát sự kiện trạng thái lỗi: {e}", flush=True)
    return cur


def _read_publish_queue() -> list[dict[str, Any]]:
    if not _data_path(PUBLISH_QUEUE_FILE).is_file():
        return []
    try:
        data = json.loads(_data_path(PUBLISH_QUEUE_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_publish_queue(items: list[dict[str, Any]]) -> None:
    try:
        from core.fileio import atomic_write_json
        atomic_write_json(_data_path(PUBLISH_QUEUE_FILE), items)
    except Exception:
        pass


_SPLIT_PART_ID_RE = re.compile(r"^.+_p\d{2,}$", re.I)
_SPLIT_PART_TITLE_RE = re.compile(r"Phần\s*\d+\s*/\s*\d+", re.I)


def is_auto_split_part(job_id: str) -> bool:
    """True nếu job là mảnh auto-split (…_p01) — chỉ parent Full được upload."""
    jid = str(job_id or "").strip()
    if not jid:
        return False
    if _SPLIT_PART_ID_RE.match(jid):
        return True
    mf = _work_dir(jid) / "manifest.json"
    if not mf.is_file():
        return False
    try:
        data = json.loads(mf.read_text(encoding="utf-8"))
    except Exception:
        return False
    req = data.get("request") or {}
    if req.get("parent_job_id"):
        return True
    title = str(
        req.get("title")
        or (data.get("meta") or {}).get("title")
        or req.get("part_title")
        or ""
    )
    return bool(_SPLIT_PART_TITLE_RE.search(title))


def _enqueue_job_record(
    job_id: str,
    privacy: str | None = None,
    schedule_hours: float | None = None,
    force: bool = False,
    allow_oversized: bool = False,
    account_id: str | None = None,
) -> list[dict[str, Any]]:
    """Thêm job vào hàng chờ upload liên tiến trình (data/auto_publish_queue.json)."""
    job_id = str(job_id or "").strip()
    if not job_id:
        return _read_publish_queue()
    if is_auto_split_part(job_id):
        print(
            f"[auto-publish] Bỏ qua enqueue «{job_id}» — part auto-split (chỉ upload bản Full sau merge).",
            flush=True,
        )
        return _read_publish_queue()
    try:
        from core.fileio import file_lock
        with file_lock(_data_path(QUEUE_LOCK_FILE), timeout=5.0, stale_sec=30.0):
            items = _read_publish_queue()
            # 2026-11-27: 1 job có thể đăng NHIỀU kênh → bản ghi theo (job, kênh)
            existing = next((it for it in items if it.get("job_id") == job_id
                             and (it.get("account_id") or None) == (account_id or None)), None)
            if existing:
                if privacy is not None:
                    existing["privacy"] = privacy
                if schedule_hours is not None:
                    existing["schedule_hours"] = schedule_hours
                if force:
                    existing["force"] = True
                if allow_oversized:
                    existing["allow_oversized"] = True
                if account_id:
                    existing["account_id"] = account_id
            else:
                items.append({
                    "job_id": job_id,
                    "privacy": privacy,
                    "schedule_hours": schedule_hours,
                    "force": bool(force),
                    "allow_oversized": bool(allow_oversized),
                    "account_id": account_id or None,
                    "enqueued_at": time.time(),
                })
            # Sắp xếp hàng chờ theo thứ tự bộ & phần (P1 -> Pn)
            try:
                from core.job_queue import job_sort_key
                items.sort(key=lambda x: job_sort_key(x.get("job_id") or ""))
            except Exception:
                pass
            _write_publish_queue(items)
            return items
    except Exception:
        items = _read_publish_queue()
        if not any(it.get("job_id") == job_id and (it.get("account_id") or None) == (account_id or None)
                   for it in items):
            items.append({
                "job_id": job_id,
                "privacy": privacy,
                "schedule_hours": schedule_hours,
                "force": bool(force),
                "allow_oversized": bool(allow_oversized),
                "account_id": account_id or None,
                "enqueued_at": time.time(),
            })
            _write_publish_queue(items)
        return items


def _dequeue_job_record(job_id: str, account_id: str | None = "*") -> list[dict[str, Any]]:
    """Xoá job khỏi hàng chờ upload sau khi đã xử lý xong. account_id="*" = mọi kênh của job; còn lại chỉ bản ghi
    (job, kênh) đó (2026-11-27: 1 job đăng nhiều kênh)."""
    job_id = str(job_id or "").strip()

    def _keep(it: dict) -> bool:
        if it.get("job_id") != job_id:
            return True
        return account_id != "*" and (it.get("account_id") or None) != (account_id or None)
    try:
        from core.fileio import file_lock
        with file_lock(_data_path(QUEUE_LOCK_FILE), timeout=5.0, stale_sec=30.0):
            items = [it for it in _read_publish_queue() if _keep(it)]
            _write_publish_queue(items)
            return items
    except Exception as e:  # noqa: BLE001
        print(f"[auto-publish] khoá hàng chờ lỗi ({e}) — ghi không khoá", flush=True)
        items = [it for it in _read_publish_queue() if _keep(it)]
        _write_publish_queue(items)
        return items


def _sync_queue_state_badge() -> None:
    """Đồng bộ số lượng và danh sách job đang chờ upload vào auto_publish_state.json."""
    try:
        items = _read_publish_queue()
        st = get_auto_state()
        cur_jid = st.get("current_job_id") if st.get("current_stage") != "idle" else None
        waiting_ids = [it["job_id"] for it in items if it.get("job_id") and it.get("job_id") != cur_jid]
        update_auto_state(queue_count=len(waiting_ids), queued_jobs=waiting_ids)
    except Exception:
        pass


def touch_active_locks() -> None:
    """Làm mới mtime của các file lock đang giữ khi upload chunk lớn (tránh bị coi là stale)."""
    now = time.time()
    for lp in list(_active_lock_paths):
        try:
            if lp.exists():
                os.utime(lp, (now, now))
        except OSError:
            pass


def is_pid_alive(pid: int) -> bool:
    """Kiểm tra PID có đang chạy không (Windows: OpenProcess; hệ khác: tín hiệu 0)."""
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(int(pid), 0)
            return True
        except PermissionError:
            return True     # có tiến trình nhưng của user khác
        except OSError:
            return False
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return False
        try:
            # Port V2 2026-11-30 (upload-resume-orphan-pid): tiến trình ĐÃ CHẾT vẫn OpenProcess được (handle còn ai
            # giữ) → ô khoá mồ côi, «đang đăng 51%» tới 4 h. Phải hỏi mã thoát: còn chạy = STILL_ACTIVE (259).
            import ctypes.wintypes as _wt
            code = _wt.DWORD()
            if not kernel32.GetExitCodeProcess(h, ctypes.byref(code)):
                return True                 # không hỏi được → coi như còn (an toàn: không cướp khoá)
            return int(code.value) == 259
        finally:
            kernel32.CloseHandle(h)
    except Exception as e:  # noqa: BLE001
        print(f"[auto-publish] is_pid_alive({pid}): {e}", flush=True)
        return False


def _acc_tag(account_id: str | None) -> str:
    import re as _re
    return _re.sub(r"[^A-Za-z0-9_-]", "_", str(account_id or ""))[:64]


def get_job_lock_path(job_id: str, account_id: str | None = None) -> Path:
    """Khoá đăng của job (ưu tiên trong work/<job_id>). 2026-11-30: có kênh → khoá RIÊNG (job, kênh) — cùng 1 video
    đăng lên nhiều kênh cùng lúc được; không kênh = khoá chung như cũ."""
    w_dir = _work_dir(job_id)
    tag = _acc_tag(account_id)
    if w_dir.is_dir():
        return w_dir / (f".upload.{tag}.lock" if tag else ".upload.lock")
    return DATA_DIR / (f".upload_{job_id}.{tag}.lock" if tag else f".upload_{job_id}.lock")


def _job_lock_paths(job_id: str) -> list[Path]:
    """Mọi khoá đăng của job (chung + từng kênh)."""
    out: list[Path] = []
    w_dir = _work_dir(job_id)
    if w_dir.is_dir():
        out += list(w_dir.glob(".upload*.lock"))
    if DATA_DIR.is_dir():
        out += list(DATA_DIR.glob(f".upload_{job_id}*.lock"))
    return out


def acquire_job_lock(job_id: str, stale_sec: float = 14400.0,
                     account_id: str | None = None) -> tuple[int | None, Path, int | None]:
    """
    Chiếm lock liên tiến trình cho (job_id, kênh).
    Trả về (fd, lock_path, owner_pid).
    Nếu fd is not None: chiếm lock thành công.
    Nếu fd is None: job đang bị tiến trình owner_pid giữ lock.
    """
    lock_path = get_job_lock_path(job_id, account_id)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if lock_path.exists():
        try:
            content = lock_path.read_text(encoding="utf-8").strip().split()
            owner_pid = int(content[0]) if content else -1
            mtime = lock_path.stat().st_mtime
            if is_pid_alive(owner_pid) and (time.time() - mtime < stale_sec):
                return None, lock_path, owner_pid
            # PID đã chết hoặc lock quá hạn (stale) -> xoá lock cũ
            try:
                lock_path.unlink()
            except OSError:
                pass
        except Exception:
            pass

    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
        os.write(fd, f"{os.getpid()} {time.time():.0f} {job_id}\n".encode("utf-8"))
        _active_lock_paths.add(lock_path)
        return fd, lock_path, os.getpid()
    except (FileExistsError, PermissionError):
        try:
            content = lock_path.read_text(encoding="utf-8").strip().split()
            owner_pid = int(content[0]) if content else -1
            return None, lock_path, owner_pid
        except Exception:
            return None, lock_path, -1


def release_job_lock(fd: int | None, lock_path: Path | None) -> None:
    """Giải phóng lock liên tiến trình cho job."""
    if lock_path:
        _active_lock_paths.discard(lock_path)
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass
    if lock_path and lock_path.exists():
        try:
            lock_path.unlink()
        except OSError:
            pass


def acquire_global_publish_lock(
    job_id: str,
    wait_timeout: float = 14400.0,
    stale_sec: float = 14400.0,
) -> tuple[int | None, Path]:
    """
    Chiếm 1 «ô» khoá upload toàn cục liên tiến trình. 2026-11-30: tối đa upload_concurrency() lượt đăng cùng lúc
    (YT_UPLOAD_CONCURRENCY, mặc định 2; = 1 là tuần tự như trước). Hết ô → CHỜ tới khi có ô trống, không ghi đè /
    bỏ qua lượt nào.
    """
    base = _data_path(GLOBAL_PUBLISH_LOCK_FILE)
    base.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    logged_wait = False
    while not _stop_event.is_set():
        for lock_path in _global_slots(base):
            fd = _try_slot(lock_path, job_id, stale_sec)
            if fd is not None:
                return fd, lock_path
        if not logged_wait:
            print(f"[auto-publish] Job {job_id}: đủ {upload_concurrency()} lượt đang đăng — chờ có chỗ trống…", flush=True)
            logged_wait = True
            _sync_queue_state_badge()
        if time.time() - t0 > wait_timeout:
            return None, base
        time.sleep(2.0)
    return None, base


def _global_slots(base: Path) -> list[Path]:
    n = upload_concurrency()
    return [base] + [base.with_name(f"{base.name}.{k}") for k in range(1, n)]


def _try_slot(lock_path: Path, job_id: str, stale_sec: float) -> int | None:
    """Chiếm 1 ô khoá toàn cục (O_EXCL); ô của tiến trình chết / quá hạn thì dọn rồi chiếm."""
    if lock_path.exists():
        try:
            content = lock_path.read_text(encoding="utf-8").strip().split()
            owner_pid = int(content[0]) if content else -1
            if is_pid_alive(owner_pid) and (time.time() - lock_path.stat().st_mtime < stale_sec):
                return None
            lock_path.unlink()
        except (OSError, ValueError) as e:
            print(f"[auto-publish] đọc / dọn ô khoá {lock_path.name}: {e}", flush=True)
            return None
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
        os.write(fd, f"{os.getpid()} {time.time():.0f} {job_id}\n".encode("utf-8"))
        _active_lock_paths.add(lock_path)
        return fd
    except (FileExistsError, PermissionError):
        return None


def release_global_publish_lock(fd: int | None, lock_path: Path | None) -> None:
    """Giải phóng khoá upload toàn cục liên tiến trình."""
    if lock_path:
        _active_lock_paths.discard(lock_path)
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass
    if lock_path and lock_path.exists():
        try:
            lock_path.unlink()
        except OSError:
            pass


def is_any_job_uploading(stale_sec: float = 14400.0) -> tuple[bool, str | None]:
    """Kiểm tra xem có bất kỳ job nào đang trong quá trình tự động xuất bản không.
    Trả về (is_busy, active_job_id).
    """
    with _lock:
        if _active_jobs:
            return True, next(iter(_active_jobs)).split("|", 1)[0]
    for slot in _global_slots(_data_path(GLOBAL_PUBLISH_LOCK_FILE)):
        if not slot.exists():
            continue
        try:
            content = slot.read_text(encoding="utf-8").strip().split()
            owner_pid = int(content[0]) if content else -1
            owner_job = content[2] if len(content) > 2 else None
            if is_pid_alive(owner_pid) and (time.time() - slot.stat().st_mtime < stale_sec):
                return True, owner_job
        except (OSError, ValueError) as e:
            print(f"[auto-publish] đọc ô khoá {slot.name}: {e}", flush=True)
    st = get_auto_state()
    cur_jid = st.get("current_job_id")
    if cur_jid and st.get("current_stage") not in (None, "idle"):
        if is_job_uploading(cur_jid):
            return True, cur_jid
    return False, None


def is_job_uploading(job_id: str) -> bool:
    """Kiểm tra job có đang được xử lý upload ở bất kỳ tiến trình nào không."""
    with _lock:
        if any(k.split("|", 1)[0] == job_id for k in _active_jobs):
            return True
    for lock_path in _job_lock_paths(job_id):        # khoá chung + khoá từng kênh (2026-11-30)
        try:
            content = lock_path.read_text(encoding="utf-8").strip().split()
            owner_pid = int(content[0]) if content else -1
            if is_pid_alive(owner_pid) and (time.time() - lock_path.stat().st_mtime < 14400.0):
                return True
        except (OSError, ValueError) as e:
            print(f"[auto-publish] đọc khoá {lock_path.name}: {e}", flush=True)
    return False


def load_config() -> dict[str, Any]:
    """Tải cấu hình tự động upload."""
    default_cfg = {
        "enabled": True,                 # Bật/tắt tự động upload sau render
        "privacy": "unlisted",           # "unlisted", "public", "private"
        "schedule_hours": 0.0,           # 0 = đăng ngay theo privacy; >0 = hẹn giờ sau N tiếng (tự chuyển private + publishAt)
        "generate_ai_thumb": True,       # Dùng Aurora sinh ảnh 16:9 điện ảnh
        "include_poster_in_thumb": True, # Đặt thêm khung poster gốc ở góc phải
        "account_id": "default",         # Tài khoản trong Z:\yt_uploader\accounts
        "category_id": "24",             # 24 = Entertainment, 1 = Film & Animation
    }
    if not _data_path(CONFIG_FILE).is_file():
        return default_cfg
    try:
        cfg = json.loads(_data_path(CONFIG_FILE).read_text(encoding="utf-8"))
        default_cfg.update(cfg)
    except Exception:
        pass
    return default_cfg


def save_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Lưu cấu hình tự động upload."""
    current = load_config()
    current.update(cfg)
    _data_path(CONFIG_FILE).parent.mkdir(parents=True, exist_ok=True)
    _data_path(CONFIG_FILE).write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    return current


def _default_v6_account() -> str | None:
    try:
        from services import yt_accounts
        return yt_accounts.default_id()
    except Exception as e:  # noqa: BLE001
        print(f"[auto-publish] đọc kênh mặc định V6 lỗi: {e}", flush=True)
        return None


def get_youtube_service(account_id: str = "default"):
    r"""YouTube API service: kênh V6 (services/yt_accounts — đăng nhập trong app) trước; không có → tài khoản cũ
    trong yt_uploader\accounts."""
    try:
        from services import yt_accounts
        if yt_accounts.has(account_id):
            return yt_accounts.service(account_id)
        # D6 (2026-11-29): kênh V6 CÓ trong danh sách nhưng mất token → báo đăng nhập lại. Trước rơi về
        # yt_uploader\token.json = kênh KHÁC → video lên nhầm kênh.
        acc = yt_accounts.get(account_id)
        if acc:
            raise FileNotFoundError(f"Kênh «{acc.get('title') or account_id}» mất đăng nhập Google (thiếu token) — "
                                    "vào Cài đặt → Kênh YouTube, đăng nhập lại kênh này")
    except FileNotFoundError:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"[auto-publish] kênh V6 {account_id}: {e}", flush=True)
        raise
    tok_path = YT_DIR / "accounts" / account_id / "token.json"
    if not tok_path.is_file() and account_id in ("default", "", None):
        # Token cũ ở thư mục gốc yt_uploader CHỈ cho tài khoản mặc định cũ (D6: không dùng thay kênh có tên)
        tok_path = YT_DIR / "token.json"
    if not tok_path.is_file():
        raise FileNotFoundError(f"Chưa có Google OAuth token cho tài khoản '{account_id}' tại {tok_path}")

    data = json.loads(tok_path.read_text(encoding="utf-8"))
    creds = Credentials.from_authorized_user_info(data)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        tok_path.write_text(creds.to_json(), encoding="utf-8")

    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def format_youtube_title(ai_title: str, clean_name: str = "", season: int | None = None) -> str:
    """Chuẩn hoá tiêu đề YouTube theo format chuẩn: Phần X | [Tên phim] - [Hook].
    Tránh cắt ngang từ khi dài quá 95 ký tự.
    """
    title = str(ai_title or "").strip().lstrip("⭐").strip()
    s_num = season
    if not s_num:
        m_s = re.search(r'(?:phần|phan|mùa|mua|s|p|tập|tap)\s*([0-9]+)', (clean_name + " " + title), re.IGNORECASE)
        if m_s:
            s_num = int(m_s.group(1))

    # Loại bỏ hoàn toàn chữ Hán khỏi title
    if re.search(r'[\u4e00-\u9fff]', title):
        title = re.sub(r'[\u4e00-\u9fff]+', '', title)
        title = re.sub(r'\s{2,}', ' ', title).strip()

    title = re.sub(r'\*\*', '', title).strip()

    def _truncate_word_safe(text: str, max_len: int = 95) -> str:
        t = text.strip()
        if len(t) <= max_len:
            return t
        clipped = t[:max_len].rsplit(" ", 1)[0].rstrip(" ,.-:|–—")
        return clipped or t[:max_len]

    if s_num == -1:
        prefix = "Phần Cuối | "
    elif s_num:
        prefix = f"Phần {s_num} | "
    else:
        prefix = "Trọn Bộ | "
    # Nếu đã có định dạng Phần X | hoặc Trọn Bộ | thì chuẩn hoá và đổi : thành -
    if re.match(r'^(?:Phần|Tập|Mùa|Trọn\s*Bộ)\s*(?:\d+|Cuối)?\s*[|:\-–—]\s*', title, re.IGNORECASE):
        # Đổi dấu hai chấm thành gạch ngang
        title = re.sub(r'^((?:Phần|Tập|Mùa|Trọn\s*Bộ)\s*(?:\d+|Cuối)?\s*[|:\-–—]\s*[^:\-–—]+):\s*', r'\1 - ', title)
        if s_num == -1:
            title = re.sub(
                r'^(?:Phần|Tập|Mùa|Trọn\s*Bộ)\s*(?:\d+|Cuối)?\s*[|:\-–—]\s*',
                'Phần Cuối | ',
                title,
                flags=re.I,
            )
        elif s_num:
            title = re.sub(r'^(?:Phần|Tập|Mùa|Trọn\s*Bộ)\s*(?:\d+|Cuối)?\s*[|:\-–—]\s*', f'Phần {s_num} | ', title, flags=re.I)
        title = re.sub(r'\s{2,}', ' ', title).strip()
        return _truncate_word_safe(title, 95)

    # Nếu title đã có số phần trong câu (chuẩn cấu trúc Hán Việt, vd "... Phần 2"):
    if s_num and re.search(rf'\b(?:phần|mùa|tập)\s*{s_num}\b', title, re.IGNORECASE):
        return _truncate_word_safe(title, 95)

    # Bỏ các tiền tố / hậu tố P2, S2, (Phần 2) bị lặp lại trong thân câu
    clean_title = re.sub(r'\(?\s*(?:phần|phan|mùa|mua|s|p|tập|tap)\s*[0-9]+\s*\)?', '', title, flags=re.IGNORECASE)
    clean_title = re.sub(r'\s{2,}', ' ', clean_title).strip()
    clean_title = clean_title.lstrip(":-|–— ").strip()

    if ":" in clean_title and " - " not in clean_title:
        clean_title = clean_title.replace(":", " -", 1)

    if clean_name and clean_name.lower() not in clean_title.lower():
        clean_title = f"{clean_name} - {clean_title}"

    final = f"{prefix}{clean_title}"
    return _truncate_word_safe(final, 95)


def _sanitize_youtube_text(text: str, max_len: int = 5000) -> str:
    """Port V2 2026-11-30 (yt-invalid-description): YouTube Data API từ chối tiêu đề / mô tả có «<» «>»
    (HttpError 400 invalidDescription / invalidTitle — mô tả AI sinh hay ghi chú kiểu «Full >12h»). Bỏ <>, «\\n»
    viết chữ → xuống dòng thật, gộp dòng trống, cắt ≤ max_len (ở ranh giới dòng nếu được)."""
    import re as _re
    t = str(text or "").replace("\\n", "\n").replace("\r\n", "\n").replace("\r", "\n")
    t = t.replace("<", " ").replace(">", " ")
    t = _re.sub(r"[ \t]+\n", "\n", t)
    t = _re.sub(r"\n{3,}", "\n\n", t)
    t = _re.sub(r"[ \t]{2,}", " ", t).strip()
    if len(t) > max_len:
        t = t[:max_len].rsplit("\n", 1)[0].rstrip() or t[:max_len]
    return t


# ───────────── 2026-11-30: đăng tiếp (resumable upload session lưu ra đĩa) ─────────────
RESUME_MAX_AGE_SEC = 6 * 24 * 3600          # phiên upload YouTube sống ~1 tuần


def _resume_path(v_path: Path, account_id: str | None) -> Path:
    import hashlib
    st = v_path.stat()
    sig = f"{account_id or ''}|{v_path.resolve()}|{st.st_size}|{int(st.st_mtime)}"
    return _data_path(DATA_DIR / "yt_resume") / (hashlib.sha1(sig.encode("utf-8")).hexdigest()[:20] + ".json")


def _resume_save(sess: Path, uri: str, v_path: Path, account_id: str | None, title: str) -> None:
    try:
        old = json.loads(sess.read_text(encoding="utf-8")) if sess.is_file() else {}
    except (OSError, ValueError):
        old = {}
    if old.get("uri") == uri:
        return
    try:
        sess.parent.mkdir(parents=True, exist_ok=True)
        from core.fileio import atomic_write_json
        atomic_write_json(sess, {"uri": uri, "path": str(v_path), "account_id": account_id, "title": str(title)[:100],
                                 "created": time.time()})
    except OSError as e:
        print(f"[auto-upload] lưu phiên đăng tiếp lỗi: {e}", flush=True)


def _resume_mark_done(sess: Path, video_id: str) -> None:
    """Đăng xong → giữ phiên kèm video_id tới khi người gọi ghi link (resume_finish); chết trước đó → lần sau
    _resume_attach trả lại video này thay vì đăng trùng."""
    try:
        old = json.loads(sess.read_text(encoding="utf-8")) if sess.is_file() else {}
    except (OSError, ValueError):
        old = {}
    try:
        sess.parent.mkdir(parents=True, exist_ok=True)
        from core.fileio import atomic_write_json
        atomic_write_json(sess, {**old, "video_id": str(video_id), "done_at": time.time(),
                                 "created": old.get("created") or time.time()})
    except OSError as e:
        print(f"[auto-upload] ghi dấu đã đăng xong lỗi: {e}", flush=True)


def resume_finish(up_res: dict | None) -> None:
    """Người gọi đã ghi link (DB + manifest) → xoá phiên đăng tiếp."""
    p = (up_res or {}).get("resume_session")
    if p:
        _resume_drop(Path(p))


def _resume_drop(sess: Path) -> None:
    try:
        sess.unlink(missing_ok=True)
    except OSError as e:
        print(f"[auto-upload] xoá phiên đăng tiếp lỗi: {e}", flush=True)


def _resume_attach(req, sess: Path, v_path: Path):
    """Có phiên cũ còn hạn → gắn vào req và hỏi YouTube đã nhận bao nhiêu byte (PUT Content-Range: bytes */size).
    308 + Range → tải tiếp từ byte kế; 200/201 → phiên đã xong (trả response video); 404/410 / lỗi → bỏ phiên, tải mới."""
    if not sess.is_file():
        return None
    try:
        d = json.loads(sess.read_text(encoding="utf-8"))
        if d.get("video_id"):
            # Lượt trước đã đăng XONG nhưng chưa kịp ghi link vào DB/manifest (chết giữa chừng) → dùng lại video đó,
            # không đăng video thứ 2 (port ý V2 2026-11-30 «ghi yt_url sớm»).
            print(f"[auto-upload] {v_path.name} đã đăng xong ở lượt trước (video {d['video_id']}) — không đăng lại",
                  flush=True)
            return {"id": str(d["video_id"])}
        uri = str(d.get("uri") or "")
        if not uri or time.time() - float(d.get("created") or 0) > RESUME_MAX_AGE_SEC:
            _resume_drop(sess)
            return None
        size = v_path.stat().st_size
        resp, content = req.http.request(uri, method="PUT",
                                         headers={"Content-Range": f"bytes */{size}", "Content-Length": "0"})
        code = int(getattr(resp, "status", 0) or 0)
        if code in (200, 201):
            return json.loads(content.decode("utf-8") if isinstance(content, bytes) else content)
        if code == 308:
            rng = resp.get("range") or resp.get("Range") or ""
            done = int(rng.rsplit("-", 1)[-1]) + 1 if rng else 0
            req.resumable_uri = uri
            req.resumable_progress = done
            print(f"[auto-upload] ĐĂNG TIẾP {v_path.name}: YouTube đã nhận {done // (1024 * 1024)} / "
                  f"{size // (1024 * 1024)} MB — tải tiếp từ đó", flush=True)
            return None
        print(f"[auto-upload] phiên đăng tiếp hết hạn (HTTP {code}) — tải lại từ đầu", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[auto-upload] không đăng tiếp được ({type(e).__name__}: {e}) — tải lại từ đầu", flush=True)
    _resume_drop(sess)
    return None


def upload_to_youtube(
    video_path: str | Path,
    title: str,
    description: str,
    tags: list[str] | str,
    thumb_path: str | Path | None = None,
    privacy: str = "unlisted",
    publish_at: str | None = None,
    account_id: str = "default",
    category_id: str = "24",
) -> dict[str, Any]:
    """Upload trực tiếp video + thumbnail lên YouTube qua API v3."""
    v_path = Path(video_path)
    if not v_path.is_file():
        return {"ok": False, "error": f"Không tìm thấy file video: {video_path}"}

    try:
        yt = get_youtube_service(account_id)
    except Exception as e:
        return {"ok": False, "error": f"Lỗi khởi tạo YouTube Service: {e}"}

    # Chuẩn hoá và làm sạch tags (YouTube cấm '#', '<', '>', quotes, và giới hạn độ dài)
    raw_tags = tags if isinstance(tags, list) else [t.strip() for t in str(tags).split(",") if t.strip()]
    clean_tags = []
    total_tag_len = 0
    for t in raw_tags:
        t_str = re.sub(r'^[#＃]+', '', str(t).strip())
        t_str = re.sub(r'[<>"\'\n\r\t]', '', t_str).strip()
        if not t_str or len(t_str) < 2 or len(t_str) > 70:
            continue
        if total_tag_len + len(t_str) + 1 > 380:
            break
        if t_str not in clean_tags:
            clean_tags.append(t_str)
            total_tag_len += len(t_str) + 1

    # Chuẩn bị body metadata
    is_scheduled = bool(publish_at)
    status_dict: dict[str, Any] = {
        "privacyStatus": "private" if is_scheduled else privacy,
        "selfDeclaredMadeForKids": False,
    }
    if is_scheduled:
        status_dict["publishAt"] = publish_at

    body = {
        "snippet": {
            "title": _sanitize_youtube_text(title, 100).replace("\n", " "),
            "description": _sanitize_youtube_text(description, 5000),
            "tags": clean_tags[:30],
            "categoryId": str(category_id or "24"),
            "defaultLanguage": "vi",
        },
        "status": status_dict,
    }

    # Upload video bằng Resumable chunks 256MB
    print(f"[auto-upload] Bắt đầu upload {v_path.name} ({v_path.stat().st_size // (1024*1024)} MB) lên YouTube...", flush=True)
    # D9 (2026-11-29): KHÔNG clear cờ «Bỏ qua» ở đây — bấm lúc sinh tiêu đề / cắt phần / giữa 2 phần sẽ bị xoá mất.
    # Cờ được xoá khi bắt đầu job mới (_publish_job_internal) và sau khi đã bỏ qua.
    _check_skip()
    chunk = 64 * 1024 * 1024        # 2026-11-27: 256 MB → 64 MB để «Bỏ qua» có tác dụng nhanh (kiểm giữa các đoạn)
    media = MediaFileUpload(str(v_path), chunksize=chunk, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    # 2026-11-30: ĐĂNG TIẾP (resume) — phiên upload của YouTube lưu ra đĩa; đứt mạng / restart / tắt máy → lần sau
    # hỏi YouTube đã nhận bao nhiêu byte rồi tải TIẾP từ đó (không tải lại từ 0). Phiên đã xong ở phía YouTube → nhận
    # luôn video, không đăng trùng.
    sess = _resume_path(v_path, account_id)
    done_resp = _resume_attach(req, sess, v_path)
    if done_resp is not None:
        print(f"[auto-upload] phiên tải lên trước đã xong phía YouTube — dùng lại video {done_resp.get('id')}", flush=True)

    def _chunk_loop(rq) -> dict:
        resp = None
        while resp is None:
            _check_skip()
            touch_active_locks()
            # num_retries: lỗi mạng / 5xx tạm thời → thư viện tự thử lại đoạn đó (backoff), không bỏ cả video
            status, resp = rq.next_chunk(num_retries=5)
            touch_active_locks()
            if getattr(rq, "resumable_uri", None):
                _resume_save(sess, rq.resumable_uri, v_path, account_id, title)
            if status:
                prog = int(status.progress() * 100)
                update_auto_state(progress_percent=prog, current_stage="uploading")
                print(f"[auto-upload] Đang tải lên: {prog}%", flush=True)
        return resp

    response = done_resp
    try:
        if response is None:
            response = _chunk_loop(req)
    except UploadSkipped:
        _resume_drop(sess)                 # người dùng bỏ qua → không giữ phiên để «đăng tiếp»
        raise
    except Exception as e_up:
        err_str = str(e_up)
        if "invalidTags" in err_str or "keywords" in err_str:
            print("[auto-upload] YouTube báo invalidTags -> Tự động bỏ tags và thử lại...", flush=True)
            body["snippet"]["tags"] = []
            _resume_drop(sess)             # phiên cũ mang tags lỗi → phiên mới
            media = MediaFileUpload(str(v_path), chunksize=chunk, resumable=True)
            req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
            response = _chunk_loop(req)
        else:
            raise

    video_id = response.get("id")
    if not video_id:
        _resume_drop(sess)
        return {"ok": False, "error": "Upload thành công nhưng không lấy được Video ID từ YouTube"}
    _resume_mark_done(sess, video_id)

    yt_url = f"https://youtu.be/{video_id}"
    print(f"[auto-upload] Upload hoàn tất! URL: {yt_url}", flush=True)

    # Đặt Thumbnail cho video nếu có
    if thumb_path and Path(thumb_path).is_file():
        try:
            print(f"[auto-upload] Đang upload thumbnail: {thumb_path}...", flush=True)
            yt.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumb_path), mimetype="image/jpeg", resumable=True)
            ).execute()
            print("[auto-upload] Đã đặt thumbnail thành công!", flush=True)
        except Exception as e_th:
            print(f"[auto-upload] Cảnh báo lỗi upload thumbnail (video vẫn up thành công): {e_th}", flush=True)

    return {
        "ok": True,
        "video_id": video_id,
        "yt_url": yt_url,
        "title": title,
        "privacy": body["status"]["privacyStatus"],
        "publish_at": publish_at,
        "resume_session": str(sess),
    }


def _revert_job_to_done(job_id: str, error_msg: str | None = None) -> None:
    """Hoàn trả trạng thái job về 'done' khi quá trình upload bị lỗi hoặc gián đoạn để không bị kẹt ở 'uploading'."""
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        w_dir = _work_dir(job_id)
        if (w_dir / "manifest.json").is_file():
            def _fn(d):
                if not d.get("yt_url"):
                    d["upload_status"] = "failed"
                elif d.get("upload_status") == "uploading":
                    # D12 (2026-11-29): đã đăng ≥1 kênh, kênh sau lỗi → trước giữ «uploading» mãi (kẹt). Về «uploaded»
                    # (kênh trước đã có link) + ghi lỗi để UI báo kênh lỗi.
                    d["upload_status"] = "uploaded"
                if error_msg:
                    d["upload_error"] = str(error_msg)
            js.mutate(w_dir, _fn)
    except Exception as e:  # noqa: BLE001
        print(f"[auto-publish] hoàn trạng thái upload {job_id} lỗi: {e}", flush=True)

    try:
        with film_db._lock, film_db.connect() as con:
            con.execute(
                "UPDATE films SET status = 'done', updated_at = ? WHERE job_id = ? AND (yt_url IS NULL OR yt_url = '')",
                (now_utc, job_id),
            )
    except Exception:
        pass


def _oversized_youtube_reasons(row: dict | None, out_path: str | Path | None) -> list[str]:
    """Lý do file quá dài/nặng cho YouTube (dùng từ chối auto-publish). 2026-11-29: bật tự chia phần
    (services/yt_split, mặc định bật) → không từ chối — file dài được cắt thành nhiều phần khi đăng."""
    reasons: list[str] = []
    try:
        from services import yt_split
        if yt_split.enabled():
            return reasons
    except Exception as e:  # noqa: BLE001
        print(f"[auto-publish] đọc cấu hình chia phần: {e}", flush=True)
    try:
        dur = float((row or {}).get("duration_sec") or 0)
    except Exception:
        dur = 0.0
    if dur > YT_MAX_DURATION_SEC:
        reasons.append(f"duration ~{dur/3600:.1f}h > 11.5h")
    try:
        p = Path(out_path) if out_path else None
        size = p.stat().st_size if p and p.is_file() else 0
    except Exception:
        size = 0
    if size >= YT_HUGE_SIZE_BYTES:
        reasons.append(f"size ~{size/(1024**3):.1f} GiB ≥ 64 GiB")
    return reasons



# ───────────── 2026-12-03: trạng thái đăng TỪNG (job, kênh) — trước lỗi chỉ in console / last_error chung ─────────────
# Ghi: manifest["yt_publish_status"][kênh] = {status, detail, at} (tab YouTube của job đọc), nhật ký hàng chờ
# (nút «Nhật ký», sống qua restart), sự kiện SSE «yt.publish» (UI báo ngay), và 1 dòng log console.
PUB_STATUS_VI = {"queued": "chờ đăng", "running": "đang đăng", "ok": "đã đăng", "error": "lỗi", "skipped": "bỏ qua"}


def _channel_name(account_id: str | None) -> str:
    acc = str(account_id or "")
    try:
        from services import yt_accounts
        return str((yt_accounts.get(acc) or {}).get("title") or acc)
    except Exception as e:  # noqa: BLE001
        print(f"[auto-publish] đọc tên kênh {acc}: {e}", flush=True)
        return acc


def _pub_note(job_id: str, account_id: str | None, status: str, detail: str = "") -> None:
    """Ghi trạng thái đăng của 1 cặp (job, kênh). Không bao giờ ném lỗi (chỉ log)."""
    acc = str(account_id or _default_v6_account() or "")
    ch = _channel_name(acc)
    detail = str(detail or "")[:500]
    at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[auto-publish] {job_id} → «{ch}»: {PUB_STATUS_VI.get(status, status)}{(' — ' + detail) if detail else ''}",
          flush=True)
    wd = _work_dir(job_id)
    if (wd / "manifest.json").is_file():
        try:
            def fn(d):
                cur = d.get("yt_publish_status") if isinstance(d.get("yt_publish_status"), dict) else {}
                cur[acc] = {"status": status, "detail": detail, "at": at, "channel": ch}
                d["yt_publish_status"] = cur
            js.mutate(wd, fn)
        except Exception as e:  # noqa: BLE001
            print(f"[auto-publish] {job_id}: ghi trạng thái đăng vào manifest lỗi: {e}", flush=True)
    if status != "running":
        try:
            import core.job_queue as jq
            # chỉ khi job thuộc work root của hàng chờ (test dùng thư mục tạm → không ghi nhật ký thật)
            if Path(jq.WORK_ROOT).resolve() != wd.parent.resolve():
                raise LookupError(f"work root khác ({wd.parent}) — bỏ ghi nhật ký")
            with jq._lock:
                jq._hist_push(job_id, "yt_" + status, f"YouTube «{ch}»: {PUB_STATUS_VI.get(status, status)}"
                              + (f" — {detail}" if detail else ""))
        except LookupError:
            pass
        except Exception as e:  # noqa: BLE001
            print(f"[auto-publish] {job_id}: ghi nhật ký lỗi: {e}", flush=True)
    try:
        from events.bus import bus
        bus.publish("yt.publish", {"job_id": job_id, "account_id": acc, "channel": ch, "status": status,
                                   "detail": detail})
    except Exception as e:  # noqa: BLE001
        print(f"[auto-publish] {job_id}: phát sự kiện yt.publish lỗi: {e}", flush=True)


def _note_result(job_id: str, account_id: str | None, res: Any) -> None:
    """Kết quả publish_job → trạng thái (job, kênh)."""
    r = res if isinstance(res, dict) else {}
    if r.get("ok") and r.get("queued") and r.get("skipped"):
        return                                           # cặp này đang chạy ở luồng khác — luồng đó tự ghi
    if r.get("ok"):
        _pub_note(job_id, account_id, "ok", str(r.get("yt_url") or "")
                  + (" (đã đăng từ trước)" if r.get("already_uploaded") else ""))
    elif r.get("skipped") and not r.get("error"):
        _pub_note(job_id, account_id, "skipped", str(r.get("reason") or r.get("message") or ""))
    else:
        _pub_note(job_id, account_id, "error", str(r.get("error") or r.get("message") or r.get("reason")
                                                    or "không rõ lỗi (xem console server)"))


def enqueue_publish(
    job_id: str,
    privacy: str | None = None,
    schedule_hours: float | None = None,
    force: bool = False,
    allow_oversized: bool = False,
    account_id: str | None = None,
) -> dict[str, Any]:
    """
    Đưa job vừa hoàn thành vào hàng đợi xuất bản tuần tự (không làm đứt quãng job đang upload).
    """
    job_id = str(job_id or "").strip()
    if not job_id:
        return {"ok": False, "error": "missing job_id"}
    if is_auto_split_part(job_id):
        return {
            "ok": False,
            "error": "skip_split_part",
            "skipped_split_part": True,
            "job_id": job_id,
            "message": "Part auto-split (Phần N/N) không đưa vào upload — chờ merge Full.",
        }

    try:
        film_db.sync_one(job_id)
    except Exception as e_sync:
        print(f"[auto-publish] Cảnh báo sync_one({job_id}): {e_sync}", flush=True)

    # Soft-refuse file quá dài trước khi xếp hàng (auto); manual UI truyền allow_oversized=True sau confirm.
    if not allow_oversized:
        row = film_db.get(job_id) or {}
        out_path = row.get("output_path")
        if not out_path or not Path(str(out_path)).is_file():
            cand = _work_dir(job_id) / "output.mp4"
            out_path = str(cand) if cand.is_file() else out_path
        reasons = _oversized_youtube_reasons(row, out_path)
        if reasons:
            msg = "Từ chối auto-publish: file quá dài/nặng cho YouTube (" + "; ".join(reasons) + ")"
            _pub_note(job_id, account_id, "error", msg + " — xác nhận đăng ở «Phim đã làm» để đăng vẫn")
            return {
                "ok": False,
                "error": msg,
                "refused_oversized": True,
                "need_confirm": True,
                "warnings": reasons,
                "job_id": job_id,
            }

    items = _enqueue_job_record(
        job_id,
        privacy=privacy,
        schedule_hours=schedule_hours,
        force=force,
        allow_oversized=allow_oversized,
        account_id=account_id,
    )
    _sync_queue_state_badge()
    print(f"[auto-publish] Đã xếp job {job_id} vào hàng đợi xuất bản (tổng hàng chờ: {len(items)}).", flush=True)
    _pub_note(job_id, account_id, "queued")
    _drain_publish_queue_async(manual=True)
    return {"ok": True, "queued": True, "job_id": job_id, "queue_size": len(items)}


# fix 2026-11-29 (bughunt D4): YouTube báo hết hạn mức → không chạy lại hàng đăng trong QUOTA_COOLDOWN_SEC
# (mỗi lần thử = sinh metadata bằng LLM/Aurora rồi mới lỗi). Đăng TAY (enqueue_publish) vẫn thử ngay.
QUOTA_COOLDOWN_SEC = float(os.getenv("YT_QUOTA_COOLDOWN_SEC") or 3 * 3600)
_quota_until = 0.0


def _drain_publish_queue_async(*, manual: bool = False) -> None:
    """Khởi chạy luồng nền xử lý tuần tự từng job trong hàng đợi nếu chưa có luồng drain nào đang chạy."""
    global _drain_thread, _quota_until
    if not manual and time.time() < _quota_until:
        return
    if manual:
        _quota_until = 0.0
    with _lock:
        if _drain_thread and _drain_thread.is_alive():
            return
        _drain_thread = threading.Thread(
            target=_drain_publish_queue_loop,
            name="auto-publish-drain",
            daemon=True,
        )
        _drain_thread.start()


def resume_queue_on_startup() -> int:
    """D5 (2026-11-29): restart server giữa lúc đăng → hàng đăng (data/auto_publish_queue.json) còn bản ghi nhưng không
    ai drain lại (v6: worker auto_publish tắt; drain chỉ được gọi khi có bản ghi MỚI) → video không bao giờ được đăng.
    Khi khởi động: job kẹt «uploading» (không tiến trình nào giữ khoá) → bỏ dấu kẹt; còn bản ghi → chạy drain.
    Bản ghi trong hàng = người dùng đã chọn đăng (tab YouTube / tự đăng) nên không phụ thuộc cờ auto_publish."""
    items = [it for it in _read_publish_queue() if _own_record(it)]
    if not items:
        return 0
    for jid in dict.fromkeys(str(it.get("job_id") or "").strip() for it in items):
        if not jid or is_job_uploading(jid):
            continue
        wd = _work_dir(jid)
        if not (wd / "manifest.json").is_file():
            continue
        try:
            def _unstick(d):
                if d.get("upload_status") == "uploading":
                    if d.get("yt_url"):
                        d["upload_status"] = "uploaded"     # review R7: đã đăng ≥1 kênh (như D12)
                    else:
                        d.pop("upload_status", None)
            js.mutate(wd, _unstick)
        except Exception as e:  # noqa: BLE001
            print(f"[auto-publish] bỏ dấu «uploading» kẹt của {jid} lỗi: {e}", flush=True)
    print(f"[auto-publish] khởi động: hàng đăng còn {len(items)} bản ghi → chạy tiếp", flush=True)
    _drain_publish_queue_async()
    return len(items)


def _is_yt_upload_limit_error(err: Any) -> bool:
    """True nếu YouTube báo hết hạn mức upload ngày (uploadLimitExceeded)."""
    s = str(err or "").lower()
    return (
        "uploadlimitexceeded" in s
        or "exceeded the number of videos they may upload" in s
        or ("upload" in s and "limit" in s and "exceed" in s)
    )


def _own_record(item: dict) -> bool:
    """Review R5 (2026-11-29): bản ghi hàng đăng thuộc instance NÀY (job có trong work root của tiến trình này).
    Hàng đăng nằm ở data/ của CÂY, dùng chung mọi instance cùng cây (v6 / test / prod)."""
    jid = str(item.get("job_id") or "").strip()
    return not jid or _work_dir(jid).is_dir()


def _drain_publish_queue_loop() -> None:
    """Điều phối hàng đăng: chạy tối đa upload_concurrency() lượt (job, kênh) CÙNG LÚC — 1 video lên nhiều kênh và nhiều
    video lên 1 kênh song song (2026-11-30; trước: lấy items[0] tuần tự). Chỉ bản ghi của instance này
    (_own_record). Hết hạn mức YouTube → ngừng nhận lượt mới (lượt đang chạy làm nốt)."""
    global _quota_until
    # fix 2026-12-01 (CI bắt được: 1 cặp (job, kênh) đăng 2 lần): CHỈ 1 bộ điều phối chạy một lúc — trước publish_job
    # xong tự gọi _drain_publish_queue_async → có lúc 2 bộ điều phối song song, bộ thứ 2 cầm danh sách hàng đăng CŨ
    # và chạy lại lượt vừa xong.
    while not _stop_event.is_set():
        if not _dispatch_lock.acquire(blocking=False):
            return
        try:
            _dispatch(running={})
        finally:
            _dispatch_lock.release()
        # bản ghi mới vào đúng lúc bộ điều phối kết thúc (lời gọi drain lúc đó bị khoá chặn) → chạy tiếp, không bỏ sót
        if time.time() < _quota_until or not any(_own_record(it) for it in _read_publish_queue()):
            return


def _record_still_queued(item: dict) -> bool:
    jid, acc = item.get("job_id"), item.get("account_id") or None
    return any(it.get("job_id") == jid and (it.get("account_id") or None) == acc for it in _read_publish_queue())


def _dispatch(running: dict) -> None:
    global _quota_until
    while not _stop_event.is_set():
        for k, t in list(running.items()):
            if not t.is_alive():
                running.pop(k, None)
        stop_new = time.time() < _quota_until
        items = [] if stop_new else [it for it in _read_publish_queue() if _own_record(it)]
        if not items and not running:
            _sync_queue_state_badge()
            break
        cap = upload_concurrency()
        for item in items:
            if len(running) >= cap:
                break
            jid = str(item.get("job_id") or "").strip()
            if not jid:
                _dequeue_job_record("")
                continue
            k = _key(jid, item.get("account_id") or _default_v6_account())
            with _lock:
                busy = k in _active_jobs
            if k in running or busy or not _record_still_queued(item):   # đọc lại hàng đăng NGAY trước khi chạy
                continue
            t = threading.Thread(target=_drain_one, args=(item,), name=f"auto-publish-{jid}", daemon=True)
            running[k] = t
            t.start()
        time.sleep(1.0)


def _drain_one(item: dict) -> None:
    """1 lượt đăng của hàng đăng (luồng riêng)."""
    global _quota_until
    jid = str(item.get("job_id") or "").strip()
    try:
        res = publish_job(
            jid,
            privacy=item.get("privacy"),
            schedule_hours=item.get("schedule_hours"),
            force=bool(item.get("force", False)),
            allow_oversized=bool(item.get("allow_oversized", False)),
            account_id=item.get("account_id") or None,
        )
        if isinstance(res, dict) and res.get("stop_queue"):
            _quota_until = time.time() + QUOTA_COOLDOWN_SEC
            print(f"[auto-publish] DỪNG nhận lượt đăng mới — YouTube uploadLimitExceeded (job {jid}). "
                  "Các bản ghi còn lại giữ trong hàng.", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[auto-publish] Lỗi khi xử lý hàng đợi cho job {jid}: {e}", flush=True)
        _pub_note(jid, item.get("account_id") or None, "error", f"{type(e).__name__}: {e}")
        if _is_yt_upload_limit_error(e):
            _quota_until = time.time() + QUOTA_COOLDOWN_SEC
            update_auto_state(last_error=f"Dừng upload: YouTube uploadLimitExceeded ({jid}): {e}",
                              current_stage="idle", current_job_id=None, progress_percent=0)
            return
        _dequeue_job_record(jid, item.get("account_id") or None)
        _sync_queue_state_badge()


def publish_job(
    job_id: str,
    privacy: str | None = None,
    schedule_hours: float | None = None,
    force: bool = False,
    allow_oversized: bool = False,
    account_id: str | None = None,
) -> dict[str, Any]:
    """
    Quy trình toàn diện: Sinh Metadata qua Aurora → Dựng Thumbnail 16:9 → Upload lên YouTube.
    Mỗi lượt = 1 cặp (job, kênh); tối đa upload_concurrency() lượt chạy cùng lúc (ô khoá GLOBAL_PUBLISH_LOCK_FILE.*),
    lượt sau chờ có ô trống (2026-11-30, trước: tuần tự 1 video).
    """
    job_id = str(job_id).strip()
    if not job_id:
        return {"ok": False, "error": "missing job_id"}
    if is_auto_split_part(job_id):
        _dequeue_job_record(job_id)
        _sync_queue_state_badge()
        return {
            "ok": False,
            "error": "skip_split_part",
            "skipped_split_part": True,
            "job_id": job_id,
            "message": "Part auto-split không upload — chờ merge Full.",
        }

    # Đảm bảo thông tin mới nhất của job đã có trong films.db trước khi kiểm tra
    try:
        film_db.sync_one(job_id)
    except Exception:
        pass

    # Soft-refuse oversized trước khi chiếm lock (manual UI set allow_oversized sau confirm).
    if not allow_oversized:
        row0 = film_db.get(job_id) or {}
        out0 = row0.get("output_path")
        if not out0 or not Path(str(out0)).is_file():
            cand0 = _work_dir(job_id) / "output.mp4"
            out0 = str(cand0) if cand0.is_file() else out0
        reasons0 = _oversized_youtube_reasons(row0, out0)
        if reasons0:
            msg = "Từ chối publish: file quá dài/nặng cho YouTube (" + "; ".join(reasons0) + ")"
            # review B9 (2026-11-29): gỡ bản ghi khỏi hàng đăng — trước để nguyên → luồng drain lấy lại items[0] mỗi
            # giây mãi mãi, mọi video sau bị chặn. Muốn đăng thì xác nhận ở UI (allow_oversized) để xếp lại.
            _pub_note(job_id, account_id, "error", msg + " — gỡ khỏi hàng đăng")
            _dequeue_job_record(job_id, account_id or None)
            _sync_queue_state_badge()
            return {
                "ok": False,
                "error": msg,
                "refused_oversized": True,
                "need_confirm": True,
                "warnings": reasons0,
                "job_id": job_id,
            }

    # Ghi nhận vào hàng chờ liên tiến trình để UI hiển thị số lượng phim đang chờ.
    # fix 2026-11-29 (bughunt D1): trước KHÔNG truyền account_id → thêm bản ghi (job, None) thừa; finally chỉ xoá
    # (job, kênh) → vòng sau đăng LẦN 2 lên kênh mặc định (force=True bỏ kiểm «đã đăng»).
    _enqueue_job_record(
        job_id,
        privacy=privacy,
        schedule_hours=schedule_hours,
        force=force,
        allow_oversized=allow_oversized,
        account_id=account_id,
    )
    _sync_queue_state_badge()

    # 2026-11-30: đăng song song — mỗi lượt là 1 cặp (job, kênh); cùng 1 cặp không chạy 2 lần, cặp khác chạy song song
    acc_eff = account_id or _default_v6_account()
    key = _key(job_id, acc_eff)
    with _lock:
        if key in _active_jobs:
            print(f"[auto-publish] {job_id} → kênh {acc_eff}: đang đăng trong tiến trình này.", flush=True)
            return {"ok": True, "queued": True, "skipped": True, "reason": "job already queued/active in current process"}
        _active_jobs.add(key)

    global_fd: int | None = None
    global_lp: Path | None = None
    lock_fd: int | None = None
    lock_path: Path | None = None
    result: dict[str, Any] = {"ok": False}
    _tl.key = key
    _skip_keys[key] = threading.Event()

    try:
        # 1. Chiếm 1 ô đăng (tối đa upload_concurrency() lượt cùng lúc, liên tiến trình)
        global_fd, global_lp = acquire_global_publish_lock(job_id)
        if global_fd is None:
            result = {"ok": False, "error": f"Quá thời gian chờ khoá upload toàn cục cho job {job_id}"}
            _note_result(job_id, acc_eff, result)
            return result

        # 2. Chiếm khoá riêng (job, kênh)
        lock_fd, lock_path, owner_pid = acquire_job_lock(job_id, account_id=acc_eff)
        if lock_fd is None:
            print(f"[auto-publish] {job_id} → kênh {acc_eff} đang được đăng bởi tiến trình PID {owner_pid}, bỏ qua.",
                  flush=True)
            result = {"ok": False, "skipped": True, "reason": f"job currently being published by PID {owner_pid}"}
            return result

        with _lock:
            _ACTIVE_INFO[key] = {"job_id": job_id, "account_id": acc_eff, "title": job_id, "stage": "metadata",
                                 "progress": 0}
        _pub_note(job_id, acc_eff, "running")
        try:
            result = _publish_job_internal(job_id, privacy=privacy, schedule_hours=schedule_hours, force=force,
                                           account_id=acc_eff)
        except Exception as e:  # noqa: BLE001
            _pub_note(job_id, acc_eff, "error", f"{type(e).__name__}: {e}")
            raise
        _note_result(job_id, acc_eff, result)
        return result
    finally:
        release_job_lock(lock_fd, lock_path)
        release_global_publish_lock(global_fd, global_lp)
        with _lock:
            _ACTIVE_INFO.pop(key, None)
        _skip_keys.pop(key, None)
        _tl.key = None
        update_auto_state()            # active_uploads cập nhật (bỏ lượt vừa xong)
        stop_q = bool(result.get("stop_queue") or result.get("upload_limit_exceeded"))
        if stop_q:
            # Giữ job (và phần còn lại) trong queue — hết hạn mức thì upload tiếp sẽ fail hàng loạt
            print(
                f"[auto-publish] Không dequeue / không drain tiếp — uploadLimitExceeded (job {job_id}).",
                flush=True,
            )
            _sync_queue_state_badge()
        else:
            _dequeue_job_record(job_id, account_id or None)
            with _lock:
                _active_jobs.discard(key)
            _sync_queue_state_badge()
            # Nếu vẫn còn job trong hàng đợi thì kích hoạt xử lý tiếp
            if _read_publish_queue() and not _stop_event.is_set():
                _drain_publish_queue_async()
        if stop_q:
            with _lock:
                _active_jobs.discard(key)


# ───────────── 2026-11-29: video dài hơn giới hạn YouTube (12 h) → chia nhiều phần khi đăng ─────────────
def _upload_parts_for(job_id: str, out_path: str | Path) -> list[dict]:
    """[{part, total, path, …}] — 1 phần = đăng nguyên file (ngắn, hoặc tắt YT_AUTO_SPLIT)."""
    from services import yt_split
    one = [{"part": 1, "total": 1, "path": str(out_path)}]
    if not yt_split.enabled():
        return one
    from engines.split_parts import probe_duration
    dur = probe_duration(out_path)
    if yt_split.n_parts_for(dur, Path(out_path).stat().st_size) <= 1:
        return one
    update_auto_state(current_stage="splitting", progress_percent=55)

    def _prog(k, n):
        touch_active_locks()
        update_auto_state(current_stage=f"cắt phần {k}/{n}")
    # 2026-11-30: 2 kênh cùng đăng 1 video dài song song → chỉ 1 luồng cắt, luồng kia dùng lại phần đã cắt
    with _lock:
        lk = _split_locks.setdefault(job_id, threading.Lock())
    with lk:
        return yt_split.ensure_parts(_work_dir(job_id), out_path, duration_sec=dur, on_progress=_prog)


def _split_done_urls(job_id: str, account_id: str) -> dict[str, str]:
    try:
        d = json.loads((_work_dir(job_id) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"[auto-publish] {job_id}: đọc manifest (phần đã đăng): {e}", flush=True)
        return {}
    allp = d.get("yt_upload_parts") if isinstance(d.get("yt_upload_parts"), dict) else {}
    cur = allp.get(str(account_id or "")) if isinstance(allp.get(str(account_id or "")), dict) else {}
    return {str(k): str(v) for k, v in cur.items() if v}


def _file_sig(path) -> str:
    """D10: chữ ký file gốc — render lại → khác → link phần cũ không còn đúng video. Review R9: chỉ CỠ file (chép /
    remux faststart đổi mtime mà không đổi nội dung → trước bị coi là bản mới → đăng trùng lại từ phần 1)."""
    try:
        st = Path(path).stat()
        return f"{st.st_size}"
    except (OSError, TypeError):
        return ""


def _save_split_url(job_id: str, account_id: str, total: int, k: int, url: str, sig: str = "") -> None:
    def fn(d):
        allp = d.get("yt_upload_parts") if isinstance(d.get("yt_upload_parts"), dict) else {}
        cur = allp.get(str(account_id or "")) if isinstance(allp.get(str(account_id or "")), dict) else {}
        if cur.get("_total") not in (None, total):          # số phần đổi (file gốc đổi) → bỏ link cũ
            cur = {}
        if sig and cur.get("_sig") not in (None, sig):       # D10: cùng số phần nhưng file gốc đã render lại
            cur = {}
        cur["_total"] = total
        if sig:
            cur["_sig"] = sig
        cur[str(k)] = url
        allp[str(account_id or "")] = cur
        d["yt_upload_parts"] = allp
    js.mutate(_work_dir(job_id), fn)


def _upload_split(job_id: str, parts: list[dict], *, title: str, desc: str, tags, thumb_path, privacy: str,
                  publish_at: str | None, account_id: str, category_id: str, src_sig: str = "") -> dict[str, Any]:
    """Đăng lần lượt từng phần; phần đã đăng (manifest.yt_upload_parts[kênh]) bỏ qua → lỗi giữa chừng đăng tiếp
    được, không đăng trùng. Trả như upload_to_youtube (yt_url = phần 1) + part_urls."""
    from services import yt_split
    n = len(parts)
    done = _split_done_urls(job_id, account_id)
    if done.get("_total") not in (None, str(n)):
        done = {}
    if src_sig and done.get("_sig") not in (None, src_sig):
        # D10 (2026-11-29): file gốc đã render lại → link phần cũ là video CŨ → đăng lại đủ phần
        print(f"[auto-publish] {job_id}: video đã render lại — bỏ link phần của bản cũ, đăng lại từ phần 1", flush=True)
        done = {}
    if all(done.get(str(int(p["part"]))) for p in parts):
        # D14: mọi phần (của ĐÚNG bản này) đã lên kênh này — nói rõ là không đăng gì mới
        print(f"[auto-publish] {job_id}: mọi {n} phần đã đăng lên kênh {account_id} trước đó — không đăng lại", flush=True)
    urls: list[str] = []
    first_id = ""
    for p in parts:
        k = int(p["part"])
        url = done.get(str(k))
        if url:
            print(f"[auto-publish] {job_id}: phần {k}/{n} đã đăng trước đó: {url}", flush=True)
        else:
            _check_skip()              # D9: bấm «Bỏ qua» giữa 2 phần
            update_auto_state(current_stage=f"uploading {k}/{n}", progress_percent=60)
            touch_active_locks()
            r = upload_to_youtube(
                video_path=p["path"], title=yt_split.part_title(title, k, n),
                description=yt_split.part_description(desc, k, n, urls), tags=tags, thumb_path=thumb_path,
                privacy=privacy, publish_at=publish_at, account_id=account_id, category_id=category_id)
            if not r.get("ok"):
                r = dict(r)
                r["error"] = f"phần {k}/{n}: {r.get('error') or 'upload lỗi'} (đã đăng {len(urls)} phần — đăng lại sẽ tiếp từ phần {k})"
                return r
            url = r["yt_url"]
            _save_split_url(job_id, account_id, n, k, url, sig=src_sig)
            resume_finish(r)
        urls.append(url)
        if k == 1:
            first_id = url.rsplit("/", 1)[-1]
    print(f"[auto-publish] {job_id}: đã đăng đủ {n} phần: {', '.join(urls)}", flush=True)
    return {"ok": True, "yt_url": urls[0], "video_id": first_id, "title": yt_split.part_title(title, 1, n),
            "part_urls": urls, "privacy": privacy, "publish_at": publish_at,
            "already_uploaded": all(done.get(str(int(p["part"]))) for p in parts)}


def _cleanup_split_parts_if_all_published(job_id: str) -> None:
    """Mọi kênh đã gán (publish_to) đều đăng xong → xoá work/<job>/yt_parts (file cắt nặng ~ bằng bản gốc)."""
    try:
        from services import yt_publish, yt_split
        data = json.loads((_work_dir(job_id) / "manifest.json").read_text(encoding="utf-8"))
        ups = yt_publish.uploads_of(data)
        pending = [t["id"] for t in yt_publish.targets_of(data) if t["id"] not in ups]
        if pending:
            print(f"[auto-publish] {job_id}: giữ yt_parts — còn kênh chưa đăng: {pending}", flush=True)
            return
        yt_split.remove_parts(_work_dir(job_id))
    except Exception as e:  # noqa: BLE001
        print(f"[auto-publish] {job_id}: dọn yt_parts lỗi: {e}", flush=True)


def _publish_job_internal(
    job_id: str,
    privacy: str | None = None,
    schedule_hours: float | None = None,
    force: bool = False,
    account_id: str | None = None,
) -> dict[str, Any]:
    cfg = load_config()
    # 2026-11-21 (V6 đa kênh): kênh chọn khi đăng > kênh mặc định của V6 (services/yt_accounts) > account_id cấu hình cũ
    account_id = account_id or _default_v6_account() or cfg.get("account_id", "default")
    if not force and not cfg.get("enabled", True):
        print(f"[auto-publish] Bỏ qua job {job_id} vì tính năng tự động upload đang tắt trong cấu hình.", flush=True)
        return {"ok": False, "skipped": True, "reason": "auto_publish disabled in config"}

    privacy = privacy or cfg.get("privacy", "unlisted")
    if schedule_hours is None:
        schedule_hours = float(cfg.get("schedule_hours") or 0.0)

    # 1. Đồng bộ và kiểm tra thông tin job trong films.db và manifest.json
    try:
        film_db.sync_one(job_id)
    except Exception:
        pass

    row = film_db.get(job_id)
    if not row:
        rows = film_db.query(q=job_id, limit=5)
        row = next((r for r in rows if r.get("job_id") == job_id), None)
    if not row:
        return {"ok": False, "error": f"Không tìm thấy job {job_id} trong database"}

    mf_path = _work_dir(job_id) / "manifest.json"
    m_data = {}
    if mf_path.is_file():
        try:
            m_data = json.loads(mf_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    existing_yt = row.get("yt_url") or m_data.get("yt_url")
    # 2026-11-27: đăng nhiều kênh — đã đăng ở KÊNH NÀY chưa (yt_uploads[kênh]); kênh khác chưa → vẫn đăng
    _ups = m_data.get("yt_uploads") if isinstance(m_data.get("yt_uploads"), dict) else {}
    if _ups:
        existing_yt = _ups.get(str(account_id or "")) or ""
    elif existing_yt and m_data.get("yt_account") and account_id and m_data.get("yt_account") != account_id:
        existing_yt = ""
    # fix 2026-11-29 (bughunt D1): đã đăng ĐÚNG kênh này (yt_uploads[kênh]) → không bao giờ đăng lại, kể cả force
    # (force chỉ để bỏ qua công tắc «tự đăng» khi đăng tay / theo kênh đã gán).
    if existing_yt and (not force or (_ups and str(account_id or "") in _ups)):
        return {"ok": True, "already_uploaded": True, "yt_url": existing_yt, "video_id": existing_yt.split("/")[-1]}

    # Tìm file video hoàn chỉnh
    out_path = row.get("output_path")
    if not out_path or not Path(out_path).is_file():
        cand = _work_dir(job_id) / "output.mp4"
        if not cand.is_file():
            cand = _work_dir(job_id) / "final.mp4"
        if cand.is_file():
            out_path = str(cand)
        else:
            return {"ok": False, "error": f"Chưa có file video hoàn chỉnh cho job {job_id}"}

    title_vi = (row.get("title_vi") or row.get("title") or m_data.get("title_vi") or "").strip()
    title_zh = (row.get("title") or "").strip()
    try:
        from core.film_db import derive_hg_name, is_junk_hg_name
        poster_name = (row.get("hg_name") or "").strip()
        if is_junk_hg_name(poster_name, job_id):
            poster_name = derive_hg_name(
                job_id,
                {"hg_name": row.get("hg_name"), "parent_job_id": (job_id.rsplit("_p", 1)[0] if "_p" in job_id else "")},
                row.get("title") or "",
            )
        if is_junk_hg_name(poster_name, job_id):
            poster_name = ""
    except Exception:
        poster_name = row.get("hg_name") or row.get("title") or row.get("series") or ""
    f_size_mb = Path(out_path).stat().st_size // (1024 * 1024) if Path(out_path).is_file() else 0

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Đánh dấu upload_status = 'uploading' vào manifest và films.db ngay từ đầu để scanner không quét trúng
    try:
        from core.manifest import Manifest
        m = Manifest(_work_dir(job_id))
        m.data["upload_status"] = "uploading"
        m.data["upload_started_at"] = now_utc
        js.persist(m)
    except Exception:
        pass

    with film_db._lock, film_db.connect() as con:
        con.execute(
            "UPDATE films SET status = 'uploading', updated_at = ? WHERE job_id = ? AND (yt_url IS NULL OR yt_url = '')",
            (now_utc, job_id)
        )

    # D9: cờ «Bỏ qua» chỉ áp dụng cho job đang đăng — job mới bắt đầu sạch. Review R8: xoá TRƯỚC khi UI thấy job này
    # là «đang đăng» (bấm Bỏ qua ngay khi nó vừa hiện không bị mất). 2026-11-30: cờ riêng từng lượt (job, kênh).
    if _cur_key() is None:
        _skip_current.clear()
    update_auto_state(
        current_job_id=job_id,
        current_title=title_vi,
        file_size_mb=f_size_mb,
        current_stage="metadata",
        progress_percent=10,
        last_error=None,
    )
    _sync_queue_state_badge()

    try:
        # 2. Kiểm tra nhận dạng Series / Group để dùng chung Master Thumbnail & Tags SEO
        series_key, series_name = meta_studio.get_series_key(job_id)
        shared_meta = meta_studio.get_series_meta(series_key, series_name=series_name)
        shared_thumb = meta_studio.get_series_thumbnail(series_key, series_name=series_name)

        thumb_filename = f"thumb_{job_id}.jpg"
        thumb_path = meta_studio.THUMB_DIR / thumb_filename

        season_no = row.get("season")
        if season_no is None:
            from core.job_queue import get_job_info
            season_no = get_job_info(job_id).get("season")
            if season_no is None:
                season_no = 1

        # Phần Cuối: giữ title_vi, không gọi generate_part_metadata(season=1) → tránh «Phần 1 | Xuyên Không…»
        is_final = (season_no == -1) or bool(re.search(r"phần\s*cuối|mùa\s*cuối", str(title_vi or ""), re.I))

        if shared_meta and shared_thumb and shared_thumb.is_file() and not is_final:
            # === CÙNG SERIES ĐÃ CÓ MẪU: DÙNG CHUNG 1 THUMBNAIL 16:9 & TAGS SEO, SINH METADATA RIÊNG CHO PHẦN {X} ===
            print(f"[auto-publish] {job_id}: 🎯 Phát hiện cùng Series «{series_name}» (Group: {series_key}) -> DÙNG CHUNG 1 Master Thumbnail 16:9 & Bộ Tags SEO của Series!", flush=True)
            import shutil
            shutil.copyfile(str(shared_thumb), str(thumb_path))
            print(f"[auto-publish] {job_id}: Đã sao chép Master Thumbnail của Series ({thumb_path.stat().st_size // 1024} KB)", flush=True)

            # Sinh Title & Description chuyên biệt cho Phần {season_no} với đầy đủ 4 khối chuẩn YouTube SEO
            print(f"[auto-publish] {job_id}: Sinh Title & Description chuẩn YouTube SEO cho Phần {season_no} của «{series_name}»...", flush=True)
            part_meta = meta_studio.generate_part_metadata(
                series_name=series_name,
                season=season_no,
                episode_info=title_vi,
                shared_meta=shared_meta,
                job_id=job_id,
                title_zh=title_zh,
            )
            final_title = format_youtube_title(part_meta.get("title", ""), clean_name=series_name, season=season_no)
            final_desc = str(part_meta.get("description") or "").replace("\\n", "\n").strip()
            final_tags = part_meta.get("tags") or shared_meta.get("tags") or [series_name, "Phim Thuyết Minh", "Manhua Tiếng Việt"]

            update_auto_state(current_stage="uploading", progress_percent=60)
        elif shared_meta and shared_thumb and shared_thumb.is_file() and is_final:
            print(f"[auto-publish] {job_id}: Phần Cuối — giữ title_vi, dùng master thumb/tags series «{series_name}»", flush=True)
            import shutil
            shutil.copyfile(str(shared_thumb), str(thumb_path))
            final_title = format_youtube_title(title_vi or series_name, clean_name=series_name, season=-1)
            final_desc = str(shared_meta.get("description") or f"{title_vi} - Phần cuối thuyết minh.").replace("\\n", "\n").strip()
            final_tags = shared_meta.get("tags") or [series_name, "Phim Thuyết Minh", "Manhua Tiếng Việt"]
            update_auto_state(current_stage="uploading", progress_percent=60)
        else:
            # === TẬP ĐẦU TIÊN CỦA SERIES: SINH MỚI BẰNG AURORA VÀ LƯU LẠI LÀM MẪU DÙNG CHUNG ===
            print(f"[auto-publish] {job_id}: Sinh bộ Metadata SEO & Master Thumbnail 16:9 mẫu cho Series «{series_name}»...", flush=True)
            meta_res = meta_studio.generate_metadata(
                title_vi=title_vi,
                title_zh=title_zh,
                info_text=f"Phim thuyết minh: {title_vi}",
                tone="giật gân, kịch tính",
                job_id=job_id,
            )

            final_title = title_vi
            if meta_res.get("best_title"):
                final_title = meta_res["best_title"]
            elif meta_res.get("titles"):
                final_title = meta_res["titles"][0]

            final_title = format_youtube_title(final_title, clean_name=title_vi, season=season_no)
            final_desc = meta_res.get("description") or f"{title_vi} - Trọn bộ thuyết minh chất lượng cao."
            final_tags = meta_res.get("tags") or [title_vi, "Phim Thuyết Minh", "Manhua Tiếng Việt"]
            # finalize đã sanitize hook + badge NEW/HOT + prompt AI có chữ 3D
            hooks = meta_res.get("hook_texts") or meta_studio.hooks_from_series_title(
                title_vi or series_name, title_zh or ""
            )
            badge_txt = meta_studio.pick_badge_text(
                meta_res.get("badge_text"), job_id=job_id, title_vi=title_vi or series_name,
            )
            sub_txt = (meta_res.get("sub_text") or series_name or title_vi or "").strip()
            ai_prompt = meta_res.get("master_image_prompt") or meta_res.get("ai_image_prompt") or ""
            if "INTEGRATED 3D VIETNAMESE TYPOGRAPHY" not in (ai_prompt or ""):
                ai_prompt = meta_studio.build_master_image_prompt(
                    title_vi=title_vi or series_name,
                    title_zh=title_zh or "",
                    story_moment=str((meta_res.get("thumbnail_concept") or {}).get("story_moment") or ""),
                    visual_dna=str((meta_res.get("thumbnail_concept") or {}).get("visual_dna") or ""),
                    palette=str((meta_res.get("thumbnail_concept") or {}).get("selected_concept") or ""),
                    layout=str((meta_res.get("thumbnail_concept") or {}).get("layout") or ""),
                    hook_texts=hooks,
                    badge_text=badge_txt,
                    sub_text=sub_txt,
                )

            update_auto_state(current_stage="thumbnail", progress_percent=35)

            # AI vẽ luôn chữ 3D (NEW/HOT + hook neo tên) — không dùng Pillow overlay
            print(f"[auto-publish] {job_id}: Đang tạo Thumbnail 16:9 (AI typography)...", flush=True)
            from agents.agent_tele_cmd import _fetch_poster_bytes
            poster_bytes = _fetch_poster_bytes(poster_name)

            ai_img_bytes = None
            if cfg.get("generate_ai_thumb") and ai_prompt:
                try:
                    print(
                        f"[auto-publish] {job_id}: Aurora edits 16:9 badge={badge_txt} "
                        f"hooks={hooks[0]}/{hooks[1] if len(hooks)>1 else ''}...",
                        flush=True,
                    )
                    touch_active_locks()
                    ai_img_bytes = meta_studio.generate_ai_image(
                        ai_prompt,
                        timeout=150,
                        job_id=job_id,
                        poster_name=poster_name,
                        ref_images=poster_bytes if poster_bytes else None,
                    )
                except Exception as e_ai:
                    print(f"[auto-publish] {job_id}: Lỗi sinh ảnh AI Aurora ({e_ai}) — chuyển sang fallback", flush=True)

            if ai_img_bytes:
                try:
                    from PIL import Image
                    import io
                    im = Image.open(io.BytesIO(ai_img_bytes)).convert("RGB")
                    tw, th = 1280, 720
                    ratio = im.width / max(im.height, 1)
                    target_ratio = tw / th
                    if ratio > target_ratio:
                        new_w = int(im.height * target_ratio)
                        im = im.crop(((im.width - new_w) // 2, 0, (im.width + new_w) // 2, im.height))
                    elif ratio < target_ratio:
                        new_h = int(im.width / target_ratio)
                        im = im.crop((0, (im.height - new_h) // 2, im.width, (im.height + new_h) // 2))
                    im = im.resize((tw, th), Image.Resampling.LANCZOS)
                    im.save(thumb_path, format="JPEG", quality=95, optimize=True)
                    print(
                        f"[auto-publish] {job_id}: Đã lưu Master Thumbnail AI 16:9 "
                        f"({thumb_path.stat().st_size // 1024} KB)",
                        flush=True,
                    )
                except Exception as e_save_ai:
                    print(f"[auto-publish] {job_id}: Lỗi lưu ảnh AI ({e_save_ai})", flush=True)
                    ai_img_bytes = None

            if not ai_img_bytes:
                print(f"[auto-publish] {job_id}: Không tạo được ảnh AI Aurora -> KHÔNG dùng thumbnail fallback (để mặc định YouTube, người dùng sẽ tự cập nhật sau).", flush=True)
                thumb_path = None

            # Tự động lưu lại làm mẫu Master Thumbnail & Tags cho toàn bộ Series này nếu có ảnh AI thành công
            if ai_img_bytes and thumb_path and thumb_path.is_file():
                meta_studio.save_series_thumbnail(series_key, thumb_path, series_name=series_name)
            meta_studio.save_series_meta(series_key, {
                "series_key": series_key,
                "series_name": series_name,
                "thumb_filename": f"series_{series_key}.jpg" if (ai_img_bytes and thumb_path) else "",
                "tags": final_tags,
                "description": final_desc,
                "best_hook": meta_res.get("hook_texts", [""])[0] if meta_res.get("hook_texts") else "",
                "created_by_job": job_id,
            }, series_name=series_name)
            if ai_img_bytes and thumb_path:
                print(f"[auto-publish] {job_id}: Đã lưu mẫu Master Thumbnail & Tags cho toàn bộ Series «{series_name}»!", flush=True)

            update_auto_state(current_stage="uploading", progress_percent=60)

        _check_skip()                  # D9: bấm «Bỏ qua» lúc sinh tiêu đề / ảnh bìa
        # 4. Tính toán PublishAt nếu có hẹn giờ
        publish_at_iso = None
        if schedule_hours and schedule_hours > 0:
            publish_dt = datetime.now(timezone.utc) + timedelta(hours=schedule_hours)
            publish_at_iso = publish_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            print(f"[auto-publish] {job_id}: Hẹn giờ xuất bản lúc {publish_at_iso} (sau {schedule_hours}h)", flush=True)

        # 5. Upload lên YouTube qua API. 2026-11-29: video > giới hạn 12 h → cắt nhiều phần, đăng lần lượt
        touch_active_locks()
        parts = _upload_parts_for(job_id, out_path)
        _check_skip()                  # D9: bấm «Bỏ qua» lúc đang cắt phần
        if len(parts) > 1:
            up_res = _upload_split(job_id, parts, title=final_title, desc=final_desc, tags=final_tags,
                                   thumb_path=thumb_path, privacy=privacy, publish_at=publish_at_iso,
                                   account_id=account_id, category_id=cfg.get("category_id", "24"),
                                   src_sig=_file_sig(out_path))
        else:
            up_res = upload_to_youtube(
                video_path=out_path,
                title=final_title,
                description=final_desc,
                tags=final_tags,
                thumb_path=thumb_path,
                privacy=privacy,
                publish_at=publish_at_iso,
                account_id=account_id,
                category_id=cfg.get("category_id", "24"),
            )
    except UploadSkipped as e_skip:
        print(f"[auto-publish] ⏭ Đã bỏ qua upload {job_id}: {e_skip}", flush=True)
        if _cur_key() is None:
            _skip_current.clear()
        _revert_job_to_done(job_id, "người dùng bỏ qua khi đang đăng")
        _dequeue_job_record(job_id, account_id or None)      # không tự đăng lại — muốn đăng thì xếp lại
        update_auto_state(last_error=None, current_stage="idle", current_job_id=None, progress_percent=0)
        return {"ok": False, "skipped": True, "job_id": job_id, "error": "đã bỏ qua theo yêu cầu"}
    except Exception as e_fatal:
        err_msg = f"Lỗi ngoại lệ khi xuất bản {job_id}: {e_fatal}"
        print(f"[auto-publish] {err_msg}", flush=True)
        _revert_job_to_done(job_id, err_msg)
        limit_hit = _is_yt_upload_limit_error(e_fatal)
        if limit_hit:
            err_msg = (
                f"DỪNG upload — YouTube uploadLimitExceeded khi xuất bản {job_id}: {e_fatal}"
            )
            print(f"[auto-publish] {err_msg}", flush=True)
        update_auto_state(
            last_error=err_msg,
            current_stage="idle",
            current_job_id=None,
            progress_percent=0,
        )
        return {
            "ok": False,
            "error": err_msg,
            "upload_limit_exceeded": limit_hit,
            "stop_queue": limit_hit,
        }

    if not up_res.get("ok"):
        err_msg = str(up_res.get("error") or "Upload thất bại")
        _revert_job_to_done(job_id, err_msg)
        limit_hit = _is_yt_upload_limit_error(err_msg)
        if limit_hit:
            err_msg = f"DỪNG upload — YouTube uploadLimitExceeded ({job_id}): {err_msg}"
            print(f"[auto-publish] {err_msg}", flush=True)
        update_auto_state(
            last_error=err_msg,
            current_stage="idle",
            current_job_id=None,
            progress_percent=0,
        )
        out = dict(up_res)
        out["error"] = err_msg
        out["upload_limit_exceeded"] = limit_hit
        out["stop_queue"] = limit_hit
        return out

    yt_url = up_res["yt_url"]
    video_id = up_res["video_id"]
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    # 2026-11-21: tên kênh thật đã đăng (trước ghi cứng «Sage Review»)
    ch_title = str(account_id or "")
    try:
        from services import yt_accounts
        ch_title = (yt_accounts.get(account_id) or {}).get("title") or ch_title
    except Exception as e_ch:  # noqa: BLE001
        print(f"[auto-publish] đọc tên kênh {account_id}: {e_ch}", flush=True)

    # 6. Cập nhật Database films.db
    with film_db._lock, film_db.connect() as con:
        con.execute(
            "UPDATE films SET yt_url = ?, status = 'uploaded', uploaded_at = ?, yt_channel = ?, updated_at = ? WHERE job_id = ?",
            (yt_url, now_utc, ch_title, now_utc, job_id)
        )
        con.execute(
            "INSERT INTO events(ts, job_id, kind, detail) VALUES (?,?,?,?)",
            (now_utc, job_id, "upload", yt_url)
        )

    # 7. Cập nhật manifest.json của job
    try:
        from core.manifest import Manifest
        m = Manifest(_work_dir(job_id))
        m.data["yt_url"] = yt_url
        m.data["uploaded_at"] = now_utc
        m.data["upload_status"] = "uploaded"
        m.data.pop("upload_error", None)      # review R5: lỗi của lượt trước không còn đúng
        m.data["yt_account"] = account_id
        m.data["yt_channel"] = ch_title
        ups = m.data.get("yt_uploads") if isinstance(m.data.get("yt_uploads"), dict) else {}
        ups[str(account_id or "")] = yt_url
        m.data["yt_uploads"] = ups
        js.persist(m)
        resume_finish(up_res)                 # link đã nằm trong DB + manifest → bỏ dấu «đã đăng xong»
    except Exception as e_mf:  # noqa: BLE001
        print(f"[auto-publish] {job_id}: ghi manifest sau khi đăng lỗi: {e_mf}", flush=True)
    if up_res.get("part_urls"):
        _cleanup_split_parts_if_all_published(job_id)

    # 8. Ghi nhận lịch sử upload vào upload_history.jsonl
    try:
        hist_entry = {
            "ts": now_utc,
            "job_id": job_id,
            "video_id": video_id,
            "url": yt_url,
            "title": final_title,
            "path": str(out_path),
            "thumb": str(thumb_path) if thumb_path else "",
            "privacy": privacy,
            "publish_at": publish_at_iso,
            "account": account_id,
        }
        with UPLOAD_HISTORY_FILE.open("a", encoding="utf-8") as hf:
            hf.write(json.dumps(hist_entry, ensure_ascii=False) + "\n")
    except Exception:
        pass

    update_auto_state(
        last_published={
            "job_id": job_id,
            "title": final_title,
            "yt_url": yt_url,
            "uploaded_at": now_utc,
        },
        current_stage="idle",
        current_job_id=None,
        progress_percent=100,
    )

    print(f"🎉 [auto-publish] ĐÃ TỰ ĐỘNG XUẤT BẢN THÀNH CÔNG: {final_title} -> {yt_url}", flush=True)
    return {
        "ok": True,
        "job_id": job_id,
        "title": final_title,
        "yt_url": yt_url,
        "video_id": video_id,
        "thumb_url": f"/meta/thumbnail?file={thumb_filename}" if thumb_path else None,
    }


def _collect_and_enqueue_done_jobs() -> list[dict[str, Any]]:
    """
    Đồng bộ films.db, tự động giải cứu các job bị kẹt trạng thái 'uploading' mồ côi (không còn tiến trình giữ lock),
    và đưa toàn bộ các job 'done' chưa upload vào hàng chờ tuần tự.
    """
    try:
        film_db.sync()
    except Exception:
        pass

    # Giải cứu các job trong DB có status='uploading' nhưng thực tế không có tiến trình nào đang giữ lock
    try:
        uploading_rows = film_db.query(status="uploading", limit=50)
        for u_row in uploading_rows:
            u_jid = u_row.get("job_id")
            if u_jid and not is_job_uploading(u_jid):
                print(f"[auto-publish] Phát hiện job {u_jid} bị kẹt trạng thái 'uploading' (không còn lock hoạt động) -> Phục hồi về 'done' để xếp hàng upload lại.", flush=True)
                _revert_job_to_done(u_jid, "Interrupted upload recovered by scanner")
    except Exception:
        pass

    done_films = film_db.query(status="done", limit=50)
    pending_upload: list[dict[str, Any]] = []
    queued_ids = {str(it.get("job_id") or "") for it in _read_publish_queue()}
    for f in done_films:
        jid = f.get("job_id")
        if not jid:
            continue
        if is_auto_split_part(jid):
            continue
        if f.get("yt_url"):
            continue
        if not f.get("work_exists"):
            continue
        if is_job_uploading(jid):
            continue
        # Title kiểu «… - Phần 2/2» (kể cả khi id chưa có _pNN)
        title = str(f.get("title_vi") or f.get("title") or f.get("title_zh") or "")
        if _SPLIT_PART_TITLE_RE.search(title):
            continue
        if jid in queued_ids:          # đã có bản ghi (kênh nào cũng vậy) → để drain xử lý đúng kênh đó
            continue
        mf = _work_dir(jid) / "manifest.json"
        if mf.is_file():
            try:
                m_chk = json.loads(mf.read_text(encoding="utf-8"))
                if m_chk.get("yt_url") or m_chk.get("upload_status") == "uploaded" or m_chk.get("yt_uploads"):
                    continue
                if m_chk.get("upload_status") == "uploading" and is_job_uploading(jid):
                    continue
                # fix 2026-11-29 (bughunt D3): job đã GÁN kênh (tab YouTube) do services/yt_publish lo — vòng quét
                # không được đăng nó lên kênh mặc định (trước: đăng kênh gán lỗi → quét đăng sang kênh ★).
                pt = m_chk.get("publish_to")
                if isinstance(pt, dict) and (pt.get("accounts") or pt.get("account_id")):
                    continue
            except Exception as e:  # noqa: BLE001
                print(f"[auto-publish] quét: đọc manifest {jid} lỗi ({e}) — bỏ qua job này", flush=True)
                continue
        pending_upload.append(f)

    # Sắp xếp tuần tự theo Tên Bộ & Phần (P1 -> P2 -> P3 -> P4)
    try:
        from core.job_queue import job_sort_key
        pending_upload.sort(key=lambda f: job_sort_key(f.get("job_id") or ""))
    except Exception:
        pass

    for f in pending_upload:
        jid = f.get("job_id")
        if jid:
            _enqueue_job_record(jid)

    # Gỡ part auto-split đã lọt queue cũ (…_pNN / «Phần N/N»)
    try:
        for it in list(_read_publish_queue()):
            jid = str(it.get("job_id") or "")
            if jid and is_auto_split_part(jid):
                print(f"[auto-publish] Gỡ part khỏi queue upload: {jid}", flush=True)
                _dequeue_job_record(jid)
    except Exception:
        pass

    _sync_queue_state_badge()
    return pending_upload


def scan_and_publish_completed_jobs() -> dict[str, Any]:
    """Quét và tự động xuất bản tất cả các job đã xong (done) nhưng chưa upload."""
    # Nếu đang có bất kỳ tiến trình nào đang upload, chỉ thu thập thêm job mới vào hàng đợi
    # chứ tuyệt đối không ghi đè trạng thái hay làm gián đoạn job đang upload.
    busy_now, active_owner_job = is_any_job_uploading()
    if busy_now:
        cfg = load_config()
        if cfg.get("enabled", True):
            _collect_and_enqueue_done_jobs()
        st = get_auto_state()
        return {
            "ok": True,
            "busy": True,
            "current_job_id": st.get("current_job_id") or active_owner_job,
            "current_title": st.get("current_title"),
            "stage": st.get("current_stage") if st.get("current_stage") != "idle" else "uploading",
            "progress_percent": st.get("progress_percent", 0),
            "file_size_mb": st.get("file_size_mb", 0),
            "queue_count": st.get("queue_count", 0),
            "queued_jobs": st.get("queued_jobs", []),
            "message": f"Hệ thống đang xuất bản '{st.get('current_title') or active_owner_job}' ({st.get('progress_percent', 0)}%) — các phim xong sau đã được xếp vào hàng đợi ({st.get('queue_count', 0)} phim chờ)."
        }

    if not _scan_lock.acquire(blocking=False):
        st = get_auto_state()
        return {
            "ok": True,
            "busy": True,
            "current_job_id": st.get("current_job_id"),
            "current_title": st.get("current_title"),
            "stage": st.get("current_stage"),
            "progress_percent": st.get("progress_percent", 0),
            "file_size_mb": st.get("file_size_mb", 0),
            "queue_count": st.get("queue_count", 0),
            "message": f"Hệ thống đang xuất bản '{st.get('current_title') or st.get('current_job_id')}' ({st.get('progress_percent')}%)"
        }

    try:
        from core.fileio import file_lock
        # Scan chỉ giữ lock ngắn — stale 3 phút (trước 4h khiến worker kẹt sau restart sidecar)
        with file_lock(_data_path(SCAN_LOCK_FILE), timeout=0.5, stale_sec=180.0):
            count = _scan_and_publish_impl()
            return {"ok": True, "busy": False, "scanned": count}
    except TimeoutError:
        st = get_auto_state()
        return {
            "ok": True,
            "busy": True,
            "current_job_id": st.get("current_job_id"),
            "current_title": st.get("current_title"),
            "stage": st.get("current_stage"),
            "progress_percent": st.get("progress_percent", 0),
            "file_size_mb": st.get("file_size_mb", 0),
            "queue_count": st.get("queue_count", 0),
            "message": f"Tiến trình quét đang được xử lý ở tiến trình khác ({st.get('current_title') or st.get('current_job_id')})."
        }
    finally:
        _scan_lock.release()


def _scan_and_publish_impl() -> int:
    cfg = load_config()
    if not cfg.get("enabled"):
        return 0

    pending_upload = _collect_and_enqueue_done_jobs()
    queue_items = _read_publish_queue()
    if not pending_upload and not queue_items:
        _sync_queue_state_badge()
        return 0

    # fix 2026-11-29 (bughunt D2/D4): trước gọi publish_job(jid) TRẦN cho từng job → mất kênh / chế độ / hẹn giờ
    # của bản ghi, đăng lên kênh mặc định, và hết hạn mức vẫn chạy lại mọi job mỗi 60 s (tốn LLM/Aurora).
    # Nay chỉ giao cho luồng drain (đọc đủ trường từng bản ghi, dừng khi hết hạn mức).
    queue_items = _read_publish_queue()
    _sync_queue_state_badge()
    if not queue_items:
        return 0
    print(f"[auto-publish] {len(queue_items)} bản ghi trong hàng đăng → luồng drain xử lý tuần tự.", flush=True)
    _drain_publish_queue_async()
    return len(queue_items)


def _auto_publish_worker_loop():
    """Vòng lặp chạy ngầm tự động quét sau mỗi 60 giây."""
    print("[auto-publish] Worker chạy ngầm đã khởi động (chu kỳ 60s)", flush=True)
    while not _stop_event.is_set():
        try:
            scan_and_publish_completed_jobs()
        except Exception as e:
            print(f"[auto-publish] Lỗi vòng lặp worker: {e}", flush=True)
        _stop_event.wait(60)


def start_worker():
    """Khởi động worker ngầm nếu chưa chạy."""
    global _worker_thread
    with _lock:
        if _worker_thread and _worker_thread.is_alive():
            return
        _stop_event.clear()
        _worker_thread = threading.Thread(target=_auto_publish_worker_loop, name="auto-publish-worker", daemon=True)
        _worker_thread.start()


def stop_worker():
    """Dừng worker ngầm."""
    _stop_event.set()


def request_skip_current_upload() -> dict[str, Any]:
    """«Bỏ qua video đang đăng» (port V2 2026-11-21): báo vòng upload dừng ở đoạn kế tiếp."""
    return request_skip_upload()


def request_skip_upload(job_id: str | None = None, account_id: str | None = None) -> dict[str, Any]:
    """2026-11-30 (đăng song song): bỏ qua lượt đăng của 1 job (và kênh) — không nêu = MỌI lượt đang đăng."""
    with _lock:
        keys = [k for k in _skip_keys if (not job_id or k.split("|", 1)[0] == job_id)
                and (not account_id or k.split("|", 1)[1] == account_id)]
        titles = [(_ACTIVE_INFO.get(k) or {}).get("title") or k.split("|", 1)[0] for k in keys]
    for k in keys:
        _skip_keys[k].set()
    if keys:
        return {"ok": True, "signaled": True, "job_id": keys[0].split("|", 1)[0], "count": len(keys),
                "title": titles[0], "message": f"Đã yêu cầu bỏ qua {len(keys)} video đang đăng ({', '.join(titles[:3])})"
                                               " — dừng ở đoạn upload kế tiếp."}
    st = get_auto_state()
    busy, busy_jid = is_any_job_uploading()
    jid = st.get("current_job_id") or busy_jid
    if not jid and not busy:
        return {"ok": False, "error": "không có video nào đang đăng"}
    _skip_current.set()                # lượt đăng ngoài khoá (job, kênh) — tương thích cũ
    return {"ok": True, "signaled": True, "job_id": jid, "title": st.get("current_title"),
            "message": f"Đã yêu cầu bỏ qua «{st.get('current_title') or jid}» — dừng ở đoạn upload kế tiếp."}
