"""Nhánh dự phòng: soát bản dịch bằng Antigravity (agy) qua bridge HTTP (tools/agy_bridge/server.py) — MẶC ĐỊNH TẮT.

2026-12-07. Bật khi có khoá AGY_BRIDGE_URL (env hoặc pineline.config.json), vd http://127.0.0.1:8787.
  AGY_BRIDGE_MODE     replace (thay lượt review cloud) | post (soát thêm SAU review cloud)   (replace)
  AGY_BRIDGE_API_KEY  khoá X-API-Key nếu bridge bật BRIDGE_API_KEY
  AGY_BRIDGE_TIMEOUT  giây tối đa chờ 1 job; trống = tự tính theo số câu (≥ 15 phút)
  AGY_BRIDGE_PROMPT   yêu cầu bổ sung gửi kèm

Gửi 2 file SRT (ZH + VI nháp, đánh số 1..N theo các câu cần soát). Bridge chỉ trả CÁC CÂU CẦN SỬA {i, vi, why};
ở đây thay đúng câu đó (ghi trace «agy_bridge»), câu khác giữ nguyên; mọi câu đã gửi được tính là đã soát (rv=1).
Bridge tắt / lỗi / quá giờ → trả None để pipeline chạy lượt review gốc (không hỏng job). Bấm Dừng → huỷ job ở bridge.
Bridge bản cũ (chưa có /changes) → lấy SRT đầy đủ ở /result và tự so ra câu khác.
"""
from __future__ import annotations

import re
import time
from typing import Callable

from core import config

STEP = "agy_bridge"


def _key(name: str, default: str = "") -> str:
    return str(config.get(name, default) or default).strip()


def enabled() -> bool:
    return bool(_key("AGY_BRIDGE_URL"))


def mode() -> str:
    m = _key("AGY_BRIDGE_MODE", "replace").lower()
    return m if m in ("replace", "post") else "replace"


def _ts(sec) -> str:
    ms = max(0, int(round(float(sec or 0.0) * 1000)))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(rows: list[dict], key: str) -> str:
    """Đánh số 1..N theo thứ tự `rows` (KHÔNG theo row["i"]) — câu sửa trả về «i» = vị trí này."""
    out = []
    for n, r in enumerate(rows, 1):
        txt = re.sub(r"\n\s*\n", "\n", str(r.get(key) or "").strip()) or "…"     # dòng trống giữa câu sẽ vỡ SRT
        out.append(f"{n}\n{_ts(r.get('start', r.get('s')))} --> {_ts(r.get('end', r.get('e')))}\n{txt}")
    return "\n\n".join(out) + "\n"


def _parse_srt_texts(text: str) -> list[str]:
    content = text.replace("\r\n", "\n").strip()
    if not content:
        return []
    out = []
    for b in re.split(r"\n\s*\n", content):
        lines = b.strip().split("\n")
        out.append("\n".join(lines[2:]).strip() if len(lines) >= 3 else "")
    return out


def _timeout(n: int) -> int:
    raw = _key("AGY_BRIDGE_TIMEOUT")
    try:
        if raw:
            return max(60, int(raw))
    except ValueError:
        print(f"[agy_bridge] AGY_BRIDGE_TIMEOUT={raw!r} không phải số — tự tính", flush=True)
    return max(900, 300 + n * 2)          # ~2 giây / câu, tối thiểu 15 phút


def _fetch_changes(rq, base: str, job_id: str, headers: dict, sent_vi: list[str]) -> list[dict]:
    r = rq.get(f"{base}/jobs/{job_id}/changes", headers=headers, timeout=30)
    if r.status_code == 404 and "không tồn tại" not in r.text:          # bridge bản cũ: chưa có /changes
        dl = rq.get(f"{base}/jobs/{job_id}/result", headers=headers, timeout=30)
        dl.raise_for_status()
        texts = _parse_srt_texts(dl.content.decode("utf-8-sig"))
        if len(texts) != len(sent_vi):
            raise ValueError(f"bridge trả {len(texts)} câu, đã gửi {len(sent_vi)}")
        return [{"i": n, "vi": t, "why": ""} for n, (t, old) in enumerate(zip(texts, sent_vi), 1)
                if t and t.strip() != old.strip()]
    r.raise_for_status()
    d = r.json()
    if int(d.get("cue_count") or 0) != len(sent_vi):
        raise ValueError(f"bridge báo {d.get('cue_count')} câu, đã gửi {len(sent_vi)}")
    if d.get("dropped"):
        print(f"[agy_bridge] job {job_id}: bridge loại {len(d['dropped'])} mục hỏng: {d['dropped'][:3]}", flush=True)
    return list(d.get("changes") or [])


def run(store, *, rereview: bool = False, progress: Callable | None = None, stop_check: Callable | None = None,
        save_method: str = "write") -> dict | None:
    """Soát các câu chưa soát (rereview: mọi câu) qua bridge. Trả thống kê như stage_review.run, hoặc None = dùng
    lượt review gốc. Câu tay (manual) / rác (junk) không gửi, không bị đụng."""
    base = _key("AGY_BRIDGE_URL").rstrip("/")
    if not base:
        return None
    import requests as rq
    key = _key("AGY_BRIDGE_API_KEY")
    headers = {"X-API-Key": key} if key else {}
    targets = [r for r in store.rows if not r.get("manual") and not r.get("junk") and (rereview or not r.get("rv"))]
    stats = {"n_todo": len(targets), "n_ok": 0, "n_left": len(targets), "n_changed": 0, STEP: True}
    if not targets:
        return {**stats, "n_left": 0}
    t0, timeout = time.time(), _timeout(len(targets))
    sent_vi = [str(r.get("vi") or "") for r in targets]
    job_id = None

    def _cancel(why: str) -> None:
        if not job_id:
            return
        try:
            rq.delete(f"{base}/jobs/{job_id}", headers=headers, timeout=10)
            print(f"[agy_bridge] đã huỷ job {job_id} ở bridge ({why})", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[agy_bridge] huỷ job {job_id} lỗi: {e}", flush=True)

    try:
        if progress:
            progress(f"AGY bridge: gửi {len(targets)} câu…", force_write=True)
        resp = rq.post(f"{base}/jobs", headers=headers, timeout=60,
                       files={"zh_srt": ("sub.zh.srt", build_srt(targets, "zh").encode("utf-8"), "text/plain"),
                              "vi_srt": ("sub.vi.srt", build_srt(targets, "vi").encode("utf-8"), "text/plain")},
                       data={"extra_prompt": _key("AGY_BRIDGE_PROMPT")})
        resp.raise_for_status()
        job_id = resp.json()["job_id"]
        print(f"[agy_bridge] job {job_id}: {len(targets)} câu → {base} (chờ tối đa {timeout}s)", flush=True)
        while True:
            if stop_check and stop_check():
                _cancel("bấm Dừng")
                raise RuntimeError("stopped by user")
            if time.time() - t0 > timeout:
                _cancel("quá giờ")
                raise TimeoutError(f"quá {timeout}s")
            time.sleep(5)
            st = rq.get(f"{base}/jobs/{job_id}", headers=headers, timeout=15)
            st.raise_for_status()
            data = st.json()
            if data.get("status") == "done":
                break
            if data.get("status") in ("failed", "cancelled"):
                raise RuntimeError(f"bridge {data.get('status')}: {data.get('error')}")
        changes = _fetch_changes(rq, base, job_id, headers, sent_vi)
        n_changed = 0
        for c in changes:
            try:
                pos = int(c.get("i")) - 1
            except (TypeError, ValueError):
                continue
            new = str(c.get("vi") or "").strip()
            if not 0 <= pos < len(targets) or not new:
                continue
            row = targets[pos]
            if row.get("manual"):           # user vừa sửa tay trong lúc chờ → giữ bản của user
                continue
            old = row.get("vi") or ""
            if new == old.strip():
                continue
            why = str(c.get("why") or "").strip()
            row["vi"] = new
            row["s_act"], row["s_step"], row["s_why"] = STEP, STEP, why
            store._trace(STEP, row.get("i"), old, new, why or "agy sửa")
            n_changed += 1
        for r in targets:                   # agy đã đọc + chấp nhận mọi câu còn lại
            if not r.get("manual"):
                r["rv"] = 1
        saver = getattr(store, save_method, None) or getattr(store, "write", None) or getattr(store, "save")
        saver()
        sec = round(time.time() - t0, 1)
        store.note(STEP, None, f"job={job_id} sửa {n_changed}/{len(targets)} câu trong {sec}s")
        if progress:
            progress(f"AGY bridge: soát {len(targets)} câu, sửa {n_changed}", force_write=True)
        return {**stats, "n_ok": len(targets), "n_left": 0, "n_changed": n_changed, "job_id": job_id, "sec": sec}
    except Exception as e:  # noqa: BLE001
        if "stopped by user" in str(e).lower():
            raise
        print(f"[agy_bridge] lỗi ({type(e).__name__}: {e}) → chạy lượt review gốc", flush=True)
        try:
            store.note(STEP, None, f"lỗi → review gốc: {str(e)[:200]}")
        except Exception as e2:  # noqa: BLE001
            print(f"[agy_bridge] ghi note lỗi: {e2}", flush=True)
        return None
