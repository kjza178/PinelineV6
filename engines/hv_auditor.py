"""
Hán-Việt auditor — chống glossary khóa sai âm (vd 逆→Nghị thay vì Nghịch).

1) Unihan kVietnamese: đối chiếu từng chữ Hán với âm VI trong tên/thuật ngữ kiểu HV.
2) Consistency: cùng một chữ Hán trong glossary phải cùng một âm VI.
3) Sửa tự động khi Unihan chỉ có 1 âm (hoặc âm ưu tiên rõ); gắn hv_suspect khi mơ hồ.

Bảng: data/unihan/kVietnamese.json (build từ Unicode Unihan.zip).
"""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
KV_PATH = ROOT / "data" / "unihan" / "kVietnamese.json"
# 2026-12-03: kVietnamese gần như chỉ có chữ PHỒN thể (镇 thiếu, 鎮 = trấn) mà ASR/plan trả GIẢN thể → chữ giản thể thiếu âm
# mượn âm của chữ phồn thể tương ứng. Bảng giản→phồn: OpenCC STCharacters (Apache-2.0), xem data/unihan/README.md.
S2T_PATH = ROOT / "data" / "unihan" / "simp2trad.json"

_HAN_RE = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]")
_PAREN_RE = re.compile(r"[（(].*?[）)]")
# Tách âm tiết VI: chữ cái có dấu, giữ Đ/đ
_SYL_RE = re.compile(r"[A-Za-zÀ-ỹĐđ]+", re.UNICODE)

# Unihan kVietnamese thiếu / thiếu đa âm HV cổ-kim — bổ sung tay (không thay whitelist tên).
_EXTRA_READINGS: dict[str, list[str]] = {
    "行": ["hành", "hàng"],          # 逆天而行 = hành; ngân hàng = hàng
    "而": ["nhi"],
    "长": ["trường", "trưởng"],
    "長": ["trường", "trưởng"],
    "风": ["phong"],
    "应": ["ứng"],
    "议": ["nghị"],
    "干": ["can", "càn"],
    "乾": ["càn", "kiền"],
    "乐": ["lạc", "nhạc"],
    "樂": ["lạc", "nhạc"],
    "重": ["trọng", "trùng"],
    "传": ["truyền", "truyện"],
    "傳": ["truyền", "truyện"],
    "省": ["tỉnh", "tỉnh"],
    "中": ["trung"],
    "为": ["vi", "vị"],
    "為": ["vi", "vị"],
    "了": ["liễu", "liệu"],
}

# Giản→Phồn hay gặp khi Unihan chỉ có bản phồn
_SIMP_TO_TRAD: dict[str, str] = {
    "风": "風", "长": "長", "应": "應", "议": "議", "乐": "樂",
    "传": "傳", "为": "為", "国": "國", "门": "門", "阳": "陽",
    "阴": "陰", "龙": "龍", "马": "馬", "鸟": "鳥", "兽": "獸",
    "业": "業", "万": "萬", "与": "與", "义": "義", "干": "幹",
}

# CHỈ auto-fix các trap nhầm chữ (âm của chữ KHÁC). Unihan kVietnamese
# thiếu/sai nhiều âm tên riêng (沈≠đắm, 帝≠đấy, 司徒≠Ti…) → không đè mù.
# fold(wrong) → reading đúng (Unihan hoặc EXTRA đơn nghĩa).
_CONFUSION_TRAPS: dict[str, dict[str, str]] = {
    # 逆 nghịch ← hay đọc nhầm như 议/議 nghị
    "逆": {"nghi": "nghịch"},
}


def _fold(s: str) -> str:
    """Bỏ dấu để so âm (Nghịch≈nghich). đ→d; y/i cuối coi tương đương nhẹ."""
    s = (s or "").strip().lower().replace("đ", "d").replace("Đ", "d")
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    # Kỳ ≈ Kì (chính tả)
    if s.endswith("y") and len(s) > 1:
        s = s[:-1] + "i"
    return s


def _title_vi(syl: str) -> str:
    if not syl:
        return syl
    # Giữ nguyên nếu đã Title; capitalize kiểu Việt (đầu từ)
    return syl[:1].upper() + syl[1:].lower() if len(syl) > 1 else syl.upper()


@lru_cache(maxsize=1)
def load_k_vietnamese() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    if KV_PATH.is_file():
        try:
            raw = json.loads(KV_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            raw = {}
        if isinstance(raw, dict):
            for ch, vals in raw.items():
                if not ch:
                    continue
                if isinstance(vals, str):
                    vals = vals.split()
                if isinstance(vals, list):
                    readings = [str(v).strip() for v in vals if str(v).strip()]
                    if readings:
                        out[str(ch)[0]] = readings
    # Merge EXTRA + giản thể fallback (không xoá Unihan; union)
    for ch, extra in _EXTRA_READINGS.items():
        cur = list(out.get(ch) or [])
        for r in extra:
            if _fold(r) not in {_fold(x) for x in cur}:
                cur.append(r)
        if cur:
            out[ch] = cur
    for simp, trad in _SIMP_TO_TRAD.items():
        if simp in out and trad not in out:
            out[trad] = list(out[simp])
        elif trad in out and simp not in out:
            out[simp] = list(out[trad])
        elif simp in out and trad in out:
            merged = list(out[trad])
            for r in out[simp]:
                if _fold(r) not in {_fold(x) for x in merged}:
                    merged.append(r)
            out[trad] = out[simp] = merged
    _fill_from_traditional(out)
    return out


def _fill_from_traditional(out: dict[str, list[str]]) -> int:
    """Chữ giản thể chưa có âm → hợp (union) âm các chữ phồn thể tương ứng. Chỉ LẤP chỗ trống, không đè âm sẵn có."""
    if not S2T_PATH.is_file():
        return 0
    try:
        s2t = json.loads(S2T_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print(f"[hv-auditor] WARN đọc {S2T_PATH.name} lỗi: {e!r} — bỏ lấp âm giản thể")
        return 0
    n = 0
    for simp, trads in (s2t.items() if isinstance(s2t, dict) else []):
        if not simp or simp in out or not isinstance(trads, list):
            continue
        merged: list[str] = []
        for t in trads:
            for r in out.get(t) or []:
                if _fold(r) not in {_fold(x) for x in merged}:
                    merged.append(r)
        if merged:
            out[simp] = merged
            n += 1
    return n


def zh_chars(zh: str) -> list[str]:
    """Chữ Hán chính (bỏ ngoặc chú thích / punctuation)."""
    main = _PAREN_RE.split(zh or "", 1)[0]
    return _HAN_RE.findall(main)


def vi_syllables(vi: str) -> list[str]:
    """Tách âm tiết từ tên HV (bỏ dấu câu / · / /)."""
    # Chỉ phần trước chú thích kiểu « / Điện chủ…»
    head = (vi or "").split("/")[0].split("·")[0]
    head = head.split("(")[0].split("（")[0]
    return _SYL_RE.findall(head)


def looks_like_han_viet(zh: str, vi: str) -> bool:
    """Đủ điều kiện audit: số âm == số chữ Hán (khớp 1-1), VI dạng Title HV."""
    chars = zh_chars(zh)
    syls = vi_syllables(vi)
    if len(chars) < 2 or len(syls) < 2:
        return False
    # Bắt buộc khớp độ dài — lệch thứ tự/đệm dễ sửa bậy (圣女 Dao Trì…)
    if len(chars) != len(syls):
        return False
    if len(vi or "") > 64:
        return False
    titled = sum(1 for s in syls if s[:1].isupper())
    return titled >= max(2, len(syls) - 1)


def preferred_reading(ch: str) -> str | None:
    """Âm Unihan ưu tiên (đầu danh sách)."""
    readings = load_k_vietnamese().get(ch) or []
    return readings[0] if readings else None


def readings_fold(ch: str) -> set[str]:
    return {_fold(r) for r in (load_k_vietnamese().get(ch) or [])}


def align_pairs(zh: str, vi: str) -> list[tuple[str, str]] | None:
    """Ghép chữ↔âm khi độ dài khớp hoặc dư 1 âm (âm đệm nhi/chi…).

    2026-12-03: ghép THEO ÂM ĐỌC trước, không chỉ theo vị trí. Tiếng Việt hay ĐẢO trật tự (镇鬼局 = «Cục Trấn Quỷ»,
    江省 = «Tỉnh Giang»): ghép vị trí ra 镇↔Cục, 鬼↔Trấn → enforce_char_consistency «sửa» 鬼 về Quỷ → «Cục Quỷ Quỷ»
    (job 82ee…: plan đúng, auditor làm hỏng, rồi cả phim dịch theo thuật ngữ hỏng).
      - mọi chữ biết âm đều khớp đúng chỗ → ghép theo vị trí như cũ (giữ khả năng bắt bẫy kiểu 逆→Nghị);
      - khớp đủ mọi chữ nhưng đảo chỗ → ghép theo âm (đúng cặp);
      - đảo chỗ mà còn chữ chưa rõ âm → None (không đoán, không sửa)."""
    chars = zh_chars(zh)
    syls = vi_syllables(vi)
    if not chars or not syls or len(syls) not in (len(chars), len(chars) + 1):
        return None
    used: set[int] = set()
    match: dict[int, int] = {}
    for i, ch in enumerate(chars):
        rf = readings_fold(ch)
        if not rf:
            continue
        cands = [j for j in range(len(syls)) if j not in used and _fold(syls[j]) in rf]
        if cands:
            j = min(cands, key=lambda j: abs(j - i))
            match[i] = j
            used.add(j)
    if len(match) == len(chars):
        return [(ch, syls[match[i]]) for i, ch in enumerate(chars)]
    # còn chữ chưa khớp âm: chỉ ghép theo vị trí khi mọi chữ ĐÃ khớp nằm đúng chỗ (bỏ tối đa 1 âm đệm)
    for drop in ([None] if len(syls) == len(chars) else range(len(syls))):
        idx = [j for j in range(len(syls)) if j != drop]
        if all(idx[i] == j for i, j in match.items()):
            return [(ch, syls[idx[i]]) for i, ch in enumerate(chars)]
    return None


def audit_entry(zh: str, vi: str) -> dict[str, Any]:
    """
    Trả {ok, fixed_vi?, issues:[{ch, got, expect}], suspect:bool}.
    """
    result: dict[str, Any] = {
        "ok": True,
        "fixed_vi": None,
        "issues": [],
        "suspect": False,
        "warn": False,
        "skipped": False,
    }
    if not looks_like_han_viet(zh, vi):
        result["skipped"] = True
        return result
    pairs = align_pairs(zh, vi)
    if not pairs:
        result["skipped"] = True
        return result

    kv = load_k_vietnamese()
    if not kv:
        result["skipped"] = True
        result["suspect"] = True
        result["issues"].append({"error": "missing kVietnamese.json"})
        return result

    syls = [s for _, s in pairs]
    chars = [c for c, _ in pairs]
    changed = False
    new_syls = list(syls)

    for i, (ch, syl) in enumerate(pairs):
        expect = kv.get(ch) or []
        if not expect:
            continue
        got_f = _fold(syl)
        exp_f = {_fold(e) for e in expect}
        if got_f in exp_f:
            continue
        # Trap nhầm chữ? (逆→nghị) — đây mới được auto-fix
        trap = (_CONFUSION_TRAPS.get(ch) or {}).get(got_f)
        if trap:
            issue = {"ch": ch, "got": syl, "expect": [trap], "trap": True}
            result["issues"].append(issue)
            result["ok"] = False
            new_syls[i] = _title_vi(trap) if syl[:1].isupper() else trap
            changed = True
            continue
        # Unihan lệch nhưng KHÔNG chắc (tên riêng / đa âm) → cảnh báo, không đè
        if expect:
            result["issues"].append({
                "ch": ch, "got": syl, "expect": expect, "warn_only": True,
            })
            result["warn"] = True

    if changed:
        # Rebuild VI: thay khối âm tiết đầu; giữ suffix chú thích
        raw = vi or ""
        # Tìm các syllable gốc theo thứ tự và thay
        rebuilt = raw
        # Thay theo từ trái sang phải từng âm cũ → mới
        pos = 0
        parts: list[str] = []
        last = 0
        for old, new in zip(syls, new_syls):
            m = _SYL_RE.search(rebuilt, pos)
            if not m:
                break
            parts.append(rebuilt[last : m.start()])
            parts.append(new if _fold(m.group(0)) == _fold(old) else m.group(0))
            if _fold(m.group(0)) == _fold(old):
                parts[-1] = new
            last = m.end()
            pos = m.end()
        parts.append(rebuilt[last:])
        result["fixed_vi"] = "".join(parts)
        if _creates_dup(zh, vi, result["fixed_vi"]):          # bất biến: không tạo âm lặp
            result["fixed_vi"] = None                        # giữ bản gốc, chỉ cảnh báo (không «suspect» → bảng bộ không xoá)
            result["warn"] = True
            result["issues"].append({"rejected_dup": True})
            return result
        # Nếu vẫn lệch sau sửa đơn âm → ok hơn
        if not result["suspect"]:
            result["ok"] = True

    return result


def _iter_named_entries(plan: dict) -> list[tuple[str, dict]]:
    out = []
    for key in ("characters", "terms"):
        for item in plan.get(key) or []:
            if isinstance(item, dict) and (item.get("zh") or "").strip() and (item.get("vi") or "").strip():
                out.append((key, item))
    return out


def _replace_syllable_at(vi: str, idx: int, new_syl: str) -> str:
    """Thay âm tiết thứ idx (0-based) trong chuỗi VI, giữ khoảng trắng/dấu."""
    parts: list[str] = []
    last = 0
    si = 0
    for m in _SYL_RE.finditer(vi or ""):
        parts.append(vi[last:m.start()])
        if si == idx:
            old = m.group(0)
            parts.append(new_syl if old[:1].isupper() else new_syl.lower())
        else:
            parts.append(m.group(0))
        last = m.end()
        si += 1
    parts.append((vi or "")[last:])
    return "".join(parts)


# Cờ «máy KHÔNG dám sửa, người/AI xem lại». Khác hv_suspect: series_glossary XOÁ mục hv_suspect — mục bị chặn sửa vẫn là
# bản plan gốc (thường đúng, vd «Cục Trấn Quỷ») nên phải GIỮ.
_REVIEW_FLAG = "hv_review"


def _creates_dup(zh: str, before_vi: str, after_vi: str) -> bool:
    """Bất biến: sửa âm KHÔNG được tạo âm tiết lặp mà chữ Hán không lặp («Cục Quỷ Quỷ» cho 镇鬼局)."""
    chs = zh_chars(zh)
    if len(set(chs)) < len(chs):            # zh tự lặp (哈哈, 一一) → âm lặp là hợp lệ
        return False
    def _dups(v: str) -> int:
        f = [_fold(x) for x in vi_syllables(v)]
        return len(f) - len(set(f))
    return _dups(after_vi) > _dups(before_vi)


def _alignment_trusted(zh: str, vi: str, pairs: list[tuple[str, str]], ch: str) -> bool:
    """Chỉ cho «sửa cho nhất quán» chữ ch khi việc ghép chữ↔âm của mục này ĐÁNG TIN:
    - mọi chữ KHÁC có âm Unihan đều khớp âm của mình (ghép đã kiểm, không phải đoán vị trí);
    - âm đang gán cho ch không phải âm đọc của một chữ khác trong cùng mục (âm đó thuộc chữ khác, ghép lệch);
    - có ít nhất 1 chữ khác làm mốc, trừ mục 1 chữ.
    Unihan thiếu âm (vd 镇) → ghép vị trí là ĐOÁN → không sửa, chỉ gắn hv_review."""
    if len(pairs) == 1:
        return True
    anchors = 0
    syl_of_ch = None
    for c, syl in pairs:
        if c == ch and syl_of_ch is None:
            syl_of_ch = syl
            continue
        rf = readings_fold(c)
        if not rf:
            return False                     # có chữ chưa rõ âm → vị trí chưa kiểm được
        if _fold(syl) not in rf:
            return False
        anchors += 1
    if syl_of_ch is not None:
        for c in set(zh_chars(zh)) - {ch}:
            if _fold(syl_of_ch) in readings_fold(c):
                return False
    return anchors >= 1


def enforce_char_consistency(plan: dict) -> list[dict]:
    """
    Cùng chữ Hán → cùng âm VI (ưu tiên Unihan; nếu đã có âm đúng Unihan trong glossary thì dùng nó).
    """
    kv = load_k_vietnamese()
    # char -> list of (item, syl_index_in_vi, syllable)
    usage: dict[str, list[tuple[dict, int, str]]] = {}
    for _key, item in _iter_named_entries(plan):
        zh, vi = item.get("zh") or "", item.get("vi") or ""
        if not looks_like_han_viet(zh, vi):
            continue
        pairs = align_pairs(zh, vi)
        if not pairs:
            continue
        full_syls = vi_syllables(vi)
        used_idx: set[int] = set()
        for ch, syl in pairs:
            idx = next(
                (
                    i
                    for i, s in enumerate(full_syls)
                    if i not in used_idx and _fold(s) == _fold(syl)
                ),
                None,
            )
            if idx is None:
                continue
            used_idx.add(idx)
            usage.setdefault(ch, []).append((item, idx, syl))
        item["_hv_pairs"] = pairs

    fixes: list[dict] = []
    for ch, rows in usage.items():
        folds = {_fold(s) for _, _, s in rows}
        if len(folds) <= 1:
            continue
        expect = kv.get(ch) or []
        exp_f = {_fold(e) for e in expect}
        # Đa âm hợp lệ (hành/hàng) cùng xuất hiện → KHÔNG ép một phía
        if exp_f and folds <= exp_f:
            continue
        invalid = [row for row in rows if _fold(row[2]) not in exp_f] if exp_f else list(rows)
        if not invalid:
            continue
        # 2026-12-03: chỉ chuẩn hoá về âm Unihan khi âm đó ĐÃ có trong glossary (mục khác dùng đúng). kVietnamese nhiều chữ chỉ
        # có âm Nôm/1 âm (子=tí, 種=chõng, 坂=phẳng) — lấy thẳng âm Unihan sẽ đè «Tử»/«Chủng» đúng thành sai → chỉ gắn hv_review.
        canon = None
        for _, _, s in rows:
            if _fold(s) in exp_f:
                canon = s
                break
        if not canon:
            for item, _, _syl in invalid:
                item[_REVIEW_FLAG if exp_f else "hv_suspect"] = True
            fixes.append({"ch": ch, "action": "review_no_canon" if exp_f else "suspect", "variants": sorted(folds)})
            continue
        for item, idx, syl in invalid:
            if _fold(syl) == _fold(canon):
                continue
            vi = item.get("vi") or ""
            zh_i = item.get("zh") or ""
            # 2026-12-03 bất biến: chỉ sửa khi ghép đáng tin + không tạo âm lặp (job 82ee: «Cục Trấn Quỷ» → «Cục Quỷ Quỷ»)
            if not _alignment_trusted(zh_i, vi, item.get("_hv_pairs") or [], ch):
                item[_REVIEW_FLAG] = True
                fixes.append({"zh": zh_i, "ch": ch, "before": vi, "action": "suspect_untrusted_align"})
                continue
            new_vi = _replace_syllable_at(vi, idx, _title_vi(canon))
            if new_vi == vi:
                continue
            if _creates_dup(zh_i, vi, new_vi):
                item[_REVIEW_FLAG] = True
                fixes.append({"zh": zh_i, "ch": ch, "before": vi, "rejected": new_vi, "action": "reject_dup"})
                continue
            fixes.append({
                "zh": item.get("zh"),
                "ch": ch,
                "before": vi,
                "after": new_vi,
                "action": "consistency",
            })
            item["vi"] = new_vi
            item.pop("hv_suspect", None)
    for _key, item in _iter_named_entries(plan):
        item.pop("_hv_pairs", None)
    return fixes


# ───────── 2026-12-03: tên người Nhật + tên trong «summary» (job 82ee…: 坂本 «Bản Bản», summary «Dương Viễn») ─────────
# Họ Nhật hay gặp (chữ giản thể như ASR/plan trả) → romaji. Chỉ áp khi nhân vật CÓ dấu hiệu Nhật (role / alias kana):
# 林, 森… cũng là họ Trung → không đổi nếu không có dấu hiệu.
_JP_SURNAMES: dict[str, str] = {
    "坂本": "Sakamoto", "山口": "Yamaguchi", "村上": "Murakami", "田中": "Tanaka", "山本": "Yamamoto",
    "中村": "Nakamura", "小林": "Kobayashi", "佐藤": "Sato", "铃木": "Suzuki", "高桥": "Takahashi",
    "渡边": "Watanabe", "伊藤": "Ito", "加藤": "Kato", "吉田": "Yoshida", "松本": "Matsumoto", "井上": "Inoue",
    "木村": "Kimura", "清水": "Shimizu", "山田": "Yamada", "佐佐木": "Sasaki", "池田": "Ikeda", "桥本": "Hashimoto",
    "石川": "Ishikawa", "藤原": "Fujiwara", "宫本": "Miyamoto", "野村": "Nomura", "坂田": "Sakata", "千叶": "Chiba",
    "黑田": "Kuroda", "冈田": "Okada", "前田": "Maeda", "藤田": "Fujita", "后藤": "Goto", "近藤": "Kondo",
    "长谷川": "Hasegawa", "织田": "Oda", "丰臣": "Toyotomi", "德川": "Tokugawa", "宇智波": "Uchiha",
    "安倍": "Abe", "芦屋": "Ashiya", "土御门": "Tsuchimikado", "服部": "Hattori", "柳生": "Yagyu",
}
_JP_HINT_RE = re.compile(r"Nhật|Anh Hoa|Âm Dương Sư|Onmyo|日本|樱花|阴阳师|[\u3040-\u30ff]", re.I)
_JP_HONORIFIC_RE = re.compile(r"(くん|さん|さま|様|君|大人|先生)$")
# Họ Việt / Hán-Việt hay gặp — chỉ đồng bộ tên trong summary khi âm khác nhau là một HỌ (tránh «Nhật Bản»→«Bản Bản»)
_VI_SURNAMES = set("""nguyễn trần lê phạm hoàng huỳnh phan vũ võ đặng bùi đỗ hồ ngô dương lý triệu tống tần lâm diêu vương
trương lưu tôn hàn đường chu tạ hứa thẩm tiêu mạnh mã cao quách hà lục đinh kim bạch tô từ văn phương đoàn thái
mộ dung tư đồ âu thượng quan lăng diệp hạ tiết khương mạc lạc cố sở yến giang nhạc""".split())


def fix_foreign_names(plan: dict) -> list[dict]:
    """Nhân vật Nhật (role/alias có dấu hiệu) mà zh là họ Nhật quen → vi = romaji (giữ bản HV ở vi_hv)."""
    fixes: list[dict] = []
    for c in plan.get("characters") or []:
        if not isinstance(c, dict):
            continue
        zh = _JP_HONORIFIC_RE.sub("", str(c.get("zh") or "").strip())
        romaji = _JP_SURNAMES.get(zh)
        if not romaji:
            continue
        hint = " ".join([str(c.get("role") or "")] + [str(a) for a in (c.get("aliases") or [])])
        if not _JP_HINT_RE.search(hint):
            continue
        old = str(c.get("vi") or "")
        if _fold(old) == _fold(romaji):
            continue
        c["vi_hv"] = old
        c["vi"] = romaji
        c.pop("hv_warn", None)
        fixes.append({"zh": c.get("zh"), "before": old, "after": romaji, "action": "jp_romaji"})
    return fixes


def _rename_in_plan(plan: dict, old: str, new: str) -> None:
    """Đổi tên VI ở các chỗ plan tham chiếu tên nhân vật (cặp xưng hô)."""
    for pr in plan.get("pronouns") or []:
        if isinstance(pr, dict):
            for k in ("who", "to"):
                if pr.get(k) == old:
                    pr[k] = new


def sync_summary_names(plan: dict) -> list[dict]:
    """summary nhắc nhân vật bằng tên lệch bảng NHÂN VẬT (vd «Dương Viễn» trong khi 姚远 = «Diêu Viễn») → sửa theo bảng.
    Chỉ đổi khi: cụm tên Title-case cùng số âm tiết với ĐÚNG MỘT nhân vật, khác đúng 1 âm tiết và âm khác đó là HỌ."""
    summ = str(plan.get("summary") or "")
    chars = [c for c in (plan.get("characters") or []) if isinstance(c, dict) and c.get("vi")]
    if not summ or not chars:
        return []
    known = {_fold(str(c["vi"])) for c in chars}
    for t in plan.get("terms") or []:
        if isinstance(t, dict) and t.get("vi"):
            known.add(_fold(str(t["vi"]).split("(")[0].strip()))
    fixes: list[dict] = []
    name_re = re.compile(r"(?<![\wÀ-ỹ])((?:[A-ZÀ-ỸĐ][a-zà-ỹđ]+)(?:\s+[A-ZÀ-ỸĐ][a-zà-ỹđ]+){1,2})(?![\wÀ-ỹ])")
    for m in set(name_re.findall(summ)):
        if _fold(m) in known:
            continue
        syl = m.split()
        cands = []
        for c in chars:
            cs = str(c["vi"]).split()
            if len(cs) != len(syl):
                continue
            diff = [k for k in range(len(cs)) if _fold(cs[k]) != _fold(syl[k])]
            if len(diff) == 1 and syl[diff[0]].lower() in _VI_SURNAMES and cs[diff[0]].lower() in _VI_SURNAMES:
                cands.append(c)
        if len(cands) == 1:
            new = str(cands[0]["vi"])
            summ = re.sub(r"(?<![\wÀ-ỹ])" + re.escape(m) + r"(?![\wÀ-ỹ])", new, summ)
            fixes.append({"summary_name": m, "after": new, "action": "summary_sync"})
    if fixes:
        plan["summary"] = summ
    return fixes


def fix_plan_names(plan: dict | None) -> list[dict]:
    """Chạy cuối audit_and_fix_plan: tên Nhật → romaji, rồi đồng bộ tên trong summary theo bảng NHÂN VẬT."""
    if not isinstance(plan, dict):
        return []
    fixes: list[dict] = []
    for f in fix_foreign_names(plan):
        _rename_in_plan(plan, f["before"], f["after"])
        fixes.append(f)
    fixes += sync_summary_names(plan)
    if fixes:
        print(f"[hv-auditor] tên: " + "; ".join(f"{f.get('zh') or f.get('summary_name')} → {f['after']}"
                                               for f in fixes), flush=True)
    return fixes


def audit_and_fix_plan(plan: dict | None, *, fix: bool = True) -> dict:
    """
    Chạy auditor trên characters+terms.
    Trả summary; sửa in-place nếu fix=True.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "error": "no plan"}
    name_fixes = fix_plan_names(plan) if fix else []
    if name_fixes:
        meta = plan.get("_meta") if isinstance(plan.get("_meta"), dict) else {}
        plan["_meta"] = {**meta, "name_fixes": name_fixes}
    if not load_k_vietnamese():
        return {"ok": False, "error": f"thiếu {KV_PATH}", "n_checked": 0}

    n_checked = n_fixed = n_suspect = n_ok = 0
    issues: list[dict] = []

    for key, item in _iter_named_entries(plan):
        zh, vi = item.get("zh") or "", item.get("vi") or ""
        if item.get("hv_skip") or item.get("type") in ("style",):
            continue
        # lock seed đã chốt tay: vẫn audit nhưng cho phép
        res = audit_entry(zh, vi)
        if res.get("skipped"):
            continue
        n_checked += 1
        if res.get("ok") and not res.get("issues"):
            n_ok += 1
            item.pop("hv_suspect", None)
            item.pop("hv_warn", None)
            continue
        if res.get("issues"):
            issues.append({
                "bucket": key,
                "zh": zh,
                "vi": vi,
                "issues": res["issues"],
            })
        if fix and res.get("fixed_vi") and res["fixed_vi"] != vi:
            item["vi"] = res["fixed_vi"]
            item["hv_fixed"] = True
            n_fixed += 1
            item.pop("hv_suspect", None)
            item.pop("hv_warn", None)
            n_ok += 1
            continue
        if res.get("suspect"):
            item["hv_suspect"] = True
            n_suspect += 1
        elif res.get("warn"):
            item["hv_warn"] = True
            # không chặn series — chỉ meta cảnh báo Unihan≠tên riêng

    cons = enforce_char_consistency(plan) if fix else []
    n_fixed += sum(1 for c in cons if c.get("action") == "consistency")

    meta = dict(plan.get("_meta") or {})
    meta["hv_auditor"] = {
        "n_checked": n_checked,
        "n_fixed": n_fixed,
        "n_suspect": n_suspect,
        "n_ok": n_ok,
        "n_consistency": sum(1 for c in cons if c.get("action") == "consistency"),
        "n_cons_blocked": sum(1 for c in cons if c.get("action") in ("suspect_untrusted_align", "reject_dup")),
    }
    plan["_meta"] = meta

    if n_fixed or n_suspect:
        print(
            f"[hv-auditor] checked={n_checked} fixed={n_fixed} "
            f"suspect={n_suspect} consistency={len(cons)}",
            flush=True,
        )

    return {
        "ok": True,
        "n_checked": n_checked,
        "n_fixed": n_fixed,
        "n_suspect": n_suspect,
        "n_ok": n_ok,
        "issues": issues[:30],
        "consistency": cons[:30],
    }


def filter_series_entries(entries: list, *, drop_suspect: bool = True) -> list:
    """Hygiene: auto-fix trap; bỏ mục hv_suspect cứng; giữ hv_warn (Unihan lệch tên riêng)."""
    out = []
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        e = dict(e)
        zh, vi = e.get("zh") or "", e.get("vi") or ""
        if zh and vi and looks_like_han_viet(zh, vi):
            res = audit_entry(zh, vi)
            if res.get("fixed_vi") and res["fixed_vi"] != vi:
                e["vi"] = res["fixed_vi"]
                e["hv_fixed"] = True
                e.pop("hv_suspect", None)
                e.pop("hv_warn", None)
            elif res.get("suspect"):
                e["hv_suspect"] = True
                if drop_suspect:
                    continue
            elif res.get("warn"):
                e["hv_warn"] = True
        if e.get("hv_suspect") and drop_suspect:
            continue
        out.append(e)
    return out
