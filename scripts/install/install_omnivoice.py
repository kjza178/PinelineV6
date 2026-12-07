"""install_omnivoice.py — chuẩn bị OmniVoice cho lồng tiếng (Việt + ANH) — 2026-11-30.

Chạy: scripts\\install_omnivoice.bat  (hoặc python scripts/install/install_omnivoice.py [tuỳ chọn])

Các bước:
  1) Môi trường python của OmniVoice:
     - đã có OMNI_PY chạy được `import omnivoice` → DÙNG LẠI (không cài đè — máy đang lồng tiếng Việt ổn thì giữ nguyên);
     - chưa có / hỏng → tạo venv mới cạnh thư mục Pineline (../omnivoice_env, đổi bằng --env), cài torch (CUDA cu128
       cho RTX 50, --cuda cu126 nếu driver cũ, --cpu nếu không có GPU) + gói omnivoice.
     --upgrade: cập nhật gói omnivoice trong môi trường đang dùng.
  2) Tải sẵn model vào HF_HOME (khỏi tải lúc job đang chạy):
     - OMNI_MODEL    (mặc định splendor1811/omnivoice-vietnamese) — lồng tiếng Việt;
     - OMNI_MODEL_EN (mặc định k2-fsa/OmniVoice, đa ngôn ngữ 600+ thứ tiếng) — lồng tiếng ANH.
     --models vi,en (mặc định cả hai).
  3) Đọc thử 1 câu tiếng Anh bằng giọng clone đầu tiên (voices/f5_voices.json) qua ĐÚNG worker của Pineline
     (rvc_bridge/omnivoice_batch.py) → scratch/omnivoice_test_en.wav. --no-test để bỏ.
  4) Ghi OMNI_PY / OMNI_CWD / OMNI_DEVICE / OMNI_MODEL_EN vào pineline.config.json (core.config.save_config).
Kiểm lại: python scripts/check_env.py (mục «OmniVoice …»).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
ROOT = _HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(_HERE))

from install import create_venv, detect_gpu, pip_install, run, say, torch_index, venv_python, GREEN, RED, YEL  # noqa: E402

DEF_VI = "splendor1811/omnivoice-vietnamese"
DEF_EN = "k2-fsa/OmniVoice"
TEST_EN = "Hello. This is a test of the English dubbing voice. Everything is working."


def _cfg(key: str, default: str = "") -> str:
    from core.config import get
    return str(get(key, default) or default).strip()


def _probe(py: Path) -> tuple[bool, str]:
    """python này import được omnivoice + torch? → (ok, «torch x · cuda True/False»)."""
    if not py or not Path(py).exists():
        return False, "không có file python"
    try:
        r = subprocess.run([str(py), "-c", "import torch, omnivoice; print(torch.__version__, torch.cuda.is_available())"],
                           capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)[:160]
    if r.returncode != 0:
        return False, (r.stderr or r.stdout).strip().splitlines()[-1][:200] if (r.stderr or r.stdout) else "lỗi import"
    return True, r.stdout.strip()


def _hf_env() -> dict:
    e = dict(os.environ)
    hf = _cfg("HF_HOME") or str(ROOT / ".cache" / "hf")
    e["HF_HOME"] = hf
    e.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    return e


def _download(py: Path, model_id: str) -> bool:
    say(f"  tải model {model_id} → HF_HOME={_hf_env()['HF_HOME']} (lần đầu có thể vài GB)…")
    code = ("from huggingface_hub import snapshot_download as s; import sys; p = s(sys.argv[1]); print('OK', p)")
    r = run([py, "-c", code, model_id], env=_hf_env())
    if r.returncode != 0:
        say(f"  [LỖI] tải {model_id} thất bại — kiểm mạng / tên model (đặt OMNI_MODEL / OMNI_MODEL_EN).", RED)
        return False
    return True


def _first_voice() -> tuple[Path, str] | None:
    """Giọng clone đầu tiên dùng được (cùng registry với lồng tiếng: engines.clone_tts)."""
    try:
        from engines import clone_tts
        for name in clone_tts.list_clone_voices():
            vr = clone_tts.voice_ref_text(name)
            if vr:
                say(f"  giọng thử: {name}")
                return vr
    except Exception as e:  # noqa: BLE001
        say(f"  đọc danh sách giọng lỗi: {e}", YEL)
    return None


def _test_en(py: Path, cwd: Path, device: str, model_en: str) -> bool:
    v = _first_voice()
    if not v:
        say("  (bỏ đọc thử: chưa có giọng clone trong voices/ — thêm giọng ở Cài đặt → Giọng đọc rồi chạy lại)", YEL)
        return True
    out_dir = ROOT / "scratch" / "omnivoice_test"
    out_dir.mkdir(parents=True, exist_ok=True)
    job = out_dir / "_job.json"
    job.write_text(json.dumps({"out_dir": str(out_dir), "ref": str(v[0]), "text": v[1], "device": device,
                               "model": model_en, "language": "English", "num_step": 32, "guidance_scale": 2.0,
                               "lines": [[0, TEST_EN]]}, ensure_ascii=False), encoding="utf-8")
    worker = ROOT / "rvc_bridge" / "omnivoice_batch.py"
    r = run([py, worker, job], cwd=str(cwd), env=_hf_env())
    wav = out_dir / "seg_0000.wav"
    if r.returncode != 0 or not wav.is_file():
        say("  [LỖI] đọc thử tiếng Anh thất bại — xem log phía trên.", RED)
        return False
    dst = ROOT / "scratch" / "omnivoice_test_en.wav"
    wav.replace(dst)
    say(f"  OK — nghe thử: {dst}", GREEN)
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Chuẩn bị OmniVoice (lồng tiếng Việt + Anh) cho Pineline")
    ap.add_argument("--env", default="", help="thư mục venv OmniVoice (mặc định: OMNI_PY đang dùng, không có → ../omnivoice_env)")
    ap.add_argument("--cuda", default="cu128", help="build CUDA cho torch khi tạo venv mới (RTX 50: cu128; driver cũ: cu126)")
    ap.add_argument("--cpu", action="store_true", help="không dùng GPU")
    ap.add_argument("--upgrade", action="store_true", help="cập nhật gói omnivoice trong môi trường đang dùng")
    ap.add_argument("--models", default="vi,en", help="model tải sẵn: vi,en | en | vi")
    ap.add_argument("--no-test", action="store_true", help="không đọc thử câu tiếng Anh")
    a = ap.parse_args(argv)

    gpu = (not a.cpu) and detect_gpu()
    device = "cuda" if gpu else "cpu"
    say(f"[1/4] Môi trường OmniVoice (GPU={'có' if gpu else 'không'})", GREEN)
    cur = Path(_cfg("OMNI_PY")) if _cfg("OMNI_PY") else None
    env_dir = Path(a.env).resolve() if a.env else None
    py: Path | None = None
    if env_dir is None and cur is not None:
        ok, info = _probe(cur)
        say(f"  OMNI_PY hiện tại: {cur} → {'chạy được (' + info + ')' if ok else 'KHÔNG chạy được: ' + info}",
            GREEN if ok else YEL)
        if ok:
            py = cur
    new_env = py is None
    if new_env:
        env_dir = env_dir or (ROOT.parent / "omnivoice_env")
        py = create_venv(env_dir)
        ok, _ = _probe(py)
        if not ok:
            pip_install(py, "torch", "torchaudio", index_url=torch_index(gpu, a.cuda))
            pip_install(py, "omnivoice", "soundfile", "huggingface_hub")
    elif a.upgrade:
        pip_install(py, "-U", "omnivoice")
    ok, info = _probe(py)
    if not ok:
        say(f"[LỖI] python {py} vẫn không import được omnivoice: {info}", RED)
        return 1
    say(f"  {py} · torch {info}", GREEN)
    if gpu and info.endswith("False"):
        say("  [CẢNH BÁO] torch không thấy CUDA → lồng tiếng chạy CPU (rất chậm). Thử --cuda cu128 / cu126 với venv mới.",
            YEL)

    say("[2/4] Tải sẵn model", GREEN)
    want = {x.strip() for x in a.models.split(",") if x.strip()}
    model_vi = _cfg("OMNI_MODEL", DEF_VI)
    model_en = _cfg("OMNI_MODEL_EN", DEF_EN)
    ok_dl = True
    if "vi" in want:
        ok_dl &= _download(py, model_vi)
    if "en" in want:
        ok_dl &= _download(py, model_en)

    cwd = Path(_cfg("OMNI_CWD")) if (not new_env and _cfg("OMNI_CWD")) else py.parent.parent
    if not a.no_test and "en" in want and ok_dl:
        say("[3/4] Đọc thử tiếng Anh", GREEN)
        _test_en(py, cwd, device, model_en)
    else:
        say("[3/4] Bỏ đọc thử", YEL)

    say("[4/4] Ghi pineline.config.json", GREEN)
    from core.config import save_config
    upd = {"OMNI_MODEL_EN": model_en, "OMNI_DEVICE": device}
    if new_env:
        upd.update({"OMNI_PY": str(py), "OMNI_CWD": str(cwd)})
    save_config(upd)
    for k, v in upd.items():
        say(f"  {k} = {v}")
    say("Xong. Kiểm: python scripts/check_env.py · job tiếng Anh: Thêm job → «Dịch sang: English».", GREEN)
    return 0 if ok_dl else 1


if __name__ == "__main__":
    sys.exit(main())
