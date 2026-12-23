"""Expose the copied listing engine through WorkBuddy's existing auth and records."""
import hashlib
import http.client
import json
from pathlib import Path
import re
import subprocess
import threading
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import Response

import db
from listing_categories import requirement_category

router = APIRouter(prefix="/api/listing/automation")
ENGINE = Path(__file__).resolve().parents[1] / "listing-engine"
PORT = 8767
_start_lock = threading.Lock()

def _owned(user, row):
    u = user or {}
    if str(u.get("role") or "") == "admin":
        return True
    oid = str((row or {}).get("owner_id") or "").strip()
    if oid:
        return oid == str(u.get("id") or "")
    cb = str((row or {}).get("created_by") or "").strip()
    return bool(cb) and cb in (str(u.get("display_name") or "").strip(),
                               str(u.get("username") or "").strip())


def snapshot(row):
    data = {key: row[key] for key in
            ("id", "need", "store", "style", "colors", "out_dir", "code", "goods_code",
             "price_normal", "price_fleece")}
    data["category"] = row.get("category") or ""
    if not data["category"] and row.get("source") != "manual":
        data["category"] = requirement_category(db.get_requirement(row["need"]) or {})
    data["fingerprint"] = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"),
                                                   ensure_ascii=False).encode("utf-8")).hexdigest()
    material = [data[key] for key in ("store", "style", "out_dir", "colors")]
    data["material_fingerprint"] = hashlib.sha256(json.dumps(material, ensure_ascii=False).encode("utf-8")).hexdigest()
    return {**data, "status": row["status"]}


def _request(path, payload=None, timeout=8):
    token_path = ENGINE / "private" / "bridge.token"
    try:
        token = token_path.read_text(encoding="ascii").strip()
    except OSError as exc:
        raise HTTPException(503, "上架副本尚未配置") from exc
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=timeout)
    try:
        conn.request("POST" if body is not None else "GET", path, body,
                     {"X-WorkBuddy-Bridge":token, "Content-Type":"application/json"})
        result = conn.getresponse()
        data = result.read(24 * 1024 * 1024 + 1)
        if len(data) > 24 * 1024 * 1024:
            raise HTTPException(502, "上架副本返回的文件过大")
        if result.status != 200:
            try:
                error = json.loads(data)
            except ValueError:
                error = {}
            status = 503 if result.status in (401, 403) else result.status
            raise HTTPException(status, error.get("detail") or error.get("msg") or "上架副本请求失败")
        return data, dict(result.getheaders())
    finally:
        conn.close()


def _start():
    with _start_lock:
        try:
            _request("/bridge/summaries", timeout=2)
            return
        except ConnectionRefusedError:
            pass
        result = subprocess.run([str(ENGINE / ".python" / "python.exe"), "-B", "-X", "utf8",
                                 str(ENGINE / "tools" / "server.py"), "start"],
                                cwd=ENGINE, capture_output=True, timeout=24,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise HTTPException(503, "上架副本未能启动，请查看副本服务日志")


def _bridge(path, payload=None, start=True):
    try:
        try:
            return _request(path, payload, timeout=12 if start else 2)
        except ConnectionRefusedError:
            if not start:
                raise
            _start()
            return _request(path, payload, timeout=12)
    except (OSError, http.client.HTTPException, subprocess.TimeoutExpired) as exc:
        raise HTTPException(503, "上架副本暂时无法响应，请查看当前任务状态后再操作") from exc


def _json(path, payload=None, start=True):
    data, _ = _bridge(path, payload, start)
    try:
        return json.loads(data)
    except ValueError as exc:
        raise HTTPException(502, "上架副本返回异常") from exc


def attach_status(rows):
    try:
        state = _json("/bridge/summaries", start=False)["items"]
    except HTTPException:
        return rows
    items = []
    for row in rows:
        summary = state.get(row["id"])
        stale = bool(summary and summary["fingerprint"] != snapshot(row)["fingerprint"])
        items.append({**row, "automation": summary, "stale": stale})
    return items


@router.post("/actions/{action}")
def actions(action: str, request: Request, payload: dict = Body(...)):
    user = getattr(request.state, "user", None) or {}
    if "page:listing" not in (user.get("perms") or []):
        raise HTTPException(403, "当前角色没有上架信息权限")
    ids = payload.get("ids")
    if action not in {"generate", "queue", "preflight"} or not isinstance(ids, list) or not 1 <= len(ids) <= 200:
        raise HTTPException(400, "请选择有效的上架记录")
    rows, rejected, names = [], [], {}
    for lid in dict.fromkeys(str(i) for i in ids):
        row = db.get_listing(lid)
        if not row:
            rejected.append({"id":lid,"message":"WorkBuddy 上架记录不存在"})
            continue
        if not _owned(user, row):
            rejected.append({"id": lid, "message": "无权操作其他账号的上架记录"})
            continue
        current = snapshot(row)
        if action == "generate" and not current["category"]:
            rejected.append({"id": lid, "need": row["need"], "message": "请在制图需求填写类目后重新同步"})
            continue
        names[lid] = row["need"]
        rows.append(current)
    result = _json(f"/bridge/actions/{action}", {"rows":rows}) if rows else {"accepted":[],"rejected":[]}
    result["rejected"] = [{**item, "need": item.get("need") or names.get(item["id"])}
                          for item in (rejected + result["rejected"])]
    return result


@router.post("/parse")
def parse_directory(payload: dict = Body(...)):
    path = payload.get("path")
    if not isinstance(path, str) or not path.strip() or len(path) > 4000:
        raise HTTPException(400, "请填写完整的成品目录路径")
    return _json("/bridge/parse", {"path": path})


@router.get("/details/{need}")
def details(need: str, request: Request, run: str = ""):
    row = db.get_listing_by_need(need)
    if not row:
        return {"linked":False}
    if not _owned(getattr(request.state, "user", None), row):
        raise HTTPException(403, "无权访问其他账号的上架信息")
    current = snapshot(row)
    row["category"] = current["category"]
    try:
        value = _json("/bridge/details/" + quote(row["id"], safe="") + "?" + urlencode({"run":run}))
    except HTTPException as exc:
        if exc.status_code != 503:
            raise
        return {"linked":True, "row":row, "error":exc.detail, "artifacts":[], "logs":{"runs":[],"lines":[]}}
    summary = value.get("summary")
    preflight = value.get("preflight")
    if preflight:
        preflight["stale"] = preflight.pop("fingerprint", "") != current["material_fingerprint"]
    return {**value, "linked":True, "row":row,
            "stale": bool(summary and summary["fingerprint"] != current["fingerprint"])}


@router.get("/artifacts/{lid}/{kind}")
def artifacts(lid: str, kind: str, request: Request, view: bool = False):
    row = db.get_listing(lid)
    if not row or not re.fullmatch(r"[a-z]+", kind):
        raise HTTPException(404, "上架资料不存在")
    if not _owned(getattr(request.state, "user", None), row):
        raise HTTPException(403, "无权访问其他账号的上架资料")
    suffix = "?view=true" if view else ""
    raw, headers = _bridge("/bridge/artifacts/" + quote(lid, safe="") + "/" + kind + suffix)
    headers = {key.lower(): value for key, value in headers.items()}
    response_headers = {"Cache-Control":"no-store"}
    if headers.get("content-disposition"):
        response_headers["Content-Disposition"] = headers["content-disposition"]
    return Response(raw, media_type=headers.get("content-type", "application/octet-stream"), headers=response_headers)
