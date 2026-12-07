"""2026-12-01: kênh test chọn trên UI dính uploadLimitExceeded → đăng sang kênh test kế tiếp, các lượt sau bỏ qua kênh đó
(trước: project_id = độc quyền, 1 lần thử, mỗi lần còn xoá cờ hết lượt → thử lại kênh 1 mãi). data/test_channel TẠM."""
from __future__ import annotations

import json

import pytest

import tools.test_channel as tc


@pytest.fixture
def pool(tmp_path, monkeypatch):
    d = tmp_path / "test_channel"
    (d / "tokens").mkdir(parents=True)
    for k, v in {"DATA_DIR": d, "PROJECTS_FILE": d / "projects.json", "TOKENS_DIR": d / "tokens",
                 "EXHAUSTED_FILE": d / "exhausted.json", "HEALTH_FILE": d / "projects_health.json",
                 "CHANNEL_LIMIT_FILE": d / "channel_limit.json"}.items():
        monkeypatch.setattr(tc, k, v)

    def setup(channels: dict[str, str]):          # pid → channel_id
        projs = [{"id": pid, "name": pid, "client_id": "1-x.apps.googleusercontent.com", "client_secret": "s"}
                 for pid in channels]
        (d / "projects.json").write_text(json.dumps(projs), encoding="utf-8")
        (d / "projects_health.json").write_text(json.dumps(
            {pid: {"api_enabled": True, "channel_id": cid, "channel_title": f"Kênh {cid}"} for pid, cid in channels.items()}),
            encoding="utf-8")
        for pid in channels:
            (d / "tokens" / f"{pid}.json").write_text("{}", encoding="utf-8")

    calls: list[str] = []
    limited: set[str] = set()

    class _Req:
        def __init__(self, pid):
            self.pid = pid

        def next_chunk(self):
            calls.append(self.pid)
            if self.pid in limited:
                raise RuntimeError('<HttpError 400 "The user has exceeded the number of videos they may upload." '
                                   'reason uploadLimitExceeded>')
            return None, {"id": f"vid_{self.pid}"}

    class _YT:
        def __init__(self, pid):
            self.pid = pid

        def videos(self):
            return self

        def insert(self, **_):
            return _Req(self.pid)

    def fake_service(project_id=None, force=False):
        return _YT(project_id), project_id

    monkeypatch.setattr(tc, "get_available_service", fake_service)
    monkeypatch.setattr(tc, "MediaFileUpload", lambda *a, **k: object())
    sample = tmp_path / "s.mp4"
    sample.write_bytes(b"x")
    return setup, calls, limited, str(sample)


def test_preferred_limited_fails_over_and_is_skipped_next_time(pool):
    setup, calls, limited, sample = pool
    setup({"proj_1": "UC_A", "proj_2": "UC_B"})
    limited.add("proj_1")
    r = tc.upload_test_sample("Phim", sample, title_vi="Phim", project_id="proj_1")
    assert r["ok"] and r["project_id"] == "proj_2" and calls == ["proj_1", "proj_2"]
    assert tc.get_exhausted_meta()["proj_1"]["reason"] == "upload_limit"
    calls.clear()
    r = tc.upload_test_sample("Phim 2", sample, title_vi="Phim 2", project_id="proj_1")   # vẫn chọn kênh 1
    assert r["ok"] and r["project_id"] == "proj_2" and calls == ["proj_2"]                  # không thử lại kênh 1


def test_same_channel_other_project_also_skipped(pool):
    setup, calls, limited, sample = pool
    setup({"proj_1": "UC_A", "proj_2": "UC_A", "proj_3": "UC_B"})
    limited.update({"proj_1", "proj_2"})
    r = tc.upload_test_sample("Phim", sample, title_vi="Phim", project_id="proj_1")
    assert r["ok"] and r["project_id"] == "proj_3" and calls == ["proj_1", "proj_3"]      # proj_2 cùng kênh UC_A: bỏ


def test_all_limited_reports_channel_limit(pool):
    setup, calls, limited, sample = pool
    setup({"proj_1": "UC_A", "proj_2": "UC_B"})
    limited.update({"proj_1", "proj_2"})
    r = tc.upload_test_sample("Phim", sample, title_vi="Phim", project_id="proj_2")
    assert not r["ok"] and r["channel_limit_reached"] and calls == ["proj_2", "proj_1"]
    calls.clear()
    r = tc.upload_test_sample("Phim", sample, title_vi="Phim", project_id="proj_2")
    assert not r["ok"] and r["channel_limit_reached"] and calls == []                       # hôm nay không thử nữa


def test_forbidden_channel_skipped_to_next(pool, monkeypatch):
    setup, calls, limited, sample = pool
    setup({"proj_1": "UC_A", "proj_2": "UC_B", "proj_3": "UC_C"})
    limited.add("proj_1")
    orig = tc.get_available_service

    def svc(project_id=None, force=False):
        yt, pid = orig(project_id=project_id, force=force)
        if pid == "proj_2":
            class _R:
                def next_chunk(self):
                    calls.append("proj_2")
                    raise RuntimeError('<HttpError 403 when requesting None returned "Access forbidden. The request may '
                                       'not be properly authorized.". Details: "[{\'reason\': \'forbidden\'}]">')
            yt.insert = lambda **_: _R()
        return yt, pid

    monkeypatch.setattr(tc, "get_available_service", svc)
    r = tc.upload_test_sample("Phim", sample, title_vi="Phim", project_id="proj_1")
    assert r["ok"] and r["project_id"] == "proj_3" and calls == ["proj_1", "proj_2", "proj_3"]
