"""2026-12-02: «Mở thư mục» job đã xong → chọn output.mp4 trong thư mục job, không phải video nguồn ở thư mục thư viện."""
import json

import server


def _job(tmp_path, monkeypatch, src_outside=True):
    monkeypatch.setattr(server, "WORK_ROOT", tmp_path / "work")
    wd = tmp_path / "work" / "job1"
    wd.mkdir(parents=True)
    lib = tmp_path / "Hongguo"
    lib.mkdir()
    src = (lib / "phim.mp4") if src_outside else (wd / "source.mp4")
    src.write_bytes(b"x")
    (wd / "manifest.json").write_text(json.dumps({"job_id": "job1", "stages": {"download": {
        "status": "done", "video_path": str(src)}}}), encoding="utf-8")
    opened = []
    monkeypatch.setattr(server, "_reveal_path", lambda p: opened.append(p))
    return wd, src, opened


def test_done_job_reveals_output(tmp_path, monkeypatch):
    wd, _, opened = _job(tmp_path, monkeypatch)
    (wd / "output.mp4").write_bytes(b"x")
    assert server.reveal_job("job1")["ok"]
    assert opened == [(wd / "output.mp4").resolve()]


def test_unfinished_job_with_library_source_opens_job_dir(tmp_path, monkeypatch):
    wd, _, opened = _job(tmp_path, monkeypatch)
    server.reveal_job("job1")
    assert opened == [wd.resolve()]                       # không mở thư mục thư viện


def test_unfinished_job_with_local_source_selects_it(tmp_path, monkeypatch):
    wd, src, opened = _job(tmp_path, monkeypatch, src_outside=False)
    server.reveal_job("job1")
    assert opened == [src.resolve()]
