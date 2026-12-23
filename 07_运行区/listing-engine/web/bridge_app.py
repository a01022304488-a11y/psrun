"""Loopback listing engine for the existing WorkBuddy listing page."""
import hmac
import json
import re
import threading
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse, JSONResponse

import app as listing
import baleno
import config
import db
import manifest
import material_preflight
import preview
import rules

app = listing.app
_lock = threading.Lock()
_secret = (config.ROOT / "private" / "bridge.token").read_text(encoding="ascii").strip()
if len(_secret) < 32:
    raise RuntimeError("WorkBuddy listing bridge token missing")


@app.middleware("http")
async def bridge_only(request, call_next):
    path = request.url.path
    if path == "/api/workspace" and request.method == "GET":
        return await call_next(request)
    if not path.startswith("/bridge/"):
        return JSONResponse({"detail": "请从 WorkBuddy 上架信息操作"}, status_code=404)
    if not hmac.compare_digest(request.headers.get("x-workbuddy-bridge", "").encode("utf-8"), _secret.encode("ascii")):
        return JSONResponse({"detail": "上架接口未授权"}, status_code=403)
    return await call_next(request)


def _cost(value, label, required):
    raw = str(value or "").strip()
    if not raw and not required:
        return None
    try:
        number = Decimal(raw)
        if number.is_finite() and 0 < number <= 999999 and number == number.quantize(Decimal("0.01")):
            if not any(low <= number <= high for low, high, _ in rules.TIERS):
                raise ValueError(f"{label} {number} 元未落在抖店定价表的区间内，请核对拿货价或定价表")
            return float(number)
    except InvalidOperation:
        pass
    raise ValueError(f"请在 WorkBuddy 填写有效的{label}（大于零，最多两位小数）")


def _parsed_directory(value):
    info = rules.parse_path(value)
    if not info or not info["stall"] or not re.match(r"^(?:[A-Za-z]:/|//[^/]+/[^/]+/)", info["path_norm"]):
        raise ValueError("请填写完整的成品目录路径")
    return info


@app.post("/bridge/parse")
def parse_directory(payload: dict):
    try:
        info = _parsed_directory(payload.get("path"))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    scan = rules.scan_dir(info["path_norm"])
    return {**info, "scan": scan,
            "colors": [{"name": color, "fleece": rules.guess_fleece(color)} for color in scan["colors"]]}


def _source_for(row):
    source = _parsed_directory(row.get("out_dir"))["path_norm"]
    stall, style = (str(row[k] or "").strip() for k in ("store", "style"))
    try:
        prefixes = json.loads(db.get_settings().get("stall_prefix_json") or "{}")
    except ValueError:
        prefixes = {}
    configured = prefixes.get(stall) if isinstance(prefixes, dict) else None
    pref = rules.dangkou_prefix(stall) or str(configured or "").strip().upper()
    if not pref:
        raise ValueError(f"无法识别档口「{stall}」的货号前缀，请先在上架设置补充映射")
    rules.validate_material_source({"path_norm": source, "stall": stall, "style_no": style, "pref": pref})
    return source, pref


def _inputs(row):
    need = str(row["need"])
    if not re.fullmatch(r"[1-9][0-9]{0,12}", need):
        raise ValueError("WorkBuddy 需求编号无效")
    lid = str(row["id"])
    if not re.fullmatch(r"[\w-]{1,80}", lid) or not re.fullmatch(r"[0-9a-f]{64}", row["fingerprint"]):
        raise ValueError("WorkBuddy 记录标识无效")
    stall, style = (str(row[k] or "").strip() for k in ("store", "style"))
    if not stall or not style or re.search(r'[\\/:*?"<>|\r\n]', stall + style):
        raise ValueError("档口或款号为空，或包含路径分隔符")
    category = row["category"]
    if category not in config.LISTING_CATEGORIES:
        raise ValueError("请在原需求填写可识别的商品品名或类目")
    names = list(dict.fromkeys(str(c).strip() for c in row["colors"] if str(c).strip()))
    if not names or any(re.search(r'[\\/:*?"<>|\r\n]', name) for name in names):
        raise ValueError("WorkBuddy 记录缺少有效的颜色")
    colors = [{"name": name, "fleece": rules.guess_fleece(name)} for name in names]
    normal = _cost(row["price_normal"], "常规拿货价", any(not c["fleece"] for c in colors))
    fleece = _cost(row["price_fleece"], "加绒拿货价", any(c["fleece"] for c in colors))
    code_type = "班尼路" if row["code"] == "班尼路" else "通用编码"
    goods = str(row["goods_code"] or "").strip()
    if code_type == "班尼路":
        baleno.style_codes(goods)
    elif goods and (len(goods) > 60 or re.search(r"\s", goods)):
        raise ValueError("通用商品编码最多 60 个字符，不能含空格")
    source, pref = _source_for(row)
    project = {
        "path_raw": source, "path_norm": source, "stall": stall, "style_no": style,
        "category": category, "pref": pref, "code_type": code_type,
        "baleno_style_code": goods if code_type == "班尼路" else "",
        "workbuddy_item_no": goods if code_type == "通用编码" else "",
        "cost_normal": normal, "cost_fleece": fleece,
        "sale_normal": None, "sale_fleece": None,
        "colors_json": json.dumps(colors, ensure_ascii=False),
    }
    if not Path(source).is_dir() or not (Path(source) / "790").is_dir():
        raise ValueError("成品目录或 790 详情图目录未找到")
    return int(need), lid, project


def _binding(source_id):
    with db.conn() as c:
        hit = c.execute("SELECT * FROM workbuddy_listing WHERE source_id=?", (source_id,)).fetchone()
        return dict(hit) if hit else None


def _previous_preflight(source_id):
    with db.conn() as c:
        row = c.execute("SELECT * FROM workbuddy_preflight WHERE source_id=?", (source_id,)).fetchone()
    return dict(row) if row else {}


def _recognized_detail_names(source_id, source):
    binding = _binding(source_id)
    project = db.get_project(binding["project_id"]) if binding else None
    if not project or Path(project["path_norm"]) != Path(source):
        return []
    meta = manifest.material_recognition(project, config.project_dir(project["id"])).get("_meta") or {}
    return [entry["file"] for entry in (meta.get("images") or []) if isinstance(entry, dict)
            and entry.get("kind") == "detail" and isinstance(entry.get("file"), str)
            and Path(entry["file"]).name == entry["file"]]


def _check_listing_materials(row):
    source_id = str(row["id"])
    fingerprint = row["material_fingerprint"]
    if not re.fullmatch(r"[\w-]{1,80}", source_id) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ValueError("WorkBuddy 素材记录标识无效")
    colors = list(dict.fromkeys(str(c).strip() for c in row["colors"] if str(c).strip()))
    source = ""
    expected = []
    try:
        source, _ = _source_for(row)
        previous = _previous_preflight(source_id)
        baseline = json.loads(previous["expected_detail"]) if previous and Path(previous["source_path"]) == Path(source) else []
        expected = _recognized_detail_names(source_id, source) or baseline
        report = material_preflight.check(source, colors, expected)
        scanned = report.pop("detail_names")
        if report["ok"]:
            expected = scanned
    except (ValueError, OSError) as exc:
        report = {"ok": False, "issues": [{"group": "成品目录", "message": str(exc)}]}
    report["checked_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    with db.conn() as c:
        c.execute("""INSERT INTO workbuddy_preflight
                     (source_id, source_path, fingerprint, expected_detail, report_json) VALUES(?,?,?,?,?)
                     ON CONFLICT(source_id) DO UPDATE SET source_path=excluded.source_path,
                     fingerprint=excluded.fingerprint, expected_detail=excluded.expected_detail,
                     report_json=excluded.report_json""",
                  (source_id, source, fingerprint, json.dumps(expected, ensure_ascii=False),
                   json.dumps(report, ensure_ascii=False)))
    return report


def _prepare(row, action):
    if row.get("status") == "暂缓" and action == "queue":
        raise ValueError("记录已标记暂缓，请先在 WorkBuddy 更改状态")
    pid, lid, data = _inputs(row)
    fingerprint = row["fingerprint"]
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        link = c.execute("SELECT * FROM workbuddy_listing WHERE need=? OR source_id=?", (str(pid), lid)).fetchone()
        project = c.execute("SELECT * FROM project WHERE id=?", (pid,)).fetchone()
        if link and (link["source_id"] != lid or link["project_id"] != pid):
            raise ValueError("WorkBuddy 需求已关联另一条上架记录")
        if project and (not link or any(project[key] != data[key] for key in ("stall", "style_no"))):
            raise ValueError("需求对应的档口或款号已经变更，请核对原记录")
        if action == "queue":
            if not link or link["fingerprint"] != fingerprint or project["gen_status"] != "已生成":
                raise ValueError("请先使用当前上架信息生成资料")
            if any(project[key] != data[key] for key in ("cost_normal", "cost_fleece", "sale_normal", "sale_fleece")):
                raise ValueError("现有价格表未按定价表换算拿货价，请先重新生成资料")
            if rules.project_item_no(dict(project)) != rules.project_item_no(data):
                raise ValueError("上架资料使用旧货号，请先按正确的档口前缀重新生成资料")
            queue = c.execute("SELECT state FROM listing_queue WHERE project_id=?", (pid,)).fetchone()
            if queue and queue["state"] == "review":
                raise ValueError("上次发布结果待核对，请先在抖店确认，避免重复发布")
            return pid
        if project:
            active = c.execute("SELECT 1 FROM listing_queue WHERE project_id=? AND state IN ('queued','launching','running')", (pid,)).fetchone()
            if active or project["status"] == "上架中" or project["gen_status"] == "生成中":
                raise ValueError("这条记录正在生成资料或上架")
        names = list(data)
        if not project:
            c.execute("INSERT INTO project (id," + ",".join(names) + ") VALUES (" +
                      ",".join("?" for _ in range(len(names) + 1)) + ")", (pid, *data.values()))
            c.execute("INSERT INTO workbuddy_listing VALUES (?,?,?,?)", (lid, str(pid), pid, fingerprint))
        else:
            c.execute("UPDATE project SET " + ",".join(f"{key}=?" for key in names) +
                      ",gen_status='待生成' WHERE id=?", (*data.values(), pid))
            c.execute("UPDATE workbuddy_listing SET fingerprint=? WHERE source_id=?", (fingerprint, lid))
    return pid


@app.post("/bridge/actions/{action}")
def action_rows(action: str, payload: dict):
    rows = payload.get("rows")
    if action not in {"generate", "queue", "preflight"} or not isinstance(rows, list) or not 1 <= len(rows) <= 200:
        raise HTTPException(400, "请选择有效的上架记录")
    accepted, rejected = [], []
    with _lock:
        for row in rows:
            lid = str(row.get("id", "")) if isinstance(row, dict) else ""
            try:
                if action in {"queue", "preflight"}:
                    report = _check_listing_materials(row)
                    if not report["ok"]:
                        rejected.append({"id": lid, "preflight_failed": True,
                                         "message": "素材预检未通过，请查看该款详情"})
                        continue
                    if action == "preflight":
                        accepted.append(lid)
                        continue
                pid = _prepare(row, action)
                response = (listing.enqueue_materials({"ids": [pid]}) if action == "generate"
                            else listing.enqueue_listings({"ids": [pid]}))
                result = json.loads(response.body)
                if not result["ok"]:
                    raise ValueError(next((x["message"] for x in result.get("rejected", [])), result.get("msg")))
                accepted.append(lid)
            except (KeyError, ValueError, TypeError, OSError) as exc:
                rejected.append({"id": lid, "message": str(exc)[:250]})
    return {"accepted": accepted, "rejected": rejected}


def _summary(row):
    value = dict(row)
    if value.pop("legacy_prices"):
        value["fingerprint"] = None
    if value["queue_state"] == "published" and not value["product_id"]:
        value["status"] = "已发布（下架）"
    return value


def _summaries(source_id=None):
    with db.conn() as c:
        sql = """SELECT b.source_id, b.fingerprint, p.id, p.gen_status, p.status, p.product_id,
                        (p.sale_normal IS NOT NULL OR p.sale_fleece IS NOT NULL) AS legacy_prices,
                        q.state AS queue_state, q.message AS queue_error, q.stage AS stage,
                        m.step AS material_step, m.message AS material_error
                 FROM workbuddy_listing b JOIN project p ON b.project_id=p.id
                 LEFT JOIN listing_queue q ON p.id=q.project_id
                 LEFT JOIN material_job m ON m.id=(SELECT MAX(j.id) FROM material_job j WHERE j.project_id=p.id)"""
        return [_summary(r) for r in c.execute(sql + (" WHERE b.source_id=?" if source_id else ""),
                                                (source_id,) if source_id else ())]


@app.get("/bridge/summaries")
def summaries():
    return {"items": {row["source_id"]: row for row in _summaries()}}


@app.get("/bridge/details/{source_id}")
def detail(source_id: str, run: str = ""):
    rows = _summaries(source_id)
    checked = _previous_preflight(source_id)
    preflight = {**json.loads(checked["report_json"]), "fingerprint": checked["fingerprint"]} if checked else None
    if not rows:
        return {"summary": None, "artifacts": [], "logs": {"runs": [], "lines": []}, "preflight": preflight}
    item = rows[0]
    pid = item["id"]
    artifacts = []
    for kind in (*listing.KINDS, "recognition"):
        path, label = _file(pid, kind)
        if path:
            artifacts.append({"kind":kind, "label":label, "name":path.name, "size":path.stat().st_size})
    log_response = listing.listing_logs(pid, run)
    if log_response.status_code != 200:
        return log_response
    return {"summary": item, "artifacts": artifacts, "logs": json.loads(log_response.body), "preflight": preflight}


def _file(pid, kind):
    if kind == "recognition":
        p = db.get_project(pid)
        src = config.project_dir(pid) / f"{p['stall']}-{p['style_no']}-llm.json"
        return src if src.is_file() else None, "识图原始结果"
    path, label = listing._artifact(pid, kind)
    return Path(path) if path else None, label


@app.get("/bridge/artifacts/{source_id}/{kind}")
def artifact(source_id: str, kind: str, view: bool = False):
    binding = _binding(source_id)
    if not binding:
        raise HTTPException(404, "本款尚未生成资料")
    path, label = _file(binding["project_id"], kind)
    if not path or not path.resolve().is_relative_to(config.project_dir(binding["project_id"])):
        raise HTTPException(404, "本款资料不存在")
    if not view:
        return FileResponse(path, filename=path.name)
    if path.suffix.lower() == ".xlsx":
        return {"name": path.name, "label": label, "sheets": preview.xlsx_sheets(path)}
    return {"name":path.name, "label":label, "text":path.read_text(encoding="utf-8")[:250000]}
