"""C3 (2026-11-29): Fun-ASR-Nano không được nuốt lỗi từng đoạn — quá ngưỡng / hết VRAM → ASR lỗi, không «xong» thiếu câu."""
import numpy as np
import pytest
import soundfile as sf

from engines.asr import fun_asr_nano as fn


def _wav(tmp_path, sec=60):
    p = tmp_path / "audio.wav"
    sf.write(str(p), np.zeros(16000 * sec, dtype="float32"), 16000)
    return p


class _ASR:
    def __init__(self, fail_at=(), exc=RuntimeError("boom")):
        self.calls = 0
        self.fail_at = set(fail_at)
        self.exc = exc

    def generate(self, **kw):
        self.calls += 1
        idx = self.calls
        if idx in self.fail_at:
            raise self.exc
        return [{"text": f"第{idx}句"}]


def _ranges(n):
    return [(i * 5.0 + 0.5, i * 5.0 + 3.5) for i in range(n)]


def test_one_bad_slice_over_threshold_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("ASR_MAX_FAILED_SEC", "0")
    wav = _wav(tmp_path)
    monkeypatch.setattr(fn, "_vad_ranges_chunked", lambda *a, **k: _ranges(10))
    # lỗi cả 2 lần thử của đoạn 3 → 1/10 thoại mất > 2% → lỗi
    asr = _ASR(fail_at={3, 4})
    with pytest.raises(RuntimeError, match="đoạn lỗi"):
        fn._vad_slice_asr(asr, None, wav)


def test_retry_recovers(tmp_path, monkeypatch):
    wav = _wav(tmp_path)
    monkeypatch.setattr(fn, "_vad_ranges_chunked", lambda *a, **k: _ranges(10))
    asr = _ASR(fail_at={3})  # lần 1 lỗi, thử lại được
    out = fn._vad_slice_asr(asr, None, wav)
    assert len(out) == 10


def test_under_threshold_logs_and_continues(tmp_path, monkeypatch, capsys):
    wav = _wav(tmp_path)
    monkeypatch.setenv("ASR_MAX_FAILED_RATIO", "0.5")
    monkeypatch.setattr(fn, "_vad_ranges_chunked", lambda *a, **k: _ranges(10))
    asr = _ASR(fail_at={3, 4})
    out = fn._vad_slice_asr(asr, None, wav)
    assert len(out) == 9
    assert "CẢNH BÁO: 1 đoạn lỗi" in capsys.readouterr().out


def test_oom_is_fatal(tmp_path, monkeypatch):
    wav = _wav(tmp_path)
    monkeypatch.setenv("ASR_MAX_FAILED_RATIO", "0.9")
    monkeypatch.setattr(fn, "_vad_ranges_chunked", lambda *a, **k: _ranges(10))
    asr = _ASR(fail_at={1, 2}, exc=RuntimeError("CUDA out of memory. Tried to allocate"))
    with pytest.raises(RuntimeError, match="hết VRAM"):
        fn._vad_slice_asr(asr, None, wav)


def test_vad_chunk_fail_raises(tmp_path):
    wav = _wav(tmp_path, sec=600)

    class _VAD:
        n = 0

        def generate(self, **kw):
            _VAD.n += 1
            if _VAD.n >= 3:
                raise RuntimeError("vad died")
            return [{"value": [[100, 900]]}]

    with pytest.raises(RuntimeError, match="VAD lỗi"):
        fn._vad_ranges_chunked(_VAD(), wav, 600.0, chunk_s=200.0)


def test_short_film_one_bad_slice_tolerated(tmp_path, monkeypatch):
    """Review R6: tập ngắn — 1 đoạn 3 s lỗi (< sàn ASR_MAX_FAILED_SEC=10 s) không làm hỏng cả ASR."""
    monkeypatch.delenv("ASR_MAX_FAILED_SEC", raising=False)
    wav = _wav(tmp_path)
    monkeypatch.setattr(fn, "_vad_ranges_chunked", lambda *a, **k: _ranges(10))
    out = fn._vad_slice_asr(_ASR(fail_at={3, 4}), None, wav)
    assert len(out) == 9
