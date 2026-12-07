"""config.py — Cấu hình/đường dẫn PORTABLE cho Pineline.

Thứ tự ưu tiên khi lấy 1 giá trị: biến môi trường  >  pineline.config.json  >  mặc định.
install.py sẽ ghi pineline.config.json với đường dẫn thật của máy (venv, HF cache...).
Nhờ vậy code KHÔNG hardcode D:/... nữa — chạy được trên bất kỳ máy nào.
"""
from __future__ import annotations

import json
import os
import platform
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_CFG: dict = {}
_cfg_file = ROOT / "pineline.config.json"
_cfg_mtime: float = 0.0


_CFG_ERR: dict = {"msg": "", "mt": None}


def _read_cfg_text(p: Path) -> str:
    """UTF-8 (có/không BOM) hoặc UTF-16 (PowerShell `>` ghi UTF-16 LE kèm BOM — vd khôi phục file bằng git show)."""
    raw = p.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def config_error() -> str:
    """Lỗi đọc pineline.config.json gần nhất ("" = đọc được / chưa có file) — cho check_env / UI."""
    _load_cfg()
    return _CFG_ERR.get("msg") or ""


def _load_cfg(force: bool = False) -> None:
    """Nạp lại pineline.config.json khi file đổi (tránh setdefault env khóa giá trị cũ)."""
    global _CFG, _cfg_mtime
    if not _cfg_file.exists():
        _CFG = {}
        _cfg_mtime = 0.0
        return
    try:
        mt = _cfg_file.stat().st_mtime
    except OSError:
        return
    if not force and _CFG and mt == _cfg_mtime:
        return
    try:
        data = json.loads(_read_cfg_text(_cfg_file))
        if not isinstance(data, dict):
            raise ValueError(f"không phải object JSON ({type(data).__name__})")
        _CFG = data
        _cfg_mtime = mt
        _CFG_ERR["msg"] = ""
    except Exception as e:  # noqa: BLE001
        # 2026-12-01: trước nuốt im → mọi khoá (API key, model…) coi như trống, và lần lưu sau GHI ĐÈ cả file chỉ còn
        # khoá vừa lưu. Nay log (1 lần / mỗi lần file đổi) + save_config giữ bản hỏng trước khi ghi.
        msg = f"{type(e).__name__}: {e}"
        if _CFG_ERR.get("mt") != mt:
            print(f"[config] KHÔNG đọc được {_cfg_file}: {msg} — Cài đặt / API key sẽ coi như trống", flush=True)
        _CFG_ERR.update(msg=msg, mt=mt)
        if not _CFG:
            _CFG = {}


_load_cfg(force=True)

IS_WIN = platform.system() == "Windows"

# FS không hỗ trợ symlink -> HF copy thay vì symlink (tránh WinError 1 khi tải model).
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


# Key layout phụ đề / encoder: ưu tiên file JSON (tránh server setdefault khóa giá trị cũ).
_FILE_FIRST_PREFIXES = ("SUB_", "HARDSUB_")
# Model LLM của job: file config là nguồn duy nhất — env kế thừa từ shell khởi động server
# từng giữ model đã bỏ (deepseek) suốt phiên.
LLM_FILE_FIRST_KEYS = frozenset({
    "LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "TRANSLATE_MODEL", "REVIEW_MODEL",
    "NAME_MODEL", "PRONOUN_MODEL", "CHATGPT_BASE_URL", "CHATGPT_MODEL", "CHATGPT_API_KEY",
    "AURORA_BASE_URL", "PRONOUN_ANALYZE", "PRONOUN_ANALYZE_MODEL", "PRONOUN_ANALYZE_CHUNK",
    # Nhà cung cấp API (engines/providers) — sửa file có hiệu lực ngay, env cũ của shell không đè
    "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DASHSCOPE_API_KEY", "ALIBABA_API_KEY", "ALIBABA_BASE_URL",
    "ALIBABA_ENABLE_THINKING", "DEEPSEEK_MAX_TOKENS", "ALIBABA_MAX_TOKENS", "DEEPSEEK_CONCURRENCY",
    "ALIBABA_CONCURRENCY", "SIMPLE_MODEL", "SIMPLE_FALLBACK_MODEL", "PLAN_MODEL", "AGENT_MODEL", "AGENT_FALLBACK_MODEL", "HANG_FIX_MODEL",
    # Fan-out REVIEW Aurora: sửa file có hiệu lực ngay (không cần restart)
    "REVIEW_PARALLEL", "REVIEW_PARALLEL_DEFAULT", "REVIEW_PARALLEL_MAX",
    "REVIEW_BACKUP", "REVIEW_PASS1_MAX_UPLOAD_BYTES", "REVIEW_PASS1_CHUNK_CUES",
    "REVIEW_PASS1_ALLOW_CHAT_FALLBACK",
    # So lại bản dịch (2026-12-07): bật/tắt ở Cài đặt → AI dịch có hiệu lực ngay
    "AURORA_DIFF", "AURORA_DIFF_MODEL", "AURORA_DIFF_CHUNK", "AGY_BRIDGE_URL", "AGY_BRIDGE_API_KEY",
})
# Agent (server chat, sidecar Telegram, feeder) cùng một nguồn: file trước env.
AGENT_FILE_FIRST_KEYS = frozenset({"AGENT_BASE_URL", "AGENT_API_KEY", "AGENT_MODEL", "AGENT_FALLBACK_MODEL"})
_FILE_FIRST_KEYS = frozenset({"RENDER_ENCODER", "RENDER_DUB_VOL", "RENDER_BGM_VOL"}) | LLM_FILE_FIRST_KEYS | AGENT_FILE_FIRST_KEYS


# Key mà inject_env() chép từ file vào env (env chưa có) — get() vẫn đọc file trước cho các key này,
# nếu không sửa pineline.config.json sẽ bị giá trị chép lúc start đè tới khi restart.
FROM_FILE_ENV = "PINELINE_CFG_KEYS"


def _from_file_keys() -> set[str]:
    return {k for k in (os.environ.get(FROM_FILE_ENV) or "").split(",") if k}


# B6 (2026-11-29): key LLM mà inject_env ÉP từ file vào env. Xoá (để trống) key đó trong Cài đặt → file không còn,
# get() trước rơi về env = giá trị cũ chép lúc khởi động (sidecar / tiến trình con dùng model cũ tới khi restart).
FORCED_ENV = "PINELINE_CFG_FORCED"


def _forced_keys() -> set[str]:
    return {k for k in (os.environ.get(FORCED_ENV) or "").split(",") if k}


def inject_env() -> None:
    """Chép pineline.config.json (rồi config.json) vào os.environ để tiến trình con kế thừa.
    Key LLM: file ghi đè env. Key khác: chỉ đặt khi env chưa có, và đánh dấu là "từ file"."""
    forced: set[str] = set()
    marked = _from_file_keys()
    for name in ("pineline.config.json", "config.json"):
        p = ROOT / name
        if not p.exists():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for k, v in data.items():
            k, sv = str(k), str(v)
            if k.startswith("_"):
                continue
            if k in LLM_FILE_FIRST_KEYS and sv.strip() and k not in forced:
                os.environ[k] = sv
                forced.add(k)
            elif k not in os.environ:
                os.environ[k] = sv
                marked.add(k)
    os.environ[FROM_FILE_ENV] = ",".join(sorted(marked))
    os.environ[FORCED_ENV] = ",".join(sorted(forced | _forced_keys()))


_LEGACY: dict = {"mt": None, "data": {}}


def _legacy_cfg() -> dict:
    """config.json (file thứ 2 inject_env chép vào env) — đọc lại khi file đổi."""
    p = ROOT / "config.json"
    try:
        mt = p.stat().st_mtime_ns
    except OSError:
        return {}
    if _LEGACY["mt"] != mt:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            _LEGACY.update(mt=mt, data=d if isinstance(d, dict) else {})
        except (OSError, ValueError) as e:
            print(f"[config] đọc config.json lỗi: {e}", flush=True)
            _LEGACY.update(mt=mt, data={})
    return _LEGACY["data"]


def get(key: str, default: str | None = None) -> str | None:
    """env var  >  config.json  >  default.

    Riêng SUB_*/HARDSUB_*/RENDER_ENCODER/model LLM/AGENT_* và key do inject_env chép từ file:
    config.json  >  env  >  default.
    """
    _load_cfg()
    if (key in _FILE_FIRST_KEYS or any(key.startswith(p) for p in _FILE_FIRST_PREFIXES)
            or key in _from_file_keys()):
        v = _CFG.get(key)
        if v is not None and str(v).strip() != "":
            return str(v)
        if _CFG and key in (_from_file_keys() | _forced_keys()):
            # B6: env chỉ là bản chép từ file lúc khởi động — file đã xoá key → mặc định. Review R1: key nạp từ
            # config.json (file thứ 2 của inject_env, get() không đọc nó) vẫn giữ giá trị env như trước.
            lv = _legacy_cfg().get(key)
            if lv is not None and str(lv).strip() != "":
                return os.getenv(key) or str(lv)
            return default
        v = os.getenv(key)
        if v:
            return v
        return default
    v = os.getenv(key)
    if v:
        return v
    v = _CFG.get(key)
    if v:
        return str(v)
    return default


def save_config(updates: dict) -> dict:
    """Ghi các khoá vào pineline.config.json (giữ nguyên khoá khác) rồi nạp lại. Giá trị None / "" = XOÁ khoá
    (về mặc định / chuỗi dự phòng). Ghi atomic. Trả cấu hình mới.

    fix 2026-11-15: http_routes/routes_uploader_settings gọi hàm này nhưng nó chưa từng tồn tại (V4/V5/V6) → lưu
    cài đặt ở trang cũ luôn lỗi 500."""
    from core.fileio import atomic_write_json, file_lock
    # B11 (2026-11-29): đọc-sửa-ghi trong khoá liên tiến trình (server + sidecar + UI lưu cùng lúc → mất khoá vừa lưu)
    with file_lock(_cfg_file, timeout=15.0):
        return _save_config_locked(updates, atomic_write_json)


def _save_config_locked(updates: dict, atomic_write_json) -> dict:
    _load_cfg(force=True)
    if _cfg_file.exists() and _CFG_ERR.get("msg"):
        # file hỏng → giữ bản cũ để cứu, rồi mới ghi (không lặng lẽ mất cấu hình)
        bad = _cfg_file.with_name(f"{_cfg_file.name}.unreadable-{time.strftime('%Y%m%d_%H%M%S')}")
        try:
            os.replace(_cfg_file, bad)
            print(f"[config] {_cfg_file.name} không đọc được ({_CFG_ERR['msg']}) → giữ bản cũ ở {bad.name}", flush=True)
        except OSError as e:
            raise RuntimeError(f"{_cfg_file.name} không đọc được ({_CFG_ERR['msg']}) và không giữ được bản cũ: {e}") from e
    data = dict(_CFG) if isinstance(_CFG, dict) else {}
    for k, v in (updates or {}).items():
        k = str(k).strip()
        if not k:
            continue
        if v is None or (isinstance(v, str) and not v.strip()):
            data.pop(k, None)
            os.environ.pop(k, None)      # inject_env có thể đã chép giá trị cũ vào env lúc khởi động
        else:
            data[k] = v.strip() if isinstance(v, str) else v
            if k in os.environ:          # env cũ không được đè giá trị vừa lưu
                os.environ[k] = str(data[k])
    atomic_write_json(_cfg_file, data, fsync=True)
    _load_cfg(force=True)
    return dict(_CFG)


_LOCAL_LLM_BASE = "http://127.0.0.1:8083/v1"


def _no_lan_base(key: str, raw) -> str:
    """URL LLM chung; địa chỉ LAN (vd 9router LAN cũ) → llama local, trừ khi ALLOW_LAN_LLM=1."""
    base = (str(raw or "").strip() or _LOCAL_LLM_BASE).rstrip("/")
    try:
        from core import machine as _m
        return _m.no_lan(key, base, _LOCAL_LLM_BASE)
    except Exception:  # noqa: BLE001
        return base


def _default_llm_model() -> str:
    """Model mặc định khi lời gọi không nêu model (LLM_MODEL). Model router cloud 9router cũ (ollama/…-cloud) → «local»."""
    m = str(get("LLM_MODEL") or "").strip()
    ml = m.lower()
    if not m or ml.startswith("ollama/") or "-cloud" in ml or ml.endswith(":cloud"):
        return "local"
    return m


def _llama_base() -> str:
    try:
        from core import machine as _m
        return _m.llama_base_url()
    except Exception as e:  # noqa: BLE001
        print(f"[config] đọc LLAMA_BASE_URL lỗi: {e}", flush=True)
        return _LOCAL_LLM_BASE


def _no_lan_aurora() -> str:
    try:
        from core import machine as _m
        return (_m.no_lan("AURORA_BASE_URL", (get("AURORA_BASE_URL") or "").rstrip("/"))
                or _m.no_lan("CHATGPT_BASE_URL", (get("CHATGPT_BASE_URL") or "").rstrip("/")))
    except Exception:  # noqa: BLE001
        return (get("AURORA_BASE_URL") or get("CHATGPT_BASE_URL") or "").rstrip("/")


def llm_settings() -> dict:
    """LLM cho job (dịch/review) — đọc lúc gọi để sửa pineline.config.json có hiệu lực không cần restart."""
    return {
        # 2026-11-21: chỉ 3 loại AI (nhà cung cấp / Aurora / AI trên máy) — base chung = llama-server trên máy;
        # LLM_BASE_URL (9router LAN cũ) không còn đọc.
        "base": _llama_base(),
        "key": "sk-local",
        "model": _default_llm_model(),
        "translate_model": get("TRANSLATE_MODEL") or None,
        "review_model": get("REVIEW_MODEL") or None,
        "name_model": get("NAME_MODEL") or None,
        "pronoun_model": get("PRONOUN_MODEL") or None,
        "chatgpt_base": _no_lan_aurora(),
        "chatgpt_model": get("CHATGPT_MODEL") or "gpt-5-6-mini",
    }


def pass_llm_model(kind: str = "pronoun") -> str | None:
    """Model cho pass ngắn (name/pronoun). Ưu tiên NAME_MODEL/PRONOUN_MODEL → CHATGPT_* → REVIEW → LLM."""
    kind = (kind or "").strip().lower()
    if kind == "name":
        m = get("NAME_MODEL")
    else:
        m = get("PRONOUN_MODEL")
    if m and str(m).strip():
        return str(m).strip()
    cg = get("CHATGPT_MODEL")
    if cg and str(cg).strip():
        raw = str(cg).strip()
        return raw if raw.startswith(("chatgpt/", "aurora/")) else f"chatgpt/{raw}"
    return get("REVIEW_MODEL") or get("LLM_MODEL")


def agent_llm() -> dict:
    """LLM cho agent chat / feeder: AGENT_* rồi LLM_* (cả hai file trước env)."""
    # 2026-11-21: AGENT_BASE_URL / LLM_BASE_URL bỏ — model «local» của trợ lý luôn tới llama-server trên máy
    # (trước: config cũ AGENT_BASE_URL=:3377 (cổng Aurora) → «local» gửi nhầm sang Aurora, lỗi kết nối).
    model = get("AGENT_MODEL") or "local"
    fb = (get("AGENT_FALLBACK_MODEL") or "").strip()
    return {
        "base": _llama_base(),
        "key": "sk-local",
        "model": model,
        "fallback": fb if fb and fb != model else "",
    }


def venv_python(venv_dir: str | Path) -> str:
    """Đường dẫn python trong venv, đúng theo OS."""
    d = Path(venv_dir)
    return str(d / ("Scripts/python.exe" if IS_WIN else "bin/python"))


# --- Đường dẫn mặc định: venv nằm CẠNH thư mục project (../vieneu_env) cho máy mới ---
_default_vieneu_env = str(ROOT.parent / "vieneu_env")
_default_omni_env = str(ROOT.parent / "OmniVoiceStudio-v2" / (".venv"))

VIENEU_PY = get("VIENEU_PY", venv_python(get("PINELINE_VIENEU_ENV", _default_vieneu_env)))
OMNI_PY = get("OMNI_PY", venv_python(get("PINELINE_OMNI_ENV", _default_omni_env)))
OMNI_CWD = get("OMNI_CWD", str(Path(OMNI_PY).parent.parent.parent))   # thư mục repo OmniVoice
HF_HOME = get("HF_HOME", str(ROOT / ".cache" / "hf"))
OMNI_MODEL = get("OMNI_MODEL", "splendor1811/omnivoice-vietnamese")
VIENEU_DEVICE = get("VIENEU_DEVICE", "cuda")
OMNI_DEVICE = get("OMNI_DEVICE", "cuda")
