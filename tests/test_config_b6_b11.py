"""B6 + B11 (2026-11-29): core.config."""
import json
import threading

import core.config as config


def _setup(tmp_path, monkeypatch, data):
    f = tmp_path / "pineline.config.json"
    f.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(config, "_cfg_file", f)
    monkeypatch.setattr(config, "ROOT", tmp_path)
    for k in ("SIMPLE_MODEL", "X", config.FROM_FILE_ENV, config.FORCED_ENV):
        monkeypatch.setenv(k, "x")      # ghi nhận giá trị gốc (kể cả «không có») → trả lại sau test, inject_env không rò
        monkeypatch.delenv(k)
    config._load_cfg(force=True)
    return f


def test_b6_cleared_model_not_taken_from_stale_env(tmp_path, monkeypatch):
    f = _setup(tmp_path, monkeypatch, {"SIMPLE_MODEL": "deepseek/old", "X": 1})
    config.inject_env()                                    # tiến trình khởi động: env = bản chép từ file
    assert config.get("SIMPLE_MODEL") == "deepseek/old"
    # tiến trình KHÁC (UI) xoá model → file không còn key; tiến trình này vẫn còn env cũ
    f.write_text(json.dumps({"X": 1}), encoding="utf-8")
    config._load_cfg(force=True)
    assert config.get("SIMPLE_MODEL", "mặc-định") == "mặc-định"


def test_b11_concurrent_saves_keep_all_keys(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, {})
    ts = [threading.Thread(target=config.save_config, args=({f"K{i}": str(i)},)) for i in range(20)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    data = json.loads((tmp_path / "pineline.config.json").read_text(encoding="utf-8"))
    assert all(data.get(f"K{i}") == str(i) for i in range(20))


def test_review_r1_key_only_in_config_json_kept(tmp_path, monkeypatch):
    """Review R1: key chỉ có trong config.json (vd AGENT_BASE_URL) vẫn đọc được sau inject_env."""
    _setup(tmp_path, monkeypatch, {"SIMPLE_MODEL": "a"})
    (tmp_path / "config.json").write_text(json.dumps({"AGENT_BASE_URL": "http://x/v1"}), encoding="utf-8")
    monkeypatch.setenv("AGENT_BASE_URL", "x")
    monkeypatch.delenv("AGENT_BASE_URL")
    config.inject_env()
    assert config.get("AGENT_BASE_URL") == "http://x/v1"


def test_config_utf16_file_read(tmp_path, monkeypatch):
    """2026-12-01: pineline.config.json ghi bằng PowerShell `>` (UTF-16 + BOM) — trước bị coi là trống, im lặng."""
    f = _setup(tmp_path, monkeypatch, {})
    f.write_bytes(json.dumps({"SIMPLE_MODEL": "deepseek/x"}).encode("utf-16"))
    config._load_cfg(force=True)
    assert config.get("SIMPLE_MODEL") == "deepseek/x" and config.config_error() == ""


def test_corrupt_config_backed_up_before_save(tmp_path, monkeypatch):
    f = _setup(tmp_path, monkeypatch, {})
    f.write_text("{hỏng", encoding="utf-8")
    config._load_cfg(force=True)
    assert config.config_error()
    config.save_config({"K": "v"})
    assert json.loads(f.read_text(encoding="utf-8")) == {"K": "v"}
    assert [p.name for p in tmp_path.glob("pineline.config.json.unreadable-*")]      # bản cũ còn giữ


def test_clean_key():
    from core.ai_models import clean_key
    assert clean_key("  Bearer sk-abc​123\n") == "sk-abc123"
    assert clean_key('"sk-abc"') == "sk-abc"
    assert clean_key("﻿sk-a b ") == "sk-ab"
