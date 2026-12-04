"""Lõi dùng chung cho nhà cung cấp LLM có API chuẩn OpenAI (`POST {base}/chat/completions`).

Mỗi nhà cung cấp (deepseek.py, alibaba.py…) chỉ khai báo một `Provider`: URL / tên khoá cấu hình / model mặc định /
chỉnh payload riêng. Module này lo phần chung: lấy key, gửi request, thử lại lỗi tạm, báo lỗi rõ ràng.

Lỗi trả ra đều là `engines.llm.LLMUnavailable` (cùng loại các đường khác) và giữ nguyên `requests.HTTPError` ở
`__cause__` → `engines.cloud_retry.classify_cloud_retry` đọc được mã HTTP: 429 = «limit», 5xx / timeout / mất kết nối =
«transient» (hàng chờ tự thử lại), 400/401/403/404 = lỗi cấu hình (không thử lại).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import requests

RETRY_STATUS = {429, 500, 502, 503, 504}
NO_RETRY_STATUS = {400, 401, 403, 404, 413, 422}


def _cfg(key: str, default: str = "") -> str:
    """Đọc cấu hình LÚC GỌI (env > pineline.config.json) — sửa key không cần restart."""
    try:
        from core.config import get
        v = get(key, default)
    except Exception:  # noqa: BLE001 — chạy ngoài server (script) vẫn đọc env
        import os
        v = os.getenv(key, default)
    return str(v or "").strip()


@dataclass(frozen=True)
class Provider:
    name: str                                   # tiền tố model: "<name>/<model>"
    label: str                                  # tên hiển thị
    default_base: str
    base_keys: tuple[str, ...]                  # khoá cấu hình URL (khoá đầu có giá trị thắng)
    key_keys: tuple[str, ...]                   # khoá cấu hình API key
    default_model: str = ""                     # KHÔNG ghi cứng tên model (nhà cung cấp đổi/khai tử tên) — rỗng = bắt chọn
    max_tokens_cap: int = 8192                  # trần max_tokens của nhà cung cấp
    default_concurrency: int = 32               # số request song song mặc định (<TÊN>_CONCURRENCY để đổi)
    adjust: Callable[[dict, str], None] | None = field(default=None, compare=False)   # chỉnh payload riêng
    env: str = ""                               # tiền tố khoá cấu hình phụ (<env>_MAX_TOKENS…); rỗng = NAME
    custom: bool = False                        # nhà cung cấp tùy chỉnh (người dùng tự khai — providers/custom.py)

    def env_prefix(self) -> str:
        return self.env or self.name.upper()

    def base(self) -> str:
        for k in self.base_keys:
            v = _cfg(k)
            if v:
                return v.rstrip("/")
        return self.default_base.rstrip("/")

    def key(self) -> str:
        for k in self.key_keys:
            v = _cfg(k)
            if v:
                # 2026-12-01: key lưu từ trước có thể lẫn ký tự vô hình / «Bearer » → 401 dù key đúng (core.ai_models)
                try:
                    from core.ai_models import clean_key
                    v = clean_key(v) or v
                except Exception as e:  # noqa: BLE001
                    print(f"[providers] làm sạch key {k} lỗi: {e}", flush=True)
                return v
        return ""

    def configured(self) -> bool:
        return bool(self.key())

    def concurrency(self) -> int:
        """Số request gửi cùng lúc tới nhà cung cấp (luồng dịch simple): <TÊN>_CONCURRENCY, mặc định 32."""
        raw = _cfg(f"{self.env_prefix()}_CONCURRENCY")
        try:
            v = int(float(raw)) if raw else self.default_concurrency
        except ValueError:
            print(f"[{self.name}] {self.env_prefix()}_CONCURRENCY={raw!r} không phải số → {self.default_concurrency}",
                  flush=True)
            v = self.default_concurrency
        return max(1, min(v, 512))

    def _opt_int(self, suffix: str, lo: int, hi: int) -> int:
        """Cài đặt số tuỳ chọn <ENV>_<suffix>; trống / sai → 0 (= không giới hạn riêng)."""
        raw = _cfg(f"{self.env_prefix()}_{suffix}")
        if not raw:
            return 0
        try:
            return max(lo, min(int(float(raw)), hi))
        except ValueError:
            print(f"[{self.name}] {self.env_prefix()}_{suffix}={raw!r} không phải số — bỏ qua", flush=True)
            return 0

    def reasoning_effort(self) -> str:
        """2026-11-29: «Mức suy nghĩ» (<ENV>_REASONING_EFFORT: low / medium / high / none…) gửi kèm mỗi lần gọi.
        Đo thật với relay Keyora: glm-5.3-flash mặc định SUY NGHĨ rất dài — 20 câu đốt hết 16384 token, nội dung
        rỗng; `thinking: disabled` / `enable_thinking: false` vẫn nghĩ; chỉ `reasoning_effort: low` tắt được.
        Trống = không gửi (mặc định của model). Dịch vụ không nhận tham số → tự bỏ (_autofix_400)."""
        return _cfg(f"{self.env_prefix()}_REASONING_EFFORT").strip().lower()

    def lot_max(self) -> int:
        """2026-11-29: «Lô tối đa (câu)» riêng nhà cung cấp (<ENV>_LOT_MAX) — vd dịch vụ trung gian giới hạn output
        (Keyora/DS-flash: lô 100 ổn, 150+ cụt). 0 = không giới hạn riêng (chỉ theo trần output)."""
        return self._opt_int("LOT_MAX", 4, 2000)

    def in_cap(self) -> int:
        """2026-11-29: «Trần input (token)» (<ENV>_MAX_INPUT_TOKENS) — dịch vụ giới hạn độ dài prompt: phần «cả phim»
        tự chia chương cho vừa. 0 = không giới hạn riêng (theo SIMPLE_FULL_MAX_TOKENS)."""
        return self._opt_int("MAX_INPUT_TOKENS", 2000, 2_000_000)

    def out_cap(self) -> int:
        """Trần max_tokens output: <TÊN>_MAX_TOKENS trong cấu hình (vd DEEPSEEK_MAX_TOKENS=16384), mặc định
        max_tokens_cap. Gửi quá trần model hỗ trợ → nhà cung cấp trả 400, nên chỉ nâng khi model cho phép."""
        raw = _cfg(f"{self.env_prefix()}_MAX_TOKENS")
        try:
            v = int(float(raw)) if raw else self.max_tokens_cap
        except ValueError:
            print(f"[{self.name}] {self.env_prefix()}_MAX_TOKENS={raw!r} không phải số → {self.max_tokens_cap}", flush=True)
            v = self.max_tokens_cap
        return max(256, min(v, 1_000_000))


def _error(provider: Provider, msg: str, cause: BaseException | None = None):
    from engines.llm import LLMUnavailable
    err = LLMUnavailable(f"{provider.label}: {msg}")
    if cause is not None:
        err.__cause__ = cause
    return err


def _ensure_json_word(messages: list[dict]) -> list[dict]:
    """JSON mode của DeepSeek / Qwen bắt buộc prompt có chữ «json» — thiếu thì thêm một dòng vào system."""
    if any("json" in str(m.get("content") or "").lower() for m in messages):
        return messages
    out = [dict(m) for m in messages]
    note = "Trả lời bằng JSON."
    if out and out[0].get("role") == "system":
        out[0]["content"] = f"{out[0].get('content') or ''}\n{note}".strip()
    else:
        out.insert(0, {"role": "system", "content": note})
    return out


def _autofix_400(payload: dict, text: str) -> bool:
    """Nhà cung cấp bên thứ ba từ chối tham số chuẩn OpenAI (400): bỏ / đổi đúng tham số bị chê rồi gửi lại.
    - response_format (JSON mode) không hỗ trợ → bỏ (prompt vẫn yêu cầu JSON);
    - model mới của OpenAI: «max_tokens» → «max_completion_tokens»; temperature chỉ nhận mặc định → bỏ.
    Mỗi tham số sửa tối đa 1 lần (payload đổi → lần sau không khớp nữa). True = đã sửa, gửi lại."""
    t = (text or "").lower()
    if "max_tokens" in payload and "max_completion_tokens" in t:
        payload["max_completion_tokens"] = payload.pop("max_tokens")
        return True
    if "temperature" in payload and "temperature" in t:
        payload.pop("temperature")
        return True
    if "response_format" in payload and ("response_format" in t or "json_object" in t or "json mode" in t):
        payload.pop("response_format")
        return True
    if "reasoning_effort" in payload and "reasoning" in t:
        payload.pop("reasoning_effort")
        return True
    return False


def chat_message(
    provider: Provider,
    model: str,
    messages: list[dict],
    *,
    temperature: float | None = 0.3,
    max_tokens: int = 8192,
    json_mode: bool = False,
    tools: list[dict] | None = None,
    tool_choice: Any = None,
    retries: int = 4,
    timeout: int = 300,
) -> dict:
    """Một lần gọi chat/completions → message dict của assistant ({content, tool_calls?, reasoning_content?})."""
    key = provider.key()
    if not key:
        raise _error(provider, f"chưa có API key — điền {provider.key_keys[0]} trong Cài đặt AI / pineline.config.json")
    model = (model or provider.default_model).strip()
    if not model:
        raise _error(provider, f"chưa chọn tên model — ghi «{provider.name}/<tên>» (bấm «Lấy danh sách model» trong "
                               "Cài đặt AI để xem tên đang có)")
    if json_mode:
        messages = _ensure_json_word(messages)
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max(1, min(int(max_tokens or provider.out_cap()), provider.out_cap())),
        "stream": False,
    }
    if temperature is not None:
        payload["temperature"] = temperature
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = tool_choice if tool_choice is not None else "auto"
    if provider.adjust is not None:
        provider.adjust(payload, model)
    eff = provider.reasoning_effort()
    if eff:
        payload["reasoning_effort"] = eff

    url = f"{provider.base()}/chat/completions"
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    last: BaseException | None = None
    n_try, fixes, attempt = max(1, retries), 0, -1
    while attempt + 1 < n_try + fixes:
        attempt += 1
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=timeout)
        except (requests.Timeout, requests.ConnectionError) as e:
            last = e
            print(f"[{provider.name}] lỗi mạng (thử {attempt + 1 - fixes}/{retries}): {e}", flush=True)
            time.sleep(min(2 ** attempt, 8))
            continue
        if r.status_code == 400 and fixes < 4 and _autofix_400(payload, r.text):
            fixes += 1                    # sửa tham số không tính là một lần thử
            print(f"[{provider.name}] HTTP 400 — bỏ/đổi tham số không hỗ trợ rồi gửi lại: {r.text[:160]}", flush=True)
            continue
        if r.status_code in NO_RETRY_STATUS:
            hint = {401: "sai API key", 403: "key không có quyền / hết hạn mức", 404: "sai địa chỉ hoặc tên model",
                    400: "request bị từ chối (tên model / tham số)", 413: "nội dung quá dài"}.get(r.status_code, "")
            http = requests.HTTPError(f"{r.status_code} {r.text[:300]}", response=r)
            raise _error(provider, f"HTTP {r.status_code}{' — ' + hint if hint else ''}: {r.text[:300]}", http)
        if r.status_code in RETRY_STATUS or r.status_code >= 500:
            last = requests.HTTPError(f"{r.status_code} {r.text[:200]}", response=r)
            wait = min(2 ** attempt, 8)
            ra = r.headers.get("Retry-After")
            if ra and ra.replace(".", "", 1).isdigit():
                wait = min(float(ra), 30)
            print(f"[{provider.name}] HTTP {r.status_code} (thử {attempt + 1}/{retries}) — chờ {wait}s", flush=True)
            time.sleep(wait)
            continue
        try:
            r.raise_for_status()
            data = r.json()
        except (requests.HTTPError, ValueError) as e:
            raise _error(provider, f"phản hồi không đọc được (HTTP {r.status_code}): {r.text[:200]}", e) from e
        msg = ((data.get("choices") or [{}])[0].get("message")) or {}
        return msg
    raise _error(provider, f"gọi thất bại sau {retries} lần: {last}", last)


def _last_json_object(text: str) -> str | None:
    """Khối {...} hợp lệ CUỐI CÙNG trong text (model suy luận hay viết JSON đáp án ở cuối phần suy nghĩ)."""
    import json as _json
    dec = _json.JSONDecoder()
    best = None
    i = text.find("{")
    while i >= 0:
        try:
            _, end = dec.raw_decode(text, i)
            best = text[i:end]
            i = text.find("{", end)
        except ValueError:
            i = text.find("{", i + 1)
    return best


def chat_text(provider: Provider, model: str, messages: list[dict], **kw) -> str:
    """Như chat_message nhưng trả text.
    B7 (2026-11-29): trước — content rỗng thì trả NGUYÊN phần suy luận (reasoning_content) → «tên phim» / tiêu đề =
    cả đoạn suy nghĩ. Nay: bỏ khối <think>…</think> trong content; content rỗng + json_mode → lấy JSON cuối trong phần
    suy luận; không có → lỗi rõ (người gọi thử lại / dùng dự phòng) thay vì trả rác."""
    import re as _re
    msg = chat_message(provider, model, messages, **kw)
    content = str(msg.get("content") or "")
    content = _re.sub(r"(?is)<think>.*?</think>", "", content).strip()
    if content:
        return content
    reasoning = str(msg.get("reasoning_content") or "").strip()
    if reasoning and kw.get("json_mode"):
        js = _last_json_object(reasoning)
        if js:
            return js
    if reasoning:
        raise _error(provider, f"model {model} chỉ trả phần suy nghĩ, không có câu trả lời (hết max_tokens khi "
                               f"đang suy luận?) — tăng MAX_TOKENS hoặc chọn model không suy luận")
    return ""


def same_host(a: str, b: str) -> bool:
    """Cùng scheme+host+port (so địa chỉ người dùng gõ với địa chỉ đã lưu của key)."""
    from urllib.parse import urlsplit
    try:
        ua, ub = urlsplit((a or "").strip()), urlsplit((b or "").strip())
        return bool(ua.hostname) and (ua.scheme, (ua.hostname or "").lower(), ua.port) == \
            (ub.scheme, (ub.hostname or "").lower(), ub.port)
    except ValueError:
        return False


# ── Danh sách model thật của nhà cung cấp (GET {base}/models) ──
_MODELS_CACHE: dict[str, tuple[float, list[str]]] = {}       # tên nhà cung cấp → (lúc lấy, [id])


def list_models(provider: Provider, *, api_key: str | None = None, base_url: str | None = None,
                timeout: int = 20) -> list[str]:
    """Hỏi nhà cung cấp danh sách model key này dùng được (API chuẩn OpenAI `GET /models`).
    api_key / base_url: dùng tạm (chưa lưu) — vd người dùng vừa gõ key trong Cài đặt AI. Lỗi → LLMUnavailable."""
    base = ((base_url or "").strip() or provider.base()).rstrip("/")
    key = (api_key or "").strip()
    if not key:
        if not same_host(base, provider.base()):
            # base_url lạ + không kèm key: KHÔNG gửi key đã lưu tới máy chủ khác (rò key qua SSRF)
            raise _error(provider, f"địa chỉ {base} khác địa chỉ đã lưu — điền API key cho địa chỉ này rồi bấm lại")
        key = provider.key()
    if not key:
        raise _error(provider, f"chưa có API key — điền {provider.key_keys[0]} rồi bấm lại")
    url = f"{base}/models"
    try:
        r = requests.get(url, headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
    except (requests.Timeout, requests.ConnectionError) as e:
        raise _error(provider, f"không kết nối được {url}: {e}", e) from e
    if r.status_code != 200:
        hint = {401: "sai API key", 403: "key không có quyền", 404: "sai địa chỉ (base URL)"}.get(r.status_code, "")
        http = requests.HTTPError(f"{r.status_code} {r.text[:300]}", response=r)
        raise _error(provider, f"HTTP {r.status_code}{' — ' + hint if hint else ''}: {r.text[:300]}", http)
    try:
        data = r.json()
    except ValueError as e:
        raise _error(provider, f"phản hồi /models không phải JSON: {r.text[:200]}", e) from e
    items = data.get("data") if isinstance(data, dict) else data
    ids = sorted({str(x.get("id") if isinstance(x, dict) else x).strip().removeprefix("models/")
                  for x in (items or [])} - {"", "None"})
    if not ids:
        raise _error(provider, f"/models trả danh sách rỗng: {r.text[:200]}")
    if not api_key and not base_url:          # chỉ nhớ danh sách của key/URL ĐÃ LƯU
        _MODELS_CACHE[provider.name] = (time.time(), ids)
    return ids


def cached_models(provider: Provider) -> tuple[float, list[str]]:
    """(lúc lấy, [id]) lần gần nhất `list_models` thành công cho key đã lưu; chưa lấy → (0, [])."""
    return _MODELS_CACHE.get(provider.name, (0.0, []))


# Từ khoá loại model KHÔNG dùng để dịch/soát chữ (ảnh, âm thanh, embedding, suy luận chậm…).
_SKIP_WORDS = ("embed", "rerank", "audio", "tts", "asr", "speech", "image", "vision", "-vl", "vl-", "ocr", "omni",
               "realtime", "math", "coder", "reasoner", "thinking", "-r1", "moderation", "translate", "mt-", "deep-research")
# Ưu tiên: bản nhanh rẻ cho dịch/soát hàng loạt.
_PREFER = ("flash", "plus", "chat", "turbo", "max", "pro")


def pick_model(ids: list[str]) -> str:
    """Chọn model cho dịch/soát từ danh sách thật: ưu tiên «flash»; bỏ model ảnh/âm thanh/suy luận; bản có ngày
    (snapshot) xếp sau bản không ngày. Không có gì hợp → chuỗi rỗng."""
    def _skip(m: str) -> bool:
        ml = m.lower()
        return any(w in ml for w in _SKIP_WORDS)

    cand = [m for m in ids if not _skip(m)]
    if not cand:
        return ""

    def _rank(m: str):
        ml = m.lower()
        pref = next((i for i, w in enumerate(_PREFER) if w in ml), len(_PREFER))
        dated = bool(re.search(r"\d{4}-?\d{2}-?\d{2}|-\d{4}$", ml))
        latest = 0 if "latest" in ml else 1
        return (pref, dated, latest, len(ml), ml)

    return sorted(cand, key=_rank)[0]
