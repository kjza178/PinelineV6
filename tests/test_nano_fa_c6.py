"""C6 (2026-11-29): nano_fa chỉ dùng lại kết quả Nano khi lượt trước xong trọn và cùng audio."""
import json
import os

from engines.asr import fun_asr_nano
from engines.asr.nano_fa_asr import _nano_reusable


def _mk(tmp_path, status="done", sig="same"):
    wav = tmp_path / "audio.wav"
    wav.write_bytes(b"\0" * 1000)
    (tmp_path / "asr.fun_nano.json").write_text("[]", encoding="utf-8")
    s = fun_asr_nano.audio_sig(wav) if sig == "same" else [1, 2]
    (tmp_path / "asr.fun_nano.progress.json").write_text(json.dumps({"status": status, "audio_sig": s}),
                                                         encoding="utf-8")
    return wav


def test_reuse_only_when_done_and_same_audio(tmp_path):
    wav = _mk(tmp_path)
    assert _nano_reusable(tmp_path, wav)
    wav.write_bytes(b"\1" * 2000)                     # tách lại audio / đổi nguồn
    assert not _nano_reusable(tmp_path, wav)


def test_partial_failed_run_not_reused(tmp_path):
    wav = _mk(tmp_path, status="failed")
    assert not _nano_reusable(tmp_path, wav)
