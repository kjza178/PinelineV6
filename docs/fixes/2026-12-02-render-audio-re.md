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

V6 hiện KHÔNG có bước loudnorm (V2 có từ 2026-11-13) → V6 không bị limiter đè nhưng ra ~−21 LUFS (nhỏ hơn V2 ~7 dB).

## Khuyên cho V2 (máy thật, phiên V2 đang sửa)
- Trần loudnorm nên theo ĐỈNH, không chỉ theo LUFS: `gain = min(target − I, (TP_đích − 1.0) − đỉnh_mẫu_bản_mix + 1.0)`
  (đo cùng lượt ebur128 `peak=true`) → limiter chỉ chặn ≤ ~1 dB; phần thiếu độ to để nhỏ hơn −14 còn hơn rè.
- Trần mẫu của limiter = TP_đích − 1 dB (vd −2.5 dBFS cho −1.5 dBTP) vì alimiter không chặn đỉnh thật.
- Áp DUCK_SC như trên.
- Kiểm bằng `python Z:\PinelineV6\scripts\audio_diag.py <job V2>` trước/sau.

## Kiểm
- tests/test_audio_diag.py: file sạch / bị limiter đè / cắt cứng phân biệt đúng; mono không bị hạ −3 dB; duck dùng DUCK_SC.
- Recheck trên Windows: **Chờ** — render lại 1 job có rè (V6, chế độ duck_bgm) rồi `python scripts\audio_diag.py work\<job>`:
  `mixed_audio.wav` không cắt cứng, «đỉnh sát trần» < 5 %; nghe 3 mốc nó in ra. Pass/Fail: _chưa_.
