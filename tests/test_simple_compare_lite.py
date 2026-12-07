"""2026-12-07 (quyết định chủ dự án): deepseek DỊCH → GPT/Antigravity SO LẠI → chỉ KIỂM NHẸ (câu trống / còn chữ Hán).
Có bản so lại thì KHÔNG chạy kiểm xưng hô / vá nhiều lượt / vá dự phòng / pair_fill. LLM giả."""
from __future__ import annotations

import engines.llm as llm
from engines.translate_simple import agy_bridge, aurora_diff, pair_fill, pipeline, repair, validate
from tests.test_translate_simple import GOOD, FakeLLM, _iso, _job, _read, fastclock  # noqa: F401


def _boom(*a, **k):
    raise AssertionError("không được gọi sau bản so lại")


def test_compare_then_lite_check_only(tmp_path, monkeypatch):
    wd = _job(tmp_path)
    fake = FakeLLM("good")
    monkeypatch.setattr(llm, "chat", fake)
    seen = {}

    def fake_compare(store, *, rereview, progress=None, stop_check=None, plan=None, llm=None):
        seen["vi_before"] = {r["i"]: r.get("vi") for r in store.rows}
        seen["rereview"] = rereview
        by = {r["i"]: r for r in store.rows}
        by[1]["vi"] = "Lâm Phàm, anh lại 来 rồi."           # bản so lại lỡ để chữ Hán
        by[3]["vi"] = ""                                    # và để trống 1 câu
        by[0]["vi"] = "Tô Tình, anh chờ em lâu lắm rồi."    # 1 câu sửa bình thường
        return {"n_todo": 5, "n_ok": 5, "n_left": 0, "n_changed": 3, "aurora_diff": True}

    monkeypatch.setattr(aurora_diff, "enabled", lambda: True)
    monkeypatch.setattr(aurora_diff, "run", fake_compare)
    monkeypatch.setattr(agy_bridge, "enabled", lambda: False)
    for mod, name in ((repair, "run"), (validate, "validate"), (pair_fill, "run")):
        monkeypatch.setattr(mod, name, _boom)

    res = pipeline.run(wd, "Tiếng Việt")
    rows = _read(wd)
    assert seen["rereview"] is True and all(seen["vi_before"][i] for i in range(5))   # so lại SAU khi deepseek dịch
    assert res["status"] == "done", res["gate"]
    assert rows[0]["vi"] == "Tô Tình, anh chờ em lâu lắm rồi."                        # câu so lại sửa: giữ
    assert rows[3]["vi"] == GOOD[3]                                                    # câu trống: dịch lại
    assert "来" not in rows[1]["vi"]           # còn chữ Hán: dịch lại (LLM giả giữ nháp) → còn thì gỡ, cờ mềm
    lite = res["review"]["lite_check"]
    assert lite["n_bad"] == 2 and lite["left"] == 0
    assert sorted(fake.calls[-1]["i"]) == [1, 3]                                       # lượt dịch lại chỉ 2 câu


def test_compare_off_keeps_full_postprocess(tmp_path, monkeypatch):
    wd = _job(tmp_path)
    monkeypatch.setattr(llm, "chat", FakeLLM("good"))
    monkeypatch.setattr(aurora_diff, "enabled", lambda: False)
    monkeypatch.setattr(agy_bridge, "enabled", lambda: False)
    called = []
    orig = validate.validate
    monkeypatch.setattr(validate, "validate", lambda *a, **k: called.append(1) or orig(*a, **k))
    res = pipeline.run(wd, "Tiếng Việt")
    assert res["status"] == "done" and called and "lite_check" not in res["review"]


def test_compare_failed_falls_back_to_full(tmp_path, monkeypatch):
    wd = _job(tmp_path)
    monkeypatch.setattr(llm, "chat", FakeLLM("good"))
    monkeypatch.setattr(aurora_diff, "enabled", lambda: True)
    monkeypatch.setattr(aurora_diff, "run", lambda store, **k: None)                  # Aurora lỗi
    monkeypatch.setattr(agy_bridge, "enabled", lambda: True)
    monkeypatch.setattr(agy_bridge, "run", lambda store, **k: None)                   # agy cũng lỗi
    called = []
    orig = validate.validate
    monkeypatch.setattr(validate, "validate", lambda *a, **k: called.append(1) or orig(*a, **k))
    res = pipeline.run(wd, "Tiếng Việt")
    assert res["status"] == "done" and called and "compare" not in res["review"]


def test_agy_gets_full_plan(tmp_path, monkeypatch):
    wd = _job(tmp_path)
    monkeypatch.setattr(llm, "chat", FakeLLM("good"))
    monkeypatch.setattr(aurora_diff, "enabled", lambda: False)
    monkeypatch.setattr(agy_bridge, "enabled", lambda: True)
    got = {}

    def fake_agy(store, *, rereview, progress=None, stop_check=None, plan_text=""):
        got["plan"] = plan_text
        return {"n_todo": 5, "n_ok": 5, "n_left": 0, "n_changed": 0, "agy_bridge": True}

    monkeypatch.setattr(agy_bridge, "run", fake_agy)
    res = pipeline.run(wd, "Tiếng Việt")
    assert res["status"] == "done" and "lite_check" in res["review"]
    assert "NHÂN VẬT" in got["plan"] and "XƯNG HÔ BẮT BUỘC" in got["plan"]
