"""2026-12-03: câu ASR lặp do vùng đệm / chồng lấn đoạn VAD (engines/asr/overlap_dedupe) + lưới ở bước dịch.
Ví dụ lấy từ job thật (sub.vi.srt user gửi: ~10 % câu lặp câu kề, nhiều câu 0.07 s)."""
from __future__ import annotations

import json

from engines.asr.overlap_dedupe import dedupe_rows, find_repeats, trim_lead


def _r(a, b, t):
    return {"start": a, "end": b, "text": t}


def test_fragment_before_full_and_tail_repeat_dropped():
    rows = [_r(341.04, 342.56, "更是被吓成这副样子。"), _r(342.56, 342.635, "这座小区里"),
            _r(342.635, 342.96, "副样子，"), _r(342.96, 347.28, "这座小区里可能住着一个强大的御鬼者，")]
    out, info = dedupe_rows(rows)
    assert [r["text"] for r in out] == ["更是被吓成这副样子。", "这座小区里可能住着一个强大的御鬼者，"]
    assert out[1]["start"] == 342.56          # câu đầy đủ nhận mốc đầu của mảnh bị bỏ
    assert info["n_drop"] == 2


def test_near_duplicate_and_overlap_trim():
    rows = [_r(140.38, 142.46, "竟然趁着我看黄欣赏艺术？"), _r(142.46, 142.94, "跟着我看黄，"),
            _r(142.94, 144.46, "欣赏艺术的功夫闯进我的小区。")]
    out, _ = dedupe_rows(rows)
    assert [r["text"] for r in out] == ["竟然趁着我看黄欣赏艺术的功夫闯进我的小区。"]
    assert out[0]["end"] == 144.46


def test_overlap_merges_cut_fragment_real_examples():
    rows = [_r(1.0, 1.6, "从今天。"), _r(1.6, 2.5, "从今天开始，"),
            _r(5.0, 6.2, "你说的能救我们的是这个。"), _r(6.2, 7.0, "救我们的是这个人类，")]
    out, _ = dedupe_rows(rows)
    assert [r["text"] for r in out] == ["从今天开始，", "你说的能救我们的是这个人类，"]


def test_exact_tiny_repeat_dropped_but_real_replies_kept():
    rows = [_r(10.0, 11.0, "一百万，哼。"), _r(11.0, 11.075, "一百万，哼。"),
            _r(20.0, 21.0, "你来了？"), _r(21.2, 21.9, "来了。"),
            _r(30.0, 30.8, "好的。"), _r(31.3, 32.1, "好的。"), _r(40.0, 41.0, "快走，快走！")]
    out, info = dedupe_rows(rows)
    assert [r["text"] for r in out] == ["一百万，哼。", "你来了？", "来了。", "好的。", "好的。", "快走，快走！"]
    assert info["n_drop"] == 1


def test_far_apart_lines_untouched():
    rows = [_r(0.0, 2.0, "这座小区里可能住着一个强大的御鬼者"), _r(30.0, 31.0, "这座小区里")]
    assert find_repeats(rows)["drop"] == set()


def test_trim_lead_keeps_punctuation_clean():
    assert trim_lead("欣赏艺术，的功夫闯进", 4) == "的功夫闯进"


def test_translate_marks_dup_rows_silent_and_hides_subs(tmp_path):
    from engines.translate_simple import pipeline as P
    from engines.translate_simple.script_store import ScriptStore
    wd = tmp_path
    segs = [{"i": 0, "start": 341.04, "end": 342.56, "text": "更是被吓成这副样子。"},
            {"i": 1, "start": 342.56, "end": 342.635, "text": "这座小区里"},
            {"i": 2, "start": 342.635, "end": 342.96, "text": "副样子，"},
            {"i": 3, "start": 342.96, "end": 347.28, "text": "这座小区里可能住着一个强大的御鬼者，"}]
    (wd / "asr.json").write_text(json.dumps(segs, ensure_ascii=False), encoding="utf-8")
    st = ScriptStore(wd)
    st.ensure_from_asr(segs)
    assert P._mark_dup(st) == 2
    by = {r["i"]: r for r in st.rows}
    assert by[1]["vi"] == P.JUNK_VI and by[1]["skip_tts"] and by[1]["dup"] and by[1]["rv"]
    assert by[2]["dup"] and not by[0].get("dup") and not by[3].get("dup")
    P._mark_junk(st)                           # bộ lọc rác không gỡ cờ của câu lặp
    assert by[1]["dup"] and by[1]["vi"] == P.JUNK_VI
    for r in (by[0], by[3]):
        r["vi"] = "x"
    P._write_outputs(wd, st.rows)
    srt = (wd / "sub.vi.srt").read_text(encoding="utf-8")
    assert P.JUNK_VI not in srt and srt.count("-->") == 2


def test_collapse_loops_only_real_loops():
    from engines.asr.overlap_dedupe import collapse_loops
    # thoại thật (đo job 82ee…: 2 lần, láy 1 chữ) → giữ nguyên
    for t in ("全是鬼印，全是鬼印。", "警告警告，", "哈哈哈哈。", "一根一根拆下来", "你你你你你。", "去吧，去吧，去吧。"):
        assert collapse_loops(t) == t
    # ASR lặp vòng ≥ 4 lần → 1 lần
    assert collapse_loops("全是鬼印，全是鬼印，全是鬼印，全是鬼印。") == "全是鬼印。"
    assert collapse_loops("好的好的好的好的") == "好的"
    out, info = dedupe_rows([_r(0, 3, "快走快走快走快走快走")])
    assert out[0]["text"] == "快走" and info["n_loop"] == 1


def test_dupword_flag_for_mistranslated_term():
    from engines.translate_simple.validate import dup_word
    assert dup_word("Người của Cục Quỷ Quỷ tới rồi", "镇鬼局的人来了") == "Quỷ Quỷ"
    assert dup_word("Từ từ thôi", "慢慢来") is None            # zh lặp → láy hợp lệ
    assert dup_word("Dần dần sẽ quen", "逐渐会习惯") is None    # láy tự nhiên
    assert dup_word("Trấn Quỷ Cục tới rồi", "镇鬼局来了") is None
