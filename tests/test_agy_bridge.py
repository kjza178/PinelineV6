"""2026-12-07: nhánh soát dự phòng Antigravity — bridge (tools/agy_bridge/server.py) chỉ trả CÂU CẦN SỬA, module
engines/translate_simple/agy_bridge.py thay đúng câu đó. agy giả lập (không gọi CLI thật). Mọi file trong tmp."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from engines.translate_simple import agy_bridge as ab

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("agy_bridge_server", ROOT / "tools" / "agy_bridge" / "server.py")
    srv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(srv)
    monkeypatch.setattr(srv, "JOBS_DIR", tmp_path / "jobs")
    srv.job_queue = __import__("asyncio").Queue()
    reply = {"changes": [], "raw": None, "seen": []}

    def fake_agy(job_id, job_dir, prompt, model, effort):
        reply["seen"].append(prompt)
        out = job_dir / "changes.json"
        out.write_text(reply["raw"] if reply["raw"] is not None else json.dumps(reply["changes"], ensure_ascii=False),
                       encoding="utf-8")
        return 0, "ok", ""

    monkeypatch.setattr(srv, "run_agy", fake_agy)
    with TestClient(srv.app) as c:
        yield srv, c, reply


class _Rq:
    """requests giả → TestClient của bridge (bỏ phần http://host)."""
    def __init__(self, c):
        self.c = c

    @staticmethod
    def _p(url):
        return "/" + url.split("/", 3)[3]

    def post(self, url, headers=None, files=None, data=None, timeout=None):
        return self.c.post(self._p(url), headers=headers, files=files, data=data)

    def get(self, url, headers=None, timeout=None):
        return self.c.get(self._p(url), headers=headers)

    def delete(self, url, headers=None, timeout=None):
        return self.c.delete(self._p(url), headers=headers)


class _Store:
    def __init__(self, rows):
        self.rows, self.traces, self.notes, self.saved = rows, [], [], 0

    def _trace(self, step, i, old, new, why):
        self.traces.append((step, i, old, new, why))

    def note(self, step, i, why):
        self.notes.append((step, why))

    def write(self):
        self.saved += 1


def _rows():
    return [{"i": 10, "start": 0.0, "end": 1.5, "zh": "你好", "vi": "Xin chào"},
            {"i": 11, "start": 1.5, "end": 3.0, "zh": "五十境", "vi": "Năm mươi cảnh", "rv": 1},
            {"i": 12, "start": 3.0, "end": 4.0, "zh": "丁总", "vi": "Dinh tổng"},
            {"i": 13, "start": 4.0, "end": 5.0, "zh": "啊", "vi": "", "junk": 1},
            {"i": 14, "start": 5.0, "end": 6.0, "zh": "我来", "vi": "Để tôi", "manual": 1}]


@pytest.fixture
def client(bridge, monkeypatch):
    srv, c, reply = bridge
    monkeypatch.setenv("AGY_BRIDGE_URL", "http://127.0.0.1:8787")
    monkeypatch.setattr(ab.time, "sleep", lambda s: None)
    import sys
    import types
    monkeypatch.setitem(sys.modules, "requests", types.SimpleNamespace(**{k: getattr(_Rq(c), k) for k in ("post", "get", "delete")}))
    return srv, c, reply


def test_only_changed_lines_are_replaced(client):
    _, _, reply = client
    st = _Store(_rows())
    reply["changes"] = [{"i": 2, "vi": "Đinh tổng", "why": "họ 丁 = Đinh"},      # vị trí 2 trong lô gửi = row i=12
                        {"i": 1, "vi": "Xin chào", "why": "y nguyên"}]           # không đổi → bỏ qua
    res = ab.run(st)                                                            # chỉ câu chưa rv, không junk/manual
    assert res["n_todo"] == 2 and res["n_ok"] == 2 and res["n_left"] == 0 and res["n_changed"] == 1
    rows = {r["i"]: r for r in st.rows}
    assert rows[12]["vi"] == "Đinh tổng" and rows[12]["s_act"] == "agy_bridge"
    assert rows[10]["vi"] == "Xin chào" and rows[10]["rv"] == 1 and rows[12]["rv"] == 1
    assert rows[11]["vi"] == "Năm mươi cảnh" and rows[14]["vi"] == "Để tôi" and "rv" not in rows[13]
    assert st.traces == [("agy_bridge", 12, "Dinh tổng", "Đinh tổng", "họ 丁 = Đinh")] and st.saved == 1


def test_rereview_sends_all_reviewed_and_prompt_is_changes_only(client):
    _, _, reply = client
    st = _Store(_rows())
    reply["changes"] = [{"i": 2, "vi": "Võ Sư", "why": "đồng âm ASR"}]
    res = ab.run(st, rereview=True)
    assert res["n_todo"] == 3 and {r["i"]: r for r in st.rows}[11]["vi"] == "Võ Sư"
    p = reply["seen"][0]
    assert "changes.json" in p and "DUY NHẤT các câu cần sửa" in p and "KHÔNG viết lại" in p


def test_bridge_drops_bad_items_but_keeps_good(client):
    _, _, reply = client
    st = _Store(_rows())
    reply["raw"] = '```json\n[{"i": 9, "vi": "x"}, {"i": 1, "vi": "còn 你"}, {"i": 2, "vi": ""}, {"i": 2, "vi": "Đinh tổng"}]\n```'
    res = ab.run(st)
    assert res["n_changed"] == 1 and {r["i"]: r for r in st.rows}[12]["vi"] == "Đinh tổng"


def test_broken_output_falls_back_to_normal_review(client):
    _, _, reply = client
    st = _Store(_rows())
    reply["raw"] = "không phải json"
    assert ab.run(st) is None                                    # pipeline chạy stage_review gốc
    assert all("rv" not in r for r in st.rows if r["i"] in (10, 12)) and st.saved == 0
    assert any("lỗi → review gốc" in w for _, w in st.notes)


def test_old_client_result_endpoint_applies_changes(client):
    _, c, reply = client
    reply["changes"] = [{"i": 2, "vi": "Đinh tổng"}]
    srt = ab.build_srt(_rows()[:3], "vi").encode()
    zh = ab.build_srt(_rows()[:3], "zh").encode()
    jid = c.post("/jobs", files={"zh_srt": ("a", zh), "vi_srt": ("b", srt)}).json()["job_id"]
    for _ in range(200):
        if c.get(f"/jobs/{jid}").json()["status"] == "done":
            break
        __import__("time").sleep(0.01)
    out = c.get(f"/jobs/{jid}/result").text
    assert ab._parse_srt_texts(out) == ["Xin chào", "Đinh tổng", "Dinh tổng"]
    assert "00:00:01,500 --> 00:00:03,000" in out


def test_disabled_without_url(monkeypatch):
    monkeypatch.delenv("AGY_BRIDGE_URL", raising=False)
    monkeypatch.setattr(ab.config, "get", lambda k, d=None: d)
    assert ab.enabled() is False and ab.run(_Store(_rows())) is None


def test_stop_cancels_bridge_job(client):
    srv, c, reply = client
    st = _Store(_rows())
    with pytest.raises(RuntimeError, match="stopped by user"):
        ab.run(st, stop_check=lambda: True)
    jobs = list((srv.JOBS_DIR).iterdir())
    assert len(jobs) == 1 and json.loads((jobs[0] / "meta.json").read_text(encoding="utf-8"))["status"] in ("cancelled", "done")


def test_plan_file_sent_saved_and_in_prompt(client):
    srv, _, reply = client
    st = _Store(_rows())
    plan = "NHÂN VẬT:\n  - 丁一 = Đinh Nhất\nXƯNG HÔ BẮT BUỘC (người nói → người nghe):\n  - Đinh Nhất → Lâm Phàm: tôi / cậu"
    assert ab.run(st, plan_text=plan)["n_todo"] == 2
    job = next(srv.JOBS_DIR.iterdir())
    assert (job / "plan.txt").read_text(encoding="utf-8") == plan
    p = reply["seen"][-1]
    assert "KẾ HOẠCH PHIM" in p and "plan.txt" in p and "XƯNG HÔ BẮT BUỘC" in p and "3 file" in p


def test_no_plan_prompt_unchanged(client):
    srv, _, reply = client
    ab.run(_Store(_rows()))
    job = next(srv.JOBS_DIR.iterdir())
    assert not (job / "plan.txt").exists()
    assert "KẾ HOẠCH PHIM" not in reply["seen"][-1] and "2 file" in reply["seen"][-1]
