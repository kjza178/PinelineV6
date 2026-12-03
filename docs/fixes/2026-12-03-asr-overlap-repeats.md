# 2026-12-03 — Bản dịch trùng / lặp câu rất nhiều

## Triệu chứng
sub.vi.srt (job 125 phút, 3 074 câu): ~315 câu (10 %) lặp câu kề; 280 câu dài < 0.35 s (vd «Trong khu chung cư này»
0.075 s). Ảnh tab Lời thoại: chính câu ZH đã lặp (「这座小区里」「副样子，」 rồi 「这座小区里可能住着…」) → lỗi ở ASR.

## Nguyên nhân
`fun_asr_nano._vad_slice_asr`: mỗi đoạn VAD được ASR kèm đệm (ASR_VAD_PAD_S 0.35) + chồng lấn (ASR_VAD_OVERLAP_S 0.5)
để có ngữ cảnh; timing lấy theo VAD gốc nhưng CHỮ trong vùng đệm vẫn được nhận dạng → xuất hiện ở cả 2 đoạn kề. Chỉ có
luật bỏ câu trùng Y HỆT câu liền trước. Sau đó Qwen3-ForcedAligner (nano_fa) không tìm được tiếng cho chữ thừa → ép
câu còn ~0.07 s và làm trôi mốc câu bên cạnh (_assign_times chia chữ tuần tự).

## Sửa
- `engines/asr/overlap_dedupe.py` (hàm thuần): trong cửa sổ ≤ 1 s, so với 2 câu giữ gần nhất:
  bỏ câu nằm trong câu kề (nguyên văn; hoặc ≥ 4 chữ, ngắn ≤ 75 % câu kia, khối khớp liền ≥ 80 %); câu kề trước là mảnh
  của câu này → bỏ mảnh, câu này nhận mốc đầu sớm hơn; đuôi câu trước = đầu câu này (≥ 3 chữ) → cắt phần trùng.
  Mảnh 2–3 chữ chỉ bỏ khi < 0.5 s (giữ câu đáp thật «来了」「好的」).
- Gọi ở `fun_asr_nano._vad_slice_asr` (job mới) và `nano_fa_asr.run_nano_fa` trước ForcedAlign (cả asr.fun_nano.json cũ).
- `translate_simple.pipeline._mark_dup`: lưới cho job ASR cũ / engine khác — câu lặp → vi «…», junk/dup/skip_tts (giữ
  slot, không TTS); câu chưa soát có đầu trùng → cắt zh trước khi dịch. `_write_outputs` không đưa câu «…» lên phụ đề.

## Job cũ
- Nhanh: «Dịch lại» (force) → lưới ở bước dịch bỏ câu lặp.
- Sạch nhất (mốc đúng hơn): chạy lại ASR (Nano dùng lại, chỉ căn mốc lại) rồi «Dịch lại» — script đổi số câu nên phải dịch lại.

## Recheck
- tests/test_asr_overlap_dedupe.py (ví dụ thật từ ảnh + câu đáp thật không bị bỏ + lưới bước dịch) — Pass.
- Toàn bộ test — Pass (cloud). Windows: chờ user chạy lại 1 job.
