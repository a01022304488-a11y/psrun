# -*- coding: utf-8 -*-
"""方案 A：纯网页端上架的服务端。

浏览器里跑的 Tampermonkey 脚本（userscript/doudian-listing.user.js）只做 DOM 操作，
本模块负责两件事：
  1. GET  /api/listing/{pid}/prepare  → 一次给全：manifest + 所有素材的取字节地址
  2. GET  /raw/{pid}?r=src|data&p=..  → 把本地文件当字节流吐给抖店页面（CORS + PNA）
  3. POST /api/listing/{pid}/log      → 页面回传进度（写 data/<stem>-web.log）
"""
import datetime
import json
import os
import re
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse

import db
import manifest
import rules
import config

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = str(config.DATA_DIR)

router = APIRouter()

ALLOW_EXT = {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".xlsx", ".json"}
ALLOW_ORIGIN_SUFFIX = (".jinritemai.com",)


# ---------------- CORS / Private Network Access ----------------
def _cors_headers(origin=None):
    """只放行抖店域名；PNA 头用于 https 页面访问 127.0.0.1。"""
    h = {
        "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type",
        "Access-Control-Allow-Private-Network": "true",
        "Access-Control-Max-Age": "86400",
        "Timing-Allow-Origin": "*",
        "Cache-Control": "no-store",
    }
    if origin and (origin.endswith(ALLOW_ORIGIN_SUFFIX) or origin.startswith("http://127.0.0.1")):
        h["Access-Control-Allow-Origin"] = origin
        h["Vary"] = "Origin"
    return h


# ---------------- 素材清单 ----------------
def _rel_files(root_dir, pattern, sub=""):
    """目录下按 pattern 匹配，返回按自然序排好的相对路径。"""
    base = os.path.join(root_dir, sub) if sub else root_dir
    if not os.path.isdir(base):
        return []
    out = []
    for f in os.listdir(base):
        stem, ext = os.path.splitext(f)
        if ext.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
            continue
        m = re.match(pattern, stem)
        if not m:
            continue
        num = int(re.sub(r"\D", "", m.group(1) or "0") or 0)
        out.append((num, f"{sub}/{f}" if sub else f))
    out.sort(key=lambda x: x[0])
    return [p for _, p in out]


def _one(root_dir, names):
    for n in names:
        if os.path.isfile(os.path.join(root_dir, n)):
            return n
    return None


def _url(pid, rel, root="src"):
    return f"/raw/{pid}?r={root}&p={quote(rel)}"


def _wrap(pid, rel, root="src"):
    return {"name": os.path.basename(rel), "rel": rel, "url": _url(pid, rel, root)}


def scan_assets(pid, proj):
    src = proj["path_norm"].replace("/", os.sep)
    out = {"main": [], "t34": [], "detail": [], "white": None,
           "video": None, "tag": None, "size_img": None, "sku": [], "xlsx": None}
    missing = []

    for rel in _rel_files(src, r"^主图(\d+)$"):
        out["main"].append(_wrap(pid, rel))

    for rel in _rel_files(src, r"^视频图(\d+)$"):
        out["t34"].append(_wrap(pid, rel))

    if (Path(src) / "790").is_dir():
        for file in rules.detail_image_files(src):
            out["detail"].append(_wrap(pid, f"790/{file.name}"))

    w = _one(src, ["800白底.jpg", "800白底.png", "白底.jpg", "白底.png"])
    if w:
        out["white"] = _wrap(pid, w)
    else:
        missing.append("白底图")

    v = _one(src, ["视频.mp4", "主图视频.mp4", "video.mp4"])
    if v:
        out["video"] = _wrap(pid, v)
    else:
        missing.append("视频.mp4")

    t = _one(src, ["0吊牌.jpg", "0吊牌.png", "吊牌.jpg"])
    out["tag"] = _wrap(pid, t) if t else None

    # Resolve from recognized or explicitly named files.
    si = (proj.get("_manifest") or {}).get("size_img") or ""
    if si and os.path.isfile(os.path.join(src, si.replace("/", os.sep))):
        out["size_img"] = _wrap(pid, si)

    for c in proj.get("colors") or []:
        name = c.get("name") if isinstance(c, dict) else str(c)
        f = _one(src, [f"{name}.jpg", f"{name}.png"])
        if f:
            out["sku"].append({"color": name, **_wrap(pid, f), "fleece": bool(c.get("fleece")) if isinstance(c, dict) else False})
        else:
            missing.append(f"SKU 图 {name}")

    stem = f"{proj['stall']}-{proj['style_no']}-价格库存商品编码表.xlsx"
    if os.path.isfile(os.path.join(config.project_dir(pid), stem)):
        out["xlsx"] = _wrap(pid, stem, "data")
    else:
        missing.append("价格库存商品编码表.xlsx")

    if len(out["main"]) < 5:
        missing.append(f"主图仅 {len(out['main'])} 张（需 5）")
    if len(out["t34"]) < 5:
        missing.append(f"视频图(3:4) 仅 {len(out['t34'])} 张（需 5）")
    if not out["detail"]:
        missing.append("790/ 详情图")

    return out, missing


# ---------------- /api/listing/{pid}/prepare ----------------
@router.get("/api/listing/{pid}/prepare")
def prepare(pid: int, rebuild: int = 1):
    p = db.get_project(pid)
    if not p:
        return JSONResponse({"ok": False, "msg": "项目不存在"}, status_code=404)

    p = dict(p)
    p["colors"] = json.loads(p.get("colors_json") or "[]")
    p["sizes"] = json.loads(p.get("sizes_json") or "[]")
    p["price_normal"] = rules.price_of(p.get("cost_normal"))
    p["price_fleece"] = rules.price_of(p.get("cost_fleece"))

    err = ""
    man = None
    try:
        rules.validate_material_source(p)
        man, _ = manifest.build(p, db.get_settings())
        p["_manifest"] = man
    except Exception as e:
        err = f"manifest 生成失败：{e}"

    files, missing = scan_assets(pid, p)

    return {
        "ok": not err,
        "msg": err,
        "pid": pid,
        "project": {
            "id": pid, "stall": p["stall"], "style_no": p["style_no"],
            "pref": p.get("pref") or "", "path": p["path_norm"],
            "colors": p["colors"], "sizes": p["sizes"],
            "status": p.get("status"), "product_id": p.get("product_id") or "",
        },
        "manifest": man or {},
        "files": files,
        "missing": missing,
        "base": "",
    }


# ---------------- /raw ----------------
@router.get("/raw/{pid}")
def raw(pid: int, p: str = "", r: str = "src"):
    proj = db.get_project(pid)
    if not proj:
        return JSONResponse({"ok": False, "msg": "项目不存在"}, status_code=404)

    root_dir = proj["path_norm"].replace("/", os.sep) if r == "src" else config.project_dir(pid)
    root = os.path.realpath(root_dir)
    full = os.path.realpath(os.path.join(root, p.replace("/", os.sep)))
    if not (full == root or full.startswith(root + os.sep)):
        return JSONResponse({"ok": False, "msg": "路径越界"}, status_code=403)
    if os.path.splitext(full)[1].lower() not in ALLOW_EXT:
        return JSONResponse({"ok": False, "msg": "扩展名不允许"}, status_code=403)
    if not os.path.isfile(full):
        return JSONResponse({"ok": False, "msg": "文件不存在"}, status_code=404)
    return FileResponse(full, headers=_cors_headers())


@router.options("/raw/{pid}")
def raw_opt(pid: int, request: Request):
    return JSONResponse({}, headers=_cors_headers(request.headers.get("origin")))


# ---------------- 进度回传 ----------------
def _weblog(proj):
    return os.path.join(config.project_dir(proj["id"]), f"{proj['stall']}-{proj['style_no']}-web.log")


@router.post("/api/listing/{pid}/log")
async def push_log(pid: int, request: Request):
    proj = db.get_project(pid)
    if not proj:
        return JSONResponse({"ok": False}, status_code=404)
    body = await request.json()
    line = f"[{datetime.datetime.now():%H:%M:%S}] {body.get('level','I')} {body.get('msg','')}\n"
    with open(_weblog(proj), "a", encoding="utf-8") as f:
        f.write(line)
    return JSONResponse({"ok": True}, headers=_cors_headers(request.headers.get("origin")))


@router.get("/api/listing/{pid}/log")
def read_log(pid: int, tail: int = 200):
    proj = db.get_project(pid)
    if not proj:
        return JSONResponse({"ok": False}, status_code=404)
    fp = _weblog(proj)
    if not os.path.isfile(fp):
        return {"ok": True, "lines": []}
    with open(fp, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()[-tail:]
    return {"ok": True, "lines": [x.rstrip("\n") for x in lines]}
