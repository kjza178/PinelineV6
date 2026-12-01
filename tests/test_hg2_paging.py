"""Hongguo 2 — 2026-11-15: Browse không còn mất phim giữa các trang; Ranking không còn cứng top 100."""
from __future__ import annotations

import agents.hongguo_rpc as rpc


def _cards(a, b):
    return [{"id": str(i), "title": f"P{i}"} for i in range(a, b)]


def test_feed_returns_every_gathered_card_so_next_page_loses_nothing(monkeypatch):
    # engine trả 20 thẻ / lần, tổng 100 thẻ
    def call(method, params, timeout=None):
        off = int(params.get("offset") or 0)
        return {"cards": _cards(off, min(off + 20, 100)), "nextOffset": off + 20, "hasMore": off + 20 < 100,
                "sessionId": "s1"}
    monkeypatch.setattr(rpc, "call", call)
    monkeypatch.setattr(rpc, "_card_to_result", lambda c: {"series_id": c["id"]})
    got, off, sess = [], 0, ""
    for _ in range(10):
        d = rpc.feed(offset=off, session_id=sess, limit=24)
        got += [r["series_id"] for r in d["results"]]
        off, sess = d["nextOffset"], d["sessionId"]
        if not d["hasMore"]:
            break
    assert got == [str(i) for i in range(100)]          # trước: mỗi trang cắt 24/40 → mất 16 phim / trang


def test_rank_pages_beyond_100(monkeypatch):
    total = 230
    state = {"n": 0}

    def call(method, params, timeout=None):
        if method == "rank.page":
            state["n"] = 10
            return {"cards": _cards(0, 10), "hasMore": True, "chart": params.get("chart"), "charts": []}
        a = state["n"]
        state["n"] = min(a + 10, total)
        return {"cards": _cards(a, state["n"]), "hasMore": state["n"] < total}
    monkeypatch.setattr(rpc, "call", call)
    monkeypatch.setattr(rpc, "_card_to_result", lambda c: {"series_id": c["id"]})
    rpc._RANK_CACHE.clear()
    d1 = rpc.rank(chart="hot", limit=100)
    assert len(d1["results"]) == 100 and d1["hasMore"] and d1["nextOffset"] == 100
    d2 = rpc.rank(chart="hot", offset=100, limit=100)
    d3 = rpc.rank(chart="hot", offset=200, limit=100)
    ids = [r["series_id"] for d in (d1, d2, d3) for r in d["results"]]
    assert ids == [str(i) for i in range(total)] and not d3["hasMore"]



def test_engine3_feed_page_npe_falls_back_to_discover_channel(monkeypatch):
    """Port V2 2026-12-01: Engine 3.x — feed.page NPE → discover.channel (cursor) + feed.panel (facets)."""
    seen = []

    def call(method, params, timeout=None):
        seen.append((method, dict(params)))
        if method == "feed.page":
            raise rpc.HgRpcError("Could not load catalog feed: Object reference not set to an instance of an object")
        if method == "discover.channel":
            cur = params.get("cursor") or ""
            if not cur:
                return {"cards": _cards(0, 12), "nextCursor": "c1", "hasMore": True}
            return {"cards": _cards(12, 24), "nextCursor": "c2", "hasMore": True}
        if method == "feed.panel":
            return {"rows": [{"type": "genre", "items": []}] * 8}
        raise AssertionError(method)
    monkeypatch.setattr(rpc, "call", call)
    monkeypatch.setattr(rpc, "_card_to_result", lambda c: {"series_id": c["id"]})
    d = rpc.feed(offset=0, panel=True, select={"genre": "comic_series"}, limit=24)
    assert d["source"] == "discover.channel" and d["channel"] == "motion"
    assert len(d["results"]) == 24 and len(d["rows"]) == 8 and d["sessionId"] == "c2"
    assert [p.get("cursor") for m, p in seen if m == "discover.channel"] == [None, "c1"]


# ── Port V2 94d099b (2026-12-01): Browse kênh live mặc định, More like this, cache ảnh bền ──
def test_discover_default_channel_live_and_related(monkeypatch):
    seen = []

    def call(method, params, timeout=None):
        seen.append((method, dict(params)))
        if method == "feed.page":
            raise rpc.HgRpcError("Could not load catalog feed: Object reference not set")
        if method == "discover.channel":
            return {"cards": _cards(0, 20), "nextCursor": "", "hasMore": False}
        if method == "series.related":
            return {"cards": _cards(100, 105)}
        return {}
    monkeypatch.setattr(rpc, "call", call)
    monkeypatch.setattr(rpc, "_card_to_result", lambda c: {"series_id": c["id"]})
    d = rpc.feed(offset=0, limit=24)
    assert d["channel"] == "live" and len(d["results"]) == 20            # trước: recommend (~3–6 thẻ / lần)
    r = rpc.series_related("s1", limit=3)
    assert [x["series_id"] for x in r["results"]] == ["100", "101", "102"]
    assert ("series.related", {"id": "s1", "limit": 3}) in seen


def test_img_cache_key_drops_signature_and_persists(tmp_path, monkeypatch):
    import agents.hongguo_bridge as hg
    a = "https://p3-novel.byteimg.com/x/abc.heic?x-expires=1&x-signature=AAA&lk3s=9"
    b = "https://p3-novel.byteimg.com/x/abc.heic?x-expires=2&x-signature=BBB&lk3s=9"
    assert hg._img_cache_key(a) == hg._img_cache_key(b)                  # cùng bìa, chữ ký khác → cùng khoá
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    key = hg._img_cache_key(a)
    hg._img_disk_put(key, b"img", "image/jpeg")
    assert hg._img_disk_get(key) == (b"img", "image/jpeg")
    hg._img_cache_bucket().pop(key, None)
    assert hg.fetch_img_proxy(b) == (b"img", "image/jpeg")               # lấy từ đĩa, không gọi mạng / engine


def test_related_route(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import agents.hongguo_bridge as hg
    import server  # noqa: F401 — routes_hg import vòng với server: phải nạp server trước
    from http_routes import routes_hg
    monkeypatch.setattr(hg, "series_related", lambda sid, base=None, limit=24: {"series_id": sid, "results": [], "n": 0})
    app = FastAPI()
    app.include_router(routes_hg.router)
    r = TestClient(app).get("/api/hg/series/s9/related?limit=5")
    assert r.status_code == 200 and r.json()["series_id"] == "s9"
