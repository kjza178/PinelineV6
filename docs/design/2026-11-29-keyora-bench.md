# Đo thực tế relay Keyora (2026-11-29) — cỡ lô / trần output / suy nghĩ

Đường đo: đúng prompt soát & dịch của `engines/translate_simple` (`stage_review.build_prompt` + `parse_lines`), plan
tiên hiệp 3 nhân vật, câu thoại DÀI (~25–35 chữ Hán), gọi không stream, `response_format=json_object`, temperature 0.3.
Model của relay: `deepseek-v4.1-flash`, `glm-5.3-flash`. (Script đo ở ngoài repo; key không lưu.)

## deepseek-v4.1-flash (không suy nghĩ)
| Lô | 8192 | 16384 | 32768 |
|---|---|---|---|
| 50 | ✅ 4,7k tok · 25 s | ✅ | |
| 80 | ✅ 7,6k · 40 s | ✅ | |
| 100 | ❌ cụt (length) | ✅ 9,2k · 48 s | |
| 120 | ❌ cụt | ✅ 11k · 55 s | |
| 150 | ❌ cụt | ✅ 13,6k · 70 s | |
| 200 | ❌ cụt | ❌ cụt | ⚠ 1 lần trả rác 8 token (relay) |
| 250 | | | ✅ 19,3k · 88 s |
| 300 | | | ✅ 22,8k · 102 s |
≈ 75–90 token output / câu. 8192 là trần do Pineline gửi, không phải của relay.

## glm-5.3-flash
- **Mặc định SUY NGHĨ rất dài**: 20 câu đốt hết 16384 token, `content` rỗng (`finish_reason=length`).
- `thinking: {"type":"disabled"}` → vẫn nghĩ (17k ký tự) · `enable_thinking: false` → vẫn nghĩ (34k) ·
  `reasoning_effort: "none"` → vẫn nghĩ (27k) · `"minimal"` → cụt · **`reasoning_effort: "low"` → gần như không nghĩ**.
- Với `low` (3 lần lặp lô 20: 1,3–1,7k tok, ổn định):

| Lô | 16384 | 32768 |
|---|---|---|
| 50 | ✅ 3,4k · 16 s | ✅ |
| 80 | ✅ 5,9k · 27 s | ✅ |
| 100 | ✅ 7,8k · 35 s | ✅ |
| 150 | ✅ 11,1k · 48 s | ✅ |
| 200 | ✅ 14,8k · 58 s | ✅ 14,9k · 58 s |
≈ 74 token / câu.

## Cài đặt đề xuất (Cài đặt → AI dịch → nhà cung cấp Keyora)
| | Trần output | Lô tối đa | Suy nghĩ |
|---|---|---|---|
| deepseek-v4.1-flash | 32768 | 150 | mặc định |
| glm-5.3-flash | 16384 | 150 | **low** (bắt buộc) |
Lô thực tế = min(câu cần dịch ÷ số request song song, «Lô tối đa», (trần − 600) ÷ 90). Lô cụt → tự chia đôi;
phản hồi rác ngắn → thử lại lô.
