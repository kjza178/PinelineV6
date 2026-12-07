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

## Bổ sung — đo trên ASR thật (job 82ee20a16de6, tạo bởi V2)

`asr.fun_nano.json` 3081 câu → 2842 câu: bỏ 182 câu lặp/mảnh, **gộp** 57 cặp «đuôi câu trước = đầu câu sau».
- Đổi cách xử lý cặp trùng đuôi/đầu: trước CẮT đầu câu sau (còn mẩu lẻ «级还用研究？», «开始，»), nay GỘP vào câu
  trước (bỏ dấu cuối câu trước + phần còn lại; hết = hết câu sau) — câu trước gần như luôn là mảnh Nano cắt cụt ở
  mép đoạn: «从今天。»+«从今天开始，» → «从今天开始，»; «您必是首次突破的那批突破3S。»+«…3S级还用研究？» →
  «您必是首次突破的那批突破3S级还用研究？».
- Chạy lặp tới khi không còn gì đổi (≤ 3 lượt): gộp xong lộ thêm cặp lặp mới (lượt 2 bắt thêm 9 bỏ + 12 gộp).
- Còn sót (cố ý): câu kề diễn đạt lại («初步推断鬼种已经达到。» / «初步推断鬼众已经达到了A级。»), lặp nguyên văn cách
  > 1 s — có thể là thoại thật (nhân vật nhắc lại).
- Recheck: Pass ở cloud (tests/test_asr_overlap_dedupe.py 7 test + suite đầy đủ). Chờ chạy lại ASR job thật trên V6.

## Bổ sung 2 — lặp TRONG câu + cờ «từ lặp» bản dịch (2026-12-03, sau đánh giá của user)
- `collapse_loops`: một vế / cụm ≥ 2 chữ lặp liền **≥ 4 lần** trong 1 câu = ASR lặp vòng → giữ 1 lần. Đo job 82ee…:
  60 câu có lặp trong câu, gần hết là thoại thật («全是鬼印，全是鬼印» 2–2.9 s, «警告警告», «一根一根», «哈哈哈哈») →
  KHÔNG đụng; chỉ 1 câu bị gộp: «我给你带了，带了，带了，带了，带了，带了。» → «我给你带了，带了。».
- Cờ mới `dupword` ở bước kiểm (validate): bản dịch có từ lặp liền («Cục Quỷ Quỷ» cho 镇鬼局) mà câu gốc không lặp
  chữ nào → bước sửa dịch lại câu đó (lý do kèm gợi ý thuật ngữ). Bỏ qua láy tự nhiên («từ từ», «dần dần», «đi đi»…).
- Không làm: tự gộp chặt hơn theo dấu hiệu «câu trước bị cụt» (đổi lại sót nhiều hơn — theo dõi job thật trước);
  dời mốc ở bước dịch cho job cũ (sửa mốc an toàn là chạy lại ASR — chỉ tốn bước căn mốc).
- Test: tests/test_asr_overlap_dedupe.py 9.
