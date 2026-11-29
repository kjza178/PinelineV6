"""F1 (2026-11-29): đường gộp cũ /api/hg/merge (feeder, Trợ lý AI) kiểm tập trước gộp — thiếu tập thì KHÔNG gộp, KHÔNG
dọn tập lẻ vào thùng rác."""


def test_old_merge_worker_refuses_missing_episode(tmp_path, monkeypatch):
    import agents.hongguo_bridge as hg
    from services import disk_library
    folder = tmp_path / "PhimA"
    folder.mkdir()
    eps = [folder / f"S01E{i:03d}.mp4" for i in (1, 3)]      # thiếu tập 2
    for e in eps:
        e.write_bytes(b"x" * 64)
    monkeypatch.setattr(hg, "_output_dir", lambda base="": tmp_path)
    monkeypatch.setattr(hg, "_list_episode_frags", lambda f: eps)
    monkeypatch.setattr(hg, "_probe_wh", lambda p: (1920, 1080))
    monkeypatch.setattr(disk_library, "_probe_dur", lambda p: 60.0)
    monkeypatch.setattr(hg, "_save_merge_state", lambda: None)
    monkeypatch.setattr(hg, "inspect_series_folder", lambda f: {"merged": False})
    called = []
    monkeypatch.setattr(hg, "merge_series_copy", lambda *a, **k: called.append("merge") or {"ok": True})
    monkeypatch.setattr(hg, "cleanup_fragments", lambda *a, **k: called.append("cleanup") or {"ok": True})
    monkeypatch.setattr(hg, "_merge_stop", False)
    hg._merge_q[:] = ["PhimA"]
    hg._merge_worker("")
    assert called == []
    last = [h for h in hg._merge_hist if h["name"] == "PhimA"][-1]
    assert last["status"] == "error" and "thiếu tập 2" in last["detail"]
