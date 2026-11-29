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
