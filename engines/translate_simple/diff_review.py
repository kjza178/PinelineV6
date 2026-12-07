"""Phần dùng chung của các nhánh soát «chỉ trả câu sửa» (agy_bridge, aurora_diff) — 2026-12-07.

Model chỉ trả các câu CẦN SỬA [{"i": số thứ tự, "vi": câu mới, "why": lý do}] → kiểm từng mục → thay đúng câu đó
(ghi trace), câu khác giữ nguyên. Mục hỏng bị loại riêng lẻ (không hỏng cả lượt).
"""
from __future__ import annotations

import json
import re

_CJK = re.compile(r"[㐀-鿿豈-﫿]")
_TAGS = re.compile(r"</?(?:escape|think|thinking|answer)>", re.I)
_THINK = re.compile(r"<(think|thinking)>.*?</\1>", re.S | re.I)


def parse_json(text: str):
    """Chuỗi trả về của model → object JSON đầu tiên (bỏ <think>…</think>, thẻ <escape>, ```json fence, chữ thừa trước)."""
    t = _THINK.sub("", text or "")
    t = _TAGS.sub("", t).strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    if not t.startswith(("{", "[")):
        starts = [x for x in (t.find("{"), t.find("[")) if x >= 0]
        if not starts:
            raise ValueError(f"không thấy JSON trong trả lời: {t[:120]!r}")
        t = t[min(starts):]
    return json.JSONDecoder().raw_decode(t)[0]


def parse_changes(text: str) -> list:
    """Chuỗi trả về của model → list mục thô. Bỏ <think>…</think>, thẻ <escape>, ```json fence; nhận {"changes": [...]}
    hoặc [...]. Không có JSON → ValueError."""
    data = parse_json(text)
    if isinstance(data, dict):
        data = data.get("changes")
    if not isinstance(data, list):
        raise ValueError("JSON không có mảng «changes»")
    return data


def validate(items: list, n: int, old_vi: list[str], allowed: set[int] | None = None) -> tuple[list[dict], list[dict]]:
    """Kiểm mục thô: «i» trong 1..n (và trong `allowed` nếu có), «vi» không rỗng / không chữ Hán / khác câu cũ.
    Trùng «i» → lấy mục sau. Trả (hợp lệ theo «i», bị loại kèm lý do)."""
    ok: dict[int, dict] = {}
    dropped: list[dict] = []
    for it in items:
        if not isinstance(it, dict):
            dropped.append({"item": str(it)[:120], "why": "không phải object"})
            continue
        try:
            i = int(it.get("i"))
        except (TypeError, ValueError):
            dropped.append({"item": str(it)[:120], "why": "thiếu / sai «i»"})
            continue
        vi = str(it.get("vi") or "").replace("\\n", "\n").strip()
        if not 1 <= i <= n or (allowed is not None and i not in allowed):
            dropped.append({"i": i, "why": "«i» ngoài phạm vi soát"})
        elif not vi:
            dropped.append({"i": i, "why": "câu mới rỗng"})
        elif _CJK.search(vi):
            dropped.append({"i": i, "why": "câu mới còn chữ Hán"})
        elif vi == (old_vi[i - 1] or "").strip():
            continue
        else:
            ok[i] = {"i": i, "vi": vi, "why": str(it.get("why") or "").strip()[:200]}
    return [ok[k] for k in sorted(ok)], dropped


def apply(store, rows: list[dict], changes: list[dict], step: str) -> int:
    """Thay câu theo «i» (1-based trên `rows`). Câu tay (manual) không đụng. Ghi trace. Trả số câu đã đổi."""
    n = 0
    for c in changes:
        try:
            pos = int(c.get("i")) - 1
        except (TypeError, ValueError):
            continue
        new = str(c.get("vi") or "").strip()
        if not 0 <= pos < len(rows) or not new:
            continue
        row = rows[pos]
        old = row.get("vi") or ""
        if row.get("manual") or new == old.strip():
            continue
        why = str(c.get("why") or "").strip()
        row["vi"] = new
        row["s_act"], row["s_step"], row["s_why"] = step, step, why
        store._trace(step, row.get("i"), old, new, why or f"{step} sửa")
        n += 1
    return n


def tsv(rows: list[dict]) -> str:
    """File gộp 1 lần upload: «INDEX\\tZH\\tVI» (INDEX = vị trí 1..N trong `rows`; tab / xuống dòng trong câu → «\\n»)."""
    def f(s) -> str:
        return re.sub(r"\s*\n\s*", "\\\\n", str(s or "").strip()).replace("\t", " ")
    return "INDEX\tZH\tVI\n" + "".join(f"{n}\t{f(r.get('zh'))}\t{f(r.get('vi'))}\n" for n, r in enumerate(rows, 1))
