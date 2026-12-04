# 2026-12-04 — Báo cáo review toàn codebase: đợt 1 (8 lỗi đã kiểm trên code)

Nguồn: `codebase_review_report.md` (user gửi). Mỗi mục dưới đã đối chiếu code thật trước khi sửa; mục báo cáo thổi phồng
ghi ở cuối. Mức kiểm: **cloud** (unit test) — chờ Windows/job thật.

| # | Lỗi | Sửa | Test |
|---|---|---|---|
| 1 | `hongguo_rpc.reap_orphan_helpers(only_children=False)` khớp tiền tố chung `engine-native-pineline` → giết engine Hongguo của V2 | Dọn máy chỉ giết helper là con mình hoặc mồ côi (cha chết); engine native phải mang đúng log của instance | `test_hg2_engine_dir.py::test_reap_machine_wide_spares_other_instance_engine` |
| 2 | `sfx_lib.run_subprocess` gọi `ROOT/sfx_lib.py` (không tồn tại) → render nhạc nền crash | Gọi `engines/sfx_lib.py` | `test_sfx_lib_subprocess.py` |
| 3 | TTS: wav thiếu/hỏng → cắm im lặng rồi `done` (OOM → video câm) | > max(3, 5%) câu mất tiếng → `tts` failed, tts.json chỉ giữ câu tốt; wav hỏng lượt trước → xoá, đọc lại | `test_tts_lost_guard.py` |
| 4 | Soát: đổi live sang AI máy giữa job → bỏ qua `_local_sem` + cắt ngữ cảnh | So với model gốc của pool | `test_live_model_b1.py::test_live_switch_to_local_still_uses_semaphore` |
| 5 | `agent_heal`: cờ `.stop` → `reset_state` mức safe → watch tự xoá bản dịch/TTS của job người dùng đã Dừng | Job có `.stop`: mọi hành động safe chuyển sang aggressive (cần xác nhận) | `test_heal_stop_flag.py` |
| 6 | Sidecar `importlib.reload(test_channel)` (đẻ daemon recheck, xoá cooldown robot), reload hongguo (mồ côi MainKt) | Bỏ toàn bộ 29 reload trong `agent_tele_cmd.py`; `wait_and_check_test_video` đi qua cooldown | `test_tele_cmd_no_reload.py`, `test_recheck_bot_check.py` |
| 7 | `asr_fix_align` lọc tag cũ `monotonic_fix` → `hybrid_fa` 0 cửa sổ | Nhận cả hàng `nano_fallback` từ Para | `test_asr_fix_align_tags.py` |
| 8 | `mixed_audio.wav` 24-bit stereo vượt 4 GiB ở ~4,1h; stderr encode audio song song là PIPE không đọc | `-rf64 auto` (file nhỏ vẫn là WAV thường); stderr ra file `_audio.err.log` | bộ render hiện có |

**Restart:** :8806 (server) và sidecar :8816 nếu chạy.

## Không sửa / bị thổi phồng
- Ternary `exhausted_ok if force else exhausted_ok` (test_channel:724): vô hại, đúng ý (fallback dự án hết quota).
- `assemble.py` (mono 24-bit): giới hạn 4 GiB ở ~8,3h — chưa cần RF64.
- Nhóm bảo mật (CSRF/SSRF/path traversal/XSS): đúng kỹ thuật, rủi ro thực tế thấp (127.0.0.1) — đợt 2.

## Recheck
- Cloud: Pass (các test trên + bộ đầy đủ).
- Windows / job thật: chờ.

## Đợt 2 — bảo mật (2026-12-04)

| Lỗi | Sửa | Test |
|---|---|---|
| CSRF: chỉ `/api/*` kiểm Origin/Referer → `/films/delete`, `/config`, `/library/action`, `/canva/create`… lọt | Mọi POST/PUT/PATCH/DELETE đều kiểm | `test_app_integration.py::test_guard_blocks_cross_origin_writes_outside_api` |
| Path traversal qua `{job_id}`/tên file ở >30 route | Cổng server chặn `..`, `\`, NUL trong path (đã giải mã %xx) → 400 | `test_guard_blocks_path_traversal` |
| `POST /api/settings` ghi mọi key (MODEL_START_CMD, VIENEU_PY…) = chạy lệnh tuỳ ý | Từ chối key `*_CMD/_PY/_PYTHON/_EXE/_BIN/_ARGS/_SCRIPT/_SHELL`, `MODEL_START*`, `PYTHON*` (trả `rejected_keys`; sửa tay trong config) | `test_ai_models.py::test_settings_*` |
| SSRF rò key: `ai/models`, `test-llm` gửi key đã lưu tới `base_url` tuỳ ý | Key đã lưu chỉ gửi tới đúng scheme+host+port đã lưu | `test_providers.py::test_list_models_never_sends_saved_key_to_foreign_base` |
| `/canva/create` `thumb_filename` = đường dẫn → đọc file tuỳ ý; `fetch_poster` nhận đường dẫn | Chỉ lấy tên file / tên thư mục | `test_path_guards_b2.py` |
| `library_action("delete_local")` tên `..` → xoá thư mục tuỳ ý | Chỉ thư mục con trực tiếp của thư viện | `test_path_guards_b2.py::test_child_dir_name` |
| XSS ở trang OAuth callback (lỗi/tên kênh chèn thô) | `html.escape` (server + sidecar; JS Canva không nội suy msg) | `test_oauth_callback_escapes_error` |

Chưa làm (đợt sau nếu cần): `csp: null` của Tauri + DOM XSS trong `films_ui.html`/`hongguo2.html`; OAuth `state` rỗng;
`POST /api/v6/paths` cho trỏ thư mục engine tuỳ ý (đã có chặn CSRF ở cổng).
