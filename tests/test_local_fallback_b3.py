"""B3 (2026-11-29): dự phòng sang AI trên máy không gửi cả phim, không dội 32 request cùng lúc."""
import json
import threading
import time

import engines.cloud_retry as cloud_retry
import engines.llm as llm
from engines.translate_simple import cfg, stage_review


def test_local_fallback_trims_prefix_and_limits_concurrency(monkeypatch):
    monkeypatch.setattr(cloud_retry, "call_with_cloud_retry", lambda fn, **k: fn())
    monkeypatch.setattr(cfg, "fallback_models", lambda p=None: ["local"])
    monkeypatch.setattr(cfg, "workers_for", lambda m: 2 if m == "local" else 32)
    film_lines = "\n".join(f"{i}|这是第{i}句台词" for i in range(5000))
    prefix = "HỒ SƠ PHIM (dùng cho MỌI lô):\nNhân vật: A\n\nTOÀN BỘ PHIM — CHỈ ĐỌC\n" + film_lines
    st = {"cur": 0, "peak": 0, "sizes": []}
    lk = threading.Lock()

    def chat(msgs, model=None, **kw):
        if model == "main/x":
            raise ConnectionError("402 Insufficient Balance")
        with lk:
            st["cur"] += 1
            st["peak"] = max(st["peak"], st["cur"])
            st["sizes"].append(sum(len(m["content"]) for m in msgs))
        time.sleep(0.05)
        with lk:
            st["cur"] -= 1
        return json.dumps({"lines": [{"i": 1, "vi": "Câu", "conf": 0.9}]})
    monkeypatch.setattr(llm, "chat", chat)

    ts = [threading.Thread(target=stage_review.call_llm, args=("sys", "LÔ", {1}),
                           kwargs={"model": "main/x", "prefix": prefix}) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(st["sizes"]) == 8
    assert st["peak"] <= 2
    assert max(st["sizes"]) < 2000                 # không còn khối cả phim (~70k ký tự)
