"""bughunt 2026-11-29 C1: FireRed lỗi giữa chừng → asr.json DỞ (salvage) không được coi là xong khi chạy lại."""
from __future__ import annotations

import json

import pytest

from engines.asr import firered_asr as fr


def _job(tmp_path, stage):
    wd = tmp_path / "j"
    wd.mkdir()
    (wd / "manifest.json").write_text(json.dumps({"stages": {"asr": stage}}), encoding="utf-8")
    (wd / "asr.json").write_text(json.dumps([{"i": 0, "start": 0, "end": 2, "text": "你好"}]), encoding="utf-8")
    return wd


@pytest.fixture
def fake_models(tmp_path, monkeypatch):
    models = tmp_path / "models"
    for k in ("FireRedASR2-AED", "FireRedVAD", "FireRedLID", "FireRedPunc"):
        (models / k).mkdir(parents=True)
    monkeypatch.setattr(fr, "_roots", lambda: (tmp_path, models))
    monkeypatch.setattr(fr, "_ensure_firered_importable", lambda root: None)

    def reached(*a, **k):
        raise RuntimeError(f"ĐÃ CHẠY ASR force_demucs={k.get('force_demucs')}")
    monkeypatch.setattr(fr, "resolve_asr_source", reached)


def test_salvaged_partial_reruns_without_redoing_demucs(tmp_path, fake_models):
    wd = _job(tmp_path, {"status": "pending", "done_sec": 2400.0, "total_sec": 7200.0,
                         "cur_text": "đã lưu 900 câu (~2400s) — bấm Tiếp tục", "last_error": "CUDA OOM"})
    with pytest.raises(RuntimeError, match="ĐÃ CHẠY ASR force_demucs=False"):
        fr.run_asr_firered(wd)                               # trước: đánh done với 1/3 phim


def test_finished_asr_file_still_skipped(tmp_path, fake_models):
    wd = _job(tmp_path, {"status": "running", "n_segments": 1})          # start_job đánh running; asr đã xong
    st = fr.run_asr_firered(wd)
    assert st["status"] == "done"


def test_is_salvaged_partial():
    assert fr.is_salvaged_partial({"status": "pending", "done_sec": 10, "total_sec": 100})
    assert not fr.is_salvaged_partial({"status": "done", "done_sec": 10, "total_sec": 100})
    assert not fr.is_salvaged_partial({"status": "pending", "done_sec": 99, "total_sec": 100})
    assert not fr.is_salvaged_partial({})
