# 2026-12-03 — Đăng YouTube «không làm gì», không có log

## Triệu chứng
Tab YouTube của job: chọn kênh (Tí Tí Vui Vẻ, Tiểu Muội Vsub) → «Đăng ngay lên kênh đã chọn». Không thấy video lên, không
có log báo đăng hay lỗi, không biết kênh nào lỗi.

## Nguyên nhân (đọc code — chưa có log máy thật)
Luồng: `POST /api/v6/yt/job/{id}` → `services.yt_publish.set_job_targets` → `publish_on_done` → `auto_publisher.enqueue_publish`
→ luồng nền `_drain_one` → `publish_job` → `_publish_job_internal`.
- `_drain_one` chỉ xem `stop_queue`; kết quả `{"ok": False, "error": …}` bị bỏ qua. Các nhánh trả lỗi KHÔNG in gì:
  «Không tìm thấy job … trong database», «Chưa có file video hoàn chỉnh», `up_res` không ok (trừ hết hạn mức),
  «Quá thời gian chờ khoá upload toàn cục».
- Lỗi có in thì chỉ ra console server + `last_error` CHUNG (khung «Đang đăng» ở Phim đã làm) — không gắn job/kênh.
- `publish_on_done`: kênh mất đăng nhập / bị từ chối (file quá dài) chỉ in console; UI vẫn báo «Đã lưu».

## Sửa
- `auto_publisher._pub_note(job, kênh, status, detail)`: manifest `yt_publish_status[kênh]` (qua `js.mutate`), nhật ký
  hàng chờ (`yt_queued|yt_ok|yt_error|yt_skipped`), sự kiện SSE `yt.publish`, 1 dòng console. Gọi khi xếp hàng, bắt đầu,
  mọi kết quả của `publish_job` (`_note_result`), ngoại lệ ở `_drain_one`, từ chối file quá dài.
- `yt_publish.publish_on_done(job, errors)` trả lý do từng kênh; `set_job_targets` đưa vào `errors` → UI báo đỏ.
- `job_status` trả `publish_status`; `desktop/ui/app.js` hiện «lỗi <giờ>: <lý do>» / «đang đăng…» cạnh từng kênh, toast
  khi lỗi/xong, «Nhật ký» hiện dòng YT.
- tests/conftest: đợi luồng điều phối hàng đăng của test trước (lỗi theo thứ tự chạy của test_publish_no_duplicate).

## Recheck
- tests/test_publish_status.py (lỗi im lặng → ghi; xong; ngoại lệ; kênh mất đăng nhập; job_status) — Pass.
- Toàn bộ: 1214 passed — Pass (cloud). Windows: chờ user bấm đăng lại → đọc lý do ở tab YouTube.
