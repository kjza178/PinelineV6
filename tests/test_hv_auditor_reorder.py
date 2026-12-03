"""2026-12-03: hv_auditor ghép chữ↔âm theo VỊ TRÍ làm hỏng thuật ngữ đảo trật tự tiếng Việt.
Job 82ee…: plan DS trả 镇鬼局 = «Cục Trấn Quỷ» (đúng), enforce_char_consistency «sửa» 鬼 → «Cục Quỷ Quỷ»."""
from __future__ import annotations

import pytest

import engines.hv_auditor as H


@pytest.fixture(autouse=True)
def _kv(monkeypatch):
    kv = {"鬼": ["quỷ"], "镇": ["trấn"], "局": ["cục"], "江": ["giang"], "省": ["tỉnh"], "逆": ["nghịch"],
          "天": ["thiên"], "印": ["ấn"], "兵": ["binh"], "而": ["nhi"], "行": ["hành", "hàng"]}
    monkeypatch.setattr(H, "load_k_vietnamese", lambda: kv)


def test_reordered_term_not_corrupted():
    plan = {"characters": [], "terms": [
        {"zh": "镇鬼局", "vi": "Cục Trấn Quỷ", "type": "org"},
        {"zh": "鬼印", "vi": "Quỷ Ấn"}, {"zh": "鬼兵", "vi": "Quỷ Binh"},
        {"zh": "江省", "vi": "Tỉnh Giang"}]}
    H.audit_and_fix_plan(plan, fix=True)
    vis = {t["zh"]: t["vi"] for t in plan["terms"]}
    assert vis["镇鬼局"] == "Cục Trấn Quỷ"
    assert vis["江省"] == "Tỉnh Giang"


def test_align_by_reading():
    assert H.align_pairs("镇鬼局", "Cục Trấn Quỷ") == [("镇", "Trấn"), ("鬼", "Quỷ"), ("局", "Cục")]
    assert H.align_pairs("逆天", "Nghị Thiên") == [("逆", "Nghị"), ("天", "Thiên")]   # vẫn bắt được bẫy
    assert H.audit_entry("逆天", "Nghị Thiên")["fixed_vi"] == "Nghịch Thiên"
    assert H.align_pairs("逆天而行", "Nghịch Thiên Nhi Hành") is not None
