"""Bước 3: REVIEW cloud theo lô — MỘT lần gọi/lô làm hết: sửa nghĩa, áp xưng hô theo cặp plan,
tên/thuật ngữ, thành ngữ, dịch câu trống. Trả mỗi câu {i, vi, spk, to, conf}.

- Lô SIMPLE_BATCH câu (mặc định 30) + ngữ cảnh ±SIMPLE_CTX câu CHỈ ĐỌC.
- Khối plan thu gọn theo lô (plan_view.block_for) + gợi ý thành ngữ (lexicon.hints_for).
- Parse CHẶT (học từ translate._parse_review_fixes C1/R1): rỗng / cụt / fence mở / thiếu "lines" /
  JSON hỏng = LÔ LỖI. Câu không được trả hợp lệ → KHÔNG đánh rv (để cổng park/thử lại).
- A8 (2026-11-15): model có ngữ cảnh lớn → phần đầu CẢ PHIM cố định cho mọi lô (film_context.py), lô SIMPLE_FULL_BATCH.
- A10 (2026-11-15): mỗi câu soát ghi s_act = pass (giữ nháp) / fixed (đã sửa) / new (dịch mới) + s_why (lý do model
  trả trong «sua»); trace.jsonl giữ lịch sử cũ → mới.
- Song song có giới hạn (SIMPLE_WORKERS, mặc định 8). Mọi gọi cloud qua
  cloud_retry.call_with_cloud_retry (một chính sách retry). KHÔNG fallback local / switch_preset.
"""
from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import cfg, lexicon
from .plan_view import PlanView
from .script_store import ScriptStore, is_manual


class BadOutput(ValueError):
    """Phản hồi rỗng / cụt / sai schema — lô coi là LỖI."""


SYSTEM_PROMPT = (
    "Bạn là biên tập viên lồng tiếng phim Trung → Việt. Với MỖI câu trong DANH SÁCH, trả bản tiếng Việt CUỐI "
    "CÙNG để đọc lồng tiếng.\n"
    "Mỗi câu có: i; zh = câu gốc (ASR, có thể nghe nhầm chữ đồng âm); nhap = bản tiếng Việt đang có (lần dịch "
    "trước, có thể sai nghĩa / sai xưng hô; rỗng = chưa có); sec = thời lượng (giây); dich=true = câu CHƯA có bản dịch, phải dịch mới từ zh; "
    "khoa=true = câu người đã sửa tay → trả y nguyên nhap.\n"
    "Làm trong MỘT lượt, theo thứ tự ưu tiên:\n"
    "1. NGHĨA: sửa chỗ nháp sai nghĩa so với zh (đảo chủ ngữ, hiểu ngược, dịch từng chữ vô nghĩa). Nháp đã đúng "
    "nghĩa và tự nhiên → GIỮ, không đổi chữ cho «hay hơn».\n"
    "2. XƯNG HÔ: xác định người nói (spk) và người nghe (to) từ ngữ cảnh, cảnh và nhân vật có mặt. Nếu cặp "
    "spk→to có trong bảng XƯNG HÔ BẮT BUỘC → câu dùng ĐÚNG tự xưng / cách gọi của cặp đó (sửa cả khi nháp dùng "
    "đại từ khác). Không có cặp → theo thể loại + quan hệ, giữ nhất quán với các câu trước của cùng cặp. Độc "
    "thoại / nói với đám đông → to=\"*\". Không đoán được → spk=\"?\" và conf thấp.\n"
    "3. TÊN / THUẬT NGỮ: tên nhân vật và thuật ngữ đúng chữ VI trong bảng; không phiên âm khác, không dịch nghĩa tên.\n"
    "4. THÀNH NGỮ / LÓNG: dịch đúng Ý tiếng Việt thông dụng (xem GỢI Ý); CẤM dịch từng chữ, CẤM dạng bị cấm.\n"
    "5. VĂN PHONG: thoại tự nhiên, ngắn gọn như phim lồng tiếng Việt, đúng thể loại; ~5 âm tiết/giây theo sec; "
    "số viết bằng chữ số Ả Rập (万=10 000, 亿=100 triệu); không thêm tình tiết, không giải thích.\n"
    "CẶP MỚI: nếu người nói và người nghe đều là nhân vật CÓ TÊN trong bảng NHÂN VẬT mà cặp spk→to CHƯA có "
    "trong XƯNG HÔ BẮT BUỘC → vẫn dịch theo mục 2, và ghi cặp đó vào \"new_pairs\" (tự xưng / cách gọi bạn đã "
    "dùng, i = câu đầu tiên của cặp; tối đa 5; không lặp cặp đã có trong bảng). Không có cặp mới → bỏ khoá này.\n"
    "Trả về DUY NHẤT một JSON object:\n"
    "{\"lines\":[{\"i\":<int>,\"vi\":\"<bản cuối>\",\"spk\":\"<tên VI người nói | ?>\",\"to\":\"<tên VI người "
    "nghe | * | ?>\",\"conf\":<0..1 = độ chắc về spk/to>,\"sua\":\"<CHỈ khi vi khác nhap: lý do ngắn ≤12 từ, vd "
    "«sai nghĩa: 走 là đi chứ không phải chạy», «xưng hô theo cặp Lâm Phàm→Tô Yên»>\"}],"
    "\"new_pairs\":[{\"who\":\"<tên VI>\",\"to\":\"<tên VI>\",\"self\":\"<tự xưng>\",\"call\":\"<gọi>\",\"i\":<int>}]}\n"
    "Đủ MỌI i trong DANH SÁCH (kể cả câu giữ nguyên), đúng thứ tự, không thêm i ngoài DANH SÁCH, không trả câu "
    "NGỮ CẢNH. Không markdown, không chú thích."
)

REPAIR_PROMPT = (
    "Bạn là biên tập viên lồng tiếng phim Trung → Việt. Các câu trong DANH SÁCH đã được BỘ KIỂM đánh dấu lỗi "
    "(trường loi). Sửa ĐÚNG lỗi đó, giữ phần đã đúng:\n"
    "- pronoun: đại từ lệch cặp xưng hô của plan → dùng đúng tự xưng / cách gọi của cặp spk→to (nếu thật ra "
    "người nói/nghe khác → sửa spk/to cho đúng và dùng cặp tương ứng).\n"
    "- name: thiếu/sai tên nhân vật → dùng đúng tên VI trong bảng; nếu câu cố ý gọi bằng danh xưng (học trưởng, "
    "sư phụ…) hoặc đại từ thay tên là đúng thì giữ và đặt \"ok\":true.\n"
    "- empty: câu chưa có bản dịch → dịch mới từ zh.\n"
    "- cjk: còn chữ Hán → dịch hết sang tiếng Việt.\n"
    "- dupword: bản dịch lặp từ liền nhau («Cục Quỷ Quỷ») mà zh không lặp → thường là thuật ngữ / tên tổ chức dịch "
    "sai từng chữ; dịch lại đúng cả cụm (vd 镇鬼局 = Trấn Quỷ Cục), dùng bảng thuật ngữ nếu có.\n"
    "Trả về DUY NHẤT JSON: {\"lines\":[{\"i\":<int>,\"vi\":\"…\",\"spk\":\"…\",\"to\":\"…\",\"conf\":<0..1>,"
    "\"ok\":<true nếu xác nhận câu hiện tại đúng>,\"sua\":\"<CHỈ khi đổi vi: đã sửa gì, ≤12 từ>\"}]} — đủ mọi i "
    "trong DANH SÁCH, không markdown."
)


# 2026-11-30: ngôn ngữ đích TIẾNG ANH (core/lang). Cùng schema JSON (trường "vi" = bản dịch đích, "nhap" = bản đang có)
# để parse / store / validate dùng chung. Không có quy tắc xưng hô kiểu Việt; tên theo bảng NHÂN VẬT (cột VI = tên đích).
SYSTEM_PROMPT_EN = (
    "You are a dubbing script editor for Chinese → ENGLISH film dubbing. For EACH line in the LIST, return the FINAL "
    "English line to be voiced.\n"
    "Each line has: i; zh = original line (ASR, may mishear homophones); nhap = current English draft (may be wrong or "
    "empty); sec = duration in seconds; dich=true = no translation yet, translate from zh; khoa=true = edited by a "
    "human → return nhap unchanged.\n"
    "Priorities:\n"
    "1. MEANING: fix drafts that are wrong vs zh (swapped subject, reversed meaning, word-by-word nonsense). A draft "
    "that is correct and natural → KEEP it, do not rewrite for style.\n"
    "2. SPEAKERS: identify speaker (spk) and listener (to) from context, scene and characters present. Monologue / "
    "crowd → to=\"*\". Unknown → spk=\"?\" with low conf.\n"
    "3. NAMES / TERMS: use EXACTLY the target names in the CHARACTER / TERM tables (column VI = the English name); "
    "never invent another romanization, never translate a name's meaning.\n"
    "4. IDIOMS / SLANG: translate the MEANING into natural English, never word-by-word.\n"
    "5. STYLE: natural spoken dialogue like a professional English dub, concise, fitting the genre; about 2.5–3 "
    "words per second of sec so it fits the timing; Arabic numerals (万=10,000, 亿=100 million); no added plot, no "
    "explanations.\n"
    "Return ONLY one JSON object:\n"
    "{\"lines\":[{\"i\":<int>,\"vi\":\"<final English line>\",\"spk\":\"<speaker name | ?>\",\"to\":\"<listener "
    "name | * | ?>\",\"conf\":<0..1 = confidence in spk/to>,\"sua\":\"<ONLY when vi differs from nhap: short reason "
    "≤12 words>\"}]}\n"
    "Include EVERY i of the LIST (also unchanged ones), in order, no i outside the LIST, never return CONTEXT lines. "
    "No markdown, no comments."
)

REPAIR_PROMPT_EN = (
    "You are a dubbing script editor for Chinese → ENGLISH film dubbing. The lines in the LIST were flagged by a "
    "CHECKER (field loi). Fix EXACTLY that problem, keep what is already right:\n"
    "- name: missing/wrong character name → use the exact English name from the table; if the line deliberately "
    "uses a title (Master, Senior…) or a pronoun instead of the name, keep it and set \"ok\":true.\n"
    "- empty: no translation yet → translate from zh.\n"
    "- cjk: Chinese characters left → translate everything into English.\n"
    "Return ONLY JSON: {\"lines\":[{\"i\":<int>,\"vi\":\"…\",\"spk\":\"…\",\"to\":\"…\",\"conf\":<0..1>,"
    "\"ok\":<true if the current line is confirmed correct>,\"sua\":\"<ONLY when vi changed: what was fixed, ≤12 "
    "words>\"}]} — every i in the LIST, no markdown."
)


# ---------------------------------------------------------------------------- parse
def _decode(text: str | None):
    """Bóc JSON từ phản hồi. Ném BadOutput khi rỗng / cụt / fence mở / JSON hỏng."""
    t = (text or "").strip()
    if "<think>" in t and "</think>" in t:
        t = re.sub(r"<think>[\s\S]*?</think>", "", t).strip()
    if not t:
        raise BadOutput("phản hồi rỗng")
    if "```" in t:
        m = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", t)
        if not m:
            raise BadOutput("fence mở không đóng (cụt)")
        t = m.group(1).strip()
    data = None
    try:
        data = json.loads(t)
    except json.JSONDecodeError:
        try:
            data = json.loads(re.sub(r",\s*([\}\]])", r"\1", t))
        except json.JSONDecodeError:
            dec = json.JSONDecoder()
            for mm in re.finditer(r"\{", t):
                try:
                    val, _ = dec.raw_decode(t, mm.start())
                except json.JSONDecodeError:
                    continue
                if isinstance(val, dict) and isinstance(val.get("lines"), list):
                    data = val
                    break
            if data is None:
                raise BadOutput(f"JSON hỏng/cụt (len={len(t)}) · cuối={t[-60:]!r}")
    return data


def _check_shift(lines: list, want: set[int]) -> None:
    """B9 (2026-11-29): model đánh số lệch ±1 (trả i+1 cho câu i) → bản dịch gán NHẦM câu mà không ai bắt. Dấu hiệu:
    có i NGOÀI lô, thiếu i trong lô, và tập i trả về khớp tập lô dời ±1 → coi lô hỏng (BadOutput → thử lại lô)."""
    got: set[int] = set()
    for it in lines:
        if isinstance(it, dict) and isinstance(it.get("vi"), str) and it["vi"].strip():
            try:
                got.add(int(it.get("i")))
            except (TypeError, ValueError):
                continue
    if len(want) < 3 or not (got - want) or want <= got:
        return
    for d in (1, -1):
        shifted = {w + d for w in want}
        if len(got & shifted) >= 0.8 * len(want) and len(got & shifted) > len(got & want):
            raise BadOutput(f"đánh số lệch {d:+d} (trả {sorted(got - want)[:5]} ngoài lô, thiếu "
                            f"{sorted(want - got)[:5]})")


def parse_lines(text: str | None, want: set[int]) -> dict[int, dict]:
    """Parse CHẶT. Trả {i: {vi, spk, to, conf, ok}} chỉ cho i ∈ want có vi chuỗi khác rỗng.
    Ném BadOutput khi rỗng / cụt / không phải JSON trọn / thiếu "lines" (list).
    i trả trùng với vi KHÁC nhau → bỏ i đó (không rv, lượt thử lại làm lại) — review 2026-11-12."""
    data = _decode(text)
    if isinstance(data, list):
        lines = data
    elif isinstance(data, dict) and isinstance(data.get("lines"), list):
        lines = data["lines"]
    else:
        raise BadOutput("thiếu khoá \"lines\" (list)")
    _check_shift(lines, want)
    out: dict[int, dict] = {}
    conflict: set[int] = set()
    for it in lines:
        if not isinstance(it, dict) or "i" not in it:
            continue
        try:
            ii = int(it["i"])
        except (TypeError, ValueError):
            continue
        if ii not in want:
            continue
        vi = it.get("vi")
        if not isinstance(vi, str) or not vi.strip():
            continue
        try:
            conf = max(0.0, min(1.0, float(it.get("conf"))))
        except (TypeError, ValueError):
            conf = None   # review 2026-11-12: thiếu/hỏng conf ≠ «không chắc» → bộ kiểm vẫn kiểm (validate)
        if ii in out:
            if out[ii]["vi"] != vi.strip():
                conflict.add(ii)
            continue
        why = it.get("sua") if it.get("sua") is not None else it.get("why")
        out[ii] = {"vi": vi.strip(), "spk": str(it.get("spk") or "?").strip(),
                   "to": str(it.get("to") or "?").strip(), "conf": conf, "ok": bool(it.get("ok")),
                   "why": " ".join(str(why or "").split())[:160]}
    for ii in conflict:
        out.pop(ii, None)
    return out


def parse_new_pairs(text: str | None) -> list[dict]:
    """Khoá tuỳ chọn "new_pairs" (đề xuất cặp xưng hô chưa có trong plan). Lỏng: hỏng → []."""
    try:
        data = _decode(text)
    except BadOutput:
        return []
    arr = data.get("new_pairs") if isinstance(data, dict) else None
    out = []
    for it in (arr if isinstance(arr, list) else [])[:10]:
        if not isinstance(it, dict):
            continue
        rec = {k: str(it.get(k) or "").strip()[:40] for k in ("who", "to", "self", "call")}
        try:
            rec["i"] = int(it.get("i"))
        except (TypeError, ValueError):
            rec["i"] = None
        if rec["who"] and rec["to"] and (rec["self"] or rec["call"]):
            out.append(rec)
    return out


# ---------------------------------------------------------------------------- prompt
def _ctx_line(r: dict, key: str) -> str:
    return f"  {r.get('i')} | {r.get('zh') or ''} | {(r.get(key) or '').strip()}"


def build_prompt(rows: list[dict], before: list[dict], after: list[dict], pv: PlanView, *,
                 repair_flags: dict[int, list[dict]] | None = None, film=None, lang: str = "vi") -> tuple[str, str]:
    """(system, user) cho 1 lô. repair_flags → prompt vá (REPAIR_PROMPT + trường loi).
    film (film_context.Chapter): chế độ full / chương — cả phim (hoặc chương) + plan đã ở phần đầu
    (call_llm(prefix=chapter.text)); ở đây chỉ còn khối «trọng tâm của lô» để model chú ý đúng chỗ."""
    focus = pv.block_for(rows, before + after)
    if film is not None:
        idx = [int(r["i"]) for r in rows if r.get("i") is not None]
        where = getattr(film, "label", "TOÀN BỘ PHIM")
        head = (f"LÔ NÀY: câu {min(idx)}→{max(idx)} — hồ sơ phim và {where} ở tin nhắn trước." if idx else "")
        focus = head + ("\nTRỌNG TÂM CỦA LÔ:\n" + focus if focus else "")
    parts = [focus]
    hints = lexicon.hints_for([r.get("zh") or "" for r in rows], pv.plan) if lang != "en" else []   # gợi ý tiếng Việt
    if hints:
        parts.append("GỢI Ý THÀNH NGỮ / LÓNG (có trong lô):\n" + "\n".join(lexicon.hint_lines(hints)))
    if before:
        parts.append("NGỮ CẢNH TRƯỚC (chỉ đọc · i | zh | vi):\n" + "\n".join(_ctx_line(r, "vi") for r in before))
    payload = []
    for r in rows:
        item = {"i": int(r["i"]), "zh": r.get("zh") or "", "nhap": (r.get("vi") or "").strip(),
                "sec": round(float(r.get("end") or 0) - float(r.get("start") or 0), 1)}
        if not item["nhap"]:
            item["dich"] = True
        if is_manual(r):
            item["khoa"] = True
        if repair_flags is not None:
            item["loi"] = [f"{f['code']}: {f['why']}" for f in repair_flags.get(int(r["i"]), [])]
            if r.get("s_spk"):
                item["spk"] = r.get("s_spk")
                item["to"] = r.get("s_to")
        payload.append(item)
    parts.append("DANH SÁCH (JSON):\n" + json.dumps(payload, ensure_ascii=False))
    if after:
        parts.append("NGỮ CẢNH SAU (chỉ đọc · i | zh | nháp):\n" + "\n".join(_ctx_line(r, "vi") for r in after))
    if lang == "en":
        system = REPAIR_PROMPT_EN if repair_flags is not None else SYSTEM_PROMPT_EN
    else:
        system = REPAIR_PROMPT if repair_flags is not None else SYSTEM_PROMPT
    return system, "\n\n".join(p for p in parts if p)


# ---------------------------------------------------------------------------- gọi LLM
def call_llm(system: str, user: str, want: set[int], *, model: str | None, stop_check=None,
             label: str = "[simple]", pair_sink: list | None = None, prefix: str | None = None,
             pinned: bool = False) -> dict[int, dict]:
    """1 lần gọi (qua cloud_retry) + parse chặt. Ném lỗi khi lô hỏng.
    pair_sink: list nhận đề xuất "new_pairs" của lần gọi THÀNH CÔNG (không ảnh hưởng rv).
    prefix: phần đầu cả phim (chế độ full) — message user RIÊNG đứng ngay sau system, giống hệt nhau mọi lô để
    nhà cung cấp cache được; phần riêng của lô đi ở message sau."""
    import engines.cloud_retry as cloud_retry
    from engines.llm import chat
    msgs = [{"role": "system", "content": system}]
    if prefix:
        msgs.append({"role": "user", "content": prefix})
    msgs.append({"role": "user", "content": user})

    # Pool luồng + prompt đã dựng theo model GỐC của job. Đổi live sang AI máy giữa chừng vẫn phải qua semaphore
    # + cắt ngữ cảnh (trước đây so với model sau khi đổi → bỏ qua cả hai, 32 luồng dội vào llama).
    pool_model = model
    live = cfg.live_model(model, pinned=pinned)
    if live and live != model:
        print(f"{label} Cài đặt đổi model soát {model} → {live} (áp dụng từ lô này)", flush=True)
        model = live

    def _call(m):
        local = _is_local(m) and m != pool_model
        mm = _local_msgs(msgs, prefix, label) if local else msgs

        def _once():
            if local:
                with _local_sem():
                    out = chat(mm, model=m, temperature=cfg.temperature(), json_mode=True,
                               max_tokens=cfg.out_cap(m), timeout=cfg.timeout())
            else:
                out = chat(mm, model=m, temperature=cfg.temperature(), json_mode=True,
                           max_tokens=cfg.out_cap(m), timeout=cfg.timeout())
            res = parse_lines(out, want)
            if pair_sink is not None:
                pair_sink.extend(parse_new_pairs(out))
            return res
        return cloud_retry.call_with_cloud_retry(
            _once, model=m, label=label, what=f"lô {len(want)} câu" + ("" if m == model else " (dự phòng)"),
            stop_check=stop_check, cfg_get=cfg.get,
        )

    last_err: Exception | None = None
    if not _is_dead(model):
        try:
            return _call(model)
        except BadOutput:
            raise                               # lô hỏng JSON: luồng soát tự thử lại lô (review-retry), không đổi model
        except Exception as e:  # noqa: BLE001
            if "stopped by user" in str(e) or isinstance(e, cloud_retry.CloudRetryStopped):
                raise
            last_err = e
            _mark_dead(model, e)
    chain = cfg.fallback_models(model)
    if not chain:
        if last_err is None:
            raise RuntimeError(f"model {model} vừa lỗi (đang tạm bỏ qua) và chưa có model dự phòng — "
                               f"chọn «Dự phòng» trong Cài đặt → AI dịch hoặc bật AI trên máy")
        raise last_err
    for fb in chain:
        if _is_dead(fb):
            continue
        # 2026-11-20/21: model chính hỏng hẳn (đã qua cloud_retry) → chuỗi dự phòng (SIMPLE_FALLBACK_MODEL → AI máy)
        why = f"lỗi ({type(last_err).__name__}: {str(last_err)[:160]})" if last_err else "vừa lỗi, đang tạm bỏ qua"
        print(f"{label} model {model} {why} → dùng dự phòng {fb} cho lô {len(want)} câu", flush=True)
        try:
            return _call(fb)
        except BadOutput:
            raise
        except Exception as e:  # noqa: BLE001
            if "stopped by user" in str(e) or isinstance(e, cloud_retry.CloudRetryStopped):
                raise
            last_err = e
            _mark_dead(fb, e)
    raise last_err or RuntimeError("mọi model (chính + dự phòng) đều đang lỗi")


def _is_local(m: str | None) -> bool:
    try:
        from core.local_ai import is_local_model
        return is_local_model(m)
    except Exception as e:  # noqa: BLE001
        print(f"[simple] không xác định được model máy {m!r}: {e}", flush=True)
        return False


_LOCAL_SEM_OBJ: dict = {"n": 0, "sem": None}
_LOCAL_SEM_LOCK = threading.Lock()


def _local_sem():
    """B3 (2026-11-29): dự phòng sang AI trên máy giữa luồng soát 32 lô song song (số luồng của nhà cung cấp API) → llama
    bị dội 32 request. Giới hạn số request đồng thời tới AI máy = workers_for("local") (SIMPLE_WORKERS / LOCAL_*)."""
    n = max(1, cfg.workers_for("local"))
    with _LOCAL_SEM_LOCK:
        if _LOCAL_SEM_OBJ["sem"] is None or _LOCAL_SEM_OBJ["n"] != n:
            _LOCAL_SEM_OBJ.update(n=n, sem=threading.BoundedSemaphore(n))
        return _LOCAL_SEM_OBJ["sem"]


def _local_msgs(msgs: list[dict], prefix: str | None, label: str) -> list[dict]:
    """B3: phần đầu chế độ full = hồ sơ phim + CẢ PHIM (20–40k token) — AI máy (ctx nhỏ) trả 400. Gửi AI máy chỉ phần hồ
    sơ phim (bỏ khối toàn bộ phim), cắt theo SIMPLE_LOCAL_PREFIX_TOKENS."""
    if not prefix:
        return msgs
    from .film_context import est_tokens
    cap = cfg.local_prefix_tokens()
    short = prefix
    for mark in ("\n\nTOÀN BỘ PHIM", "\n\nĐOẠN PHIM"):
        k = short.find(mark)
        if k > 0:
            short = short[:k]
            break
    if est_tokens(short) > cap:
        short = short[: max(0, cap * 2)]
    out = [x for x in msgs if not (x.get("role") == "user" and x.get("content") == prefix)]
    if short.strip() and cap > 0:
        out.insert(1, {"role": "user", "content": short})
    print(f"{label} dự phòng AI máy: phần đầu ~{est_tokens(prefix)} → ~{est_tokens(short) if cap else 0} token "
          f"(bỏ khối cả phim)", flush=True)
    return out


# 2026-11-21: model vừa hỏng hẳn (hết tiền, key sai, mất mạng sau khi đã thử lại) → các lô sau đi thẳng sang dự phòng
# trong DEAD_SEC thay vì lô nào cũng chờ model chính hỏng lại (mỗi lô mất vài phút thử lại). Hết hạn → thử lại chính.
DEAD_SEC = 600.0
_DEAD: dict[str, float] = {}


def _is_dead(m: str | None) -> bool:
    import time as _t
    return bool(m) and _DEAD.get(str(m), 0.0) > _t.time()


_MODEL_WIDE_400_RE = None


def lot_specific(e: BaseException) -> bool:
    """B2 (2026-11-29): lỗi do NỘI DUNG lô (400 kiểm duyệt / nội dung bị chặn, 413 quá lớn, 422, vượt ngữ cảnh) → chỉ lô
    này đi dự phòng; model chính KHÔNG bị coi «chết». Trước: 1 lô bị từ chối → mọi lô 10 phút sau bỏ model chính.
    400 vì model sai tên / không tồn tại vẫn là lỗi cả model."""
    import re
    import engines.cloud_retry as cloud_retry
    global _MODEL_WIDE_400_RE
    if _MODEL_WIDE_400_RE is None:
        _MODEL_WIDE_400_RE = re.compile(
            r"model[^|]{0,60}(not exist|does not exist|not found|invalid|unknown|not supported)|"
            r"(invalid|unknown)[^|]{0,20}model|api[ _-]?key|unauthori[sz]ed|insufficient|balance|billing|"
            r"access denied|good standing|arrear|account|max_tokens|max_completion_tokens", re.I)   # review R7
    text = " | ".join(str(x) for x in cloud_retry._chain(e))
    st = cloud_retry.error_status(e)
    if st in (413, 422):
        return True
    if st == 400:
        return not _MODEL_WIDE_400_RE.search(text)
    return bool(re.search(r"chỉ trả phần suy nghĩ|"          # review R4: model suy luận cạn token ở lô lớn
                          r"content[ _-]?(filter|policy|management|risk)|moderation|data_inspection|"
                          r"inappropriate|sensitive|context[ _-]?length|maximum context|too (large|long)|"
                          r"payload too large|request entity", text, re.I))


def _mark_dead(m: str | None, e: Exception) -> None:
    import time as _t
    if m and lot_specific(e):
        print(f"[simple] model {m} từ chối riêng lô này ({type(e).__name__}: {str(e)[:120]}) — không tạm bỏ model",
              flush=True)
        return
    if m:
        _DEAD[str(m)] = _t.time() + DEAD_SEC
        print(f"[simple] tạm bỏ model {m} {int(DEAD_SEC // 60)} phút: {type(e).__name__}: {str(e)[:120]}", flush=True)


def make_jobs(rows: list[dict], todo_idx: list[int], batch: int, ctx: int) -> list[dict]:
    """Chia các vị trí cần làm (todo_idx, theo thứ tự) thành lô; ngữ cảnh ±ctx lấy theo vị trí trong rows."""
    jobs = []
    for k in range(0, len(todo_idx), batch):
        pos = todo_idx[k:k + batch]
        p0, p1 = pos[0], pos[-1]
        in_lot = set(pos)
        before = [rows[j] for j in range(max(0, p0 - ctx), p0) if j not in in_lot]
        after = [rows[j] for j in range(p1 + 1, min(len(rows), p1 + 1 + ctx)) if j not in in_lot]
        jobs.append({"k": k, "pos": pos, "before": before, "after": after})
    return jobs


def apply_result(store: ScriptStore, rows: list[dict], job: dict, res: dict[int, dict], step: str,
                 done_pos: set | None = None) -> int:
    """Ghi kết quả 1 lô: câu trả hợp lệ → vi + s_spk/s_to/s_conf + rv=1. Câu thiếu → không rv.
    done_pos (R1.1): nhận vị trí các câu ĐƯỢC SOÁT trong lượt gọi này (khác `rv`, vốn còn từ lượt trước)."""
    n_ok = 0
    for p in job["pos"]:
        r = rows[p]
        ii = int(r["i"])
        got = res.get(ii)
        if got is None:
            store.note(step, ii, "LLM không trả câu này — giữ chưa rv")
            continue
        if not is_manual(r):
            before = (r.get("vi") or "").strip()
            act = "new" if not before else ("pass" if got["vi"] == before else "fixed")
            note = f"spk={got['spk']} to={got['to']} conf={got['conf']}" + (f" · {got['why']}" if got.get("why") else "")
            store.set_vi(r, got["vi"], step, note)
            r.pop("fill_pending", None)
            r["s_act"], r["s_step"] = act, step
            if act != "pass" and got.get("why"):
                r["s_why"] = got["why"]
            else:
                r.pop("s_why", None)
        r["s_spk"], r["s_to"] = got["spk"], got["to"]
        r["s_conf"] = None if got["conf"] is None else round(got["conf"], 3)
        if got.get("ok"):
            r["s_name_ok"] = 1
        else:
            r.pop("s_name_ok", None)   # vi mới → kiểm tên lại (không mang xác nhận cũ)
        r["rv"] = 1
        r.pop("unreviewed_accepted", None)
        if done_pos is not None:
            done_pos.add(p)
        n_ok += 1
    return n_ok


def _is_truncated(e: BaseException) -> bool:
    """Phản hồi bị cắt cụt (model hết trần output giữa chừng) — không phải JSON sai kiểu khác."""
    low = str(e).lower()
    if not (isinstance(e, BadOutput) and ("cụt" in low or "fence mở" in low)):
        return False
    # phản hồi rác RẤT NGẮN (vd 8 token) không phải bị cắt vì trần output → không chia lô (thử lại như lỗi thường)
    import re as _re
    m = _re.search(r"len=(\d+)", low)
    return not m or int(m.group(1)) >= 1500


def run(store: ScriptStore, pv: PlanView, *, model: str | None, stop_check=None, progress=None,
        rereview: bool = False, pair_sink: list | None = None, batch: int | None = None,
        film="auto") -> dict:
    """Review mọi câu chưa rv (rereview=True: mọi câu). Lô lỗi → thử lại 1 lượt lô nhỏ (½), tuần tự.
    Câu rác (junk=1, fix 2026-11-13) không bao giờ gửi. batch: cỡ lô (mặc định SIMPLE_BATCH).
    Trả thống kê {n_todo, n_ok, n_fail_lots, n_left}.
    R1.1 (fix 2026-11-14): n_ok / n_left / lượt thử lại tính theo câu ĐƯỢC SOÁT TRONG LƯỢT NÀY, không theo cờ `rv`.
    Trước đây «Soát lại» (rereview) mà mọi lô lỗi vẫn ra n_ok = tất cả (rv=1 còn từ lượt trước) → báo xong giả,
    không thử lại, pipeline tưởng cloud còn sống."""
    rows = store.rows
    todo_idx = [p for p, r in enumerate(rows) if (rereview or not r.get("rv")) and not r.get("junk")]
    stats = {"n_todo": len(todo_idx), "n_ok": 0, "n_fail_lots": 0, "n_left": 0, "lots": 0}
    if not todo_idx:
        return stats
    if film == "auto":
        from . import film_context
        film = film_context.for_stage(rows, pv, model, label="[simple-review]")
    if film is not None:            # chế độ window: thống kê y hệt trước (không thêm khoá)
        stats["context"] = film.mode
        stats["prefix_tokens"] = film.est_tokens
        if film.mode == "chapters":
            stats["chapters"] = len(film.chapters)
    from . import film_context as _fc
    batch = int(batch) if batch else _fc.lot_size(model, film, len(todo_idx))
    ctx, workers = cfg.ctx(), cfg.workers_for(model)
    lock = threading.Lock()
    done_pos: set[int] = set()      # vị trí câu đã được soát trong lượt gọi này

    def _do(job: dict, step: str) -> int:
        if stop_check and stop_check():
            raise RuntimeError("stopped by user")
        lot = [rows[p] for p in job["pos"]]
        want = {int(r["i"]) for r in lot}
        ch = job.get("ch")
        system, user = build_prompt(lot, job["before"], job["after"], pv, film=ch, lang=getattr(store, "lang", "vi"))
        try:
            res = call_llm(system, user, want, model=model, stop_check=stop_check, label="[simple-review]",
                           pair_sink=pair_sink, prefix=ch.text if ch is not None else None)
        except Exception as e:  # noqa: BLE001
            if "stopped by user" in str(e).lower():
                raise
            # 2026-11-29: lô bị CỤT (vượt trần output của dịch vụ — JSON dở / fence mở) → chia đôi chạy lại NGAY
            # (trước: đợi lượt thử lại cuối, tuần tự). Tối đa 2 lần chia (lô ¼) để không lặp vô hạn.
            if _is_truncated(e) and len(job["pos"]) >= 8 and job.get("split", 0) < 2:
                half = (len(job["pos"]) + 1) // 2
                subs = _fc.make_jobs(rows, list(job["pos"]), half, ctx, film)
                print(f"[simple-review] lô {job['k']} ({len(job['pos'])} câu) bị cụt — chia {len(subs)} lô ≤{half}",
                      flush=True)
                tot = 0
                for sj in subs:
                    sj["split"] = job.get("split", 0) + 1
                    sj["k"] = f"{job['k']}.{sj['k']}"
                    n_sub = _do(sj, step)
                    if n_sub < 0:
                        return -1
                    tot += n_sub
                return tot
            with lock:
                for r in lot:
                    store.note(step, r.get("i"), f"lô lỗi: {str(e)[:160]}")
            print(f"[simple-review] lô {job['k']} lỗi ({type(e).__name__}: {str(e)[:160]}) — giữ chưa rv",
                  flush=True)
            return -1
        with lock:
            n = apply_result(store, rows, job, res, step, done_pos)
            store.write()
        return n

    jobs = _fc.make_jobs(rows, todo_idx, batch, ctx, film)
    stats["lots"] = len(jobs)
    print(f"[simple-review] model={model} · {stats.get('context', 'window')} · {len(todo_idx)} câu · {len(jobs)} lô × ≤{batch} · "
          f"ctx ±{ctx} · "
          f"workers={min(workers, len(jobs))}", flush=True)
    failed: list[dict] = []
    done_n = 0

    def _run(batch_jobs: list[dict]) -> None:
        nonlocal done_n
        if not batch_jobs:
            return
        if workers <= 1 or len(batch_jobs) <= 1:
            for j in batch_jobs:
                if _do(j, "review") < 0:
                    failed.append(j)
                done_n += 1
                if progress:
                    progress(f"review lô {done_n}/{len(jobs)}")
            return
        with ThreadPoolExecutor(max_workers=min(workers, len(batch_jobs)), thread_name_prefix="simple-rv") as ex:
            futs = {ex.submit(_do, j, "review"): j for j in batch_jobs}
            for f in as_completed(futs):
                if f.result() < 0:
                    failed.append(futs[f])
                done_n += 1
                if progress:
                    progress(f"review lô {done_n}/{len(jobs)}")

    if film is not None and workers > 1 and len(jobs) > len(film.chapters):
        # làm nóng cache: lô ĐẦU của mỗi chương chạy trước (phần đầu được nhà cung cấp lưu), rồi mới gửi đồng loạt
        seen_ch: set[int] = set()
        warm = []
        for j in jobs:
            if j["ch"].idx not in seen_ch:
                seen_ch.add(j["ch"].idx)
                warm.append(j)
        print(f"[simple-review] làm nóng cache: {len(warm)} lô đầu chương trước, rồi {len(jobs) - len(warm)} lô "
              f"song song", flush=True)
        _run(warm)
        _run([j for j in jobs if j not in warm])
    else:
        _run(jobs)
    # lượt thử lại: câu còn chưa rv (lô lỗi hoặc LLM bỏ sót) — lô ½, tuần tự
    stats["n_fail_lots"] = len(failed)
    left_idx = [p for p in todo_idx if p not in done_pos]
    if left_idx:
        small = max(4, batch // 2)
        retry = _fc.make_jobs(rows, left_idx, small, ctx, film)
        print(f"[simple-review] thử lại {len(left_idx)} câu chưa soát được ({len(retry)} lô × ≤{small}, tuần tự)",
              flush=True)
        for j in retry:
            _do(j, "review-retry")
    stats["n_left"] = sum(1 for p in todo_idx if p not in done_pos)
    stats["n_ok"] = len(todo_idx) - stats["n_left"]
    return stats
