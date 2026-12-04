# 2026-12-04 — Recheck kênh test: YouTube hỏi «không phải robot» → phim bị ghi «unknown» rồi upload lại

## Triệu chứng
Test hàng loạt 7 phim: upload xong cả 7, 5 phút sau recheck ra
`[recheck-daemon] Da kiem tra '谢总，你的保镖有点狂': unknown (Đăng nhập để xác nhận bạn không phải là robot)` (4/7 phim).

## Nguyên nhân
- `engines/check_block.check_youtube_block` đọc trang xem YouTube **ẩn danh** (oEmbed + `ytInitialPlayerResponse`). Gọi
  liên tiếp từ cùng IP → YouTube trả `playabilityStatus=LOGIN_REQUIRED` «xác nhận bạn không phải là robot». Đây là YouTube
  chặn bot, KHÔNG phải kết quả về video.
- `recheck_single` coi mọi kết quả khác «processing» là xong: ghi `status=unknown`, **xoá `recheck_at`** → không kiểm lại.
- `batch-start` (không chỉ định phim) lấy lại phim `unknown`/`failed` → **cắt + upload mẫu mới** lần sau (tốn lượt đăng/ngày).

## Fix
1. `check_block`: `is_bot_check(reason)` (vi/en); nhánh LOGIN_REQUIRED trả thêm `bot_check: True` (status vẫn `unknown`
   để không đổi hợp đồng với bên gọi khác).
2. `test_channel.api_verdict(yt, vid)`: kết luận từ YouTube Data API bằng token kênh test — `rejectionReason` → blocked;
   `regionRestriction.blocked` ≥ 200 nước → blocked, ít hơn / `allowed` → partially_blocked; xử lý xong không hạn chế → clean
   (ghi rõ «theo YouTube API»); đang xử lý → processing; lỗi API / không thấy video → None (không đoán).
3. `recheck_single`: `bot_check` → hỏi API; API không kết luận → giữ `testing`, hẹn lại sau `BOT_RECHECK_MIN`=15 phút,
   tối đa `BOT_RECHECK_MAX`=6 lần (đếm trong reason «lần n/6»), quá mới ghi `unknown` + «mở link xem tay».
4. `wait_and_check_test_video` (test lẻ chờ kết quả): `bot_check` → hỏi API.
- Áp cho `tools/test_channel.py` (server dùng) + `agents/test_channel.py` (sidecar) — V6; `test_channel.py` + `check_block.py` — V2.

5. **Nghỉ đọc trang xem 30 phút sau lần bị hỏi robot** (`BOT_COOLDOWN_SEC`, `_watch_check`): test hàng loạt nhiều video →
   phim đầu bị hỏi thì các phim sau cũng bị; đọc tiếp chỉ làm YouTube chặn IP lâu hơn. Trong lúc nghỉ, recheck hỏi thẳng
   YouTube API (cùng đường bot_check ở trên). Log: `[test_channel] YouTube hỏi «không phải robot» — nghỉ đọc trang xem 30 phút`.

## Giới hạn
API chỉ thấy chặn vùng / từ chối; claim kiếm tiền KHÔNG chặn xem thì cả trang xem lẫn API đều coi là «clean» (như trước).

## Test
`tests/test_recheck_bot_check.py` (7): nhận dạng câu robot, `api_verdict` các trường hợp, recheck dùng API, hẹn lại rồi bỏ
cuộc sau 6 lần, `unknown` thường không đổi, `check_youtube_block` gắn `bot_check`, nghỉ đọc trang xem cho phim sau. 5/6 FAIL trên code cũ.

## Recheck trên máy
1. Restart :8806 (V6) / :8801 (V2).
2. 4 phim đã bị ghi «unknown» lần này vẫn còn video test → mở từng phim ở «Test bản quyền» → **«Kiểm lại»** (không cần
   upload lại). Hoặc `POST /test-channel/recheck-one {"name": "<tên thư mục>"}`.
3. **Pass:** log `[recheck-daemon] … clean (… theo YouTube API …)` hoặc «hẹn kiểm lại sau 15 phút (lần n/6)»; phim không bị
   upload lại ở lượt test sau. **Fail:** vẫn `unknown (…robot)` ngay lần đầu.
