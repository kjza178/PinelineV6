"""TTS: worker chết (OOM…) để lại nhiều wav thiếu → báo lỗi, không cắm im lặng rồi đánh done."""
import json

import pytest

import engines.clone_tts as T


class _M:
    def __init__(self):
        self.done = self.failed = None
        self.data = {"stages": {}}

    def mark_done(self, stage, **kw):
        self.done = kw
        return kw

    def mark_failed(self, stage, err):
        self.failed = str(err)


def _segs(n):
    return [{"i": i, "vi": f"Câu thoại số {i} có lời", "start": i, "end": i + 1.0} for i in range(n)]


def _real(s, out_dir, engine):
    return {"i": s["i"], "audio": str(out_dir / f"seg_{s['i']:04d}.wav"), "dur": 1.0, "engine": engine}


def test_many_missing_fails_and_keeps_good(tmp_path):
    segs = _segs(40)
    done = {s["i"]: _real(s, tmp_path, "vieneu") for s in segs[:20]}   # 20 câu sau không có wav
    m = _M()
    tts = tmp_path / "tts.json"
    with pytest.raises(RuntimeError, match="thiếu tiếng 20/40"):
        T._finalize(m, segs, done, tts, tmp_path, "vieneu", "v", 1.0)
    assert m.done is None and m.failed
    kept = json.loads(tts.read_text(encoding="utf-8"))
    assert len(kept) == 20 and not any(e.get("silence") for e in kept)


def test_few_missing_still_done(tmp_path):
    segs = _segs(100)
    done = {s["i"]: _real(s, tmp_path, "vieneu") for s in segs[:98]}
    m = _M()
    T._finalize(m, segs, done, tmp_path / "tts.json", tmp_path, "vieneu", "v", 1.0)
    assert m.failed is None and m.done["n_silence"] == 2
