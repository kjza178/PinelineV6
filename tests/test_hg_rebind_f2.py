"""F2 (2026-11-29): sidecar import hongguo_bridge trước apply_env → sau apply_env đổi sang hàng gộp của instance."""
import json


def test_rebind_after_apply_env(tmp_path, monkeypatch):
    import agents.hongguo_bridge as hg
    old = (hg._HG_WORK, hg._MERGE_STATE_PATH, hg._TITLE_CACHE_PATH, list(hg._merge_q))
    w = tmp_path / "inst_work"
    (w / "logs").mkdir(parents=True)
    (w / "logs" / "hg_merge_state.json").write_text(json.dumps({"queue": ["PhimInst"]}), encoding="utf-8")
    monkeypatch.setattr(hg, "_merge_cur", None)
    monkeypatch.setenv("WORK_DIR", str(w))
    try:
        hg._merge_q[:] = ["PhimV2"]                         # nạp nhầm lúc import (hàng gộp cây khác)
        assert hg.rebind_instance_paths()
        assert hg._MERGE_STATE_PATH == w / "logs" / "hg_merge_state.json"
        assert hg._merge_q == ["PhimInst"]
    finally:
        hg._HG_WORK, hg._MERGE_STATE_PATH, hg._TITLE_CACHE_PATH = old[:3]
        hg._merge_q[:] = old[3]


def test_default_is_this_tree_not_drive_root(monkeypatch):
    import agents.hongguo_bridge as hg
    from pathlib import Path
    monkeypatch.delenv("WORK_DIR", raising=False)
    monkeypatch.delenv("PINELINE_WORK_ROOT", raising=False)
    assert hg._hg_work_now() == Path(hg.__file__).resolve().parents[1] / "work"
