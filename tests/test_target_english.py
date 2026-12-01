"""2026-11-30: ngôn ngữ đích tiếng Anh — dịch (prompt EN, bỏ luật riêng tiếng Việt), lồng tiếng OmniVoice English."""
from __future__ import annotations

import json

from core import lang
from engines.translate_simple import post, stage_review as sr, validate
from engines.translate_simple.plan_view import PlanView

PLAN = {"characters": [{"zh": "林凡", "vi": "Lin Fan"}, {"zh": "苏晴", "vi": "Su Qing"}],
        "pronouns": [{"who": "Lin Fan", "to": "Su Qing", "self": "anh", "call": "em"}], "terms": []}


def _job(tmp_path, target):
    wd = tmp_path / "j"
    wd.mkdir()
    (wd / "manifest.json").write_text(json.dumps({"stages": {}, "request": {"target": target}}), encoding="utf-8")
    return wd


def test_lang_codes():
    assert [lang.code(x) for x in ("Tiếng Việt", "vi", "English", "Tiếng Anh", "en", "", None, "xx")] == \
        ["vi", "vi", "en", "en", "en", "vi", "vi", "vi"]
    assert lang.name("en") == "English" and lang.tts_language("English") == "English"


def test_english_prompt_and_no_vietnamese_hints():
    rows = [{"i": 1, "zh": "林凡，你好", "vi": "", "start": 0, "end": 2}]
    s_en, u_en = sr.build_prompt(rows, [], [], PlanView(PLAN), lang="en")
    s_vi, _ = sr.build_prompt(rows, [], [], PlanView(PLAN))
    assert s_en.startswith("You are a dubbing script editor for Chinese → ENGLISH") and "XƯNG HÔ" not in s_en
    assert s_vi.startswith("Bạn là biên tập viên lồng tiếng phim Trung → Việt")
    assert "GỢI Ý THÀNH NGỮ" not in u_en
    s_rep, _ = sr.build_prompt(rows, [], [], PlanView(PLAN), repair_flags={1: []}, lang="en")
    assert "CHECKER" in s_rep


def test_validation_skips_vietnamese_pronoun_rule():
    r = {"i": 1, "zh": "林凡，你好", "vi": "Lin Fan, mày khỏe không", "rv": 1, "s_spk": "Lin Fan", "s_to": "Su Qing",
         "s_conf": 0.95}
    assert any(f["code"] == "pronoun" for f in validate.check_row(dict(r), PlanView(PLAN), 0.7))
    assert not any(f["code"] == "pronoun" for f in validate.check_row(dict(r), PlanView(PLAN), 0.7, "en"))


def test_post_keeps_english_number_format(tmp_path):
    from engines.translate_simple.script_store import ScriptStore
    st = ScriptStore(_job(tmp_path, "English"))
    assert st.lang == "en"
    st.rows = [{"i": 1, "zh": "一万", "vi": "It costs 10,000 gold."}]
    post.apply(st, {})
    assert st.rows[0]["vi"] == "It costs 10,000 gold."


def test_tts_english_forces_omnivoice_with_language(tmp_path, monkeypatch):
    from engines import clone_tts as ct
    wd = _job(tmp_path, "English")
    assert ct.engine_for(wd, "vieneu") == "omnivoice"
    (tmp_path / "x").mkdir()
    assert ct.engine_for(_job(tmp_path / "x", "Tiếng Việt"), "vieneu") == "vieneu"
    captured = {}

    class P:
        def __init__(self, cmd, **k):
            captured.update(json.loads(open(cmd[2], encoding="utf-8").read()))
            self.stdout, self.returncode = iter(["DONE\n"]), 0

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0
    monkeypatch.setattr(ct.subprocess, "Popen", P)
    monkeypatch.setattr(ct, "resolve_engine_python", lambda e: "python")
    monkeypatch.setattr(ct.Path, "exists", lambda self: True)
    try:
        ct._run_worker("omnivoice", tmp_path / "ref.wav", "", wd / "tts", 1.0, [[0, "Hello"]])
    except Exception:  # noqa: BLE001 — chỉ cần payload đã ghi
        pass
    assert captured["language"] == "English" and captured["model"] == "k2-fsa/OmniVoice"


def test_index_exposes_lang():
    from state.index import summarize
    assert summarize("j", {"stages": {}, "request": {"target": "English"}})["lang"] == "en"
    assert summarize("j", {"stages": {}, "request": {}})["lang"] == "vi"


def test_plan_schema_english_no_sino_vietnamese():
    import engines.translate as T
    en, vi = T._plan_json_schema("English"), T._plan_json_schema("Tiếng Việt")
    assert "ENGLISH term" in en and "NOT Sino-Vietnamese" in en and '"pronouns": []' in en
    assert "Hán Việt" in vi and "tôi/mày/tao/ta" in vi


def test_english_prompt_plan_drops_vietnamese_pronouns():
    from engines.translate_simple import pipeline
    plan = {"characters": [{"zh": "林凡", "vi": "Lin Fan"}], "pronouns": [{"who": "Lin Fan", "to": "*", "self": "ta"}],
            "pronoun_notes": "ta/ngươi", "style_lock": {"mode": "xianxia", "default_register": "ancient-ta-nguoi"},
            "scenes": [{"scene_id": 1, "pronouns_in_scene": "ta–ngươi"}]}
    p = pipeline._plan_for_lang(plan, "en")
    assert p["pronouns"] == [] and "pronoun_notes" not in p and "default_register" not in p["style_lock"]
    assert "pronouns_in_scene" not in p["scenes"][0] and plan["pronouns"]                  # bản gốc giữ nguyên
    assert pipeline._plan_for_lang(plan, "vi") is plan
    assert "XƯNG HÔ" not in PlanView(p).block_for([{"i": 1, "zh": "林凡"}], [])
