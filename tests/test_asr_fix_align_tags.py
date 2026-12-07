"""hybrid_fa: hàng Para đã gắn nano_fallback phải vào danh sách forced-align (trước luôn 0 cửa sổ)."""
from engines.asr.asr_fix_align import step1_nano_fallback


def test_para_nano_fallback_rows_are_selected():
    aligned = [
        {"start": 0.0, "end": 1.0, "text": "你好", "align": "para"},
        {"start": 1.2, "end": 2.0, "text": "走吧", "align": "nano_fallback"},
        {"start": 2.5, "end": 3.0, "text": "来了", "align": "monotonic_fix"},
    ]
    nano = [{"start": 0, "end": 1, "text": "你好"}, {"start": 1.2, "end": 2, "text": "走吧"},
            {"start": 2.4, "end": 3.1, "text": "来了"}]
    rows, idx = step1_nano_fallback(aligned, nano)
    assert idx == [1, 2]
    assert rows[1]["start"] == 1.2 and rows[2]["start"] == 2.4
