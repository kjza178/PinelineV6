#!/usr/bin/env python3
"""check_env.py — "Doctor" kiểm tra máy trước khi chạy Pineline (máy mới / máy khác cấu hình).

Chạy:   python scripts/check_env.py            (đầy đủ: gọi thử LLM/Aurora/Hongguo, timeout ngắn)
        python scripts/check_env.py --offline  (KHÔNG gọi mạng — chỉ kiểm file/thư mục/chương trình)
        python scripts/check_env.py --no-torch (bỏ kiểm torch+CUDA, nhanh hơn)
        python scripts/check_env.py --show     (in thêm giá trị hiệu lực của các key máy)

Kết quả: bảng  OK / THIẾU / TUỲ CHỌN / CẢNH BÁO  kèm cách sửa. Exit code 1 nếu có mục THIẾU.
Chỉ dùng stdlib. Không in API key.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent if HERE.name == "scripts" else HERE
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass

OK, MISS, OPT, WARN, SKIP = "OK", "THIẾU", "TUỲ CHỌN", "CẢNH BÁO", "BỎ QUA"
ROWS: list[tuple[str, str, str, str]] = []


def row(item: str, status: str, detail: str = "", fix: str = "") -> None:
    ROWS.append((item, status, detail, fix))


def _load_machine():
    try:
        try:
            from core import config as cfg  # V5/V6
        except ImportError:
            import config as cfg  # type: ignore  # V4
        try:
            cfg.inject_env()  # config.json + pineline.config.json → env của tiến trình doctor
        except Exception:  # noqa: BLE001
            pass
        try:
            from core import machine as m
        except ImportError:
            import machine as m  # type: ignore
        return cfg, m
    except Exception as e:  # noqa: BLE001
        row("Nạp core.config/machine", MISS, str(e)[:120], "Chạy từ thư mục gốc dự án; kiểm tra file config.py")
        return None, None


def _http_get(url: str, timeout: float = 3.0) -> tuple[bool, str]:
    try:
        req = urllib.request.Request(url, headers={"Authorization": "Bearer sk-local"})
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            return True, f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        # có trả lời = dịch vụ đang chạy (401/404 vẫn là "sống")
        return e.code < 500, f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:80]


def check_python() -> None:
    v = sys.version_info
    s = f"{v.major}.{v.minor}.{v.micro} ({sys.executable})"
    if (v.major, v.minor) in ((3, 11), (3, 12)):
        row("Python", OK, s)
    elif (v.major, v.minor) >= (3, 10):
        row("Python", WARN, s, "Khuyên dùng Python 3.11 hoặc 3.12 (install.py tạo venv)")
    else:
        row("Python", MISS, s, "Cài Python 3.11/3.12 (tick 'Add to PATH')")


def check_programs() -> None:
    for exe in ("ffmpeg", "ffprobe"):
        p = shutil.which(exe)
        row(exe, OK if p else MISS, p or "không có trong PATH",
            "" if p else "Cài FFmpeg (bản full, có nvenc) và thêm thư mục bin vào PATH")
    smi = shutil.which("nvidia-smi")
    if not smi:
        row("GPU NVIDIA (nvidia-smi)", MISS, "không thấy nvidia-smi",
            "Cài driver NVIDIA mới. Không có GPU: đặt RENDER_ENCODER=x264, VIENEU_DEVICE/OMNI_DEVICE/MT_ZH_VI_DEVICE=cpu (rất chậm)")
        return
    try:
        out = subprocess.run([smi, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=15).stdout.strip()
        row("GPU NVIDIA (nvidia-smi)", OK if out else WARN, out.replace("\n", " | ")[:120] or "không đọc được")
    except Exception as e:  # noqa: BLE001
        row("GPU NVIDIA (nvidia-smi)", WARN, str(e)[:80])


def check_torch(skip: bool) -> None:
    if skip:
        row("torch + CUDA", SKIP, "--no-torch")
        return
    if importlib.util.find_spec("torch") is None:
        row("torch + CUDA", WARN, "python này không có torch",
            "Chạy doctor bằng python của venv app (pineline_env) hoặc: python install.py --gpu")
        return
    code = "import torch;print(torch.__version__, torch.cuda.is_available(), torch.version.cuda)"
    try:
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
        txt = (out.stdout or out.stderr).strip().splitlines()[-1:] or [""]
        cuda_ok = " True " in f" {txt[0]} "
        row("torch + CUDA", OK if cuda_ok else WARN, txt[0][:100],
            "" if cuda_ok else "Cài torch bản CUDA (install.py --gpu) — torch CPU chạy ASR/TTS rất chậm")
    except Exception as e:  # noqa: BLE001
        row("torch + CUDA", WARN, str(e)[:80])


def check_python_pkgs() -> None:
    """Python ĐANG chạy doctor có đủ thư viện của server không (2026-11-16: server chạy bằng python hệ thống thiếu demucs
    → ASR bỏ bước tách giọng, chỉ thấy CẢNH BÁO trong log)."""
    pick = ROOT / ".pineline_env_path"
    venv = pick.read_text(encoding="utf-8").strip() if pick.is_file() else ""
    same = (not venv) or Path(venv).resolve() == Path(sys.executable).resolve()
    row("Python đang dùng", OK if same else WARN, sys.executable,
        "" if same else f"run_v6.bat chạy server bằng {venv} — chạy doctor bằng python đó để kiểm đúng")
    for mod, need, why in (("demucs", WARN, "tách giọng trước ASR (thiếu → ASR trên âm gốc, kém hơn) + âm nền demucs_*"),
                           ("faster_whisper", OPT, "lời mẫu khi tạo giọng clone"),
                           ("yt_dlp", WARN, "tải link không phải Bilibili / dự phòng Bilibili"),
                           ("google_auth_oauthlib", WARN, "đăng YouTube + kênh test bản quyền (thiếu → trang Phim / Test BQ lỗi)"),
                           ("googleapiclient", WARN, "đăng YouTube + kênh test bản quyền"),
                           ("psutil", WARN, "dừng / dọn tiến trình engine"),
                           ("funasr", OPT, "ASR Nano / Paraformer / SenseVoice — scripts\\install\\install_funasr_safe.bat")):
        if importlib.util.find_spec(mod) is None:
            row(f"thư viện {mod}", need, f"thiếu — {why}",
                f"\"{sys.executable}\" -m pip install -r scripts\\install\\install\\requirements-main.txt")
        else:
            row(f"thư viện {mod}", OK, "có")
    # 2026-11-19: FireRed KHÔNG cài bằng pip — mã nguồn ở vendor/FireRedASR2S, engine tự thêm vào sys.path
    # (find_spec("fireredasr2s") luôn «thiếu» = báo sai). Kiểm thư viện phụ thuộc mà install_firered_asr.bat cài.
    miss = [mod for mod in FIRERED_DEPS if importlib.util.find_spec(mod) is None]
    row("thư viện cho FireRed", OPT if miss else OK,
        f"thiếu {', '.join(miss)} — chỉ cần khi dùng ASR FireRed" if miss else "đủ (" + ", ".join(FIRERED_DEPS) + ")",
        "scripts\\install_firered_asr.bat" if miss else "")


# Thư viện pip mà FireRedASR2S cần (cùng danh sách scripts/install_firered_asr.bat cài) — tên module import.
FIRERED_DEPS = ("cn2an", "kaldiio", "kaldi_native_fbank", "sentencepiece", "textgrid", "peft")


def check_config_files() -> None:
    for name, need in (("pineline.config.json", True), ("config.json", False)):
        p = ROOT / name
        if not p.exists():
            row(name, MISS if need else OPT, "chưa có",
                "Chạy install.py hoặc chép config/pineline.config.example.json → pineline.config.json rồi sửa"
                if need else "Không bắt buộc")
            continue
        try:
            raw = p.read_bytes()
            if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                # 2026-12-01: PowerShell `>` ghi UTF-16 — Pineline đọc được (core.config) nhưng nên đổi về UTF-8
                json.loads(raw.decode("utf-16"))
                row(name, WARN, f"{p} (UTF-16)", "Đọc được, nhưng nên lưu lại dạng UTF-8 (khôi phục bằng git show trong cmd, "
                                                 "không phải PowerShell)")
                continue
            json.loads(raw.decode("utf-8-sig"))
            row(name, OK, str(p))
        except Exception as e:  # noqa: BLE001
            row(name, MISS, f"JSON lỗi: {str(e)[:80]}", "Sửa cú pháp JSON (dấu phẩy, ngoặc kép, \\\\ trong đường dẫn)")


def _models_using(m, prefixes: tuple[str, ...]) -> list[str]:
    keys = ("TRANSLATE_MODEL", "REVIEW_MODEL", "REVIEW_PASS1_MODEL", "PLAN_MODEL",
            "AURORA_REVIEW_MODEL", "AGENT_MODEL", "NAME_MODEL", "PRONOUN_MODEL")
    out = []
    for k in keys:
        v = m.setting(k, "").lower()
        if v and (v.startswith(prefixes) or (prefixes == ("ollama/",) and v.endswith("-cloud"))):
            out.append(f"{k}={m.setting(k, '')}")
    return out


def _tts_gpu_row(py: Path) -> None:
    """2026-11-21: lồng tiếng (VieNeu) chạy GPU hay CPU = torch trong vieneu_env có CUDA không."""
    if not py.is_file():
        return
    import subprocess
    code = "import torch;print(torch.__version__, torch.cuda.is_available())"
    try:
        r = subprocess.run([str(py), "-c", code], capture_output=True, text=True, timeout=180)
        out = (r.stdout or r.stderr or "").strip().splitlines()[-1:] or [""]
        line = out[0]
    except Exception as e:  # noqa: BLE001
        row("Lồng tiếng GPU (vieneu_env)", WARN, f"không chạy được {py.name}: {e}")
        return
    if line.endswith("True"):
        row("Lồng tiếng GPU (vieneu_env)", OK, f"torch {line} — lồng tiếng chạy GPU")
    else:
        row("Lồng tiếng GPU (vieneu_env)", WARN, f"torch {line or '?'} — lồng tiếng sẽ chạy CPU (rất chậm)",
            f'"{py}" -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128')


def check_llm(m, offline: bool) -> None:
    """2026-11-21: chỉ còn 3 loại AI — nhà cung cấp API, Aurora, AI trên máy (llama-server). LLM_BASE_URL bỏ."""
    lb = m.llama_base_url()
    if m.setting("LLM_BASE_URL", "") or m.setting("AGENT_BASE_URL", ""):
        row("LLM_BASE_URL / AGENT_BASE_URL", WARN, "còn trong pineline.config.json nhưng V6 không đọc nữa",
            "Có thể xoá 2 khoá này (và CLOUD_LLM_*) khỏi pineline.config.json")
    if offline:
        row("AI trên máy (LLAMA_BASE_URL)", SKIP, f"{lb} (offline)")
    else:
        ok, d = _http_get(m.llama_root_url() + "/health")
        row("AI trên máy (LLAMA_BASE_URL)", OK if ok else OPT, f"{lb} → {d}",
            "" if ok else "Chỉ cần khi dùng model 'local'. Sửa ở Cài đặt → AI → AI trên máy nếu llama chạy cổng khác")
    why = m.preset_switch_unavailable_reason()
    if not why:
        row("Đổi preset llama", OK, " ".join(m.model_start_cmd("<preset>"))[:110])
    else:
        row("Đổi preset llama", OPT, why,
            "Không có presets: pipeline dùng model đang chạy. Muốn đổi tự động: cài llama.cpp + GGUF, đặt "
            "MODEL_PRESETS_DIR/MODEL_START_SCRIPT (hoặc MODEL_START_CMD); không muốn: AUTO_SWITCH_PRESETS=0")


def check_aurora(m, offline: bool) -> None:
    used = _models_using(m, ("chatgpt/", "aurora/"))
    bases = m.aurora_base_urls()
    need = MISS if used else OPT
    if offline:
        row("Aurora/ChatGPT proxy", OPT if not used else WARN,
            f"{bases[0]} (offline) — dùng bởi: {', '.join(used) or 'không key nào'}",
            "Cần Aurora đang chạy, HOẶC đổi các key trên sang model khác (vd 'local')" if used else "")
        return
    for b in bases:
        ok, d = _http_get(b + "/models")
        if ok:
            row("Aurora/ChatGPT proxy", OK, f"{b} → {d}")
            return
    row("Aurora/ChatGPT proxy", need, f"không tới được {', '.join(bases)}; dùng bởi: {', '.join(used) or '-'}",
        "Bật Aurora/sửa AURORA_BASE_URL, HOẶC đổi PLAN_MODEL/REVIEW_MODEL/REVIEW_PASS1_MODEL/AGENT_MODEL sang model khác"
        if used else "Không key nào dùng chatgpt/... — bỏ qua được")


def check_cloud(m, offline: bool) -> None:
    """Model ollama/…-cloud (9router) — V6 bỏ hoàn toàn (2026-11-21): còn key nào dùng thì báo đổi."""
    used = _models_using(m, ("ollama/",))
    if used:
        row("9router/cloud LLM", MISS, f"V6 không dùng 9router — dùng bởi {', '.join(used)}",
            "Đổi các key trên sang deepseek/…, alibaba/…, chatgpt/… hoặc 'local' (Cài đặt → AI)")


def check_hongguo(m, offline: bool) -> None:
    """Hongguo 2 (engine RPC). Hongguo 1 (Downloader :8000) đã bỏ khỏi V6 — 2026-11-15."""
    try:
        import agents.hongguo_rpc as rpc
        ed = rpc.engine_dir()
        ok = rpc.helper_available()
    except Exception as e:  # noqa: BLE001
        row("Hongguo 2", OPT, f"lỗi dò engine: {e}", "Chỉ cần khi tải phim Hongguo")
        return
    kind = ""
    if ok:   # 2026-12-01: in loại engine — Hongguo 2 đổi bản (java → native hongguo-engine.exe) thấy ngay ở đây
        kind = " · engine native (hongguo-engine.exe)" if rpc.is_native(ed) else " · engine java (helper.jar, bản cũ)"
    row("Hongguo 2", OK if ok else OPT, str(ed) + kind, "" if ok else "Chỉ cần khi tải phim Hongguo: cài / mở Hongguo 2")


def _dir_row(item: str, p: Path | None, status_if_missing: str, fix: str, want_file: str = "") -> None:
    if p is None or str(p) in ("", "."):
        row(item, status_if_missing, "chưa đặt", fix)
        return
    try:
        is_dir, is_file = p.is_dir(), p.is_file()
    except OSError as e:  # junction/ổ mạng không đọc được
        row(item, WARN, f"{p} không đọc được ({e.strerror or e.__class__.__name__}) — junction/ổ chưa gắn?", fix)
        return
    if is_dir:
        try:
            has_want = (not want_file) or (p / want_file).exists()
        except OSError:
            has_want = False
        if not has_want:
            row(item, WARN, f"{p} (thiếu {want_file})", fix)
        else:
            row(item, OK, str(p))
    elif is_file:
        row(item, OK, str(p))
    else:
        row(item, status_if_missing, f"{p} không tồn tại", fix)


def _hf_cached(hf_home: str, model_id: str) -> bool:
    """Model HuggingFace đã nằm trong cache HF_HOME (thư mục hub/models--org--name có snapshots)."""
    if not hf_home or "/" not in model_id:
        return False
    d = Path(hf_home) / "hub" / ("models--" + model_id.replace("/", "--")) / "snapshots"
    try:
        return d.is_dir() and any(d.iterdir())
    except OSError:
        return False


def check_omnivoice(m) -> None:
    """2026-11-30: OmniVoice — engine lồng tiếng thứ 2, BẮT BUỘC cho job tiếng Anh (VieNeu chỉ đọc tiếng Việt)."""
    import subprocess
    fix = "scripts\\install_omnivoice.bat (dùng lại / tạo venv, tải model, đọc thử tiếng Anh)"
    py = m.setting("OMNI_PY", "")
    if not py or not Path(py).is_file():
        row("OmniVoice (python)", OPT, f"{py or 'chưa đặt OMNI_PY'} — không có thì job tiếng Anh không lồng tiếng được", fix)
        return
    code = "import torch, omnivoice; print(torch.__version__, torch.cuda.is_available())"
    try:
        r = subprocess.run([py, "-c", code], capture_output=True, text=True, timeout=180)
        line = ((r.stdout or "").strip().splitlines() or [""])[-1]
        ok = r.returncode == 0
        err = ((r.stderr or "").strip().splitlines() or [""])[-1]
    except Exception as e:  # noqa: BLE001
        ok, line, err = False, "", str(e)
    if not ok:
        row("OmniVoice (python)", WARN, f"{py}: không import được omnivoice — {err[:120]}", fix)
        return
    row("OmniVoice (python)", OK if line.endswith("True") else WARN,
        f"{py} · torch {line}" + ("" if line.endswith("True") else " — chạy CPU (rất chậm)"),
        "" if line.endswith("True") else fix + " --cuda cu128")
    hf = m.setting("HF_HOME", "")
    for key, default, what in (("OMNI_MODEL", "splendor1811/omnivoice-vietnamese", "tiếng Việt"),
                               ("OMNI_MODEL_EN", "k2-fsa/OmniVoice", "tiếng Anh")):
        mid = m.setting(key, "") or default
        got = _hf_cached(hf, mid)
        row(f"OmniVoice model {what}", OK if got else OPT,
            f"{mid} — {'đã tải' if got else 'chưa có trong HF_HOME, job đầu tiên sẽ tự tải (cần mạng)'}",
            "" if got else fix)


def check_dirs(m) -> None:
    copy = "Chép tay từ máy cũ (không có trong git)"
    _dir_row("voices/", ROOT / "voices", MISS, copy)
    _dir_row("voice_samples/", ROOT / "voice_samples", OPT, copy)
    _dir_row("models/ (cdx23, …)", ROOT / "models", OPT, copy + " — cần cho tách nhạc nền/âm thanh")
    _dir_row("cookies/", ROOT / "cookies", OPT, copy + " — cần khi tải Douyin/Bilibili/YouTube")
    # 2026-11-19 portable: thư mục job/tạm theo instance (instances/<tên>.json + <tên>.local.json), không cứng ROOT/work
    try:
        from core.instance import load as _load_inst
        inst = _load_inst()
        hint = (f"Chạy run_v6.bat (tự tạo), hoặc sửa work_root/temp trong instances/{inst.name}.local.json")
        _dir_row(f"work_root ({inst.name})", inst.work_root, MISS, hint)
        _dir_row(f"temp ({inst.name})", inst.temp, OPT, hint)
    except Exception as e:  # noqa: BLE001
        row("instance", MISS, f"không đọc được instance: {e}", "Kiểm instances/v6.json và v6.local.json (JSON hợp lệ)")
    # NMT (MT_ZH_VI / HachimiMT) đã bỏ khỏi V6 (2026-11-17) — không kiểm thư mục model MT nữa
    # FireRed: cùng hàm với engine + Cài đặt (core.machine.firered_status); bắt buộc khi Cài đặt chọn ASR FireRed
    try:
        import core.batch_config as _bc
        fr_used = str(_bc.load().get("asr_engine") or "") == "firered_asr"
    except Exception:  # noqa: BLE001
        fr_used = False
    fs = m.firered_status()
    row("ASR FireRed", OK if fs["ok"] else (MISS if fr_used else OPT),
        f"{fs['root']} · model {fs['models']}" if fs["ok"] else fs["why"],
        "" if fs["ok"] else "scripts\\install_firered_asr.bat — hoặc Cài đặt → Giọng đọc → Nhận dạng tiếng Trung chọn «Nano + căn thời gian»")
    vp = m.setting("VIENEU_PY", "")
    if vp:
        _dir_row("VIENEU_PY", Path(vp), MISS, "python install.py --gpu (tạo vieneu_env) hoặc sửa VIENEU_PY")
        _tts_gpu_row(Path(vp))
    else:
        row("VIENEU_PY", OPT, "chưa đặt — dùng ../vieneu_env", "python install.py --gpu")
    hf = m.setting("HF_HOME", "")
    if hf:
        _dir_row("HF_HOME", Path(hf), OPT, "Thư mục cache HuggingFace — tự tạo khi tải model")
    _dir_row("LIBRARY_DIR", m.library_dir(), OPT, "Chỉ cần với thư viện Hongguo/nguồn — sửa LIBRARY_DIR")
    _dir_row("YT_UPLOADER_DIR", m.yt_uploader_dir(), OPT,
             "Chỉ cần khi upload YouTube: chép yt_uploader + client_secret.json, sửa YT_UPLOADER_DIR",
             want_file="client_secret.json")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Kiểm tra môi trường máy cho Pineline")
    ap.add_argument("--offline", action="store_true", help="không gọi mạng/cổng dịch vụ")
    ap.add_argument("--no-torch", action="store_true", help="bỏ kiểm torch+CUDA")
    ap.add_argument("--show", action="store_true", help="in giá trị hiệu lực các key máy")
    a = ap.parse_args(argv)

    print(f"Pineline doctor — {ROOT}")
    check_python()
    check_programs()
    check_torch(a.no_torch)
    check_python_pkgs()
    check_config_files()
    cfg, m = _load_machine()
    if m is not None:
        check_llm(m, a.offline)
        check_aurora(m, a.offline)
        check_cloud(m, a.offline)
        check_hongguo(m, a.offline)
        check_dirs(m)
        check_omnivoice(m)

    w1 = max(len(r[0]) for r in ROWS) + 2
    w2 = max(len(r[1]) for r in ROWS) + 2
    print()
    for item, st, detail, fix in ROWS:
        print(f"{item:<{w1}}{st:<{w2}}{detail}")
        if fix and st not in (OK, SKIP):
            print(f"{'':<{w1}}{'':<{w2}}→ {fix}")
    n_miss = sum(1 for r in ROWS if r[1] == MISS)
    n_warn = sum(1 for r in ROWS if r[1] == WARN)
    print(f"\nTổng: {len(ROWS)} mục — THIẾU {n_miss}, CẢNH BÁO {n_warn}.")
    if a.show and m is not None:
        print("\nGiá trị hiệu lực (key máy):")
        for k, v in m.summary().items():
            print(f"  {k} = {v}")
    if a.offline:
        print("(--offline: chưa gọi thử LLM/Aurora/Hongguo — chạy lại không có --offline trên máy thật.)")
    return 1 if n_miss else 0


if __name__ == "__main__":
    sys.exit(main())
