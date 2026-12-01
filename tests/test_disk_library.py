"""«Phim trên ổ» (services/disk_library.py): quét THẲNG LIBRARY_DIR — không cần Hongguo trả lời."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from services import disk_library as dl


@pytest.fixture
def lib(tmp_path, monkeypatch):
    root = tmp_path / "Lib"
    (root / "BoA").mkdir(parents=True)
    for n in ("S01E001.mp4", "S01E002.mp4", "BoA (merged).mp4"):
        (root / "BoA" / n).write_bytes(b"x" * 10)
    (root / "BoB").mkdir()
    for n in ("第001集.mp4", "第002集.mp4", "第003集.mp4"):
        (root / "BoB" / n).write_bytes(b"x")
    (root / "BoB" / ".series.json").write_text(json.dumps({"title": "仙界篇 第二季", "series_id": "123"}), encoding="utf-8")
    (root / "BoC").mkdir()
    (root / "BoC" / "001.mp4").write_bytes(b"x")
    (root / "Rong").mkdir()
    (root / "le.mp4").write_bytes(b"x")
    work = tmp_path / "work"
    (work / "job1").mkdir(parents=True)
    (work / "job1" / "manifest.json").write_text(json.dumps({"request": {"orig_path": str(root / "le.mp4")}}), encoding="utf-8")
    monkeypatch.setenv("PINELINE_WORK_ROOT", str(work))
    monkeypatch.setattr(dl, "root", lambda: root)
    monkeypatch.setattr(dl, "_hg_library", lambda: ({}, None, "không có Hongguo 2 (test)"))
    dl._HG_CACHE["at"] = 0.0
    return root


def test_scan_states_from_disk_only(lib):
    r = dl.scan()
    assert r["ok"] and r["root"] == str(lib)
    by = {it["name"]: it for it in r["items"]}
    assert set(by) == {"BoA", "BoB", "BoC", "le.mp4"}                       # thư mục rỗng bị bỏ
    assert by["BoA"]["state"] == "ready" and by["BoA"]["path"].endswith("BoA (merged).mp4")
    assert by["BoB"]["state"] == "need_merge" and by["BoB"]["episodes"] == 3 and by["BoB"]["title"] == "仙界篇 第二季"
    assert by["BoC"]["state"] == "ready" and by["BoC"]["path"].endswith("001.mp4")
    assert by["le.mp4"]["state"] == "done"                                  # đã có job từ file này
    assert r["counts"] == {"ready": 2, "need_merge": 1, "done": 1}


def test_scan_missing_root(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "root", lambda: tmp_path / "khong_co")
    r = dl.scan()
    assert r["ok"] is False and "Cài đặt → Thư mục" in r["error"]


def test_add_jobs_only_ready_and_groups_via_feeder(lib, monkeypatch):
    import agents.agent_feeder as feeder
    seen = {}
    monkeypatch.setattr(feeder, "add_jobs", lambda base, chosen: seen.update(base=base, chosen=chosen) or
                        {"job_ids": ["j1"], "errors": []})
    r = dl.add_jobs(["BoA", "BoB", "le.mp4"], base="http://127.0.0.1:1")
    assert r["ok"] and r["job_ids"] == ["j1"]
    assert [c["name"] for c in seen["chosen"]] == ["BoA"] and seen["chosen"][0]["path"].endswith("(merged).mp4")
    assert any("chưa gộp tập" in e for e in r["errors"]) and any("đã làm" in e for e in r["errors"])


def test_merge_runs_in_background_and_reports_error(lib, monkeypatch):
    import agents.hongguo_bridge as hg
    events = []
    monkeypatch.setattr(dl, "_publish", lambda k, d: events.append(d))
    monkeypatch.setattr(hg, "episode_resolutions", lambda f: {"mixed": False})
    monkeypatch.setattr(hg, "merge_series_copy", lambda f, on_pct=None: {"ok": False, "error": "concat hỏng"})
    monkeypatch.setattr(dl, "check_episodes", lambda f: {"ok": True, "n": 2, "bad": [], "short": [], "missing": []})
    assert dl.merge(["BoB", "../ngoai"])["queued"] == ["BoB"]               # tên ra ngoài thư viện bị chặn
    for _ in range(100):
        if any(e.get("state") == "error" for e in events):
            break
        time.sleep(0.02)
    assert any(e.get("state") == "error" and e["error"] == "concat hỏng" for e in events)
    assert {it["name"]: it for it in dl.scan()["items"]}["BoB"]["merge_error"] == "concat hỏng"


def test_desktop_has_disk_view():
    ui = Path(__file__).resolve().parents[1] / "desktop" / "ui"
    html, js = (ui / "index.html").read_text(encoding="utf-8"), (ui / "app.js").read_text(encoding="utf-8")
    assert 'data-view="disk"' in html and 'id="view-disk"' in html and "Phim đã làm" in html and "Phim chờ làm" in html
    assert "/api/v6/disk-library/add" in js and "/api/v6/disk-library/merge" in js and "disk_library.merge" in js


def test_hongguo2_library_is_main_source(lib, tmp_path, monkeypatch):
    """Có Hongguo 2: dùng thư mục lưu + tên / series_id của nó; ổ vẫn quyết trạng thái."""
    (lib / "BoA" / "poster.jpg").write_bytes(b"j" * 64)
    monkeypatch.setattr(dl, "_hg_library", lambda: ({"BoA": {"name": "BoA", "title": "天赋 第八季", "series_id": "77"}}, lib, ""))
    dl._HG_CACHE["at"] = 0.0
    r = dl.scan(fresh=True)
    a = {it["name"]: it for it in r["items"]}["BoA"]
    assert r["source"] == "hongguo2" and a["title"] == "天赋 第八季" and a["series_id"] == "77" and a["in_hongguo"]
    assert a["has_poster"] and dl.poster("BoA") == lib / "BoA" / "poster.jpg" and dl.poster("../x") is None
    assert dl.lib_dir() == lib


def test_title_vi_from_cache_only(lib, monkeypatch):
    import engines.title_mt as tmt
    monkeypatch.setattr(tmt, "_load_cache", lambda: {"by_id": {}, "by_zh": {"仙界篇 第二季": {"zh": "仙界篇 第二季", "vi": "Tiên Giới Thiên 2"}}})
    by = {it["name"]: it for it in dl.scan()["items"]}
    assert by["BoB"]["title_vi"] == "Tiên Giới Thiên 2" and by["BoA"]["title_vi"] == ""


def test_delete_removes_folder_but_blocks_unfinished_job(lib, tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "_refresh_hongguo", lambda: None)
    work = Path(dl.os.environ["PINELINE_WORK_ROOT"])
    (work / "job2").mkdir()
    (work / "job2" / "manifest.json").write_text(
        json.dumps({"request": {"orig_path": str(lib / "BoC" / "001.mp4")}, "stages": {}}), encoding="utf-8")
    r = dl.delete(["BoA", "BoC", "../ngoai", "khong_co"])
    assert r["deleted"] == ["BoA"] and not (lib / "BoA").exists() and r["freed_bytes"] == 30
    assert (lib / "BoC").exists() and any("job2" in e for e in r["errors"])      # job chưa xong đang đọc file
    assert len(r["errors"]) == 3


def test_cleanup_only_after_merge(lib, monkeypatch):
    import agents.hongguo_bridge as hg
    monkeypatch.setattr(hg, "cleanup_fragments", lambda p: {"ok": True, "removed": 2} if p.name == "BoA" else
                        {"ok": False, "error": "chưa có file merged"})
    r = dl.cleanup(["BoA", "BoB"])
    assert r["cleaned"] == {"BoA": 2} and "chưa có file merged" in r["errors"][0]
    assert {it["name"]: it for it in dl.scan()["items"]}["BoA"]["fragments"] == 2


def test_scan_includes_copyright_test_result_and_sse(lib, monkeypatch):
    import core.film_db as film_db
    from events.bus import bus
    seen = []
    monkeypatch.setattr(bus, "publish", lambda kind, data: seen.append((kind, data)))
    film_db.upsert_library_block(name="BoA", status="blocked", reason="Content ID: nhạc", test_yt_url="https://youtu.be/x")
    by = {it["name"]: it for it in dl.scan()["items"]}
    assert by["BoA"]["block"]["status"] == "blocked" and by["BoA"]["block"]["yt_url"] == "https://youtu.be/x"
    assert by["BoB"]["block"]["status"] == "unknown"
    assert ("library.block", {"name": "BoA", "status": "blocked", "reason": "Content ID: nhạc",
                              "test_yt_url": "https://youtu.be/x", "recheck_at": ""}) in seen
    film_db.delete_library_block("BoA")


def test_lib_check_root_follows_library_at_call_time(lib, monkeypatch):
    import tools.lib_check as lc
    monkeypatch.delenv("LIB_ROOT", raising=False)
    assert lc.lib_root() == lib                    # theo thư viện đang dùng, không phải giá trị lúc import
    monkeypatch.setenv("LIB_ROOT", "/khac")
    assert lc.lib_root() == Path("/khac")


def test_desktop_has_copyright_test():
    ui = Path(__file__).resolve().parents[1] / "desktop" / "ui"
    html, js = (ui / "index.html").read_text(encoding="utf-8"), (ui / "app.js").read_text(encoding="utf-8")
    assert 'id="dlg-test"' in html and 'id="disk-test-sel"' in html and 'id="disk-block"' in html
    for needle in ("/test-channel/test-one", "/test-channel/recheck-one", "/test-channel/status", "/test-channel/batch-start",
                   "/library/set-block-status", '"library.block"'):
        assert needle in js, needle


def _wait_err(events):
    for _ in range(150):
        if any(e.get("state") == "error" for e in events):
            return
        time.sleep(0.02)


def test_check_episodes_flags_bad_short_and_missing(tmp_path, monkeypatch):
    import agents.hongguo_bridge as hg
    for n in (1, 2, 4, 5):
        (tmp_path / f"ep{n:02d}.mp4").write_bytes(b"x")
    monkeypatch.setattr(hg, "_list_episode_frags", lambda f: sorted(Path(f).glob("*.mp4")))
    monkeypatch.setattr(hg, "_probe_wh", lambda f: None if f.name == "ep05.mp4" else (1080, 1920))
    monkeypatch.setattr(hg, "_ep_num_from_name", lambda n: int(n[2:4]))
    monkeypatch.setattr(dl, "_probe_dur", lambda f: 2.0 if f.name == "ep02.mp4" else 90.0)
    c = dl.check_episodes(tmp_path)
    assert c["ok"] is False and c["bad"] == ["ep05.mp4"] and c["short"] == ["ep02.mp4"] and c["missing"] == [3]
    assert dl._check_msg(c).startswith("KHÔNG gộp")


def test_merge_refuses_broken_series_unless_forced(lib, monkeypatch):
    import agents.hongguo_bridge as hg
    events, merged = [], []
    monkeypatch.setattr(dl, "_publish", lambda k, d: events.append(d))
    monkeypatch.setattr(hg, "episode_resolutions", lambda f: {"mixed": False})
    monkeypatch.setattr(hg, "merge_series_copy", lambda f, on_pct=None: merged.append(f) or {"ok": False, "error": "x"})
    monkeypatch.setattr(dl, "check_episodes", lambda f: {"ok": False, "n": 3, "bad": [], "short": [], "missing": [2]})
    dl.merge(["BoB"])
    _wait_err(events)
    assert not merged
    err = {it["name"]: it for it in dl.scan()["items"]}["BoB"]["merge_error"]
    assert "KHÔNG gộp" in err and "thiếu tập 2" in err
    events.clear()
    dl.merge(["BoB"], force=True)
    _wait_err(events)
    assert merged     # bỏ qua kiểm → vẫn gộp


def test_f3_episode_downloaded_after_merge_needs_remerge(lib):
    """F3: tải thêm tập SAU khi gộp → «cần gộp lại» (trước: có file gộp là «sẵn sàng»)."""
    import os
    import time
    m = lib / "BoA" / "BoA (merged).mp4"
    old = time.time() - 3600
    os.utime(m, (old, old))
    new_ep = lib / "BoA" / "S01E003.mp4"
    new_ep.write_bytes(b"x")
    by = {it["name"]: it for it in dl.scan()["items"]}
    assert by["BoA"]["state"] == "need_merge" and by["BoA"]["stale_new"] >= 1


def test_f4_film_outside_root_actions_find_folder(lib, tmp_path, monkeypatch):
    """F4: phim Hongguo 2 lưu NGOÀI thư mục gốc — Dọn / Xoá / Poster tìm thấy thư mục."""
    other = tmp_path / "Khac" / "BoX"
    other.mkdir(parents=True)
    (other / "poster.jpg").write_bytes(b"p" * 100)
    (other / "a.mp4").write_bytes(b"x")
    monkeypatch.setattr(dl, "_hg_library", lambda: ({"BoX": {"folder": str(other)}}, None, ""))
    dl._HG_CACHE["at"] = 0.0
    assert dl.folder_of("BoX") == other
    assert dl.poster("BoX") == other / "poster.jpg"
    r = dl.delete(["BoX"])
    assert r["deleted"] == ["BoX"] and not other.exists()


def test_f7_done_recognized_through_junction(lib, tmp_path, monkeypatch):
    """F7: job ghi orig_path qua đường junction/symlink, thư viện quét theo đường thật → vẫn nhận «đã làm»."""
    import json
    import os
    link = tmp_path / "LibLink"
    try:
        os.symlink(lib, link, target_is_directory=True)
    except OSError:
        pytest.skip("không tạo được symlink")
    work = tmp_path / "work"
    (work / "job2").mkdir(parents=True)
    (work / "job2" / "manifest.json").write_text(
        json.dumps({"request": {"orig_path": str(link / "BoC" / "001.mp4")}}), encoding="utf-8")
    by = {it["name"]: it for it in dl.scan()["items"]}
    assert by["BoC"]["state"] == "done"


def test_done_by_explains_why(lib):
    """2026-12-01: phim «đã làm» ghi rõ do job nào (thư mục work / films.db) — 41/41 «đã làm» mà không biết vì sao."""
    by = {it["name"]: it for it in dl.scan()["items"]}
    assert by["le.mp4"]["state"] == "done" and by["le.mp4"]["done_by"] == "job job1 (thư mục work)"
    assert by["BoA"].get("done_by", "") == ""
