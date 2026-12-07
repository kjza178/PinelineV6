"""D8 (2026-11-29): 3 route gộp phim của films_ui có ở server (trước chỉ sidecar)."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

import agents.films_merge_api as fma
from http_routes import routes_films


def _client():
    app = FastAPI()
    app.include_router(routes_films.router)
    return TestClient(app)


def test_merge_routes_reach_server(monkeypatch):
    monkeypatch.setattr(fma, "list_mergeable", lambda: (200, {"ok": True, "items": [1]}))
    monkeypatch.setattr(fma, "merge_many", lambda b: (200, {"ok": True, "merged": len(b.get("job_ids") or [])}))
    seen = {}

    def comb(base, **kw):
        seen.update(kw)
        return {"ok": True, "job_id": "new"}
    monkeypatch.setattr(routes_films.agent_feeder, "combine_rendered_jobs", comb)
    c = _client()
    assert c.get("/films/mergeable").json() == {"ok": True, "items": [1]}      # không rơi vào /films/{job_id}
    assert c.post("/films/merge-parts", json={"job_ids": ["a", "b"]}).json()["merged"] == 2
    r = c.post("/films/combine", json={"job_ids": ["a", "b"], "explicit_order": True})
    assert r.status_code == 200 and seen["preserve_order"] is True and seen["job_ids"] == ["a", "b"]


def test_d13_delete_skips_uploading(monkeypatch):
    import agents.auto_publisher as ap
    monkeypatch.setattr(ap, "is_job_uploading", lambda j: j == "up")
    got = {}
    monkeypatch.setattr(routes_films.film_db, "delete_films",
                        lambda ids, delete_work=False: got.setdefault("ids", ids) and {"ok": True})
    monkeypatch.setattr(routes_films.agent_feeder, "_post", lambda *a, **k: None)
    c = _client()
    assert c.post("/films/delete", json={"job_ids": ["up"]}).status_code == 409
    r = c.post("/films/delete", json={"job_ids": ["up", "ok1"], "delete_work": True}).json()
    assert got["ids"] == ["ok1"] and r["skipped_uploading"] == ["up"]


def test_library_test_routes_call_real_functions(monkeypatch):
    """2026-12-01: 5 route «Test bản quyền» của films_ui trước gọi hàm không có trong lib_check → luôn 500;
    /library/cut-sample truyền độ dài vào chỗ «giây bắt đầu»."""
    import tools.lib_check as lc
    calls = {}

    def rec(name):
        def f(*a, **k):
            calls[name] = (a, k)
            return {"ok": True}
        return f
    for fn in ("clear_samples", "cut_sample", "add_to_yt_queue", "test_library_by_url", "scan_all_lib_from_yt_queue"):
        monkeypatch.setattr(lc, fn, rec(fn))
    c = _client()
    assert c.post("/library/clear-samples", json={"older_than_hours": 0}).status_code == 200
    assert calls["clear_samples"][1] == {"older_than_hours": 0.0}
    assert c.post("/library/cut-sample", json={"name": "BoA", "title_vi": "Bộ A", "start_sec": 60, "dur_sec": 90}).status_code == 200
    assert calls["cut_sample"] == (("BoA",), {"start_sec": 60, "dur_sec": 90, "title_vi": "Bộ A"})
    assert c.post("/library/enqueue-test", json={"name": "BoA", "title_vi": "Bộ A", "privacy": "unlisted"}).status_code == 200
    assert calls["add_to_yt_queue"][0] == ("BoA",) and calls["add_to_yt_queue"][1]["privacy"] == "unlisted"
    assert c.post("/library/test-url", json={"name": "BoA", "url": "https://youtu.be/abc"}).status_code == 200
    assert calls["test_library_by_url"] == (("BoA", "https://youtu.be/abc"), {})
    assert c.post("/library/scan-queue", json={"check_live": False}).status_code == 200
    assert calls["scan_all_lib_from_yt_queue"] == ((), {"check_live": False})
    # thiếu tham số → 400 rõ ràng; kết quả ok=false → 400 (như sidecar cũ)
    assert c.post("/library/test-url", json={"name": "BoA"}).status_code == 400
    monkeypatch.setattr(lc, "cut_sample", lambda *a, **k: {"ok": False, "error": "không thấy video"})
    assert c.post("/library/cut-sample", json={"name": "BoA"}).status_code == 400
