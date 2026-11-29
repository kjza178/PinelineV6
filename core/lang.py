"""core/lang.py — ngôn ngữ ĐÍCH của job (2026-11-30): Tiếng Việt (mặc định) hoặc English.

Job lưu `request.target` dạng tên hiển thị («Tiếng Việt» / «English»); mọi nơi cần quyết theo ngôn ngữ gọi `code(target)`.
Trường dữ liệu `vi` trong script / asr giữ tên cũ nhưng nghĩa là «bản dịch đích» (không đổi schema để không vỡ code cũ).

Khác nhau theo ngôn ngữ:
  - dịch simple: bộ prompt (stage_review.SYSTEM_PROMPT / _EN), bỏ kiểm xưng hô + gợi ý thành ngữ + chuẩn số kiểu Việt;
  - TTS: tiếng Anh chỉ OmniVoice (VieNeu chỉ đọc tiếng Việt) với model đa ngôn ngữ OMNI_MODEL_EN + language=English;
  - kiểm nghe lại (whisper) theo ngôn ngữ đích.
"""
from __future__ import annotations

LANGS: dict[str, dict] = {
    "vi": {"name": "Tiếng Việt", "prompt": "Vietnamese", "tts": "Vietnamese", "whisper": "vi"},
    "en": {"name": "English", "prompt": "English", "tts": "English", "whisper": "en"},
}
DEFAULT = "vi"
_ALIASES = {
    "vi": "vi", "vie": "vi", "vietnamese": "vi", "tiếng việt": "vi", "tieng viet": "vi", "việt": "vi",
    "en": "en", "eng": "en", "english": "en", "tiếng anh": "en", "tieng anh": "en", "anh": "en",
}


def code(target: str | None) -> str:
    """«Tiếng Việt» / «vi» / «English» / «Tiếng Anh» / «en» → "vi" | "en". Lạ / trống → "vi" (hành vi cũ)."""
    t = str(target or "").strip().lower()
    return _ALIASES.get(t, DEFAULT)


def name(target: str | None) -> str:
    """Tên hiển thị chuẩn để lưu vào request.target và đưa vào prompt lập hồ sơ («Trung → English»)."""
    return LANGS[code(target)]["name"]


def is_en(target: str | None) -> bool:
    return code(target) == "en"


def tts_language(target: str | None) -> str:
    return LANGS[code(target)]["tts"]


def whisper_code(target: str | None) -> str:
    return LANGS[code(target)]["whisper"]


def of_work_dir(work_dir) -> str:
    """Mã ngôn ngữ đích của job theo manifest (request.target). Không đọc được → "vi"."""
    import json
    from pathlib import Path
    try:
        d = json.loads((Path(work_dir) / "manifest.json").read_text(encoding="utf-8"))
        return code((d.get("request") or {}).get("target"))
    except (OSError, ValueError):
        return DEFAULT


def choices() -> list[dict]:
    return [{"code": k, "name": v["name"]} for k, v in LANGS.items()]
