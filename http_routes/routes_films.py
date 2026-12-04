"""FastAPI Router cho Thư viện Phim & Database (đồng bộ trực tiếp trong Pineline V4).

Thay vì phải chạy sidecar :8802 riêng mới dùng được films_ui.html,
router này gắn trực tiếp vào server.py (port 8804).
"""
from __future__ import annotations

import html as _html
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse

ROOT = Path(__file__).resolve().parent.parent  # project root (file lives in http_routes/)
sys.path.insert(0, str(ROOT))

import core.film_db as film_db
import agents.agent_feeder as agent_feeder

router = APIRouter()


def _host_fallback() -> str:
    """V6 F4: thiếu header Host → host:cổng của instance (không cứng 8804)."""
    from core.instance import server_port
    return f"127.0.0.1:{server_port()}"


def _get_base_url(req: Request) -> str:
    return str(req.base_url).rstrip("/")


@router.get("/films/ui", response_class=HTMLResponse)
@router.get("/library/ui", response_class=HTMLResponse)
def films_ui():
    # 2026-11-27: bản duy trì là films_ui.html ở gốc (như routes_ui /films/ui) — trước /library/ui ưu tiên bản cũ
    # static/ui/ (còn hộp Cài đặt V4, tài khoản V2)
    for p in (ROOT / "films_ui.html", ROOT / "static" / "ui" / "films_ui.html"):
        if p.exists():
            from core.instance import localize_html  # review2: :8801/:8802 cứng → instance
            return HTMLResponse(localize_html(p.read_text(encoding="utf-8"), server=""))
    return HTMLResponse("<h2>Không tìm thấy films_ui.html</h2>", status_code=404)


@router.get("/films")
def list_films(
    q: str = Query("", description="Tìm theo tên/mã"),
    status: str = Query("", description="Lọc theo trạng thái"),
    limit: int = Query(5000, description="Giới hạn số lượng"),
    order: str = Query("recent", description="Thứ tự sắp xếp"),
    work_exists: Optional[str] = Query(None),
    block_status: str = Query(""),
):
    try:
        film_db.sync_uploads()
    except Exception as e:  # noqa: BLE001
        print(f"[films] sync_uploads lỗi (vẫn trả danh sách): {e}", flush=True)

    rows = film_db.query(
        q=q,
        status=status,
        limit=limit,
        order=order,
        work_exists=work_exists,
        block_status=block_status,
    )
    return {
        "ok": True,   # trang Phim cũ (films_ui.html) đòi d.ok — thiếu → «Lỗi: Không đọc được dữ liệu» (fix 2026-11-15)
        "total": len(rows),
        "stats": film_db.stats(),
        "films": rows,
    }


@router.get("/films.csv")
def export_films_csv(
    q: str = Query(""),
    status: str = Query(""),
    limit: int = Query(5000),
    order: str = Query("recent"),
    work_exists: Optional[str] = Query(None),
    block_status: str = Query(""),
):
    rows = film_db.query(
        q=q,
        status=status,
        limit=limit,
        order=order,
        work_exists=work_exists,
        block_status=block_status,
    )
    csv_str = "\ufeff" + film_db.to_csv(rows)
    return Response(
        content=csv_str,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=films.csv"},
    )


# D8 (2026-11-29): 3 route gộp phim của films_ui (/films/mergeable, /films/merge-parts, /films/combine) trước CHỈ có ở
# sidecar (agents/agent_tele_cmd) → films_ui phục vụ từ server: nút gộp không chạy. Mỏng: gọi thẳng
# agents.films_merge_api / agent_feeder.combine_rendered_jobs như sidecar. Phải đứng TRƯỚC /films/{job_id}.
def _fma_reply(hit):
    code, body = hit
    return body if code == 200 else JSONResponse(body, status_code=code)


@router.get("/films/mergeable")
def films_mergeable():
    import agents.films_merge_api as fma
    return _fma_reply(fma.list_mergeable())


@router.post("/films/merge-parts")
def films_merge_parts(payload: Dict[str, Any] = Body(default={})):
    import agents.films_merge_api as fma
    return _fma_reply(fma.merge_many(payload or {}))


@router.post("/films/combine")
def films_combine(payload: Dict[str, Any] = Body(...), req: Request = None):
    b = payload or {}
    base = _get_base_url(req) if req else f"http://{_host_fallback()}"
    try:
        r = agent_feeder.combine_rendered_jobs(
            base,
            job_ids=b.get("job_ids") or [],
            custom_title_vi=b.get("title_vi"),
            auto_publish=bool(b.get("auto_publish", False)),
            preserve_order=bool(b.get("preserve_order") or b.get("explicit_order") or False),
            allow_oversized=bool(b.get("allow_oversized") or b.get("allow_huge") or b.get("confirm_huge")),
        )
    except Exception as e:  # noqa: BLE001
        print(f"[films] combine lỗi: {e}", flush=True)
        r = {"ok": False, "error": str(e)}
    return r if r.get("ok") else JSONResponse(r, status_code=400)


@router.get("/films/{job_id}")
def get_film(job_id: str):
    d = film_db.get(job_id)
    if not d:
        return JSONResponse({"error": "not found"}, status_code=404)
    return d


@router.post("/films/sync")
def sync_films():
    try:
        r = film_db.sync()
        return {"ok": True, "result": r, "stats": film_db.stats()}
    except Exception as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=500)


@router.post("/films/delete")
def delete_films(payload: Dict[str, Any] = Body(...), req: Request = None):
    job_ids = payload.get("job_ids")
    if not job_ids and payload.get("job_id"):
        job_ids = [payload.get("job_id")]
    delete_work = bool(payload.get("delete_work", False))
    # D13 (2026-11-29): phim ĐANG ĐĂNG YouTube → không xoá (luồng đăng ghi lại manifest → thư mục job bị tạo lại rỗng)
    busy: list[str] = []
    try:
        import agents.auto_publisher as _ap
        busy = [j for j in (job_ids or []) if _ap.is_job_uploading(str(j))]
    except Exception as e:  # noqa: BLE001
        print(f"[films] kiểm job đang đăng lỗi: {e}", flush=True)
    if delete_work:
        # review B5 (2026-11-29): xoá phim KÈM thư mục work → cùng chặn như DELETE /api/jobs (đang chạy / giữ ghế / vừa
        # Dừng / ghép Full nền / part bận). Trước: rmtree job đang render → engine ghi lại thành job ma.
        srv = sys.modules.get("server")
        why_fn = getattr(srv, "_delete_block_reason", None) if srv else None
        if why_fn is not None:
            for j in list(job_ids or []):
                if j in busy:
                    continue
                try:
                    why = why_fn(str(j))
                except Exception as e:  # noqa: BLE001
                    why = f"không kiểm được trạng thái job: {e}"
                if why:
                    print(f"[films] không xoá {j}: {why}", flush=True)
                    busy.append(j)
    if busy:
        job_ids = [j for j in job_ids if j not in busy]
        if not job_ids:
            return JSONResponse({"ok": False, "error": "phim đang đăng YouTube / job đang chạy — Dừng (hoặc «Bỏ qua video "
                                                       "đang đăng») rồi đợi xong mới xoá", "skipped_uploading": busy},
                                status_code=409)
    if job_ids and req:
        base = _get_base_url(req)
        try:
            agent_feeder._post(base, "/api/queue/jobs/remove", {"job_ids": job_ids}, timeout=10)
        except Exception:
            pass
    r = film_db.delete_films(job_ids or [], delete_work=delete_work)
    if busy and isinstance(r, dict):
        r = {**r, "skipped_uploading": busy}
    return r


@router.post("/films/purge-missing")
def purge_missing(payload: Dict[str, Any] = Body(...)):
    only_pf = bool(payload.get("only_pending_failed", False))
    r = film_db.purge_missing(only_pending_failed=only_pf)
    return r


@router.post("/films/check-block")
def check_block_films(payload: Dict[str, Any] = Body(...)):
    try:
        import engines.check_block as check_block
        job_ids = payload.get("job_ids")
        if not job_ids and payload.get("job_id"):
            job_ids = [payload.get("job_id")]
        res = check_block.check_jobs(job_ids or [])
        return {"ok": True, "results": res}
    except Exception as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=500)


@router.post("/films/check-block-all")
def check_block_all():
    try:
        import engines.check_block as check_block
        res = check_block.check_all()
        return {"ok": True, "results": res}
    except Exception as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=500)


# ==========================================
# THƯ VIỆN HONGGUO / LIBRARY VIEWER
# ==========================================

@router.get("/library")
def get_library(req: Request):
    base = _get_base_url(req)
    try:
        return agent_feeder.library_view(base)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@router.get("/library/accounts")
def library_accounts():
    try:
        import tools.lib_check as lib_check
        return {"ok": True, "accounts": lib_check.list_yt_accounts()}
    except Exception as e:
        return {"ok": False, "error": str(e), "accounts": []}


@router.post("/library/action")
def library_action(payload: Dict[str, Any] = Body(...), req: Request = None):
    """Ủy thác feeder (skip/priority/add/merge/…) — không gọi film_db.mark_library_* (API không tồn tại)."""
    action = str(payload.get("action") or "").strip()
    name = str(payload.get("name") or "").strip()
    names = list(payload.get("names") or ([] if not name else [name]))
    cores = list(payload.get("cores") or ([] if not name else [name]))
    if req:
        base = _get_base_url(req)
    else:
        from core.instance import server_base as _server_base  # V6 F4: không cứng 8805
        base = _server_base()

    if action == "enqueue":
        # alias UI cũ → add job từ thư viện
        action = "add"
    if not action:
        return JSONResponse({"ok": False, "error": "Missing action"}, status_code=400)
    try:
        return agent_feeder.library_action(base, action, names=names, cores=cores)
    except Exception as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=500)


@router.post("/library/set-block-status")
def library_set_block_status(payload: Dict[str, Any] = Body(...)):
    name = str(payload.get("name") or "").strip()
    status = str(payload.get("status") or "unknown").strip()
    reason = str(payload.get("reason") or "").strip()
    rec = film_db.upsert_library_block(name=name, status=status, reason=reason)
    return {"ok": True, "record": rec}


# 2026-12-01: 5 route «Test bản quyền» của trang Phim cũ (films_ui.html) gọi hàm KHÔNG có trong tools/lib_check
# (clear_all_samples / enqueue_test_upload / test_url_copyright / scan_queue_status) → luôn 500; /library/cut-sample
# truyền độ dài vào chỗ «giây bắt đầu». Nay gọi đúng hàm, đọc đúng trường films_ui gửi. Route mỏng — logic ở lib_check.
def _num(v, default: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _lib_reply(r):
    """Như sidecar cũ (agents/agent_tele_cmd): kết quả ok=false → 400 (UI hiện lỗi)."""
    if isinstance(r, dict) and r.get("ok") is False:
        return JSONResponse(r, status_code=400)
    return r


def _lib_err(what: str, e: Exception):
    print(f"[films] {what} lỗi: {type(e).__name__}: {e}", flush=True)
    return JSONResponse({"ok": False, "error": str(e)}, status_code=500)


@router.post("/library/clear-samples")
def library_clear_samples(payload: Dict[str, Any] = Body(default={})):
    try:
        import tools.lib_check as lib_check
        return lib_check.clear_samples(older_than_hours=_num((payload or {}).get("older_than_hours"), 0))
    except Exception as e:  # noqa: BLE001
        return _lib_err("dọn mẫu test", e)


@router.post("/library/cut-sample")
def library_cut_sample(payload: Dict[str, Any] = Body(...)):
    try:
        import tools.lib_check as lib_check
        b = payload or {}
        name = str(b.get("name") or "").strip()
        if not name:
            return JSONResponse({"ok": False, "error": "thiếu tên phim (name)"}, status_code=400)
        start = int(_num(b.get("start_sec"), 60))
        dur = int(_num(b.get("dur_sec") or b.get("duration"), 90))
        return _lib_reply(lib_check.cut_sample(name, start_sec=max(0, start), dur_sec=max(5, dur),
                                               title_vi=str(b.get("title_vi") or "").strip()))
    except Exception as e:  # noqa: BLE001
        return _lib_err("cắt mẫu test", e)


@router.post("/library/enqueue-test")
def library_enqueue_test(payload: Dict[str, Any] = Body(...)):
    try:
        import tools.lib_check as lib_check
        b = payload or {}
        name = str(b.get("name") or "").strip()
        if not name:
            return JSONResponse({"ok": False, "error": "thiếu tên phim (name)"}, status_code=400)
        return _lib_reply(lib_check.add_to_yt_queue(
            name, sample_path=str(b.get("sample_path") or "").strip(), privacy=str(b.get("privacy") or "unlisted"),
            account=str(b.get("account") or "default"), title_vi=str(b.get("title_vi") or "").strip()))
    except Exception as e:  # noqa: BLE001
        return _lib_err("xếp mẫu test vào hàng đăng", e)


@router.post("/library/test-url")
def library_test_url(payload: Dict[str, Any] = Body(...)):
    try:
        import tools.lib_check as lib_check
        b = payload or {}
        name = str(b.get("name") or "").strip()
        url = str(b.get("url") or b.get("video_id") or "").strip()
        if not name or not url:
            return JSONResponse({"ok": False, "error": "cần tên phim (name) và link / ID YouTube (url)"},
                                status_code=400)
        return _lib_reply(lib_check.test_library_by_url(name, url))
    except Exception as e:  # noqa: BLE001
        return _lib_err("kiểm link test", e)


@router.post("/library/scan-queue")
def library_scan_queue(payload: Dict[str, Any] = Body(default={})):
    try:
        import tools.lib_check as lib_check
        return _lib_reply(lib_check.scan_all_lib_from_yt_queue(check_live=bool((payload or {}).get("check_live", True))))
    except Exception as e:  # noqa: BLE001
        return _lib_err("quét hàng đăng test", e)


# ─── Kênh Phụ Test (Burner Channel) API ──────────────────────────────────────
import tools.test_channel as test_channel


@router.get("/test-channel/status")
def tc_status():
    return test_channel.get_status()


@router.get("/test-channel/reset-quota")
def tc_reset_quota(project_id: Optional[str] = Query(None)):
    return test_channel.reset_exhausted_projects(project_id)


@router.get("/test-channel/recheck-health")
def tc_recheck_health():
    test_channel.verify_all_projects_health(force=True)
    return test_channel.get_status()


@router.get("/test-channel/auth-url")
def tc_auth_url(req: Request, redirect_uri: Optional[str] = Query(None), project_id: Optional[str] = Query(None)):
    host = req.headers.get("host") or _host_fallback()
    r_uri = redirect_uri or f"http://{host}/test-channel/callback"
    try:
        auth_res = test_channel.get_auth_url(r_uri, project_id=project_id)
        return {**auth_res, "redirect_uri": r_uri}
    except Exception as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=500)


def _yt_account_callback(code: str, state: str, redirect_uri: str):
    from services import yt_accounts
    try:
        acc = yt_accounts.finish(code, state, redirect_uri)["account"]
    except Exception as e:  # noqa: BLE001
        print(f"[yt-accounts] đăng nhập kênh lỗi: {e}", flush=True)
        return HTMLResponse(f"<meta charset='utf-8'><h3>Không thêm được kênh: {_html.escape(str(e))}</h3>", status_code=500)
    try:
        from events.bus import bus
        bus.publish("yt.accounts.changed", {"id": acc["id"], "title": acc["title"]})
    except Exception as e_pub:  # noqa: BLE001
        print(f"[yt-accounts] publish lỗi: {e_pub}", flush=True)
    import html as _h
    return HTMLResponse(f"""<html><head><meta charset="utf-8"></head><body style="background:#0f172a;color:#f8fafc;
        font-family:sans-serif;padding:40px;text-align:center"><h2 style="color:#22c55e">Đã thêm kênh đăng phim</h2>
        <p><b>{_h.escape(acc['title'])}</b></p><p style="color:#94a3b8">Đóng trang này — Pineline tự cập nhật.</p>
        <script>setTimeout(function(){{ window.close(); }}, 3000);</script></body></html>""")


@router.get("/test-channel/callback")
def tc_callback(req: Request, code: str = Query(""), state: str = Query("")):
    host = req.headers.get("host") or _host_fallback()
    redirect_uri = f"http://{host}/test-channel/callback"
    if not code:
        return HTMLResponse("<h3>⚠️ Không tìm thấy authorization code từ Google.</h3>", status_code=400)
    if state.startswith("yt-"):          # 2026-11-21: đăng nhập kênh ĐĂNG phim (services/yt_accounts)
        return _yt_account_callback(code, state, redirect_uri)
    try:
        res = test_channel.finish_oauth(code, redirect_uri, project_id=state)
        ch_name = res.get("channel_title") or "Kênh Test"
        try:   # báo app (SSE) — hộp Test bản quyền tự nạp lại tài khoản, không polling (2026-11-16)
            from events.bus import bus
            bus.publish("test_channel.changed", {"project_id": state, "channel_title": ch_name})
        except Exception as e_pub:  # noqa: BLE001
            print(f"[test-channel] publish test_channel.changed lỗi: {e_pub}", flush=True)
        html = f"""
        <html><head><meta charset="utf-8"></head><body style="background:#0f172a;color:#f8fafc;font-family:sans-serif;padding:40px;text-align:center">
        <h2 style="color:#22c55e">🎉 Kết nối Kênh Phụ thành công!</h2>
        <p>Đã cấp quyền cho kênh: <b>{_html.escape(str(ch_name))}</b></p>
        <p style="color:#94a3b8">Có thể đóng trang này và quay lại Pineline — app tự cập nhật.</p>
        <script>setTimeout(function(){{ window.close(); }}, 3000);</script>
        </body></html>
        """
        return HTMLResponse(html)
    except Exception as e:
        return HTMLResponse(f"<h3>Lỗi xác thực OAuth: {_html.escape(str(e))}</h3>", status_code=500)


@router.post("/test-channel/finish-auth")
def tc_finish_auth(req: Request, payload: Dict[str, Any] = Body(...)):
    code = str(payload.get("code") or "").strip()
    host = req.headers.get("host") or _host_fallback()
    redirect_uri = str(payload.get("redirect_uri") or f"http://{host}/test-channel/callback")
    try:
        res = test_channel.finish_oauth(code, redirect_uri)
        return res
    except Exception as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=500)


@router.post("/test-channel/disconnect")
def tc_disconnect():
    ok = test_channel.disconnect()
    return {"ok": ok}


@router.post("/test-channel/test-one")
def tc_test_one(payload: Dict[str, Any] = Body(...)):
    name = str(payload.get("name") or "").strip()
    title_vi = str(payload.get("title_vi") or "").strip()
    auto_delete = bool(payload.get("auto_delete", False))
    project_id = str(payload.get("project_id") or "").strip() or None
    try:
        res = test_channel.run_full_test_for_season(
            name, auto_delete=auto_delete, title_vi=title_vi, project_id=project_id
        )
        return JSONResponse(res, status_code=200 if res.get("ok") else 400)
    except Exception as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=500)


@router.post("/test-channel/batch-start")
def tc_batch_start(payload: Dict[str, Any] = Body(...)):
    names = payload.get("names")
    title_vi_map = payload.get("title_vi_map")
    limit = int(payload.get("limit") or 500)
    auto_delete = bool(payload.get("auto_delete", False))
    res = test_channel.start_batch_test(names=names, limit=limit, auto_delete=auto_delete, title_vi_map=title_vi_map,
                                        project_id=str(payload.get("project_id") or "") or None)
    return JSONResponse(res, status_code=200 if res.get("ok") else 400)


@router.get("/test-channel/batch-progress")
def tc_batch_progress():
    return test_channel.get_batch_progress()


@router.post("/test-channel/recheck-one")
def tc_recheck_one(payload: Dict[str, Any] = Body(...)):
    name = str(payload.get("name") or "").strip()
    res = test_channel.recheck_single(name)
    return JSONResponse(res, status_code=200 if res.get("ok") else 400)


@router.post("/test-channel/recheck-pending")
def tc_recheck_pending(payload: Dict[str, Any] = Body(...)):
    force = bool(payload.get("force", False))
    res = test_channel.check_and_process_pending_rechecks(force=force)
    return {"ok": True, "count": len(res), "results": res}

