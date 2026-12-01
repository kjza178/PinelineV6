"""Route mỏng cho các nút trang Phim / Studio mà trước đây chỉ sidecar (:8802) phục vụ — logic ở services/ui_tools.py.

2026-11-15: V6 phục vụ các trang này từ server và tắt sidecar → trước đây bấm là 404.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

router = APIRouter()


@router.get("/meta/baike")
@router.get("/api/meta/baike")
def meta_baike(q: str = "", title: str = ""):
    from services import ui_tools
    try:
        return ui_tools.baike(q or title)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        print(f"[ui_compat] baike lỗi: {e}", flush=True)
        raise HTTPException(502, f"Tra Baike lỗi: {e}") from e


@router.post("/meta/ai-image")
@router.post("/api/meta/ai-image")
def meta_ai_image(body: dict):
    from services import ui_tools
    try:
        return ui_tools.ai_image(body if isinstance(body, dict) else {})
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        print(f"[ui_compat] ai-image lỗi: {e}", flush=True)
        raise HTTPException(502, str(e)) from e


@router.get("/config")
def batch_config_get():
    from services import ui_tools
    return ui_tools.batch_config_get()


@router.post("/config")
async def batch_config_set(request: Request):
    from services import ui_tools
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    try:
        out = ui_tools.batch_config_set(body if isinstance(body, dict) else {})
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if out.get("changed"):
        from events.bus import bus
        bus.publish("config.changed", {"changed": sorted(out["changed"])})
    return out


@router.post("/test-channel/batch-stop")
def test_channel_batch_stop():
    from services import ui_tools
    return ui_tools.test_channel_batch_stop()


@router.post("/api/v6/open-external")
def open_external(body: dict):
    """App desktop (WebView2) không mở được cửa sổ mới → nhờ server mở trình duyệt ngoài (chỉ Google / YouTube / localhost)."""
    from services import ui_tools
    try:
        return ui_tools.open_external((body or {}).get("url") or "")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


# ── Tài khoản kênh test YouTube trên máy mới (services/test_channel_setup) ──
@router.get("/api/v6/test-channel/candidates")
def tc_candidates():
    from services import test_channel_setup as tcs
    return {"items": tcs.candidates()}


@router.post("/api/v6/test-channel/projects")
def tc_add_project(body: dict):
    """{name, client_json} (nội dung file OAuth client) hoặc {path} (file client_secret*.json trong yt_uploader)."""
    from services import test_channel_setup as tcs
    b = body or {}
    try:
        rec = tcs.add_from_candidate(str(b["path"]), str(b.get("name") or "")) if b.get("path") else \
            tcs.add_project(str(b.get("name") or ""), b.get("client_json") or "")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True, "project": rec}


@router.post("/api/v6/test-channel/finish")
def tc_finish_pasted(req: Request, body: dict):
    """{url, project_id?} — dán địa chỉ trang lỗi sau khi đăng nhập Google khi trình duyệt chặn 127.0.0.1 (2026-12-01)."""
    from services import test_channel_setup as tcs
    b = body or {}
    host = req.headers.get("host") or "127.0.0.1"
    try:
        return {"ok": True, **tcs.finish_from_pasted(str(b.get("url") or ""), f"http://{host}/test-channel/callback",
                                                     str(b.get("project_id") or ""))}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001 — Google từ chối mã (hết hạn / đã dùng / sai client)
        print(f"[test-channel] hoàn tất bằng địa chỉ dán lỗi: {type(e).__name__}: {e}", flush=True)
        raise HTTPException(400, f"Google từ chối mã đăng nhập ({e}) — mã chỉ dùng 1 lần, hết hạn sau vài phút: "
                                 "bấm «Đăng nhập» lại rồi dán địa chỉ mới") from e


@router.post("/api/v6/test-channel/channels")
def tc_add_channel(body: dict):
    """{from_id, name?} — thêm kênh test mới dùng chung OAuth client của tài khoản from_id (2026-12-01)."""
    from services import test_channel_setup as tcs
    b = body or {}
    try:
        return {"ok": True, "project": tcs.add_channel(str(b.get("from_id") or ""), str(b.get("name") or ""))}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/api/v6/test-channel/projects/remove")
def tc_remove_project(body: dict):
    from services import test_channel_setup as tcs
    return {"ok": tcs.remove_project(str((body or {}).get("id") or ""))}


# ── Giọng clone: danh sách + trạng thái file mẫu (services/voices) ──
@router.get("/api/v6/voices")
def v6_voices():
    from services import voices
    return voices.list_voices()


@router.post("/api/v6/voices/remove")
def v6_voice_remove(body: dict):
    from services import voices
    name = str((body or {}).get("name") or "")
    if not name:
        raise HTTPException(400, "thiếu name")
    return {"ok": voices.remove(name)}


@router.post("/api/v6/voices/register")
def v6_voice_register(body: dict):
    """File giọng đã chép vào voices/… nhưng chưa có tên trong danh sách → thêm (services/voices.register)."""
    from services import voices
    b = body or {}
    try:
        return {"ok": True, **voices.register(str(b.get("file") or ""), str(b.get("name") or ""), str(b.get("text") or ""))}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
