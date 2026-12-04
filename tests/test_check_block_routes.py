"""bughunt 2026-11-29 D7: nút «Kiểm» / «Kiểm bản quyền tất cả» — hàm route gọi phải tồn tại và chạy."""
from __future__ import annotations

import engines.check_block as cb


def test_check_jobs_and_all(monkeypatch):
    seen = []

    def fake(jid):
        seen.append(jid)
        if jid == "bad":
            raise RuntimeError("mạng")
        return {"ok": True, "job_id": jid, "status": "clean", "reason": ""}
    monkeypatch.setattr(cb, "check_film_by_job", fake)
    r = cb.check_jobs(["a", "bad", ""])
    assert [x["status"] for x in r] == ["clean", "error"] and r[1]["reason"] == "mạng"

    import core.film_db as fdb

    class _Con:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, args):
            assert "yt_url" in sql
            return type("R", (), {"fetchall": lambda s: [("x1",), ("x2",)]})()
    monkeypatch.setattr(fdb, "connect", lambda: _Con())
    assert [x["job_id"] for x in cb.check_all()] == ["x1", "x2"]


def test_route_functions_exist():
    import http_routes.routes_films as rf
    src = open(rf.__file__, encoding="utf-8").read()
    for name in ("check_jobs", "check_all"):
        assert f"check_block.{name}(" in src and hasattr(cb, name)
