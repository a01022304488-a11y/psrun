# -*- coding: utf-8 -*-
"""登记站点入口。需求编号 = project.id。"""
import json
import os
import re
import time
from functools import lru_cache
from uuid import uuid4

from fastapi import FastAPI, Form, Request
from fastapi.responses import RedirectResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import db
import rules
import gen_price
import gen_info
import gen_size
import gen_spec
import llm
import manifest
import preview
import threading
import api_a
import config
import baleno
import runner
import job_inputs
import listing_history
import detail_trial
from pathlib import Path
from material_access import visible_drives

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = str(config.DATA_DIR)

app = FastAPI(title="Codex 抖店上架工作台")
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")
tpl = Jinja2Templates(directory=os.path.join(HERE, "templates"))

app.include_router(api_a.router)


@app.get("/api/workspace")
def workspace_identity():
    return {"name": "Codex 独立上架工作台", "root": str(config.ROOT),
            "frontend": str(config.WEB_DIR), "automation": str(config.AUTOMATION_SCRIPT),
            "top_automation": str(config.TOP_AUTOMATION_SCRIPT),
            "data": OUT_DIR, "runtime": str(config.RUNTIME_DIR),
            "port": config.PORT, "task_prefix": config.TASK_PREFIX, "pid": os.getpid(),
            "visible_drives": visible_drives()}


@app.middleware("http")
async def _cors_mw(request: Request, call_next):
    """方案 A：抖店页面内的油猴脚本要跨域取素材字节，统一放行 + 处理 PNA 预检。"""
    origin = request.headers.get("origin")
    if request.method == "OPTIONS":
        from starlette.responses import Response
        return Response(status_code=204, headers=api_a._cors_headers(origin))
    resp = await call_next(request)
    for k, v in api_a._cors_headers(origin).items():
        resp.headers.setdefault(k, v)
    return resp


db.init()


SIZE_ORDER = ["XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL", "5XL", "6XL"]


def _chart_sizes(chart):
    sizes = [size for size in (chart.get("rows") or {}) if size]
    sizes.sort(key=lambda size: SIZE_ORDER.index(size) if size in SIZE_ORDER else len(SIZE_ORDER))
    return sizes


def _hydrate_sku(p):
    """补全 SKU 结构（生成表 / 上架前都必须先过这里）。

    - 颜色：以素材目录里 <颜色>.jpg 为权威（db 里可能空着，6680 就是）
    - 尺码：以 AI 识图识别出的码段为权威（详情页只有 M~3XL 时不能再补 4XL）
    """
    if not p.get("path_norm"):
        return p
    try:
        scan = rules.scan_dir(p["path_norm"])
    except Exception:
        scan = {}

    colors = p.get("colors") or []
    if not colors and scan.get("colors"):
        colors = [{"name": c, "fleece": rules.guess_fleece(c)} for c in scan["colors"]]
        p["colors"] = colors
        p["colors_json"] = json.dumps(colors, ensure_ascii=False)
        try:
            db.update_project(p["id"], {"colors_json": p["colors_json"]})
        except Exception:
            pass

    sizes = p.get("sizes") or []
    llm_fp = os.path.join(config.project_dir(p["id"]), f"{p['stall']}-{p['style_no']}-llm.json")
    if os.path.exists(llm_fp):
        try:
            with open(llm_fp, encoding="utf-8") as f:
                d = json.load(f)
            chart_sizes = _chart_sizes(d.get("size_chart") or {})
            if chart_sizes and chart_sizes != sizes:
                sizes = chart_sizes
                p["sizes_json"] = json.dumps(sizes, ensure_ascii=False)
                db.update_project(p["id"], {"sizes_json": p["sizes_json"]})
        except Exception:
            pass

    p["sizes"] = sizes or rules.DEFAULT_SIZES
    return p


def _enrich(p):
    p = dict(p)
    p["colors"] = json.loads(p.get("colors_json") or "[]")
    p["sizes"] = json.loads(p.get("sizes_json") or "[]")
    p = _hydrate_sku(p)
    p["price_normal"] = rules.sale_price(p)
    p["price_fleece"] = rules.sale_price(p, True)
    p["sku_count"] = len(p["colors"]) * len(p["sizes"]) if p["colors"] and p["sizes"] else 0
    return p


# ---------------- 列表 ----------------
def _embed(request: Request) -> str:
    """当前请求在站内多标签 iframe 里时，返回 '?embed=1'，用于拼跳转地址。

    兜底：GET 表单提交会丢掉 action 上的 query，这里再看一眼 Referer，
    只要来源页是内嵌页（带 embed=1），就当内嵌处理，避免渲染成外壳嵌套。
    """
    if request.query_params.get("embed"):
        return "?embed=1"
    referer = request.headers.get("referer") or ""
    if "embed=1" in referer:
        return "?embed=1"
    return ""


def _run_files(project, queued=None):
    record = config.RUNTIME_DIR / f"job-{project['id']}.json"
    if record.is_file():
        try:
            plan = json.loads(record.read_text(encoding="utf-8"))
            log = Path(plan["log"]).resolve()
            boot = Path(plan["boot_log"]).resolve()
        except (ValueError, OSError, KeyError, TypeError):
            return None, None
        if queued and plan.get("queue_id") and plan["queue_id"] != queued["id"]:
            return None, None
        if plan.get("project_id") == project["id"] and boot.is_relative_to(config.RUNTIME_DIR.resolve()) and (
                log.is_relative_to(config.RUNTIME_DIR.resolve()) or
                log == config.DATA_DIR / f"{project['style_no']}-run.log"):
            return log, boot
        return None, None
    return config.DATA_DIR / f"{project['style_no']}-run.log", None


def _log_lines(log):
    try:
        return log.read_text(encoding="utf-8-sig", errors="replace").splitlines() if log else []
    except OSError:
        return []


def _issue_text(message):
    first = (message or "").strip().partition("\n")[0].strip().removeprefix("BOOT FAIL ")
    if "Control of this task space is with the user" in first or "EGO_TASK_SPACE_USER_CONTROL" in first:
        return "浏览器任务空间已由用户接管，自动操作已停止。"
    if "PageEvaluationTimeoutError" in first or "renderer is probably hung" in first:
        return "抖店发品页无响应，任务已停止。"
    first = re.sub(r"^(?:Error|TypeError):\s*", "", first)
    first = re.sub(r"(?i)(?:bearer\s+|(?:token|api[_-]?key|password)=)[^\s&]+", "（已隐藏）", first)
    return first[:600]


def _run_failure(lines, boot_log):
    aborted = next((line.split("ABORT ", 1)[1] for line in reversed(lines) if "ABORT " in line), "")
    first = aborted
    if not first and boot_log and boot_log.is_file():
        try:
            with boot_log.open(encoding="utf-8-sig", errors="replace") as stream:
                first = stream.readline().strip()
        except OSError:
            return "暂时无法读取脚本启动日志"
    if "PageEvaluationTimeoutError" in first or "renderer is probably hung" in first:
        last = next((ln for ln in reversed(lines) if "ABORT " not in ln), "")
        if "详情" in last and ("上传" in last or "提交" in last) and "素材：" not in last:
            return "上传详情图时抖店发品页无响应，任务已停止。"
        if "主图" in last and ("上传" in last or "提交" in last) and "素材：" not in last:
            return "上传主图时抖店发品页无响应，任务已停止。"
        return "抖店发品页无响应，任务已停止。"
    if first == "SKU 校验失败":
        details = next((ln.partition("SKU 校验 ")[2] for ln in reversed(lines) if "SKU 校验 " in ln), "")
        example = next((ln.partition("SKU ")[2] for ln in lines if "SKU BAD " in ln or "SKU MISS " in ln), "")
        if details or example:
            first += "，" + details + ("，示例 " + example if example else "")
    return _issue_text(first)


def _run_progress(project, *, lines=None, boot=None):
    """从任务日志估算上架进度与当前阶段。"""
    import re as _re
    pct, stage = 0, ""
    if lines is None:
        fp, boot = _run_files(project)
        lines = _log_lines(fp)
    more_k = 0
    for ln in lines:
        if "ABORT " in ln:
            continue
        if "阶段 | " in ln: stage = ln.partition("阶段 | ")[2].strip()
        if "素材：" in ln: pct = max(pct, 3); stage = "素材"
        if "材料区就绪" in ln: pct = max(pct, 4); stage = "材料区"
        if "主图已提交" in ln: pct = max(pct, 6); stage = "主图"
        main = _re.search(r"(?:正在上传主图|主图逐张上传) (\d+)/(\d+)", ln)
        if main: pct = max(pct, 5); stage = f"主图 {main[1]}/{main[2]}"
        if "主图上传确认 5/5" in ln: pct = max(pct, 6); stage = "主图已确认，开始上传详情"
        if "详情已一次提交" in ln: pct = max(pct, 7); stage = "详情图上传"
        m = _re.search(r"详情第 (\d+) 批 (\d+) 张", ln)
        if m: pct = max(pct, 7 + int(m.group(1)) * 3); stage = "详情"
        m = _re.search(r"(?:详情逐张上传|正在上传详情) (\d+)/(\d+)", ln)
        if m:
            _i, _n = int(m.group(1)), int(m.group(2))
            pct = max(pct, 6 + int(20 * _i / max(1, _n))); stage = "详情 %d/%d" % (_i, _n)
        if "详情批量校验通过" in ln: pct = max(pct, 26); stage = "详情批量上传已校验"
        if "更多资料逐个上传" in ln:
            more_k += 1; pct = max(pct, 25 + more_k * 2); stage = "更多资料"
            if "商品规格" in ln: stage = "等待商品规格表确认"
            elif "吊牌" in ln: stage = "上传吊牌"
            elif "尺码表" in ln: stage = "上传尺码表"
            elif "价格库存" in ln: stage = "上传价格库存编码表"
            elif "基础信息" in ln: stage = "上传基础信息表"
        if "更多资料批量上传" in ln: pct = max(pct, 34); stage = "核对尺码、价格库存编码和基础信息三表"
        if "AI 推荐按钮" in ln or "标题(" in ln: pct = max(pct, 37); stage = "标题"
        if "短标题" in ln: pct = max(pct, 38); stage = "标题"
        if "类目推荐" in ln or ("已核对" in ln and "类目" in ln): pct = max(pct, 39); stage = "类目"
        if "生成 {" in ln: pct = max(pct, 41); stage = "生成"
        if "编辑页就绪" in ln: pct = max(pct, 44); stage = "进入编辑页"
        if "3:4" in ln and "已提交" in ln: pct = max(pct, 46); stage = "3:4 图"
        if "白底已提交" in ln or "白底图" in ln: pct = max(pct, 48); stage = "白底图"
        if "视频已提交" in ln: pct = max(pct, 50); stage = "视频"
        if "属性对照完成" in ln: pct = max(pct, 53); stage = "属性对照"
        if "商品规格区" in ln: pct = max(pct, 56); stage = "商品规格"
        if "颜色分类值(手动)" in ln: pct = max(pct, 58); stage = "颜色分类"
        if "规格图" in ln and ("OK" in ln or "FAIL" in ln): pct = max(pct, 60); stage = "规格图"
        if "尺码备注完成" in ln: pct = max(pct, 63); stage = "尺码备注"
        if "尺码表校验通过" in ln: pct = max(pct, 66); stage = "尺码表已校验"
        if "已点全屏" in ln: pct = max(pct, 69); stage = "价格库存(全屏)"
        m = _re.search(r"SKU R(\d+)", ln)
        if m: pct = max(pct, 70 + min(10, int(m.group(1)))); stage = "填 SKU"
        if "SKU_ALL_PASS" in ln or "SKU 校验" in ln: pct = max(pct, 82); stage = "SKU 校验"
        if "退出全屏" in ln: pct = max(pct, 88); stage = "退出全屏"
        if "已选择下架" in ln: pct = max(pct, 92); stage = "已选择下架"
        if "准备点击发布商品" in ln or "已点击发布商品" in ln: pct = max(pct, 97); stage = "等待平台确认"
        if "PUBLISH_CONFIRMED" in ln: pct = 100; stage = "下架发布已确认"
    if _run_failure(lines, boot):
        stage = stage + " · 中断" if stage else "中断"
    return {"pct": pct, "stage": stage}


@app.get("/p/{pid}/progress")
def progress_api(pid: int):
    p = db.get_project(pid)
    if not p:
        return JSONResponse({"ok": False, "msg": "\u9879\u76ee\u4e0d\u5b58\u5728"}, status_code=404)
    pr = _run_progress(p)
    return JSONResponse({"ok": True, "pct": pr["pct"], "stage": pr["stage"], "status": p.get("status") or ""})


@app.get("/")
def index(request: Request, status: str = "", q: str = "", gen: str = ""):
    if not _embed(request):
        # 外层壳：顶部多标签 + iframe 内容区
        return tpl.TemplateResponse(request, "shell.html", {"request": request})

    items = [_enrich(p) for p in db.list_projects(status or None, q or None, gen or None)]
    for it in items:
        it["health"] = _run_health(it)
        it["prog"] = _run_progress(it)
    allp = db.list_projects()
    stat = {
        "total": len(allp),
        "待上架": sum(1 for x in allp if x["status"] == "待上架"),
        "上架中": sum(1 for x in allp if x["status"] == "上架中"),
        "已上架": sum(1 for x in allp if x["status"] == "已上架"),
        "已发布（下架）": sum(1 for x in allp if x["status"] == "已发布（下架）"),
        "gen_待生成": sum(1 for x in allp if x["gen_status"] == "待生成"),
        "gen_生成中": sum(1 for x in allp if x["gen_status"] == "生成中"),
        "gen_已生成": sum(1 for x in allp if x["gen_status"] == "已生成"),
    }
    return tpl.TemplateResponse(request, "list.html", {
        "request": request, "items": items, "stat": stat,
        "status": status, "q": q, "gen": gen, "queue_limit": QUEUE_LIMIT,
    })



# ---------------- 上架进程健康度 ----------------
STUCK_SEC = 180      # 日志超过这么久没更新 → 疑似卡住


def _run_health(project):
    """用 <款号>-run.log 的最后写入时间判断上架进程是否还活着。"""
    fp, _ = _run_files(project)
    status = project.get("status")
    if not fp or not os.path.exists(fp):
        return {"age": None, "state": "none", "text": "", "tone": ""}
    import time as _t
    age = int(_t.time() - os.path.getmtime(fp))
    txt = f"{age}s" if age < 60 else (f"{age // 60}m" if age < 3600 else f"{age // 3600}h")
    if status != "上架中":
        return {"age": age, "state": "idle", "text": txt + "前", "tone": ""}
    if age <= STUCK_SEC:
        return {"age": age, "state": "alive", "text": txt + "前", "tone": "blue"}
    return {"age": age, "state": "stuck", "text": "卡住 " + txt + " 无输出", "tone": "red"}


# ---------------- 解析路径（AJAX） ----------------
@app.post("/api/parse")
def api_parse(payload: dict):
    raw = payload.get("path", "")
    info = rules.parse_path(raw)
    if not info:
        return JSONResponse({"ok": False, "msg": "路径为空或格式不对"}, status_code=400)
    pid = payload.get("project_id")
    if type(pid) is int:
        project = db.get_project(pid)
        matches = [project] if project and Path(project["path_norm"]) == Path(info["path_norm"]) else []
    else:
        matches = [p for p in db.list_projects(q=info["style_no"]) if Path(p["path_norm"]) == Path(info["path_norm"])]
    recognition = manifest.material_recognition(matches[0], config.project_dir(matches[0]["id"])) if len(matches) == 1 else None
    scan = rules.scan_dir(info["path_norm"], recognition)
    s = db.get_settings()
    try:
        prefixes = json.loads(s.get("stall_prefix_json") or "{}")
    except Exception:
        prefixes = {}
    info["ok"] = True
    info["scan"] = scan

    # 前缀口径：由档口名自动推算（拼音首字母大写），不手填、不沿用上一批。
    # 优先级：自动推算 > 设置里的手工映射（后者只作兜底）。
    pref_auto = rules.dangkou_prefix(info["stall"])
    pref_cfg = prefixes.get(info["stall"], "")
    pref = pref_auto or pref_cfg
    info["pref"] = pref
    info["pref_auto"] = pref_auto
    info["pref_cfg"] = pref_cfg
    if pref_auto:
        info["pref_source"] = "按档口名自动推算"
    elif pref_cfg:
        info["pref_source"] = "设置映射"
    else:
        info["pref_source"] = "无法推算，请手填"
    if pref and pref_cfg != pref:
        prefixes[info["stall"]] = pref
        try:
            db.set_settings({"stall_prefix_json": json.dumps(prefixes, ensure_ascii=False)})
        except Exception:
            pass
    info["colors"] = [{"name": c, "fleece": rules.guess_fleece(c)} for c in scan["colors"]]
    return info


# ---------------- 班尼路编码查询 ----------------
@app.get("/api/baleno")
def api_baleno(style: str = ""):
    style = style.strip()
    rows, groups = [], []
    try:
        for label, code in baleno.style_codes(style).items():
            items = baleno.fetch(code)
            label = label or ""
            groups.append({"label": label, "family": baleno.style_family(code), "style": code, "total": len(items)})
            for item in items:
                color, size = baleno.spec(item)
                rows.append({"code": item.get("product_code"), "color": color, "size": size, "style": code, "label": label})
    except ValueError as exc:
        return JSONResponse({"ok": False, "msg": str(exc)}, status_code=400)
    return {"ok": True, "style": style, "total": len(rows), "groups": groups, "rows": rows[:200]}


# ---------------- 新建 ----------------
@app.get("/new")
def new_page(request: Request):
    s = db.get_settings()
    return tpl.TemplateResponse(request, "edit.html", {
        "request": request, "p": None, "settings": s, "categories": config.LISTING_CATEGORIES,
        "default_sizes": rules.DEFAULT_SIZES,
    })


@app.post("/new")
async def new_save(request: Request):
    f = await request.form()
    category = (f.get("category") or "").strip()
    if category not in config.LISTING_CATEGORIES:
        return JSONResponse({"ok":False, "msg":"请先选择商品类目"}, status_code=400)
    info = rules.parse_path(f.get("path_raw", ""))
    if not info:
        return RedirectResponse("/new" + _embed(request), status_code=303)
    colors = []
    for name in f.getlist("color_name"):
        if name.strip():
            colors.append({"name": name.strip(), "fleece": name.strip() in f.getlist("color_fleece")})
    # 加绒在前、常规在后
    colors = [c for c in colors if c["fleece"]] + [c for c in colors if not c["fleece"]]
    sizes = f.getlist("size") or rules.DEFAULT_SIZES

    pid = db.create_project({
        "path_raw": info["path_raw"], "path_norm": info["path_norm"],
        "stall": f.get("stall") or info["stall"],
        "style_no": f.get("style_no") or info["style_no"],
        "category": category,
        "pref": (f.get("pref") or "").strip().upper(),
        "code_type": f.get("code_type") or "通用编码",
        "baleno_style_code": (f.get("baleno_style_code") or "").strip(),
        "cost_normal": f.get("cost_normal") or None,
        "cost_fleece": f.get("cost_fleece") or None,
        "colors_json": json.dumps(colors, ensure_ascii=False),
        "sizes_json": json.dumps(sizes, ensure_ascii=False),
        "note": f.get("note", ""),
    })
    return RedirectResponse(f"/p/{pid}" + _embed(request), status_code=303)


# ---------------- 详情 / 编辑 ----------------
def _display_skus(project):
    rows = rules.expand_sku(project)
    if baleno.enabled(project):
        path, _ = _artifact(project["id"], "price")
        codes = gen_price.saved_baleno_codes(path, project.get("baleno_style_code", ""), rows)
        for row in rows:
            row["code"] = codes.get(row["general_code"], "")
    return rows


@app.get("/p/{pid}")
def detail(request: Request, pid: int):
    p = db.get_project(pid)
    if not p:
        return RedirectResponse("/" + _embed(request), status_code=303)
    p = _enrich(p)
    scan = rules.scan_dir(p["path_norm"], manifest.material_recognition(p, config.project_dir(pid)))
    rows = _display_skus(p)
    st = db.get_settings()
    run_log, boot_log = _run_files(p)
    return tpl.TemplateResponse(request, "detail.html", {
        "request": request, "p": p, "scan": scan, "rows": rows,
        "health": _run_health(p), "queuing": db.queue_item(pid) or {},
        "has_run": bool((run_log and run_log.is_file()) or (boot_log and boot_log.is_file())),
        "settings": st, "artifacts": _artifacts(pid),
        "llm_ready": bool(st.get("llm_key") and st.get("llm_model") and st.get("llm_base")),
    })


@app.get("/p/{pid}/edit")
def edit_page(request: Request, pid: int):
    p = db.get_project(pid)
    if not p:
        return RedirectResponse("/" + _embed(request), status_code=303)
    p = _enrich(p)
    return tpl.TemplateResponse(request, "edit.html", {
        "request": request, "p": p, "settings": db.get_settings(), "categories": config.LISTING_CATEGORIES,
        "default_sizes": rules.DEFAULT_SIZES,
    })


@app.post("/p/{pid}/edit")
async def edit_save(request: Request, pid: int):
    f = await request.form()
    p = db.get_project(pid)
    if not p:
        return JSONResponse({"ok":False, "msg":"项目不存在"}, status_code=404)
    category = (f.get("category") or p.get("category") or "").strip()
    if category not in config.LISTING_CATEGORIES:
        return JSONResponse({"ok":False, "msg":"请先选择商品类目"}, status_code=400)
    info = rules.parse_path(f.get("path_raw", ""))
    colors = []
    for name in f.getlist("color_name"):
        if name.strip():
            colors.append({"name": name.strip(), "fleece": name.strip() in f.getlist("color_fleece")})
    colors = [c for c in colors if c["fleece"]] + [c for c in colors if not c["fleece"]]
    sizes = f.getlist("size") or rules.DEFAULT_SIZES
    updates = {
        "path_raw": info["path_raw"] if info else f.get("path_raw", ""),
        "path_norm": info["path_norm"] if info else f.get("path_raw", ""),
        "stall": f.get("stall", ""), "style_no": f.get("style_no", ""),
        "category": category,
        "pref": (f.get("pref") or "").strip().upper(),
        "code_type": f.get("code_type") or "通用编码",
        "baleno_style_code": (f.get("baleno_style_code") or "").strip(),
        "cost_normal": f.get("cost_normal") or None,
        "cost_fleece": f.get("cost_fleece") or None,
        "colors_json": json.dumps(colors, ensure_ascii=False),
        "sizes_json": json.dumps(sizes, ensure_ascii=False),
        "note": f.get("note", ""),
    }
    with _QUEUE_GUARD:
        current = db.get_project(pid)
        if not current:
            return JSONResponse({"ok":False, "msg":"项目不存在"}, status_code=404)
        if (current["status"] == "上架中" or current["gen_status"] == "生成中" or
                (db.queue_item(pid) or {}).get("state") in _ACTIVE_QUEUE):
            identity = ("stall", "style_no", "pref", "path_norm", "category", "code_type", "baleno_style_code")
            if any((updates[k] or "") != (current.get(k) or "") for k in identity):
                return JSONResponse({"ok":False, "msg":"该需求正在生成资料、排队或上架，暂时无法更换档口、款号、素材目录、类目或编码。"}, status_code=409)
        db.update_project(pid, updates)
    return RedirectResponse(f"/p/{pid}" + _embed(request), status_code=303)


@app.post("/p/{pid}/delete")
def delete(pid: int):
    db.delete_project(pid)
    return RedirectResponse("/" + _embed(request), status_code=303)


# ---------------- 生成价格表 ----------------
@app.post("/p/{pid}/gen-price")
def gen_price_endpoint(pid: int):
    return _manual_generation(pid, _generate_price)


def _generate_price(pid):
    p = db.get_project(pid)
    if not p:
        return JSONResponse({"ok": False, "msg": "项目不存在"}, status_code=404)
    p = _enrich(p)
    directory = config.project_dir(pid)
    out = os.path.join(directory, f"{p['stall']}-{p['style_no']}-价格库存商品编码表.xlsx")
    size_path = os.path.join(directory, f"{p['stall']}-{p['style_no']}-尺码表.xlsx")
    if not os.path.exists(size_path):
        result = _generate_size(pid)
        if result.status_code != 200:
            message = json.loads(result.body).get("msg", "未知错误")
            return JSONResponse({"ok": False, "msg": f"尺码表生成失败：{message}"}, status_code=result.status_code)
    try:
        sizes = gen_size.read_sizes(size_path)
    except Exception as exc:
        return JSONResponse({"ok": False, "msg": f"读取尺码表失败：{exc}"}, status_code=400)

    try:
        r = gen_price.build(p, out, sizes=sizes)
        return JSONResponse({"ok": True, **r})
    except Exception as e:
        return JSONResponse({"ok": False, "msg": str(e)}, status_code=400 if isinstance(e, ValueError) else 500)


@app.post("/p/{pid}/gen-size")
def gen_size_endpoint(pid: int):
    return _manual_generation(pid, _generate_size, partial=True)


def _generate_size(pid):
    """尺码表.xlsx：详情页尺码列(LLM) + 身高体重（详情页没有则兜底表）+ 备注。"""
    p = db.get_project(pid)
    if not p:
        return JSONResponse({"ok": False, "msg": "项目不存在"}, status_code=404)
    p = _enrich(p)
    directory = config.project_dir(pid)
    out = os.path.join(directory, f"{p['stall']}-{p['style_no']}-尺码表.xlsx")
    size_chart = {}
    llm_fp = os.path.join(directory, f"{p['stall']}-{p['style_no']}-llm.json")
    if os.path.exists(llm_fp):
        try:
            with open(llm_fp, encoding="utf-8") as f:
                _d = json.load(f)
            size_chart = _d.get("size_chart") or {}
        except Exception:
            pass
    try:
        r = gen_size.build(p, out, size_chart)
        return JSONResponse({"ok": True, **r})
    except Exception as e:
        return JSONResponse({"ok": False, "msg": str(e)}, status_code=500)


@app.post("/p/{pid}/gen-spec")
def gen_spec_endpoint(pid: int):
    return _manual_generation(pid, _generate_spec, partial=True)


def _generate_spec(pid):
    """商品规格.xlsx：单列「商品规格」= 颜色值（加绒在前→常规在后）。"""
    p = db.get_project(pid)
    if not p:
        return JSONResponse({"ok": False, "msg": "项目不存在"}, status_code=404)
    p = _enrich(p)
    out = os.path.join(config.project_dir(pid), f"{p['stall']}-{p['style_no']}-商品规格.xlsx")
    try:
        r = gen_spec.build(p, out)
        return JSONResponse({"ok": True, **r})
    except Exception as e:
        return JSONResponse({"ok": False, "msg": str(e)}, status_code=500)


@app.post("/p/{pid}/gen-info")
def gen_info_endpoint(pid: int):
    return _manual_generation(pid, _generate_info)


def _generate_info(pid):
    """一次读完全部详情图 + 吊牌 → 3 张表（AI识图 / 文字信息 / 基础信息）。"""
    p = db.get_project(pid)
    if not p:
        return JSONResponse({"ok": False, "msg": "项目不存在"}, status_code=404)
    try:
        rules.validate_material_source(p)
    except ValueError as exc:
        return JSONResponse({"ok":False, "msg":str(exc)}, status_code=400)
    p = _enrich(p)
    st = db.get_settings()

    base = p["path_norm"]
    det_dir = os.path.join(base, "790")
    if not os.path.isdir(det_dir):
        return JSONResponse({"ok": False, "msg": "缺少 790/ 详情图目录"}, status_code=400)

    detail_paths = rules.detail_image_files(base)
    detail_files = [str(file) for file in detail_paths]

    tag_img = None
    for cand in ("0吊牌.jpg", "0吊牌.png", "吊牌.jpg", "吊牌.png"):
        f = os.path.join(base, cand)
        if os.path.exists(f):
            tag_img = f
            break

    if not detail_files and not tag_img:
        return JSONResponse({"ok": False, "msg": "既没有详情图也没有吊牌图"}, status_code=400)

    try:
        category = p.get("category") or "休闲裤"
        _wl = manifest.fields_for(category)[1]
        top_fields = manifest.top_recognition_fields(category)
        data = llm.read_material(st, detail_files, tag_img,
                                batch_note=f"需求 #{pid} · 详情图 {len(detail_files)} 张，按文件名顺序", wl_values=_wl,
                                top_category=category if top_fields else None, top_fields=top_fields)
    except Exception as e:
        return JSONResponse({"ok": False, "msg": str(e)}, status_code=500)

    stem = f"{p['stall']}-{p['style_no']}"
    directory = config.project_dir(pid)
    p_ai = os.path.join(directory, f"{stem}-AI识图表.xlsx")
    p_tx = os.path.join(directory, f"{stem}-文字信息表.xlsx")
    p_bs = os.path.join(directory, f"{stem}-基础信息表.xlsx")

    chart = data.get("size_chart") or {}
    data.setdefault("_meta", {})["source_dir"] = base
    p["sizes"] = _chart_sizes(chart) or p["sizes"]
    gen_info.build_ai(p, data, p_ai)
    gen_info.build_text(p, data, p_tx)
    gen_info.build_base(p, data, p_bs)

    raw = os.path.join(directory, f"{stem}-llm.json")
    with open(raw, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    return JSONResponse({
        "ok": True,
        "ai": p_ai, "text": p_tx, "base": p_bs, "raw": raw,
        "images": (data.get("_meta") or {}).get("count", 0),
        "kb": (data.get("_meta") or {}).get("sent_kb", 0),
        "chart_found": bool(chart.get("found")),
        "chart_idx": chart.get("source_index", -1),
        "size_imgs": rules.size_image_info(detail_paths, data)[1],
        "chart_cols": chart.get("columns") or [],
        "chart_rows": len(chart.get("rows") or {}),
    })


# 产物清单：kind -> (文件名后缀, 显示名)
KINDS = {
    "price":    ("-\u4ef7\u683c\u5e93\u5b58\u5546\u54c1\u7f16\u7801\u8868.xlsx", "\u4ef7\u683c\u5e93\u5b58\u5546\u54c1\u7f16\u7801\u8868"),
    "ai":       ("-AI\u8bc6\u56fe\u8868.xlsx", "AI \u8bc6\u56fe\u8868"),
    "text":     ("-\u6587\u5b57\u4fe1\u606f\u8868.xlsx", "\u6587\u5b57\u4fe1\u606f\u8868"),
    "base":     ("-\u57fa\u7840\u4fe1\u606f\u8868.xlsx", "\u57fa\u7840\u4fe1\u606f\u8868"),
    "size":     ("-\u5c3a\u7801\u8868.xlsx", "\u5c3a\u7801\u8868"),
    "spec":     ("-\u5546\u54c1\u89c4\u683c.xlsx", "\u5546\u54c1\u89c4\u683c"),
    "manifest": ("-manifest.json", "manifest\uff08\u4e0a\u67b6\u53c2\u6570\uff09"),
}


def _artifact(pid, kind):
    """返回 (绝对路径, 显示名)；kind 非法或文件不存在时 path=None。"""
    p = db.get_project(pid)
    if not p or kind not in KINDS:
        return None, ""
    suffix, label = KINDS[kind]
    path = os.path.join(config.project_dir(pid), f"{p['stall']}-{p['style_no']}{suffix}")
    return (path if os.path.exists(path) else None), label


def _artifacts(pid):
    p = db.get_project(pid)
    out = {}
    if not p:
        return out
    for kind, (suffix, label) in KINDS.items():
        path = os.path.join(config.project_dir(pid), f"{p['stall']}-{p['style_no']}{suffix}")
        out[kind] = {"exists": os.path.exists(path), "label": label,
                     "size": (round(os.path.getsize(path) / 1024) if os.path.exists(path) else 0)}
    return out


@app.get("/p/{pid}/preview/{kind}")
def preview_page(request: Request, pid: int, kind: str):
    p = db.get_project(pid)
    if not p:
        return RedirectResponse("/" + _embed(request), status_code=303)
    path, label = _artifact(pid, kind)
    ctx = {
        "request": request, "pid": pid,
        "title": f"{p['stall']}-{p['style_no']} {label}",
        "meta": "", "found": bool(path), "msg": "",
        "download_url": f"/p/{pid}/file/{kind}",
        "back_url": f"/p/{pid}",
        "sheets": [], "pairs": [],
    }
    if not path:
        ctx["msg"] = "\u6587\u4ef6\u4e0d\u5b58\u5728\uff0c\u8bf7\u5148\u70b9\u300c\u4e00\u952e\u751f\u6210\u5168\u90e8\u300d"
        return tpl.TemplateResponse(request, "preview.html", ctx)

    ctx["meta"] = f"{round(os.path.getsize(path) / 1024)} KB"
    try:
        if kind == "manifest":
            ctx["pairs"] = preview.json_pairs(path)
        else:
            ctx["sheets"] = preview.xlsx_sheets(path)
    except Exception as e:
        ctx["found"] = False
        ctx["msg"] = f"\u8bfb\u53d6\u5931\u8d25\uff1a{e}"
    return tpl.TemplateResponse(request, "preview.html", ctx)


@app.get("/p/{pid}/file/{kind}")
def download_file(pid: int, kind: str):
    path, _ = _artifact(pid, kind)
    if not path:
        return JSONResponse({"ok": False, "msg": "\u6587\u4ef6\u4e0d\u5b58\u5728"}, status_code=404)
    return FileResponse(path, filename=os.path.basename(path))


@app.post("/p/{pid}/gen-all")
def gen_all(pid: int):
    return _manual_generation(pid, _generate_all_response)


def _generate_all_response(pid):
    return JSONResponse(_generate_all(pid))


MATERIAL_STEPS = ("识图及信息表", "尺码表", "价格库存商品编码表", "商品规格", "上架参数")
MATERIAL_LIMIT = 3


def _generate_all(pid, progress=lambda step: None):
    """识图后生成尺码表，再按尺码表生成价格和库存 SKU。"""
    steps = []
    generators = (("三张信息表", _generate_info), ("尺码表", _generate_size),
                  ("价格库存商品编码表", _generate_price), ("商品规格", _generate_spec))
    for step, (name, generate) in enumerate(generators, start=1):
        progress(step)
        try:
            result = json.loads(generate(pid).body)
        except Exception as exc:
            result = {"ok": False, "msg": _material_error(exc)}
        if not result.get("ok"):
            result["msg"] = _material_error(result.get("msg") or "未知错误")
        steps.append({"step": name, **result})
        if not result.get("ok"):
            return {"ok": False, "steps": steps, "msg": f"{name}生成失败：{result['msg']}"}

    progress(len(MATERIAL_STEPS))
    try:
        p2 = _enrich(db.get_project(pid))
        man, mpath = manifest.build(p2, db.get_settings())
        steps.append({"step": "manifest", "ok": True, "path": mpath, "chart_found": man.get("chart_found")})
    except Exception as e:
        message = _material_error(e)
        steps.append({"step": "manifest", "ok": False, "msg": message})
        return {"ok": False, "steps": steps, "msg": f"上架参数生成失败：{message}"}

    return {"ok": True, "steps": steps}


def _material_error(error):
    message = str(error)
    key = db.get_settings().get("llm_key")
    if key:
        message = message.replace(key, "[已隐藏]")
    return message[:400] or "未知错误"


def _material_problem(project, busy):
    if not project:
        return "需求不存在"
    stem = (project["stall"], project["style_no"])
    if stem in busy:
        return "同款资料正在排队、生成或上架"
    return ""


def _busy_material_stems():
    # 启动阶段正在复制资料。已启动的上架脚本读取自己的任务副本。
    launching = {job["project_id"] for job in db.list_queue() if job["state"] == "launching"}
    return {(p["stall"], p["style_no"]) for p in db.list_projects()
            if p["gen_status"] == "生成中" or p["id"] in launching}


def _manual_generation(pid, generate, partial=False):
    with _QUEUE_GUARD:
        project = db.get_project(pid)
        problem = _material_problem(project, _busy_material_stems())
        if problem:
            return JSONResponse({"ok":False, "msg":problem}, status_code=409 if project else 404)
        db.set_gen_status(pid, "生成中")
    success = False
    try:
        response = generate(pid)
        success = json.loads(response.body).get("ok", False)
        return response
    except Exception as error:
        return JSONResponse({"ok":False, "msg":_material_error(error)}, status_code=500)
    finally:
        db.set_gen_status(pid, project["gen_status"] if partial else "已生成" if success else "生成失败")
        _QUEUE_WAKE.set()


def _run_material_job(job):
    job_id, pid = job["id"], job["project_id"]
    try:
        result = _generate_all(pid, progress=lambda step: db.set_material_step(job_id, step))
    except Exception as error:
        result = {"ok":False, "msg":_material_error(error)}
    db.finish_material_job(job_id, pid, result["ok"], result.get("msg", ""))
    _QUEUE_WAKE.set()


@app.post("/api/material-jobs")
def enqueue_materials(payload: dict):
    ids = payload.get("ids")
    if not isinstance(ids, list) or not ids or any(type(pid) is not int or pid < 1 for pid in ids):
        return JSONResponse({"ok":False, "msg":"请选择有效的需求编号"}, status_code=400)
    accepted, rejected = [], []
    batch = uuid4().hex
    with _QUEUE_GUARD:
        busy = _busy_material_stems()
        for pid in dict.fromkeys(ids):
            project = db.get_project(pid)
            problem = _material_problem(project, busy)
            if problem:
                rejected.append({"id":pid, "message":problem})
            else:
                accepted.append(pid)
                busy.add((project["stall"], project["style_no"]))
        if accepted:
            db.create_material_jobs(batch, accepted)
    _QUEUE_WAKE.set()
    return JSONResponse({"ok":bool(accepted), "batch":batch if accepted else None, "rejected":rejected,
                         "msg":"" if accepted else "没有可生成的需求"}, status_code=202 if accepted else 409)


@app.get("/api/material-jobs")
def material_status(batch: str | None = None):
    items = db.material_jobs(batch)
    return {"batch":items[0]["batch"] if items else None, "steps":MATERIAL_STEPS, "items":items,
            "projects":db.material_jobs(latest_per_project=True)}


EGO_BROWSER = config.EGO_BROWSER
PS_EXE = "powershell"
RUN_DIR = str(config.RUNTIME_DIR)


_LAUNCH_LOCKS = {}
_LAUNCH_LOCKS_GUARD = threading.Lock()


QUEUE_LIMIT = 2
_QUEUE_GUARD = threading.RLock()
_QUEUE_WAKE = threading.Event()
_PROCESS_STARTED = time.time()
_ACTIVE_QUEUE = {"queued", "launching", "running"}
_PUBLISHED_STATES = {"已上架", "已发布（下架）", "发布待核对"}


def _launch_project(pid):
    project = db.get_project(pid)
    if not project:
        return JSONResponse({"ok": False, "msg": "项目不存在"}, status_code=404)
    item = (project["stall"], project["style_no"])
    with _LAUNCH_LOCKS_GUARD:
        lock = _LAUNCH_LOCKS.setdefault(item, threading.Lock())
    if not lock.acquire(blocking=False):
        return JSONResponse({"ok": False, "msg": "该商品已有启动请求"}, status_code=409)
    try:
        return _launch_locked(pid)
    finally:
        lock.release()


def _queue_problem(project):
    if not project:
        return "项目不存在"
    if _materials_in_progress(project):
        return "资料正在生成"
    return ""


def _materials_in_progress(project):
    return project.get("gen_status") == "生成中" or any(
        (other["stall"], other["style_no"]) == (project["stall"], project["style_no"])
        for other in db.list_projects(gen="生成中"))


def _occupied_slots(queue):
    active = {row["project_id"] for row in queue if row["state"] in {"launching", "running"}}
    return len(active | {p["id"] for p in db.list_projects(status="上架中")})


def _start_queue_item(pid):
    try:
        response = _launch_project(pid)
        result = json.loads(response.body)
    except Exception as exc:
        result = {"ok":False, "msg":f"启动异常：{exc}"}
        response = JSONResponse(result, status_code=500)
    if result["ok"]:
        db.set_queue_state(pid, "launching", "running")
        return response
    message = _issue_text(result.get("msg") or result.get("error")) or "上架任务未能启动"
    stage = "启动与资料校验"
    db.set_queue_state(pid, "launching", "failed", message, stage=stage)
    _QUEUE_WAKE.set()
    return JSONResponse({"ok":False, "msg":message, "stage":stage}, status_code=response.status_code)


@app.post("/p/{pid}/launch")
def launch(pid: int):
    with _QUEUE_GUARD:
        project = db.get_project(pid)
        problem = _queue_problem(project)
        if problem:
            return JSONResponse({"ok":False, "msg":problem}, status_code=409 if project else 404)
        item = db.queue_item(pid)
        if item and item["state"] in _ACTIVE_QUEUE:
            return JSONResponse({"ok":True, "queued":item["state"] != "running", "queue_state":item["state"]}, status_code=202)
        if project["status"] == "上架中":
            return JSONResponse({"ok":False, "msg":"该需求已在运行"}, status_code=409)
        queue = db.list_queue()
        db.enqueue(pid)
        if any(row["state"] == "queued" for row in queue) or _occupied_slots(queue) >= QUEUE_LIMIT:
            _QUEUE_WAKE.set()
            return JSONResponse({"ok":True, "queued":True, "queue_state":"queued"}, status_code=202)
        db.set_queue_state(pid, "queued", "launching")
    return _start_queue_item(pid)


@app.post("/api/listing-queue")
def enqueue_listings(payload: dict):
    ids = payload.get("ids")
    if not isinstance(ids, list) or not ids or any(type(pid) is not int or pid < 1 for pid in ids):
        return JSONResponse({"ok":False, "msg":"请选择有效的需求编号"}, status_code=400)
    accepted, rejected = [], []
    with _QUEUE_GUARD:
        for pid in dict.fromkeys(ids):
            project = db.get_project(pid)
            problem = _queue_problem(project)
            if problem:
                rejected.append({"id":pid, "message":problem})
            elif project["status"] == "上架中":
                accepted.append({"id":pid, "state":"running"})
            else:
                accepted.append({"id":pid, "state":db.enqueue(pid)["state"]})
    _QUEUE_WAKE.set()
    return JSONResponse({"ok":bool(accepted), "accepted":accepted, "rejected":rejected,
                         "msg":"没有可加入队列的需求" if not accepted else ""}, status_code=202 if accepted else 409)


def _failure_stage(project, lines, boot):
    stage = _run_progress(project, lines=lines, boot=boot)["stage"].removesuffix(" · 中断")
    return stage if stage and stage != "中断" else "启动上架脚本"


@lru_cache(maxsize=256)
def _old_failure_stage(pid, style, queue_id, changed_at):
    # Older records did not store a stage. Read the matching immutable log only once.
    project = {"id":pid, "style_no":style}
    log, boot = _run_files(project, {"id":queue_id})
    lines = _log_lines(log)
    if not lines or any("PUBLISH_CONFIRMED " in ln for ln in lines):
        return "启动与资料校验"
    return _failure_stage(project, lines, boot)


def _queue_issue(row):
    state = row["state"]
    message = _issue_text(row.get("message"))
    stage = row.get("stage")
    if state == "review":
        stage = stage or "等待平台确认"
        message = message or "已进入发布步骤，未收到平台成功回执。"
    else:
        stage = stage or _old_failure_stage(row["project_id"], row.get("style_no"), row["id"], row["changed_at"])
        message = message or "上架脚本已退出，未收到完成信息。"
    return {"project_id":row["project_id"], "state":state, "message":message, "stage":stage,
            "project_status":row.get("project_status")}


@app.get("/api/listing-queue")
def listing_queue():
    rows = db.list_queue()
    issues = []
    for row in rows:
        if row["state"] in {"failed", "review"}:
            issue = _queue_issue(row)
            row.update(issue)
            issues.append(issue)
    count = sum(row["state"] == "queued" for row in rows)
    active = [row for row in rows if row["state"] in _ACTIVE_QUEUE]
    completed = sorted((row for row in rows if row["state"] not in _ACTIVE_QUEUE),
                       key=lambda row:row["changed_at"], reverse=True)
    recent = completed[:12]
    older = [{key:row[key] for key in ("project_id","state","project_status","message")}
             for row in completed[12:] if row["state"] not in {"failed","review"}]
    for row in active:
        if row["state"] == "running":
            project = db.get_project(row["project_id"])
            if project:
                row["progress"] = _run_progress(project)
    active_ids = {row["project_id"] for row in active}
    for project in db.list_projects(status="上架中"):
        if project["id"] not in active_ids:
            active.append({"project_id":project["id"], "stall":project["stall"], "style_no":project["style_no"],
                           "state":"running", "message":"", "progress":_run_progress(project)})
    return {"ok":True, "limit":QUEUE_LIMIT, "queued":count, "running":_occupied_slots(rows),
            "items":active + recent, "issues":issues, "older":older}


def _launch_locked(pid):
    p = db.get_project(pid)
    if not p:
        return JSONResponse({"ok": False, "msg": "项目不存在"}, status_code=404)
    if _materials_in_progress(p):
        return JSONResponse({"ok": False, "msg": "资料正在生成，请等表格完成后再发布"}, status_code=409)
    if any(other["id"] != pid and (other["stall"], other["style_no"]) == (p["stall"], p["style_no"])
           for other in db.list_projects(status="上架中")):
        return JSONResponse({"ok": False, "msg": "同款商品已有其他需求在处理"}, status_code=409)
    try:
        rules.validate_material_source(p)
        manifest.validate_cached_category(p)
    except ValueError as exc:
        return JSONResponse({"ok":False, "msg":str(exc)}, status_code=400)
    p = _enrich(p)
    st = db.get_settings()
    stem = f"{p['stall']}-{p['style_no']}"

    try:
        if runner.is_running(pid):
            return JSONResponse({"ok": False, "msg": "本工作台的该项目已有上架任务在运行"}, status_code=409)
    except Exception as exc:
        return JSONResponse({"ok": False, "msg": str(exc)}, status_code=500)

    xlsx = os.path.join(config.project_dir(pid), f"{stem}-\u4ef7\u683c\u5e93\u5b58\u5546\u54c1\u7f16\u7801\u8868.xlsx")
    if not os.path.exists(xlsx):
        return JSONResponse({"ok": False, "msg": "\u8fd8\u6ca1\u751f\u6210\u4ef7\u683c\u5e93\u5b58\u5546\u54c1\u7f16\u7801\u8868\uff0c\u8bf7\u5148\u70b9\u300c\u4e00\u952e\u751f\u6210\u300d"}, status_code=400)
    if not os.path.exists(EGO_BROWSER):
        return JSONResponse({"ok": False, "msg": f"\u627e\u4e0d\u5230 ego-browser\uff1a{EGO_BROWSER}"}, status_code=500)

    for kind, generate in (("size", _generate_size), ("spec", _generate_spec)):
        if _artifact(pid, kind)[0] is None:
            result = generate(pid)
            if result.status_code != 200:
                return result
    try:
        man, _ = manifest.build(p, st)
        man["queue_id"] = (db.queue_item(pid) or {}).get("id")
        if p["status"] in _PUBLISHED_STATES:
            man["previous_listing"] = {"status":p["status"], "product_id":p.get("product_id")}
        mpath, fill_json, size_json = job_inputs.prepare(p, man)
        plan = runner.prepare(man, mpath, fill_json, size_json)
    except (ValueError, OSError) as exc:
        return JSONResponse({"ok": False, "msg": "任务资料校验失败：" + str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"ok": False, "msg": "准备任务失败：" + str(exc)}, status_code=500)
    KILLED.pop(pid, None)
    try:
        runner.start(plan)
    except Exception as exc:
        return JSONResponse({"ok": False, "msg": "启动异常：" + str(exc)}, status_code=500)
    task = plan["task"]
    logf = plan["log"]
    boot_log = plan["boot_log"]

    db.set_status(pid, "上架中")
    return JSONResponse({"ok": True, "task": task, "manifest": str(mpath), "log": logf,
                         "boot_log": boot_log,
                         "src": man["src"], "colors": len(man["colors"]), "sizes": len(man["sizes"])})


@app.post("/p/{pid}/detail-batch-test")
def start_detail_test(pid: int, request: Request, payload: dict):
    if (request.headers.get("origin", str(request.base_url).rstrip("/")) != str(request.base_url).rstrip("/")
            or payload.get("confirm") != "upload-images-only" or payload.get("project_id") != pid):
        return JSONResponse({"ok":False, "msg":"请从本款详情页确认测试"}, status_code=400)
    if not detail_trial.START_LOCK.acquire(blocking=False):
        return JSONResponse({"ok":False, "msg":"正在启动其他测试，请稍后再试"}, status_code=409)
    try:
        project = db.get_project(pid)
        if not project:
            return JSONResponse({"ok":False, "msg":"需求不存在"}, status_code=404)
        if (project["stall"], project["style_no"], project["path_norm"]) != (
                payload.get("stall"), payload.get("style_no"), payload.get("path")):
            raise ValueError("需求已修改，请刷新后重新核对测试素材")
        if project["status"] == "上架中" or (db.queue_item(pid) or {}).get("state") in _ACTIVE_QUEUE:
            raise ValueError("该款正在排队或上架，请等本次上架结束后再测试")
        rules.validate_material_source(project)
        detail_trial.start(project, db.get_settings().get("browser_profile") or "Profile 1", payload.get("count"))
        return JSONResponse({"ok":True}, status_code=202)
    except Exception as exc:
        return JSONResponse({"ok":False, "msg":str(exc)[:300]}, status_code=409)
    finally:
        detail_trial.START_LOCK.release()


@app.get("/p/{pid}/detail-batch-test")
def read_detail_test(pid: int):
    if not db.get_project(pid):
        return JSONResponse({"ok":False, "msg":"需求不存在"}, status_code=404)
    try:
        return JSONResponse({"ok":True, **detail_trial.status(pid)}, headers={"Cache-Control":"no-store"})
    except Exception as exc:
        return JSONResponse({"ok":False, "msg":str(exc)[:300]}, status_code=409)


@app.get("/p/{pid}/listing-logs")
def listing_logs(pid: int, run: str = ""):
    project = db.get_project(pid)
    if not project:
        return JSONResponse({"ok": False, "msg": "需求不存在"}, status_code=404)
    try:
        result = listing_history.get_logs(project, db.queue_item(pid) or {}, run, _run_failure, _run_progress)
    except LookupError:
        return JSONResponse({"ok": False, "msg": "未找到该需求的这次上架记录"}, status_code=404)
    return JSONResponse(result, headers={"Cache-Control":"no-store"})


@app.get("/p/{pid}/launch-log")
def launch_log(pid: int, tail: int = 80):
    p = db.get_project(pid)
    if not p:
        return JSONResponse({"ok": False, "msg": "\u9879\u76ee\u4e0d\u5b58\u5728"}, status_code=404)
    queued = db.queue_item(pid)
    if queued and (queued["state"] in {"queued", "launching"} or queued["stage"] == "启动与资料校验"):
        lines = [queued["message"]] if queued["message"] else []
        return JSONResponse({"ok":True, "exists":bool(lines), "lines":lines, "total":len(lines)})
    logf, boot = _run_files(p, queued)
    lines = _log_lines(logf)
    if queued and queued["state"] == "failed" and any("PUBLISH_CONFIRMED " in line for line in lines):
        # Preparation can fail before this attempt has written its own log.
        lines = []
    if not any("ABORT " in line for line in lines):
        failure = (queued["message"] if queued and queued["state"] == "failed" else "") or _run_failure(lines, boot)
        if failure:
            lines.append(f"任务中断：{failure}")
    return JSONResponse({"ok": True, "exists": bool((logf and logf.is_file()) or lines), "lines": lines[-tail:], "total": len(lines)})


@app.get("/p/{pid}/launch-status")
def launch_status(pid: int):
    p = db.get_project(pid)
    if not p:
        return JSONResponse({"ok": False}, status_code=404)
    return JSONResponse(_launch_report(p))


def _status_before_listing(queued):
    previous = (queued or {}).get("previous_status")
    return previous if previous in _PUBLISHED_STATES else "待上架"


def _publication(lines):
    outcome = next((line.split("PUBLISH_CONFIRMED ", 1)[1] for line in reversed(lines)
                    if "PUBLISH_CONFIRMED " in line), None)
    try:
        receipt = json.loads(outcome) if outcome else None
    except ValueError:
        receipt = None
    if isinstance(receipt, dict) and receipt.get("productId") is not None:
        product_id = receipt["productId"]
        if not isinstance(product_id, str) or not re.fullmatch(r"[0-9]{8,26}", product_id):
            receipt["productId"] = None
    submitted = outcome is not None or any("已点击发布商品" in ln or "准备点击发布商品" in ln for ln in lines)
    return (receipt if isinstance(receipt, dict) and receipt else None), submitted


def _bound_publication_log(project, queued):
    """Use the task's frozen manifest, even if registration was edited later."""
    pid = project["id"]
    record = config.RUNTIME_DIR / f"job-{pid}.json"
    try:
        plan = json.loads(record.read_text(encoding="utf-8"))
        task_name = plan["task"]
        if (plan["project_id"] != pid or plan["queue_id"] != queued["id"] or
                not task_name.startswith(f"{config.TASK_PREFIX}{pid}-") or Path(task_name).name != task_name):
            return None, None
        job_root = (config.RUNTIME_DIR / "jobs").resolve()
        directory = (job_root / task_name).resolve()
        path = Path(plan["manifest"]).resolve()
        log = Path(plan["log"]).resolve()
        if directory.parent != job_root or path.parent != directory or log != directory / "run.log":
            return None, None
        job = json.loads(path.read_text(encoding="utf-8-sig"))
        if (job["id"] != pid or job["task_name"] != task_name or job["queue_id"] != queued["id"] or
                job["stall"] != project["stall"] or job["style_no"] != project["style_no"]):
            return None, None
        return log, job["item_no"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None, None


def _reconcile_publication(project, queued):
    with _QUEUE_GUARD:
        log, item_no = _bound_publication_log(project, queued)
        receipt, _ = _publication(_log_lines(log))
        if (receipt and item_no and receipt.get("itemNo") == item_no and receipt.get("productId") and
                receipt.get("evidence") in {"商品发布成功", "发布提交成功", "商品提交成功", "商品已提交审核", "发布成功"}):
            return db.reconcile_listing_id(project["id"], queued["id"], queued["state"], receipt["productId"])
    return False


def _launch_report(p):
    pid = p["id"]
    queued = db.queue_item(pid)
    queue_state = queued["state"] if queued else None
    if queue_state in {"queued", "launching"} and p.get("status") != "上架中":
        return {"ok":True, "running":False, "queued":True, "queue_state":queue_state,
                "status":"排队中" if queue_state == "queued" else "启动中", "done":False, "failed":False}
    logf, boot = _run_files(p, queued)
    try:
        running = p.get("status") == "上架中" and runner.is_running(pid)
    except Exception:
        running = p.get("status") == "上架中"
    lines = _log_lines(logf)
    if queued and (queued["stage"] == "启动与资料校验" or queue_state == "canceled"):
        lines, boot = [], None
    last = lines[-1] if lines else ""
    receipt, submitted = _publication(lines)
    failure = _run_failure(lines, boot) if not running and not receipt else ""
    stage = _failure_stage(p, lines, boot) if not running and not receipt else ""
    status = p.get("status")
    product_id = p.get("product_id")
    record = config.RUNTIME_DIR / f"job-{pid}.json"
    if not running and status == "上架中" and not (failure or submitted) and record.is_file():
        # Start-ScheduledTask can return before the desktop process enters Running.
        running = time.time() - record.stat().st_mtime < 20
    if not running and status == "上架中":
        if isinstance(receipt, dict):
            status, terminal = "已发布（下架）", "published"
            product_id = receipt.get("productId") or None
        elif submitted:
            status, terminal, product_id = "发布待核对", "review", None
        else:
            status, terminal = _status_before_listing(queued), "failed"
        with _QUEUE_GUARD:
            current = db.get_project(pid)
            if current and current["status"] == "上架中" and _run_files(current, db.queue_item(pid))[0] == logf:
                db.set_status(pid, status, product_id)
                message = failure or {"failed":"脚本已退出，未收到发布确认",
                                      "review":"已进入发布步骤，未收到平台成功回执。"}.get(terminal, "")
                db.set_queue_state(pid, ("running", "launching"), terminal, message, stage=stage)
                queue_state = terminal if queued else None
                failure = message
                if queued:
                    queued.update(state=terminal, message=message, stage=stage)
                _QUEUE_WAKE.set()
            elif current:
                return _launch_report(current) if current["status"] != "上架中" else {
                    "ok":True, "running":True, "status":"上架中", "queue_state":"running",
                    "error":"", "stage":"", "failed":False, "done":False}
    if not running and queue_state in {"failed", "canceled", "review"}:
        receipt = None
        if queue_state == "canceled":
            failure, stage = "", ""
        elif queued:
            issue = _queue_issue({**queued, "style_no":p["style_no"]})
            failure, stage = issue["message"], issue["stage"]
    elif not running and queue_state == "published":
        failure, stage = "", ""
    h = _run_health({**p, "status": status})
    return {"ok": True, "running": running, "done": isinstance(receipt, dict) and not running,
                         "failed": bool(failure) and not running and queue_state != "review" and
                                   (queue_state == "failed" or status != "发布待核对"),
                         "error": failure, "stage": stage if failure else "", "last": last,
                         "age": h.get("age"), "state": h.get("state"), "killed": pid in KILLED,
                         "status": status, "product_id": product_id, "queue_state":queue_state}


@app.post("/api/llm-test")
def api_llm_test():
    st = db.get_settings()
    if not (st.get("llm_base") and st.get("llm_key") and st.get("llm_model")):
        return {"ok": False, "msg": "还没填全 Base URL / API Key / 模型"}
    import urllib.request, json as _j
    base = st["llm_base"].rstrip("/")
    try:
        req = urllib.request.Request(f"{base}/models", method="GET")
        req.add_header("Authorization", f"Bearer {st['llm_key']}")
        with llm.open_url(req, timeout=20) as r:
            d = _j.loads(r.read().decode())
        ids = [m.get("id") for m in d.get("data", [])][:10]
        return {"ok": True, "msg": "连接成功", "models": ids,
                "current": st["llm_model"], "in_list": st["llm_model"] in [m.get("id") for m in d.get("data", [])]}
    except Exception as e:
        return {"ok": False, "msg": f"连接失败：{e}"}




# ---------------- 上架看门狗（2026-12-13 厅长口径） ----------------
STUCK_KILL_SEC = 600      # 上架中但日志 10 分钟没输出 → 自动终止，让批量继续下一款
KILLED = {}               # 需求编号 -> 时间戳


def _interrupted_outcome(project, queued, terminal):
    log, _ = _run_files(project, queued)
    receipt, submitted = _publication(_log_lines(log))
    if receipt:
        return "已发布（下架）", "published", receipt.get("productId") or None
    if submitted:
        return "发布待核对", "review", None
    return _status_before_listing(queued), terminal, project.get("product_id")


def _kill_stuck(p):
    """Stop only the current checkout's recorded process tree."""
    runner.stop(p["id"])


def _recover_queue():
    with _QUEUE_GUARD:
        for row in db.list_queue():
            if row["state"] != "launching" or row["changed_at"] >= _PROCESS_STARTED:
                continue
            pid = row["project_id"]
            project = db.get_project(pid)
            if not project:
                db.set_queue_state(pid, "launching", "failed", "需求已删除")
                continue
            record = config.RUNTIME_DIR / f"job-{pid}.json"
            _, boot = _run_files(project)
            has_started = record.is_file() and record.stat().st_mtime >= row["changed_at"] and boot and boot.is_file()
            if project["status"] == "上架中" or has_started or runner.is_running(pid):
                db.set_status(pid, "上架中")
                db.set_queue_state(pid, "launching", "running")
            else:
                db.set_queue_state(pid, "launching", "queued")


def _reserve_pending():
    with _QUEUE_GUARD:
        rows = db.list_queue()
        free = max(0, QUEUE_LIMIT - _occupied_slots(rows))
        reserved = []
        for row in rows:
            if row["state"] != "queued" or len(reserved) >= free:
                continue
            pid = row["project_id"]
            project = db.get_project(pid)
            if project and _materials_in_progress(project):
                continue
            problem = _queue_problem(project)
            if problem:
                db.set_queue_state(pid, "queued", "failed", problem)
            elif db.set_queue_state(pid, "queued", "launching"):
                reserved.append(pid)
        return reserved


def _watchdog_tick():
    for project in db.list_projects(status="上架中"):
        pid = project["id"]
        log = _run_files(project)[0]
        report = _launch_report(project)
        if not report["running"] or (report["age"] or 0) <= STUCK_KILL_SEC:
            continue
        with _QUEUE_GUARD:
            current = db.get_project(pid)
            if not current or current["status"] != "上架中" or _run_files(current)[0] != log:
                continue
            _kill_stuck(current)
            status, terminal, product_id = _interrupted_outcome(current, db.queue_item(pid), "failed")
            db.set_status(pid, status, product_id)
            if terminal == "published":
                db.set_queue_state(pid, ("running", "launching"), terminal)
            else:
                KILLED[pid] = time.time()
                db.set_queue_state(pid, ("running", "launching"), terminal,
                                   f"连续 {STUCK_KILL_SEC // 60} 分钟没有新日志，已停止上架脚本。",
                                   stage=_failure_stage(current, _log_lines(log), None))
    for row in db.list_queue():
        if row["state"] in {"review", "published"} and not row["product_id"]:
            project = db.get_project(row["project_id"])
            if project:
                _reconcile_publication(project, row)
            continue
        if row["state"] != "running" or row["project_status"] == "上架中":
            continue
        status = row["project_status"]
        state = {"已发布（下架）":"published", "发布待核对":"review"}.get(status, "failed")
        db.set_queue_state(row["project_id"], "running", state, "脚本已退出" if state == "failed" else "")
    return _reserve_pending()


def _watchdog_loop():
    import logging
    logger = logging.getLogger(__name__)
    while True:
        _QUEUE_WAKE.wait(4)
        _QUEUE_WAKE.clear()
        try:
            _recover_queue()
            for pid in _watchdog_tick():
                threading.Thread(target=_start_queue_item, args=(pid,), daemon=True).start()
        except Exception:
            logger.exception("处理上架队列失败")
        try:
            for job in db.reserve_material_jobs(MATERIAL_LIMIT):
                threading.Thread(target=_run_material_job, args=(job,), daemon=True).start()
        except Exception:
            logger.exception("处理资料生成队列失败")


if config.ENABLE_WATCHDOG:
    db.recover_material_jobs()
    threading.Thread(target=_watchdog_loop, daemon=True).start()

# ---------------- 上架信息表 / 日志 / 状态 / 导出 ----------------
@app.post("/p/{pid}/stop-launch")
def stop_launch(pid: int):
    with _QUEUE_GUARD:
        return _stop_launch_locked(pid)


def _stop_launch_locked(pid):
    """停止上架（2026-12-16 厅长口径）：中断上架脚本/浏览器任务 + 退出上架状态（上架中 → 待上架）。"""
    import time as _t
    p = db.get_project(pid)
    if not p:
        return JSONResponse({"ok": False, "msg": "\u9879\u76ee\u4e0d\u5b58\u5728"}, status_code=404)
    if db.set_queue_state(pid, "queued", "canceled", "已取消排队"):
        _QUEUE_WAKE.set()
        return JSONResponse({"ok":True, "msg":"已取消排队", "status":p["status"]})
    item = db.queue_item(pid)
    if item and item["state"] == "launching":
        return JSONResponse({"ok":False, "msg":"任务正在启动，请在启动完成后停止"}, status_code=409)
    if p["status"] != "上架中":
        return JSONResponse({"ok":True, "msg":"该任务已结束", "status":p["status"]})
    try:
        _kill_stuck(p)
    except Exception as exc:
        return JSONResponse({"ok": False, "msg": "停止失败：" + str(exc)}, status_code=500)
    status, terminal, product_id = _interrupted_outcome(p, item, "canceled")
    db.set_status(pid, status, product_id)
    db.set_queue_state(pid, "running", terminal, "" if terminal == "published" else "已停止上架")
    _QUEUE_WAKE.set()
    if terminal == "published":
        return JSONResponse({"ok":True, "msg":"停止前已收到发布成功回执", "status":status})
    KILLED[p["id"]] = _t.time()
    try:
        lf, _ = _run_files(p)
        with open(lf, "a", encoding="utf-8") as f:
            f.write(_t.strftime("%H:%M:%S") + " [STOP] 用户手动停止上架\n")
        with open(os.path.join(OUT_DIR, "watchdog.log"), "a", encoding="utf-8") as f:
            f.write(_t.strftime("%Y-%m-%d %H:%M:%S") + "  手动停止 " + p["stall"] + "-" + p["style_no"] + " → 待上架\n")
    except Exception:
        pass
    return JSONResponse({"ok": True, "msg": "\u5df2\u505c\u6b62\u4e0a\u67b6", "status": db.get_project(pid).get("status")})


@app.get("/sheet")
def sheet_page(request: Request, pid: int = 0):
    """全量 SKU 台账：一行一个 SKU，加绒在前。"""
    projs = db.list_projects()
    rows, total_stock, fleece_rows = [], 0, 0
    for p in projs:
        if pid and p["id"] != pid:
            continue
        try:
            skus = _display_skus(p)
        except Exception:
            skus = []
        for s in skus:
            rows.append({"pid": p["id"], "stall": p["stall"], "style_no": p["style_no"], **s})
            total_stock += int(s.get("stock") or 0)
            fleece_rows += 1 if s.get("fleece") else 0
    return tpl.TemplateResponse(request, "sheet.html", {
        "request": request, "rows": rows, "projects": projs, "pid": pid,
        "total_rows": len(rows), "total_projects": len({r["pid"] for r in rows}),
        "fleece_rows": fleece_rows, "total_stock": total_stock,
    })


@app.get("/logs")
def logs_page(request: Request, f: str = "", tail: int = 300):
    files = []
    for name in sorted(os.listdir(OUT_DIR)):
        if name.endswith(".log"):
            fp = os.path.join(OUT_DIR, name)
            files.append({"name": name, "kb": max(1, round(os.path.getsize(fp) / 1024))})
    names = [x["name"] for x in files]
    cur = f if f in names else (names[0] if names else "")
    lines = []
    if cur:
        fp = os.path.join(OUT_DIR, cur)
        try:
            with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                lines = [x.rstrip("\n") for x in fh.readlines()[-max(20, min(tail, 2000)):]]
        except Exception as e:
            lines = [f"读取失败：{e}"]
    return tpl.TemplateResponse(request, "logs.html", {
        "request": request, "files": files, "cur": cur, "lines": lines,
    })


@app.get("/status")
def status_page(request: Request):
    st = db.get_settings()
    projs = []
    for p in db.list_projects():
        try:
            sku = len(rules.expand_sku(p))
        except Exception:
            sku = 0
        projs.append({**p, "sku": sku})
    try:
        size_kb = round(os.path.getsize(db.DB_PATH) / 1024)
    except Exception:
        size_kb = 0
    return tpl.TemplateResponse(request, "status.html", {
        "request": request, "projects": projs,
        "db": {"projects": len(projs), "size_kb": size_kb},
        "llm": {"ok": bool(st.get("llm_key")), "model": st.get("llm_model") or "",
                "base": st.get("llm_base") or ""},
        "port": config.PORT,
        "env": {"python": __import__("platform").python_version(),
                "host": f"{config.HOST}:{config.PORT}", "cwd": str(config.ROOT), "data": OUT_DIR},
    })


@app.get("/export.csv")
def export_csv():
    """导出需求清单（Excel 可直接打开，带 BOM）。"""
    import csv
    import io
    from fastapi.responses import Response

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["需求编号", "档口", "款号", "前缀", "商家编码", "颜色", "编码总数",
                "成本-常规", "成本-加绒", "上架价-常规", "上架价-加绒",
                "信息表", "上架状态", "商品ID", "成品路径", "更新时间"])
    for raw in db.list_projects():
        p = _enrich(raw)
        w.writerow([
            p["id"], p["stall"], p["style_no"], p.get("pref") or "",
            f"{p['pref']}-{p['style_no']}" if p.get("pref") else "",
            " / ".join(c["name"] for c in p["colors"]),
            p["sku_count"], p.get("cost_normal") or "", p.get("cost_fleece") or "",
            p["price_normal"] or "", p["price_fleece"] or "",
            p.get("gen_status") or "", p["status"], p.get("product_id") or "", p["path_norm"],
            p.get("updated_at") or "",
        ])
    from urllib.parse import quote
    fn = quote("需求清单.csv")
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition":
                             f"attachment; filename=listing.csv; filename*=UTF-8''{fn}"})


# ---------------- 设置 ----------------
@app.get("/settings")
def settings_page(request: Request):
    return tpl.TemplateResponse(request, "settings.html", {"request": request, "s": db.get_settings()})


@app.post("/settings")
async def settings_save(request: Request):
    f = await request.form()
    db.set_settings({k: f.get(k, "") for k in ("llm_base", "llm_key", "llm_model", "stock", "stall_prefix_json", "browser_profile")})
    return RedirectResponse("/settings" + _embed(request), status_code=303)


@app.get("/api/settings")
def api_settings():
    s = db.get_settings()
    s["llm_key"] = "***" if s.get("llm_key") else ""
    return s


# ---------------- 方案 A：页面内脚本 ----------------
@app.get("/userscript/doudian-listing.user.js")
def userscript():
    """Tampermonkey 打开这个地址即弹安装；.user.js 结尾才会被识别。"""
    fp = os.path.join(HERE, "userscript", "doudian-listing.user.js")
    if not os.path.isfile(fp):
        return JSONResponse({"ok": False, "msg": "脚本不存在"}, status_code=404)
    return FileResponse(fp, media_type="text/javascript",
                        headers={"Content-Disposition": 'inline; filename="doudian-listing.user.js"'})
