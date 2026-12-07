"""2026-12-07: soát «chỉ trả câu sửa» qua Aurora bằng 1 file gộp INDEX/ZH/VI (engines/translate_simple/aurora_diff).
Aurora giả lập: kiểm upload ĐÚNG 1 lần, mọi khúc gọi cùng file_id + X-Aurora-Account-Id, khúc lỗi để lại cho review gốc."""
from __future__ import annotations

import json
import re

import pytest

from engines.translate_simple import aurora_diff as ad
from engines.translate_simple import diff_review as dr


class _Store:
    def __init__(self, rows):
        self.rows, self.traces, self.notes, self.saved = rows, [], [], 0

    def _trace(self, step, i, old, new, why):
        self.traces.append((step, i, old, new, why))

    def note(self, step, i, why):
        self.notes.append((step, why))

    def write(self):
        self.saved += 1


class _Llm:
    def __init__(self, replies):
        self.replies, self.uploads, self.chats = replies, [], []

    def aurora_upload_file(self, path):
        self.uploads.append((path.name, path.read_text(encoding="utf-8")))
        return {"id": "file_1", "account_id": "acc-A", "base": "http://127.0.0.1:3377/v1"}

    def chatgpt_chat_with_file(self, fid, prompt, **kw):
        a, b = map(int, re.search(r"INDEX (\d+)\.\.(\d+)", prompt).groups())
        self.chats.append((fid, kw.get("account_id"), kw.get("base"), a, b, prompt))
        r = self.replies.get((a, b))
        if isinstance(r, Exception):
            raise r
        return r if isinstance(r, str) else json.dumps({"changes": r or []}, ensure_ascii=False)


def _rows(n=7):
    rows = [{"i": 100 + k, "zh": f"句{k}", "vi": f"câu {k}"} for k in range(1, n + 1)]
    rows[2]["junk"] = 1                     # i=103: rác — không vào file
    rows[4]["manual"] = 1                   # i=105: câu tay — vào file làm ngữ cảnh, không soát
    rows[5]["rv"] = 1                       # i=106: đã soát
    return rows


@pytest.fixture(autouse=True)
def cfg(monkeypatch):
    vals = {"AURORA_DIFF_CHUNK": "20"}
    monkeypatch.setattr(ad.config, "get", lambda k, d=None: vals.get(k, d))
    return vals


def test_one_upload_chunks_share_file_and_account(cfg):
    cfg["AURORA_DIFF_CHUNK"] = "20"
    st = _Store(_rows(60))
    # file (bỏ junk) có 59 dòng; todo = mọi câu trừ manual / rv → chia khúc 20
    llm = _Llm({})
    res = ad.run(st, llm=llm, plan=lambda rows: f"PLAN {len(rows)}")
    assert len(llm.uploads) == 1 and llm.uploads[0][0] == "sub_zh_vi.txt"
    body = llm.uploads[0][1].splitlines()
    assert body[0] == "INDEX\tZH\tVI" and len(body) == 60 and "句3\t" not in llm.uploads[0][1]
    assert {(c[0], c[1], c[2]) for c in llm.chats} == {("file_1", "acc-A", "http://127.0.0.1:3377/v1")}
    assert len(llm.chats) == 3 and "PLAN 20" in llm.chats[0][5]
    assert res["n_todo"] == 57 and res["n_ok"] == 57 and res["n_left"] == 0


def test_only_changes_applied_with_escape_and_think(cfg):
    st = _Store(_rows())
    # file: 1:i101 2:i102 3:i104 4:i105(manual) 5:i106(rv) 6:i107 ; todo = 1,2,3,6
    raw = '<think>xem</think><escape>{"changes": [{"i": 2, "vi": "Đinh Nhất", "why": "họ 丁"},' \
          ' {"i": 4, "vi": "sửa câu tay"}, {"i": 6, "vi": "còn 修炼"}, {"i": 9, "vi": "x"}]}</escape>'
    llm = _Llm({(1, 6): raw})
    res = ad.run(st, llm=llm)
    by = {r["i"]: r for r in st.rows}
    assert by[102]["vi"] == "Đinh Nhất" and by[102]["s_act"] == "aurora_diff" and by[102]["rv"] == 1
    assert by[105]["vi"] == "câu 5" and by[107]["vi"] == "câu 7" and by[107]["rv"] == 1      # câu tay / chữ Hán: bỏ
    assert "rv" not in by[103] and res["n_changed"] == 1 and res["n_dropped"] == 3
    assert st.traces == [("aurora_diff", 102, "câu 2", "Đinh Nhất", "họ 丁")]


def test_failed_chunk_left_for_normal_review(cfg):
    cfg["AURORA_DIFF_CHUNK"] = "2"
    st = _Store(_rows())                    # todo 1,2,3,6 → khúc (1,2) và (3,6)
    llm = _Llm({(1, 2): [], (3, 6): RuntimeError("Aurora file unread")})
    res = ad.run(st, llm=llm)
    by = {r["i"]: r for r in st.rows}
    assert by[101]["rv"] == 1 and by[102]["rv"] == 1 and "rv" not in by[104] and "rv" not in by[107]
    assert res["n_ok"] == 2 and res["n_left"] == 2 and len(res["chunk_fail"]) == 1


def test_upload_or_all_chunks_fail_returns_none(cfg):
    st = _Store(_rows())

    class _Bad(_Llm):
        def aurora_upload_file(self, path):
            raise RuntimeError("401")
    assert ad.run(st, llm=_Bad({})) is None
    assert ad.run(st, llm=_Llm({(1, 6): "không phải json"})) is None


def test_stop_between_chunks(cfg):
    with pytest.raises(RuntimeError, match="stopped by user"):
        ad.run(_Store(_rows()), llm=_Llm({}), stop_check=lambda: True)


def test_disabled_by_default(cfg):
    assert ad.enabled() is False
    cfg["AURORA_DIFF"] = "1"
    assert ad.enabled() is True and ad.mode() == "replace"


def test_parse_changes_variants():
    assert dr.parse_changes('```json\n{"changes": []}\n```') == []
    assert dr.parse_changes('Đây: [{"i": 1, "vi": "a"}] xong') == [{"i": 1, "vi": "a"}]
    with pytest.raises(ValueError):
        dr.parse_changes("không có gì")
