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
