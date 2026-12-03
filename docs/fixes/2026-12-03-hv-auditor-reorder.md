# hv_auditor làm hỏng thuật ngữ đảo trật tự: 镇鬼局 «Cục Trấn Quỷ» → «Cục Quỷ Quỷ»

- **Date:** 2026-12-03
- **Job / khu vực:** `82ee20a16de6` (V2) · `hv_auditor.align_pairs` / `enforce_char_consistency` (V2 `hv_auditor.py`, V6 `engines/hv_auditor.py`)
- **Status:** fixed (cloud: tái hiện + test) — chờ kiểm trên máy thật

## Triệu chứng
Cả phim dịch 镇鬼局 thành «Cục Quỷ Quỷ». `glossary.json` của job: `{"zh": "镇鬼局", "vi": "Cục Quỷ Quỷ", "hv_warn": true}`, trong khi
`summary` của CHÍNH plan đó viết đúng «Cục Trấn Quỷ». `_meta.hv_auditor`: `n_fixed=1, n_consistency=1`.

## Root cause
Không phải AI. Plan (ds/deepseek-v4.1-flash) trả đúng «Cục Trấn Quỷ». Bộ kiểm Hán-Việt ghép chữ↔âm THEO VỊ TRÍ:
镇↔Cục, 鬼↔Trấn, 局↔Quỷ (tiếng Việt đảo trật tự). `enforce_char_consistency` thấy 鬼 có âm «Trấn» khác các thuật ngữ khác
(鬼印 Quỷ Ấn, 鬼兵 Quỷ Binh…) → «sửa» âm thứ 2 thành «Quỷ» → «Cục Quỷ Quỷ». Bước soát làm ĐÚNG luật «thuật ngữ đúng chữ VI
trong bảng» → cả phim theo thuật ngữ hỏng; bộ kiểm/sửa không có gì để bắt (bảng là chuẩn).
Phụ: nhánh dư 1 âm cũ luôn bỏ âm tiết ĐẦU (vòng lặp `return` ngay lần đầu).

## Evidence
Tái hiện bằng glossary thật + âm Unihan của 镇/鬼/局: `consistency: [{zh: 镇鬼局, ch: 鬼, before: Cục Trấn Quỷ, after: Cục Quỷ Quỷ}]`,
`checked=38 fixed=1 consistency=1` — khớp `_meta.hv_auditor` của job.

## Fix
`align_pairs` ghép theo ÂM ĐỌC trước: mọi chữ biết âm khớp đúng chỗ → theo vị trí như cũ (vẫn bắt bẫy 逆→Nghị); khớp đủ
nhưng đảo chỗ → ghép theo âm; đảo chỗ mà còn chữ chưa rõ âm → không ghép (không đoán, không sửa). Test
`tests/test_hv_auditor_reorder.py`.

## Recheck
1. `python -m pytest -q tests/test_hv_auditor_reorder.py` → 2 passed.
2. Job 82ee: sửa tay glossary.json `镇鬼局` → «Cục Trấn Quỷ» (bỏ `hv_warn`) — hoặc xoá glossary.json để lập lại plan — rồi «Dịch lại».
3. **Pass nếu:** `_meta.hv_auditor.n_consistency` = 0 với thuật ngữ đảo trật tự; phụ đề ra «Cục Trấn Quỷ».
4. **Fail nếu:** glossary mới vẫn có âm lặp kiểu «X Quỷ Quỷ».

## Liên quan
- Cờ `dupword` (docs/fixes/2026-12-03-asr-overlap-repeats.md, Bổ sung 2) = lưới bắt kiểu lỗi này ở bước kiểm.
- Bảng bộ (series_glossary) cũng qua `audit_and_fix_plan` → bộ đã học «Cục Quỷ Quỷ» thì sửa cả bảng bộ.
- **Restart** :8801 (V2) / :8806 (V6).

## Bổ sung — tên Nhật + tên trong summary (2026-12-03)
- Glossary job 82ee: 坂本 «Bản Bản» (sai cả âm HV: 坂 = phản), 山口 «Sơn Khẩu», 村上 «Thôn Thượng» — nhân vật Nhật (role
  «Nhật Bản», alias `坂本くん`). `fix_foreign_names`: họ Nhật quen + có dấu hiệu Nhật → romaji (Sakamoto / Yamaguchi /
  Murakami), giữ bản cũ ở `vi_hv`, đổi theo trong cặp xưng hô. Không dấu hiệu Nhật (林, 山口 thợ mỏ…) → giữ.
- `summary` gọi nhân vật chính «Dương Viễn» trong khi bảng 姚远 = «Diêu Viễn» (summary được đưa vào prompt soát ở V2) →
  `sync_summary_names` sửa theo bảng khi chỉ khác đúng 1 âm là HỌ (không đụng «Nhật Bản»…).
- Ghi `_meta.name_fixes`. Chính sách romaji là đề xuất — user có thể chọn Hán-Việt đúng âm thay thế.
- Test: tests/test_hv_auditor_reorder.py (3).

## Bổ sung 2 — siết bất biến: Unihan thiếu âm + chặn consistency tạo âm lặp (2026-12-03)
**Lỗ còn lại:** `align_pairs` vẫn có đường ghép THEO VỊ TRÍ khi có chữ chưa rõ âm (Unihan thiếu, vd chữ giản thể 镇).
Ghép vị trí lúc đó là đoán → `enforce_char_consistency` vẫn có thể «sửa» sai và tạo lại «Cục Quỷ Quỷ».

**Fix — hai lớp, độc lập với cách ghép:**
1. `_alignment_trusted(zh, vi, pairs, ch)` — chỉ cho «sửa cho nhất quán» chữ `ch` khi MỌI chữ khác trong mục đều có âm
   Unihan và khớp đúng âm của mình (ghép đã kiểm, không đoán), âm đang gán cho `ch` không phải âm của chữ khác trong mục,
   và có ≥ 1 mốc (trừ mục 1 chữ). Không đạt → không sửa, gắn `hv_suspect`, ghi `action=suspect_untrusted_align`.
2. `_creates_dup(zh, before, after)` — lưới cuối: bản sửa làm TĂNG số âm tiết lặp trong khi chữ Hán không lặp → bỏ sửa,
   gắn `hv_suspect`, ghi `action=reject_dup`. Áp cho cả `enforce_char_consistency` và `audit_entry` (bẫy 逆→Nghịch:
   `issues += {rejected_dup: true}`, `fixed_vi=None`). Chữ Hán tự lặp (哈哈) → âm lặp hợp lệ.
- `_meta.hv_auditor.n_consistency` giờ chỉ đếm lần sửa THẬT; thêm `n_cons_blocked` (số lần bị chặn bởi 1 hoặc 2).
- Mục bị chặn vẫn giữ nguyên `vi` của plan → AI/người xem lại qua cờ `hv_suspect`, không bị máy ghi đè.

**Test:** tests/test_hv_auditor_reorder.py thêm 6 (tổng 9) — mô phỏng đường fallback vị trí (monkeypatch `align_pairs`),
thiếu âm 镇, đủ âm nhưng ghép sai, lưới chặn âm lặp, `audit_entry` từ chối bản sửa lặp, đếm meta. 6 test mới FAIL trên code
cũ, PASS sau sửa. Chạy lại glossary thật job 82ee (có/không 镇 trong Unihan) → 镇鬼局 vẫn «Cục Trấn Quỷ», `n_consistency=0`.

**Recheck trên máy:** sau «Dịch lại», `_meta.hv_auditor.n_cons_blocked` > 0 là bình thường (chỉ là cảnh báo); Fail nếu
glossary có mục mới dạng «X Y Y» mà chữ Hán không lặp.

## Bổ sung 3 — dữ liệu Unihan thật + chữ giản thể + không đè bằng âm Nôm (2026-12-03)
Chạy glossary job 82ee với `kVietnamese.json` thật của máy (8.306 chữ): **镇 không có** (chỉ 鎮 = trấn); 42 chữ trong
glossary không tra được — gần như toàn chữ GIẢN thể (镇 阵 陈 赵 杀 话 锁…). File còn nhiều âm Nôm/1 âm: 子 = «tí», 種 = «chõng»,
坂 = «phẳng».
1. **Lấp âm chữ giản thể:** `_fill_from_traditional` — chữ giản thể chưa có âm → mượn (hợp) âm các chữ phồn thể tương ứng,
   theo `data/unihan/simp2trad.json` (OpenCC STCharacters, Apache-2.0). Chỉ lấp chỗ trống, không đè. +~1.000 chữ;
   glossary 82ee còn thiếu 17 chữ (thiếu cả bản phồn trong kVietnamese: 秦 者 这…).
2. **Không đè bằng âm Unihan «trần trụi»:** `enforce_char_consistency` chỉ chuẩn hoá về âm Unihan khi âm đó ĐÃ được mục khác
   trong glossary dùng; trước đây chữ 1 âm (子 → tí) sẽ ép «Tử» → «Tí».
3. **Cờ `hv_review` thay `hv_suspect` cho mục bị chặn sửa:** `series_glossary` XOÁ mục `hv_suspect` khỏi bảng bộ — mục bị
   chặn (ghép không tin được / tạo âm lặp / không có âm chuẩn trong glossary) vẫn là bản plan gốc nên phải GIỮ. `audit_entry`
   từ chối bản sửa lặp → `warn` (không `suspect`).
4. V6: `data/unihan/kVietnamese.json` đưa vào repo (T17 — trước đó V6 chỉ có 23 âm dự phòng, gần như không kiểm gì).
- Kết quả glossary 82ee (dữ liệu thật): «Cục Trấn Quỷ» giữ; `n_consistency=0`; bảng bộ giữ 39/39 thuật ngữ. Glossary đã hỏng
  «Cục Quỷ Quỷ» chỉ được `hv_warn` (không đoán được âm nào sai) → vẫn cần sửa tay / xoá glossary + lưới `dupword` ở bước dịch.
- Test: tests/test_hv_auditor_reorder.py → 13.
