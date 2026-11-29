# 2026-11-29 — Sửa đợt 3 sau soát lỗi (P2/P3 còn lại)

Nguồn: `docs/reviews/2026-11-29-bughunt.md`. Mức kiểm: **cloud** (unit test; ffmpeg thật cho F6; Playwright cho D11/E3).
Chưa kiểm Windows / job thật. Cloud: 1080 → 1116 pass, 0 fail. **Cần restart server + sidecar.**

## Nhóm A — hàng chờ
| Mã | Sửa | Test |
|---|---|---|
| A7 | `_queue_run_one` đợi bước ghép Full nền (`_SPLIT_MERGE_QUEUED` / auto-split) xong rồi mới kết luận (`_wait_split_merge`, tối đa `SPLIT_MERGE_WAIT_SEC`=3 h, Dừng thì thôi đợi) | `test_queue_a3_a4_a5.py::test_a7…` |
| A8 | `/api/queue/jobs` (+ nhóm): job ĐÃ có trong hàng đang tạm dừng → gỡ tạm dừng | `…::test_a8…` |
| A9 | `job_queue._load`: work root không có `_job_queue.json` → hàng chờ rỗng; nạp lúc import theo work root instance | `test_queue_a9.py` |

## Nhóm B — dịch / AI
| Mã | Sửa | Test |
|---|---|---|
| B4 | Aurora: tổng thời gian ≤ `AURORA_TOTAL_TIMEOUT_SEC` (mặc định max(2×timeout, 600 s)); timeout / mất kết nối → không đổi sang model khác | đọc code (requests thật) |
| B5 | `engines.llm.chat`: «tiền tố/model» không phải nhà cung cấp nào → lỗi rõ (không gửi ngầm llama) | `tests -k llm` (hồi quy) |
| B6 | `core.config.get`: key LLM ép từ file (`PINELINE_CFG_FORCED`) mà file đã xoá → mặc định, không lấy env cũ | `test_config_b6_b11.py` |
| B7 | `providers/_openai.chat_text`: bỏ `<think>…</think>`; chỉ có phần suy nghĩ → json_mode lấy JSON cuối, không thì lỗi rõ | `test_reasoning_b7.py` |
| B8 | Trợ lý AI: nhà tùy chỉnh không hỗ trợ tools → nhớ model, lùi giao thức text | `test_agent_tools_b8.py` |
| B9 | `stage_review._check_shift`: trả i lệch ±1 → BadOutput (lô thử lại) | `test_shift_b9.py` |
| B10 | Lưu AI trên máy / nhà tùy chỉnh → `translate_wake.on_ai_changed` (khoá CUSTOM_* / LLAMA* / LOCAL_*) | đọc code |
| B11 | `save_config` trong `file_lock` liên tiến trình | `test_config_b6_b11.py` |
| B12 | `pair_fill`: model=None → model Soát & dịch trước, rồi dự phòng | `test_pair_fill_b12.py` |
| B13 | Đổi tên nhà tùy chỉnh giữ MAX_TOKENS / CONCURRENCY | `test_custom_providers.py::test_b13…` |

## Nhóm C — ASR
| Mã | Sửa | Test |
|---|---|---|
| C4 | ForcedAligner: đếm chữ căn được (bỏ dấu câu / ký hiệu / khoảng trắng) khi chia mốc (`_assign_times`); FA lỗi cửa sổ có log | `test_nano_fa_c4.py` |
| C6 | nano_fa dùng lại `asr.fun_nano.json` chỉ khi lượt Nano trước `status=done` + cùng chữ ký audio.wav | `test_nano_fa_c6.py` |
| C8 | Paraformer `--slice`: chỉ giữ câu có tâm trong cửa sổ VAD gốc | đọc code (cần funasr; mặc định không bật) |

## Nhóm D — đăng YouTube / Phim đã làm
| Mã | Sửa | Test |
|---|---|---|
| D6 | Kênh V6 mất token → lỗi «đăng nhập lại», không rơi về `yt_uploader\token.json` (kênh khác) | `test_publish_no_duplicate.py::test_d6…` |
| D8 | `/films/mergeable`, `/films/merge-parts`, `/films/combine` có ở server (routes_films) | `test_films_routes_d8.py` |
| D10 | Link phần đã đăng gắn chữ ký file gốc (`_sig`) — render lại → đăng lại từ phần 1 | `…::test_d10…` |
| D11 | films_ui: công tắc Tự đăng hiện `effective`; đổi chế độ / hẹn giờ không gửi `enabled` | Playwright (API giả) |
| D12 | Token hết hạn / bị thu hồi → lỗi rõ + `token_error` ở danh sách kênh (UI «đăng nhập hết hạn»); đã đăng ≥1 kênh mà kênh sau lỗi → `uploaded` (không kẹt `uploading`) | `…::test_d12…` |
| D13 | `/films/delete` không xoá phim đang đăng (409 / `skipped_uploading`) | `test_films_routes_d8.py::test_d13…` |
| D14 | Mọi phần đã đăng → log rõ + `already_uploaded` | cùng test D10 |

## Nhóm E — giao diện /v6/
| Mã | Sửa | Test |
|---|---|---|
| E2 | `tools/lib_check.SAMPLE_DIR` mặc định `data/samples` của cây (không cứng Z:\PinelineV2) | đọc code |
| E3 | Xếp hàng báo theo kết quả thật (`enqueueIds`: đã xong / đã có trong hàng / gỡ tạm dừng) | Playwright |
| E4 | `bili.cookies.status`: lỗi kiểm → `check_error` (không phải `error`) | `test_bili_native.py::test_e4…` |
| E5 | Chọn một phần số tập giữ số tập thật (`index`, `total` từ inspect) | `test_add_jobs.py::test_e5…` |
| E6 | `job_queue.set_change_hook` → mọi thay đổi hàng chờ phát `queue.changed` | `test_queue_a9.py::test_e6…` |
| E7 | `DELETE /api/jobs/{id}`: job đang chạy / giữ ghế → 409; job đang chờ → gỡ khỏi hàng rồi xoá | `…::test_e7…` |
| E8 | `api()` kèm `details` của server; hộp xoá phim hiện tên; nghe `config.changed` (Phim đã làm) | đọc code + Playwright smoke |

## Nhóm F — thư viện / vận hành
| Mã | Sửa | Test |
|---|---|---|
| F2 | `hongguo_bridge.rebind_instance_paths()` gọi sau `apply_env` trong sidecar; mặc định work của CÂY NÀY (không gốc ổ) | `test_hg_rebind_f2.py` |
| F3 | Quét thư viện: tập mới hơn file gộp > 60 s → `need_merge` (`stale_new`) | `test_disk_library.py::test_f3…` |
| F4 | `disk_library.folder_of(name)` (gốc → thư mục Hongguo 2 báo) cho Gộp / Xoá / Dọn / Poster / Test BQ | `…::test_f4…` |
| F5 | `_folder_merge_lock` (file lock trong thư mục bộ phim) cho `merge_series_copy` / `merge_series_normalized` | `test_hg_merge_lock_f5.py` |
| F6 | Gộp job feeder: copy 1 phần lỗi → encode lại TẤT CẢ | `test_feeder_concat_f6.py` (ffmpeg thật) |
| F7 | So «đã làm» bằng đường thô + `realpath` (junction / ổ mạng); cả kiểm «job đang dùng» trước khi xoá | `…::test_f7…` |
| F8 | Canva callback mặc định `core.instance.server_base()/canva/callback` (bỏ ngoại lệ cổng cứng ở test F4) | `test_f4_services.py::test_f8…` |
| F9 | ffmpeg gộp tập `timeout` (`HG_MERGE_TIMEOUT_SEC`, 6 h); khoá preflight xoá lỗi → nghỉ, không quay CPU; `migrate_work` nguồn = work root instance, từ chối đích trùng nguồn | `test_hg_merge_lock_f5.py::test_f9…` |

## Lưu ý vận hành
- F8: app Canva đã đăng ký redirect `:8802` → đặt `CANVA_REDIRECT_URI` hoặc đăng ký thêm URL của server instance.
- A7: job cha có thể giữ ghế hàng chờ trong lúc ghép Full (trước báo lỗi giả rồi nhảy job kế).
- E7: muốn xoá job đang giữ ghế (HOLD) → bấm Dừng trước.

## Soát lại sau sửa (4 subagent chỉ đọc: 3 code-reviewer theo vùng + 1 bug-hunter lần luồng đầu-cuối)
Mọi mục dưới đều đã mở code xác nhận; phần lớn có script tái hiện của agent. Cloud: 1116 → 1130 pass, 0 fail.

| Mã review | Mức | Lỗi (do sửa trước gây ra / sửa chưa đúng) | Sửa |
|---|---|---|---|
| R1 / B1 | P1 | A4: worker hàng chờ, /translate, mark-done xoá cờ Dừng TRƯỚC claim → luồng cũ chạy tiếp | `_clear_stop` hoãn khi luồng cũ còn giữ claim; `_claim_stage` xoá cờ khi nhận được claim sau Dừng; hàng chờ gặp «lượt cũ chưa thoát» → `stopped` (không cộng chuỗi lỗi); mark-done 409 |
| R2 / B2 | P1 | A4: hết 30 s cướp claim → luồng cũ còn sống nhả claim mới, 2 lượt cùng job | Bỏ cướp claim; quá hạn chỉ báo (log gợi ý restart) |
| B3 | P1 | /translate: `_clear_stop` rồi mới kiểm Dừng → kiểm luôn False | Kiểm `_check_stopped` trước |
| R3 / R4 / B5 | P1–P2 | Xoá job vừa Dừng (luồng cũ chưa thoát), xoá job cha khi part chạy, xoá part khi cha giữ ghế, «Xoá phim + thư mục» không chặn gì | `_delete_block_reason` (claim thô, tiến trình con, bước running thật, ghép Full nền, giữ ghế — job + mọi part + job cha) dùng cho `DELETE /api/jobs` và `/films/delete` |
| B4 | P2 | Dừng job đang chờ trong hàng → tới lượt vẫn chạy | `stop_job` gỡ job khỏi hàng |
| B6 | P2 | Ghép Full nền không tính là bận → heal / xoá chen vào | `_job_lineage_busy` xét `_SPLIT_MERGE_QUEUED` |
| B7 | P2 | «Chạy» (/start) phim ≥ 3 h ASR cả phim trên job cha | `_needs_split_path` → đưa vào hàng chờ (đường auto-split) |
| B8 | P2 | Job xong ngoài runner (ghép nền lúc khởi động…) không bao giờ tự đăng | `publish_on_done` ở nhánh «đã hoàn tất trước đó» và sau ghép nền |
| B9 | P2 | Video quá dài bị từ chối → bản ghi kẹt đầu hàng đăng, chặn mọi video sau | Từ chối thì gỡ bản ghi |
| B11 | P3 | ASR riêng phim dài: split / merge ASR không truyền work root | `work_root=WORK_ROOT` |
| R5 (D5) | P2 | Hàng đăng ở data/ dùng chung mọi instance cùng cây → instance test xả hàng của v6 | Drain chỉ xử lý bản ghi có job trong work root của instance (`_own_record`) |
| R6 (A7) | P3 | Dừng lúc đợi ghép Full → `failed` | → `stopped` |
| R7 (A10) | P3 | Vòng park hàng chờ xoá cờ Dừng người dùng đặt cho 1 part | `_clear_stop(parts=True)` chỉ ở thao tác người dùng (Chạy, Chạy tự động, xếp hàng) |
| R8 (A9) | P3 | `app/main._import_legacy` đổi work root không nạp lại hàng chờ | `_load()` |
| R1 cfg | P1 | B6: key CHỈ có trong config.json (AGENT_BASE_URL/API_KEY, LLM_ENABLE_THINKING…) trả mặc định | `_legacy_cfg()` — key của config.json giữ giá trị như trước |
| R2 split | P1 | C2: `round(kf, 3)` < PTS thật → -ss lùi 1 GOP (fps phân số) | `round(kf + 0.0005, 4)` |
| R3 split | P2 | C2: MKV có B-frame vẫn lùi 1 GOP | Cắt 1 lượt bằng segment muxer (`_split_by_segment_muxer`), mốc thật = tổng thời lượng đo lại; lỗi → cắt từng part như cũ |
| R4 | P2 | B7: «chỉ trả phần suy nghĩ» làm model chính bị bỏ 10 phút | Tính là lỗi của lô (`lot_specific`) |
| R5 live | P2 | B1: `live_begin` chỉ có tác dụng với job đầu tiên sau khởi động | Luôn quan sát (`live_model(None)`) |
| R6 nano | P2 | C3: tập ngắn — 1 đoạn lỗi làm hỏng cả ASR | Sàn `ASR_MAX_FAILED_SEC` (10 s) |
| R7 400 | P3 | B2: 400 tài khoản / max_tokens bị coi lỗi của lô | Thêm mẫu vào `_MODEL_WIDE_400_RE` |
| publish | P3 | D5 job đã đăng 1 kênh kẹt «uploading»; cờ Bỏ qua xoá sau khi UI đã hiện job; chữ ký D10 theo mtime (chép file → đăng trùng); `upload_error` cũ không xoá; file gộp dở khi ffmpeg quá hạn; `_keys("")`/URL bị realpath | Đã sửa từng chỗ (auto_publisher, hongguo_bridge, disk_library) |

Còn lại (P3, chưa sửa — ghi để làm sau): đánh thức job park ngoài hàng chờ có thể cộng chuỗi lỗi khi job chưa chọn giọng
(B10, nghi ngờ); lịch sử đăng ghi cả khi mọi phần đã đăng trước đó; khoá gộp F5 chưa bọc bước dọn tập của worker cũ;
`/films/merge-parts` không đi qua `_SPLIT_MERGE_QUEUED`; `server_down` của Aurora dính cả lượt gọi; model llama có «/»
không tiền tố `llama/` phụ thuộc llama trả lời trong 2 s.
Lưu ý: một lần chạy pytest đã ghi `data/films.db` (file có trong git) — test nào đó dùng DB thật; đã khôi phục file.


## Kiểm lại 5 lỗi luồng của mục «Soát lại» (2026-11-29, phiên khác)
| Lỗi | Kết quả kiểm code | Thêm |
|---|---|---|
| «Chạy» phim ≥ 3 h ASR cả phim (B7) | Đúng: `start_job` → `_needs_split_path` → đưa vào hàng chờ (tự chia part). «Chạy tự động» vốn đã qua `_check_and_run_auto_split_parts` | — |
| Job xong ngoài hàng chờ không tự đăng (B8) | **Còn sót**: chỉ runner hàng chờ + ghép Full nền gọi `publish_on_done`; «Chạy tự động» / «Chạy» / làm lại 1 bước render xong không ai xếp đăng | `server._publish_on_done_hook` (hook ghi manifest): job chuyển sang Xong bằng bất kỳ đường nào → `publish_on_done` (kênh đã gán) hoặc `enqueue_publish` (công tắc Tự đăng). Gọi trùng vô hại (bỏ kênh đã có link, bản ghi gộp theo (job, kênh)). Test `tests/test_publish_on_done_hook.py` |
| Video quá dài bị từ chối kẹt hàng đăng (B9) | Đúng: `publish_job` từ chối → `_dequeue_job_record`; `enqueue_publish` từ chối trước khi ghi bản ghi | — |
| Instance test đăng hộ hàng của v6 (R5) | Đúng: drain chỉ xử lý `_own_record` (job có trong work root của instance) | **Hệ quả phụ**: bản ghi của job đã XOÁ không instance nào xử lý → nằm mãi, đếm sai «đang chờ đăng». `delete_job` nay gỡ bản ghi hàng đăng của job + part |
| Tập ngắn hỏng ASR vì 1 đoạn lỗi (R6) | Đúng: ngưỡng = max(2 % thời lượng thoại, `ASR_MAX_FAILED_SEC`=10 s); hết VRAM sau khi thử lại vẫn báo lỗi | — |
