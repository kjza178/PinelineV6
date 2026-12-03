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
