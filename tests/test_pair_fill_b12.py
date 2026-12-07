"""B12 (2026-11-29): pair_fill model=None không bỏ model chính (đi thẳng dự phòng)."""
import engines.cloud_retry as cloud_retry
import engines.llm as llm
from engines.translate_simple import cfg, pair_fill


def test_none_model_uses_primary_first(monkeypatch):
    monkeypatch.setattr(cfg, "review_model", lambda wd=None: "main/x")
    monkeypatch.setattr(cfg, "fallback_models", lambda p=None: ["fb/x"])
    monkeypatch.setattr(cloud_retry, "call_with_cloud_retry", lambda fn, **k: fn())
    monkeypatch.setattr(pair_fill, "build_prompt", lambda *a, **k: "u")
    used = []
    monkeypatch.setattr(llm, "chat", lambda msgs, model=None, **k: used.append(model) or '{"pairs": []}')
    cands = [{"who": "A", "to": "B", "n": 3}]
    monkeypatch.setattr(pair_fill, "candidates", lambda *a, **k: cands)
    try:
        pair_fill.run([], None, model=None, conf_review=0.7, min_n=1, conf_min=0.5)
    except Exception:
        pass
    assert used[:1] == ["main/x"]
