"""Gỡ câu LẶP do vùng đệm / chồng lấn của ASR theo đoạn (2026-12-03).

Vì sao: fun_asr_nano chạy ASR từng đoạn VAD có ĐỆM (ASR_VAD_PAD_S 0.35 s) + CHỒNG LẤN (ASR_VAD_OVERLAP_S 0.5 s) để
model có ngữ cảnh. Chữ nằm trong vùng đệm bị nhận dạng HAI lần: ở cuối đoạn trước và ở đầu đoạn sau. Trước đây chỉ bỏ
câu trùng Y HỆT câu liền trước → các dạng sau lọt qua (đo sub.vi.srt thật: ~10 % câu lặp câu kề, nhiều câu 0.07 s
vì ForcedAligner không tìm được tiếng cho chữ thừa):
  - mảnh nằm trong câu kề:   «这座小区里» … «这座小区里可能住着一个强大的御鬼者，»
  - câu kề nằm trong câu này: (mảnh đứng trước câu đầy đủ)
  - đuôi câu trước = đầu câu sau: «…我看黄欣赏艺术？» + «欣赏艺术的功夫闯进我的小区。»
  - gần giống (ASR nghe lần 2 hơi khác chữ): «跟着我看黄» ~ «竟然趁着我看黄欣赏艺术？»

Hàm thuần (test được), không đổi thứ tự câu. So khớp trên «chữ có mốc» (bỏ dấu câu / khoảng trắng).
"""
from __future__ import annotations

import difflib
import unicodedata

MAX_GAP_S = 1.0          # chỉ xét câu cách nhau ≤ 1 s (đệm 0.35 + chồng 0.5)
LOOK = 2                 # so với tối đa 2 câu giữ lại gần nhất
MIN_OVERLAP = 3          # đuôi = đầu: tối thiểu 3 chữ mới cắt
FUZZY_MIN_LEN = 4        # «gần nằm trong» chỉ xét mảnh ≥ 4 chữ
FUZZY_RATIO = 0.8        # khối khớp LIỀN dài nhất ≥ 80 % chữ của mảnh
FUZZY_SHORTER = 0.75     # …và mảnh ngắn hơn hẳn câu kia (≤ 75 %) — «王婆，我来了1» ≠ bản lặp của «王婆，我来了0»
SHORT_SEC = 0.5          # mảnh 2–3 chữ chỉ bỏ khi rất ngắn (dấu hiệu chữ thừa không có tiếng)


def chars(text) -> str:
    """Chữ có mốc khi căn: bỏ dấu câu (P*), ký hiệu (S*), khoảng trắng (Z*), điều khiển (C*)."""
    return "".join(ch for ch in str(text or "") if unicodedata.category(ch)[0] not in "PSZC")


def _dur(r: dict) -> float:
    try:
        return max(0.0, float(r.get("end") or 0) - float(r.get("start") or 0))
    except (TypeError, ValueError):
        return 0.0


def _gap(a: dict, b: dict) -> float:
    """Khoảng trống từ hết a tới đầu b (âm = chồng lên nhau)."""
    try:
        return float(b.get("start") or 0) - float(a.get("end") or 0)
    except (TypeError, ValueError):
        return 99.0


def _inside(small: str, big: str) -> bool:
    """small nằm trong big: chứa nguyên văn, hoặc (≥ FUZZY_MIN_LEN chữ, ngắn hơn hẳn big) có khối khớp liền ≥ FUZZY_RATIO."""
    if not small or not big or len(small) > len(big):
        return False
    if small in big:
        return True
    if len(small) < FUZZY_MIN_LEN or len(small) > FUZZY_SHORTER * len(big):
        return False
    sm = difflib.SequenceMatcher(None, small, big, autojunk=False)
    blk = sm.find_longest_match(0, len(small), 0, len(big))
    return blk.size >= FUZZY_RATIO * len(small)


def _is_dup_of(frag: dict, other: dict, key: str) -> bool:
    """frag là bản lặp (một phần) của other."""
    f, o = chars(frag.get(key)), chars(other.get(key))
    if not f or not o or not _inside(f, o):
        return False
    if len(f) >= FUZZY_MIN_LEN:
        return True
    # mảnh 2–3 chữ («好的», «走吧») dễ là câu đáp thật → chỉ bỏ khi gần như không có tiếng
    return len(f) >= 2 and _dur(frag) < SHORT_SEC


def _overlap_len(prev: str, cur: str) -> int:
    """Số chữ dài nhất k sao cho prev kết thúc bằng cur[:k] (k ≥ MIN_OVERLAP, chừa ≥ 1 chữ cho cur)."""
    for k in range(min(len(prev), len(cur) - 1), MIN_OVERLAP - 1, -1):
        if prev.endswith(cur[:k]):
            return k
    return 0


def trim_lead(text: str, k: int) -> str:
    """Bỏ k «chữ có mốc» đầu tiên của text (kèm dấu câu / khoảng trắng đứng ngay sau)."""
    n, pos = 0, 0
    s = str(text or "")
    while pos < len(s) and n < k:
        if unicodedata.category(s[pos])[0] not in "PSZC":
            n += 1
        pos += 1
    while pos < len(s) and unicodedata.category(s[pos])[0] in "PZ":
        pos += 1
    return s[pos:].strip()


LOOP_MIN_REPEAT = 4       # cụm ≥ 2 chữ lặp liền ≥ 4 lần trong 1 câu = ASR lặp vòng (2–3 lần thường là thoại thật)
_CLAUSE_PUNCT = "，,。.！!？?、；;：: …"


def collapse_loops(text: str) -> str:
    """Gộp ASR LẶP VÒNG trong một câu: cùng một vế (tách bởi dấu câu) hoặc một cụm ≥ 2 chữ lặp liền ≥ LOOP_MIN_REPEAT
    lần → giữ 1 lần. Đo job thật (82ee…, 60 câu có lặp trong câu): 2 lần gần như luôn là thoại thật («全是鬼印，全是鬼印»
    ~2–2.9 s = tốc độ nói thường, «警告警告», «行了行了», «一根一根») → KHÔNG đụng; láy 1 chữ («哈哈哈哈», «你你你你你») →
    không đụng (asr_spam lo tiếng cười nền)."""
    s = str(text or "")
    if not s:
        return s
    import re
    # vế: «A，A，A。» → «A。»
    parts = re.split(r"([" + re.escape(_CLAUSE_PUNCT) + r"]+)", s)
    vs = [(parts[k], parts[k + 1] if k + 1 < len(parts) else "") for k in range(0, len(parts), 2)]
    out_v: list[tuple[str, str]] = []
    k = 0
    while k < len(vs):
        body = chars(vs[k][0])
        j = k
        while j + 1 < len(vs) and body and len(body) >= 2 and chars(vs[j + 1][0]) == body:
            j += 1
        if j - k + 1 >= LOOP_MIN_REPEAT:
            out_v.append((vs[k][0], vs[j][1]))
        else:
            out_v.extend(vs[k:j + 1])
        k = j + 1
    s = "".join(a + b for a, b in out_v)
    # cụm liền không dấu: «好的好的好的» → «好的» (cụm ≥ 2 chữ, không phải 1 chữ láy)
    def _one(m):
        unit = m.group(1)
        return unit if len(set(unit)) > 1 else m.group(0)
    return re.sub(r"(\w{2,8}?)\1{%d,}" % (LOOP_MIN_REPEAT - 1), _one, s)


def find_repeats(rows: list[dict], key: str = "text", *, max_gap: float = MAX_GAP_S) -> dict:
    """Không sửa rows. Trả {"drop": {vị trí}, "trim": {vị trí: text mới}, "why": {vị trí: lý do}}.
    rows theo thứ tự thời gian (như ASR / script)."""
    drop: set[int] = set()
    trim: dict[int, str] = {}
    why: dict[int, str] = {}
    kept: list[int] = []
    for p, r in enumerate(rows):
        if not chars(r.get(key)):
            continue
        cur = dict(r)
        if p in trim:
            cur[key] = trim[p]
        dropped = False
        for q in list(reversed(kept[-LOOK:])):
            prev = rows[q]
            prev_t = {**prev, key: trim.get(q, prev.get(key))}
            if _gap(prev, r) > max_gap:
                continue
            if _is_dup_of(cur, prev_t, key):
                drop.add(p)
                why[p] = f"lặp câu trước: «{prev_t.get(key)}»"
                dropped = True
                break
            if _is_dup_of(prev_t, cur, key):
                drop.add(q)
                why[q] = f"mảnh của câu sau: «{cur.get(key)}»"
                kept.remove(q)
        if dropped:
            continue
        if kept:
            q = kept[-1]
            prev_c = chars(trim.get(q, rows[q].get(key)))
            cur_c = chars(cur.get(key))
            if _gap(rows[q], r) <= max_gap:
                k = _overlap_len(prev_c, cur_c)
                if k:
                    new = trim_lead(cur.get(key), k)
                    if chars(new):
                        trim[p] = new
                        why[p] = f"bỏ {k} chữ đầu trùng đuôi câu trước"
        kept.append(p)
    return {"drop": drop, "trim": trim, "why": why}


_END_PUNCT = "。．.！!？?，,、；;：:… "


def dedupe_rows(rows: list[dict], key: str = "text", *, label: str = "[asr-dedupe]",
                max_pass: int = 3) -> tuple[list[dict], dict]:
    """Chạy _dedupe_once tới khi không còn gì đổi (tối đa max_pass lượt) — gộp xong có thể lộ cặp lặp mới
    (đo job thật: lượt 2 còn bắt thêm ~20 cặp)."""
    total = {"n_drop": 0, "n_trim": 0, "n_loop": 0, "examples": []}
    fixed = []
    for r in rows:
        t = r.get(key)
        c = collapse_loops(t) if isinstance(t, str) else t
        if c != t:
            total["n_loop"] += 1
            total["examples"].append(f"{t!r}: lặp vòng trong câu → {c!r}")
            r = {**r, key: c}
        fixed.append(r)
    rows = fixed
    if total["n_loop"]:
        print(f"{label} gộp {total['n_loop']} câu ASR lặp vòng trong câu", flush=True)
    for _ in range(max(1, max_pass)):
        rows, info = _dedupe_once(rows, key, label=label)
        total["n_drop"] += info["n_drop"]
        total["n_trim"] += info["n_trim"]
        total["examples"] += info["examples"]
        if not (info["n_drop"] or info["n_trim"]):
            break
    total["examples"] = total["examples"][:8]
    return rows, total


def _dedupe_once(rows: list[dict], key: str = "text", *, label: str = "[asr-dedupe]") -> tuple[list[dict], dict]:
    """Áp find_repeats: bỏ câu lặp; câu bị bỏ «mảnh của câu sau» → câu sau nhận mốc đầu sớm hơn.
    Đuôi câu trước = đầu câu này → GỘP thành 1 câu (câu trước bỏ dấu cuối + phần còn lại, hết = hết câu này) — đo job
    thật: câu trước thường là mảnh Nano cắt cụt ở mép đoạn («从今天。» + «从今天开始，» → «从今天开始，»); chỉ cắt thì
    còn mẩu lẻ «开始，» khó dịch. Trả (rows mới, info {n_drop, n_trim, examples})."""
    res = find_repeats(rows, key)
    out: list[dict] = []
    pending_start = None
    for p, r in enumerate(rows):
        if p in res["drop"]:
            if str(res["why"].get(p, "")).startswith("mảnh của câu sau"):
                st = r.get("start")
                pending_start = st if pending_start is None else min(pending_start, st)
            continue
        nr = dict(r)
        if p in res["trim"] and out:
            prev = out[-1]
            prev[key] = str(prev.get(key) or "").rstrip(_END_PUNCT) + res["trim"][p]
            try:
                prev["end"] = round(max(float(prev.get("end") or 0), float(r.get("end") or 0)), 3)
            except (TypeError, ValueError):
                pass
            continue
        if p in res["trim"]:
            nr[key] = res["trim"][p]
        if pending_start is not None:
            try:
                nr["start"] = round(min(float(nr.get("start") or 0), float(pending_start)), 3)
            except (TypeError, ValueError):
                pass
            pending_start = None
        out.append(nr)
    ex = [f"{rows[p].get(key)!r}: {res['why'][p]}" for p in sorted(res["why"])][:8]
    info = {"n_drop": len(res["drop"]), "n_trim": len(res["trim"]), "examples": ex}
    if info["n_drop"] or info["n_trim"]:
        print(f"{label} gỡ lặp do vùng đệm ASR: bỏ {info['n_drop']} câu, gộp {info['n_trim']} cặp trùng đuôi/đầu · "
              + " | ".join(ex[:4]), flush=True)
    return out, info
