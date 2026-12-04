# 2026-12-02 — Render xong âm thanh bị rè: điều tra sâu (đo từng bước)

## Triệu chứng
Video render xong nghe rè/vỡ ở chỗ thoại; giọng Việt vẫn nhỏ so với nền. Báo trên V2 (:8801). Phân tích ban đầu
(ở máy V2): dub đỉnh ~−0.9 dBFS + acompressor makeup 1.12 + loudnorm tăng ~+5.5 dB → alimiter −1.5 dBTP cắt cứng.

## Cách điều tra
Dựng lại đúng chuỗi trộn bằng `engines.render._build_audio_filter` (chế độ mặc định `duck_bgm`) trên giọng thử
(bật âm 4 ms, phụ âm xuýt, mỗi câu chuẩn hoá y như `assemble._read_mono`) + nhạc nền + tiếng gốc, ffmpeg 6.1.
Đo: LUFS / đỉnh thật (ebur128), độ giảm của limiter theo khối 10 ms, méo sinh ra (phổ ngoài các tần gốc).

## Kết quả đo
| Bước | Kết quả | Ý nghĩa |
|---|---|---|
| Mix V6 (`mixed_audio.wav`) | −21.8 LUFS, đỉnh −1.2 dBFS; limiter chặn > 1 dB chỉ **0.24 %** thời gian | Bước mix KHÔNG gây rè, nhưng **nhỏ** |
| V2: loudnorm tăng thẳng +7.8 dB rồi alimiter 0.841 | đỉnh trước limiter **+6.6 dBFS**; limiter chặn > 1 dB **19.9 %**, > 3 dB **5.6 %**, tối đa 8 dB | **Xác nhận**: đây là nguồn rè chính ở V2 |
| Đỉnh thật sau limiter «−1.5 dBTP» | thực tế **−0.5 dBTP** (AAC 192k: −1.0 dBFS) | alimiter chặn đỉnh MẪU, không chặn đỉnh thật → dư 1 dB; YouTube nén lại càng dễ vỡ |
| Duck tiếng nền (sidechaincompress attack **5 ms**, ratio 12–14) | méo sinh ra trên nhạc nền **−14 dB**; nền bị điều biến theo CAO ĐỘ giọng −41 dB | **Phát hiện mới**: nền bị giật ~20 dB trong 5 ms mỗi âm tiết → «lụp bụp/rè» suốt lúc thoại (cả V2 lẫn V6) |
| Nén tốc độ câu (rubberband / atempo 1.3×) | 0/30 câu vượt 1.0, 0 mẫu cắt | Loại trừ |
| Resample clip | dùng soxr VHQ; **nếu thiếu soxr** → nội suy tuyến tính im lặng | Thiếu soxr = răng cưa → rè âm xuýt (trước không có log) |
| «Dub đỉnh −0.9 dBFS» | do `assemble._read_mono` chuẩn hoá MỖI câu lên RMS −15 dBFS rồi kẹp đỉnh 0.90 | Không phải VieNeu «hỏng sẵn» |

Gốc rễ: tỉ lệ đỉnh/độ to (PLR) của bản mix ~20 dB. Muốn −14 LUFS với đỉnh ≤ −1 dBTP thì PLR phải ≤ 13 dB →
**không thể đạt bằng cách tăng rồi limiter** mà không đè 6–8 dB (= rè). Phải làm giọng to hơn so với nền (duck/DUB_VOL)
và chỉ tăng loudnorm tới mức limiter chặn ≤ 1 dB.

## Sửa (V6)
1. `engines/render.py`: `DUCK_SC = sidechaincompress=threshold=0.02:ratio=8:attack=25:release=350:knee=6` cho `duck`
   và `duck_bgm`; tiếng động `sfx_lib` attack 5 → 20 ms + knee 4. Độ sâu duck gần như cũ (nền giảm TB −19.5 dB; cũ −18.7 / −20.7)
   nhưng méo −14 → **−20 dB**, điều biến theo cao độ −41 → **−50 dB**. Chữ ký mix đổi → job render lại sẽ trộn lại.
2. `engines/assemble.py`: thiếu soxr → in CẢNH BÁO một lần (trước nuốt im lặng).
3. `scripts/audio_diag.py <thư mục job>`: đo dub_fit → mixed_audio → output*.mp4 (LUFS, dBTP, mẫu cắt cứng, đỉnh phẳng,
   «% đỉnh dồn sát trần» = limiter đè; sạch ≈ 2–3 %, limiter chặn 3–8 dB ≈ 22–25 %), in mốc giây nên nghe và
   **bước đầu tiên sinh rè**. Chạy được cho job V2/V4/V5/V6 (chỉ đọc).

4. **Loudnorm giới hạn theo đỉnh** (`engines/loudness.py`, gọi trong `render._ensure_mixed_audio` sau pass1 trộn):
   `gain = min(−14 − I, trần_mẫu + MAX_GR − đỉnh_p99.9)`, trần_mẫu = TP − 1 dB (alimiter chặn đỉnh mẫu), kẹp −6…+10 dB.
   Ghi `loudness.json` trong job (đo + quyết định); log `[render] độ to … → gain … · GIỚI HẠN THEO ĐỈNH …` khi bị chặn.
   Khoá: `RENDER_LOUDNORM` (1), `RENDER_LOUDNORM_I` (−14), `RENDER_LOUDNORM_TP` (−1.5), `RENDER_LOUDNORM_MAX_GR` (1.0, 0–3).
   Đổi khoá → chữ ký bản trộn đổi → trộn lại. Đo trên tín hiệu thử: kiểu cũ (tăng thẳng) «sát trần» 23–27 %;
   kiểu mới 4–6 %, đỉnh thật −2.3 dBTP, không cắt — nhưng bản trộn đỉnh cao sẽ chỉ ~−21 LUFS (không ép to bằng limiter).
5. `scripts/audio_ab_test.bat <job>`: thử THỰC TẾ trên job thật — xuất 5 bản nghe cùng một đoạn nhiều thoại
   (0 thô · 1 kiểu V2 cũ · 2 mới · 3 mới MAX_GR=2 · 4 mới + nén giọng attack 3 ms) dạng .wav + .m4a vào
   `scratch\audio_ab\<job>\`, kèm report.txt (LUFS, đỉnh thật, «sát trần», cắt cứng, mốc nên nghe). Chỉ đọc job.
   Trên tín hiệu thử, bản 4 (nén giọng bắt nhanh) sạch nhất và to hơn bản 2 ~+1 dB — chờ nghe thật để chọn mặc định.

## Khuyên cho V2 (máy thật, phiên V2 đang sửa)
- Trần loudnorm nên theo ĐỈNH, không chỉ theo LUFS: `gain = min(target − I, (TP_đích − 1.0) − đỉnh_mẫu_bản_mix + 1.0)`
  (đo cùng lượt ebur128 `peak=true`) → limiter chỉ chặn ≤ ~1 dB; phần thiếu độ to để nhỏ hơn −14 còn hơn rè.
- Trần mẫu của limiter = TP_đích − 1 dB (vd −2.5 dBFS cho −1.5 dBTP) vì alimiter không chặn đỉnh thật.
- Áp DUCK_SC như trên.
- Kiểm bằng `python Z:\PinelineV6\scripts\audio_diag.py <job V2>` trước/sau.

## Kiểm
- tests/test_audio_diag.py: file sạch / bị limiter đè / cắt cứng phân biệt đúng; mono không bị hạ −3 dB; duck dùng DUCK_SC.
- tests/test_loudness.py: công thức gain (bị chặn theo đỉnh / không / kẹp / bỏ qua), khoá config, chuẩn hoá thật không vượt trần,
  audio_ab_test chọn đoạn nhiều thoại + chạy trọn trên job giả không ghi vào job.
- Recheck trên Windows: **Chờ** — `scripts\audio_ab_test.bat work\<job>` rồi nghe 1 ↔ 2 ↔ 4; và — render lại 1 job có rè (V6, chế độ duck_bgm) rồi `python scripts\audio_diag.py work\<job>`:
  `mixed_audio.wav` không cắt cứng, «đỉnh sát trần» < 5 %; nghe 3 mốc nó in ra. Pass/Fail: _chưa_.

## Bổ sung: đo trên giọng THẬT (V7.wav, user gửi) + khoá RENDER_VOICE_FX
Giọng: 24 kHz mono, −19.6 LUFS, đỉnh −5.8 dBFS (crest 13 dB), LRA **1.2 LU** (TTS rất đều), im lặng tuyệt đối giữa câu,
F0 ~238 Hz, rumble < 75 Hz −48 dB, xuýt 5–8 kHz −28 dB (giọng vốn tối/mềm), băng tần tới ~10.7 kHz.
Từng bước render làm gì với giọng này:
| Bước | Ảnh hưởng |
|---|---|
| resample 24→48 kHz | soxr: sạch (răng cưa −194 dB). Thiếu soxr (nội suy tuyến tính): răng cưa **−37 dB** — nghe được |
| `_read_mono` chuẩn hoá | +1.9 dB tuyến tính, đỉnh −3.9 dBFS — vô hại |
| highpass 75 Hz | phổ gần như không đổi (giọng không có rumble) nhưng đỉnh +1 dB (lệch pha) — không cần |
| treble −1.8 dB@6.5 kHz | xuýt −0.8, «không khí» −1.5 dB — làm tối thêm giọng vốn đã tối |
| acompressor | ép TB 2.5 dB (p90 4.4, tối đa 5.6) → trầm/thân −2.3/−2.8 dB so với xuýt = đổi chất giọng; độ to cuối còn **nhỏ hơn 0.6 LU** |
| Tổng `full` so với gốc (null test, đã bù âm lượng) | phần bị đổi **−6.4 dB** (rất lớn); `off`: −152 dB (y nguyên) |
Mix thử (giọng V7 lặp 60 s + nhạc, duck): mọi bản đều đạt −14.0 LUFS, đỉnh thật −2.4…−2.9 dBTP, không cắt —
giọng TTS thật có đỉnh thấp nên loudnorm giới hạn theo đỉnh vẫn đủ chỗ (bản `off` chỉ cần +2.0 dB).
→ Thêm khoá **`RENDER_VOICE_FX`**: `full` (mặc định, như cũ) · `light` (chỉ highpass 75) · `off` (không xử lý giọng —
ít ảnh hưởng nhất). `scripts/audio_ab_test` thêm bản `5_giong_nguyen` (= off) để nghe so với `2_moi`.

## Bổ sung 2: rè/vỡ «ở MỘT SỐ ĐOẠN» — có phải do ffmpeg?
Loại trừ / xác nhận từng nghi phạm cục bộ:
- **Mã hoá AAC (ffmpeg)**: không — audio mã hoá MỘT lần cho cả phim (`_run_chunked` chỉ chia khúc HÌNH), không có mối nối
  AAC giữa khúc. AAC 192k của ffmpeg không tạo rè; chỉ «vỡ» khi đầu vào đã bị limiter đè / đỉnh thật > 0 (đã xử lý ở trên).
- **Câu TTS lỗi ngay trong file câu** (rất có thể là thủ phạm): model gen quá to (cắt đỉnh) hoặc giọng nhám/méo ở vài câu.
  `clone_tts.fix_glitches` có sẵn bộ đo «nhám» nhưng KHÔNG ở đâu gọi → câu lỗi đi thẳng vào video.
- **Đầu/đuôi câu cụt**: V7.wav (user gửi) dừng giữa âm (10 ms cuối biên độ 0.25). Fade 6 ms của `_read_mono` quá ngắn → «tặc»
  ở ranh giới câu; câu runaway bị cắt trần (`assemble_fit`) thì MẤT luôn fade (cắt sau khi fade).
- Tiếng gốc hỏng (nguồn Hongguo) / `aresample async` bù timestamp: chỉ ảnh hưởng nền ở chế độ duck không có no_vocals.

Sửa:
- `assemble._edge_fades`: đầu/đuôi cụt (3 ms biên > 0.05) → fade 25 ms (6 ms nếu đã tắt dần); fade lại SAU khi cắt trần runaway.
- `scripts/audio_diag.py` soi TỪNG CÂU TTS: cắt đỉnh / nhám (ngưỡng như fix_glitches: max(0.06, 1.8×trung vị)) / đầu-đuôi
  cụt, in mốc giờ trong video + lời thoại; mốc «nên nghe» của các file kèm câu đang phát. Có câu cắt đỉnh/nhám → kết luận
  «Rè/vỡ từ TTS … không phải do ffmpeg» → đọc lại câu đó (nút «Đọc lại câu»).

## Bổ sung 3 (2026-12-03): bitrate AAC cuối
So với khuyến nghị YouTube (AAC-LC, 48 kHz, 384 kbps stereo): V6 chỉ lệch bitrate (128k khi video 2M / 192k). Nay
`RENDER_AUDIO_BITRATE` mặc định 384k qua `loudness.aac_args()` (thêm `-profile:a aac_low -ac 2`). Lưu ý: giọng TTS 24 kHz
chỉ có nội dung tới 12 kHz nên khác biệt 192k→384k nhỏ; 128k→384k thì rõ ở nhạc nền/SFX. Bitrate cao không sửa được
giọng/mix đã rè — nguyên nhân chính vẫn ở các mục trên. Không thêm `+faststart` (YouTube không cần; tốn thêm 1 lượt ghi file).
Recheck: test_loudness (khoá + encode thật ra aac/LC/48000/2) — Pass.
