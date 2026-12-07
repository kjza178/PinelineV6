"""aurora_two_file_test.py — kiểm Aurora đã vá: upload 2 file RỜI (ZH + VI) cùng 1 account, chat đọc được CẢ HAI.

    python scripts\\aurora_two_file_test.py                 # mẫu 8 câu có sẵn lỗi biết trước
    python scripts\\aurora_two_file_test.py --model gpt-6-mini
    python scripts\\aurora_two_file_test.py --zh sub.zh.srt --vi sub.vi.srt   # 2 file thật
    python scripts\\aurora_two_file_test.py --merged         # so sánh: cách gộp 1 file INDEX/ZH/VI

Các bước (cách 2 file):
  1. upload sub.zh.srt (không ghim) → account A
  2. upload sub.vi.srt KÈM X-Aurora-Account-Id: A → phải trả lại đúng A (Aurora chưa vá: ra account khác → TRƯỢT)
  3. chat với CẢ 2 file_id + X-Aurora-Account-Id: A → trả {"changes": [...]} câu cần sửa
Kết luận PASS khi: 2 account trùng nhau + chat đọc được cả 2 file + có câu sửa hợp lệ (mẫu có sẵn: phải bắt được các
lỗi đã cài). Không in token / key. Ghi kết quả scratch\\aurora_two_file_<giờ>.txt.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# mẫu: (zh, vi nháp có lỗi đã cài, lỗi mong bắt) — i = số thứ tự 1..N
SAMPLE = [
    ("好好休息吧。", "Nghỉ ngơi tốt đi.", ""),
    ("SSS级修炼速度万倍，", "Tốc độ 修炼 cấp SSS gấp vạn lần,", "chữ Hán sót"),
    ("剑股份就交给我来守。", "Cổ phần kiếm cứ giao cho tôi giữ.", "ASR 剑股份 → Kiếm Các"),
    ("丁一，你真的突破五十境了？", "Dinh Nhất, cậu thật sự đột phá năm mươi cảnh rồi sao?", "họ 丁 = Đinh"),
    ("快拿破账单出来救人！", "Mau lấy hóa đơn rách ra cứu người!", "ASR 破账单 → Phá Chướng Đan"),
    ("今天天气不错。", "Hôm nay thời tiết đẹp.", ""),
    ("我们走吧。", "Chúng ta đi thôi.", ""),
    ("师父，徒儿回来了。", "Sư phụ, đồ nhi đã về.", ""),
]
EXPECT = {i + 1 for i, (_, _, why) in enumerate(SAMPLE) if why}

_LOG: list[str] = []


def out(s: str = "") -> None:
    print(s, flush=True)
    _LOG.append(s)


def srt(texts: list[str]) -> str:
    def ts(k):
        return f"00:00:{k:02d},000"
    return "\n\n".join(f"{n}\n{ts(n - 1)} --> {ts(n)}\n{t}" for n, t in enumerate(texts, 1)) + "\n"


PROMPT_2 = """Bạn là chuyên gia biên dịch phim Trung → Việt. Có 2 file đính kèm cùng số câu, cùng số thứ tự:
`sub.zh.srt` (gốc tiếng Trung) và `sub.vi.srt` (bản dịch nháp tiếng Việt). Đối chiếu từng câu.
Sửa khi: dịch sai / thiếu ý; lỗi đồng âm nhận dạng giọng nói tiếng Trung; còn sót chữ Hán; tên riêng sai (họ 丁 là Đinh).
Câu đã ổn: KHÔNG đụng. Giữ số viết bằng chữ.
Trước hết cho biết bạn đọc được những file nào. Rồi chỉ trả JSON:
{"files_read": ["tên file đọc được"], "changes": [{"i": số thứ tự, "vi": "câu mới", "why": "lý do ngắn"}]}
— chỉ các câu cần sửa; không câu nào → "changes": []."""

PROMPT_1 = """Bạn là chuyên gia biên dịch phim Trung → Việt. File đính kèm: mỗi dòng «INDEX<TAB>ZH<TAB>VI» (dòng đầu là
tiêu đề). Đối chiếu từng câu. Sửa khi: dịch sai / thiếu ý; lỗi đồng âm nhận dạng giọng nói tiếng Trung; còn sót chữ Hán;
tên riêng sai (họ 丁 là Đinh). Câu đã ổn: KHÔNG đụng. Giữ số viết bằng chữ.
Chỉ trả JSON: {"files_read": ["tên file"], "changes": [{"i": INDEX, "vi": "câu mới", "why": "lý do ngắn"}]}"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="")
    ap.add_argument("--zh")
    ap.add_argument("--vi")
    ap.add_argument("--merged", action="store_true", help="thử cách gộp 1 file để so sánh")
    a = ap.parse_args()
    from engines import llm
    from engines.translate_simple import diff_review as dr

    if a.zh and a.vi:
        zh_t, vi_t = Path(a.zh).read_text(encoding="utf-8-sig"), Path(a.vi).read_text(encoding="utf-8-sig")
        zh_l, vi_l = dr_texts(zh_t), dr_texts(vi_t)
        expect = None
    else:
        zh_l, vi_l = [z for z, _, _ in SAMPLE], [v for _, v, _ in SAMPLE]
        expect = EXPECT
    if len(zh_l) != len(vi_l):
        out(f"LỖI: số câu ZH {len(zh_l)} ≠ VI {len(vi_l)}")
        return 2
    out(f"=== Aurora 2-file test — {time.strftime('%Y-%m-%d %H:%M:%S')} — {len(vi_l)} câu — "
        f"{'gộp 1 file' if a.merged else '2 file rời'} — model={a.model or '(mặc định Aurora)'} ===")
    verdict = True
    with tempfile.TemporaryDirectory(prefix="aurora2f_") as td:
        td = Path(td)
        t0 = time.time()
        try:
            if a.merged:
                f = td / "sub_zh_vi.txt"
                f.write_text(dr.tsv([{"zh": z, "vi": v} for z, v in zip(zh_l, vi_l)]), encoding="utf-8")
                up = llm.aurora_upload_file(f)
                out(f"[UPLOAD] {f.name} → {up['id']} acc={up.get('account_id') or '(không trả)'} ({time.time() - t0:.1f}s)")
                fids, acct, base, prompt = [up["id"]], up.get("account_id") or "", up.get("base"), PROMPT_1
            else:
                fz, fv = td / "sub.zh.srt", td / "sub.vi.srt"
                fz.write_text(srt(zh_l), encoding="utf-8")
                fv.write_text(srt(vi_l), encoding="utf-8")
                u1 = llm.aurora_upload_file(fz)
                acc1 = u1.get("account_id") or ""
                out(f"[UPLOAD 1] sub.zh.srt → {u1['id']} acc={acc1 or '(không trả)'} ({time.time() - t0:.1f}s)")
                if not acc1:
                    out("TRƯỢT: Aurora không trả account_id ở lần upload 1 — không ghim được lần 2")
                    return 1
                t1 = time.time()
                u2 = llm.aurora_upload_file(fv, account_id=acc1)
                acc2 = u2.get("account_id") or ""
                same = acc2 == acc1
                out(f"[UPLOAD 2] sub.vi.srt (ghim {acc1[:8]}…) → {u2['id']} acc={acc2 or '(không trả)'} "
                    f"({time.time() - t1:.1f}s) → {'CÙNG account ✔' if same else 'KHÁC account ✘'}")
                if not same:
                    out("TRƯỢT: /v1/files vẫn bỏ qua X-Aurora-Account-Id (Aurora chưa vá / chưa restart Aurora)")
                    verdict = False
                fids, acct, base, prompt = [u1["id"], u2["id"]], acc1, u1.get("base"), PROMPT_2
        except Exception as e:  # noqa: BLE001
            out(f"TRƯỢT: upload lỗi: {type(e).__name__}: {e}")
            return 1
        t2 = time.time()
        try:
            text = llm.chatgpt_chat_with_file(fids, prompt, model=a.model or None, json_mode=True, base=base,
                                              account_id=acct, max_tokens=4000)
        except Exception as e:  # noqa: BLE001
            out(f"TRƯỢT: chat lỗi ({time.time() - t2:.1f}s): {type(e).__name__}: {e}")
            return 1
        out(f"[CHAT] {time.time() - t2:.1f}s")
        out("[RAW] " + text[:3000])
    try:
        obj = dr.parse_json(text)
        files_read = obj.get("files_read") if isinstance(obj, dict) else None
        data = dr.parse_changes(text)
    except ValueError as e:
        out(f"TRƯỢT: không đọc được JSON: {e}")
        return 1
    changes, dropped = dr.validate(data, len(vi_l), vi_l)
    out(f"[FILES_READ] {files_read}")
    out(f"[CHANGES] {len(changes)} hợp lệ, loại {len(dropped)}")
    for c in changes:
        out(f"  #{c['i']}: {vi_l[c['i'] - 1]}  →  {c['vi']}   ({c.get('why')})")
    if dropped:
        out(f"  loại: {dropped}")
    if not changes:
        out("TRƯỢT: không có câu sửa nào (dấu hiệu chat chỉ đọc được 1 file)")
        verdict = False
    if expect is not None:
        got = {c["i"] for c in changes}
        miss = sorted(expect - got)
        out(f"[LỖI CÀI SẴN] bắt được {len(expect & got)}/{len(expect)}" + (f", sót {miss}" if miss else ""))
        if len(expect & got) < len(expect) - 1:
            verdict = False
    out(f"=== KẾT LUẬN: {'PASS' if verdict else 'TRƯỢT'} ===")
    dst = ROOT / "scratch" / f"aurora_two_file_{time.strftime('%Y%m%d_%H%M%S')}.txt"
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text("\n".join(_LOG) + "\n", encoding="utf-8")
        print(f"Đã ghi {dst}")
    except OSError as e:
        print(f"Không ghi được file kết quả: {e}")
    return 0 if verdict else 1


def dr_texts(text: str) -> list[str]:
    from engines.translate_simple import agy_bridge
    return agy_bridge._parse_srt_texts(text)


if __name__ == "__main__":
    raise SystemExit(main())
