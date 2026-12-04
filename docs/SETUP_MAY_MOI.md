# Pineline V6 — cài trên MÁY MỚI / máy khác cấu hình

Cập nhật 2026-11-11 (machine-config). Mọi thứ phụ thuộc máy (cổng llama/Aurora/Hongguo, thư mục presets/model/thư viện,
lệnh đổi preset) giờ là **key trong `pineline.config.json`** — không phải sửa code. Mặc định = cấu hình máy gốc.

Kiểm tra nhanh mọi thứ: **`python scripts\check_env.py`** (doctor; xem mục 8).

## 1. Bắt buộc

| Cái | Ghi chú |
|-----|---------|
| **Driver NVIDIA** mới | `nvidia-smi` phải ra GPU. RTX 50-series (Blackwell) cần driver mới + `--cuda cu128`. |
| **Python 3.11 hoặc 3.12** (64-bit, Add to PATH) | Không dùng 3.13 Store. |
| **FFmpeg** (ffmpeg + ffprobe trong PATH) | `winget install Gyan.FFmpeg`, mở lại CMD, `ffmpeg -version`. |
| **install.py** | `python scripts\install\install.py --gpu --cuda cu128` — tạo `pineline_env` + `vieneu_env`, ghi `pineline.config.json`. |

**Ollama KHÔNG bắt buộc.** V6 dùng 3 loại AI, chọn trong **Cài đặt → AI dịch** (không cần sửa file):
nhà cung cấp API (DeepSeek, Alibaba Qwen, hoặc «+ Thêm nhà cung cấp khác…» — OpenAI, Gemini, OpenRouter…), Aurora
(`chatgpt/…`), AI trên máy (`local` = llama-server :8083, `local/<tên>` = Ollama). Không còn 9router / `LLM_BASE_URL`.

## 2. AI trên máy (tuỳ chọn): llama.cpp `llama-server` + presets GGUF

- Cài llama.cpp (bản CUDA), tải GGUF.
- Thư mục presets (máy gốc `E:\models\presets`) gồm `models.json`, `active.json`, script đổi model `start-model.ps1`
  (kill llama-server cũ → mở preset mới ở cổng 8083). Pineline gọi script này khi cần `TRANSLATE_PRESET`/`REVIEW_PRESET`.
- Khác máy gốc thì sửa: `LLAMA_BASE_URL` (vd `http://127.0.0.1:8090/v1`), `MODEL_PRESETS_DIR`, `MODEL_START_SCRIPT`.
  Không dùng PowerShell → `MODEL_START_CMD`, vd `"bash /opt/llama/switch.sh {preset} --port {port}"`
  (placeholder: `{script} {preset} {presets_dir} {host} {port} {base_url}`).
- Không có presets: `AUTO_SWITCH_PRESETS=0` → Pineline bỏ qua đổi preset, dùng model đang chạy.

## 3. Aurora / ChatGPT proxy (tuỳ chọn)

Model `chatgpt/...` (plan, review, pass1, agent…) gọi Aurora: `AURORA_BASE_URL` → `CHATGPT_BASE_URL`
(máy gốc `http://127.0.0.1:3377/v1`) → `AURORA_FALLBACK_URLS` (Aurora LAN; `off` = tắt).

**Máy không có Aurora**: đổi các key đang là `chatgpt/...` sang model khác (vd `local` = llama-server, hoặc model của
`LLM_BASE_URL`): `PLAN_MODEL`, `REVIEW_MODEL`, `REVIEW_PASS1_MODEL`, `AURORA_REVIEW_MODEL`, `AGENT_MODEL`,
`NAME_MODEL`, `PRONOUN_MODEL`, `CHATGPT_MODEL`. Không đổi thì bước đó báo lỗi rõ
("Không tới được Aurora/ChatGPT … đổi PLAN_MODEL/…") — Pineline không tự đổi model ngầm.
Doctor liệt kê key nào đang dùng `chatgpt/...`.

## 3b. OmniVoice — lồng tiếng thứ 2 (BẮT BUỘC cho job tiếng Anh)

VieNeu chỉ đọc tiếng Việt. Job «Dịch sang: English» lồng tiếng bằng OmniVoice với model đa ngôn ngữ `k2-fsa/OmniVoice`.

```bat
scripts\install_omnivoice.bat
```
- Đã có `OMNI_PY` chạy được (`import omnivoice`) → dùng lại, KHÔNG cài đè; chưa có → tạo `..\omnivoice_env` (torch
  cu128 cho RTX 50; `--cuda cu126` driver cũ; `--cpu` không GPU). `--upgrade` cập nhật gói omnivoice.
- Tải sẵn `OMNI_MODEL` (tiếng Việt) + `OMNI_MODEL_EN` (tiếng Anh) vào `HF_HOME`; đọc thử 1 câu tiếng Anh bằng giọng
  clone đầu tiên → `scratch\omnivoice_test_en.wav`; ghi `OMNI_PY / OMNI_CWD / OMNI_DEVICE / OMNI_MODEL_EN`.
- Kiểm: `python scripts\check_env.py` (mục «OmniVoice …»).

## 4. Hongguo (tuỳ chọn — chỉ khi dùng tải Hongguo)

V6 dùng **Hongguo 2** (app HongguoWinUI): Pineline tự chạy engine của nó, JSON-RPC qua stdio — bản mới
`engine\hongguo-engine.exe` (WinUI ≥ 2.0.17 / Engine 3.x) với tham số lấy từ `engine\engine.json` của app
(dùng chung dữ liệu / license `%APPDATA%\HongguoDownloader` với app; thư mục lưu = `HG2_SAVE_FOLDER` > saveFolder của app
> `LIBRARY_DIR` nếu có > `%USERPROFILE%\Videos\Hongguo`; log `…\logs\engine-native-pineline-<instance>-<cổng>.log`),
bản cũ `runtime\bin\java.exe` + `lib\helper.jar` — không còn Hongguo 1 / Downloader HTTP :8000 (`HONGGUO_BASE_URL` bỏ từ 2026-11-15).
1. Cài Hongguo 2 trên máy, mở 1 lần (đăng nhập / license ở Settings của Hongguo 2) để nó bung engine.
2. Engine được tìm theo thứ tự: Cài đặt → Thư mục → «Engine Hongguo 2» (khoá `HG2_ENGINE_DIR`) > env `HG_ENGINE_DIR` >
   tự dò `%LOCALAPPDATA%\HongguoWinUI\current\engine`, `…\HongguoWinUI\<phiên bản>\engine`, `%LOCALAPPDATA%\Programs\…`,
   `Program Files\…`. Cài chỗ khác → điền thư mục chứa `runtime` và `lib`.
3. `python scripts\check_env.py` dòng «Hongguo 2» phải OK.
Thư viện phim: thư mục lưu của Hongguo 2 (tự đọc), không có thì `LIBRARY_DIR` (mặc định `D:\Lib`). Thiếu Hongguo 2 →
mục tải / thư viện Hongguo báo «Chưa có Hongguo 2 trên máy»; job thường (link Bilibili/YouTube, file trên ổ) vẫn chạy.

## 5. Chép tay từ máy cũ (KHÔNG có trong git/zip)

| Thứ | Đặt ở | Key liên quan |
|-----|-------|---------------|
| `pineline.config.json` (có API key) | gốc dự án | — (hoặc chép `config\pineline.config.example.json` rồi điền) |
| `voices/`, `voice_samples/` | gốc dự án | — |
| `models/` (cdx23 tách nhạc nền…) | gốc dự án | — |
| `cookies/` | gốc dự án | — |
| Model MT zh→vi (HachimiMT ct2) | `E:\models\mt\…` hoặc tuỳ | `MT_MODEL_DIR`, `MT_ZH_VI_LOCAL` (không có → tự tải HF lần đầu) |
| FireRedASR2S + model | tuỳ | `FIRERED_ROOT`, `FIRERED_MODELS` (chỉ khi dùng ASR FireRed) |
| `yt_uploader` + `client_secret.json` | `Z:\yt_uploader` hoặc tuỳ | `YT_UPLOADER_DIR` (chỉ khi upload YouTube) |
| GGUF + presets llama | tuỳ | `MODEL_PRESETS_DIR`… (mục 2A) |
| venv VieNeu / OmniVoice | install.py tạo | `VIENEU_PY`, `OMNI_PY`, `OMNI_CWD` |

## 6. Thư mục work

```bat
mkdir work
rem hoặc junction sang ổ lớn:
mklink /J work E:\pineline_work
```

## 7. Bảng key phụ thuộc máy

Đặt trong `pineline.config.json` (ưu tiên: biến môi trường > file > mặc định; riêng `LLM_*`, `AGENT_*`,
`CHATGPT_*`, `AURORA_BASE_URL`: file > env). Mẫu đầy đủ: `config\pineline.config.example.json` (mục `_machine_keys_help`).

| Key | Mặc định | Ý nghĩa |
|-----|----------|---------|
| `LLAMA_BASE_URL` | `(trống)` | llama-server /v1 (GGUF local). Trống = LLM_BASE_URL nếu trỏ localhost, không thì http://127.0.0.1:8083/v1 |
| `AUTO_SWITCH_PRESETS` | `1` | 1 = tự đổi preset llama (TRANSLATE_PRESET/REVIEW_PRESET) bằng script; 0 = không bao giờ đổi, dùng model đang chạy |
| `MODEL_PRESETS_DIR` | `E:\models\presets` | Thư mục presets llama.cpp (active.json, models.json, script khởi động). Không tồn tại = bỏ qua đổi preset |
| `MODEL_START_SCRIPT` | `start-model.ps1` | Script đổi preset (tương đối theo MODEL_PRESETS_DIR hoặc đường dẫn tuyệt đối) |
| `MODEL_START_CMD` | `(trống)` | Lệnh đổi preset tuỳ ý; placeholder {script} {preset} {presets_dir} {host} {port} {base_url}. Trống = powershell -ExecutionPolicy Bypass -File {script} {preset} |
| `AURORA_BASE_URL` | `(trống)` | Aurora/ChatGPT proxy cho model chatgpt/... (ưu tiên trước CHATGPT_BASE_URL) |
| `CHATGPT_BASE_URL` | `http://127.0.0.1:3377/v1` | Proxy ChatGPT local (plan/review/agent dùng model chatgpt/...) |
| `AURORA_FALLBACK_URLS` | (trống) | Aurora dự phòng (phân cách dấu phẩy). 'off' = không dùng |
| `AGENT_BASE_URL` | `(trống)` | LLM cho agent chat/feeder; trống = LLM_BASE_URL |
| `HG2_ENGINE_DIR` | (trống = tự dò) | Thư mục engine Hongguo 2 (có `runtime\bin\java.exe`, `lib\helper.jar`) |
| `MT_MODEL_DIR` | `E:\models\mt` | Thư mục model MT zh→vi (HachimiMT ct2); MT_ZH_VI_LOCAL = trỏ thẳng 1 model |
| `LIBRARY_DIR` | `D:\Lib` | Thư viện phim tải về (Hongguo output / nguồn job) |
| `YT_UPLOADER_DIR` | `Z:\yt_uploader` | Thư mục tool yt_uploader (accounts, client_secret.json, queue_state.json) |
| `LIB_SAMPLE_DIR` | `(trống)` | Thư mục mẫu cắt thử bản quyền (lib_check); trống = mặc định cũ ghi trong lib_check.py |
| `VIENEU_PY` | `(trống)` | python.exe của venv VieNeu-TTS (install.py tự ghi) |
| `FIRERED_ROOT` | `(trống)` | Mã nguồn FireRedASR2S; trống = vendor/FireRedASR2S |
| `FIRERED_MODELS` | `(trống)` | Model FireRed; trống = FIRERED_ROOT/pretrained_models |
| `HF_HOME` | `(trống)` | Cache HuggingFace |

## 8. Doctor

```bat
python scripts\check_env.py              rem đầy đủ, gọi thử LLM/Aurora/Hongguo (timeout ngắn)
python scripts\check_env.py --offline    rem không gọi mạng
python scripts\check_env.py --show       rem in giá trị hiệu lực các key máy
```

Bảng `OK / THIẾU / TUỲ CHỌN / CẢNH BÁO` + cách sửa. Chạy bằng python của venv app (`pineline_env`) để kiểm cả torch+CUDA.
Không còn THIẾU → chạy `run_v6.bat  (→ http://127.0.0.1:8806/)`.
