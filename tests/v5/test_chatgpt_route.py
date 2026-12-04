"""Route chatgpt/aurora trong llm.chat + pass_llm_model."""
from __future__ import annotations

import core.config as config
import engines.llm as llm


def test_is_chatgpt_prefix():
    assert llm.is_chatgpt("chatgpt/gpt-5-6-mini")
    assert llm.is_chatgpt("aurora/auto")
    assert not llm.is_chatgpt("local")
    assert not llm.is_chatgpt("gpt-5-6-mini")  # thiếu tiền tố → không tự nhảy Aurora


def _cfg(tmp_path, monkeypatch, data):
    """2026-11-29: pineline.config.json không còn nằm trong git (cấu hình riêng của máy) → test dùng file tạm."""
    import json
    f = tmp_path / "pineline.config.json"
    f.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(config, "_cfg_file", f)
    monkeypatch.setattr(config, "_CFG", {})
    monkeypatch.setattr(config, "_cfg_mtime", 0.0)
    for k in ("NAME_MODEL", "PRONOUN_MODEL", "CHATGPT_MODEL", "REVIEW_MODEL", "LLM_MODEL"):
        monkeypatch.delenv(k, raising=False)
    config._load_cfg(force=True)


def test_pass_llm_model_prefers_name_pronoun(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, {"NAME_MODEL": "chatgpt/gpt-5-6-mini", "PRONOUN_MODEL": "chatgpt/gpt-5-6",
                                 "CHATGPT_MODEL": "gpt-4o"})
    assert config.pass_llm_model("name") == "chatgpt/gpt-5-6-mini"
    assert config.pass_llm_model("pronoun") == "chatgpt/gpt-5-6"


def test_pass_llm_model_falls_back_chatgpt(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, {"NAME_MODEL": "", "PRONOUN_MODEL": "", "CHATGPT_MODEL": "gpt-5-6-mini"})
    assert config.pass_llm_model("name") == "chatgpt/gpt-5-6-mini"
