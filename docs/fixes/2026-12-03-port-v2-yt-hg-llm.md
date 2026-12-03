# Port từ V2 (8f49509): YouTube, Hongguo engine.lock, «message too long»

- **Date:** 2026-12-03
- **Khu vực:** `agents/auto_publisher.py`, `agents/hongguo_rpc.py` (+ `hongguo_bridge.py`), `engines/llm.py`, `engines/cloud_retry.py`
- **Status:** fixed ở cloud (unit test) — chờ kiểm trên Windows

User chọn 3 nhóm từ V2 cần đưa sang V6. Đối chiếu từng fix V2 với code V6 — phần V6 ĐÃ có theo cách riêng thì giữ:

| Fix V2 | V6 trước | Làm |
|---|---|---|
| 2026-11-29 yt-split-before-upload (cắt part >11.5h) | đã có `services/yt_split` (chia đều, tiếp từng phần, tiêu đề «(Phần k/n)») | giữ |
| 2026-11-30 yt-parts-parallel / truncate-word-safe | đăng phần tuần tự có tiếp phần; `_truncate_word_safe` dùng trong `format_youtube_title` | giữ |
| 2026-11-30 yt-invalid-description (`<>` → 400) | chỉ cắt 5000 ký tự | **mới** `_sanitize_youtube_text` cho tiêu đề + mô tả |
| 2026-11-30 upload-resume-orphan-pid: `is_pid_alive` | chỉ `OpenProcess` → PID chết vẫn «sống» → khoá mồ côi | **mới** `GetExitCodeProcess == STILL_ACTIVE (259)` |
| … resume phiên upload | đã có (`data/yt_resume/*.json`, hỏi YouTube đã nhận bao nhiêu byte) | giữ |
| … ghi yt_url sớm (chết sau khi đăng xong → đăng trùng) | phiên xoá ngay khi đăng xong, link ghi sau thumb | **mới** phiên giữ dấu `video_id` tới khi link đã vào DB + manifest (`resume_finish`); lần sau gặp dấu → dùng lại video, không đăng lại |
| 2026-12-03 hg-engine-lock (Engine 3.0.21) | `--data` chung `%APPDATA%\HongguoDownloader` với app → engine Pineline chết ngay | **mới** `--data` riêng `%APPDATA%\HongguoDownloader-pineline-<instance>-<cổng>` (`HG_PINELINE_DATA` ghi đè), chép settings/device lần đầu, log engine vào đó; `_ENGINE_SPAWN_V=2` → bridge tự nạp lại |
| 2026-11-30 simple-review-json-trunc | cỡ lô ≤ trần output model (`film_context.lot_size`), lô cụt → chia đôi (`stage_review`), trần riêng từng nhà cung cấp (Cài đặt → AI) | giữ |
| 2026-12-02 plan-a7-chatgpt-too-long | Aurora 500 «too long» bị thử 3 lần × mọi model dự phòng | **mới** «too long» ở mọi mã ≥400 = no-retry; `cloud_retry` không backoff; 402 (hết tiền) no-retry |

## Recheck (Windows)
1. `python -m pytest -q tests\test_yt_publish_v2_port.py tests\test_hg2_engine_dir.py tests\test_llm_too_long.py`
2. Mở app Hongguo (WinUI) rồi vào Films/Lib của V6 → **Pass nếu** không còn banner «helper thoát ngay … engine.lock»; có thư mục `%APPDATA%\HongguoDownloader-pineline-v6-8806`.
3. Đăng job có mô tả chứa `<`/`>` → **Pass nếu** không còn `invalidDescription`.
4. **Fail nếu:** engine vẫn thoát; hoặc tắt server giữa lúc đặt thumbnail rồi đăng lại mà ra video thứ 2.

**Restart V6 (:8806)** khi không đang đăng.
