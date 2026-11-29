"""B9 (2026-11-29): model đánh số lệch ±1 bị bắt (BadOutput → thử lại lô)."""
import json

import pytest

from engines.translate_simple import stage_review as sr


def _out(ids):
    return json.dumps({"lines": [{"i": i, "vi": f"câu {i}", "conf": 0.9} for i in ids]})


def test_shift_plus_one_rejected():
    with pytest.raises(sr.BadOutput, match="lệch"):
        sr.parse_lines(_out(range(11, 21)), set(range(10, 20)))


def test_shift_minus_one_rejected():
    with pytest.raises(sr.BadOutput, match="lệch"):
        sr.parse_lines(_out(range(9, 19)), set(range(10, 20)))


def test_normal_and_partial_ok():
    assert len(sr.parse_lines(_out(range(10, 20)), set(range(10, 20)))) == 10
    assert len(sr.parse_lines(_out([10, 11, 12, 13, 21]), set(range(10, 20)))) == 4   # thiếu vài câu, 1 câu lạ
    assert len(sr.parse_lines(_out(list(range(9, 21))), set(range(10, 20)))) == 10     # trả thừa ngữ cảnh 2 đầu
