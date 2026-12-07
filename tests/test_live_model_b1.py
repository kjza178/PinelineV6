"""B1 (2026-11-29): đổi model «Soát & dịch» trong Cài đặt khi job đang chạy."""
from engines.translate_simple import cfg


def _set(monkeypatch, m):
    monkeypatch.setattr(cfg, "get", lambda k, d=None: m if k == "SIMPLE_MODEL" else d)


def test_change_before_first_batch_is_applied(monkeypatch):
    _set(monkeypatch, "A")
    cfg.live_begin()            # job bắt đầu với A
    _set(monkeypatch, "B")      # đổi trước lô đầu (đang dựng plan)
    assert cfg.live_model("A") == "B"


def test_pinned_fallback_never_switched(monkeypatch):
    _set(monkeypatch, "A")
    cfg.live_begin()
    assert cfg.live_model("A") == "A"
    _set(monkeypatch, "B")
    assert cfg.live_model("A") == "B"
    _set(monkeypatch, "A")      # đổi lại → bảng đổi có {B: A}
    assert cfg.live_model("B") == "A"           # B gọi như model chính cũ → đổi theo Cài đặt
    assert cfg.live_model("B", pinned=True) == "B"   # B gọi có chủ đích (vá bằng dự phòng) → giữ


def test_review_r5_second_job_in_same_process(monkeypatch):
    _set(monkeypatch, "A")
    cfg.live_begin()                 # job 1
    _set(monkeypatch, "B")
    cfg.live_begin()                 # job 2 khởi động với B (cùng tiến trình server)
    _set(monkeypatch, "C")           # đổi trong lúc job 2 dựng plan
    assert cfg.live_model("B") == "C"


def test_live_switch_to_local_still_uses_semaphore(monkeypatch):
    """Đổi live cloud → AI máy giữa job: pool đã dựng theo cloud (nhiều luồng) → vẫn phải qua _local_sem + cắt prompt."""
    import contextlib

    import engines.cloud_retry as cr
    import engines.llm as llm
    from engines.translate_simple import stage_review as sr

    used = {"sem": 0, "trim": 0, "model": None}

    @contextlib.contextmanager
    def _sem():
        used["sem"] += 1
        yield

    def _trim(msgs, prefix, label):
        used["trim"] += 1
        return msgs

    def _chat(msgs, model=None, **kw):
        used["model"] = model
        return "{}"

    monkeypatch.setattr(sr.cfg, "live_model", lambda m, pinned=False: "local-q")
    monkeypatch.setattr(sr, "_is_local", lambda m: str(m).startswith("local"))
    monkeypatch.setattr(sr, "_local_sem", _sem)
    monkeypatch.setattr(sr, "_local_msgs", _trim)
    monkeypatch.setattr(sr, "_is_dead", lambda m: False)
    monkeypatch.setattr(sr, "parse_lines", lambda out, want: {})
    monkeypatch.setattr(llm, "chat", _chat)
    monkeypatch.setattr(cr, "call_with_cloud_retry", lambda fn, **kw: fn())
    sr.call_llm("sys", "user", {1}, model="cloud-x")
    assert used == {"sem": 1, "trim": 1, "model": "local-q"}
