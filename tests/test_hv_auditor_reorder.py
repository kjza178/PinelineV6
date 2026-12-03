"""2026-12-03: hv_auditor ghép chữ↔âm theo VỊ TRÍ làm hỏng thuật ngữ đảo trật tự tiếng Việt.
Job 82ee…: plan DS trả 镇鬼局 = «Cục Trấn Quỷ» (đúng), enforce_char_consistency «sửa» 鬼 → «Cục Quỷ Quỷ»."""
from __future__ import annotations

import pytest

import engines.hv_auditor as H

_REAL_LOAD = H.load_k_vietnamese          # trước khi fixture thay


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


def test_japanese_names_romaji_and_summary_sync():
    plan = {
        "summary": "Dương Viễn là bảo an; Bản Bản từ Nhật Bản tới; Lâm Phong không liên quan.",
        "characters": [
            {"zh": "姚远", "vi": "Diêu Viễn", "role": "Nhân vật chính"},
            {"zh": "坂本", "vi": "Bản Bản", "role": "Âm Dương Sư Nhật Bản", "aliases": ["坂本くん"], "hv_warn": True},
            {"zh": "林", "vi": "Lâm", "role": "bạn học"},                      # họ Trung, không dấu hiệu Nhật
            {"zh": "山口", "vi": "Sơn Khẩu", "role": "thợ mỏ"},               # không dấu hiệu Nhật → giữ
        ],
        "pronouns": [{"who": "Bản Bản", "to": "Diêu Viễn", "self": "tôi", "call": "cậu"}],
        "terms": [],
    }
    fx = H.fix_plan_names(plan)
    vi = {c["zh"]: c["vi"] for c in plan["characters"]}
    assert vi["坂本"] == "Sakamoto" and vi["山口"] == "Sơn Khẩu" and vi["林"] == "Lâm"
    assert plan["pronouns"][0]["who"] == "Sakamoto"
    assert "Diêu Viễn là bảo an" in plan["summary"]
    assert "Nhật Bản" in plan["summary"]                     # «Nhật» không phải họ → không đụng
    assert {f["action"] for f in fx} == {"jp_romaji", "summary_sync"}


# ── bất biến (2026-12-03 bổ sung): Unihan thiếu âm → ghép vị trí là ĐOÁN; consistency không được tạo âm lặp ──

def _positional(zh, vi):
    return list(zip(H.zh_chars(zh), H.vi_syllables(vi)))


def test_missing_reading_positional_guess_never_rewrites(monkeypatch):
    """Unihan thiếu 镇 + ghép theo vị trí (đoán) 镇↔Cục, 鬼↔Trấn, 局↔Quỷ → KHÔNG được ra «Cục Quỷ Quỷ»."""
    kv = {"鬼": ["quỷ"], "局": ["cục"], "印": ["ấn"], "兵": ["binh"]}      # không có 镇
    monkeypatch.setattr(H, "load_k_vietnamese", lambda: kv)
    monkeypatch.setattr(H, "align_pairs", _positional)                    # mô phỏng đường fallback vị trí
    plan = {"characters": [], "terms": [
        {"zh": "镇鬼局", "vi": "Cục Trấn Quỷ"},
        {"zh": "鬼印", "vi": "Quỷ Ấn"}, {"zh": "鬼兵", "vi": "Quỷ Binh"}, {"zh": "局", "vi": "Cục"}]}
    fixes = H.enforce_char_consistency(plan)
    t = plan["terms"][0]
    assert t["vi"] == "Cục Trấn Quỷ"
    assert t.get("hv_review") is True and not t.get("hv_suspect")
    assert not any(f["action"] == "consistency" for f in fixes)
    assert all("_hv_pairs" not in x for x in plan["terms"])


def test_known_readings_but_wrong_alignment_not_trusted(monkeypatch):
    """Có đủ âm nhưng cặp ghép sai (chữ khác không khớp âm của mình) → không sửa."""
    monkeypatch.setattr(H, "align_pairs", _positional)
    plan = {"characters": [], "terms": [
        {"zh": "镇鬼局", "vi": "Cục Trấn Quỷ"}, {"zh": "鬼印", "vi": "Quỷ Ấn"}, {"zh": "鬼兵", "vi": "Quỷ Binh"}]}
    H.enforce_char_consistency(plan)
    assert plan["terms"][0]["vi"] == "Cục Trấn Quỷ"


def test_consistency_never_creates_duplicate_syllable(monkeypatch):
    """Ghép tin được nhưng sửa ra âm lặp mà chữ Hán không lặp → từ chối (reject_dup)."""
    kv = {"鬼": ["quỷ"], "王": ["vương"]}                                # 印 thiếu âm → chỉ còn 鬼 bị «sửa»
    monkeypatch.setattr(H, "load_k_vietnamese", lambda: kv)
    # giả sử bước kiểm ghép lọt (trusted) — lưới cuối vẫn phải chặn «Quỷ Quỷ»
    monkeypatch.setattr(H, "_alignment_trusted", lambda *a: True)
    monkeypatch.setattr(H, "align_pairs", _positional)
    plan = {"characters": [], "terms": [
        {"zh": "印鬼", "vi": "Quỷ Ma"}, {"zh": "鬼印", "vi": "Quỷ Ấn"}, {"zh": "鬼王", "vi": "Quỷ Vương"}]}
    fixes = H.enforce_char_consistency(plan)
    assert plan["terms"][0]["vi"] != "Quỷ Quỷ"
    assert any(f["action"] == "reject_dup" for f in fixes)


def test_creates_dup_rules():
    assert H._creates_dup("镇鬼局", "Cục Trấn Quỷ", "Cục Quỷ Quỷ")
    assert not H._creates_dup("哈哈", "Ha Ha", "Ha Ha")                   # chữ Hán tự lặp → hợp lệ
    assert not H._creates_dup("逆天", "Nghị Thiên", "Nghịch Thiên")


def test_audit_entry_rejects_dup_fix(monkeypatch):
    """Sửa bẫy (逆: nghị→nghịch) trên cặp ghép sai mà ra âm lặp → bỏ sửa, gắn suspect."""
    monkeypatch.setattr(H, "align_pairs", lambda zh, vi: [("逆", "Nghị"), ("天", "Nghịch")])
    r = H.audit_entry("逆天", "Nghị Nghịch")
    assert r["fixed_vi"] is None and r["warn"] is True and not r["suspect"]
    assert any(i.get("rejected_dup") for i in r["issues"])


def test_meta_counts_only_real_rewrites(monkeypatch):
    kv = {"鬼": ["quỷ"], "局": ["cục"], "印": ["ấn"], "兵": ["binh"]}
    monkeypatch.setattr(H, "load_k_vietnamese", lambda: kv)
    monkeypatch.setattr(H, "align_pairs", _positional)
    plan = {"characters": [], "terms": [
        {"zh": "镇鬼局", "vi": "Cục Trấn Quỷ"}, {"zh": "鬼印", "vi": "Quỷ Ấn"}, {"zh": "鬼兵", "vi": "Quỷ Binh"}]}
    H.audit_and_fix_plan(plan, fix=True)
    m = plan["_meta"]["hv_auditor"]
    assert m["n_consistency"] == 0 and m["n_cons_blocked"] >= 1


# ── 2026-12-03: kVietnamese chủ yếu phồn thể + nhiều âm Nôm ──

def test_simplified_borrows_traditional_reading(monkeypatch, tmp_path):
    p = tmp_path / "s2t.json"
    p.write_text('{"镇": ["鎮"], "发": ["發", "髮"], "种": ["種"]}', encoding="utf-8")
    monkeypatch.setattr(H, "S2T_PATH", p)
    out = {"鎮": ["trấn"], "發": ["phát"], "髮": ["phát"], "种": ["chủng"], "種": ["chõng"]}
    n = H._fill_from_traditional(out)
    assert out["镇"] == ["trấn"] and out["发"] == ["phát"]
    assert out["种"] == ["chủng"]                                         # có sẵn → không đè
    assert n == 2


def test_consistency_never_forces_unihan_only_reading(monkeypatch):
    """种 Unihan chỉ có «chõng» (Nôm): glossary «Chủng»/«Giống» lệch nhau mà không mục nào dùng âm Unihan → không đè."""
    kv = {"种": ["chõng"], "鬼": ["quỷ"], "火": ["hỏa"]}
    monkeypatch.setattr(H, "load_k_vietnamese", lambda: kv)
    plan = {"characters": [], "terms": [{"zh": "鬼种", "vi": "Quỷ Chủng"}, {"zh": "火种", "vi": "Hỏa Giống"}]}
    fixes = H.enforce_char_consistency(plan)
    assert [t["vi"] for t in plan["terms"]] == ["Quỷ Chủng", "Hỏa Giống"]
    assert not any(f["action"] == "consistency" for f in fixes)


def test_repo_unihan_data_covers_simplified():
    """Dữ liệu thật trong repo (data/unihan): 镇 (giản) mượn âm 鎮 = trấn."""
    kv = _REAL_LOAD()                       # chỉ đọc data/unihan (lru_cache), không ghi
    assert "trấn" in kv.get("镇", [])
    assert len(kv) > 8000


def test_blocked_entry_kept_in_series_hygiene(monkeypatch):
    """Mục bị chặn sửa (hv_review) là bản plan gốc → bảng bộ GIỮ, không xoá như hv_suspect."""
    kv = {"鬼": ["quỷ"], "局": ["cục"], "印": ["ấn"], "兵": ["binh"]}
    monkeypatch.setattr(H, "load_k_vietnamese", lambda: kv)
    monkeypatch.setattr(H, "align_pairs", _positional)
    plan = {"characters": [], "terms": [
        {"zh": "镇鬼局", "vi": "Cục Trấn Quỷ"}, {"zh": "鬼印", "vi": "Quỷ Ấn"}, {"zh": "鬼兵", "vi": "Quỷ Binh"}]}
    H.audit_and_fix_plan(plan, fix=True)
    kept = H.filter_series_entries(plan["terms"], drop_suspect=True)
    assert "Cục Trấn Quỷ" in [t["vi"] for t in kept]
