# CHANGELOG — V6

## 2026-12-07
- **Fix phụ đề phim DỌC quá to / tràn khung**: cỡ chữ (và chữ dịch đè chữ trên hình, lề dưới) nhân theo `chiều cao ÷ 720`
  → phim dọc 1080×1920 bị nhân 2,67× (SUB_FONT_SIZE 45 → 120px, câu tràn hai mép). Nay nhân theo CẠNH NGẮN
  (`min(W,H) ÷ 720`): dọc 1080×1920 = như ngang 1080p (45 → 67px); phim ngang không đổi. Phim dọc dùng WrapStyle=0 (câu dài
  tự xuống dòng trong lề) thay vì 2 (không bẻ dòng → tràn). tests/test_sub_size.py. **Restart server; render lại job
  muốn sửa.**
- **Cỡ chữ phụ đề khi render chỉnh được**: Cài đặt → Hình ảnh → «Phụ đề» → «Cỡ chữ phụ đề» (60–150%, mặc định 100% =
  như cũ). Opt chung `sub_size` (core/batch_config, kẹp 0.6–1.5), đi theo job như các opt render khác (ghim vào
  queue_opts khi chạy / Mux tay); job cũ chưa ghim → lấy giá trị đang chọn trong Cài đặt. Render: cỡ = SUB_FONT_SIZE
  (36) × chiều cao/720 × sub_size (`render._job_sub_scale`). tests/test_sub_size.py. **Restart server.**
- **Cài đặt → AI dịch: thêm mục «So lại sau khi dịch»** (trước chỉ bật được bằng khoá config gõ tay): bật/tắt GPT qua
  Aurora (`AURORA_DIFF`), chọn model GPT (`AURORA_DIFF_MODEL`, chỉ chatgpt/… aurora/…), số câu mỗi lần
  (`AURORA_DIFF_CHUNK`, 20–1000), địa chỉ + khoá Antigravity bridge (`AGY_BRIDGE_URL`, `AGY_BRIDGE_API_KEY` — khoá không
  trả về UI). Hiện trạng thái thật: Aurora có trả lời không; bridge chạy bản nào, bản cũ (chưa «changes») / chưa nhận
  plan, đang chạy / chờ bao nhiêu job, bridge bật khoá mà chưa nhập. «AI đang làm gì» + bảng Nâng cao có dòng «So lại
  bản dịch». Mô tả «Dự phòng» sửa lại: vá dự phòng chỉ chạy khi KHÔNG bật so lại. Các khoá so lại vào
  `LLM_FILE_FIRST_KEYS` (sửa trong Cài đặt có hiệu lực ngay, env cũ không đè). `core/ai_models.compare_*`,
  POST /api/v6/ai `{"compare": {...}}`; tests/test_ai_models.py (+5). **Restart server.**
- **Antigravity bridge nhận kế hoạch phim**: trước agy chỉ nhận 2 file SRT → tự suy tên / xưng hô, có thể đổi khác bản
  deepseek đã dịch theo plan (mà luồng có so lại không còn bước kiểm xưng hô). Nay V6 gửi kèm `plan.txt` (plan ĐẦY ĐỦ:
  nhân vật ZH = VI, xưng hô bắt buộc theo cặp, cảnh, thuật ngữ — `film_context.plan_block_full`); bridge lưu và dặn agy
  đọc trước, giữ đúng tên / xưng hô đã chốt, chỉ sửa khi bản nháp sai so với file. Bridge cũ bỏ qua file này.
  **Restart server + chép lại tools/agy_bridge/server.py sang máy agy.**
- **Luồng dịch gọn khi có bản «so lại»** (quyết định chủ dự án): deepseek DỊCH (dự phòng Aurora / local như cũ) →
  GPT qua Aurora (`AURORA_DIFF=1`) hoặc Antigravity (`AGY_BRIDGE_URL`) SO LẠI cả phim, chỉ trả câu sửa → hậu kỳ chỉ
  KIỂM NHẸ: hậu kỳ tất định (dấu nghìn / gỡ lặp ASR / khoá thuật ngữ, không gọi AI) + câu TRỐNG / CÒN CHỮ HÁN → 1 lượt
  dịch lại đúng các câu đó → còn chữ Hán thì gỡ (cờ mềm) → cổng. Bỏ (chỉ khi có bản so lại): pair_fill, kiểm xưng
  hô, vá nhiều lượt, vá dự phòng, lượt câu thiếu. Không bật / so lại lỗi → hậu kỳ đầy đủ như cũ. Bỏ chế độ
  replace/post (`AURORA_DIFF_MODE`, `AGY_BRIDGE_MODE`): V6 không có bản nháp nên so lại luôn chạy SAU deepseek; câu VI
  trống trong bản gửi → model dịch mới. `pipeline._lite_fix`; tests/test_simple_compare_lite.py. **Restart server**
  (bridge: chép lại tools/agy_bridge/server.py).
- **Kiểm Aurora đã vá upload ghim account**: `scripts/aurora_two_file_test.py` — upload sub.zh.srt → account A, upload
  sub.vi.srt KÈM `X-Aurora-Account-Id: A` (phải trả lại A), chat với CẢ 2 file_id → câu cần sửa; mẫu 8 câu cài sẵn 4 lỗi
  (chữ Hán sót, 剑股份, Dinh→Đinh, 破账单). `--merged` để so cách gộp 1 file, `--zh/--vi` cho file thật. `llm.aurora_upload_file`
  nhận `account_id`, `llm.chatgpt_chat_with_file` nhận nhiều file_id.
- **Soát «chỉ trả câu sửa» qua Aurora bằng 1 file gộp** (MẶC ĐỊNH TẮT, `AURORA_DIFF=1`): theo kiểm thực tế của user —
  `POST /v1/files` không dính X-Aurora-Account-Id (2 file rời → 2 account → chat chỉ đọc 1 file → `changes: []`). Nay
  gộp cả phim thành MỘT `sub_zh_vi.txt` («INDEX\tZH\tVI», đuôi .txt vì .tsv bị 400), upload 1 lần, soát từng khúc
  INDEX a..b (`AURORA_DIFF_CHUNK`, 300) với cùng file_id + account_id; mỗi khúc kèm khối kế hoạch phim (nhân vật / xưng
  hô / thuật ngữ — PlanView.block_for); bỏ `<think>`/`<escape>`/fence trước khi đọc JSON; giữ số viết bằng chữ cho TTS.
  Khúc lỗi → câu của khúc đó do review gốc làm nốt (cả nhánh agy_bridge cũng vậy). Phần kiểm + thay câu dùng chung
  (`translate_simple/diff_review.py`). Khoá: `AURORA_DIFF_MODE` replace|post, `AURORA_DIFF_MODEL`,
  `AURORA_DIFF_MAX_TOKENS` (12000), `AURORA_DIFF_PROMPT`. tests/test_aurora_diff.py. **Restart server.**
- **Nhánh soát dự phòng Antigravity (agy) — «chỉ trả câu sửa»** (MẶC ĐỊNH TẮT). Bridge `tools/agy_bridge/server.py`
  (chạy trên máy có agy, `start_bridge.bat`, cổng 8787, mặc định chỉ nghe 127.0.0.1): nhận 2 file SRT, agy đọc file và
  chỉ ghi `changes.json` = các câu CẦN SỬA `{i, vi, why}`; bridge kiểm (loại mục ngoài phạm vi / rỗng / còn chữ Hán),
  có timeout + huỷ job (`DELETE /jobs/{id}`), vẫn giữ `/result` cho client cũ. V6: `engines/translate_simple/agy_bridge.py`
  thay đúng câu được sửa (ghi trace «agy_bridge»), câu khác giữ nguyên, cả lô tính đã soát; lỗi / quá giờ → review gốc;
  bấm Dừng → huỷ job ở bridge. Hook ở `pipeline.py` bước 3. Bật: khoá `AGY_BRIDGE_URL` (vd http://127.0.0.1:8787),
  tuỳ chọn `AGY_BRIDGE_MODE` replace|post, `AGY_BRIDGE_API_KEY`, `AGY_BRIDGE_TIMEOUT`, `AGY_BRIDGE_PROMPT`.
  tests/test_agy_bridge.py. **Restart server** (bridge: chép thư mục tools/agy_bridge sang máy agy, chạy lại).

## 2026-12-04
- **Bảo mật — đợt 2** (docs/fixes/2026-12-04-codebase-review-batch1.md): kiểm Origin cho mọi route ghi; chặn path
  traversal ở cổng + canva/poster/delete_local; `POST /api/settings` không ghi key chạy lệnh; key AI không gửi tới địa chỉ
  lạ; escape HTML trang OAuth. **Restart** :8806 (+ sidecar). Trang web/script NGOÀI máy gửi POST (có Origin lạ) sẽ bị 403.
- **Review toàn codebase — đợt 1, 8 lỗi** (docs/fixes/2026-12-04-codebase-review-batch1.md): Hongguo không còn giết engine
  của V2; render nhạc nền (sfx_lib) không crash; TTS lỗi hàng loạt → failed thay vì video câm; đổi model sang AI máy giữa
  job vẫn giới hạn luồng; watch không tự reset job đã bấm Dừng; sidecar bỏ importlib.reload; hybrid_fa align thật;
  WAV >4 GiB (RF64) + hết nguy cơ treo 99% khi encode audio. **Restart** :8806 (+ sidecar nếu chạy).
- **Recheck kênh test bị YouTube hỏi «không phải robot»** (docs/fixes/2026-12-04-recheck-bot-check.md): trước ghi «unknown» +
  bỏ hẹn giờ → lượt test sau upload lại phim. Nay hỏi YouTube Data API (token kênh test); API không kết luận → hẹn lại 15
  phút, tối đa 6 lần. `engines/check_block.py`, `tools/test_channel.py`, `agents/test_channel.py`. **Restart** :8806.

## 2026-12-03
- **hv_auditor: dữ liệu Unihan + chữ giản thể** (docs/fixes/2026-12-03-hv-auditor-reorder.md, Bổ sung 3): thêm
  `data/unihan/kVietnamese.json` (T17) + `simp2trad.json` (OpenCC) — chữ giản thể thiếu âm mượn âm phồn thể (镇 = trấn);
  consistency chỉ chuẩn hoá về âm đã có trong glossary (không ép âm Nôm 子 → «Tí»); mục bị chặn sửa gắn `hv_review` (bảng bộ
  giữ, không xoá như `hv_suspect`). **Restart** :8806.
- **hv_auditor: siết bất biến** (docs/fixes/2026-12-03-hv-auditor-reorder.md, Bổ sung 2): «sửa cho nhất quán» chỉ khi
  ghép chữ↔âm đã kiểm (mọi chữ khác có âm Unihan và khớp) — Unihan thiếu âm (镇…) → không sửa, gắn `hv_suspect`; lưới cuối
  chặn mọi bản sửa tạo âm lặp («Cục Quỷ Quỷ») ở cả consistency lẫn bẫy 逆. Meta thêm `n_cons_blocked`. **Restart** :8806.
- **«Cục Quỷ Quỷ» do bộ kiểm Hán-Việt** (docs/fixes/2026-12-03-hv-auditor-reorder.md): plan trả đúng 镇鬼局 = «Cục Trấn Quỷ»,
  `hv_auditor` ghép chữ↔âm theo vị trí (tiếng Việt đảo trật tự) rồi «sửa» 鬼 → «Cục Quỷ Quỷ». Nay ghép theo âm đọc.
  **Restart :8806**. Job cũ: sửa glossary.json (hoặc bảng bộ) rồi «Dịch lại».
- **Lặp trong câu + «từ lặp» bản dịch** (docs/fixes/2026-12-03-asr-overlap-repeats.md, Bổ sung 2): ASR lặp vòng ≥ 4 lần
  trong 1 câu → 1 lần (2–3 lần = thoại thật, giữ); cờ `dupword` khi bản dịch lặp từ («Cục Quỷ Quỷ») mà zh không lặp →
  bước sửa dịch lại. **Restart :8806**.
- **Port V2 (YouTube / Hongguo / too long)** (docs/fixes/2026-12-03-port-v2-yt-hg-llm.md): tiêu đề/mô tả YouTube bỏ «<>»
  (400 invalidDescription); `is_pid_alive` hỏi mã thoát (khoá mồ côi «đang đăng 51 %»); đăng xong mà chết trước khi ghi link
  → lần sau dùng lại video, không đăng trùng; Hongguo Engine 3.0.21: `--data` riêng Pineline (hết «helper thoát ngay»
  vì engine.lock); Aurora 500 «message too long» không thử lại vô ích. Cắt part >12h / chia lô dịch khi cụt: V6 đã có.
  **Restart :8806**.
- **Câu lặp / trùng trong bản dịch** (docs/fixes/2026-12-03-asr-overlap-repeats.md): gốc ở ASR, không phải bước dịch —
  Fun-ASR-Nano nhận dạng từng đoạn VAD có đệm 0.35 s + chồng 0.5 s, chữ ở mép bị nghe 2 lần (cuối đoạn trước + đầu đoạn
  sau); trước chỉ bỏ câu trùng Y HỆT. Job thật: ~10 % câu lặp câu kề, nhiều câu 0.07 s (ForcedAligner ép chữ thừa).
  Mới `engines/asr/overlap_dedupe.py`: bỏ mảnh nằm trong câu kề (kể cả gần giống), bỏ mảnh đứng trước câu đầy đủ, cắt
  đầu câu trùng đuôi câu trước. Áp ở Nano (job mới) + TRƯỚC căn mốc ở nano_fa (job cũ: chạy lại ASR chỉ tốn căn mốc)
  + lưới ở bước dịch (câu lặp → «…», không lồng tiếng, không lên phụ đề). **Restart server**. Job cũ: «Dịch lại».
  Đo trên ASR thật (3081 câu): bỏ 182 mảnh/lặp, GỘP 57 cặp «đuôi câu trước = đầu câu sau» thành 1 câu (thay vì cắt
  để lại mẩu lẻ như «级还用研究？»), chạy lặp tới khi hết → 2842 câu. Job làm bằng V2 phải chạy lại ASR trên V6.
- **Đăng YouTube: lỗi không còn im lặng** (docs/fixes/2026-12-03-yt-publish-silent.md): mỗi lượt (job, kênh) ghi trạng thái
  chờ đăng / đang đăng / đã đăng / lỗi + lý do vào manifest (`yt_publish_status`). Tab YouTube của job hiện ngay cạnh từng
  kênh; lỗi bật thông báo đỏ (SSE `yt.publish`); nút «Nhật ký» có dòng «YT lỗi / YT đã đăng». Trước: lỗi «không thấy job
  trong database», «chưa có file video», upload thất bại (không phải hết hạn mức) trả về mà KHÔNG in log, và UI báo «Đã lưu»
  dù không xếp được kênh nào. **Restart server** + tải lại trang /v6/.
- **Audio output theo khuyến nghị YouTube**: encode cuối AAC-LC 48 kHz stereo **384k** (trước 128k khi video 2M, 192k còn
  lại) — khoá mới `RENDER_AUDIO_BITRATE` (mặc định 384k, kẹp 128k–512k). Một nguồn `engines/loudness.aac_args()` cho render
  (mọi nhánh nvenc/x264/chia khúc), tách part (fallback re-encode) và `audio_ab_test`. Chuỗi còn lại vốn đã đúng: mix trung
  gian WAV 24-bit 48 kHz, −14 LUFS / −1.5 dBTP giới hạn theo đỉnh, xử lý giọng tắt được (`RENDER_VOICE_FX=off`).
  **Restart server**; job render sau áp dụng (job đã xong không tự render lại).

## 2026-12-02
- **Demucs chọn model / số lượt**: khoá `DEMUCS_MODEL` (htdemucs | htdemucs_ft | mdx_extra | mdx_extra_q | hdemucs_mmi) và
  `DEMUCS_SHIFTS` (1–5). htdemucs 1 lượt (mặc định, như cũ) hay sót giọng gốc «lạo xạo» trong no_vocals.wav → nghe rè dưới
  giọng Việt ở chế độ duck; htdemucs_ft (~4× chậm, tải model lần đầu) + shifts 2 sạch hơn. Phải xoá no_vocals.wav / chạy lại
  «Tách giọng» mới có hiệu lực. `audio_ab_test` thêm bản `6_giong_ro` (giọng nguyên + DUB_VOL 1.6 + nền ×0.7).
- `scripts/audio_diag.py` đo thêm **tiếng gốc của video nguồn** (và no_vocals.wav nếu có): rè có sẵn trong phim gốc → kết luận
  «Rè CÓ SẴN trong tiếng gốc» (chế độ duck chưa tách giọng trộn nguyên tiếng gốc — gồm cả giọng Trung — vào nền).
- **Rè/vỡ ở MỘT SỐ ĐOẠN**: `scripts/audio_diag.py <job>` giờ soi từng câu TTS (cắt đỉnh / nhám / đầu-đuôi cụt) và in mốc giờ
  + lời thoại; mốc rè của output kèm câu đang phát. Ghép câu: đầu/đuôi cụt → fade 25 ms (trước 6 ms nghe «tặc»), câu bị cắt
  trần được fade lại. AAC/ffmpeg đã loại trừ (audio mã hoá 1 lần). Fix log: docs/fixes/2026-12-02-render-audio-re.md.
  Job TTS sau ghép lại mới có fade mới (không cần restart nếu render chạy tiến trình con; an toàn: **restart server**).
- **Khoá `RENDER_VOICE_FX` (full | light | off)**: chọn mức xử lý giọng Việt trước khi trộn. Đo trên giọng VieNeu thật
  (V7.wav): bộ nén + cắt treble của `full` đổi chất giọng (null test −6.4 dB, thân giọng mỏng ~2.5 dB) mà còn làm nhỏ đi
  0.6 LU; `off` giữ y nguyên giọng TTS, vẫn đạt −14 LUFS sạch nhờ loudnorm giới hạn theo đỉnh. Mặc định giữ `full`
  (chờ nghe A/B: `scripts\audio_ab_test.bat` → bản `5_giong_nguyen`). Đổi khoá → job render sau trộn lại. **Restart server.**
- **Loudnorm giới hạn theo đỉnh cho V6** (`engines/loudness.py`): bản trộn được đưa về −14 LUFS nhưng mức tăng bị chặn
  để limiter chỉ đè ≤ 1 dB (đỉnh p99.9, trần mẫu = TP −1 dB) — không còn kiểu tăng thẳng rồi limiter đè = rè. Bản trộn đỉnh
  cao sẽ nhỏ hơn −14 (log ghi «GIỚI HẠN THEO ĐỈNH», xem `work/<job>/loudness.json`). Khoá RENDER_LOUDNORM / _I / _TP /
  _MAX_GR. **Thử thực tế:** `scripts\audio_ab_test.bat` (bỏ trống = job mới nhất có giọng Việt; `--list`; hoặc tên job) → 5 bản nghe A/B + report trong `scratch\audio_ab\`.
  **Restart server** (job render sau trộn lại audio).
- **Âm thanh rè sau render — điều tra + sửa duck** (docs/fixes/2026-12-02-render-audio-re.md): đo lại chuỗi trộn. Ở V2
  rè chủ yếu do loudnorm tăng +5–8 dB rồi alimiter chặn 6–8 dB (đè ~20 % thời gian; «−1.5 dBTP» thực ra −0.5 vì alimiter
  chặn đỉnh mẫu). Phát hiện thêm: duck nền attack 5 ms làm nhạc nền méo/lụp bụp theo từng âm tiết (cả V2 + V6) → `DUCK_SC`
  attack 25 / release 350 / knee 6 / ratio 8 (độ sâu gần như cũ, méo −14 → −20 dB). Thiếu soxr giờ có cảnh báo.
  Công cụ mới `scripts/audio_diag.py <job>` chỉ ra bước đầu tiên sinh rè + mốc giây nên nghe. **Restart server** (job
  render sau sẽ trộn lại audio).
- **«Mở thư mục» job mở nhầm thư mục gốc thư viện**: nút chọn sẵn video NGUỒN — phim từ thư viện Hongguo có nguồn nằm
  ngoài work/<job> → Explorer mở thư mục thư viện. Nay: job đã render → chọn `output.mp4` trong thư mục job; chưa render
  → chọn nguồn chỉ khi nó nằm trong thư mục job, không thì mở thư mục job (`server.reveal_job`; tests/test_reveal_job.py).
  **Restart server.**
- **Tách Kênh test khỏi kênh đăng phim**: khung «Kênh YouTube» (Phim đã làm) trước gộp luôn mọi tài khoản «Kênh test»
  (dòng «Kênh test · …») vào danh sách OAuth client và có thể tự chọn chúng cho kênh mới → lẫn lộn. Nay chỉ hiện client
  của kênh đăng phim; client kênh test chỉ còn hiện nếu một kênh chính cũ đang dùng (giữ đăng nhập). Client trùng tài khoản
  Kênh test bị gắn cảnh báo «cũng là Kênh test: …» (`yt_accounts._visible_clients`). **Restart server + Ctrl+F5.**
- **Phim đã làm → Đăng YouTube: chọn NHIỀU kênh một lượt** (trước: ô «Kênh» chỉ chọn 1). Ô «Kênh» thành danh sách tick
  (Chọn hết / Chỉ kênh ★, nhớ lựa chọn trên máy); «Đăng phim đã chọn» và nút «Đăng YouTube» từng dòng xếp đăng mỗi phim
  lên MỖI kênh đã tick (backend sẵn có: `yt_uploads[kênh]`, kênh đã có phim thì bỏ qua). Chỉ sửa desktop/ui
  (app.js, index.html, app.css). **Ctrl+F5** (không cần restart).

## 2026-12-01
- **Test bản quyền: kênh test hết lượt đăng (uploadLimitExceeded) → tự chuyển kênh khác**: trước, chọn «Kênh dùng để
  test» = đăng ĐỘC QUYỀN vào kênh đó (1 lần thử) và mỗi lần còn xoá cờ hết lượt → log lặp «proj_1 … uploadLimitExceeded»,
  không bao giờ sang kênh 2. Nay kênh chọn chỉ là kênh ưu tiên: dính uploadLimitExceeded / hết quota → đăng sang kênh test
  kế tiếp; kênh đã hết lượt bị bỏ qua tới hết ngày (giờ Pacific), kể cả project khác đăng nhập CÙNG kênh YouTube
  (giới hạn tính theo kênh). Hết sạch kênh → báo «thêm kênh khác hoặc chờ sang ngày», lượt hàng loạt mới dừng.
  (`test_channel._upload_order`, `_mark_upload_limit`; tests/test_tc_upload_limit_failover.py). **Restart server + Ctrl+F5.**
  Kênh bị YouTube từ chối đăng (HttpError 403 «Access forbidden»: tài khoản chưa có kênh / chọn nhầm tài khoản khi đăng
  nhập / bỏ tick quyền YouTube) cũng chuyển sang kênh kế tiếp; hết kênh thì báo lý do tiếng Việt từng kênh.
- **Test bản quyền: nhiều phim «Đang test…» mà kênh test chỉ có vài video**: test lẻ ghi «đang test» TRƯỚC khi đăng → đăng
  hỏng / server restart giữa chừng thì kẹt mãi (recheck chỉ xử lý phim đã có video test). Nay: luồng kiểm lại nền gỡ phim
  «đang test» chưa có video quá 20 phút về «Chưa test» kèm lý do (`test_channel.heal_stuck_testing`,
  `film_db.list_stuck_testing`; bỏ qua phim lượt hàng loạt đang xử lý); nhãn «Đang đăng…» (chưa có video) tách khỏi
  «Đang test…» (đã đăng, chờ YouTube quét). **Restart server + Ctrl+F5.**
- **Test bản quyền — nhiều kênh test, chọn kênh, không xoá video test**. **Restart server + Ctrl+F5.**
  - Không bao giờ xoá video test (cần kiểm lại Content ID sau 5 phút và tự xem lại từng video): bỏ ô «Xoá video test…»,
    server bỏ qua `auto_delete`.
  - Nhiều kênh test: mỗi tài khoản có nút «+ Thêm kênh khác» — thêm mục mới dùng CHUNG OAuth client (mỗi mục = 1 token =
    1 kênh) rồi mở đăng nhập ngay để chọn Gmail / kênh khác (`services/test_channel_setup.add_channel`,
    `POST /api/v6/test-channel/channels`). Trước: thêm lại cùng client chỉ cập nhật mục cũ → 1 kênh / client.
  - Chọn kênh: «Kênh dùng để test» (hộp «Kênh test» / «Test BQ») lưu ngay khi đổi; «Test bản quyền N phim» dùng đúng
    kênh đó và hỏi xác nhận kèm tên kênh.
- **Phim chờ làm: phim «Đã làm» ghi rõ vì sao** (rê chuột lên nhãn / cột trạng thái ở chế độ Danh sách): «job <id> (thư mục
  work)» hoặc «films.db: job <id>» — trước 41/41 «đã làm» mà không biết do đâu (`disk_library._done_by`,
  `film_db.source_key_jobs`). Lọc mặc định «Chưa làm» ẩn phim đã làm → đổi bộ lọc «Tất cả» để thấy. **Restart + Ctrl+F5.**
- **Đăng nhập kênh test khi trình duyệt chặn 127.0.0.1** (như kênh đăng phim từ 11-24): sau «Đăng nhập», hộp kênh test có ô
  dán **nguyên địa chỉ trang báo lỗi** (`…/test-channel/callback?state=…&code=…`) → «Hoàn tất đăng nhập»
  (`POST /api/v6/test-channel/finish` → `services/test_channel_setup.finish_from_pasted`). Dán nhầm địa chỉ kênh đăng phim
  / thiếu mã / Google báo lỗi → thông báo rõ. **Cần restart server + Ctrl+F5.**
- **Test bản quyền hàng loạt báo «Chưa kết nối Kênh Phụ Test… bấm '🔗 Đăng nhập Kênh Test'»** (nút đó chỉ có ở trang Phim
  cũ): nút «Test bản quyền N phim» (Phim chờ làm, /v6/) giờ kiểm trước — chưa có tài khoản kênh test nào đăng nhập thì
  mở hộp quản lý kênh test. Thêm nút **«Kênh test»** trên thanh công cụ Phim chờ làm: thêm tài khoản (OAuth client JSON),
  đăng nhập / đăng nhập lại, chọn tài khoản test — không cần mở từ một phim. Thông báo lỗi của server chỉ đúng chỗ.
  **Ctrl+F5 trang (và restart server cho thông báo mới).**
- **Port V2 `94d099b` — Hongguo 2 (Engine 3.x)**. **Cần restart server + F5 `/hongguo2`.**
  - Browse mặc định kênh `live` (~20 phim / lần gọi, ~2 s) thay `recommend` (3–6 phim / lần, ~12 s cho 24 phim); thêm
    kênh `home_live` / `home_motion`.
  - «More like this»: `series.related` → `/api/hg/series/{id}/related` (`/api/hg2/…` qua alias).
  - Bộ lọc mới (trạng thái: hoàn tất / đang ra; phong cách vẽ: 2D / 3D…), nhãn tag tiếng Anh trên thẻ phim (`tag_en`),
    nhiều tab Ranking (Live / Comic / AI / Collections / Actors…); `hongguo_feed_labels.json` thêm nhãn.
  - Cache ảnh bìa: giữ qua nạp lại module, lưu đĩa `%LOCALAPPDATA%\Pineline\hg_img_cache` 7 ngày, khoá bỏ chữ ký CDN
    hết hạn; route ảnh / poster bỏ `importlib.reload` (reload mỗi ảnh làm mất cache → tải lại bìa liên tục).
  - `hongguo2.html` (gốc + `static/ui`): ghép 3 chiều với bản V2 — giữ sửa riêng V6, thêm thanh tiến độ gộp tập, nút
    «Download all new seasons», «Updated: …» ở Ranking.
- **5 route «Test bản quyền» của trang Phim cũ luôn lỗi 500** (`/library/clear-samples`, `/library/enqueue-test`,
  `/library/test-url`, `/library/scan-queue`; `http_routes/routes_films.py`): gọi hàm không có trong `tools/lib_check`
  → nay gọi đúng `clear_samples` / `add_to_yt_queue` / `test_library_by_url` / `scan_all_lib_from_yt_queue`, đọc đúng
  trường films_ui gửi (như sidecar cũ). `/library/cut-sample` truyền độ dài vào chỗ «giây bắt đầu» (cắt 90 s thành bắt
  đầu từ giây 90) → nay `start_sec` / `dur_sec` riêng. Kết quả ok=false → 400. Test BQ ở /v6/ (kênh test) không đổi.
  **Cần restart server.**
- **«Model dự phòng» không có Aurora dù Aurora đang chạy**: Cài đặt AI chỉ coi Aurora «đã cấu hình» khi
  `pineline.config.json` ghi rõ AURORA_BASE_URL / CHATGPT_BASE_URL — phần chạy thật (core.machine) và check_env dùng cả
  địa chỉ mặc định `http://127.0.0.1:3377/v1`. Nay snapshot dùng cùng địa chỉ đó; Aurora đang trả lời → có trong danh sách.
  **Cần restart server + tải lại trang / app desktop** (UI desktop = /v6/, không cần build lại).
- **«Model dùng để dịch» (nhà cung cấp tùy chỉnh) báo N model nhưng thả xuống chỉ thấy 1**: ô cũ là datalist — đã có chữ
  thì trình duyệt chỉ gợi ý model khớp chữ đó. Nay danh sách chọn thật liệt kê đủ model dịch vụ trả về; ô gõ tay giữ cho
  model ngoài danh sách. **Ctrl+F5 trang.**
- **API key nhà cung cấp «Kiểm tra» OK nhưng bấm Lưu xong lại báo 401 sai key**: các ô key là `type="password"` →
  Chrome / WebView2 tự điền MẬT KHẨU đã lưu cho 127.0.0.1 vào các ô key (kể cả ô ẩn của bảng nhà cung cấp), bỏ qua
  `autocomplete="off"`; nút Lưu gom ô key không trống → ghi đè key đúng bằng mật khẩu cũ. Nay ô key là `type="text"` che
  bằng CSS (`input.secret`, không bị tự điền) và chỉ lấy giá trị người dùng thật sự gõ / dán (`typedKey`). Key được làm
  sạch khi lưu và khi đọc (ký tự vô hình, xuống dòng, ngoặc, chữ «Bearer »). `pineline.config.json` dạng UTF-16 (ghi bằng
  PowerShell `>`) đọc được; file hỏng → log + giữ bản `.unreadable-<giờ>` trước khi ghi (trước: im lặng coi như trống
  rồi lần lưu sau ghi đè mất cấu hình). **Cần restart server + F5 trang.** Key đã bị ghi đè thì dán lại một lần.
- **Port V2 — Hongguo Downloader mới (WinUI 2.0.17 / Engine 3.0.19)** (V2 `d291fac`). **Cần restart server.**
  - Browse trống «No results · rank_fallback»: Engine 3.x `feed.page` lỗi NPE («Could not load catalog feed: Object
    reference not set…») → `discover.channel` (cursor) + `feed.panel` (facets); thể loại cũ → kênh mới
    (short_play→live, comic_series→motion, ai_series→find, mặc định recommend). `rank_fallback` dùng đúng chart
    `ranklist_hot_sc`.
  - Chạy engine native theo `engine.json` của app (mở rộng %APPDATA% / %USERPROFILE%); `--save-folder` = saveFolder thật
    của app (`settings.json`), `HG2_SAVE_FOLDER` đặt tay thắng; log riêng theo instance + cổng
    (`engine-native-pineline-<instance>-<cổng>.log`) — Engine 3.x khoá file log độc quyền, V2 + V6 cùng tên thì lỗi.
  - Hot-reload marker `_FEED_DISCOVER_V` / `_ENGINE_SPAWN_V` (bridge nạp lại rpc cũ còn trong bộ nhớ).
- `scripts/hg_probe.py` — điều tra bản Hongguo 2 đang cài sau khi app tự cập nhật: phiên bản app / engine, file trong
  engine, tiến trình, log engine, và engine còn hiểu lệnh RPC nào (chỉ lệnh ĐỌC; lệnh ghi chỉ liệt kê). Che license key.
  Ghi `scratch\hg_probe_<giờ>.txt`.
- **Đăng song song: 1 cặp (job, kênh) có thể chạy 2 lần** (CI bắt được, test chập chờn): publish_job xong tự gọi
  «chạy tiếp hàng đăng» → có lúc 2 bộ điều phối song song, bộ thứ 2 cầm danh sách hàng đăng cũ và chạy lại lượt vừa
  xong (thực tế YouTube không bị đăng trùng nhờ kiểm «kênh này đã đăng», nhưng sinh tiêu đề AI thừa). Nay chỉ 1 bộ điều
  phối (`_dispatch_lock`), đọc lại hàng đăng ngay trước khi chạy 1 lượt, và kiểm lại hàng sau khi nhả khoá (không bỏ
  sót bản ghi mới). Test `test_concurrent_dispatchers_never_publish_twice`.

## 2026-12-01
- **«Chưa có Hongguo 2 trên máy» dù đã cài ở chỗ khác**: thư mục engine Hongguo 2 trước cứng
  `%LOCALAPPDATA%\HongguoWinUI\current\engine` (hoặc env `HG_ENGINE_DIR`). Nay: Cài đặt → Thư mục → «Engine Hongguo 2»
  (khoá `HG2_ENGINE_DIR`) > env > tự dò (bản cài theo phiên bản, `%LOCALAPPDATA%\Programs`, `Program Files`). Ô cài đặt
  báo «tự dò thấy …» / «chưa thấy». Thông báo lỗi chỉ rõ chỗ điền. `core/machine.hongguo_engine_dir`,
  `agents/hongguo_rpc.engine_dir`. Docs SETUP_MAY_MOI mục Hongguo cập nhật (bỏ Hongguo 1 :8000). **Cần restart server.**
  Thêm: app Hongguo 2 đang mở → dò thư mục engine theo tiến trình (java.exe của engine / HongguoWinUI.exe) — đúng cả
  khi cài ở chỗ lạ (WindowsApps, ổ khác).
  **Engine native**: Hongguo 2 bản mới không còn `runtime\bin\java.exe` + `lib\helper.jar` mà là
  `engine\hongguo-engine.exe` → trước «Chưa có Hongguo 2» dù đúng thư mục. Nay chạy
  `hongguo-engine.exe --data %APPDATA%\HongguoDownloader --save-folder <HG2_SAVE_FOLDER | LIBRARY_DIR | Videos\Hongguo> --log
  …\engine-native-pineline.log` (cùng kiểu app tự chạy); bản java cũ vẫn chạy. Dọn tiến trình chỉ nhận engine có log
  `engine-native-pineline.log` — không bao giờ đụng engine của chính app. **Cần kiểm trên Windows** (giao thức giả định
  như bản java: JSON-RPC stdio, engine.ready / app.hello).

## 2026-11-30
- **Tiếng Anh — bước lập hồ sơ phim từ ASR:** mẫu JSON riêng cho đích tiếng Anh (tên nhân vật / thuật ngữ bằng tiếng
  Anh, KHÔNG Hán Việt; không bảng xưng hô) — trước job EN vẫn ra thuật ngữ «Hán Việt» + bảng «ta/ngươi». Hồ sơ đưa vào
  prompt dịch EN bỏ mọi phần xưng hô kiểu Việt (`pipeline._plan_for_lang`), bỏ phân tích xưng hô + luật cặp xưng hô.
  Đo thật Keyora (DS): Lin Fan / Su Qing / Elder Wang; Heaven's Ruins, cultivation base, sect competition.
- **Cài / kiểm OmniVoice cho lồng tiếng Anh:** `scripts\install_omnivoice.bat` (`scripts/install/install_omnivoice.py`):
  dùng lại môi trường OmniVoice đang chạy (không cài đè) hoặc tạo `..\omnivoice_env` (torch cu128 + omnivoice), tải sẵn
  model Việt + `k2-fsa/OmniVoice`, đọc thử 1 câu tiếng Anh qua đúng worker Pineline, ghi cấu hình. `check_env`: mục
  «OmniVoice (python)» (import được không, GPU hay CPU) + «OmniVoice model tiếng Việt / tiếng Anh» (đã tải chưa).
  `install.py` ghi `OMNI_MODEL_EN` + nhắc chạy script. `docs/SETUP_MAY_MOI.md` mục 3b.
- **Dịch + lồng tiếng TIẾNG ANH** (mỗi job chọn ở «Thêm job» → «Dịch sang»: Tiếng Việt | English; nhớ lựa chọn).
  `core/lang.py` (request.target chuẩn hoá «Tiếng Việt» / «English»). Dịch simple: bộ prompt tiếng Anh
  (`stage_review.SYSTEM_PROMPT_EN` / `REPAIR_PROMPT_EN`, cùng schema JSON — trường `vi` = bản dịch đích), lập hồ sơ nhân
  vật «Trung → English» (tên nhân vật/thuật ngữ tiếng Anh); bỏ luật riêng tiếng Việt khi EN: kiểm xưng hô, bổ sung cặp
  xưng hô, gợi ý thành ngữ VI, chuẩn số «10 000». Lồng tiếng: VieNeu chỉ đọc tiếng Việt → job EN tự dùng OmniVoice với
  `language="English"` + model đa ngôn ngữ `OMNI_MODEL_EN` (mặc định `k2-fsa/OmniVoice`, 600+ ngôn ngữ, clone giọng);
  kiểm nghe lại (whisper) theo ngôn ngữ đích. Danh sách / chi tiết job có nhãn EN. Đo thật prompt EN qua relay Keyora:
  deepseek-v4.1-flash và glm-5.3-flash đều 20/20 câu, đúng tên/thuật ngữ. **Chưa thử giọng OmniVoice English trên
  máy Windows** (cần tải model k2-fsa/OmniVoice). Chưa đổi: dịch tên phim (title_vi) và metadata YouTube vẫn tiếng Việt.
  **Cần restart server.**
- **Đăng YouTube song song:** 1 video lên NHIỀU kênh cùng lúc và NHIỀU video lên 1 kênh cùng lúc. Mỗi lượt = cặp
  (job, kênh): khoá riêng `work/<job>/.upload.<kênh>.lock`; khoá toàn cục thành `YT_UPLOAD_CONCURRENCY` ô (1–4, mặc định
  2; Phim đã làm → «Cùng lúc»). Hàng đăng chạy tối đa N lượt song song (trước: tuần tự 1 video). Cùng 1 cặp không
  bao giờ chạy 2 lần; 2 kênh cùng đăng 1 video dài thì chỉ 1 luồng cắt phần. Danh sách «đang đăng» + tiến độ từng
  lượt qua SSE `auto_publish.state` (không polling), nút «Bỏ qua» riêng từng lượt (`POST /api/auto-publish/skip-current`
  {job_id?, account_id?}; không body = mọi lượt). Hết hạn mức YouTube → ngừng nhận lượt mới, lượt đang chạy làm nốt.
- **Đăng tiếp (resume upload):** phiên tải lên của YouTube lưu ở `data/yt_resume/` (theo kênh + file + kích thước +
  thời điểm sửa). Đứt mạng / restart server / tắt máy → lần đăng sau hỏi YouTube đã nhận bao nhiêu byte rồi tải TIẾP
  (phiên ≤ 6 ngày); phiên đã xong phía YouTube → nhận luôn video (không đăng trùng); file đổi / phiên hết hạn → tải
  mới. Lỗi mạng / 5xx tạm thời → tự thử lại đoạn đó (`next_chunk(num_retries=5)`) thay vì bỏ cả video.
- Test `v5/test_meta_and_thumb` không còn ghi manifest vào `work/` thật (lần chạy sau tưởng đã đăng → hỏng khi chạy
  riêng). **Cần restart server.**

## 2026-11-29
- **«Suy nghĩ» (reasoning_effort) riêng từng nhà cung cấp** (`<ENV>_REASONING_EFFORT`; trang nhà cung cấp + bảng Nâng
  cao). Đo thật relay Keyora (`docs/design/2026-11-29-keyora-bench.md`): glm-5.3-flash mặc định suy nghĩ dài — 20 câu
  hết 16384 token, nội dung rỗng; chỉ `reasoning_effort: low` tắt được (thinking disabled / enable_thinking false /
  none đều không). Dịch vụ không nhận tham số → tự bỏ rồi gửi lại. Bảng cỡ lô × trần output cho cả 2 model.
- **Trần output (max_tokens) của nhà cung cấp tùy chỉnh chỉnh ngay ở trang nhà cung cấp** (trước chỉ ở bảng Nâng cao).
  Kiểm thực tế với relay Keyora (user): 8192 là trần Pineline tự gửi (`<ENV>_MAX_TOKENS`, mặc định 8192), không phải của
  relay — DS/GLM 16384 qua 150/150 câu. Nâng trần → lô tự to theo ((trần − 600) ÷ 90 câu). Phản hồi rác rất ngắn
  (< 1500 ký tự) không bị coi là «cụt» nên không chia đôi lô oan.
- **Giới hạn riêng từng nhà cung cấp AI** (dịch vụ trung gian giới hạn in/out, vd Keyora/DS-flash: lô 100 ổn, 150+ cụt):
  Cài đặt → AI → «Lô tối đa (câu)» (`<ENV>_LOT_MAX`) và «Trần input (token)» (`<ENV>_MAX_INPUT_TOKENS`, phim dài tự chia
  chương cho vừa); có ở bảng Nâng cao (mọi nhà) và trang nhà cung cấp tùy chỉnh. Không ghi cứng theo tên model, không
  tách pipeline (cùng stage_review). Lô bị CỤT (JSON dở) chia đôi chạy lại ngay (tối đa 2 lần) thay vì đợi lượt thử lại
  cuối. Cỡ lô mặc định vẫn ≤ (trần output − 600) ÷ `SIMPLE_OUT_TOKENS_PER_LINE` (90) → trần 8192 ≈ 84 câu/lô.
- **Bỏ hẳn phần 9router còn sót:** cấu hình mẫu không còn đặt model mặc định `ollama/…-cloud` (máy mới dùng mẫu sẽ bị
  chặn model) → `local`; trang cài đặt cũ mặc định Trợ lý `local`; bỏ khoá `CLOUD_LLM_*`, hàm
  `machine.cloud_llm_base_url`, hướng dẫn 9router trong `docs/SETUP_MAY_MOI.md`. Giữ bước chặn: cấu hình cũ còn model
  `ollama/…-cloud` vẫn tự chạy bằng AI trên máy / báo đổi model.
- **`pineline.config.json` thôi nằm trong git** (đã có trong .gitignore nhưng vẫn bị theo dõi từ commit đầu): mỗi lần
  repo sửa bản mẫu thì `git pull` trên máy thật báo «local changes would be overwritten», và có nguy cơ commit nhầm
  API key lên repo public. Nay là file RIÊNG của máy (mẫu: `config/pineline.config.example.json`,
  `config/pineline.config.rtx5060ti.json`). 2 test `test_chatgpt_route` dùng file cấu hình tạm thay vì file của repo.
- **Job xong ngoài hàng chờ («Chạy tự động», «Chạy», làm lại 1 bước) tự đăng lên kênh đã gán** — hook ghi manifest
  (`server._publish_on_done_hook`); trước chỉ runner hàng chờ + ghép Full nền làm việc này. Xoá job gỡ luôn bản ghi
  hàng đăng YouTube của job (+ part). **Cần restart server.** (`docs/fixes/2026-11-29-bughunt-dot3.md`, mục cuối)
- **Soát lại sau sửa đợt 2–3** (4 subagent; `docs/fixes/2026-11-29-bughunt-dot3.md` mục «Soát lại»). **Cần restart server
  + sidecar.** Dừng rồi Chạy lại: lượt mới đợi lượt cũ thoát hẳn, không còn chạy chồng / mất Dừng; không xoá được job
  đang chạy, vừa Dừng, đang ghép Full hay part đang bận; «Chạy» phim ≥ 3 h đi đường tự chia part; job xong ngoài hàng
  chờ vẫn tự đăng kênh đã gán; video quá dài không chặn hàng đăng; hàng đăng không xả bản ghi của instance khác; key chỉ
  có trong config.json (Trợ lý AI) đọc lại được; chia part cắt đúng keyframe cả với fps phân số và MKV; tập ngắn không
  hỏng ASR vì 1 đoạn lỗi.
- **Sửa đợt 3 sau soát lỗi** (37 lỗi P2/P3 — `docs/fixes/2026-11-29-bughunt-dot3.md`). **Cần restart server + sidecar.**
  - Hàng chờ: job cha đợi ghép Full xong mới báo (A7); bấm Chạy job đã trong hàng gỡ tạm dừng (A8); không giữ hàng
    chờ của cây khác (A9); mọi thay đổi hàng chờ cập nhật UI (E6); không xoá job đang giữ ghế, xoá thì gỡ khỏi hàng (E7).
  - AI: Aurora tối đa ~10 phút / lô, không tự đổi model khi máy chủ treo (B4); model tiền tố lạ báo lỗi (B5); để trống
    model không dùng giá trị cũ (B6); phần «suy nghĩ» không thành câu trả lời (B7); Trợ lý chạy được với nhà không có
    tools (B8); bắt model đánh số lệch ±1 (B9); lưu AI máy / nhà tùy chỉnh đánh thức job chờ soát (B10); lưu cấu hình
    có khoá (B11); pair_fill giữ model chính (B12); đổi tên nhà tùy chỉnh giữ giới hạn (B13).
  - ASR: mốc ForcedAligner không trôi vì dấu câu (C4); nano_fa không dùng kết quả Nano dở / audio cũ (C6); Paraformer
    --slice không trùng câu (C8).
  - YouTube: kênh mất / hết hạn đăng nhập báo rõ, không đăng nhầm kênh (D6, D12); 3 nút gộp phim của films_ui chạy
    trên server (D8); render lại thì đăng lại đủ phần (D10); công tắc Tự đăng films_ui đúng (D11); không xoá phim đang
    đăng (D13); kênh sau lỗi không kẹt «đang đăng» (D12).
  - Giao diện: báo đúng khi Chạy job đã xong (E3); lưu cookie Bilibili không báo lỗi giả (E4); số tập đúng khi chọn
    một phần (E5); lỗi tạo job có chi tiết, hộp xoá phim có tên (E8); Test BQ không cần ổ Z: (E2).
  - Thư viện: sidecar không dùng chung hàng gộp V2 (F2); tải thêm tập sau gộp → «cần gộp lại» (F3); phim ngoài thư mục
    gốc thao tác được (F4); hai hàng gộp không gộp cùng bộ (F5); gộp feeder không trộn copy/encode (F6); nhận «đã làm»
    qua junction (F7); Canva theo instance (F8); ffmpeg gộp có timeout, khoá preflight không ăn CPU, migrate_work theo
    instance (F9).
- **Sửa đợt 2 sau soát lỗi** (`docs/fixes/2026-11-29-bughunt-dot2.md`). **Cần restart server.**
  - C3 Fun-ASR-Nano không còn nuốt lỗi từng đoạn: thử lại (hết VRAM → dọn VRAM), mất > 2% thoại
    (`ASR_MAX_FAILED_RATIO`) / hết VRAM / lỗi VAD → bước ASR lỗi thay vì «xong» thiếu câu.
  - C2 chia part phim dài: mốc cắt dời về keyframe → bản Full không lặp vài giây ở chỗ nối, mốc ASR part sau đúng.
  - B1 đổi model Soát & dịch khi job đang chạy có hiệu lực ngay lô sau; vá bằng dự phòng không bị đổi ngầm.
  - B2 một lô bị từ chối (kiểm duyệt / quá lớn / vượt ngữ cảnh) chỉ lô đó đi dự phòng, model chính không bị bỏ 10 phút.
  - B3 dự phòng sang AI trên máy: không gửi cả phim (`SIMPLE_LOCAL_PREFIX_TOKENS`, 6000), giới hạn request đồng thời.
  - A3 chạy job từ link: giữ claim tới khi ASR+dịch xong (không còn dịch chồng). A4 Dừng rồi Chạy ngay: lượt mới đợi
    luồng cũ thoát (≤ 10 s, `STOP_CLAIM_WAIT_SEC`; treo > 30 s `STOP_GRACE_SEC` thì bỏ claim cũ). A5/A10 Dừng job cha
    dừng cả part; chạy lại job cha xoá cờ Dừng của part.
  - C5 engine con bị kill cả cây (Demucs/ffmpeg cháu không còn giữ VRAM). C7 Demucs có lại % tiến độ.
  - F1 gộp tập qua đường cũ (feeder, Trợ lý AI) kiểm tập trước — thiếu/hỏng thì không gộp, không dọn tập lẻ.
  - D5 restart giữa lúc đăng YouTube → khởi động chạy tiếp hàng đăng. D9 «Bỏ qua video đang đăng» có tác dụng ở mọi
    bước (sinh tiêu đề, cắt phần, giữa 2 phần).
- **Sửa đợt 1 sau soát lỗi** (`docs/reviews/2026-11-29-bughunt.md`). **Cần restart server.**
  - D1–D4 **đăng YouTube trùng / nhầm kênh**: `publish_job` ghi bản ghi hàng đăng kèm kênh (trước thiếu → đăng lần 2 lên
    kênh mặc định); đã đăng ĐÚNG kênh thì không bao giờ đăng lại (kể cả force); vòng quét 60 s không tự đăng job đã gán
    kênh và giao hàng đăng cho luồng drain (giữ kênh / chế độ / hẹn giờ); hết hạn mức → nghỉ 3 giờ
    (`YT_QUOTA_COOLDOWN_SEC`), đăng tay vẫn thử ngay.
  - A1 **gốc «job xong vẫn báo đang chạy»**: hook cập nhật danh sách áp bản manifest TRÊN ĐĨA (hai lần ghi lệch thứ tự
    không còn để lại «running» cũ); watcher so (mtime_ns, size) và đọc lại file vừa đổi < 2 s (Windows mtime thô);
    quét heal đồng bộ lại danh sách khi đĩa không còn running.
  - A2 job HOLD / chờ soát hiện «đang chạy»: lượt chạy kết thúc «held» / «stopped» trả bước đánh running đầu lượt về Chờ.
  - A11 Dừng job tải từ link rồi chạy lại → tải thoát ngay, kẹt: `_clear_stop` xoá cả cờ dừng của module tải.
  - C1 FireRed lỗi giữa chừng → «Tiếp tục» đánh ASR xong với bản dở: nay chạy lại ASR (không tách giọng lại).
  - A6/C9 ghép bản Full ghi file tạm rồi thay nguyên tử; output.mp4 của job cha chỉ tính «Full» khi `split_info.status
    = merged`; ghép lỗi không còn xoá mất bản cũ.
  - D7 «Kiểm» / «Kiểm bản quyền tất cả» luôn lỗi 500: thêm `check_block.check_jobs / check_all`.
  - E1 Phim chờ làm: máy chưa có thư mục thư viện → hiện lại ô «Dùng thư mục này».
- **Video dài hơn 12 giờ tự chia phần khi đăng YouTube** (YouTube không nhận video > 12 h / > 256 GB). Trước: tự đăng
  TỪ CHỐI file > 11,5 h. Nay (`services/yt_split.py`, mặc định bật): file dài hơn `YT_SPLIT_MAX_HOURS` (11,5) → cắt N
  phần đều nhau (mốc dời về khoảng lặng gần nhất ±90 s), cắt không nén lại (`-c copy`, phần có thể chồng vài giây,
  không hụt), đăng lần lượt «<tiêu đề> (Phần k/N)», mô tả phần sau có link các phần trước. Lỗi / «Bỏ qua» giữa chừng
  → đăng lại tiếp từ phần chưa đăng (`manifest.yt_upload_parts[kênh]`), không đăng trùng. Phần cắt ở
  `work/<job>/yt_parts/` (cần chỗ trống ≈ bằng file gốc), tự xoá khi mọi kênh đã gán đăng xong; `output.mp4` giữ
  nguyên. Tab «YouTube» của job báo trước «sẽ chia N phần» + link từng phần. Tắt: `YT_AUTO_SPLIT=0`.
  **Cần restart server.**

## 2026-11-28
- **Nhà cung cấp AI tùy chỉnh** (Cài đặt → AI dịch → «+ Thêm nhà cung cấp khác…»): dùng mọi dịch vụ có API chuẩn
  OpenAI — OpenAI, Gemini, OpenRouter, Groq, Mistral, xAI, Moonshot, Anthropic (mẫu điền sẵn địa chỉ) hoặc máy chủ AI
  riêng. Khai tên ngắn + địa chỉ + key → «Kiểm tra» lấy danh sách model → chọn model → «Chuyển sang». Model gọi dạng
  `<tên>/<model>`, dùng được ở mọi chức năng, làm dự phòng, Trợ lý. Lưu `CUSTOM_PROVIDERS` + `CUSTOM_<TÊN>_API_KEY`
  trong pineline.config.json (không lên git); thêm / xoá có hiệu lực ngay, **không cần restart** (chỉ cần restart
  server 1 lần để có code mới). Xoá bị từ chối khi còn chức năng đang dùng.
  `engines/providers/custom.py`, `core/ai_models.save_custom_provider / remove_custom_provider`,
  `POST/DELETE /api/v6/ai/custom-provider`.
- Nhà cung cấp API từ chối tham số chuẩn (400: JSON mode, `max_tokens`→`max_completion_tokens`, temperature) → tự
  bỏ / đổi tham số rồi gửi lại (`_openai._autofix_400`, không tính là lần thử).
- Cài đặt → AI dịch: chọn nhà cung cấp bằng danh sách thả xuống (nhóm «Có sẵn» / «Tùy chỉnh») thay cho lưới thẻ.

## 2026-11-27
- **Job đã xong vẫn báo «đang chạy»**: quét nền mỗi 60 s (`server._stale_running_sweep_once`) — job báo running mà
  không phải job hàng chờ đang chạy, không còn tiến trình và manifest 3 phút không đổi → chữa trạng thái (log
  `[heal-sweep]`). **Cần restart server.**
- **Sửa 9 lỗi V6 giống V2** (`docs/fixes/2026-11-27-port-v2-11-17-to-27.md` mục «Đã sửa»): kiểm tập trước gộp + «Gộp
  bỏ qua tập lỗi»; xoá job xoá cả part `_pNN`; «Bỏ qua video đang đăng» huỷ thật upload trong server; Test hàng loạt
  theo dự án ưu tiên; VIENEU_BATCH mẫu 16; gộp job feeder re-encode mọi phần; prompt ảnh bìa bản ngắn (chữ Việt có
  dấu); HOLD nhường ghế sau 30 phút (`QUEUE_HOLD_YIELD_SEC`); pair_fill có model dự phòng. **Cần restart server.**
- **Films UI / Kênh test: bỏ thông tin đăng nhập V2 ghi cứng**: `tools/lib_check.list_yt_accounts` trả tài khoản mặc
  định «Sage Review» + Gmail của V2 khi không đọc được yt_uploader → nay lấy kênh V6 (services/yt_accounts), không có
  → []. Films UI / test_channel bỏ tên kênh V2 «Sai Kira» làm mặc định (trước hiện «🟢 Sẵn sàng (Sai Kira)» dù chưa
  đăng nhập) và «Sage Review» trong lời giới thiệu.
- **«Phim chờ làm» không hiện phim đã tải**: Hongguo 2 chưa mở / lần đầu trả rỗng → trước rơi về `LIBRARY_DIR`
  (máy mới không có `D:\Lib`) → danh sách trống. Nay nhớ thư mục Hongguo 2 lần trước (`data/hg_last_library.json`,
  gitignore); phim Hongguo báo ở thư mục ngoài gốc vẫn hiện; thiếu thư mục → ô nhập «Dùng thư mục này» + «Quét lại».
- **Tab «YouTube» trong chi tiết job**: tích 1 hoặc NHIỀU kênh, chọn chế độ / hẹn giờ. Job chưa xong → render xong tự
  đăng lên các kênh đã chọn; job đã xong → «Đăng ngay». Mỗi kênh đăng 1 lần (`manifest.yt_uploads[kênh]`), hiện link
  từng kênh, «đang chờ đăng», «Bỏ tự đăng». `publish_to.accounts=[{id, channel}]` (đọc được dạng cũ 1 kênh). Hàng đăng
  `auto_publisher` theo (job, kênh) — trước đăng kênh A xoá luôn bản xếp kênh B của cùng job. Route
  `/api/v6/yt/job/{id}` → `services/yt_publish.job_status / set_job_targets`.
- **Công tắc «Tự đăng khi render xong» bật/tắt được**: trước bị khoá theo cờ instance `auto_publish=false`. Nay
  `server.auto_publish_on()` = cờ instance HOẶC công tắc app (`AUTO_PUBLISH` trong pineline.config.json); render xong
  đăng lên kênh ★ (job có kênh riêng thì theo kênh đó).
- Port fix V2 17→27/11 (`docs/fixes/2026-11-27-port-v2-11-17-to-27.md`).


## 2026-11-24
- **Kênh YouTube chọn ngay khi tạo job:** hộp «Thêm job» (Link / File trên máy) có ô «Làm xong tự đăng lên kênh» —
  tạo xong gán kênh luôn (`/api/v6/yt/targets`, như «Đăng lên kênh…»), nhớ lựa chọn lần trước. Trước chỉ gán được sau.
- **Thêm kênh khi trình duyệt chặn 127.0.0.1:** sau «+ Thêm kênh», khung Kênh YouTube hiện link đăng nhập (chép sang
  trình duyệt / máy khác) + ô dán địa chỉ trang lỗi cuối (`…/test-channel/callback?code=…`) → «Hoàn tất thêm kênh»
  (`POST /api/v6/yt/finish`, `services.yt_accounts.finish_from_pasted`; redirect_uri lưu trong phiên chờ).
## 2026-11-21
- **Lỗi ghi đúng bước**: `_queue_run_one._failed` trước luôn ghi lỗi lên bước ĐẦU của lượt chạy → render lỗi mà «Dịch»
  báo «bước mux lỗi…» (còn đè trạng thái Xong của Dịch). Nay ghi lên bước thật sự hỏng (tải nguồn / bước có lỗi / bước
  chưa xong đầu tiên), không đè bước Xong / bước đã tự ghi lỗi; bước đánh «running» lúc bắt đầu mà không hỏng → về Chờ.
  Job cũ bị ghi nhầm được sửa lúc khởi động server và lúc chạy lại (`_heal_misattributed_fail`).
- **ffmpeg mới (9.x, gyan.dev) bỏ `-vsync`** → render lỗi «Unrecognized option 'vsync'» ở bước tách keyframe che phụ đề
  Trung (`engines/ocr.py`). Nay dò 1 lần: có `-fps_mode` → `-fps_mode passthrough`, không (ffmpeg < 5.1) → `-vsync 0`.
- **Mỗi kênh YouTube một OAuth client riêng** (giảm dấu hiệu «kênh liên quan», quota riêng mỗi project): nhiều client
  lưu `data/yt_accounts/clients/<số project>.json` (thêm bằng file JSON, đặt tên); «+ Thêm kênh» chọn client (mặc định
  client CHƯA gán kênh), dùng chung phải xác nhận + kênh hiện cảnh báo «chung client với …»; gỡ client chưa dùng.
  Token mỗi kênh mang client của nó (làm mới token đúng client). Vẫn nhận client_secret.json cũ / project Kênh test.
- Kênh YouTube: chưa có OAuth client → khung «Kênh YouTube» hướng dẫn 5 bước Google Cloud + chọn / dán file JSON →
  lưu `data/yt_accounts/client_secret.json` (`POST /api/v6/yt/client`); cũng nhận `client_secret.json` của Kênh test.
- **Cấu hình lồng tiếng có hiệu lực không cần restart**: `clone_tts` đọc lại VIENEU_PY / VIENEU_DEVICE / VIENEU_BATCH /
  OMNI_* / HF_HOME mỗi lần chạy (trước chụp 1 lần lúc import). Còn cần restart: cờ instance (instances/*.json) và
  biến môi trường hệ thống (JOB_WORKERS, QUEUE_*…).
- **Mỗi job một kênh YouTube**: Công việc → tích job → «Đăng lên kênh…» chọn kênh → «Gán kênh đăng» (`publish_to` trong
  manifest qua `job_state.set_publish_target`). Render xong job TỰ ĐĂNG lên đúng kênh đã gán (không phụ thuộc cờ
  `auto_publish` vì người dùng chọn rõ); job đã xong chưa đăng → xếp đăng ngay; «— Bỏ tự đăng —» gỡ. Dòng job hiện
  «▶ YT: <kênh>» / «✓ đã đăng YouTube». Route `/api/v6/yt/targets` → `services/yt_publish.set_targets / publish_on_done`.
- **Đăng YouTube V6 — nhiều kênh**: «Phim đã làm» có khung «Kênh YouTube» (+ Thêm kênh = đăng nhập Google trong app,
  Đặt mặc định, Gỡ), chọn kênh khi đăng, tích nhiều phim → «Đăng N phim đã chọn» lên kênh đang chọn (đăng lần lượt,
  bỏ phim đã đăng), cột «Kênh» cho biết phim đăng ở kênh nào. Kênh lưu `data/yt_accounts/` (gitignore; không cần thư
  mục yt_uploader); OAuth client = `data/yt_accounts/client_secret.json` hoặc project «Kênh test», callback chung
  `/test-channel/callback` (state `yt-…`). `auto_publisher`: `account_id` đi suốt hàng đăng → upload, kênh V6 ưu tiên
  trước yt_uploader, ghi tên kênh thật (trước ghi cứng «Sage Review»). Tiêu đề/mô tả/tags: Aurora lỗi → AI dịch chính.
  Route mỏng `/api/v6/yt/*` → `services/yt_accounts`, `services/yt_publish`.
- **Lồng tiếng GPU hay CPU**: ghi `tts.device` (từ dòng «vieneu ready backend=… engine.device=…»), thẻ Lồng tiếng hiện
  «chạy GPU/CPU»; `check_env` kiểm torch CUDA trong vieneu_env.
- **Tên phim tiếng Việt**: Cài đặt → AI dịch → «Tên phim tiếng Việt» (bật = `TITLE_TRANSLATE=1`, cộng với cờ instance
  `title_translate`) + nút «Dịch tên các job hiện có». Dịch tên job + tên bộ bằng model «Soát & dịch» chính (vd DeepSeek)
  + chuỗi dự phòng (trước: `TRANSLATE_MODEL` = llama local → máy không chạy llama thì không dịch được). Model local mới
  chờ lúc ASR/TTS chạy (tránh tranh VRAM). Route mỏng `/api/v6/titles` → `services/title_vi`.
- **Second Brain OFF thì không HOLD**: `_auto_gpu` vẫn quét chất lượng + HOLD «N high QA» trước TTS dù instance
  `agent_brain=false` → nay bỏ qua khi cờ tắt.
- **«Chạy tiếp» khi job đang giữ ghế hàng chờ** (HOLD qa_brain / qa_gate…): trước báo «job đang chạy rồi» (job là
  `current` của hàng chờ) → không gỡ được HOLD. Nay chỉ từ chối khi có bước thật sự đang chạy; job giữ ghế → gỡ HOLD,
  vòng giữ ghế tự chạy tiếp.
- **Bấm Chạy job đã nằm trong hàng chờ không chạy** (vd sau restart, `queue_autostart=false`): `queue_add` chỉ bật
  worker khi thêm được job MỚI → hàng chờ đứng «1 job đang chờ». Nay có job trong hàng là bật worker.
- **Vài câu sót chữ Hán không còn chặn cả job**: sau mọi lượt vá (+ model dự phòng) còn ≤ max(10, 1%) câu có chữ Hán →
  gỡ chữ Hán, giữ phần Việt, đánh cờ mềm `cjk_stripped` (xem lại ở Lời thoại) và chạy tiếp; quá ngưỡng / gỡ xong không
  còn chữ Việt → park như cũ. `SIMPLE_CJK_STRIP=0` tắt, `SIMPLE_CJK_STRIP_MAX` đặt ngưỡng.
- Hàng chờ báo UI mỗi lượt chạy kết thúc + lý do lỗi (vd «chưa chọn giọng») ghi lên job — không còn đứng «chuẩn bị».
- Watchdog chỉ in sớm (60 s) ở bước nhanh (chuẩn bị / chờ GPU); bước dịch/TTS/render > 1 giờ mới in.
- Cài đặt → Video → «Chống trùng nội dung»: mất nhãn từ mục thứ 2 (map truyền index thành `solo`) → hiện lại nhãn.
- **Watchdog hàng chờ**: job đứng 1 bước > 60 s (`QUEUE_STUCK_SEC`) → in ngăn xếp các luồng (`[queue-watchdog]`) ra
  console = biết kẹt ở dòng nào (không áp cho lúc giữ ghế chờ thử lại / chờ người).
- Ghi trạng thái job khi không có manifest.json → báo lỗi, KHÔNG lấy khoá (trước: đẻ thư mục rác
  `<job_id>/manifest.json.lock` ở thư mục gốc repo khi gọi nhầm bằng job_id — vd `f86f71e388f2_p0x`, `jobA`).
- **Sửa lỗi nghiêm trọng (do bản 2026-11-20 gây ra): «Chạy» không gỡ cờ Dừng cũ.** Hàm ghi lý do dừng mới đặt TRÙNG tên
  `_clear_stop` với hàm xoá cờ Dừng (`.stop` + `_STOP_JOBS`) → che mất hàm đó; job từng bấm «Dừng» thì mọi lần «Chạy» /
  «Chạy bước này» sau đó dịch dừng ngay sau plan («simple · đã dừng theo yêu cầu»). Đổi tên `_clear_last_stop` + test
  chặn hàm trùng tên trong server.py.
- **Máy chưa có Aurora**: thẻ «DeepSeek» ở Cài đặt → AI trước áp bộ «Khuyến nghị» (lập hồ sơ nhân vật + Trợ lý dự
  phòng = Aurora) → không có Aurora thì plan luôn lỗi, job dịch xong đứng chờ. Nay Aurora không trả lời (dò thật
  `GET /models`, `ai.aurora.reachable`) → áp «Tất cả DeepSeek». `FIRERED_ROOT` trỏ cây V2 (`Z:/PinelineV2/…`) xoá khỏi
  pineline.config.json (trống = vendor/FireRedASR2S).
- **Hàng chờ nói job đang LÀM GÌ / CHỜ GÌ**: `job_queue.set_phase` — thanh hàng chờ + cột «Đang làm» hiện bước hiện tại
  (chuẩn bị, tải nguồn, chờ tới lượt GPU, ASR, dịch, soát, kiểm chất lượng, cổng QA, TTS, render, part i/N…) và khi
  job GIỮ GHẾ: lý do + «tự thử lại sau ~N phút» hoặc «CHỜ NGƯỜI DUYỆT — bấm Chạy tiếp». Trước: chỉ «Đang chạy «…»» dù
  job đang đứng chờ → «bấm chạy mà không có gì xảy ra».
- Bước Dịch «Chờ» không còn bị ghi đè thành «đủ bản dịch» (che lý do thật: soát dở / AI lỗi / HOLD) — chỉ khi đã xong.
- **Chỉ còn 3 loại AI: nhà cung cấp API (deepseek/…, alibaba/…), Aurora (chatgpt/…), AI trên máy (local)**. Bỏ hoàn
  toàn router 9router / LAN: `LLM_BASE_URL`, `AGENT_BASE_URL`, `CLOUD_LLM_*` KHÔNG còn được đọc; model `ollama/…-cloud`
  báo đổi model; `LLM_MODEL` kiểu 9router → «local». Sửa lỗi Trợ lý AI «local» gọi nhầm `127.0.0.1:3377` (config cũ
  `AGENT_BASE_URL` trỏ cổng Aurora) → nay luôn tới llama-server (`LLAMA_BASE_URL`, Cài đặt → AI → AI trên máy).
  `check_env` báo khoá thừa còn trong pineline.config.json.
- **Bấm «Chạy» là chạy thật**: gỡ dấu tạm dừng HỆ THỐNG tự đặt trên job (chờ thử lại soát, soát lỗi 3 lượt
  `review_failed`, chờ part) + bộ đếm lượt thử — trước: dấu cũ còn → dịch xong lại dừng / nhảy thẳng review_failed.
  HOLD QA / người đặt vẫn giữ (nút «Chạy tiếp»). Hàng chờ đang tạm dừng (nhiều job lỗi liên tiếp, giữ qua restart) →
  bấm Chạy gỡ tạm dừng luôn.
- **AI dịch lỗi (hết tiền / key sai / mất mạng) có dự phòng tự động**: chuỗi `SIMPLE_FALLBACK_MODEL` → AI trên máy
  (llama-server, nếu đang chạy; `SIMPLE_LOCAL_FALLBACK=0` để tắt) cho cả soát/dịch, vá và lập bảng nhân vật. Model
  vừa hỏng bị bỏ qua trong lượt đó (lô sau đi thẳng dự phòng, không chờ thử lại mỗi lô); lượt sau dò lại model chính.
- **Đổi model / key trong Cài đặt có hiệu lực ngay**: lô dịch kế tiếp dùng model mới (model bị thay trong Cài đặt),
  job đang chờ thử lại soát / soát lỗi 3 lượt được xếp chạy lại ngay (`services/translate_wake`).
- **Làm tiếp sau lỗi / restart**: luồng dịch vốn giữ câu đã dịch (chỉ gửi AI câu còn thiếu — có test); nay ghi rõ
  «làm tiếp: đã dịch N/M câu, chỉ dịch K câu còn lại» thay vì trông như dịch lại từ đầu.

## 2026-11-20
- **Thư viện báo «lỗi» dù job đã xong**: `core/film_db._status_of` chỉ xét 5 bước chính và «render xong» thắng (trước:
  bước phụ còn dấu failed cũ → lỗi). films.db cập nhật ngay khi trạng thái job đổi (write hook), không chờ mở tab
  Thư viện / cờ feeder.
- **Tên bộ phim trên danh sách job**: tên hợp tập Bilibili (tiếng Trung) được dịch sang Việt cùng lúc dịch tiêu đề
  (`group_title_vi`, 1 lần cho cả bộ; theo cờ instance `title_translate`), hiện 1 dòng cắt gọn, rê chuột xem đủ + bản gốc.
- **Tổng quan job hiện số câu**: thẻ ASR «N câu · thời lượng đã nghe · engine», Dịch «N câu · thiếu M», Lồng tiếng
  «thiếu tiếng M câu» (đọc `n_segments`/`n_missing` sẵn có trong manifest).
- **Job cha auto-split (video ≥3h) báo lỗi đúng chỗ**: trước đây khi các part chưa xong, job cha hiện «Lỗi ở Nhận dạng
  tiếng (ASR): pipeline kết thúc nhưng output chưa hoàn chỉnh» dù ASR của part đã xong. Nay lỗi nằm ở bước Ghép và kể
  từng part chưa xong + lý do (`p02 dừng ở Dịch: …`, `p03 lỗi ở Lồng tiếng: …`); chạy lại job cha gỡ dấu «ASR lỗi» cũ.
  `_auto_gpu` dừng giữa chừng không lỗi/HOLD (dịch chưa đủ, cổng dịch chưa qua, lỗi giữa 2 bước) giờ ghi `last_stop`
  vào manifest → cột «Đang làm» hiện «Đã dừng: …» (`state/index.summarize` thêm `stop_note`).
- **Port fix V5 17–20/11** (`docs/fixes/2026-11-20-port-v5-11-17-to-20.md`): Dừng job không còn treo hàng chờ khi job
  xếp sau job khác trên GPU; vá xong còn sót chữ Hán / câu trống → 1 lượt vá bằng model dự phòng (thay vì park); lập bảng
  nhân vật lỗi → model dự phòng; Trợ lý hiểu id job rút gọn (`9aa089_p01`). Chưa port: prompt thumbnail mới, kiểm tập khi
  gộp (`hg_merge_check`).
- **Công việc — quản lý job + hàng chờ**: thanh lọc trạng thái có đếm (Tất cả / Đang chạy / Hàng chờ / Lỗi / Tạm dừng /
  Chưa chạy / Xong; nhớ lựa chọn); bảng xếp job trong hàng chờ theo đúng thứ tự sẽ chạy («chờ #n»), hiện bộ phim + tập
  (`tập 2/10`), job lỗi hiện bước lỗi + lý do ngay trên dòng; **«Thứ tự hàng chờ»**: đưa lên đầu / lên / xuống / gỡ từng
  job, «Sắp theo bộ / tập»; **«Chạy lại N job lỗi»** (làm tiếp từ bước lỗi); **«Xoá job đã chọn»** (nhiều job, hỏi xác nhận,
  không xoá job đang chạy). `state/index.summarize` thêm group_title / group_index / group_total / failed_stage / error.
- **Tab «Lời thoại»** (trước «Bản dịch") hiện **lời gốc ASR** khi job chưa dịch: `/api/v6/jobs/{id}/script` không có
  script.json → trả câu Trung từ asr.json (`source: "asr"`), có tìm kiếm; trước chỉ báo «chưa có bản dịch».
- **Dịch có model dự phòng** `SIMPLE_FALLBACK_MODEL` (Cài đặt → AI dịch → «Dự phòng khi AI dịch chính lỗi»): lô nào model
  chính hỏng hẳn (mất mạng, hết tiền / quota, key sai, 5xx sau khi cloud_retry đã thử lại) → dịch bằng model dự phòng.
  Lô hỏng JSON vẫn để luồng soát tự thử lại (không đổi model); Dừng không chuyển dự phòng.
- **Sửa Trợ lý AI chọn «local»**: model AI trên máy (`local` / `llama` / `llama/…`) gọi llama-server ở Cài đặt → AI trên
  máy (`LLAMA_BASE_URL`) — trước gửi tới `AGENT_BASE_URL` / `LLM_BASE_URL` (config cũ trỏ cổng / máy khác) nên lỗi, rồi
  rơi sang dự phòng Aurora :3377 và chỉ báo lỗi Aurora. Nay lỗi ghi đủ «model chính | dự phòng». `AGENT_BASE_URL` đặt
  riêng vẫn được tôn trọng.


## 2026-11-19
- **V6 portable — bỏ phụ thuộc máy cũ (V2/V5, ổ D:/Z:)** khi chạy:
  - `instances/v6.json`: `work_root` = `./work`, `temp` = `./scratch/tmp` (tính từ gốc cây; trước D:/PinelineV6_work).
    Máy muốn để job ở ổ khác: `instances/v6.local.json` (không vào git, đè khoá bất kỳ), vd
    `{"work_root": "E:/PinelineV6_work", "temp": "E:/PinelineV6_tmp"}`. `run_v6` tự tạo work_root/temp.
  - FireRed: `config.json` bỏ `FIRERED_ROOT=Z:/PinelineV2/...`, `FIRERED_MODELS=D:/AI_CACHE/firered`; `core.machine.firered_paths`
    gặp đường dẫn không tồn tại (config chép từ máy khác) → bản `vendor/FireRedASR2S` + `pretrained_models` trong cây.
    `install_firered_asr.bat` / `download_firered_models.py` tải model vào `vendor/FireRedASR2S/pretrained_models`.
  - `scripts/setup_f1_links.bat`: không còn junction sang `Z:\PinelineV5` / `D:\PinelineV6_work`; tạo `work`,
    `scratch\tmp`; tuỳ chọn chép `models\`, `cookies\` từ thư mục nguồn (`setup_f1_links.bat E:\PineLineV6`).
  - `check_env`: kiểm work_root/temp của instance (thay `ROOT/work`).
- **Chặn LAN ở mọi đường gọi LLM** (không chỉ dự phòng): `AURORA_BASE_URL`/`CHATGPT_BASE_URL`, `LLAMA_BASE_URL`, Ollama
  (`OLLAMA_BASE_URL`), Meta Studio, nút «Thử kết nối LLM» (khi lấy từ config), `engines.llm.BASE_URL`, `check_env`.
  Địa chỉ 192.168.x/10.x/172.16–31.x → bỏ (log 1 lần), dùng local; mở lại `ALLOW_LAN_LLM=1`. URL gõ tay khi thử kết nối giữ nguyên.
  `check_env`: báo rõ LLM_BASE_URL LAN bị bỏ, model `ollama/…-cloud` (9router) không còn chạy được.

## 2026-11-17
- **Sửa: job dịch dở bị đẩy sang luồng cũ (NMT + `local`) thay vì DeepSeek.** Job có sẵn `script.json` (chép từ V2 /
  dịch dở) bị `translate_simple.cfg.job_pipeline` ĐOÁN là luồng cũ (`translate_pipeline_why=inferred`) → `run_translate`
  chạy NMT rồi dịch bằng `TRANSLATE_MODEL` (preset «Khuyến nghị» đặt `local` cho «Dịch phụ») → gemma :18082, lô parse lỗi.
  Giờ không suy legacy nữa; dấu «legacy/inferred» cũ được tính lại theo mặc định instance (simple → model «Soát & dịch
  chính»). Luồng cũ chỉ khi instance/config chọn `translate_pipeline=legacy`. Simple làm tiếp trên script.json cũ.
- **Bỏ hẳn NMT** (`engines/mt_zh_vi`, HachimiMT) khỏi `run_translate` (luồng cũ) — `MT_ZH_VI=1` trong config cũ không
  còn tác dụng; hết log «[mt-zh-vi] bỏ qua: [WinError 3] … 'E:\\'». `check_env` không kiểm thư mục model MT nữa.
- **Không gọi máy LAN làm dự phòng:** mặc định `AURORA_FALLBACK_URLS` = trống (trước LAN-cũ);
  URL LAN (192.168.x/10.x/172.16–31.x) trong `AURORA_FALLBACK_URLS`, `CLOUD_LLM_BASE_URL`, `LLM_BASE_URL`,
  `AGENT_BASE_URL` bị bỏ qua (LLM chung → llama 127.0.0.1:8083), có log cảnh báo 1 lần. Bật lại: `ALLOW_LAN_LLM=1`.
  docs/fixes/2026-11-17-no-nmt-no-lan.md

## 2026-11-16
- **FireRed nhanh hơn** (thay vì TensorRT-LLM — xem lý do trong phiên): tắt LID mặc định (nhận dạng ngôn ngữ từng câu,
  model 3,3 GB, kết quả không dùng; bật lại `FIRERED_LID=1`), ASR theo lô trên GPU `FIRERED_ASR_BATCH` (mặc định 4; trước
  1 câu / lượt), dấu câu theo lô `FIRERED_PUNC_BATCH` (16). Hết VRAM → tự giảm lô một nửa rồi chạy lại đoạn đó.
- Sửa (vá vendor FireRed): chạy BF16 (`FIRERED_USE_HALF`, mặc định bật) → `torchaudio.forced_align` báo «log_probs must be
  float64, float32 or float16» mỗi câu → mất mốc thời gian TỪNG CHỮ (FireRed chia đều trong câu; mốc câu từ VAD vẫn đúng).
  `vendor/FireRedASR2S/.../fireredasr_aed.py` ép `.float()` trước forced_align.
- **Sửa: FireRed «No module named fireredasr2s.fireredasr2.models»** trên máy cài từ git: `.gitignore` dòng `models/`
  (định bỏ thư mục model lớn ở gốc) loại luôn code Python `vendor/FireRedASR2S/fireredasr2s/{fireredasr2,fireredlid,
  fireredpunc}/models/` → bản vendor trong repo thiếu code, script cài thấy thư mục đã có nên không clone lại. Đã bổ
  sung 3 thư mục từ FireRedTeam/FireRedASR2S (Apache-2.0, cùng phiên bản với phần còn lại), `.gitignore` → `/models/`.
  `core.machine.firered_status` báo khi mã nguồn thiếu code models (Cài đặt / check_env).
- Bộ cài: `requirements-main.txt` thêm google-auth / google-auth-oauthlib / google-api-python-client (thiếu → «No module
  named google.oauth2», router films không nạp: Phim đã làm, Test bản quyền, đăng YouTube hỏng), psutil, huggingface_hub,
  pypinyin. `install.py` mặc định `--cuda cu128` (cu121 không chạy RTX 50 / bản torch mới). `install_funasr_safe.bat`
  dùng cùng python với server, không `--user` trong venv, không ép torch 2.11 — chỉ cài lại torch CUDA khi bị kéo về CPU.
  `check_env` báo thêm thiếu google / psutil / funasr / FireRed.
- **Sửa: «No module named demucs»** — `run_v6.bat` chạy server bằng `python` hệ thống, không phải venv `pineline_env`
  của install.py → thiếu demucs, ASR bỏ bước tách giọng. Nay `scripts\pick_python.bat` chọn python chung cho
  run_v6 / run_sidecar_v6 / install_firered_asr: PINELINE_PYTHON > `.pineline_env_path` (install.py ghi) >
  `..\pineline_env` > `pineline_env` > python hệ thống (in ra python đang dùng). `check_env` báo thiếu demucs /
  faster_whisper / yt_dlp kèm lệnh cài.
- **Sửa: install.py ghi ĐÈ pineline.config.json** (mất key API, FIRERED_*, cài đặt AI…) → nay gộp vào file cũ, sao lưu
  `pineline.config.before_install.json` trước khi ghi.
- **Tải Bilibili bằng bộ tải gốc** (`engines/bili`, chuyển từ «bilibili_downloader» của chủ dự án) thay yt-dlp: ký WBI →
  playurl DASH → bỏ MCDN / Akamai, đổi host sang cụm UPOS, đo tốc độ chọn node → tải đa luồng theo Range, mỗi đoạn thử các
  mirror, **tải tiếp được** khi dừng / lỗi (`*.parts.json`), link CDN hết hạn thì xin link mới → ffmpeg ghép `-c copy`.
  Chọn luồng: cao nhất ≤ trần (DOWNLOAD_MAX_HEIGHT / phim dài tự hạ như cũ), ưu tiên AVC (HEVC nếu DOWNLOAD_PREFER_HEVC),
  không lấy AV1; tiếng bitrate cao nhất. Lỗi → tự rơi về yt-dlp; tắt hẳn: `BILI_NATIVE=0`. Bóc multi-P / hợp tập / series
  bằng API (đủ tên tập). Cookie Bilibili: `cookies/bilibili_cookies.txt` (Netscape — yt-dlp dùng chung).
- **Hộp «Thêm job» làm lại**: thẻ **Link** — dán link → «Kiểm tra» → xem tên, loại (video / nhiều tập / hợp tập / series),
  danh sách tập + thời lượng, tập nào đã có job, trạng thái đăng nhập Bilibili (dán cookie ngay trong hộp) → chọn tập →
  «Tạo N job» (nhiều tập gom nhóm). Thẻ **File trên máy** — «Chọn file video…» (hộp chọn của Windows, chọn nhiều),
  «Chọn thư mục…», dán đường dẫn. Cài đặt → **Bilibili**: dán / kiểm / xoá cookie (hiện tên tài khoản, VIP).
  `services/add_jobs.py`, `app/routes/add_jobs.py`, `tools/pick_files_dialog.py`.
- **ASR FireRed lỗi trên máy mới** («firered_asr.py lỗi (mã 1)» không rõ vì sao): (1) lỗi engine nay kèm lý do thật
  (dòng `XxxError: …` cuối trong log con — `server._engine_reason`; tiền tố «… lỗi (mã N)» giữ nguyên); (2) Cài đặt →
  Giọng đọc: chọn «FireRed ASR» mà máy chưa cài → cảnh báo đỏ ngay dưới ô (`/api/v6/config` → `asr_status`,
  `core.machine.firered_status`); (3) đường dẫn FireRed một nguồn `core.machine.firered_paths` — chưa đặt FIRERED_MODELS
  thì tìm cả `D:\AI_CACHE\firered` (chỗ script cài tải về); `scripts/install_firered_asr.bat` ghi FIRERED_ROOT /
  FIRERED_MODELS vào config (trước chỉ in ra, còn in sai «Z:/Pineline/…»); `check_env` dùng cùng hàm kiểm.
- Giọng đọc: file ghi âm chép tay vào `voices/clone_refs|f5_refs|vieneu_bac` mà chưa có tên trong danh sách (vd V7.wav
  từ máy cũ) → Cài đặt → Giọng đọc báo «N file giọng chưa có trong danh sách», đặt tên + lời mẫu → «Thêm» (không chép /
  đổi file). `/api/v6/voices/register`.
- **Giọng đọc trên máy mới:** Cài đặt → Giọng đọc có mục «Giọng clone trên máy này»: liệt kê giọng dùng được / **thiếu file
  mẫu** (git mang danh sách tên nhưng không mang wav), nghe thử, xoá mục hỏng; **tạo giọng mới** từ file ghi âm 3–8s
  (không cần mở một job) + ô «lời trong file mẫu» (máy chưa có model nhận dạng thì trước đây lời mẫu rỗng → clone kém;
  `/api/clone-voice` nhận thêm `text`). Hướng dẫn chép thư mục voices từ máy cũ bằng `scripts/import_voices.py`.
  `services/voices.py`, `/api/v6/voices`.
- **Kênh test trên máy mới (không có V2):** hộp «Test bản quyền» → «Thêm tài khoản»: chọn / dán file OAuth client JSON
  (Google Cloud Console; «web» hoặc «installed»), hoặc «Dùng file này» với client_secret*.json tìm thấy trong thư mục
  yt_uploader → ghi `data/test_channel/projects.json` (trước không code nào tạo file này) → «Đăng nhập». Hộp hiện đúng
  redirect URI cần khai báo. `services/test_channel_setup.py`, `/api/v6/test-channel/{candidates,projects}`; không trả
  client_secret ra ngoài.
- Sửa: films.db MỚI tạo thiếu cột `library_blocks.recheck_at` (migrate chạy trước khi tạo bảng) → lần ghi kết quả test
  bản quyền đầu tiên lỗi «no such column: recheck_at». Cột nay có sẵn trong SCHEMA.
- **Sửa: đăng nhập kênh test bấm không chạy trong app desktop.** WebView2 của app chặn link mở tab mới (`target=_blank`)
  → mọi link như vậy trong /v6/ nay mở bằng trình duyệt ngoài qua server (`POST /api/v6/open-external`, chỉ Google /
  YouTube / localhost). Hộp «Test bản quyền» tự đăng nhập: danh sách tài khoản (projects) + nút «Đăng nhập» → mở trang
  Google trong trình duyệt; xong callback báo app qua SSE `test_channel.changed` (hộp tự cập nhật). Không mở được trình
  duyệt → hiện link để chép.
- Cấu hình kênh test (`data/test_channel`: projects, token Google) nằm riêng từng cây — V6 chưa có thì luôn «chưa đăng
  nhập». `scripts\import_test_channel_v2.bat` chép từ V2 (không ghi đè, xem trước). `data/test_channel/` vào .gitignore
  (chứa client_secret + token).
- **Cài đặt AI trên máy** (Cài đặt → AI dịch → «AI trên máy»; `core/local_ai.py`, `/api/v6/ai/local`) — trước gắn cứng /
  chỉ đặt bằng biến môi trường: địa chỉ llama-server (LLAMA_BASE_URL), địa chỉ Ollama (OLLAMA_BASE_URL — trước chỉ env
  LOCAL_LLM_BASE_URL, vẫn tôn trọng), số phần dịch cùng lúc riêng cho local (LOCAL_CONCURRENCY — trước dùng chung
  SIMPLE_WORKERS với Aurora), trần token (LOCAL_MAX_TOKENS), bật/tắt «suy nghĩ» (LLM_ENABLE_THINKING), context Ollama
  (LLM_NUM_CTX); hiện llama-server có chạy không + model đang mở. Thẻ Aurora: ô địa chỉ Aurora (AURORA_BASE_URL).
  Mọi nơi đọc LÚC GỌI (không cần restart). Chưa đặt LOCAL_* → giữ hành vi cũ (SIMPLE_*).
- **Test bản quyền YouTube trong «Phim chờ làm»** (chuyển từ hộp «Kiểm tra Bản Quyền» của trang Phim cũ): nhãn kết quả
  trên từng phim (Chưa test / Đang test / Sạch / Chặn 1 phần / Bị chặn / Claim / Test lỗi), lọc theo bản quyền, nút
  «Test BQ» mở hộp: chọn tài khoản kênh test, cắt mẫu 90s → đăng Không công khai → Content ID; «Kiểm lại ngay»; tự đánh
  dấu kết quả. Chọn nhiều phim → «Test bản quyền N phim» (chạy nền). Kết quả recheck (~5 phút) về qua SSE `library.block`
  (core/film_db.upsert_library_block), không polling. Đăng nhập kênh test vẫn ở trang Đăng YouTube (cũ).
- Sửa: cắt mẫu test (tools/lib_check) đọc thư mục thư viện LÚC GỌI (`lib_root()`, theo thư mục Hongguo 2 / Cài đặt) —
  trước cố định lúc server khởi động. Nút dừng test hàng loạt gọi đúng module với nút bắt đầu (tools.test_channel).

## 2026-11-15
- Phim chờ làm: chọn **kiểu xem Lưới / Danh sách** (danh sách = bảng có ảnh nhỏ, ô chọn + «chọn tất cả»); app nhớ lựa chọn.
- Phim chờ làm: nút **Xoá** (từng phim hoặc chọn nhiều) — xoá HẲN thư mục phim khỏi ổ sau khi hỏi xác nhận (kèm dung
  lượng), như «Xoá» trang Phim cũ; chặn khi bộ đang gộp hoặc còn job chưa xong đang đọc file trong đó; xoá xong làm mới
  thư viện Hongguo 2. Nút **Dọn tập lẻ** cho bộ đã gộp (chỉ khi file gộp đủ nội dung, chuyển vào thùng rác thư viện).
- **«Phim chờ làm»** (đổi từ «Phim trên ổ»): nguồn chính = **thư viện Hongguo 2** (tên Trung, series_id, thư mục lưu,
  poster) như tab Library của Hongguo 2; máy chưa có / chưa mở Hongguo 2 → quét LIBRARY_DIR. Dạng lưới poster, tên
  tiếng Việt (dịch có cache), mới tải lên đầu, bấm poster để chọn nhiều phim → «Tạo N job».
- **«Phim trên ổ» (mới, giao diện chính)** — thay tab «Thư viện chưa làm» đã bỏ cùng Hongguo 1: quét THẲNG thư mục thư
  viện (Cài đặt → Thư mục, vd `D:\Lib`), không cần Hongguo trả lời. Mỗi bộ: số tập, dung lượng, trạng thái (sẵn sàng /
  cần gộp tập / đang gộp / đã làm). «Tạo job» (một hoặc nhiều bộ) → tạo job + xếp hàng theo cấu hình chung, gom nhóm
  theo bộ như tab cũ. «Gộp tập» chạy nền tuần tự (cùng độ phân giải: giữ nguyên chất lượng; lệch: chuẩn hoá 1080p),
  không xoá tập lẻ; báo xong / lỗi qua SSE. `services/disk_library.py`, `/api/v6/disk-library*`.
  «Thư viện phim» đổi tên **«Phim đã làm»**.
- **Thư viện phim gom về giao diện chính (`/v6/`)**: thêm thanh «Đăng YouTube» (tự đăng khi render xong — công tắc khoá
  và ghi rõ khi instance tắt `auto_publish`; chế độ; hẹn giờ; đăng tất cả phim chưa đăng; bỏ qua video đang đăng), cột +
  bộ lọc «Bản quyền», nút «Kiểm» từng video / «Kiểm bản quyền tất cả», «Dọn phim mất thư mục», «Ẩn phim mất thư mục»,
  «Tải CSV». Cài đặt có mục mới **«Thư mục»** (thư viện phim, yt_uploader, mẫu cắt thử — `/api/v6/paths`, core/machine).
- Trang Phim cũ (`/films/ui`): **gỡ hộp «Cài Đặt Hệ Thống V4»** (ghi đè khoá AI / model của /v6/; thư mục → /v6/ Cài
  đặt → Thư mục); nút Cài đặt dẫn về /v6/; sửa «Lỗi: Không đọc được dữ liệu» (`GET /films` thiếu `ok`). Trang này chỉ
  còn giữ công cụ chưa chuyển: gộp job, metadata / thumbnail, hàng chờ upload, kênh test.
- **Cài đặt → Âm thanh sửa sai khoá**: thanh «Âm lượng giọng Việt» trước gắn vào `voice_vol` — render dùng khoá này cho
  GIỌNG TRUNG nền (chỉ chế độ «Nhạc gốc + giọng Trung nhỏ»), kéo không đổi gì giọng Việt. Nay: «Giọng Việt» =
  `RENDER_DUB_VOL` (mặc định 125%), «Nhạc nền thư viện» = `RENDER_BGM_VOL`, «Nhạc kho» / «Tiếng động gốc» (sfx_lib),
  «Tiếng gốc nền» = `orig_vol`, «Giọng Trung nền» = `voice_vol`; chỉ hiện mức mà chế độ âm nền đang chọn dùng
  (`core/audio_levels.py`, `/api/v6/config` nhận `levels`). 3 chế độ giữ nhạc gốc gom vào mục gập «dễ dính bản quyền».
  Render `duck_bgm`: tiếng gốc > 28% trước bị hạ thẳng về 18% → nay giữ ở trần 28%.
- Cài đặt: bỏ «Kiểu dịch (luồng cũ)», «Soát dự phòng Aurora (luồng cũ)» khỏi giao diện (luồng V6 tự chọn cỡ lô).
  Giọng đọc: nút «▶ Nghe thử» cạnh giọng mặc định. Thư viện phim: nút «Xoá» dòng không còn là job (vd dòng test cũ).
- **Trang chủ `/` = giao diện mới (`/v6/`)**; Studio ở `/studio` (cũng `/ui3`) và có nút «← Giao diện mới»; trang Phim
  có «⬅ Giao diện chính». App desktop build trước 14/11 tối mở `/ui3` (Studio) — build lại (`desktop\build.bat`) để mở `/v6/`.
- **Hongguo 2 không còn giới hạn số phim** (cần restart :8806; trang /hongguo2 tải lại):
  - Sửa: Browse MẤT phim giữa các trang — engine trả ~20 thẻ/lần, code gom cho đủ 24 rồi CẮT phần thừa nhưng vị trí trang
    sau đã nằm sau phần bị cắt (mỗi trang mất ~15 phim). Nay trả hết thẻ đã gom.
  - Ranking: bỏ trần 100; phân trang bằng rank.more (bộ nhớ đệm theo bảng); nút «Xem thêm».
  - New: nút «Xem thêm» (trước chỉ 48 phim).
- **Bỏ hẳn Hongguo 1** (cần restart :8806) — `agents/hongguo_bridge.py` không còn nhánh HTTP :8000 (`_req`, token, `/dl/*`),
  không còn chọn backend (`HG_BACKEND`, `agents/hg_ui_ctx.py` xoá, khoá máy `HONGGUO_BASE_URL` xoá); mọi `/api/hg/*` và
  `/api/hg2/*` dùng Hongguo 2. Gộp tập: tại chỗ bằng ffmpeg `-c copy` (`merge_series_copy`) thay cho Hongguo 1 gộp hộ.
  Agent Hongguo bật engine Hongguo 2 thay vì mở Downloader 1.x. `check_env` / Second Brain dò Hongguo 2.
- **Trang Phim bỏ tab «Thư viện chưa làm» + «Mùa mới»** (phụ thuộc Hongguo 1; không quét thư viện trên ổ độc lập).
- **Nút trang Phim / Studio trước chỉ sidecar có → server V6 phục vụ**: Tra Baike, Tạo ảnh AI, Lưu / nạp cấu hình batch
  (`/config`), Dừng test kênh — `app/routes/ui_compat.py` (route mỏng) + `services/ui_tools.py` (sidecar dùng lại cùng
  hàm). Studio: Dừng → `/api/queue/jobs/stop`.
- **Sửa: mọi `/api/hg/*` bị ép sang Hongguo 1 (:8000, đã ngừng)** (cần restart :8806) — trang Phim «Thư viện chưa làm»,
  «Mùa mới», gửi tải; Studio thư viện / Merge; feeder tự thêm job đều 502. Nay theo `HG_BACKEND` (mặc định auto =
  Hongguo 2). Sơ đồ hoạt động toàn bộ UI: docs/design/2026-11-15-ui-map.md (`scripts/ui_map.py`).
- **Giao diện desktop làm lại** (cần restart :8806; app desktop chỉ cần mở lại — giao diện tải từ server):
  thanh bên trái (Công việc · Thư viện phim · Trợ lý AI · Cài đặt) thay cho hàng nút + hộp thoại; bảng job gọn (tên,
  thanh tiến độ 5 bước, trạng thái tiếng Việt, việc đang làm); **một màn hình Cài đặt** gộp «Cài đặt» + «Cài đặt AI»:
  AI dịch (chọn nhà cung cấp → dán key → Kiểm tra → Áp dụng; tốc độ Tiết kiệm/Cân bằng/Tối đa; danh sách «AI đang làm gì»),
  Giọng đọc, Âm thanh, Hình ảnh, Thương hiệu — mỗi tuỳ chọn có nhãn + một dòng giải thích, thanh trượt / lựa chọn có
  mô tả / công tắc, không hiện tên khoá; bảng model từng chức năng, địa chỉ API, tuỳ chọn luồng cũ dồn vào «Nâng cao».
  Trợ lý AI thành một màn hình chat có câu hỏi gợi ý. Thư viện phim thành một màn hình.
- **Cài đặt AI chỉ hiện chức năng luồng V6 dùng thật** — «Pass sửa tên», «Pass xưng hô» (cơ chế V2), «Bổ sung cặp xưng hô»,
  «Phân tích xưng hô cả phim» (thử nghiệm đang tắt), «Soát luồng cũ» gấp vào mục «Luồng cũ / thử nghiệm». Agent «rà soát»
  trên job V6 KHÔNG chạy pass tên / xưng hô cũ nữa (soát lại V6 tự xử lý theo plan + kiểm + vá).
- **Sửa: desktop dính giao diện cũ sau khi cập nhật** — file giao diện trả kèm `Cache-Control: no-cache` (WebView2 / trình
  duyệt hỏi lại server mỗi lần, có ETag nên rẻ).
- **Trang UI gọn lại** (cần restart :8806; desktop build lại để nav mới) — theo chủ dự án:
  Studio (UI3, `index3.html`) đổi tên thành `index.html` = trang chính `/`; UI0 cũ và UI4 bỏ; Hongguo 1 (`hongguo.html`)
  bỏ, dùng Hongguo 2. Đường cũ không gãy: `/ui3` `/index3.html` `/studio` = `/`; `/ui4` → `/`; `/hongguo` `/ui-hg` →
  `/hongguo2` (chuyển hướng, giữ query). Nút «Phim» trỏ `/films/ui` cùng máy chủ (trước trỏ sidecar :8802 → V6 tắt
  sidecar nên trang Phim không mở). Thanh nav Studio: UI3 · HG · Phim · Agent.
  Chưa: Hongguo 2 chưa đọc `?sid=&q=` (link «HG» từ trang Phim mở Hongguo 2 nhưng không tự tìm sẵn).
- **Rà model theo khuyến nghị** (cần restart :8806 + build lại app):
  - Sửa: Agent / Agent dự phòng chọn Aurora (`chatgpt/…`) hoặc Ollama (`local/<tên>`) bị gửi nhầm tới llama :8083 →
    không chạy. Nay qua `engines.llm.chat` bằng giao thức JSON {tool,args}|{final}.
  - Sửa: plan dự phòng (khi model plan lỗi) dùng `SIMPLE_MODEL` thay vì `TRANSLATE_MODEL` (máy đặt model local nhỏ
    cho dịch phụ → Aurora lỗi là cả bảng nhân vật do model 12B lập).
  - «Cài đặt AI» thêm bộ cài sẵn «Khuyến nghị»: DeepSeek cho soát/dịch, pass tên, pass xưng hô, Agent; Aurora cho plan
    (`PLAN_MODE=file`) + Agent dự phòng; local cho dịch chữ trên hình và sửa job treo.
- **A14 song song theo nhà cung cấp + cỡ lô tự tính** (cần restart :8806 + build lại app) — DeepSeek/Alibaba gửi
  32 lô cùng lúc (chỉnh «Song song» ở dòng nhà cung cấp trong «Cài đặt AI»; Aurora/local vẫn 8). Cỡ lô = số câu ÷ số
  request song song (40–200 câu, không vượt «Trần output») → cả phim xong trong ~1 đợt. Lô 200 câu cần trần output
  ~18 000 token: đặt «Trần output» DeepSeek ≥ 20 000 nếu model hỗ trợ (mặc định 8 192 → lô tối đa 84 câu).
- **A13 phim rất dài + giảm token** (cần restart :8806 + build lại app) — chế độ cả phim (DeepSeek/Alibaba):
  phần đầu gọn (bỏ cột giây); phim có phần đầu > `SIMPLE_FULL_MAX_TOKENS` (mặc định 40 000, ~1 500–2 000 câu) → chia
  CHƯƠNG, mỗi chương phần đầu riêng (plan lọc theo chương + câu của chương ± `SIMPLE_CHAPTER_MARGIN`=100 câu), lô không
  vắt chương; lô đầu mỗi chương chạy trước để làm nóng cache rồi mới gửi đồng loạt; lô mặc định 80 câu, tự thu nhỏ cho
  vừa trần output (~90 token/câu); trần output chỉnh theo nhà cung cấp trong «Cài đặt AI» (`DEEPSEEK_MAX_TOKENS`).
- **A12 bảng nhân vật của bộ không bị ghi đè âm thầm** (cần restart :8806 + build lại app) — docs/fixes/2026-11-15-series-glossary-conflicts.md.
  Trước: mỗi lần lập plan tập mới, bảng THÔ của tập đó đè lên bảng bộ (tên, giới tính, xưng hô, thuật ngữ) → một tập
  AI đoán sai tên là mọi tập sau sai theo. Nay: khác bản đã chốt → giữ bản cũ, ghi xung đột; desktop nút «Xung đột tên».
- **A11 luồng dịch V6 bỏ hẳn NMT** (cần restart :8806 + build lại app) — bước 1 chỉ lập plan; AI (DeepSeek, Aurora…)
  dịch thẳng từ câu Trung ở bước soát, có plan + ngữ cảnh. Không còn nạp model NMT lên GPU ở luồng V6 (kể cả khi
  `MT_ZH_VI=1`). Bản Việt có sẵn từ lần chạy trước vẫn giữ và được soát. Luồng cũ `TRANSLATE_PIPELINE=legacy` giữ NMT.
  Hệ quả: «nhận nháp chưa soát» chỉ còn tác dụng với câu đã có bản Việt từ trước — câu AI không trả được → job chờ thử lại.
- **A8 soát theo ngữ cảnh cả phim** (cần restart :8806) — model DeepSeek/Alibaba: mọi lô soát và vá gửi CÙNG một phần
  đầu (plan đầy đủ + toàn bộ câu Trung, không có VI) → nhà cung cấp cache được, model thấy cả phim; lô 60 câu (ít lần
  gọi hơn). Model khác giữ y cách cũ (lô 30, ±4 câu). Khoá `SIMPLE_CONTEXT`, `SIMPLE_FULL_BATCH`, `SIMPLE_FULL_MAX_TOKENS`.
- **A10 vì sao câu bị sửa** (cần restart :8806 + build lại app) — mỗi câu soát ghi giữ nháp / máy đã sửa / dịch mới
  kèm lý do model trả; tab Bản dịch: nhãn, lọc «Máy đã sửa», nút «Lịch sử» (nháp → soát → vá → hậu kỳ, cũ → mới).
- **Sửa:** Cài đặt AI khoá «Phân tích xưng hô» chỉ cho Aurora cả khi `PRONOUN_ANALYZE_MODE=full/fast` (không cần upload).
- **Không ghi cứng tên model DeepSeek/Alibaba** (cần restart :8806 + build lại app) — `deepseek-chat` /
  `deepseek-reasoner` đã bị DeepSeek khai tử (sau 24/07/2026) mà bộ cài sẵn đang dùng. Nay: nút «Lấy danh sách model»
  ở dòng nhà cung cấp (GET /models bằng key, nạp vào ô gợi ý); bộ cài sẵn DeepSeek/Alibaba hỏi danh sách thật rồi chọn
  bản «flash»; `deepseek/` thiếu tên bị từ chối. API `POST /api/v6/ai/models`. docs/design/2026-11-15-ai-providers.md.
- **Cài đặt AI trên desktop** (cần restart :8806 + build lại app) — nút «Cài đặt AI»: bảng từng chức năng (soát/dịch simple,
  plan nhân vật, tên, đại từ, ghép cặp, dịch V5, Agent + dự phòng, hang fix, phân tích đại từ, meta, thumbnail) → khoá cấu hình
  → model ĐANG DÙNG thật + nguồn; nút «Thử»; bộ cài sẵn DeepSeek/Alibaba/Aurora/Local; nhà cung cấp (URL, key chỉ ghi, hiện
  `****1234`). Một nguồn: `core/ai_models.py`, API `GET/POST /api/v6/ai`, `POST /api/v6/ai/test`. Từ chối model 9router và
  model không phải Aurora cho chức năng cần upload file.
- **Sửa:** plan nhân vật chế độ `sample` bỏ qua `PLAN_MODEL`; `PLAN_MODE=file` với model không phải Aurora → tự dùng sample;
  `core.config.save_config` không tồn tại (trang cài đặt cũ `/api/settings` lỗi khi lưu); OCR dịch chữ trên hình và Context
  Studio đọc model lúc import / chỉ env → đọc cấu hình lúc gọi; hang fix hết model cứng.
- **Nhà cung cấp AI qua API: DeepSeek + Alibaba (Qwen)** — `engines/providers/` (mỗi nhà một file, lõi chung `_openai.py`).
  Dùng bằng tiền tố model: `deepseek/<tên>`, `alibaba/<tên>`; key `DEEPSEEK_API_KEY`, `DASHSCOPE_API_KEY`.
  Áp cho mọi chức năng gọi `llm.chat` và cho Agent (có gọi công cụ). **Bỏ 9router khỏi mặc định**: `LLM_BASE_URL` mặc định
  llama local, model `ollama/…-cloud` chỉ chạy khi cấu hình rõ. Thiết kế + giới hạn: docs/design/2026-11-15-ai-providers.md.
  Cần restart :8806; chủ dự án tự đổi các khoá trong `pineline.config.json` đang trỏ 9router.

## 2026-11-14
- **Sửa theo review** (cần restart :8806) — docs/fixes/2026-11-14-review-fixes.md: films.db dùng chung không còn bị
  instance này đánh dấu / xoá job của instance khác (cột `work_root`); ghi nhật ký hàng chờ ra luồng riêng (không giữ
  khoá); Thư viện phim chỉ đồng bộ khi cũ > 2 phút + nút «Đồng bộ»; feeder tính đường dẫn trạng thái lúc gọi; bỏ nuốt lỗi
  im lặng; `/api/health` dùng helper dung lượng có sẵn. Test không còn ghi vào `data/films.db` thật.
- **Desktop đợt 2** (cần restart :8806 + build lại app): sửa câu Trung (✎ trong tab Bản dịch); tab Giọng đọc có «Nghe mẫu»
  và «Thêm giọng clone» (upload file mẫu); nút **Thư viện phim** (đồng bộ, tìm/lọc, mở job, «Đăng YouTube» có hỏi + chọn chế độ);
  nút **Agent** (chat, mặc định chỉ đọc); app Tauri hỏi xác nhận khi đóng lúc còn job chạy (hộp thoại Windows, crate `rfd`).
  `/api/health` thêm `running`, `routers`.
- **Sửa:** trang Phim cũ `/films` hỏng do route trùng (luôn trả HTML); film_db / auto_publisher / feeder / meta_studio /
  batch_config đọc work root của INSTANCE thay vì cứng `ROOT/work` — docs/fixes/2026-11-14-films-route-work-root.md.
- **Desktop: sửa bản dịch, giọng đọc, cài đặt** (cần restart :8806 + build lại app). Khung chi tiết job có 4 tab:
  Tổng quan · **Bản dịch** (lọc câu bị cờ / chưa soát / trống / sửa tay, tìm, sửa câu Việt, nghe và đọc lại từng câu) ·
  **Giọng đọc** (giọng / tốc độ / bộ đọc của job) · **Kết quả** (xem video, tải phụ đề). Nút **Cài đặt**: sửa cấu hình batch
  (API mới `GET/POST /api/v6/config`; trước chỉ sửa được qua sidecar). API mới `GET /api/v6/jobs/{id}/script` (chỉ đọc).
  Vẫn 0 request khi để yên. Sửa kèm: `POST /api/jobs/{id}/script-line` ghi atomic và trả 409 khi đang dịch (trước: câu sửa
  tay bị engine ghi đè lúc dịch xong).
- **Hàng chờ 24/7 R7.3–R7.5** (cần restart :8806) — docs/fixes/2026-11-14-queue-24x7.md: 3 job lỗi liên tiếp → hàng chờ
  TẠM DỪNG + báo (`QUEUE_MAX_CONSEC_FAIL`, 0 = tắt), gỡ bằng «Chạy tiếp hàng chờ»; nhật ký hàng chờ ra file + nút «Nhật ký»;
  tuỳ chọn `QUEUE_HOLD_YIELD_SEC` (mặc định 0 = như cũ) cho job HOLD cần người nhường ghế. Thay đổi từ sidecar/CLI lên UI
  trong ~1 s (trước tới 30 s). `/api/health` có hàng chờ, ổ đĩa, phiên bản, cảnh báo. Desktop: nút «Làm lại» một bước có xác nhận.
- **Hàng chờ R7.1–R7.2** (cần restart :8806) — docs/fixes/2026-11-14-queue-worker-robust.md: ghi `_job_queue.json`
  lỗi (đĩa đầy / file bị khoá) không còn giết luồng worker (trước: mọi job phía sau đứng im lặng) — thử lại, ghi log,
  `persist_ok` trong `/api/queue/jobs`, UI desktop cảnh báo; job đang giữ ghế chạy lại trước dù hàng chờ bị sắp lại.
- **Render R6.1** (cần restart :8806): ffmpeg 8 đã bỏ `-filter_complex_script` → mọi lần render sẽ lỗi «Unrecognized
  option» trên máy nâng ffmpeg. `engines/render.py` `filter_script_opt()` dò một lần và dùng `-/filter_complex` khi
  ffmpeg nhận (≥ 7), không thì giữ tên cũ. Lộ ra nhờ CI chạy trên Windows với ffmpeg mới nhất.
- **Kế hoạch + mô hình làm việc:** `docs/ROADMAP.md` (G0 chạy thật → G1 độ bền 24/7 → G2 desktop đủ chức năng → G3 cấu trúc),
  `docs/WORKING_MODEL.md` (vòng làm việc, 3 mức «đã kiểm», bảng chờ kiểm trên Windows, lịch rà từng khu vực);
  `CLAUDE.md` sửa cho đúng hiện trạng (lõi vẫn là server.py, chưa cutover, chưa chạy job thật).
- **CI** (`.github/workflows/ci.yml`): pytest Ubuntu + Windows, `cargo check` desktop. Bộ test 0 fail trên Linux
  (sửa 3 kiểm thử lệch nền tảng; khoá một-bản của sidecar nay có tác dụng cả ngoài Windows).
- **Dịch simple R1.1–R1.4** (cần restart :8806) — docs/fixes/2026-11-14-translate-simple-r1.md: «Soát lại» khi cloud
  chết không còn báo xong giả; plan hỏng không bị lưu/dùng lại, job park chờ lập lại (`SIMPLE_REQUIRE_PLAN`, mặc định 1);
  lỗi code → stage failed ngay + `translate_error.log` (không park 15 phút); giờ stage dịch ISO UTC.
- **Desktop R2.1–R2.2** (cần build lại app, **chưa kiểm trên Windows**) — docs/fixes/2026-11-14-desktop-kill-tree-early-exit.md:
  đóng app giết cả cây tiến trình (`taskkill /T /F`); backend chết lúc khởi động báo ngay kèm đường dẫn log.
- **UI desktop `/v6/` có chức năng** (`desktop/ui/` viết lại — trước chỉ là bảng xem): thêm job (link / đường dẫn máy),
  tick nhiều job → Xếp hàng chạy / Gỡ khỏi hàng chờ, Dừng hàng chờ; khung chi tiết job: Chạy tiếp (gỡ HOLD), Xếp hàng
  chạy, Dừng, chạy/chạy lại từng bước, Mở thư mục, Xoá job. Vẫn 1 kết nối SSE, **để yên = 0 request** (đo: 20 s không
  request nào; `/ui3` ~6 request/30 s). Chỉ gọi API khi bấm nút, mở chi tiết, hoặc job đang mở / hàng chờ đổi theo event.
  Chưa có: sửa lời thoại, chọn giọng, cấu hình render, Phim, Hongguo (link sang trang cũ).
  Tauri vẫn mở `/v6/` mặc định; đổi trang: env `PINELINE_DESKTOP_PATH` hoặc `"desktop_path"` trong instance JSON.
  `DELETE /api/jobs/{id}` báo index ngay (trước: job đã xoá còn trong danh sách tới 30 s). Màn chờ ghi đúng 180 s.
  Kiểm ở cloud bằng Chromium + backend instance test; **chưa chạy trong cửa sổ Tauri/WebView2 và chưa với job thật**.
  Cần restart :8806 (server.py) + build lại app (`desktop\dev.bat`).
- Fix UI cũ `/` (`index.html`): thiếu khai báo `selectedStep`, `panelJobId`, `lastPanelSig` → console «refresh: lỗi vẽ
  ReferenceError: selectedStep is not defined», khung chi tiết job không vẽ. Thêm `let … = null` (như `index3.html`).
  Lỗi có sẵn từ V4/V5. Không cần restart — hard refresh trang (Ctrl+F5).

## 2026-11-13
- Fix review 4 bug (cloud, **chờ restart :8806** + chạy `verify_all.bat` trên Windows) — docs/fixes/2026-11-13-review-sse-timestamp-testdata-bat.md:
  (1) SSE `/api/events` chuyển generator async (`events.bus.subscribe_async`/`sse_stream`) — bản đồng bộ giữ 1 thread
  threadpool/client, ~40 kết nối là server đứng; (2) `started_at`/`finished_at` thống nhất ISO UTC (`core/timeutil.py`;
  `state.job_state`, heal `server.py`, `engines/render_job.py`), `film_db`/feeder/ETA đọc được dữ liệu cũ lẫn epoch;
  (3) `agents/auto_publisher.py` tính file runtime theo `DATA_DIR` lúc gọi + test dùng films.db tạm → pytest không còn
  ghi `data/` thật; bỏ theo dõi git `data/auto_publish_queue.json` + `auto_publish_state.json` (chứa rác test `job2`);
  (4) `.gitattributes` ép `*.bat` CRLF. `.gitignore` thêm `pineline.config.json`/token/cookies (file CHƯA gỡ khỏi git).
- Port V2 → V6 (agent R6, từ V2 agent N): brain/heal/watch bỏ job ĐÃ XONG (`agents.agent_hold.job_finished` — đã đăng,
  parent đã ghép Full, part của parent đó, mux+output); 3 detector heal gốc; tin tạm dừng đúng loại (park tự thử lại ⏸ ≠
  HOLD cần người ⛔); «Chạy tiếp»/chạy tay/job xong gỡ khoá park. docs/fixes/2026-11-13-port-brain-finished-hold.md
- Port V2 → V6 (agent Q6): preflight + chuẩn hoá video nguồn (`engines/source_preflight.py`, mọi `_find_video` +
  `resolve_asr_source` + render worker qua `stage_source_video`; import gắn `preflight_pending`; GET chỉ đọc),
  `media_ts.extract_pcm_from_video` bền (K/K2 + chỗ gọi của chủ dự án), FireRed chia slice tại khoảng lặng + đệm chồng lấn,
  câu ASR rác `engines/text_junk.py` (FireRed lọc; simple tự soát «…»), simple: lượt review câu thiếu + nhận nháp
  ≤ `SIMPLE_UNREVIEWED_TOLERANCE`, parent auto-split giữ ghế khi part park/HOLD (`held_at=split_parts`), cur_text parent
  «đã ghép từ N parts». Ghi qua `state.job_state`; cờ instance tuỳ chọn `video_preflight`/`video_normalize`; tools
  `preflight_scan`, `asr_boundary_scan` (work root instance). docs/fixes/2026-11-13-port-preflight-slice-junk.md

## 2026-11-12
- Fix sau port (agent J): index job cách ly theo work root instance — `state/index.py` `load_all` GẮN + nạp lại
  (không cộng dồn), hook ghi manifest → `apply_dir` bỏ job ngoài work root, app shutdown `unbind`. Trước đó test
  brain/hold P6 (chạy trước test_app_integration) ghi thư mục tạm → /api/v6/jobs + snapshot SSE lẫn
  '2937ffd7989f','f0834acf0cc0','jB' (không phải job thật, không ghi đĩa thật). Ratchet bỏ qua `_scratch*`/`scratch*`/
  `_to_delete*`; `_scratch_agentB` + `scratch/agentP6/new` → `_to_delete/scratch_20261112/`. Test restart_server giải mã
  UTF-8 (Windows cp1252 → 0x8f). Test mới `tests/test_index_instance_isolation.py`.
- Port V2 → V6 (agent P6): Second Brain tin Telegram theo mẫu (`agents/agent_brain_notify.py`, mặc định `events`/600 s),
  gỡ HOLD cũ + gỡ HOLD khi chạy tay (`agents/agent_hold.py`, 5 route server, lệnh Telegram/chat Agent của người = tay — I2),
  hoãn heal 180 s + không heal job đang chạy, đuôi log engine/render worker khi lỗi, luồng dịch THEO JOB
  (`cfg.job_pipeline`, đóng dấu `manifest.translate_pipeline`; Dịch LẠI = mặc định instance), `js.try_mutate`.
  docs/fixes/2026-11-12-port-brain-hold-pipeline.md
- Port V2 → V6 (F6): luồng dịch simple (`engines/translate_simple/` + Stage `pipeline/stages/simple_translate.py` +
  Gate `pipeline/gates/simple_translate_gate.py`, ghi agent qua `state.job_state.apply_simple_gate`), Demucs trước ASR
  (`engines/separate.py` chia khúc khoảng lặng/đúng mẫu, `engines/asr/asr.py` fallback), `engines/cloud_retry.py`,
  `data/lexicon/`, `tools/{collect_manual_edits,simple_stats}.py`. Mặc định simple + Demucs=1; cờ instance
  `translate_pipeline` (legacy = rollback), `asr_use_demucs`. docs/fixes/2026-11-12-port-simple-demucs.md

## 2026-11-11
- F0: khung state/events/pipeline/runtime/workers, Tauri shell, UI SSE.
- F0 fix: backend không lên (import fastapi), encoding Windows, SSE đứt (generator đồng bộ).
- F1: nhập code V5; cô lập instance (WORK_DIR, sidecar, bỏ D:\PinelineV2_work cứng); một đường ghi manifest
  (hook + watcher); 110 `.save()` → state (11 ngữ nghĩa, 99 persist); ratchet test.
- F2: `core/job_opts.py` — một nguồn opts job (tường minh > ghim > batch > mặc định); UI/hàng chờ/agent cùng opts
  (test gate). Sửa bug route run-all gắn nhầm vào `_req_audio` (có cả ở V2/V4/V5 — chưa sửa ở đó).
- F3 tích hợp: `python -m app` phục vụ cả API V5 (server.py) lẫn V6 (/api/health, /api/events, /api/v6/jobs, UI /v6/)
  trên 1 cổng; cờ instance chặn brain/watch/telegram/auto-publish/hg-resume; UI cũ hết polling 2 s (SSE + live_sync.js);
  GET /api/jobs/{id} không ghi; cache script.json trong list_jobs; js.persist 99→98.
- Review F2/F3 (review1): cờ instance mới `title_translate`, `queue_autostart` (v6/test tắt); hàng gộp Hongguo theo
  WORK_DIR (trước dùng chung `<ổ>/work/logs` với V2) và GET merge-queue tôn trọng `hg_merge_resume`; khoá backend theo work
  root; live_sync.js: CLOSED → poll, gộp tiến độ 2 s, dự phòng 5 s khi job chạy, tab ẩn. docs/reviews/2026-11-11-review-f2-f3.md
- F5 (render tiến trình con): `engines/render_job.do_render` = một nguồn logic render (thân `_do_render` cũ);
  `workers/render_worker.py` chạy nó ở tiến trình con (không importlib.reload; sửa render có hiệu lực job kế; Dừng kill
  worker; lỗi → mark_failed). Cờ instance `render_subprocess` (v6/test bật, prod tắt tới khi so job thật). js.persist 98→93.
- F4 (services + sidecar thuần): `services/` (feeder, autopilot, film_db_sync, publisher, hongguo_flow, background);
  agent tools running/lib/feed gọi thẳng services (bỏ vòng server→sidecar /cmd); việc nền chạy trong server theo cờ `feeder`
  (v6/test tắt, prod bật); sidecar `--instance` (cổng instance, Telegram theo cờ, không vòng nền) + `run_sidecar_v6.bat`;
  bỏ cổng cứng 8800/8801/8802/8804/8805 khi thiếu env (core.instance.server_base/sidecar_url). tree_audit cổng 8→0.
  docs/fixes/2026-11-11-f4-f5.md
- Review F4/F5 (review2): UI cũ (index/index3/hongguo/films_ui) gọi cứng sidecar/server V2 :8802/:8801 → đổi lúc
  phục vụ sang instance (`core.instance.localize_html`); restart_server/migrate_work chỉ nhắm tiến trình của CÂY + instance
  (so token cổng/instance + cwd), bỏ env PORT lạc, từ chối cổng ngoài V6 (8801/8802/8000/8083) trừ `--allow-foreign-port`,
  bỏ run_v5/run_v2/run_tele_cmd.bat, Telegram theo cờ; Dừng render kill CẢ CÂY worker (ffmpeg/demucs cháu, hết kẹt pipe);
  sidecar chạy trần mặc định instance v6; work_dir tuyệt đối cho worker; run-watch nhận server `-m app`.
  docs/reviews/2026-11-11-review-f4-f5.md
- F6 lượt kiểm cuối: watcher theo dõi job ngay khi spawn render worker / engine (`state.watcher.watch_job/watching`) —
  tiến độ con lên SSE không chờ quét 30 s; uploader settings mặc định WORK_DIR/TEMP theo instance (bỏ cứng V5);
  B11: `engines/mux.py` (code chết) → _to_delete, bỏ import `run_asr` thừa, test hàm thuần agent_feeder/agent_tele_cmd/
  clone_tts; `verify_all.bat` + `scripts/verify_all.py` (pytest V6 + v5, tree_audit, smoke backend :8899, bảng PASS/FAIL);
  brain V6 (`docs/brain/`); bàn giao `docs/V6_HANDOFF.md`. docs/fixes/2026-11-11-f6-final.md
- machine-config: `core/machine.py` — cổng/thư mục phụ thuộc máy thành key config (mặc định = máy gốc, không đổi hành vi):
  LLAMA_BASE_URL (trống → LLM_BASE_URL nếu localhost → :8083), AUTO_SWITCH_PRESETS, MODEL_PRESETS_DIR, MODEL_START_SCRIPT,
  MODEL_START_CMD, CHATGPT/AURORA_BASE_URL, AURORA_FALLBACK_URLS, CLOUD_LLM_BASE_URL, HONGGUO_BASE_URL, MT_MODEL_DIR,
  LIBRARY_DIR, YT_UPLOADER_DIR, LIB_SAMPLE_DIR. preset_switcher bỏ qua (không lỗi) khi thiếu presets/AUTO_SWITCH_PRESETS=0;
  Aurora hỏng → lỗi rõ + gợi ý đổi model. Doctor `scripts/check_env.py`, `docs/SETUP_MAY_MOI.md`, 14 test. Port sang V5 + V4.
  docs/fixes/2026-11-11-machine-config.md
