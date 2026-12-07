"""C4 (2026-11-29): ForcedAligner — dấu câu không làm con trỏ chữ trôi (mốc câu sau lệch)."""
from engines.asr.nano_fa_asr import _align_chars, _assign_times


def test_punctuation_does_not_shift_next_sentence():
    out = [{"text": "你好，世界！"}, {"text": "再见。"}]
    chars = _align_chars("".join(r["text"] for r in out))       # aligner chỉ trả mốc cho chữ
    assert chars == "你好世界再见"
    flat = [(ch, float(k), float(k) + 0.9) for k, ch in enumerate(chars)]
    _assign_times(out, [0, 1], flat)
    assert (out[0]["start"], out[0]["end"]) == (0.0, 3.9)
    assert out[1]["start"] == 4.0                                # trước: 6.0 (đếm 2 dấu câu) → cắt cụt / lệch
