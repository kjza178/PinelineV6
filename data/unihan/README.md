# data/unihan — âm Hán-Việt cho `engines/hv_auditor.py`

| File | Nguồn | Giấy phép |
|---|---|---|
| `kVietnamese.json` | Unicode Unihan, trường `kVietnamese` (chép từ máy dự án, 8.306 chữ) | Unicode License v3 (unicode.org/license.txt) |
| `simp2trad.json` | OpenCC `dictionary/STCharacters.txt` (gói `opencc-python-reimplemented` 0.1.7) — giản → phồn | Apache-2.0 |

- kVietnamese gần như chỉ có chữ **phồn thể** và nhiều âm **Nôm/1 âm** (子 = tí, 種 = chõng, 坂 = phẳng).
- Chữ giản thể chưa có âm → mượn (hợp) âm các chữ phồn thể tương ứng (`_fill_from_traditional`, chỉ lấp chỗ trống): +~1.000 chữ (镇 = trấn).
- Vì có âm Nôm, `enforce_char_consistency` chỉ chuẩn hoá về âm Unihan khi âm đó đã được mục khác trong glossary dùng.
- Tạo lại `simp2trad.json`: mỗi dòng `giản<TAB>phồn1 phồn2…` → `{giản: [phồn…]}` (bỏ phồn trùng chính nó).
