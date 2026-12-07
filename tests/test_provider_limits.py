"""2026-11-29: giới hạn riêng nhà cung cấp (dịch vụ trung gian như Keyora/DS-flash): «Lô tối đa», «Trần input»;
lô bị cụt chia đôi chạy lại ngay."""
from __future__ import annotations

import json

import pytest

import core.config as config
from core import ai_models
from engines.translate_simple import cfg, film_context, stage_review as sr


@pytest.fixture
def conf(tmp_path, monkeypatch):
    f = tmp_path / "pineline.config.json"
    f.write_text(json.dumps({"CUSTOM_PROVIDERS": json.dumps([{"name": "keyora", "label": "Keyora",
                                                               "base_url": "https://k/v1"}])}), encoding="utf-8")
    monkeypatch.setattr(config, "_cfg_file", f)
    monkeypatch.setattr(config, "_CFG", {})
    monkeypatch.setattr(config, "_cfg_mtime", 0.0)
    for k in ("CUSTOM_KEYORA_LOT_MAX", "CUSTOM_KEYORA_MAX_INPUT_TOKENS", "CUSTOM_KEYORA_MAX_TOKENS",
              "CUSTOM_KEYORA_CONCURRENCY", "SIMPLE_FULL_BATCH", "SIMPLE_LOT_MAX", "SIMPLE_FULL_MAX_TOKENS"):
        monkeypatch.delenv(k, raising=False)
    config._load_cfg(force=True)
    return f


def test_lot_max_caps_lot_size(conf):
    film = object()
    # 2990 câu ÷ 32 request = 94 câu/lô; trần output 8192 → ≤84 (90 token/câu)
    assert film_context.lot_size("keyora/ds-flash", film, 2990) == 84
    ai_models.apply(providers_cfg={"keyora": {"lot_max": "50", "max_tokens": "16000"}})
    assert film_context.lot_size("keyora/ds-flash", film, 2990) == 50      # trần lô riêng thắng
    assert film_context.lot_size("deepseek/x", film, 2990) == 84           # nhà khác không bị ảnh hưởng
    with pytest.raises(ValueError, match="lô tối đa"):
        ai_models.apply(providers_cfg={"keyora": {"lot_max": "abc"}})
    row = next(p for p in ai_models.snapshot()["providers"] if p["name"] == "keyora")
    assert row["lot_max"] == 50 and row["lot_max_key"] == "CUSTOM_KEYORA_LOT_MAX"


def test_input_cap_lowers_full_context(conf):
    assert cfg.full_max_tokens_for("keyora/x") == 40000
    ai_models.apply(providers_cfg={"keyora": {"in_cap": "16000"}})
    assert cfg.full_max_tokens_for("keyora/x") == 10000                    # chừa 6000 cho system + lô
    assert cfg.full_max_tokens_for("deepseek/x") == 40000


def test_truncated_lot_split_immediately(monkeypatch):
    rows = [{"i": i, "zh": f"z{i}", "vi": ""} for i in range(1, 41)]

    class Store:
        def __init__(self):
            self.rows = rows

        def note(self, *a):
            pass

        def write(self):
            pass
    calls = []

    def fake_call(system, user, want, **k):
        calls.append(len(want))
        if len(want) > 20:
            raise sr.BadOutput("JSON hỏng/cụt (len=9000)")
        return {i: {"vi": f"v{i}", "conf": 0.9} for i in want}
    monkeypatch.setattr(sr, "call_llm", fake_call)
    monkeypatch.setattr(sr, "build_prompt", lambda lot, b, a, pv, film=None, **k: ("s", "u"))
    monkeypatch.setattr(sr, "apply_result", lambda store, rows, job, res, step, done: done.update(job["pos"]) or len(res))
    monkeypatch.setattr(cfg, "workers_for", lambda m: 1)
    st = sr.run(Store(), pv=None, model="keyora/x", batch=40, film=None)
    assert calls == [40, 20, 20] and st["n_left"] == 0                     # chia đôi ngay, không đợi lượt cuối


def test_raise_output_cap_grows_lot_and_tiny_garbage_not_split(conf):
    """Trần output 8192 là của Pineline (không phải relay) — nâng 16384 thì lô to theo; rác 8 token không chia lô."""
    ai_models.apply(providers_cfg={"keyora": {"max_tokens": "16384"}})
    assert film_context.lot_size("keyora/glm", object(), 150 * 32) == 150      # (16384−600)÷90 = 175 ≥ 150
    assert not sr._is_truncated(sr.BadOutput("JSON hỏng/cụt (len=30) · cuối='ok'"))
    assert sr._is_truncated(sr.BadOutput("JSON hỏng/cụt (len=24000)"))


def test_reasoning_effort_sent_and_autodropped(conf, monkeypatch):
    """Đo thật Keyora: glm-5.3-flash mặc định suy nghĩ dài (20 câu hết 16384 token, nội dung rỗng); chỉ
    reasoning_effort=low tắt được → cài đặt «Suy nghĩ» riêng nhà cung cấp; dịch vụ không nhận → tự bỏ."""
    from engines import providers
    from engines.providers import _openai
    ai_models.apply(providers_cfg={"keyora": {"reasoning_effort": "low", "api_key": "sk-test-1234"}})
    with pytest.raises(ValueError, match="mức suy nghĩ"):
        ai_models.apply(providers_cfg={"keyora": {"reasoning_effort": "max"}})
    sent = []

    class R:
        def __init__(self, code, body):
            self.status_code, self.text, self._b, self.headers = code, json.dumps(body), body, {}

        def json(self):
            return self._b

        def raise_for_status(self):
            pass

    def post(url, headers=None, json=None, timeout=None):
        sent.append(dict(json))
        if len(sent) == 1:
            return R(400, {"error": "unknown parameter reasoning_effort"})
        return R(200, {"choices": [{"message": {"content": "ok"}}]})
    monkeypatch.setattr(_openai.requests, "post", post)
    p, bare = providers.resolve("keyora/glm-5.3-flash")
    assert _openai.chat_text(p, bare, [{"role": "user", "content": "x"}], retries=1) == "ok"
    assert sent[0]["reasoning_effort"] == "low" and "reasoning_effort" not in sent[1]
