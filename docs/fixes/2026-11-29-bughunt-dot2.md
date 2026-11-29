# 2026-11-29 — Sửa đợt 2 sau soát lỗi (mất câu / chất lượng / hàng chờ / đăng YouTube)

Nguồn: `docs/reviews/2026-11-29-bughunt.md` (đợt 2 = C3, C2, B1, B2, B3, A3, A4, A5, F1, D4, D5, D9). D4 đã sửa ở đợt 1.
Làm thêm vì cùng chỗ sửa: A10, C5, C7. Mức kiểm: **cloud** (unit test, ffmpeg thật cho C2) — chưa kiểm Windows / job thật.
Cloud: trước 1054 pass → sau 1080 pass, 0 fail. **Cần restart server.**

| Mã | Triệu chứng | Gốc | Sửa | Test |
|---|---|---|---|---|
| C3 | Fun-ASR-Nano mất câu mà ASR vẫn «xong» (kể cả hết VRAM) | `_vad_slice_asr` `except: continue` không log; lỗi VAD 1 khúc (~8 phút) chỉ print rồi bỏ | `engines/asr/fun_asr_nano.py`: `_call_retry` thử lại 1 lần (OOM → `empty_cache`); đoạn lỗi được log; tổng thoại mất > `ASR_MAX_FAILED_RATIO` (2%) hoặc hết VRAM → bước ASR lỗi (salvage như cũ); dưới ngưỡng → log CẢNH BÁO. Lỗi VAD khúc → ASR lỗi | `tests/test_nano_no_swallow.py` |
| C2 (xem thêm «Soát lại» ở dot3: làm tròn mốc + MKV) | Phim ≥3 h chia part: bản Full lặp vài giây mỗi chỗ nối, mốc ASR part sau trễ | `-ss <mốc> -c copy` bắt đầu ở keyframe TRƯỚC mốc nhưng `start` của part ghi mốc gốc | `engines/split_parts.py`: `snap_to_keyframe` (ffprobe keyframe ≤ mốc) → mốc cắt = keyframe; dò lỗi thì giữ mốc cũ + log | `tests/test_split_keyframe.py` (ffmpeg thật: trước 63 s / nguồn 60 s → sau 60 s) |
| B1 | Đổi «Soát & dịch» trong Cài đặt khi job đang chạy → cả lượt vẫn model cũ; vá bằng dự phòng bị đổi ngầm sang model chính | `cfg._LIVE.seen` chỉ ghi ở lô đầu; bảng đổi áp cho mọi model kể cả dự phòng gọi có chủ đích | `cfg.live_begin()` lúc job bắt đầu; `live_model(..., pinned=True)` cho lượt vá dự phòng (`repair.run(pinned=)`, `call_llm(pinned=)`) | `tests/test_live_model_b1.py` |
| B2 | 1 lô bị từ chối (400 kiểm duyệt / 413) → model chính «chết» 10 phút cho mọi lô → park / review_failed | `_mark_dead` không phân biệt lỗi của lô với lỗi của model | `stage_review.lot_specific`: 413/422, 400 (trừ model sai tên / key / số dư), kiểm duyệt, vượt ngữ cảnh → chỉ lô đó đi dự phòng | `tests/test_lot_rejected_b2.py` |
| B3 | Dự phòng sang AI máy gửi cả phim (20–40k token) + 32 luồng → llama 400 | phần đầu chế độ full + số luồng của nhà cung cấp API dùng nguyên cho `local` | `_local_msgs`: bỏ khối «TOÀN BỘ PHIM / ĐOẠN PHIM», giữ hồ sơ phim ≤ `SIMPLE_LOCAL_PREFIX_TOKENS` (6000); semaphore = `workers_for("local")` | `tests/test_local_fallback_b3.py` |
| A3 | Chạy job từ link (ngoài hàng chờ): heal đưa bước dịch đang chạy về Chờ → dịch chồng | `start_job` nhả claim `__all__` ngay sau tải (GPU chạy sau) | `run_pipeline(claim=)` chuyển claim sang lượt GPU, nhả khi ASR+dịch xong | `tests/test_queue_a3_a4_a5.py` |
| A4 | Dừng rồi bấm Chạy ngay → luồng cũ chạy tiếp bước sau, nhả claim của lượt mới | `_stop_job` xoá claim; lượt mới `_clear_stop` khi luồng cũ còn thoát | Dừng giữ claim, đánh `_STOPPING`; `_job_any_busy` coi job đang dừng là rảnh (UI/heal không kẹt); `_claim_stage` đợi luồng cũ nhả (≤ `STOP_CLAIM_WAIT_SEC`=10 s); luồng cũ treo > `STOP_GRACE_SEC` (30 s) → bỏ claim cũ + log | như trên |
| A5 + A10 | Dừng job cha auto-split không dừng part đang chạy; part từng Dừng giữ `.stop` mãi → bỏ qua, ghép Full lỗi | cờ Dừng chỉ gắn id cha; `_clear_stop` không đụng part | `_stop_job(cha)` dừng mọi part (`_split_part_ids`); `_clear_stop(cha)` xoá cờ của part | như trên |
| C5 | Dừng / chạy lại engine: Demucs/ffmpeg cháu sống, giữ VRAM | `_run_engine` chỉ `terminate()` | `_kill_engine_tree` → `workers.render_worker.kill_tree` | `tests/test_engine_kill_c5_c7.py` |
| C7 | % tách giọng Demucs đứng yên | `TQDM_DISABLE=1` từ `_run_engine` truyền xuống Demucs (tiến độ đọc từ tqdm) | `separate._run_demucs_on_file`: bỏ `TQDM_DISABLE` cho Demucs | như trên |
| F1 | Feeder / Trợ lý AI gộp tập qua `/api/hg/merge` thiếu tập rồi dọn tập lẻ vào thùng rác | worker gộp cũ không kiểm tập | `hongguo_bridge._merge_worker` gọi `disk_library.check_episodes` trước gộp; lỗi → không gộp, không dọn | `tests/test_hg_merge_check_f1.py` (bản cũ: gộp + dọn) |
| D5 | Restart server giữa lúc đăng → hàng đăng không bao giờ chạy lại | v6 tắt worker auto_publish; drain chỉ chạy khi có bản ghi mới | `auto_publisher.resume_queue_on_startup` (startup `server._resume_publish_queue`, đợi 30 s): bỏ dấu `uploading` kẹt (không ai giữ khoá) + chạy drain | `tests/test_publish_no_duplicate.py::test_d5…` |
| D9 | «Bỏ qua video đang đăng» mất tác dụng khi bấm lúc sinh tiêu đề / cắt phần / giữa 2 phần | `upload_to_youtube` `clear()` cờ ở đầu mỗi lần upload | xoá cờ khi job mới bắt đầu; `_check_skip()` sau metadata/ảnh bìa, sau cắt phần, trước mỗi phần, trước upload | `tests/test_publish_no_duplicate.py::test_d9…` |

## Cần kiểm trên Windows / job thật
- C2: chia 1 phim ≥ 3 h, xem log `mốc cắt … → keyframe …`, nghe chỗ nối bản Full.
- C3: log `[fun_asr_nano] CẢNH BÁO` / ASR lỗi với lý do khi GPU thiếu VRAM.
- A4: Dừng rồi Chạy ngay một job đang ASR — lượt mới đợi tối đa 10 s, không có 2 engine cùng job.
- D5: restart giữa lúc đăng (kênh test) → sau ~30 s log `[auto-publish] khởi động: hàng đăng còn …`.
