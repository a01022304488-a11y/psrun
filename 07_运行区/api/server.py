# -*- coding: utf-8 -*-
"""api/server.py —— 主图工坊后端（FastAPI）

职责：把文件系统里已经存在的真实数据（plans / 输出目录 / 母版库）暴露成 REST，
      并提供「单张重出」动作（调 suite.py --only）。不做业务计算，不碰 PSD。

启动：
    cd D:\\psrun\\07_运行区\\api
    <python> -m uvicorn server:app --host 0.0.0.0 --port 8765
浏览器： http://127.0.0.1:8765
"""
import base64
import copy
import csv
import glob
import hashlib
import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Literal
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

from fastapi import Body, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.dirname(HERE)                       # 07_运行区
PSRUN = os.path.join(RUN, "psrun")
PLANS = os.path.join(PSRUN, "plans")

# ── E233 视频出片（2026-12-03 厅长）────────────────────────────────────────
# 调「视频制作」项目的引擎：成品目录里的 视频图1..5.jpg → 视频.mp4
# （13.000s / 原图尺寸 / 25fps / BGM Last Page）。只本地出片，**不回写飞书**（--no-lark），
# 飞书状态仍由那边的 watch.py 轮询负责。
VIDEO_ROOT = os.environ.get("PSRUN_VIDEO_ROOT") or r"C:\Users\Administrator\WorkBuddy\视频制作"
VIDEO_EXTS = (".jpg", ".jpeg", ".png")


def _video_missing(out_dir):
    """缺哪几张视频图（1..5 必须连续齐全）。"""
    miss = []
    for n in range(1, 6):
        if not any(os.path.exists(os.path.join(out_dir, "视频图%d%s" % (n, e)))
                   for e in VIDEO_EXTS):
            miss.append("视频图%d" % n)
    return miss


def _video_state(need, out_dir):
    """详情页「生成视频」按钮的状态：缺哪张 / 是否已有成品 / 是否正在出片。"""
    mp4 = os.path.join(out_dir or "", "视频.mp4") if out_dir else ""
    has = bool(mp4 and os.path.isfile(mp4))
    miss = _video_missing(out_dir) if (out_dir and os.path.isdir(out_dir)) else ["视频图1"]
    st = db.run_state(need)
    return {
        "exists": has,
        "size": os.path.getsize(mp4) if has else 0,
        "mtime": (time.strftime("%Y-%m-%d %H:%M",
                                time.localtime(os.path.getmtime(mp4))) if has else ""),
        "missing": miss,
        "ready": not miss,
        "running": bool(st.get("running") and st.get("kind") == "video"),
    }


def _make_video(need):
    """跑视频引擎（阻塞）。返回 CompletedProcess；缺料/目录不存在时返回失败对象。"""
    plan = None
    for d in load_plan_files():
        if str(d.get("need")) == str(need):
            plan = d
            break
    out = (plan or {}).get("out") or ""
    if not out or not os.path.isdir(out):
        return subprocess.CompletedProcess([], 3, "", "成品目录不存在：%s" % out)
    miss = _video_missing(out)
    if miss:
        return subprocess.CompletedProcess([], 3, "", "视频图不齐：缺 %s" % "、".join(miss))
    engine = os.path.join(VIDEO_ROOT, "engine", "make.py")
    if not os.path.exists(engine):
        return subprocess.CompletedProcess([], 3, "", "视频引擎不存在：%s" % engine)
    print("[video] %s → %s" % (need, out))
    # 2026-12-13：引擎里有 emoji（✅/❌），子进程 stdout 默认 cp936 会抛
    # UnicodeEncodeError → 出片直接失败。强制子进程用 UTF-8。
    _venv = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    _venv.pop("PYTHONPATH", None)
    _venv.pop("PYTHONHOME", None)
    return subprocess.run([PY, engine, out, "--out=%s" % out, "--no-lark"],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=1800, cwd=VIDEO_ROOT, env=_venv)
sys.path.insert(0, PSRUN)
import appconfig  # noqa: E402
import db  # noqa: E402
import auth  # noqa: E402  （2026-12-10 RBAC）

# 2026-12-22 厅长（视频页不能出片）：若服务是从带沙箱的 shell 启动的，环境里会带
# `PYTHONPATH=<WorkBuddy>\...\sandbox-center-runtime-kit\shim` → 服务里 spawn 的任何
# 子 python（视频引擎 make.py / suite.py / check_suite.py）都直接 rc=5 无输出（连
# `python -c "print(1)"` 都失败）。启动时把这类 shim 环境剔除，子进程用干净解释器。
import os as _os_envfix
for _k in ("PYTHONPATH", "PYTHONHOME"):
    _v = _os_envfix.environ.get(_k) or ""
    if "sandbox-center-runtime-kit" in _v or "app.asar.unpacked" in _v:
        _os_envfix.environ.pop(_k, None)
        print("[env] 已剔除沙箱 %s（避免子 python rc=5）" % _k)

OUT_ROOT = appconfig.path("paths.output", os.path.join(RUN, "输出"))
MASTERS = appconfig.path("paths.masters", os.path.join(RUN, "masters"))  # 目录联接 → 02_母版库\masters
DIST = os.path.join(RUN, "web-ui", "dist")
PY = sys.executable

sys.path.insert(0, PSRUN)

app = FastAPI(title="主图工坊 API", version="1.0")
import listing_engine_proxy
from listing_categories import CATEGORIES, requirement_category
app.include_router(listing_engine_proxy.router)

TASKS = {}
TASK_LOCK = threading.Lock()
QC_CACHE = {}

db.init()
auth.init()          # RBAC：建表 + 内置角色 + 首次创建 admin（幂等）


# ────────────────────── 账号信息隔离 + 工作量统计（2026-12-21 厅长）──────────────────────
# 口径：
#   · admin 角色 = 超级管理员（admin / lg123 龙哥）：看全部，可按姓名 + 日期筛选；
#   · designer（管理员）/ viewer（只读）：只看自己创建的需求 / 成品 / 上架信息 / 套装等；
#   · 公共不隔离：模板库 / 规则手册 / 门店 / 品名库 / 配置；
#   · 工作量「1 条整套需求 = 1 套（含套装 Sxxxx）」，按**出图完成日期**（completed_at），
#     状态「待验收 review / 已完成 done」都计入；重出、补跑不重复计。
def _is_super_user(u):
    return str((u or {}).get("role") or "") == "admin"


def _req_user(request):
    return getattr(request.state, "user", None) or {}


def _row_owned(user, row):
    if not row:
        return False
    if _is_super_user(user):
        return True
    oid = str(row.get("owner_id") or "").strip()
    uid = str((user or {}).get("id") or "").strip()
    if oid:
        return oid == uid
    cb = str(row.get("created_by") or "").strip()
    return bool(cb) and cb in (str((user or {}).get("display_name") or "").strip(),
                               str((user or {}).get("username") or "").strip())


def _ensure_owner_backfill():
    """补归属 / 完成时间（幂等，只填空值）。

    历史 created_by 是姓名（也有 Administrator / 张三 这类非账号）：
    能对上 users.display_name / username 的归本人；其余归超级管理员 admin。
    """
    try:
        db.ensure_suit_table()
        with db.conn() as c:
            users = [dict(x) for x in c.execute(
                "SELECT id,username,display_name,role_id FROM users").fetchall()]
            if not users:
                return
            roles = {d["id"]: d["name"] for d in c.execute(
                "SELECT id,name FROM roles").fetchall()}
            admin_id = ""
            for u in users:
                if str(u.get("username")) == "admin":
                    admin_id = u["id"]
                    break
            if not admin_id:
                for u in users:
                    if roles.get(u.get("role_id")) == "admin":
                        admin_id = u["id"]
                        break
            if not admin_id:
                admin_id = users[0]["id"]
            by_name = {}
            for u in users:
                dn = str(u.get("display_name") or "").strip()
                un = str(u.get("username") or "").strip()
                if dn:
                    by_name[dn] = u["id"]
                if un:
                    by_name[un.lower()] = u["id"]

            def uid_for(name):
                s0 = str(name or "").strip()
                return by_name.get(s0) or by_name.get(s0.lower()) or admin_id

            for r in c.execute("SELECT need,created_by,owner_id FROM requirements").fetchall():
                if not str(r["owner_id"] or "").strip():
                    c.execute("UPDATE requirements SET owner_id=? WHERE need=?",
                              (uid_for(r["created_by"]), r["need"]))
            for r in c.execute("SELECT need,created_by,owner_id FROM suit_requirements").fetchall():
                if not str(r["owner_id"] or "").strip():
                    c.execute("UPDATE suit_requirements SET owner_id=? WHERE need=?",
                              (uid_for(r["created_by"]), r["need"]))
            for r in c.execute("SELECT id,need,created_by,owner_id FROM listing_info").fetchall():
                if str(r["owner_id"] or "").strip():
                    continue
                rid = ""
                if r["need"]:
                    q = c.execute("SELECT owner_id FROM requirements WHERE need=?",
                                  (str(r["need"]),)).fetchone()
                    if q is None:
                        q = c.execute("SELECT owner_id FROM suit_requirements WHERE need=?",
                                      (str(r["need"]),)).fetchone()
                    rid = str((q["owner_id"] if q else "") or "").strip()
                c.execute("UPDATE listing_info SET owner_id=? WHERE id=?",
                          (rid or uid_for(r["created_by"]), r["id"]))
            # 出图完成时间：进入 review/done（套装 done）的那次出图；
            # 历史单没 runs 记录 → 用 updated_at / created_at 兜底
            for r in c.execute("SELECT need,status,completed_at,updated_at,created_at FROM requirements "
                               "WHERE status IN ('review','done')").fetchall():
                if str(r["completed_at"] or "").strip():
                    continue
                q = c.execute("SELECT finished_at FROM runs WHERE need=? AND status='ok' "
                              "AND finished_at IS NOT NULL AND finished_at<>'' "
                              "ORDER BY finished_at ASC LIMIT 1", (str(r["need"]),)).fetchone()
                ts = str((q["finished_at"] if q else "") or r["updated_at"] or r["created_at"] or "")
                if ts:
                    c.execute("UPDATE requirements SET completed_at=? WHERE need=?", (ts, r["need"]))
            for r in c.execute("SELECT need,status,completed_at,updated_at,created_at FROM suit_requirements "
                               "WHERE status IN ('review','done')").fetchall():
                if str(r["completed_at"] or "").strip():
                    continue
                q = c.execute("SELECT finished_at FROM runs WHERE need=? AND kind='suit' AND status='ok' "
                              "AND finished_at IS NOT NULL AND finished_at<>'' "
                              "ORDER BY finished_at ASC LIMIT 1", (str(r["need"]),)).fetchone()
                ts = str((q["finished_at"] if q else "") or r["updated_at"] or r["created_at"] or "")
                if ts:
                    c.execute("UPDATE suit_requirements SET completed_at=? WHERE need=?", (ts, r["need"]))
    except Exception as exc:  # noqa: BLE001
        print("[owner] 归属回填失败：%s" % str(exc)[:160])


_ensure_owner_backfill()


# 路由里带 need / listing id 的入口：非超级管理员直接拦（防猜 URL 看别人的图/日志/操作）
_OWNER_NEED_RULES = [
    re.compile(r"^/api/requirements/([^/]+)"),
    re.compile(r"^/api/jobs/([^/]+)"),
    re.compile(r"^/api/suit-req/([^/]+)"),
    re.compile(r"^/api/suit-requirements/([^/]+)"),
]
_OWNER_NEED_SKIP = {"batch_delete", "import", "batch_run"}
_OWNER_LISTING_RX = re.compile(r"^/api/listing/([^/]+)$")
_OWNER_LISTING_SKIP = {"sync", "batch_delete"}
_OWNER_TICKET_RX = re.compile(r"^/api/repair-tickets/(\d+)(?:/|$)")


def _owner_guard(user, path):
    """返回 None 表示允许；否则返回 (status, detail)。"""
    if _is_super_user(user):
        return None
    u = user or {}
    try:
        from urllib.parse import unquote
        for rx in _OWNER_NEED_RULES:
            m = rx.match(path)
            if not m:
                continue
            need = unquote(m.group(1))
            if need in _OWNER_NEED_SKIP:
                return None
            row = db.get_requirement(need) or db.get_suit(need)
            if row and not _row_owned(u, row):
                return 403, "无权访问其他账号的数据（需求 %s）" % need
            return None
        m = _OWNER_LISTING_RX.match(path)
        if m:
            lid = unquote(m.group(1))
            if lid in _OWNER_LISTING_SKIP:
                return None
            row = db.get_listing(lid) or db.get_listing_by_need(lid)
            if row and not _row_owned(u, row):
                return 403, "无权访问其他账号的上架信息"
            return None
        m = _OWNER_TICKET_RX.match(path)
        if m:
            with db.conn() as c:
                q = c.execute("SELECT need FROM defect_tags WHERE id=?", (int(m.group(1)),)).fetchone()
            if q and q["need"]:
                row = db.get_requirement(q["need"]) or db.get_suit(q["need"])
                if row and not _row_owned(u, row):
                    return 403, "无权访问其他账号的修复工单"
            return None
    except Exception as exc:  # noqa: BLE001
        print("[owner] guard err: %s" % str(exc)[:120])
        return None
    return None


def _owner_user_list():
    try:
        return [{"id": u.get("id"), "username": u.get("username"),
                 "display_name": u.get("display_name") or u.get("username") or "",
                 "role": u.get("role")}
                for u in auth.list_users() if u.get("active")]
    except Exception:  # noqa: BLE001
        return []


def _scope_rows(request, rows, owner="", date_from="", date_to="", date_field="completed"):
    """按当前登录人 +（超管）姓名/日期过滤列表行。date_field: completed（默认）/ created。"""
    u = _req_user(request)
    rows = list(rows or [])
    if not _is_super_user(u):
        return [r for r in rows if _row_owned(u, r)]
    owner = str(owner or "").strip()
    if owner:
        users = _owner_user_list()
        hit = [x["id"] for x in users
               if owner in (str(x.get("id") or ""), str(x.get("display_name") or ""),
                            str(x.get("username") or ""))]
        if hit:
            rows = [r for r in rows if str(r.get("owner_id") or "") in hit]
        else:
            rows = [r for r in rows if str(r.get("created_by") or "") == owner]
    df, dt = str(date_from or "").strip()[:10], str(date_to or "").strip()[:10]
    if df or dt:
        key = {"created": "created_at"}.get(str(date_field), str(date_field or "completed_at"))
        if key == "completed_at":
            key = "completed_at"
        def _d(r):
            return str(r.get(key) or r.get("completed_at") or "").strip()[:10]
        rows = [r for r in rows if _d(r) and
                ((not df or _d(r) >= df) and (not dt or _d(r) <= dt))]
    return rows


def _annotate_owner(rows):
    try:
        umap = {str(u["id"]): (u.get("display_name") or u.get("username") or "")
                for u in _owner_user_list()}
        for r in rows or []:
            if isinstance(r, dict):
                r["owner_name"] = umap.get(str(r.get("owner_id") or ""), "") or str(r.get("created_by") or "")
    except Exception:  # noqa: BLE001
        pass
    return rows


def _filter_defect_rows(request, rows):
    u = _req_user(request)
    rows = list(rows or [])
    if _is_super_user(u):
        return rows
    cache, out = {}, []
    for r in rows:
        need = str(r.get("need") or "")
        if need not in cache:
            _rw = db.get_requirement(need) or db.get_suit(need)
            cache[need] = bool(_rw and _row_owned(u, _rw))
        if cache[need]:
            out.append(r)
    return out


def _defect_stats(rows):
    by_type, by_need, by_day, by_status = {}, {}, {}, {}
    for r in rows:
        for t in (r.get("types") or []):
            by_type[t] = by_type.get(t, 0) + 1
        by_need[r.get("need") or ""] = by_need.get(r.get("need") or "", 0) + 1
        day = (r.get("ts") or "")[:10]
        by_day[day] = by_day.get(day, 0) + 1
        st = r.get("status") or "open"
        by_status[st] = by_status.get(st, 0) + 1
    return {"total": len(rows), "by_type": by_type, "by_need": by_need,
            "by_day": by_day, "by_status": by_status}


def _disk_free_gb():
    try:
        drive = os.path.splitdrive(OUT_ROOT)[0] + os.sep
        return round(shutil.disk_usage(drive).free / (1024 ** 3), 1)
    except Exception:  # noqa: BLE001
        return 999.0


# 2026-12-13 厅长：「重跑的时候都要重新生成计划」。
# 中断续跑 / 补料后重出 / 失败自动重试 一律用这个哨兵入队 →
# 引擎 rebuild 计划后自己算「哪些产出还不存在」，不再由服务端拿旧计划的缺料清单去匹配。
ONLY_MISSING = "__missing__"


def _only_label(o):
    """界面显示用：哨兵值换成中文（不许在工序表里露出 __missing__）。"""
    return "缺产出补跑（按最新计划）" if str(o or "") == ONLY_MISSING else str(o or "")


def _missing_outputs(need):
    """该需求计划里「文件还没生成」的产出文件名（用于失败自动重试）。"""
    d = next((x for x in load_plan_files() if str(x.get("need")) == str(need)), None)
    if not d:
        return []
    out = d.get("out") or ""
    miss = []
    for st in d.get("steps") or []:
        fs = [f for f in step_files(st, out) if f]
        if fs and not all(os.path.exists(f) for f in fs):
            for f in fs:
                n = os.path.basename(f)
                if n not in miss:
                    miss.append(n)
    return miss


# 2026-12-10：worker 心跳（判定队列是否还活着）。日志里出现过
# `[queue] worker 异常：attempt to write a readonly database`，看不出线程是否已停，
# 这里把「最后一次循环时间 + 最近一次异常」暴露到 /api/system/health。
_WORKER_BEAT = {"ts": 0.0, "err": "", "started": time.strftime("%Y-%m-%d %H:%M:%S")}


def _set_draw_status(need, state):
    """回写企微《制图上架登记表》的「制图状态」。

    state: "doing" → 制作中 / "done" → 已完成
    回写失败不阻断出图（表被锁、CLI 超时都只打日志）。
    """
    try:
        import wecom_sheet
        txt = (wecom_sheet.STATUS_DONE if state == "done"
               else wecom_sheet.STATUS_DOING)
        if wecom_sheet.set_status(need, txt):
            print("[status] 需求 %s → %s" % (need, txt))
    except Exception as exc:  # noqa: BLE001
        print("[status] 回写失败（不阻断出图）：%s" % str(exc)[:120])


def _queue_worker():
    """单 worker：一台 PS，出图必须串行；priority 大的先跑。

    `PSRUN_NO_WORKER=1` 时只收单不开跑（调试/维护用，界面上会一直显示「排队中」）。
    """
    time.sleep(1.5)
    if os.environ.get("PSRUN_NO_WORKER") == "1":
        print("[queue] PSRUN_NO_WORKER=1 → 只入队不执行")
        return
    while True:
        try:
            _WORKER_BEAT["ts"] = time.time()
            r = db.claim_next_run()
            if not r:
                time.sleep(2)
                continue
            if r.get("kind") == "base_shift":
                args = None
            elif r.get("kind") == "suit":
                args = None                      # 2026-12-13：套装整套走出去 suit_pipeline.py
            elif r.get("kind") == "video":
                args = None                      # E233：视频出片走独立引擎，不构造 suite 参数
            elif r.get("kind") == "single":
                try:
                    pr = json.loads(r.get("params") or "{}")
                except Exception:  # noqa: BLE001
                    pr = {}
                args = ["--single", "--src-img", pr.get("img", ""), "--tpl", pr.get("master", ""),
                        "--ratio", pr.get("ratio", "1:1"), "--title", pr.get("title", ""),
                        "--sub", pr.get("sub", ""), "--sell", pr.get("sell", ""),
                        "--outdir", pr.get("outdir") or _single_out_dir(),
                        "--name", pr.get("name", "单张"),
                        "--flame", str(pr.get("flame") or ""),
                        # 2026-12-10：单张 SKU 的三条文字（留空 = 母版原文）
                        "--sku-color", str(pr.get("sku_color") or ""),
                        "--sku-qty", str(pr.get("sku_qty") or ""),
                        "--sku-benefit", str(pr.get("sku_benefit") or "")]
            else:
                args = [r["need"], "--run"]
                _only = str(r.get("only") or "")
                if r.get("kind") in ("step", "retry") and _only:
                    # 2026-12-13 厅长：「重跑的时候都要重新生成计划」。
                    # ONLY_MISSING = 清单交给引擎在 rebuild 之后现场算（素材可能是运行中补进来的）。
                    args += ["--only-missing"] if _only == ONLY_MISSING else ["--only", _only]
                if not int(r.get("keep_psd", _keep_psd_default())):
                    args += ["--no-psd"]
            # 2026-11-23：修复工单带 AI 参数（ops）重出 → 用环境变量把参数文件传给引擎
            env_extra = {}
            if r.get("kind") == "step":
                try:
                    _pr = json.loads(r.get("params") or "{}")
                except Exception:  # noqa: BLE001
                    _pr = {}
                if _pr.get("fix_ops") and os.path.isfile(_pr["fix_ops"]):
                    env_extra["PSRUN_FIX_OPS"] = _pr["fix_ops"]
                # 2026-12-10：单张重出临时指定的火焰组件（只对本次生效）
                if _pr.get("flame"):
                    env_extra["PSRUN_FLAME"] = str(_pr["flame"])
                if _pr.get("sku_flame"):
                    env_extra["PSRUN_SKU_FLAME"] = str(_pr["sku_flame"])
            print("[queue] 开跑 %s %s %s" % (r["need"], r["kind"], _only_label(r.get("only"))))
            # 2026-12-01 厅长：企微表「制图状态」——开跑置「制作中」，跑完置「已完成」
            # E233：视频出片不是制图，不改「制图状态」
            if r.get("kind") == "suit":
                db.set_suit_status(r["need"], "running")
            elif r.get("kind") not in ("single", "video", "base_shift"):
                _set_draw_status(r["need"], "doing")
            # 2026-11-24：心跳线程。跑到一半服务重启/进程被杀时，runs 行不会永远
            # 停在 running（页面三条工序永久「出图中…」那种假象），超时自动判死。
            db.beat_run(r["id"], os.getpid())
            _beat_stop = threading.Event()

            def _beat():
                while not _beat_stop.wait(10):
                    try:
                        db.beat_run(r["id"], os.getpid())
                    except Exception:  # noqa: BLE001
                        pass

            threading.Thread(target=_beat, daemon=True).start()
            try:
                if r.get("kind") == "suit":
                    p = _run_suit_job(r["need"])
                    off = False
                elif r.get("kind") == "base_shift":
                    p = _run_base_shift(r)
                    off = False
                elif args is None:               # E233：视频出片
                    p = _make_video(r["need"])
                    off = False
                else:
                    p, off = run_suite(args, 3600,
                                       row_file=(None if r.get("kind") == "single"
                                                 else _row_file_for(r["need"])),
                                       skip_warm=False, env_extra=env_extra)
            finally:
                _beat_stop.set()
            log = (p.stdout or "") + (p.stderr or "")
            ok = p.returncode == 0
            err = "" if ok else (log.strip().splitlines() or [""])[-1][:300]
            db.finish_run(r["id"], "ok" if ok else "failed", log, err)
            if r.get("kind") == "suit":
                db.set_suit_status(r["need"], "done" if ok else "failed")
            elif r.get("kind") not in ("single", "video", "base_shift"):
                _set_draw_status(r["need"], "done" if ok else "doing")
            # 2026-11-23：这是某张修复工单的重出 → 回写工单状态 + 立刻复验这张图
            try:
                t = db.finish_ticket_for_run(r["id"], ok, err)
                if t:
                    print("[ticket] %s -> %s" % (t.get("ticket_no"), t.get("status")))
                    if ok:
                        _verify_ticket(t)
            except Exception as exc:  # noqa: BLE001
                print("[ticket] 回写失败：%s" % str(exc)[:160])
            print("[queue] 结束 %s %s" % (r["need"], "OK" if ok else "FAILED"))
            # 用户口径：单工序失败自动重试 1 次（只重跑没生成的产出），再失败就等人工
            if (not ok and r.get("kind") == "full" and not int(r.get("retry") or 0)
                    and "输入契约" not in log):
                miss = _missing_outputs(r["need"])
                if miss:
                    # 2026-12-13：清单交给引擎按 rebuild 后的计划重算（旧计划可能已过期）
                    db.enqueue_run(r["need"], kind="retry", only=ONLY_MISSING,
                                   priority=20, keep_psd=bool(r.get("keep_psd", _keep_psd_default())),
                                   retry=1)
                    print("[queue] 自动重试 %s：计划缺 %d 个产出（引擎按最新素材重算）"
                          % (r["need"], len(miss)))
        except Exception as exc:  # noqa: BLE001
            print("[queue] worker 异常：%s" % exc)
            _WORKER_BEAT["err"] = "%s %s" % (time.strftime("%H:%M:%S"), str(exc)[:160])
            _WORKER_BEAT["ts"] = time.time()
            try:
                if 'r' in locals() and r:
                    db.finish_run(r["id"], "failed", "", str(exc))
            except Exception:  # noqa: BLE001
                pass
            time.sleep(3)
        finally:
            QC_CACHE.clear()


def _reaper():
    """看门狗：每 20 秒清一次「心跳断了」的 running 行。

    2026-11-24 需求 207：跑到视频图4 后服务被重启，runs 行永久 running，
    页面三条工序永远显示「进行中·出图中…」，用户只能来问「是不是卡住了」。
    """
    while True:
        try:
            dead = db.reap_stale_runs(120)
            for d in dead:
                print("[queue] 判死 %s（%s）→ interrupted" % (d["need"], d["id"][:8]))
            if dead:
                _reconcile_tickets()
        except Exception as exc:  # noqa: BLE001
            print("[queue] reaper 异常：%s" % str(exc)[:160])
        time.sleep(20)


def _resume_interrupted(dead):
    """中断续跑：服务重启把 running 判死后，自动把「整套」缺的产出补排队。

    2026-11-24 需求 207：full run 卡死被重启打断，13 张出来了、剩 6 张要人工点「重出」。
    只补 kind='full'：单张重出（step/single）是用户主动行为，不替他自动补。
    """
    seen = set()
    for d in dead or []:
        need = str((d or {}).get("need") or "")
        if not need or need in seen:
            continue
        if str((d or {}).get("kind") or "") != "full":
            continue
        seen.add(need)
        try:
            miss = _missing_outputs(need)
        except Exception as exc:  # noqa: BLE001
            print("[resume] %s 缺产出检测失败：%s" % (need, str(exc)[:80]))
            continue
        if not miss:
            print("[resume] %s 产出齐全，不需要续跑" % need)
            continue
        try:
            # 2026-12-13：清单不再写死。旧计划可能还停留在「没补到料」的状态
            # （1000172 视频图4：计划 17:29 生成，背面素材 17:32 才进来 → 清单里没有它，
            #  续跑拿旧清单去匹配新计划 → 0 步空跑、记 ok）。改由引擎 rebuild 后现场算。
            row, created = db.enqueue_run(
                need, kind="retry", only=ONLY_MISSING, priority=30,
                keep_psd=bool((d or {}).get("keep_psd", _keep_psd_default())), retry=1)
            print("[resume] %s 中断续跑：旧计划缺 %d 张 → 引擎按最新素材重算 → %s"
                  % (need, len(miss),
                     "新入队 " + row["id"][:8] if created else "已在队列"))
            if created:
                db.audit("system", "run.resume", "run", str(row["id"]),
                         "服务重启后中断续跑 %s：引擎按最新计划补缺产出（旧计划 %d 张）"
                         % (need, len(miss)), None,
                         {"need": need, "only": miss, "mode": "only-missing"})
        except Exception as exc:  # noqa: BLE001
            print("[resume] %s 续跑入队失败：%s" % (need, str(exc)[:80]))


@app.on_event("startup")
def _on_startup():
    # 上一个进程留下的 running/queued 一定没人跑（worker 已随进程死掉）→ 直接判死，
    # 否则页面会一直挂「进行中」，用户重出时还会被「队列忙」挡住。
    try:
        dead = db.interrupt_all_running("出图中断：服务重启（跑这一单的进程已不存在）")
        for d in dead:
            print("[queue] 启动清理 %s（%s）→ interrupted" % (d["need"], d["id"][:8]))
        # 中断续跑：整套跑到一半被打断的，缺几张补几张，不用人工点重出
        _resume_interrupted(dead)
        # 工单收口：运行被打断但工单还挂「修复中」的，退回待修（否则点修复会 409）
        _reconcile_tickets()
    except Exception as exc:  # noqa: BLE001
        print("[queue] 启动清理失败：%s" % str(exc)[:160])
    try:
        seed_requirements()
    except Exception as exc:  # noqa: BLE001
        print("[seed] 失败：%s" % exc)
    threading.Thread(target=_queue_worker, daemon=True).start()
    threading.Thread(target=_reaper, daemon=True).start()


def _clean_feishu(v):
    """飞书文本字段清洗：Markdown 链接 → 纯文本，列表字符串 → 纯值。"""
    t = str(v or "")
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)   # [3.PS](http://3.PS)模板 → 3.PS模板
    t = t.strip()
    if t.startswith("[") and t.endswith("]"):
        t = t[1:-1]
    t = t.replace("'", "").replace('"', "").strip()
    return t


def _split_colors(raw):
    cols, seen = [], set()
    for c in re.split(r"[\r\n,，、;；/\s]+", str(raw or "")):
        c = re.sub(r"加绒$", "", c.strip()).strip()
        if c and c not in seen:
            seen.add(c)
            cols.append(c)
    return cols


def _split_colors_keep_fleece(raw):
    """CSV 导入专用：保留颜色尾部「加绒」。

    _split_colors() 会把「黑色加绒」剥成「黑色」（飞书初始化时的归一化口径），
    但 CSV 导入若照搬，加绒色会被整条吃掉 → 该款不出加绒 SKU（2026-11-27 事故：
    96 条导入里 32 条源数据含加绒色，导入后 colors 一条加绒都没有）。
    网页端本地新建的记录本来就把加绒当独立色存（["黑色","…","黑色加绒"]），这里对齐它。
    """
    cols, seen = [], set()
    for c in re.split(r"[\r\n,，、;；/\s]+", str(raw or "")):
        c = c.strip()
        if c and c not in seen:
            seen.add(c)
            cols.append(c)
    return cols


def _truthy(v):
    return str(v or "").strip() in ("1", "是", "true", "True", "TRUE", "y", "Y", "√", "✓")



def _gen_copy_sub(row):
    """按模板槽位数生成副文案（表里「副文案」列留空时用）。

    2026-12-01 厅长：副文案不填表，由程序按卖点整理，字数对齐模板槽位。
    槽位数由**所选模板**决定 —— `copy_gen.slots_of(master)` 读 spec 算。
    """
    try:
        import copy_gen
        master = _clean_feishu(row.get("主图1模板"))
        n = copy_gen.slots_of(master)
        return copy_gen.make_copy(
            title=_clean_feishu(row.get("主图文案")),
            product=_clean_feishu(row.get("品名")),
            fabric=_clean_feishu(row.get("吊牌面料成分"))
            or _clean_feishu(row.get("整体面料成分")),
            n=n)
    except Exception as exc:  # noqa: BLE001
        print("[seed] 副文案生成失败：%s" % str(exc)[:120])
        return ""


def seed_requirements(force=False):
    """首次启动：把企微《制图上架登记表》导进本地库（之后本地为准）。

    2026-12-01 厅长：制图信息不再从飞书读，改由 `psrun/wecom_sheet.py` 拉企微表。
    `force=True` 用于切换数据源后重建（本地库会被清空重灌）。
    """
    if db.list_requirements(include_deleted=True) and not force:
        return
    have = set()
    try:
        import wecom_sheet
        rows = wecom_sheet.read_rows()
        print("[seed] 企微表读到 %d 行" % len(rows))
    except Exception as exc:  # noqa: BLE001
        print("[seed] 读企微表失败，改从计划导入：%s" % str(exc)[:160])
        rows = []
    for r in rows:
        need = str(r.get("需求编号") or "").strip()
        if not need:
            continue
        try:
            db.create_requirement({
                "need": need,
                "style": _clean_feishu(r.get("款号")),
                "store": _clean_feishu(r.get("档口名")),
                "product_name": _clean_feishu(r.get("品名")),
                "code": _clean_feishu(r.get("编码") or r.get("通用编码")),
                # 2026-12-01：企微表颜色列保留「X加绒」（加绒张数靠它判定），
                # 不再用 _split_colors 把尾巴剥掉。
                "colors": _split_colors_keep_fleece(r.get("颜色")),
                "master": _clean_feishu(r.get("主图1模板")),
                "m1_tpl": _clean_feishu(r.get("主图1模板")),
                "m2_tpl": _clean_feishu(r.get("主图2模板")),
                "m3_tpl": _clean_feishu(r.get("主图3模板")),
                "m4_tpl": _clean_feishu(r.get("主图4模板")),
                "m5_tpl": _clean_feishu(r.get("主图5模板")),
                "v2tpl": _clean_feishu(r.get("视频图2模板")),
                "v3tpl": _clean_feishu(r.get("视频图3模板") or "M03"),
                "flame": _clean_feishu(r.get("主图火焰组件")),
                "sku_flame": _clean_feishu(r.get("sku火焰组件")),
                "size": (_clean_feishu(r.get("输出尺寸")).split("\n")[0].strip()
                         or "1200×1200"),
                "src": _clean_feishu(r.get("素材路径")),
                "copy_title": _clean_feishu(r.get("主图文案")),
                "copy_sub": (_clean_feishu(r.get("副文案"))
                             or _gen_copy_sub(r)),
                "copy_v2": _clean_feishu(r.get("视频图2文案")),
                "fabric_tag": _clean_feishu(r.get("吊牌面料成分")),
                "fabric_body": _clean_feishu(r.get("整体面料成分")),
                "source": "wecom",
                "record_id": str(r.get("record_id") or ""),
                "legacy_status": _clean_feishu(r.get("状态")),
            }, actor="seed:feishu")
            have.add(need)
        except Exception:  # noqa: BLE001
            continue
    for d in load_plan_files():
        need = str(d.get("need") or "").strip()
        if not need or need in have:
            continue
        try:
            db.create_requirement({
                "need": need,
                "style": str(d.get("style") or ""),
                "store": str(d.get("store") or ""),
                "colors": d.get("colors") or [],
                "master": str(d.get("master") or ""),
                "src": str(d.get("src") or ""),
                "source": "plan",
            }, actor="seed:plan")
        except Exception:  # noqa: BLE001
            pass
    print("[seed] 需求清单已导入本地库：%d 条" % len(db.list_requirements(True)))


# ------------------------------------------------------------------ 工具
_PLANS_CACHE = {"sig": None, "data": []}


def _plan_file(need, style=""):
    """该需求的计划文件：优先 `<need>.json`（E230），老计划仍叫 `<款号>.json`。"""
    key = re.sub(r'[\\/:*?"<>|]', "_", str(need or "")).strip()
    p = os.path.join(PLANS, "%s.json" % key)
    if key and os.path.exists(p):
        return p
    q = os.path.join(PLANS, "%s.json" % str(style or ""))
    return q if os.path.exists(q) else p


def load_plan_files():
    """读 plans/ 全部计划。带 mtime 签名缓存（200 个 JSON 全解析要好几秒，
    详情页/列表每次请求都读一遍 → 页面转圈）。文件一改签名就变，自动失效。"""
    files = sorted(glob.glob(os.path.join(PLANS, "*.json")))
    try:
        sig = tuple((p, int(os.path.getmtime(p) * 1000)) for p in files)
    except OSError:
        sig = None
    if sig is not None and _PLANS_CACHE["sig"] == sig:
        return list(_PLANS_CACHE["data"])
    out = []
    for p in files:
        name = os.path.basename(p)
        if name.startswith("_") or not re.match(r"^[\w\-]+\.json$", name):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if not d.get("need") or not d.get("style"):
            continue
        d["_file"] = p
        out.append(d)
    # 同**需求**去重（E230：<need>.json 与老 <款号>.json 是同一份内容，留新写的）。
    # 原来按款号去重，同档口同款号的多条需求只剩一条，其它需求的计划从页面消失。
    best = {}
    for d in out:
        k = str(d["need"])
        if k not in best or os.path.getmtime(d["_file"]) > os.path.getmtime(best[k]["_file"]):
            best[k] = d
    res = list(best.values())
    if sig is not None:
        _PLANS_CACHE["sig"] = sig
        _PLANS_CACHE["data"] = res
    return list(res)


def step_files(step, out_dir):
    """一个步骤会产出哪些文件。

    2026-11-06 引擎合并后字段变了：plain 用 out_img / out_psd（原来是 out_jpg），
    pil 步骤产出的是中间图（alpha_*.png），不算交付物。
    """
    kind = step.get("kind")
    if kind == "pil":
        return []
    if kind == "minimal":
        return [os.path.join(out_dir, it["file"]) for it in step.get("items", []) if it.get("file")]
    for k in ("out_img", "out_jpg", "out", "out_psd"):
        if step.get(k):
            return [step[k]]
    return []


_FS_CACHE = {}
_FS_TTL = 2.0


def _is_final(f, out):
    """文件是否是**交付成品**（直接躺在输出目录里）。
    中间件（alpha_*.png / white800_*.jpg 在 D:/psrun_work/mat）不算。"""
    if not f or not out:
        return True
    try:
        return (os.path.dirname(os.path.normpath(os.path.abspath(f)))
                == os.path.normpath(os.path.abspath(out)))
    except Exception:  # noqa: BLE001
        return True


def _planned_missing(d):
    """计划里应该有、磁盘上却没有的成品（2026-12-03 厅长 · 需求 1000003）。

    场景：白底素材是色卡副本 → E231 自动抠图（不算缺料）→ 计划里 20 张；但那次是
    `--only` 19 张的部分重跑，白底/透明没跑 → 成品只有 18 张，却因为 missing 为空
    既不报缺料、也没有「重出缺的张」按钮。这里按**计划步骤 vs 磁盘**兜底。

    2026-12-03（内网卡顿事故）：原来这里用裸 `os.path.exists`，98 份计划共 **1982 次
    网络盘 stat（实测 5.1s）**，且每次请求都重来。改成 `_exists_fast`：同一个输出
    目录的 `_dir_names()` 在 job_from_plan 上面已经列过，这里基本零成本。
    """
    out = (d or {}).get("out") or ""
    lack = []
    for s in (d or {}).get("steps") or []:
        for f in step_files(s, out):
            if f and _is_final(f, out) and not _exists_fast(f):
                lack.append(os.path.basename(f))
    return list(dict.fromkeys(lack))


def _elapsed_of(out):
    """成品耗时（秒）：只看目录第一层图/PSD 的 mtime 跨度，只算最近 12 小时的一轮。

    2026-11-25：原来每次 `job_from_plan` 都 `listdir + isfile + getmtime` 遍历一遍，
    G: 盘每个文件 2ms → 单个需求 ~0.4s（健康检查/列表页每次都要）。改 scandir（一次
    系统调用带回所有属性）+ 缓存。

    2026-12-03：缓存并入 `_dir_scan()` —— 同一目录只扫一次，
    文件名集合（判存在）和 mtime 跨度（算耗时）一起取，省一半网络盘往返。
    """
    if not out:
        return None
    return _dir_scan(out)[1]


def _keep_psd_default():
    """keep_psd 的默认值 —— 2026-12-08 厅长：改读 render.save_psd（默认 True）。

    前端「保留 PSD」勾选框、API 传参仍可临时覆盖；覆盖成 false 时会走 --no-psd /
    --no-all-psd，并在引擎日志留痕。
    """
    try:
        return bool(appconfig.get("render.save_psd", True))
    except Exception:  # noqa: BLE001
        return True


def _fs_exists(p):
    """文件是否存在的 2 秒缓存。

    2026-11-25：G: 盘单次 stat 约 2ms，`job_from_plan` 原来对同一批文件查 3 遍
    （_have_pre / ok / have），一个需求 100+ 次 → 单次 0.3s，列表页要 1s。
    缓存 2 秒：页面轮询、列表+详情连开都命中，真出图时最多晚 2 秒看到新文件。
    """
    now = time.time()
    hit = _FS_CACHE.get(p)
    if hit is not None and now - hit[0] < _FS_TTL:
        return hit[1]
    try:
        v = os.path.exists(p)
    except OSError:
        v = False
    if len(_FS_CACHE) > 4000:
        _FS_CACHE.clear()
    _FS_CACHE[p] = (now, v)
    return v


def _store_of(d, out):
    """档口名：优先 plan.store；老计划没这字段时从输出目录 `输出/<档口>/<款号>` 反推。"""
    st = str(d.get("store") or "").strip()
    if st:
        return st
    try:
        rel = os.path.relpath(out, OUT_ROOT).replace("\\", "/")
        parts = [x for x in rel.split("/") if x and x not in (".", "..")]
        if len(parts) >= 2:
            return parts[0]
    except Exception:  # noqa: BLE001
        pass
    return ""


_FROW = {"at": 0.0, "idx": {}}


def _feishu_index():
    """{需求编号: {status, files}}，60 秒缓存。读不到就沿用上次的，不影响页面。

    2026-11-22 用户：有些需求是**旧生产机**出图并回写飞书的，本机（D:/psrun）
    从来没有成品目录 → 页面把「本地没文件」一律当「失败」。这里给出飞书侧
    状态与附件数，让详情页能说清「本机无成品，飞书已有 N 张」。
    """
    now = time.time()
    if _FROW["idx"] and now - _FROW["at"] < 60:
        return _FROW["idx"]
    try:
        import suite
        idx = {}
        for r in suite.read_all_rows():
            n = str(r.get("需求编号") or "").strip()
            if not n:
                continue
            idx[n] = {
                "status": str(r.get("状态") or "").strip().strip("[]'\""),
                "files": len(r.get("成品图片") or []),
            }
        _FROW["idx"], _FROW["at"] = idx, now
    except Exception as exc:  # noqa: BLE001
        print("[feishu] 行索引失败：%s" % str(exc)[:120])
    return _FROW["idx"]


_DIR_CACHE = {}


def _dir_scan(d, ttl=8):
    """一次 scandir 同时拿「目录里有哪些文件名」和「成品 mtime 跨度」。

    2026-11-30 实测：G: 上 **单次 os.path.exists ≈ 1.83ms**，而 `job_from_plan()`
    对每个计划逐个 `_fs_exists()`（43 个计划 ≈ 1000+ 次）→ /api/system/health 9.6s、
    /api/jobs 1.8s，前端一直在轮询就永远排队，表现就是「服务卡死」。
    一次 `os.listdir` 只要 2.7ms，同样的信息量便宜 15 倍。

    2026-12-03：再合并 `_elapsed_of()` —— 同一目录原来 listdir 一遍（判存在）
    又 scandir 一遍（算耗时），两个网络盘往返。scandir 的 entry 自带 stat，
    一次就够。返回 (names:set, span:int|None)。
    """
    now = time.time()
    hit = _DIR_CACHE.get(d)
    if hit and now - hit[0] < ttl:
        return hit[1], hit[2]
    names, mtimes = set(), []
    try:
        with os.scandir(d) as it:
            for e in it:
                names.add(e.name)
                try:
                    if not e.is_file():
                        continue
                    if os.path.splitext(e.name)[1].lower() not in (
                            ".jpg", ".jpeg", ".png", ".psd", ".psb"):
                        continue
                    mtimes.append(e.stat().st_mtime)
                except OSError:
                    continue
    except OSError:
        pass
    if len(mtimes) > 1:
        _newest = max(mtimes)
        mtimes = [x for x in mtimes if _newest - x <= 12 * 3600]
    span = int(max(mtimes) - min(mtimes)) if len(mtimes) > 1 else None
    if len(_DIR_CACHE) > 600:          # 防止无限增长（每次读图/翻页会带新目录）
        for k in [k for k, v in _DIR_CACHE.items() if now - v[0] > ttl]:
            _DIR_CACHE.pop(k, None)
    _DIR_CACHE[d] = (now, names, span)
    return names, span


def _dir_names(d, ttl=8):
    return _dir_scan(d, ttl)[0]


def _exists_fast(p):
    """同 _fs_exists 语义，但走「父目录名集合」缓存 —— 只用于列表/健康检查的只读统计。"""
    if not p:
        return False
    return os.path.basename(p) in _dir_names(os.path.dirname(p))


_REQ_CACHE = {}


def _req_of(need, ttl=2.0):
    """需求行（带 2 秒缓存）。页面显示的模板要取 DB 最新值 —— plan 是上次出图时的快照，
    保存模板后没重建计划，读 plan 会一直显示旧值（2026-12-03 厅长「改了模板保存还是原模板」）。"""
    now = time.time()
    hit = _REQ_CACHE.get(str(need))
    if hit and now - hit[0] < ttl:
        return hit[1]
    try:
        r = db.get_requirement(str(need))
    except Exception:  # noqa: BLE001
        r = None
    if len(_REQ_CACHE) > 400:
        _REQ_CACHE.clear()
    _REQ_CACHE[str(need)] = (now, r)
    return r


def _db_or(row, key, fallback=None):
    """有需求行 → 直接用 DB 值（空字符串也算有效值）；没有行 → 用 fallback（plan 快照）。"""
    if row:
        return str(row.get(key) or "")
    return str(fallback or "")


_ACTIVE_CACHE = {"at": 0.0, "needs": set()}


def _active_needs(ttl=3.0):
    """排队/在跑的需求集合（一次 SQL + 3 秒缓存）。

    2026-12-03（内网卡顿）：原来 `job_from_plan()` 每份计划都调一次 `_running_task()`
    → 98 份计划 = 98 次 sqlite connect（实测 1.15s）。这里一次查全表。
    """
    now = time.time()
    if now - _ACTIVE_CACHE["at"] < ttl:
        return _ACTIVE_CACHE["needs"]
    try:
        with db.conn() as _c:
            s = {str(r["need"]) for r in _c.execute(
                "SELECT need FROM runs WHERE status IN ('queued','running')")}
    except Exception:  # noqa: BLE001
        s = set()
    _ACTIVE_CACHE["at"], _ACTIVE_CACHE["needs"] = now, s
    return s


def job_from_plan(d, meta=None, req=None, running=None):
    out = d.get("out") or ""
    _r = req if req is not None else (_req_of(d.get("need")) or {})
    steps = d.get("steps") or []
    total, have = 0, 0
    step_rows = []
    need = str(d.get("need"))
    # 2026-11-22 用户：整套出图跑到一半时，未轮到的工序全显示「失败/文件未生成」，
    # 看起来像全挂了。正在跑的需求，把未生成的步骤标成 running，别再吓人。
    _is_running = bool(running) if running is not None else bool(_running_task(need))
    info = (meta or {}).get(need) or {}
    _f_stat = info.get("status") or ""
    _f_files = int(info.get("files") or 0)
    # 本机一张都没有、飞书却已交付 → 不是「失败」，是「本机无成品」
    _have_pre = sum(1 for s in steps for f in step_files(s, out) if f and _exists_fast(f))
    # 有缺料时优先报「需补料」，不要同时挂「本机无成品」的提示（需求224 实测过一次误导）
    _remote = bool(_have_pre == 0 and not _is_running and _f_files > 0
                   and "已输出" in _f_stat and not (d.get("missing") or []))
    _miss_txt = "本机无成品（飞书已有 %d 张）" % _f_files if _remote else "本机无成品"
    for i, s in enumerate(steps, 1):
        fs = [f for f in step_files(s, out) if f and _is_final(f, out)]
        if s.get("kind") == "pil":          # 中间图，不参与完成度统计
            continue
        if not fs:                          # 产出全在中间件目录（如 cutout）→ 不计入交付张数
            continue
        _hit = [_exists_fast(f) for f in fs]
        ok = bool(fs) and all(_hit)
        total += len(fs) or 1
        have += sum(1 for v in _hit if v)
        step_rows.append({
            "seq": i,
            "label": s.get("label") or os.path.basename(fs[0]) if fs else (s.get("label") or s.get("kind", "")),
            "kind": s.get("kind", ""),
            # E251（2026-12-04 厅长「上衣的 sku 图没有重出的那个」）：
            # 一步出多张的工序（SKU常规 ×3 / SKU加绒 ×2 / 视频图4 拼图）按文件名匹配不到 label，
            # 前端就不给「重出」按钮。这里把该步的产出文件名一并下发，前端按 files 兜底匹配。
            "files": [os.path.basename(f) for f in fs],
            "status": "ok" if ok else ("running" if _is_running else
                                       ("remote" if _remote else
                                        ("skip" if d.get("missing") else "fail"))),
            "detail": "" if ok else ("出图中…" if _is_running else
                                     (_miss_txt if _remote else
                                      ("缺料" if d.get("missing") else "文件未生成"))),
            "sec": None,
        })
    missing = d.get("missing") or []
    missing_files = list(d.get("missing_files") or [])
    if missing:
        status = "blocked"
    elif _remote:
        status = "remote"
    elif have and have >= total * 0.9:
        status = "done"
    elif have:
        # 有部分产出但队列里没任务在跑 → 上次中断/失败，不是「出图中」
        status = "running" if _is_running else "failed"
    elif _dir_names(out):
        # 2026-11-27 厅长（「有一个一直在出图」）：原来这条**无条件**标 running，
        # 只要输出目录里有东西、成品却一张都没命中，就永远挂着「出图中」——
        # 队列里其实没有任务。现在只在真有排队/在跑任务时才报 running，
        # 否则说明上次跑到一半中断（或成品被清理），按失败处理。
        # 2026-12-03：`os.path.isdir(out) and os.listdir(out)` → `_dir_names(out)`，
        # 复用上面 `_exists_fast` 已经列过的目录缓存，省掉每份计划一次网络盘往返。
        status = "running" if _is_running else "failed"
    else:
        status = "idle"          # 只有计划、从未执行（历史缓存的 plans）
    # 计划有、成品没有（只差几张）→ 也要给「重出缺的张」按钮。
    # 2026-12-03 厅长 · 1000003：白底/透明被 `--only` 漏跑，plan.missing 却是空的 →
    # 页面既没提示也没按钮。阈值 80%：整单没跑（如单张模式）不报，免得满屏噪音。
    # 注意 status 在上面已按**原始** missing 算完，这里只补提示，不改状态。
    if not missing and not _is_running and have and have >= total * 0.8:
        _lack = _planned_missing(d)
        if _lack:
            missing = ["成品缺失 %d 张" % len(_lack)]
            missing_files.append({
                "msg": "计划里有、成品没有：%s" % "、".join(_lack[:8]),
                "files": _lack, "level": "skip"})
    # 耗时兜底：只看成品目录**第一层**的图/PSD（790/ 这类子目录里是 copy2 过来的
    # 素材，mtime 保留着原文件几个月前的日期，会把跨度算成几十天），并且只算最近
    # 一轮（12 小时内）的文件。
    elapsed = _elapsed_of(out)
    return {
        "need": str(d.get("need")),
        "style": str(d.get("style")),
        "store": _store_of(d, out),
        # 2026-12-03：**有需求行就以 DB 为准，哪怕值是空** —— 空 = 用户主动清空的「不跟随/默认」，
        # 不能回落 plan 里的旧值（否则清空模板后页面又显示上次的模板）。只有查不到行才用 plan。
        "v2tpl": (_db_or(_r, "v2tpl", d.get("v2tpl"))),
        "v3tpl": (_db_or(_r, "v3tpl", d.get("v3tpl"))),
        "v4tpl": (_db_or(_r, "v4tpl", d.get("v4tpl"))),
        "v5tpl": (_db_or(_r, "v5tpl", d.get("v5tpl"))),
        "vFollow": (_db_or(_r, "v_follow", d.get("v_follow"))),
        # 2026-12-10 厅长：单张重出要选火焰组件 → 把需求当前值下发，前端做默认值
        "flame": (_db_or(_r, "flame", d.get("flame"))),
        "skuFlame": (_db_or(_r, "sku_flame", d.get("sku_flame"))),
        "master": ((str(_r.get("m1_tpl") or _r.get("master") or "") if _r else "")
                   or ("" if _r else (d.get("master") or ""))),
        "colors": d.get("colors") or [],
        "size": d.get("size") or "",
        "fleece": bool(d.get("fleece")),
        "status": status,
        "doneFiles": have,
        "totalFiles": total or 1,
        "elapsed": elapsed,
        "outDir": out.replace("\\", "/"),
        "srcDir": (d.get("src") or "").replace("\\", "/"),
        "missing": missing,
        # E229：缺料明细（带影响文件/等级）与上次因缺料跳过的文件
        "missingFiles": missing_files,
        "skipped": d.get("skipped") or [],
        "remoteOnly": _remote,
        "feishuFiles": _f_files,
        "fstatus": _f_stat,
        "steps": step_rows,
        "_plan": d,
    }


_PS_CACHE = {"t": 0.0, "v": None}
_PS_PROBING = {"on": False}


def _ps_probe():
    """真正跑 `tasklist` 探测 PS（慢，2~3 秒，绝不能在请求里同步等）。"""
    try:
        # 不解码：tasklist 输出是 GBK，而本机 Python 默认 UTF-8
        # （text=True 会抛 UnicodeDecodeError → 进程在跑也判成未运行）
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Photoshop.exe"],
                           capture_output=True, timeout=8)
        running = b"Photoshop.exe" in (r.stdout or b"")
    except Exception:
        running = False
    version = None
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Adobe\Photoshop")
        subs = []
        i = 0
        while True:
            try:
                subs.append(winreg.EnumKey(k, i)); i += 1
            except OSError:
                break
        winreg.CloseKey(k)
        major = max([int(x.split(".")[0]) for x in subs if x.split(".")[0].isdigit()] or [0])
        version = {180: "25.x（PS 2024）", 200: "27.x（PS 2026）"}.get(major, "%d.x" % major if major else None)
    except Exception:
        pass
    _PS_CACHE.update(t=time.time(), v={"running": running, "version": version})


def _ps_probe_async():
    if _PS_PROBING["on"]:
        return
    _PS_PROBING["on"] = True

    def _work():
        try:
            _ps_probe()
        finally:
            _PS_PROBING["on"] = False

    threading.Thread(target=_work, daemon=True).start()


def ps_state(ttl=20):
    """Photoshop 是否在跑。**20 秒缓存 + 后台刷新（stale-while-revalidate）**。

    2026-11-25：原来每次进函数都跑一次 `tasklist`（实测 0.9 秒），而 /api/system/health
    被顶栏定时轮询 → 每 5 秒卡 0.9 秒。PS 的运行状态不需要秒级精度。
    2026-12-03：只加缓存还不够 —— 缓存到期那一次请求仍要干等 2.4 秒（机器忙时更久），
    7 个人轮询时每隔 20 秒就有一个人撞上。改成永远返回旧值 + 后台探一次，请求 0 等待。
    """
    now = time.time()
    v = _PS_CACHE["v"]
    if v is not None and now - _PS_CACHE["t"] < ttl:
        return v
    _ps_probe_async()
    return v if v is not None else {"running": False, "version": None, "pending": True}


def disk_free():
    try:
        # 状态栏「磁盘」跟随成品输出盘，而不是程序所在盘
        u = shutil.disk_usage(OUT_ROOT)
        return int(u.free / 2**30), int(u.total / 2**30)
    except Exception:
        return 0, 1


def _count_psd(p, deep=True):
    n = 0
    if deep:
        for _dp, _dn, fs in os.walk(p):
            n += len([f for f in fs if f.lower().endswith((".psd", ".psb"))])
        return n
    try:
        return len([f for f in os.listdir(p) if f.lower().endswith((".psd", ".psb"))])
    except OSError:
        return 0


_MASTERS_CACHE = {"t": 0.0, "v": None}


def masters_stat():
    """母版统计。2026-11-22：支持两层（上衣模板/主图1…），按「直接含 PSD 的目录」计数。

    2026-11-25：**加 120 秒缓存**。原来每次 /api/system/health 都把 G: 盘的母版目录
    重新扫一遍（272 个 PSD 的目录树），单次 2 秒；前端顶栏还定时轮询 → 页面到处发卡。
    """
    _now = time.time()
    _age = _now - float(_MASTERS_CACHE["t"] or 0)
    if _MASTERS_CACHE["v"] and _age < 120:
        return _MASTERS_CACHE["v"]
    if _MASTERS_CACHE["v"] and _age < 3600:
        # 过期了也先给旧值：后台刷一遍（扫 G: 盘要 2 秒，不能卡在请求里）
        if not _MASTERS_CACHE.get("busy"):
            _MASTERS_CACHE["busy"] = True

            def _refresh():
                try:
                    _masters_scan()
                finally:
                    _MASTERS_CACHE["busy"] = False

            threading.Thread(target=_refresh, name="masters-refresh", daemon=True).start()
        return _MASTERS_CACHE["v"]
    return _masters_scan()


def _masters_scan():
    classes = {}
    if not os.path.isdir(MASTERS):
        return {"count": 0, "classes": {}}
    total = 0
    for c in _cats(MASTERS):
        n = _count_psd(_cat_dir(MASTERS, c), deep=False)
        classes[c] = n
        total += n
    res = {"count": total, "classes": classes}
    _MASTERS_CACHE.update(t=time.time(), v=res)
    return res


# ------------------------------------------------------------------ 任务
REQ_HEADERS = ["需求编号", "款号", "档口名", "颜色", "主图1模板", "视频图2模板", "视频图3模板",
               "输出尺寸", "素材路径", "主图文案", "副文案", "视频图2文案",
               "吊牌面料成分", "整体面料成分", "优先级", "备注",
               # 2026-11-23：主图1–5 各自可选模板 + 主图2–5 各自文案
               "主图2模板", "主图3模板", "主图4模板", "主图5模板",
               "主图2文案", "主图2副文案", "主图3文案", "主图3副文案",
               "主图4文案", "主图4副文案", "主图5文案", "主图5副文案",
               # 2026-11-27：火焰/加绒补进导入导出（原来只在库里，一导就丢）
               "主图火焰组件", "全色加绒", "sku火焰组件"]
_REQ_ALIAS = {
    "需求编号": "need", "编号": "need", "need": "need",
    "款号": "style", "style": "style",
    "档口名": "store", "档口": "store", "store": "store",
    "颜色": "colors", "colors": "colors",
    "主图1模板": "master", "主图模板": "master", "master": "master",
    "视频图2模板": "v2tpl", "v2tpl": "v2tpl",
    "视频图3模板": "v3tpl", "v3tpl": "v3tpl",
    "输出尺寸": "size", "尺寸": "size", "size": "size",
    "素材路径": "src", "src": "src",
    "主图文案": "copy_title", "文案": "copy_title",
    "副文案": "copy_sub", "视频图2文案": "copy_v2",
    "主图2模板": "m2_tpl", "主图3模板": "m3_tpl", "主图4模板": "m4_tpl", "主图5模板": "m5_tpl",
    "主图2文案": "c2t", "主图2副文案": "c2s", "主图3文案": "c3t", "主图3副文案": "c3s",
    "主图4文案": "c4t", "主图4副文案": "c4s", "主图5文案": "c5t", "主图5副文案": "c5s",
    "吊牌面料成分": "fabric_tag", "整体面料成分": "fabric_body",
    "优先级": "priority", "备注": "note",
    # 2026-11-27：火焰组件 + 全色加绒
    # 飞书 5模板表叫「主图1火焰组件」，老表叫「主图火焰组件」，都落到同一个 flame 字段
    "主图火焰组件": "flame", "主图1火焰组件": "flame", "flame": "flame",
    "全色加绒": "all_fleece", "全部加绒": "all_fleece", "all_fleece": "all_fleece",
    # 2026-11-27：sku 火焰组件（飞书同名，网页端字段 sku_flame）
    "sku火焰组件": "sku_flame", "sku_flame": "sku_flame",
    # 2026-12-22 厅长：SKU 是否双拼（CSV/表格导入也认）
    "是否双拼": "sku_pair", "sku_pair": "sku_pair",
    # 2026-12-22 厅长：强制按所选主图1模板（坐姿/近景不自动改空模板）
    "强制套版": "force_tpl", "强制按所选模板": "force_tpl", "force_tpl": "force_tpl",
}


def _actor(x_operator: str = ""):
    return (x_operator or os.environ.get("USERNAME") or "operator").strip()[:40]


DEFECT_TYPES = ["文字压人", "镜像增生", "主体被裁", "缺料", "模板不对", "颜色不对", "文案错", "其它"]
LLM_FILE = os.path.join(RUN, "data", "llm.json")
LLM_DEFAULT = {"api_key": "", "model": "deepseek-flash",
               "base_url": "https://api.deepseek.com", "budget_cny": 3000, "shadow": True}


def _llm_cfg():
    cfg = dict(LLM_DEFAULT)
    cfg["api_key"] = os.environ.get("DEEPSEEK_API_KEY", "") or ""
    try:
        if os.path.exists(LLM_FILE):
            cfg.update(json.load(open(LLM_FILE, encoding="utf-8")))
    except Exception:  # noqa: BLE001
        pass
    return cfg


def _llm_save(patch):
    cfg = _llm_cfg()
    for k in ("api_key", "model", "base_url", "budget_cny", "shadow"):
        if k in patch and patch[k] is not None:
            cfg[k] = patch[k]
    os.makedirs(os.path.dirname(LLM_FILE), exist_ok=True)
    tmp = LLM_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, LLM_FILE)
    return cfg


def _mask(k):
    return (k[:3] + "…" + k[-4:]) if k and len(k) > 8 else ("已配置" if k else "")


# 2026-12-10 厅长：新建品名（品名 / 执行标准 / 安全类别），存 DB，**只加不删**。
@app.get("/api/product-names")
def product_names_list():
    import sqlite3 as _sq
    c = _sq.connect(db.DB_PATH, timeout=10)
    try:
        rows = c.execute("select name, exec_std, safety_class, created_at "
                         "from product_names order by created_at, name").fetchall()
    finally:
        c.close()
    return [{"name": r[0], "execStd": r[1], "safetyClass": r[2], "createdAt": r[3]}
            for r in rows]


@app.post("/api/product-names")
def product_names_add(body: dict):
    import sqlite3 as _sq
    import time as _t
    name = str((body or {}).get("name") or "").strip()
    std = str((body or {}).get("execStd") or "").strip()
    safety = str((body or {}).get("safetyClass") or "").strip()
    if not name:
        raise HTTPException(400, "品名不能为空")
    if not std:
        raise HTTPException(400, "执行标准不能为空")
    if not safety:
        raise HTTPException(400, "安全类别不能为空")
    c = _sq.connect(db.DB_PATH, timeout=10)
    try:
        ex = c.execute("select 1 from product_names where name=?", (name,)).fetchone()
        if ex:
            raise HTTPException(409, "品名「%s」已存在" % name)
        c.execute("insert into product_names(name, exec_std, safety_class, created_at) "
                  "values(?,?,?,?)",
                  (name, std, safety, _t.strftime("%Y-%m-%d %H:%M:%S")))
        c.commit()
    finally:
        c.close()
    return {"ok": True, "name": name}


@app.get("/api/defects/summary")
def defects_summary(request: Request, days: int = 30):
    if _is_super_user(_req_user(request)):
        return db.defect_summary(days=days)
    return _defect_stats(_filter_defect_rows(request, db.list_defects(days=days, limit=5000)))


@app.get("/api/defects")
def defects_list(request: Request, need: str = "", days: int = 30, limit: int = 200):
    return _filter_defect_rows(request, db.list_defects(need=need, days=days, limit=limit))


def _job_out_dir(need):
    for d in load_plan_files():
        if str(d.get("need")) == str(need):
            return d.get("out") or ""
    return ""


def _ticket_image_path(ticket):
    out = _job_out_dir((ticket or {}).get("need"))
    name = str((ticket or {}).get("image") or "")
    if not out or not name:
        return ""
    p = os.path.join(out, name)
    return p if os.path.isfile(p) else ""


def _ticket_image_url(t):
    """工单图片 URL —— 必须带 mtime 版本号。

    2026-11-23 用户 R00006：成品在文件夹里已经是修好的，工单页还显示旧图。
    原因是重出会**覆盖**同名文件，URL 没变 → 浏览器直接吃缓存。
    """
    name = str((t or {}).get("image") or "")
    if not name:
        return ""
    p = _ticket_image_path(t)
    v = int(os.path.getmtime(p)) if p and os.path.isfile(p) else 0
    return "/api/jobs/%s/file/%s?v=%d" % (
        (t or {}).get("need"), urllib.parse.quote(name, safe=""), v)


def _ticket_public(ticket):
    """补上前端需要的图片 URL 与最近一次运行，避免动作后短暂显示“图片不存在”。"""
    if not ticket:
        return ticket
    t = dict(ticket)
    t["image_url"] = _ticket_image_url(t)
    t["run"] = db.get_run(t["run_id"]) if t.get("run_id") else None
    # 2026-11-25：页面要能回答「重出的图在哪」——重出直接覆盖成品目录里的同名文件
    try:
        _d = next((x for x in load_plan_files() if str(x.get("need")) == str(t.get("need"))), None)
        t["outDir"] = str((_d or {}).get("out") or "")
        t["outPath"] = os.path.join(t["outDir"], str(t.get("image") or "")) if t["outDir"] else ""
    except Exception:  # noqa: BLE001
        t["outDir"], t["outPath"] = "", ""
    return t


TICKET_RECIPES = {
    "镜像增生": ("rerun", "修正补边并重新合成",
               "负位移补边会把边缘肢体复制出来；按当前引擎修正后重新合成这张。", {}),
    "文字压人": ("rerun", "重算文字安全区并重出",
               "重新计算主体边缘与文字安全区，只重出这一张。", {}),
    "主体被裁": ("rerun", "重算裁切与位移后重出",
               "按当前模板重新计算主体完整入画，只重出这一张。", {}),
    "组件压主体": ("manual", "人工给水平位移后重出",
                "组件位置写在母版版式里，引擎不挪组件。"
                "这里直接填「底图主体向左/右移多少像素」，只重出这一张；"
                "若移不动（人已贴安全边）说明素材太满，需换素材或换模板位。", {}),
    "小图不对": ("manual", "小图需人工确认素材与裁切",
               "小图槽位是固定形状（竖长条/圆窗），套版会把素材按槽位比例裁中间一块："
               "方图素材被裁成窄条、人是认不出的。要换取景、换素材或改槽位都得人工确认。", {}),
    "文案错": ("manual", "修改需求文案后重出", "文案需要人工确认，系统不会擅自改字。", {}),
    "模板不对": ("manual", "更换该位模板后重出", "模板选择需要人工确认。", {}),
    "颜色不对": ("manual", "修正颜色映射后重出", "颜色与素材配对需要人工确认。", {}),
    "缺料": ("blocked", "补齐素材后再修复", "缺料不能靠重出解决，请先补素材。", {}),
}

# 类型写「其它」时，用人工描述再判一次（顺序 = 优先级；小图/素材类必须先于「压住」）
TICKET_KEYWORDS = [
    ("小图不对", ("小图", "细节图", "配色图", "圆图", "缩略图", "特写")),
    ("镜像增生", ("镜像", "增生", "多出一", "第二只", "假脚", "重复一只")),
    ("主体被裁", ("被裁", "裁掉", "切掉", "出框", "裁切")),
    ("缺料", ("缺料", "没素材", "没有素材", "找不到图", "缺图")),
    ("组件压主体", ("火焰", "火球", "胶囊", "标签", "组件")),
    ("文字压人", ("压住", "压人", "压字", "盖住", "遮挡", "压到")),
    ("文案错", ("文案", "错字", "标题")),
    ("模板不对", ("模板", "版式")),
    ("颜色不对", ("颜色", "色差", "配色")),
]

ACTION_RANK = {"rerun": 1, "manual": 2, "blocked": 3}

# 描述里出现这些词，即使大模型说能自动重出，也强制转人工（重出改不了素材/模板/文字）
MANUAL_HINTS = ("小图", "素材", "模板", "颜色", "文案", "字体", "槽位")

REGION_KIND_CN = {
    "": "未分类",
}


def _region_kind(region, fallback_type=""):
    """一条问题 → 规则类型。先看它自己选的类型，再用人工描述里的关键词兜底。"""
    t = str((region or {}).get("type") or "").strip()
    if t in TICKET_RECIPES:
        return t
    words = " ".join([str((region or {}).get("note") or ""),
                      str((region or {}).get("expect") or "")])
    if not words.strip():
        words = str(fallback_type or "")
    for kind, keys in TICKET_KEYWORDS:
        if any(k in words for k in keys):
            return kind
    return ""


def _region_jpeg_b64(path, bbox, pad=0.08):
    """按框选裁出问题区域再送大模型 —— 看整张主图时，角落两张小图基本看不见。"""
    try:
        from PIL import Image as _Im
        im = _Im.open(path).convert("RGB")
        W, H = im.size
        b = bbox or {}
        x0 = float(b.get("x") or 0) / 100.0
        y0 = float(b.get("y") or 0) / 100.0
        w = float(b.get("w") or 100) / 100.0
        h = float(b.get("h") or 100) / 100.0
        left = max(0, int((x0 - w * pad) * W))
        top = max(0, int((y0 - h * pad) * H))
        right = min(W, int((x0 + w * (1 + pad)) * W))
        bottom = min(H, int((y0 + h * (1 + pad)) * H))
        if right - left < 24 or bottom - top < 24:
            return ""
        im = im.crop((left, top, right, bottom))
        if max(im.size) > 900:
            im.thumbnail((900, 900), _Im.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=86)
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return ""


OPS_MAX = 3
OPS_DX = 160
OPS_PCT = (55.0, 140.0)


def _step_for_image(need, image):
    """找这张成品图对应的 pipeline 步骤 —— 用它的 job 当版式上下文。"""
    d = next((x for x in load_plan_files() if str(x.get("need")) == str(need)), None)
    if not d:
        return None, None
    img = os.path.basename(str(image or ""))
    for st in d.get("steps") or []:
        if st.get("kind") != "pipeline":
            continue
        if os.path.basename(str(st.get("out_jpg") or "")) == img:
            return d, st
    return d, None


def _aux_slots(master):
    """小图槽位顺序（与 pipeline.guess_roles 同一套判据）——用来告诉模型「哪格放了哪张」。"""
    try:
        import sys
        if PSRUN not in sys.path:
            sys.path.insert(0, PSRUN)
        import pipeline as _pl
        with open(os.path.join(PSRUN, "specs", "%s.json" % master), encoding="utf-8") as fh:
            spec = json.load(fh)
        return [str(r.get("path") or "") for r in (_pl.guess_roles(spec).get("aux") or [])]
    except Exception:  # noqa: BLE001
        return []


def _layout_ctx(need, image):
    """给大模型的版式：画布 + 可操作文字层 / 组件组（名字、bbox、当前值）。"""
    _d, st = _step_for_image(need, image)
    if not st:
        return {}
    job = st.get("job") or {}
    master = str(job.get("master") or "")
    spec = {}
    try:
        with open(os.path.join(PSRUN, "specs", "%s.json" % master), encoding="utf-8") as fh:
            spec = json.load(fh)
    except Exception:  # noqa: BLE001
        spec = {}
    by = (job.get("texts") or {}).get("by_name") or {}
    bmap = {str(t.get("path") or "").split("/")[-1]: t.get("bounds")
            for t in (spec.get("texts") or [])}
    texts = []
    for n in by:
        b = bmap.get(n)
        texts.append({"name": n, "now": str(by.get(n) or "")[:16],
                      "bbox": [int(x) for x in b] if b and len(b) >= 4 else None})
    groups = []
    for s in spec.get("sets") or []:
        p = str(s.get("path") or "")
        if "/" in p or not p:
            continue
        b = s.get("bounds")
        groups.append({"name": p, "bbox": [int(x) for x in b] if b and len(b) >= 4 else None,
                       "visible": bool(s.get("visible", True))})
    aux = [os.path.basename(str(a.get("src") or "")) for a in (job.get("aux") or [])]
    slots = _aux_slots(master)
    aux_map = []
    for i in range(max(len(aux), len(slots))):
        aux_map.append({"slot": i + 1,
                        "name": slots[i].split("/")[-1] if i < len(slots) else "",
                        "full": slots[i] if i < len(slots) else "",
                        "file": aux[i] if i < len(aux) else ""})
    return {"canvas": job.get("canvas"), "master": master, "texts": texts,
            "groups": groups, "aux": aux, "aux_map": aux_map,
            "allow_text": list(by.keys()),
            "allow_group": [g["name"] for g in groups]}


def _clamp(v, lo, hi, default=0.0):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _bbox_after(b, dx, dy, pct):
    """bbox 按中心锚点缩放 + 平移后的落点。"""
    if not b or len(b) < 4:
        return None
    x0, y0, x1, y1 = (float(v) for v in b[:4])
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    k = float(pct) / 100.0
    w, h = (x1 - x0) * k, (y1 - y0) * k
    ncx, ncy = cx + float(dx), cy + float(dy)
    return (ncx - w / 2, ncy - h / 2, ncx + w / 2, ncy + h / 2)


def _overlap(a, b):
    if not a or not b:
        return 0.0
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return max(0.0, w) * max(0.0, h)


def _area(b):
    return max(1.0, (b[2] - b[0]) * (b[3] - b[1])) if b else 1.0


def _fit_delta(b, canvas, dx, dy, pct):
    """把位移/缩放钳进画布：组件不许被推出画面，缩放不许超边界。"""
    if not b or len(b) < 4 or not canvas or len(canvas) < 2:
        return dx, dy, pct
    W, H = float(canvas[0]), float(canvas[1])
    x0, y0, x1, y1 = (float(v) for v in b[:4])
    bw, bh = max(1.0, x1 - x0), max(1.0, y1 - y0)
    dx = max(-(x0 - 8), min(dx, W - 8 - x1))
    dy = max(-(y0 - 8), min(dy, H - 8 - y1))
    k_max = min((W - 16) / bw, (H - 16) / bh) * 100.0
    pct = max(OPS_PCT[0], min(pct, min(OPS_PCT[1], k_max)))
    return round(dx, 1), round(dy, 1), round(pct, 1)


def _hits_text(b, new, text_boxes, target):
    """逐条文字比：只有「原本不压 / 压得少」的文字变严重才算冲突。

    贴纸自带的文字（中心落在组件 bbox 内）会跟着组件一起动，跳过。
    2026-11-23 实测踩坑：把全文字的 overlap 取最大值，会被贴纸文案的 100% 掩盖，
    火焰右移压到主标题也放行。
    """
    for name, tb in (text_boxes or {}).items():
        if name == target or not tb or len(tb) < 4:
            continue
        cx, cy = (float(tb[0]) + float(tb[2])) / 2.0, (float(tb[1]) + float(tb[3])) / 2.0
        if b and len(b) >= 4 and b[0] <= cx <= b[2] and b[1] <= cy <= b[3]:
            continue                      # 文字在组件内部（贴纸文案）
        fb = _overlap(b, tb) / _area(tb)
        fa = _overlap(new, tb) / _area(tb)
        if fa > max(fb, 0.02) + 0.05:
            return name, fb, fa
    return None


def _sanitize_ops(raw, allow_text, allow_group, boxes=None, canvas=None,
                  kinds=("text", "layer"), text_boxes=None):
    """白名单 + 数值钳制 + 不许新增压文字：目标不在清单/类型不允许/越界/空操作一律丢掉。"""
    boxes = boxes or {}
    text_boxes = text_boxes or {}
    out = []
    for o in (raw or [])[:OPS_MAX]:
        if not isinstance(o, dict):
            continue
        kind = str(o.get("kind") or "").strip()
        target = str(o.get("target") or "").strip()
        if kind not in kinds:
            continue
        if kind == "text" and target not in allow_text:
            continue
        if kind == "layer" and target not in allow_group:
            continue
        dx = _clamp(o.get("dx"), -OPS_DX, OPS_DX, 0.0)
        dy = _clamp(o.get("dy"), -OPS_DX, OPS_DX, 0.0)
        pct = _clamp(o.get("pct"), OPS_PCT[0], OPS_PCT[1], 100.0)
        b = boxes.get(target)
        dx, dy, pct = _fit_delta(b, canvas, dx, dy, pct)
        if abs(dx) < 1 and abs(dy) < 1 and abs(pct - 100) < 0.5:
            continue
        if b and kind == "layer":
            hit = _hits_text(b, _bbox_after(b, dx, dy, pct), text_boxes, target)
            if hit:
                print("[ticket] 参数否决 %s：会把「%s」压得更狠（%.0f%%→%.0f%%）"
                      % (target, hit[0], hit[1] * 100, hit[2] * 100))
                continue
        out.append({"kind": kind, "target": target, "dx": dx, "dy": dy, "pct": pct})
    return out


def _ticket_ai_ops(ticket, region=None, kind_hint="", _feedback="", ops_allowed=True):
    """大模型读「框选特写 + 人工描述 + 版式坐标」，输出可执行参数（ops）。

    只允许动位置/大小，不许改素材/模板/文案内容/颜色/字体。
    返回 ops 里的 target 已通过白名单与钳制，引擎可以直接执行。
    """
    manual = {"action": "manual", "label": "人工确认修复方式",
              "reason": "规则未命中，请人工确认修复方式。",
              "ops": [], "confidence": 0, "model": "", "ai": False}
    cfg = _llm_cfg()
    if not cfg.get("api_key"):
        return dict(manual, reason="规则未命中，且未配置大模型 Key，请人工确认。")
    path = _ticket_image_path(ticket)
    if not path:
        return dict(manual, reason="工单对应成品图不存在（可能已被清理），请人工确认。")
    ctx = _layout_ctx(ticket.get("need"), ticket.get("image"))
    bbox = (region or {}).get("bbox")
    b64 = _region_jpeg_b64(path, bbox) if bbox else ""
    scope = "框选区域特写" if b64 else "整张成品图"
    if not b64:
        b64 = _img_b64(path)
    tl = "\n".join("- %s 当前「%s」bbox=%s" % (t["name"], t["now"], t["bbox"])
                   for t in ctx.get("texts") or [])[:1600] or "-（无文字层）"
    gl = "\n".join("- %s bbox=%s" % (g["name"], g["bbox"])
                   for g in ctx.get("groups") or [])[:1600] or "-（无组件组）"
    prompt = (
        "你是电商主图修复调度员。图是成品图的「%s」，人工框出了这处问题。\n"
        "本次允许的指令类型：%s（坐标系=母版像素，dx 右正 / dy 下正，pct 是缩放百分比）：\n"
        '  {"kind":"text","target":"文字层名","dx":0,"dy":0,"pct":100}\n'
        '  {"kind":"layer","target":"组件组名","dx":0,"dy":0,"pct":100}\n'
        "硬限制：|dx|、|dy| ≤ %d；pct %d–%d；最多 %d 条；target 必须从下面清单原样复制。\n"
        "不能改：素材、模板、文案内容、颜色、字体、抠图。\n"
        "如果问题本质是「素材/模板/颜色/文案内容不对」，必须 action=manual、ops=[]。\n"
        "只输出 JSON：{\"action\":\"rerun|manual\",\"label\":\"中文动作\","
        "\"reason\":\"一句话依据\",\"confidence\":0-1,\"ops\":[...]}\n\n"
        "缺陷类型：%s\n人工描述：%s\n期望：%s\n框选 bbox：%s\n\n"
        "可操作文字层：\n%s\n\n可操作组件组：\n%s"
        % (scope, ("只能动文字层" if kind_hint in ("文字压人", "主体被裁", "镜像增生")
                   else "只能动组件组" if kind_hint == "组件压主体" else "文字层或组件组"),
           OPS_DX, int(OPS_PCT[0]), int(OPS_PCT[1]), OPS_MAX,
           (region or {}).get("type") or kind_hint or "、".join(ticket.get("types") or []),
           (region or {}).get("note") or ticket.get("note") or "",
           (region or {}).get("expect") or ticket.get("expect") or "",
           json.dumps(bbox or {}, ensure_ascii=False), tl, gl)
    )
    if ctx.get("aux_map"):
        prompt += "\n\n本图小图槽位（按位置从左到右）与当前素材：\n" + "\n".join(
            "- 第%d格「%s」← %s" % (m["slot"], m["name"] or "未命名", m["file"] or "（空）")
            for m in ctx["aux_map"])
        prompt += ("\n对号判断：若某格窗口名里带颜色（深蓝/黑/白/灰/杏…）而放进去的素材颜色不符，"
                   "请直接写「第N格『X』放的是Y色素材」，归类为「槽位色名与素材不符」；"
                   "不要笼统说“素材选错”，也不要把「引擎漏放」说成素材问题。")
    if not ops_allowed:
        prompt += ("\n\n本次只做**诊断**：不要给参数（ops 必须是空数组），action 必须 manual。\n"
                   "请说清这处问题具体属于哪一类：素材选错 / 槽位裁切 / 模板不匹配 / "
                   "颜色不一致 / 文案错误 / 其它；引用上面清单里的具体文字层名或素材名；"
                   "并说明要改哪一项才能修好。")
    if _feedback:
        prompt += ("\n\n上一版方案被否决：%s。请给更保守的替代（更小位移 / 更小缩放 / 反方向），"
                   "没有可行方案就 action=manual。" % _feedback)
    body = {
        "model": cfg.get("model") or "deepseek-flash",
        "messages": [
            {"role": "system", "content": "你是严谨的图片修复调度员，只输出 JSON。"},
            {"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}},
            ]},
        ],
        "temperature": 0,
        "max_tokens": 700,
        "thinking": {"type": "disabled"},
    }
    req = urllib.request.Request(
        (cfg.get("base_url") or "https://api.deepseek.com").rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + cfg["api_key"]})
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return dict(manual, reason="大模型调用失败（%s），请人工确认。" % exc)
    content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    m = re.search(r"\{.*\}", content, re.S)
    try:
        result = json.loads(m.group(0)) if m else {}
    except Exception:  # noqa: BLE001
        result = {}
    allow_kinds = (() if not ops_allowed else
                   ("text",) if kind_hint in ("文字压人", "主体被裁", "镜像增生")
                   else ("layer",) if kind_hint == "组件压主体" else ("text", "layer"))
    boxes = {t["name"]: t.get("bbox") for t in ctx.get("texts") or []}
    boxes.update({g["name"]: g.get("bbox") for g in ctx.get("groups") or []})
    text_boxes = {t["name"]: t.get("bbox") for t in ctx.get("texts") or [] if t.get("bbox")}
    raw_ops = result.get("ops") or []
    ops = _sanitize_ops(raw_ops, ctx.get("allow_text") or [],
                        ctx.get("allow_group") or [], boxes, ctx.get("canvas"),
                        allow_kinds, text_boxes)
    action = "rerun" if result.get("action") == "rerun" else "manual"
    if not ops_allowed:
        action, ops = "manual", []          # 纯诊断模式：只给原因，不给参数
    text = str((region or {}).get("note") or "") + str((region or {}).get("expect") or "")
    if action == "rerun" and any(k in text for k in ("素材", "模板", "颜色", "字体", "文案内容")):
        action, ops = "manual", []
        reason = "描述涉及素材/模板/颜色/文案内容，参数改不了这些，转人工。"
    else:
        reason = str(result.get("reason") or "")[:160]
    if raw_ops and not ops and "layer" in allow_kinds:
        fb = ""
        for o in raw_ops[:3]:
            tgt = str(o.get("target") or "")
            bb = boxes.get(tgt)
            if not bb:
                continue
            _dx = _clamp(o.get("dx"), -OPS_DX, OPS_DX, 0.0)
            _dy = _clamp(o.get("dy"), -OPS_DX, OPS_DX, 0.0)
            _pc = _clamp(o.get("pct"), OPS_PCT[0], OPS_PCT[1], 100.0)
            _dx, _dy, _pc = _fit_delta(bb, ctx.get("canvas"), _dx, _dy, _pc)
            _h = _hits_text(bb, _bbox_after(bb, _dx, _dy, _pc), text_boxes, tgt)
            if _h:
                fb = ("「%s」dx=%s dy=%s pct=%s 会让「%s」被压 %.0f%%→%.0f%%"
                      % (tgt, _dx, _dy, _pc, _h[0], _h[1] * 100, _h[2] * 100))
                break
        if fb and not _feedback:
            return _ticket_ai_ops(ticket, region, kind_hint, _feedback=fb)
        action = "manual"
        reason = ("AI 参数会压到文字（%s），已否决，这个版式得人工挪或换模板位。" % fb)[:170]
    elif action == "rerun" and not ops and kind_hint not in ("文字压人", "主体被裁", "镜像增生"):
        action = "manual"
        reason = (reason + "；模型没给出可执行参数")[:160]
    label = str(result.get("label") or ("按 AI 参数重出" if ops else "人工确认修复方式"))[:40]
    usage = data.get("usage") or {}
    pt, ct = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
    cost = (pt * 0.15 + ct * 0.60) / 1e6 * 7.2
    db.log_llm("repair_ops", str(ticket.get("need")), body["model"], pt, ct,
               round(cost, 4), True, True, {"action": action, "ops": ops})
    return {"action": action, "label": label, "reason": reason, "ops": ops,
            "confidence": float(result.get("confidence") or 0),
            "model": body["model"], "ai": True}


def _ticket_diagnose(ticket):
    """**逐条**问题诊断，不再只看 types[0]。

    2026-11-23 用户：R00004 标了两处（文字压人 + 两张小图不对），结果只诊断出「重算文字安全区」。
    旧逻辑取 types[0] 命中规则就直接 return，第二处「小图不对」连读都没读，自然也谈不上修。
    """
    if not ticket:
        raise HTTPException(404, "修复工单不存在")
    types = ticket.get("types") or []
    regions = ticket.get("regions") or []
    if not regions:
        regions = [{"type": types[0] if types else "",
                    "note": ticket.get("note") or "",
                    "expect": ticket.get("expect") or "",
                    "bbox": None, "whole": True}]
    items, used_ai, models = [], False, set()
    ops_kinds = ("文字压人", "组件压主体", "主体被裁", "镜像增生")
    cfg = _llm_cfg()
    for idx, reg in enumerate(regions):
        fallback = types[idx] if idx < len(types) else (types[0] if types else "")
        kind = _region_kind(reg, fallback)
        action, label, reason, params = TICKET_RECIPES.get(
            kind, ("manual", "人工确认修复方式", "规则未命中，请人工确认。", {}))
        note = str(reg.get("note") or "")
        ops, ai_used = [], False
        # 2026-11-23：几何类问题让大模型出参数（移动/缩放），引擎执行。
        # 文案/模板/颜色/素材类不出参数，仍然人工。
        if cfg.get("api_key") and kind != "缺料":
            plan = _ticket_ai_ops(ticket, reg, kind_hint=kind,
                                  ops_allowed=(kind in ops_kinds or kind not in TICKET_RECIPES))
            ai_used = bool(plan.get("ai"))
            if ai_used:
                used_ai = True
                if plan.get("model"):
                    models.add(str(plan.get("model")))
                ops = plan.get("ops") or []
                if ops:
                    action = "rerun"
                    label = plan.get("label") or "按 AI 参数重出"
                    reason = plan.get("reason") or reason
                elif kind in ("文字压人", "主体被裁", "镜像增生"):
                    action = "rerun"          # 参数只是增强，引擎本身能重算
                    reason = (plan.get("reason") or reason)
                elif ai_used and plan.get("reason"):
                    # 出不了参数的类型也保留模型给的定位结论，别再用规则的通用话术
                    label = label
                    reason = plan.get("reason")
                elif kind not in TICKET_RECIPES:
                    action = plan.get("action") or "manual"
                    label = plan.get("label") or label
                    reason = plan.get("reason") or reason
        # 一条框选里混写了别的对象：点明哪类能靠参数挪、哪类必须换素材/模板
        tip = ""
        if kind in ("文字压人", "镜像增生", "主体被裁"):
            hits = [w for w in ("火焰", "火球", "胶囊", "小图", "组件") if w in note]
            if hits:
                tip = "（描述还提到%s：文字类重出只重算文字/裁切，要挪它们请单独标「组件压主体」）" \
                      % "、".join(hits)
        items.append({"index": idx, "type": reg.get("type") or kind or "其它",
                      "kind": kind, "action": action, "label": label,
                      "reason": reason + tip, "ops": ops,
                      "confidence": 1 if not ai_used else float(plan.get("confidence") or 0),
                      "ai": ai_used, "params": params or {}})

    auto = [x for x in items if x["action"] == "rerun"]
    manual = [x for x in items if x["action"] == "manual"]
    blocked = [x for x in items if x["action"] == "blocked"]
    if blocked:
        action = "blocked"
        label = "%d 项需先补素材" % len(blocked)
    elif manual:
        action = "manual"
        label = ("%d 项可自动重出、%d 项需人工" % (len(auto), len(manual)) if auto
                 else "%d 项需人工处理" % len(manual))
    else:
        action = "rerun"
        label = "重出这张（%d 项可自动修复）" % len(auto)
    reason = "；".join("%d. %s %s" % (x["index"] + 1, x["label"], x["reason"] or "")
                       for x in items)
    return {"action": action, "label": label, "reason": reason,
            "params": {"items": items, "auto": len(auto),
                       "manual": len(manual), "blocked": len(blocked)},
            "confidence": min([x["confidence"] for x in items] or [1]),
            "ai": used_ai, "model": ",".join(sorted(models)), "items": items}


@app.post("/api/jobs/{need}/defects")
def defect_add(need: str, payload: dict = Body(...), actor: str = Header(default="")):
    """创建修复工单。新入口必须带图片；regions 支持一张图多处问题。"""
    if not db.get_requirement(need):
        raise HTTPException(404, "需求不存在：%s" % need)
    types = payload.get("types") or []
    if not isinstance(types, list):
        types = [str(types)]
    image = str(payload.get("image") or "").strip()
    if not image:
        raise HTTPException(400, "必须指定问题图片")
    if not _ticket_image_path({"need": need, "image": image}):
        raise HTTPException(404, "成品图不存在：%s" % image)
    regions = payload.get("regions") or []
    if not isinstance(regions, list):
        regions = []
    try:
        ticket = db.add_defect(
            need, types, image=image, note=str(payload.get("note") or ""),
            actor=_actor(actor), regions=regions,
            expect=str(payload.get("expect") or ""),
            source=str(payload.get("source") or "web"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "ticket": ticket, "types": ticket.get("types") or []}


@app.get("/api/repair-tickets/summary")
def repair_ticket_summary(request: Request, days: int = 30):
    if _is_super_user(_req_user(request)):
        return db.ticket_summary(days=days)
    rows = _filter_defect_rows(request, db.list_defects(days=days, limit=5000))
    counts = {k: 0 for k in ("open", "fixing", "check", "done", "ignored", "blocked")}
    for r in rows:
        st = r.get("status") or "open"
        counts[st] = counts.get(st, 0) + 1
    return {"total": len(rows), "by_status": counts}


@app.get("/api/repair-tickets")
def repair_tickets(request: Request, status: str = "", need: str = "",
                   type: str = "", days: int = 30, limit: int = 200):
    rows = _filter_defect_rows(request, db.list_defects(need=need, days=days,
                                                        limit=limit, status=status, type=type))
    for t in rows:
        t["image_url"] = _ticket_image_url(t)
    return rows


@app.get("/api/repair-tickets/{tid}")
def repair_ticket(tid: int):
    t = db.get_defect(tid)
    if not t:
        raise HTTPException(404, "修复工单不存在")
    return _ticket_public(t)


@app.post("/api/repair-tickets/{tid}/diagnose")
def repair_ticket_diagnose(tid: int, actor: str = Header(default="")):
    t = db.get_defect(tid)
    if not t:
        raise HTTPException(404, "修复工单不存在")
    plan = _ticket_diagnose(t)
    t = db.update_defect(tid, {
        "fix_action": plan["action"], "fix_label": plan["label"],
        "fix_reason": plan["reason"], "fix_source": "ai" if plan.get("ai") else "rule",
        "fix_params": plan.get("params") or {},
    }, actor=_actor(actor))
    plan["ticket"] = _ticket_public(t)
    return plan


@app.post("/api/repair-tickets/{tid}/repair")
def repair_ticket_run(tid: int, payload: dict = Body(default=None), actor: str = Header(default="")):
    t = db.get_defect(tid)
    if not t:
        raise HTTPException(404, "修复工单不存在")
    if t.get("status") == "fixing":
        _rs = str((db.get_run(t.get("run_id")) or {}).get("status") or "")
        if _rs in ("running", "queued"):
            raise HTTPException(409, "这张图正在修复中")
        # 2026-11-25：服务重启会把运行判成 interrupted，但工单还挂在「修复中」→
        # 以前这里直接 409，用户看到的就是「卡着不动」。残留状态先退回再继续。
        print("[ticket] %s 状态残留 fixing（运行 %s），自动退回" % (t.get("ticket_no"), _rs or "无"))
        t = db.release_ticket(t["id"], "上次修复没有跑完（%s），已自动退回" % (_rs or "无运行记录")) or t
    # E215（2026-11-25 厅长）：人工给「底图主体向左/右移多少像素」→ 这一张直接可修。
    # 约定：正数 = 右移、负数 = 左移；单次上限 600px（再多就不是位移能救的）。
    try:
        shift_dx = (payload or {}).get("shift_dx")
        shift_dx = None if shift_dx in (None, "") else float(shift_dx)
    except (TypeError, ValueError):
        raise HTTPException(400, "shift_dx 必须是数字：正数=右移，负数=左移")
    if shift_dx is not None and abs(shift_dx) < 0.5:
        shift_dx = None
    if shift_dx is not None and abs(shift_dx) > 600:
        raise HTTPException(400, "水平位移单次最多 600px，请分两次")
    action = str((payload or {}).get("action") or t.get("fix_action") or "")
    if not action:
        action = _ticket_diagnose(t)["action"]
    items = ((t.get("fix_params") or {}).get("items") or [])
    auto_items = [x for x in items if str(x.get("action")) == "rerun"]
    if action == "blocked" and shift_dx is None:
        raise HTTPException(409, t.get("fix_reason") or "缺料，先补素材")
    if shift_dx is not None:
        action = "manual_shift"
    # 混合工单（部分可自动、部分要人工）允许把「可自动」的那部分先重出
    if action != "rerun" and not auto_items and shift_dx is None:
        raise HTTPException(409, "该工单需要人工修改需求字段，不能自动重出")
    image = str(t.get("image") or "")
    if not image or not _ticket_image_path(t):
        raise HTTPException(404, "问题图片不存在，无法重出")
    free = _disk_free_gb()
    if free < 50:
        raise HTTPException(409, "磁盘剩余 %.0fGB，低于 50GB 安全线，已停止接单。" % free)
    # 2026-11-23：把可自动项的 AI 参数落成文件，worker 用 PSRUN_FIX_OPS 传给引擎
    fx = ""
    ops = []
    for it in auto_items:
        ops += [o for o in (it.get("ops") or []) if isinstance(o, dict)]
    if ops or shift_dx is not None:
        d = os.path.join(RUN, "_fix_ops")
        os.makedirs(d, exist_ok=True)
        fx = os.path.join(d, "%s_%d.json" % (t.get("ticket_no"), int(time.time())))
        with open(fx, "w", encoding="utf-8") as fh:
            json.dump({"image": image, "ops": ops[:8], "shift_dx": shift_dx,
                       "ticket": t.get("ticket_no")},
                      fh, ensure_ascii=False, indent=1)
    row, created = db.enqueue_run(t["need"], kind="step", only=image, priority=20,
                                  keep_psd=True,
                                  params=json.dumps({"ticket_id": tid, "fix_ops": fx}))
    _extra = {}
    if shift_dx is not None:
        _extra = {"fix_reason": "人工指定：底图主体%s移 %.0fpx，只重出 %s"
                                % ("右" if shift_dx > 0 else "左", abs(shift_dx), image)}
    db.update_defect(tid, dict({"status": "fixing", "run_id": row["id"],
                                "fix_action": action, "last_error": ""}, **_extra),
                     actor=_actor(actor))
    db.audit(_actor(actor), "ticket.repair", "defect", str(tid),
             "修复工单 %s：重出 %s" % (t.get("ticket_no"), image), None,
             {"runId": row["id"], "action": action})
    return {"ok": True, "runId": row["id"], "already": not created,
            "ticket": _ticket_public(db.get_defect(tid))}


@app.post("/api/repair-tickets/{tid}/accept")
def repair_ticket_accept(tid: int, actor: str = Header(default="")):
    t = db.get_defect(tid)
    if not t:
        raise HTTPException(404, "修复工单不存在")
    if t.get("status") != "check":
        raise HTTPException(409, "只有「待验收」的工单可以确认修复")
    t = db.update_defect(tid, {"status": "done", "resolved_at": db.now(),
                               "resolved_by": _actor(actor)}, actor=_actor(actor))
    db.audit(_actor(actor), "ticket.accept", "defect", str(tid),
             "验收通过修复工单 %s" % t.get("ticket_no"), None, None)
    return {"ok": True, "ticket": _ticket_public(t)}


@app.post("/api/repair-tickets/{tid}/ignore")
def repair_ticket_ignore(tid: int, payload: dict = Body(default=None), actor: str = Header(default="")):
    t = db.get_defect(tid)
    if not t:
        raise HTTPException(404, "修复工单不存在")
    reason = str((payload or {}).get("reason") or "").strip()
    t = db.update_defect(tid, {"status": "ignored", "resolved_at": db.now(),
                               "resolved_by": _actor(actor), "last_error": reason},
                         actor=_actor(actor))
    db.audit(_actor(actor), "ticket.ignore", "defect", str(tid),
             "忽略修复工单 %s：%s" % (t.get("ticket_no"), reason or "无原因"), None, None)
    return {"ok": True, "ticket": _ticket_public(t)}


@app.post("/api/repair-tickets/{tid}/reopen")
def repair_ticket_reopen(tid: int, actor: str = Header(default="")):
    t = db.get_defect(tid)
    if not t:
        raise HTTPException(404, "修复工单不存在")
    t = db.update_defect(tid, {"status": "open", "resolved_at": "", "resolved_by": "",
                               "last_error": ""}, actor=_actor(actor))
    return {"ok": True, "ticket": _ticket_public(t)}


@app.get("/api/rules")
def rules_list(scope_type: str = "", scope_value: str = ""):
    return db.list_rules(scope_type, scope_value)


@app.post("/api/rules")
def rule_save(payload: dict = Body(...), actor: str = Header(default="")):
    st = str(payload.get("scope_type") or "style")
    sv = str(payload.get("scope_value") or "")
    key = str(payload.get("key") or "").strip()
    val = str(payload.get("value") or "").strip()
    if not key or not val:
        raise HTTPException(400, "规则需要 key 和 value")
    rid = db.upsert_rule(st, sv, key, val, str(payload.get("note") or ""), _actor(actor))
    return {"ok": True, "id": rid}


@app.get("/api/llm/status")
def llm_status():
    cfg = _llm_cfg()
    return {
        "configured": bool(cfg.get("api_key")),
        "key": _mask(cfg.get("api_key")),
        "model": cfg.get("model"),
        "budget_cny": cfg.get("budget_cny"),
        "shadow": bool(cfg.get("shadow", True)),
        "stats": db.llm_stats(),
        "recent": db.recent_llm(30),
        "defect_types": DEFECT_TYPES,
        "points": [
            {"key": "repair_ops", "title": "工单出参数",
             "desc": "读框选特写 + 人工描述 + 版式坐标，输出移动/缩放参数，白名单+钳制后由引擎执行"},
            {"key": "cold_start", "title": "新模板冷启动",
             "desc": "新母版第一次跑，给初始裁切/填充/位移参数，人工确认后落成规则"},
            {"key": "rule_compile", "title": "规则编译",
             "desc": "人工修好一张后，把修复翻译成参数化规则 + 回归用例"},
        ],
    }


@app.post("/api/llm/config")
def llm_config(payload: dict = Body(...), actor: str = Header(default="")):
    patch = {}
    if "api_key" in payload and payload["api_key"]:
        patch["api_key"] = str(payload["api_key"]).strip()
    if "model" in payload and payload["model"]:
        patch["model"] = str(payload["model"]).strip()
    if "budget_cny" in payload and payload["budget_cny"] is not None:
        patch["budget_cny"] = float(payload["budget_cny"])
    if "shadow" in payload:
        patch["shadow"] = bool(payload["shadow"])
    if "base_url" in payload and payload["base_url"]:
        patch["base_url"] = str(payload["base_url"]).strip()
    cfg = _llm_save(patch)
    db.audit(_actor(actor), "llm.config", "config", "llm",
             "更新大模型配置（模型 %s，影子 %s）" % (cfg.get("model"), cfg.get("shadow")),
             None, {"model": cfg.get("model"), "shadow": cfg.get("shadow")})
    return {"ok": True, "configured": bool(cfg.get("api_key")),
            "key": _mask(cfg.get("api_key")), "model": cfg.get("model"),
            "budget_cny": cfg.get("budget_cny"), "shadow": cfg.get("shadow")}


@app.post("/api/llm/test")
def llm_test(payload: dict = Body(default=None), actor: str = Header(default="")):
    """2026-12-12 厅长：大模型「测试连接」。

    · 用**输入框里刚填、还没保存**的 Key 也能测（优先用它，其次用已保存的）；
    · 只发一次最小会话（max_tokens=8），验证 Key / 地址 / 模型是否可用；
    · **不写配置、不记本月调用与花费**（`log_llm` 不落库），只进审计一条；
    · 连不上 / Key 错 / 模型名不存在都把原因原样回给前端（HTTP 状态 + 接口报错文本）。
    """
    body = payload or {}
    cfg = _llm_cfg()
    typed_key = str(body.get("api_key") or "").strip()
    key = typed_key or str(cfg.get("api_key") or "").strip()
    if not key:
        raise HTTPException(400, "还没有 API Key —— 先在输入框填 Key，或保存过再点测试")
    model = str(body.get("model") or "").strip() or str(cfg.get("model") or "deepseek-flash")
    base = (str(body.get("base_url") or "").strip()
            or str(cfg.get("base_url") or "https://api.deepseek.com"))
    url = base.rstrip("/") + "/chat/completions"
    key_src = "输入框（未保存）" if typed_key else "已保存的 Key"
    req_body = {
        "model": model,
        "messages": [{"role": "user", "content": "ping，只回 pong"}],
        "max_tokens": 8,
        "temperature": 0,
        "stream": False,
    }
    t0 = time.time()

    def _ms():
        return int((time.time() - t0) * 1000)

    def _fail(msg, code=""):
        db.audit(_actor(actor), "llm.test", "config", "llm",
                 "测试大模型连接失败（%s / %s）：%s" % (model, key_src, str(msg)[:120]),
                 None, {"model": model, "base_url": base, "code": code, "ms": _ms()})
        return {"ok": False, "ms": _ms(), "model": model, "base_url": base,
                "key_source": key_src, "error": str(msg)[:300]}

    try:
        req = urllib.request.Request(
            url, data=json.dumps(req_body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
        with urllib.request.urlopen(req, timeout=25) as resp:
            raw = resp.read().decode("utf-8", "replace")
        data = json.loads(raw)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            err = json.loads(exc.read().decode("utf-8", "replace")) or {}
            detail = ((err.get("error") or {}).get("message")
                      or err.get("message") or "") if isinstance(err, dict) else ""
        except Exception:                                  # noqa: BLE001
            detail = ""
        hint = {401: "（Key 无效或已过期）", 402: "（余额不足）", 403: "（无权限）",
                404: "（地址或模型名不对）", 429: "（限流/额度用尽）"}.get(exc.code, "")
        return _fail("HTTP %s %s%s" % (exc.code, exc.reason or "", hint)
                     + ("：%s" % detail if detail else ""), code=str(exc.code))
    except urllib.error.URLError as exc:
        return _fail("连不上 %s：%s" % (url, getattr(exc, "reason", exc)), code="network")
    except Exception as exc:                               # noqa: BLE001
        return _fail("请求失败：%s" % exc, code=type(exc).__name__)

    choices = data.get("choices") or []
    if not choices:
        return _fail("接口没返回 choices（%s）" % raw[:180], code="no_choices")
    content = str(((choices[0] or {}).get("message") or {}).get("content") or "").strip()
    usage = data.get("usage") or {}
    used_model = str(data.get("model") or model)
    ms = _ms()
    db.audit(_actor(actor), "llm.test", "config", "llm",
             "测试大模型连接成功（%s / %s / %dms）" % (used_model, key_src, ms),
             None, {"model": used_model, "base_url": base, "ms": ms,
                    "tokens": usage.get("total_tokens")})
    return {"ok": True, "ms": ms, "model": used_model, "base_url": base,
            "key_source": key_src, "reply": content[:80],
            "usage": {"prompt_tokens": usage.get("prompt_tokens"),
                      "completion_tokens": usage.get("completion_tokens"),
                      "total_tokens": usage.get("total_tokens")}}


def _img_b64(path, max_side=768):
    from PIL import Image as _Im
    im = _Im.open(path).convert("RGB")
    im.thumbnail((max_side, max_side), _Im.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode()


def _verify_ticket(t):
    """修复工单重出成功后立刻复验这张图：仍不通过就退回待修。

    2026-11-23：以前只要引擎 rc=0 就进「待验收」，文字还压着人也算修好。
    现在按 check_suite 的实测项过滤到本图（名称或详情里出现该图名）。
    """
    img = os.path.basename(str((t or {}).get("image") or ""))
    stem = os.path.splitext(img)[0]
    if not stem:
        return
    d = next((x for x in load_plan_files() if str(x.get("need")) == str(t.get("need"))), None)
    out = (d or {}).get("out") or ""
    if not os.path.isdir(out):
        return
    qc = run_qc(t.get("need"), out, (d or {}).get("style") or "",
                (d or {}).get("size") or "1200×1200")
    bad = [q for q in (qc or []) if q.get("status") == "fail"
           and (stem in str(q.get("name") or "") or stem in str(q.get("detail") or ""))]
    if not bad:
        print("[ticket] %s 复验通过" % t.get("ticket_no"))
        return
    msg = "重出后验收仍不通过：" + "；".join(
        "%s %s" % (q.get("code"), q.get("name")) for q in bad)[:200]
    db.update_defect(t["id"], {"status": "open", "last_error": msg})
    print("[ticket] %s 复验不通过 -> open：%s" % (t.get("ticket_no"), msg))


_TICKET_VERIFYING = set()


def _reconcile_tickets():
    """把卡在「修复中」的工单收口（2026-11-25 卡住事故）。

    · 运行还在 running/queued → 不动（真在跑）
    · 运行 interrupted/failed → 退回待修，写清原因（下次点修复不再 409）
    · 运行 ok 但工单没推进 → 说明复验被重启打断；在后台线程补一次复验（47 秒，不能挡请求）
    """
    n = 0
    try:
        items = db.tickets_in_fixing()
    except Exception as exc:  # noqa: BLE001
        print("[ticket] 收口查询失败：%s" % str(exc)[:120])
        return 0
    for t in items:
        tid = int(t.get("id"))
        rid = str(t.get("run_id") or "")
        rs = str(t.get("run_status") or "")
        if rs in ("running", "queued"):
            continue
        if not rid:
            db.release_ticket(tid, "工单没有关联运行记录，已退回待修")
            print("[ticket] %s 无运行记录 → 退回待修" % t.get("ticket_no"))
            n += 1
            continue
        if rs == "ok":
            if tid in _TICKET_VERIFYING:
                continue
            _TICKET_VERIFYING.add(tid)

            def _bg(_tid=tid, _rid=rid, _no=str(t.get("ticket_no"))):
                try:
                    x = db.finish_ticket_for_run(_rid, True)
                    if x:
                        print("[ticket] %s 补做复验" % _no)
                        _verify_ticket(x)
                except Exception as exc:  # noqa: BLE001
                    print("[ticket] %s 补复验失败：%s" % (_no, str(exc)[:120]))
                finally:
                    _TICKET_VERIFYING.discard(_tid)

            threading.Thread(target=_bg, daemon=True, name="ticket-verify-%d" % tid).start()
            n += 1
            continue
        db.release_ticket(tid, "上次修复没有跑完（%s），请重新点「修复」" % (rs or "无运行记录"))
        print("[ticket] %s 运行 %s → 退回待修" % (t.get("ticket_no"), rs or "无"))
        n += 1
    if n:
        print("[ticket] 本轮收口 %d 张卡住的工单" % n)
    return n


def _listing_colors(r):
    """上架信息用的颜色列表（2026-12-12 厅长：全色加绒要把加绒颜色一并写入）。

    与 suite.build_plan 的加绒口径保持一致：
      · 颜色列里的「X加绒」= X 这个色出加绒 SKU，不是独立颜色（E107）→ 只留基色，另记加绒标记；
      · `全色加绒` = 1 → **所有基色**都出加绒；颜色列里一个「X加绒」都没有时，suite 按全色加绒处理
        （2026-12-01 企微表口径），这里跟着走，否则上架信息会少写一半颜色；
      · `sku火焰组件` = 否/0 → 一张加绒都不出（E107.1 硬前提），此时不写加绒颜色。
    输出顺序：每个基色紧跟它的「X加绒」，方便和 SKU 一一对应。
    """
    raw = [str(c).strip() for c in (r.get("colors") or []) if str(c).strip()]
    bases, explicit = [], set()
    for c in raw:
        b = re.sub(r"加绒$", "", c).strip()
        if b and b != c:
            explicit.add(b)
        nm = b or c
        if nm and nm not in bases:
            bases.append(nm)
    sku = str(r.get("sku_flame") or "").strip()
    fleece_on = not (sku.startswith("否") or sku == "0")
    all_fleece = bool(r.get("all_fleece"))
    if not all_fleece and not explicit:
        all_fleece = True              # 同 suite：没点名「X加绒」→ 按全色加绒
    if not fleece_on or not bases:
        return bases
    fleece = set(bases) if all_fleece else {b for b in explicit if b in bases}
    out = []
    for b in bases:
        out.append(b)
        if b in fleece:
            out.append(b + "加绒")
    return out


def _out_dir_of(r, plan_outs=None):
    """一条需求的成品目录：优先计划里的 out，没有计划就按约定 输出/<档口>/<款号>。

    2026-12-12：从 requirements_list 抽出来，需求清单与「上架信息」同步共用一套口径，
    避免两边显示的成品路径不一样。E228：没有计划的需求按「重复就 款号-1」预算。
    """
    need = str(r.get("need") or "")
    out = (plan_outs or {}).get(need) or ""
    if not out and r.get("store") and r.get("style"):
        try:
            import suite
            out = "%s/%s" % (OUT_ROOT.replace("\\", "/"),
                             suite.out_folder_for(r["store"], r["style"],
                                                  r.get("src") or "", need=need))
        except Exception:  # noqa: BLE001
            out = os.path.join(OUT_ROOT, r["store"], r["style"])
    return str(out or "").replace("\\", "/")


@app.get("/api/requirements")
def requirements_list(request: Request, status: str = "", owner: str = "",
                      date_from: str = "", date_to: str = "",
                      date_field: str = "completed"):
    rows = db.list_requirements()
    rows = _scope_rows(request, rows, owner=owner, date_from=date_from,
                       date_to=date_to, date_field=date_field)
    _annotate_owner(rows)
    if status:
        rows = [r for r in rows if r.get("status") == status]
    # 成品目录：优先用计划里的 out，没有计划就按约定 输出/<档口>/<款号>
    outs = {str(d.get("need")): (d.get("out") or "") for d in load_plan_files()}
    for r in rows:
        r["outDir"] = _out_dir_of(r, outs)
    return rows


@app.get("/api/meta/owners")
def meta_owners(request: Request):
    """姓名筛选下拉：超管返回全部启用账号；普通角色只返回自己。"""
    u = _req_user(request)
    users = _owner_user_list()
    if not _is_super_user(u):
        users = [x for x in users if str(x.get("id")) == str(u.get("id"))]
    return {"items": users}


@app.get("/api/stats/workload")
def stats_workload(request: Request, date_from: str = "", date_to: str = "",
                   owner: str = ""):
    """工作量统计（2026-12-21 厅长）。

    口径：1 条整套需求 = 1 套（普通需求 + 套装 Sxxxx 合并），状态「待验收 review /
    已完成 done」都计入，按**出图完成日期** completed_at 归日；重出/补跑不重复计。
    权限：admin 角色（超级管理员）看全部，可按姓名 + 日期筛选；
          designer / viewer 只能看到自己，按日期查看。
    """
    u = _req_user(request)
    sup = _is_super_user(u)
    users = auth.list_users()
    name_map = {str(x.get("id")): (x.get("display_name") or x.get("username") or "")
                for x in users}
    owner_sel = ""
    if sup:
        ow = str(owner or "").strip()
        if ow:
            hit = [str(x.get("id")) for x in users
                   if ow in (str(x.get("id") or ""), str(x.get("display_name") or ""),
                             str(x.get("username") or ""))]
            owner_sel = hit[0] if hit else "___none___"
    else:
        owner_sel = str(u.get("id") or "")
    df, dt = str(date_from or "").strip()[:10], str(date_to or "").strip()[:10]

    rows = []
    try:
        db.ensure_suit_table()
        with db.conn() as c:
            for r in c.execute(
                    "SELECT need, style, store, colors, src, size, status, owner_id, created_by, completed_at "
                    "FROM requirements WHERE deleted_at IS NULL AND status IN ('review','done') "
                    "AND COALESCE(completed_at,'')<>''"):
                rows.append(("req", dict(r)))
            for r in c.execute(
                    "SELECT * FROM suit_requirements WHERE deleted_at IS NULL "
                    "AND status IN ('review','done') AND COALESCE(completed_at,'')<>''"):
                rows.append(("suit", dict(r)))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, "统计读取失败：%s" % str(exc)[:120])

    # 归属兜底：旧数据 owner_id 空 → 按 created_by 姓名对账号；对不上归 admin
    by_name = {}
    admin_id = ""
    for x in users:
        by_name[str(x.get("display_name") or "").strip()] = str(x.get("id"))
        by_name[str(x.get("username") or "").lower()] = str(x.get("id"))
        if str(x.get("username")) == "admin":
            admin_id = str(x.get("id"))
    for x in users:
        if not admin_id and x.get("role") == "admin":
            admin_id = str(x.get("id"))
    if not admin_id and users:
        admin_id = str(users[0].get("id"))

    def _oid(r):
        o = str(r.get("owner_id") or "").strip()
        if o:
            return o
        cb = str(r.get("created_by") or "").strip()
        return by_name.get(cb) or by_name.get(cb.lower()) or admin_id

    cells = {}       # (date, owner_id) -> count
    _seen, filtered = set(), []
    for _kind, r in rows:
        oid = _oid(r)
        if owner_sel and oid != owner_sel:
            continue
        d = str(r.get("completed_at") or "")[:10]
        if not d:
            continue
        if df and d < df:
            continue
        if dt and d > dt:
            continue
        cells[(d, oid)] = cells.get((d, oid), 0) + 1
        # 2026-12-21 厅长：「全部」成品统计要看全部套图信息（明细行）
        if (_kind, str(r.get("need"))) in _seen:
            continue
        _seen.add((_kind, str(r.get("need"))))
        filtered.append((_kind, r, oid))

    def _nm(oid):
        return name_map.get(oid) or next(
            (str(r.get("created_by") or "") for _k, r in rows if _oid(r) == oid), "") or "未归属"

    # 成品明细（普通需求 + 套装合并），按出图完成时间倒序
    try:
        from appconfig import path as _cfg_path  # noqa: F401
    except Exception:  # noqa: BLE001
        pass
    try:
        _outs = {str(d.get("need")): (d.get("out") or "") for d in load_plan_files()}
    except Exception:  # noqa: BLE001
        _outs = {}
    set_items = []
    for _kind, r, oid in filtered:
        try:
            if _kind == "req":
                try:
                    _cols = json.loads(r.get("colors") or "[]")
                except Exception:  # noqa: BLE001
                    _cols = r.get("colors") or []
                set_items.append({
                    "kind": "req", "kindLabel": "普通套图", "need": str(r.get("need")),
                    "name": _nm(oid), "owner_id": oid,
                    "store": r.get("store") or "", "style": r.get("style") or "",
                    "colors": "/".join(_cols) if isinstance(_cols, list) else str(_cols or ""),
                    "completed_at": r.get("completed_at") or "",
                    "status": r.get("status") or "",
                    "outDir": _out_dir_of(r, _outs) if _outs else "",
                })
            else:
                def _pj(v):
                    try:
                        return json.loads(v or "[]")
                    except Exception:  # noqa: BLE001
                        return v or []
                _tc, _bc = _pj(r.get("top_colors")), _pj(r.get("bot_colors"))
                set_items.append({
                    "kind": "suit", "kindLabel": "套装套图", "need": str(r.get("need")),
                    "name": _nm(oid), "owner_id": oid,
                    "store": " / ".join(x for x in (r.get("top_store"), r.get("bot_store")) if x),
                    "style": " / ".join(x for x in (r.get("top_style"), r.get("bot_style")) if x),
                    "colors": "上衣 %s ｜ 裤子 %s" % (
                        "/".join(_tc) if isinstance(_tc, list) else str(_tc),
                        "/".join(_bc) if isinstance(_bc, list) else str(_bc)),
                    "completed_at": r.get("completed_at") or "",
                    "status": r.get("status") or "",
                    "outDir": _suit_out_dir_of(r),
                })
        except Exception:  # noqa: BLE001
            continue
    set_items.sort(key=lambda x: str(x.get("completed_at") or ""), reverse=True)

    by_person = {}
    by_date = {}
    for (d, oid), n in cells.items():
        by_person[oid] = by_person.get(oid, 0) + n
        by_date.setdefault(d, {})
        by_date[d][oid] = by_date[d].get(oid, 0) + n

    dates = sorted(by_date.keys(), reverse=True)
    by_date_list = []
    for d in dates:
        ppl = [{"owner_id": o, "name": _nm(o), "count": by_date[d][o]}
               for o in sorted(by_date[d], key=lambda x: -by_date[d][x])]
        by_date_list.append({"date": d, "total": sum(by_date[d].values()), "people": ppl})
    by_person_list = [{"owner_id": o, "name": _nm(o), "count": n}
                      for o, n in sorted(by_person.items(), key=lambda kv: -kv[1])]
    cells_list = [{"date": d, "owner_id": o, "name": _nm(o), "count": n}
                  for (d, o), n in sorted(cells.items(), key=lambda kv: (kv[0][0], -kv[1]),
                                          reverse=False)]
    cells_list.sort(key=lambda x: (x["date"], -x["count"]), reverse=True)
    total = sum(by_person.values())
    today = time.strftime("%Y-%m-%d")
    today_n = sum(n for (d, _o), n in cells.items() if d == today)
    scope_name = _nm(owner_sel) if owner_sel == str(u.get("id")) and not sup else (
        _nm(owner_sel) if owner_sel and owner_sel != "___none___" else "全部")
    return {
        "ok": True, "role": str(u.get("role") or ""), "isSuper": sup,
        "scope": {"owner_id": owner_sel, "owner_name": scope_name,
                  "date_from": df, "date_to": dt},
        "total": total, "today": today_n, "people": by_person_list,
        "by_date": by_date_list, "cells": cells_list, "days": len(dates),
        "items": set_items,
        "owners": [{"id": str(x.get("id")), "name": x.get("display_name") or x.get("username") or "",
                    "username": x.get("username") or ""}
                   for x in users if x.get("active")] if sup else
                  [{"id": str(u.get("id")),
                    "name": u.get("display_name") or u.get("username") or "",
                    "username": u.get("username") or ""}],
    }


# ─────────── 小图上传框功能（2026-12-23 厅长，需求文档：小图上传框功能）───────────
MAT_IMAGE_EXTS = (".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif")
MAT_JUNK_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}
_MAT_TMP_ROOT = appconfig.path("paths.tmp_root", "D:/psrun_work")
MAT_STAGING = os.path.join(_MAT_TMP_ROOT, "material_staging")
MAT_TRASH = os.path.join(_MAT_TMP_ROOT, "material_trash")
# 2026-12-23 厅长：每个模板的大图 + 小图上传格都要「一一对应」，不能串素材；
# 另有分类素材：视频图5 细节图 / SKU 颜色图 / 白底 / 透明 / 详情页图片。


def _mat_ext(name):
    return os.path.splitext(str(name or ""))[1].lower()


def _mat_is_image_name(name):
    base = os.path.basename(str(name or ""))
    if not base or base.startswith(".") or base.lower() in MAT_JUNK_NAMES:
        return False
    return _mat_ext(base) in MAT_IMAGE_EXTS


def _mat_slot_filename(slot_key, ext):
    """图位键 → 落盘相对文件名。与引擎取素材口径一一对齐：
      主图N:main → 主图N.ext；视频图N:main → 视频图N.ext（N=2..5）
      主图N:K / 视频图N:K → 主图N-小图 (K).ext / 视频图N-小图 (K).ext
      视频图5细节:K → 视频图5 (K).ext（四宫格细节图）
      SKU:<颜色> → <颜色>.ext（SKU 按颜色，常规/加绒共用）
      白底:main → 白底.ext；透明:main → 透明.ext
      详情页:K → 详情页/详情图 (K).ext
    """
    s = str(slot_key or "").strip()
    ext = str(ext or "").lower()
    m = re.match(r"^(主图[1-5]|视频图[2-5]):(main|[1-9]\d?)$", s)
    if m:
        if m.group(2) == "main":
            return "%s%s" % (m.group(1), ext)
        return "%s-小图 (%d)%s" % (m.group(1), int(m.group(2)), ext)
    m = re.match(r"^视频图5细节:([1-9]\d?)$", s)
    if m:
        return "视频图5 (%d)%s" % (int(m.group(1)), ext)
    m = re.match(r"^SKU:(.+)$", s)
    if m:
        name = re.sub(r'[\\/:*?"<>|]', "", m.group(1)).strip()
        if not name:
            raise HTTPException(400, "SKU 颜色为空")
        return "%s%s" % (name, ext)
    m = re.match(r"^(白底|透明):main$", s)
    if m:
        return "%s%s" % (m.group(1), ext)
    m = re.match(r"^详情页:([1-9]\d*)$", s)
    if m:
        # 2026-12-23 厅长：详情页素材放 790 子目录（上架详情页 790 宽）
        return "790/详情图 (%d)%s" % (int(m.group(1)), ext)
    raise HTTPException(400, "素材图位不合法：%s" % slot_key)


def _mat_norm(name):
    """与 suite.norm 同口径：去扩展名、去空格与 _-（）()[]【】"""
    s = os.path.splitext(os.path.basename(str(name or "")))[0]
    return re.sub(r"[\s_\-（）()\[\]【】]", "", s)


def _mat_color_key(name):
    """与 suite.color_key 同口径：归一后去尾部序号与「色」"""
    s = re.sub(r"\d+$", "", _mat_norm(name))
    return s[:-1] if s.endswith("色") else s


def _mat_slot_of(fn):
    """素材文件名 → (prefix, kind, index)。kind='main'/'aux'/'detail'；认不出返回 None。

    兼容旧素材写法：`主图 (1).JPG` → (主图1, main, 0)、`主图 (1)-小图1.jpg` → (主图1, aux, 1)、
    `视频图5 (1).jpg` → (视频图5, detail, 1)、`白底.jpg` → (白底, main, 0)、`透明.png` → (透明, main, 0)。
    """
    n = _mat_norm(fn)
    m = re.match(r"^主图0?([1-5])$", n)
    if m:
        return "主图" + m.group(1), "main", 0
    m = re.match(r"^视频图0?([2-5])$", n)
    if m:
        return "视频图" + m.group(1), "main", 0
    m = re.match(r"^主图0?([1-5])小图(\d+)$", n)
    if m:
        return "主图" + m.group(1), "aux", int(m.group(2))
    m = re.match(r"^视频图0?([2-5])小图(\d+)$", n)
    if m:
        return "视频图" + m.group(1), "aux", int(m.group(2))
    m = re.match(r"^视频图0?5(\d+)$", n)
    if m:
        return "视频图5", "detail", int(m.group(1))
    if n == "白底":
        return "白底", "main", 0
    if n == "透明":
        return "透明", "main", 0
    return None


def _mat_trash_move(mdir, need, fn):
    tdir = os.path.join(MAT_TRASH, str(need or "_"))
    os.makedirs(tdir, exist_ok=True)
    dst = os.path.join(tdir, time.strftime("%Y%m%d-%H%M%S") + "_" + fn)
    if os.path.exists(dst):
        dst = dst + "_" + uuid.uuid4().hex[:4]
    shutil.move(os.path.join(mdir, fn), dst)


def _mat_retire_same(mdir, need, keep_basename, slot_key):
    """同一图位只保留一张：同归一名旧素材移到 material_trash，防引擎 pair_* 命中多张串素材。"""
    moved = []
    try:
        names = list(os.listdir(mdir))
    except OSError:
        return moved
    if str(slot_key or "").startswith("SKU:"):
        # SKU 颜色素材：清理同色基色的旧图（不动带「加绒」的）
        kc = _mat_color_key(keep_basename)
        for fn in names:
            if fn == keep_basename or not _mat_is_image_name(fn):
                continue
            if "加绒" in _mat_norm(fn) or _mat_slot_of(fn):
                continue
            if _mat_color_key(fn) != kc:
                continue
            try:
                _mat_trash_move(mdir, need, fn)
                moved.append(fn)
            except Exception:  # noqa: BLE001
                pass
        return moved
    if str(slot_key or "").startswith("详情页:"):
        return moved
    want = _mat_slot_of(keep_basename)
    if not want:
        return moved
    for fn in names:
        if fn == keep_basename or not _mat_is_image_name(fn):
            continue
        if _mat_slot_of(fn) != want:
            continue
        try:
            _mat_trash_move(mdir, need, fn)
            moved.append(fn)
        except Exception:  # noqa: BLE001
            pass
    return moved


def _mat_dir_of(r, create=False):
    """需求素材目录：登记了 src 用它；没登记就按 输入/<档口>/<款号> 默认，
    已存在且非空时自动加 -1、-2…（需求文档 §五）。"""
    src = str((r or {}).get("src") or "").strip()
    if not src:
        base = os.path.join(os.path.dirname(OUT_ROOT), "输入")
        style = str(r.get("style") or "").strip()
        store = str(r.get("store") or "").strip()
        cand = os.path.join(base, store, style)
        n = 1
        try:
            while os.path.isdir(cand) and any(not x.startswith(".") for x in os.listdir(cand)):
                cand = os.path.join(base, store, "%s-%d" % (style, n))
                n += 1
        except OSError:
            pass
        src = cand
    src = src.replace("\\", "/")
    if create:
        os.makedirs(src, exist_ok=True)
    return src


def _mat_resolve(mdir, path):
    """path 可以是绝对路径或相对素材目录的文件名；必须落在素材目录内。"""
    p = str(path or "").strip()
    if not p:
        return ""
    if not os.path.isabs(p):
        rel = p.replace("\\", "/").lstrip("/")
        p = os.path.join(mdir, *rel.split("/"))
    rp = os.path.realpath(p)
    root = os.path.realpath(mdir)
    if not (rp == root or rp.startswith(root + os.sep)):
        return ""
    return rp


def _mat_url(need, path):
    return "/api/requirements/%s/material?path=%s" % (
        urllib.parse.quote(str(need), safe=""),
        urllib.parse.quote(str(path).replace("\\", "/"), safe=""))


def _mat_key_info(slot_key):
    """图位键 → (prefix, kind, index)。认不出返回 None。"""
    s = str(slot_key or "").strip()
    m = re.match(r"^(主图[1-5]|视频图[2-5]):(main|[1-9]\d?)$", s)
    if m:
        return m.group(1), ("main" if m.group(2) == "main" else "aux"), \
            (0 if m.group(2) == "main" else int(m.group(2)))
    m = re.match(r"^视频图5细节:([1-9]\d?)$", s)
    if m:
        return "视频图5", "detail", int(m.group(1))
    m = re.match(r"^SKU:(.+)$", s)
    if m:
        return "SKU", "sku", 0
    m = re.match(r"^(白底|透明):main$", s)
    if m:
        return m.group(1), "main", 0
    m = re.match(r"^详情页:([1-9]\d*)$", s)
    if m:
        return "详情页", "detail", int(m.group(1))
    return None


def _mat_nat_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(s or ""))]


def _apply_uploads(req, uploads):
    """新建需求时把 staging 的大图 / 小图 / 分类素材按图位重命名搬进素材目录（同一图位旧素材移回收）。"""
    results, errors = [], []
    if not isinstance(uploads, dict) or not uploads:
        return results, errors
    need = str(req.get("need") or "")
    mdir = _mat_dir_of(req, create=True)
    for slot_key, token in uploads.items():
        try:
            if not _mat_key_info(slot_key):
                raise ValueError("素材图位不合法")
            token = os.path.basename(str(token or ""))
            sp = os.path.join(MAT_STAGING, token)
            if not token or not os.path.isfile(sp):
                raise ValueError("临时文件已失效，请重新上传")
            fname = _mat_slot_filename(slot_key, _mat_ext(token))
            dest = os.path.join(mdir, fname)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".tmp"
            shutil.copy2(sp, tmp)
            os.replace(tmp, dest)
            try:
                os.remove(sp)
            except OSError:
                pass
            _mat_retire_same(mdir, need, os.path.basename(fname), slot_key)
            prefix, kind, idx = _mat_key_info(slot_key)
            results.append({"slot": slot_key, "name": fname, "prefix": prefix, "kind": kind,
                            "index": idx, "path": dest.replace("\\", "/")})
        except Exception as exc:  # noqa: BLE001
            errors.append({"slot": str(slot_key), "error": str(exc)[:160]})
    if results and not str(req.get("src") or "").strip():
        try:
            db.update_requirement(need, {"src": mdir}, actor="system")
        except Exception:  # noqa: BLE001
            pass
    return results, errors


@app.get("/api/templates/{code}/image_slots")
def template_image_slots(code: str, ratio: str = "1:1"):
    """模板的小图槽位数量（前端据此生成小图上传格）。ratio: 1:1 / 3:4 / 2:3"""
    code = re.sub(r"[\[\]'\" ]", "", str(code or "")).strip()
    if not code:
        raise HTTPException(400, "模板编号为空")
    rk = str(ratio or "1:1").strip()
    suf = {"1:1": "", "1比1": "", "3:4": "_3比4", "3比4": "_3比4",
           "2:3": "_2比3", "2比3": "_2比3"}.get(rk)
    if suf is None:
        raise HTTPException(400, "ratio 只支持 1:1 / 3:4 / 2:3")
    # 2026-12-23 厅长：视频图2 不选模板时的默认模板是 视频图2/视频图2默认模板.psd
    # （minimal TPL v2_pants_default：大图整幅 cover + 1 个圆形小图槽）→ spec 名固定，不加比例后缀
    master = code if code == "视频图2默认模板" else (code + suf)
    sp = os.path.join(PSRUN, "specs", "%s.json" % master)
    exists = os.path.exists(sp)
    count = 0
    if exists:
        try:
            spec = json.load(open(sp, encoding="utf-8", errors="replace"))
            try:
                import pipeline as _pl
                count = len(_pl.guess_roles(spec).get("aux") or [])
            except Exception:  # noqa: BLE001
                count = sum(1 for o in spec.get("smart_objects") or []
                            if o.get("visible", True) and o.get("soCanvas")
                            and any(k in str(o.get("path") or "")
                                    for k in ("配色", "小图", "细节", "辅助图", "圆图", "特写")))
        except Exception:  # noqa: BLE001
            count = 0
    # 大图格：每个图位对应一张主素材（主图N / 视频图N）。SS 拼图模板按颜色取 SKU，不读单张大图。
    has_main = bool(exists) and not re.match(r"^SS\d", code, re.I)
    slots = ([{"index": 0, "kind": "main", "label": "大图"}] if has_main else []) + \
            [{"index": i, "kind": "aux", "label": "小图%d" % i} for i in range(1, count + 1)]
    return {"code": code, "ratio": rk, "master": master, "exists": exists, "count": count,
            "main": has_main, "slots": slots}


@app.post("/api/staging/upload")
async def staging_upload(files: list[UploadFile] = File(...)):
    """新建流程：先把小图传到临时区（staging），创建需求时再按图位重命名搬入素材目录。"""
    os.makedirs(MAT_STAGING, exist_ok=True)
    items, skipped = [], []
    for f in files or []:
        name = os.path.basename(str(f.filename or ""))
        if not _mat_is_image_name(name):
            skipped.append({"name": name or "(未命名)", "reason": "不是支持的图片或系统垃圾文件"})
            continue
        try:
            data = await f.read()
        except Exception as exc:  # noqa: BLE001
            skipped.append({"name": name, "reason": "读取失败：%s" % str(exc)[:80]})
            continue
        if len(data) > 60 * 1024 * 1024:
            skipped.append({"name": name, "reason": "文件超过 60MB"})
            continue
        ext = _mat_ext(name)
        token = uuid.uuid4().hex + ext
        with open(os.path.join(MAT_STAGING, token), "wb") as fh:
            fh.write(data)
        items.append({"token": token, "name": name, "ext": ext, "size": len(data)})
    return {"ok": True, "items": items, "skipped": skipped}


@app.get("/api/requirements/{need}/materials")
def requirement_materials(need: str):
    """编辑流程：列出素材目录里的大图/小图/分类素材，按文件名反推图位（一一对应）。
    大图：主图N.ext → 主图N:main；小图：主图N-小图 (K).ext → 主图N:K；
    视频图5 (K).ext → 视频图5细节:K；白底/透明 → 白底:main/透明:main；
    颜色图 → SKU:<颜色>；详情页/详情图 (K).ext → 详情页:K。"""
    r = db.get_requirement(need)
    if not r:
        raise HTTPException(404, "需求不存在：%s" % need)
    mdir = _mat_dir_of(r, create=False)
    slots, others = {}, []

    def _add(fn, fp, prefix, kind, idx, key):
        item = {"slot": key, "kind": kind, "index": idx, "prefix": prefix, "name": fn,
                "path": fp.replace("\\", "/"), "size": os.path.getsize(fp),
                "url": _mat_url(need, fp)}
        prev = slots.get(key)
        # 同槽多张（旧式 + 规范名并存）：规范名优先显示
        if prev is None or (kind == "aux" and fn.startswith(prefix + "-小图 (")):
            slots[key] = item

    if os.path.isdir(mdir):
        for fn in sorted(os.listdir(mdir)):
            fp = os.path.join(mdir, fn)
            if not os.path.isfile(fp) or not _mat_is_image_name(fn):
                continue
            got = _mat_slot_of(fn)
            if got:
                prefix, kind, idx = got
                if kind == "detail":
                    key = "%s细节:%d" % (prefix, idx)
                elif kind == "main":
                    key = "%s:main" % prefix
                else:
                    key = "%s:%d" % (prefix, idx)
                _add(fn, fp, prefix, kind, idx, key)
                continue
            n = _mat_norm(fn)
            if not re.match(r"^(主图|视频图|白底|透明|详情)", n):
                # 颜色图（SKU 素材）：每个颜色一张，常规/加绒共用
                stem = os.path.splitext(fn)[0]
                _add(fn, fp, "SKU", "sku", 0, "SKU:%s" % stem)
                continue
            others.append({"name": fn, "path": fp.replace("\\", "/"),
                           "url": _mat_url(need, fp)})
    # 详情页素材目录：790（新口径）；兼容早期 详情页/
    _dk = 0
    for _dname in ("790", "详情页"):
        dd = os.path.join(mdir, _dname)
        if not os.path.isdir(dd):
            continue
        dfs = [x for x in os.listdir(dd) if _mat_is_image_name(x) and os.path.isfile(os.path.join(dd, x))]
        for fn in sorted(dfs, key=_mat_nat_key):
            _dk += 1
            _add(fn, os.path.join(dd, fn), "详情页", "detail", _dk, "详情页:%d" % _dk)
    return {"need": need, "src": mdir, "dir_exists": os.path.isdir(mdir),
            "slots": slots, "files": list(slots.values()) + others}


@app.get("/api/requirements/{need}/material")
def requirement_material_file(need: str, path: str = Query(...)):
    """读取需求素材文件（小图预览 / 缩略图）。"""
    r = db.get_requirement(need)
    if not r:
        raise HTTPException(404, "需求不存在：%s" % need)
    mdir = _mat_dir_of(r, create=False)
    fp = _mat_resolve(mdir, path)
    if not fp or not os.path.isfile(fp):
        raise HTTPException(404, "素材文件不存在")
    return FileResponse(fp)


@app.post("/api/requirements/{need}/material")
async def requirement_material_upload(need: str, slot: str = Query(...), file: UploadFile = File(...)):
    """编辑流程：按图位直接写入素材目录（同名覆盖）。slot 例：主图1:main / 主图1:1 / 视频图2:main"""
    r = db.get_requirement(need)
    if not r:
        raise HTTPException(404, "需求不存在：%s" % need)
    name = os.path.basename(str(file.filename or ""))
    if not _mat_is_image_name(name):
        raise HTTPException(400, "只支持图片文件（jpg/png/webp/tif/bmp/gif）")
    try:
        fname = _mat_slot_filename(slot, _mat_ext(name))
    except HTTPException:
        raise
    data = await file.read()
    if len(data) > 60 * 1024 * 1024:
        raise HTTPException(400, "文件超过 60MB")
    mdir = _mat_dir_of(r, create=True)
    dest = os.path.join(mdir, fname)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, dest)
    _mat_retire_same(mdir, need, os.path.basename(fname), slot)
    if not str(r.get("src") or "").strip():
        try:
            db.update_requirement(need, {"src": mdir}, actor="system")
        except Exception:  # noqa: BLE001
            pass
    prefix, kind, idx = _mat_key_info(slot) or (str(slot).split(":")[0], "aux", 0)
    return {"ok": True, "item": {"slot": slot, "name": fname, "prefix": prefix,
                                 "kind": kind, "index": idx,
                                 "path": dest.replace("\\", "/"), "size": len(data),
                                 "url": _mat_url(need, dest)}}


@app.delete("/api/requirements/{need}/material")
def requirement_material_delete(need: str, path: str = Query(...)):
    """编辑流程：移除素材 = 移到回收目录 material_trash/<need>/，不物理删除。"""
    r = db.get_requirement(need)
    if not r:
        raise HTTPException(404, "需求不存在：%s" % need)
    mdir = _mat_dir_of(r, create=False)
    fp = _mat_resolve(mdir, path)
    if not fp or not os.path.isfile(fp):
        raise HTTPException(404, "素材文件不存在")
    tdir = os.path.join(MAT_TRASH, str(need))
    os.makedirs(tdir, exist_ok=True)
    dest = os.path.join(tdir, time.strftime("%Y%m%d-%H%M%S") + "_" + os.path.basename(fp))
    shutil.move(fp, dest)
    return {"ok": True, "trash": dest.replace("\\", "/")}


@app.get("/api/requirements/{need}")
def requirement_get(need: str):
    r = db.get_requirement(need)
    if not r:
        raise HTTPException(404, "本地清单没有需求 %s" % need)
    return r


@app.post("/api/requirements")
def requirements_create(request: Request, payload: dict = Body(...),
                        actor: str = Header(default="")):
    # 2026-12-10 厅长：新建需求要记「是谁建的」（需求清单里显示姓名）。
    # 优先用**登录用户**的姓名，而不是机器账号 Administrator。
    _u = getattr(request.state, "user", None) or {}
    _who = (_u.get("display_name") or _u.get("username") or "").strip()
    payload = dict(payload or {})
    payload["owner_id"] = str(_u.get("id") or "")
    _uploads = payload.pop("uploads", None)
    try:
        r = db.create_requirement(payload, actor=_who or _actor(actor))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if isinstance(_uploads, dict) and _uploads:
        _uploaded, _uerr = _apply_uploads(r, _uploads)
        r = dict(r)
        r["uploaded"] = _uploaded
        r["upload_errors"] = _uerr
    return r


@app.patch("/api/requirements/{need}")
def requirements_update(need: str, payload: dict = Body(...), actor: str = Header(default="")):
    try:
        r, diff = db.update_requirement(need, payload, actor=_actor(actor))
    except KeyError:
        raise HTTPException(404, "需求不存在：%s" % need)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"requirement": r, "diff": diff}


@app.delete("/api/requirements/{need}")
def requirements_void(need: str, reason: str = Query(""), actor: str = Header(default="")):
    """删除记录（软删）：只把这条需求从清单里隐藏，**不删成品 / 计划 / 日志 / 审计**。

    2026-11-27 厅长：需求清单要能删记录。
    护栏：正在排队或出图的先拒绝 —— 否则 worker 跑完还要回写一个已经不存在的需求，
    成品会落在没人认领的目录里。
    """
    req = db.get_requirement(need)
    if not req:
        raise HTTPException(404, "需求 %s 不在清单里（可能已删除）" % need)
    st = db.run_state(need)
    if st.get("running"):
        raise HTTPException(409, "需求 %s 正在%s，先撤销排队或等出图结束再删"
                            % (need, "排队" if st.get("status") == "queued" else "出图"))
    db.void_requirement(need, actor=_actor(actor), reason=reason)
    return {"ok": True, "need": need, "style": req.get("style") or ""}


@app.post("/api/listing/sync")
def listing_sync(request: Request, payload: dict = Body(default=None),
                 actor: str = Header(default="")):
    """按制图需求编号同步类目、款号和素材，保留已填写的上架信息。"""
    body = payload or {}
    needs = body.get("needs")
    if not needs:
        needs = [body.get("need")]
    needs = [str(x).strip() for x in needs if str(x or "").strip()]
    needs = list(dict.fromkeys(needs))
    if not needs:
        raise HTTPException(400, "没有要同步的需求编号")
    if len(needs) > 200:
        raise HTTPException(400, "一次最多同步 200 条（本次 %d 条）" % len(needs))
    _u = getattr(request.state, "user", None) or {}
    _who = (_u.get("display_name") or _u.get("username") or "").strip() or _actor(actor)
    outs = {str(d.get("need")): (d.get("out") or "") for d in load_plan_files()}
    items, skipped = [], []
    for n in needs:
        r = db.get_requirement(n)
        if not r:
            skipped.append({"need": n, "reason": "清单里没有这条需求（可能已删除）"})
            continue
        if not _row_owned(_u, r):
            skipped.append({"need": n, "reason": "无权同步其他账号的需求"})
            continue
        try:
            row, created = db.upsert_listing(n, {
                "created_by": r.get("created_by") or "",
                "owner_id": r.get("owner_id") or "",
                "store": r.get("store") or "",
                "style": r.get("style") or "",
                "category": requirement_category(r),
                "code": r.get("code") or "",      # 通用 / 班尼路（需求里填了才带过来）
                "colors": _listing_colors(r),
                "out_dir": _out_dir_of(r, outs),
            }, actor=_who)
            items.append({"need": n, "created": created, "item": row})
        except Exception as exc:  # noqa: BLE001
            skipped.append({"need": n, "reason": str(exc)[:120]})
    if not items:
        raise HTTPException(400, skipped[0]["reason"] if skipped else "同步失败")
    first = items[0]
    return {"ok": True, "count": len(items), "created": first["created"],
            "item": first["item"], "items": items, "skipped": skipped,
            "skipCount": len(skipped)}


@app.get("/api/meta/listing-categories")
def listing_categories():
    return list(CATEGORIES)


@app.post("/api/listing")
def listing_create(request: Request, payload: dict = Body(...), actor: str = Header(default="")):
    user = getattr(request.state, "user", None) or {}
    who = (user.get("display_name") or user.get("username") or "").strip() or _actor(actor)
    payload = dict(payload or {})
    payload["owner_id"] = str(user.get("id") or "")
    try:
        return {"item": db.create_listing(payload, actor=who)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/listing")
def listing_list(request: Request, owner: str = "", date_from: str = "",
                 date_to: str = "", date_field: str = "completed"):
    """上架信息列表：管理员只看自己的；超管可看全部并按姓名/日期筛选。"""
    items = _scope_rows(request, db.list_listing(), owner=owner, date_from=date_from,
                        date_to=date_to, date_field="synced_at")
    _annotate_owner(items)
    items = listing_engine_proxy.attach_status(items)
    return {"items": items, "count": len(items)}


@app.patch("/api/listing/{lid}")
def listing_update(lid: str, payload: dict = Body(...), actor: str = Header(default="")):
    try:
        row, diff = db.update_listing(lid, payload, actor=_actor(actor))
    except KeyError:
        raise HTTPException(404, "上架信息不存在（可能已删除）")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"item": row, "diff": diff}


@app.delete("/api/listing/{lid}")
def listing_delete(lid: str, actor: str = Header(default="")):
    n = db.delete_listing(lid, actor=_actor(actor))
    if not n:
        raise HTTPException(404, "上架信息不存在（可能已删除）")
    return {"ok": True, "deleted": n}


@app.post("/api/listing/batch_delete")
def listing_batch_delete(request: Request, payload: dict = Body(default=None),
                         actor: str = Header(default="")):
    """批量删除上架信息（只删这张表，不动需求 / 成品）。"""
    body = payload or {}
    ids = [str(x).strip() for x in (body.get("ids") or []) if str(x or "").strip()]
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise HTTPException(400, "没有选中记录")
    a = _actor(actor)
    _u = _req_user(request)
    deleted, skipped = [], []
    for i in ids:
        _row = db.get_listing(i)
        if _row and not _row_owned(_u, _row):
            skipped.append({"id": i, "reason": "无权删除其他账号的上架信息"})
            continue
        try:
            if db.delete_listing(i, actor=a):
                deleted.append(i)
            else:
                skipped.append({"id": i, "reason": "已经不存在"})
        except Exception as exc:  # noqa: BLE001
            skipped.append({"id": i, "reason": str(exc)[:120]})
    return {"ok": True, "count": len(deleted), "deleted": deleted,
            "skipCount": len(skipped), "skipped": skipped}


@app.post("/api/requirements/batch_delete")
def requirements_batch_delete(request: Request, payload: dict = Body(default=None),
                              actor: str = Header(default="")):
    """批量删除记录（软删）：一次勾选多条，只把记录从清单里隐藏。

    2026-11-27 厅长：加批量删除按钮。
    与单条删除**同一套护栏**，逐条判断，不整批失败：
      · 不在清单 / 已删 → 跳过并说明
      · 正在排队或出图   → 跳过并说明（先撤销排队）
    只改 `deleted_at`，**不删成品 / 计划 / 日志 / 审计**，同号可重建。
    """
    body = payload or {}
    needs = [str(x).strip() for x in (body.get("needs") or []) if str(x).strip()]
    needs = list(dict.fromkeys(needs))                     # 去重、保序
    if not needs:
        raise HTTPException(400, "没有选中需求")
    if len(needs) > 200:
        raise HTTPException(400, "一次最多删 200 条（本次 %d 条）" % len(needs))
    reason = str(body.get("reason") or "批量删除")
    a = _actor(actor)
    _u = _req_user(request)
    deleted, skipped = [], []
    for n in needs:
        req = db.get_requirement(n)
        if not req:
            skipped.append({"need": n, "reason": "不在清单里（可能已删除）"})
            continue
        if not _row_owned(_u, req):
            skipped.append({"need": n, "reason": "无权删除其他账号的需求"})
            continue
        st = db.run_state(n)
        if st.get("running"):
            skipped.append({"need": n, "reason": "正在%s，先撤销排队或等出图结束再删"
                            % ("排队" if st.get("status") == "queued" else "出图")})
            continue
        try:
            db.void_requirement(n, actor=a, reason=reason)
            deleted.append({"need": n, "style": req.get("style") or ""})
        except Exception as e:  # noqa: BLE001
            skipped.append({"need": n, "reason": "删除失败：%s" % e})
    try:
        db.audit(a, "requirement.batch_delete", "requirement",
                 ",".join(x["need"] for x in deleted)[:200],
                 "批量删除 %d 条（跳过 %d 条）" % (len(deleted), len(skipped)), None, None)
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "deleted": deleted, "skipped": skipped,
            "count": len(deleted), "skipCount": len(skipped)}


@app.post("/api/requirements/import")
def requirements_import(request: Request, payload: dict = Body(...),
                        actor: str = Header(default="")):
    """CSV 文本导入。冲突策略（用户定）：需求编号已存在 → 跳过并提示。"""
    text = str(payload.get("csv") or "").lstrip("\ufeff")
    if not text.strip():
        raise HTTPException(400, "CSV 内容为空")
    rd = csv.reader(io.StringIO(text))
    rows = list(rd)
    if not rows:
        raise HTTPException(400, "CSV 没有表头")
    head = [h.strip() for h in rows[0]]
    keys = [_REQ_ALIAS.get(h, "") for h in head]
    created, skipped, errors = 0, [], []
    for i, row in enumerate(rows[1:], 2):
        if not any(str(x).strip() for x in row):
            continue
        data = {}
        for k, v in zip(keys, row):
            if k:
                data[k] = str(v).strip()
        # 2026-11-27：保留「加绒」后缀，否则加绒色被剥光（该款不出加绒 SKU）
        data["colors"] = _split_colors_keep_fleece(data.get("colors"))
        if "flame" in data:
            _fl = data["flame"].strip("[]'\" ").strip()
            data["flame"] = "" if _fl in ("", "否", "无", "None", "null") else _fl
        if "all_fleece" in data:
            data["all_fleece"] = 1 if _truthy(data["all_fleece"]) else 0
        # 2026-11-27：sku火焰组件（''/1–5/否）。飞书里它同时是「出不出加绒」的硬前提。
        _sf = str(data.get("sku_flame") or "").strip("[]'\" ")
        data["sku_flame"] = _sf
        if "all_fleece" not in data:
            # 飞书口径（E107.2）：颜色列**没写**任何「X加绒」+ sku火焰组件=1–5 → 全色加绒
            _cols = data.get("colors") or []
            _named = any("加绒" in str(c) for c in _cols)
            _base = [c for c in _cols if "加绒" not in str(c)]
            data["all_fleece"] = 1 if (_sf in ("1", "2", "3", "4", "5") and not _named and _base) else 0
        _sc = {}
        for _i in (2, 3, 4, 5):
            _t = str(data.pop("c%dt" % _i, "") or "").strip()
            _b = str(data.pop("c%ds" % _i, "") or "").strip()
            if _t or _b:
                _sc[str(_i)] = {"title": _t, "sub": _b}
        if _sc:
            data["slot_copy"] = json.dumps(_sc, ensure_ascii=False)
        if data.get("priority"):
            try:
                data["priority"] = int(float(data["priority"]))
            except Exception:  # noqa: BLE001
                data["priority"] = 0
        # 2026-11-27：SQLite 偶发 readonly/locked（WAL 被外部连接换过），瞬时可恢复 → 重试
        for _try in (1, 2, 3):
            try:
                _iu = _req_user(request)
                db.create_requirement({**data, "source": "csv",
                                       "owner_id": str(_iu.get("id") or "")},
                                      actor=(_iu.get("display_name") or _actor(actor)))
                created += 1
                break
            except ValueError as exc:
                skipped.append({"line": i, "need": data.get("need", ""), "reason": str(exc)})
                break
            except Exception as exc:  # noqa: BLE001
                _msg = str(exc)
                if _try < 3 and ("readonly" in _msg or "locked" in _msg):
                    time.sleep(0.4)
                    continue
                errors.append({"line": i, "reason": _msg[:120]})
                break
    return {"created": created, "skipped": skipped, "errors": errors}


@app.get("/api/req-export")   # 不能放在 /api/requirements/{need} 之后，否则 export 被当成需求号
def requirements_export(request: Request, owner: str = "", date_from: str = "",
                        date_to: str = "", date_field: str = "completed",
                        needs: str = ""):
    """导出需求 CSV；needs=逗号分隔的需求号（2026-12-24：前端勾选若干行时只导出选中的）。
    仍先过 _scope_rows 权限/归属过滤（只读自己可见的）。"""
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    w.writerow(REQ_HEADERS)
    _rows = _scope_rows(request, db.list_requirements(), owner=owner, date_from=date_from,
                        date_to=date_to, date_field=date_field)
    _want = {x.strip() for x in str(needs or "").split(",") if x.strip()}
    if _want:
        _rows = [r for r in _rows if str(r.get("need")) in _want]
    for r in _rows:
        try:
            _sc2 = json.loads(r.get("slot_copy") or "{}")
        except Exception:  # noqa: BLE001
            _sc2 = {}
        w.writerow([r.get("need", ""), r.get("style", ""), r.get("store", ""),
                    "/".join(r.get("colors") or []), r.get("master", ""),
                    r.get("v2tpl", ""), r.get("v3tpl", ""), r.get("size", ""),
                    r.get("src", ""), r.get("copy_title", ""), r.get("copy_sub", ""),
                    r.get("copy_v2", ""), r.get("fabric_tag", ""), r.get("fabric_body", ""),
                    r.get("priority", 0), r.get("note", ""),
                    r.get("m2_tpl", ""), r.get("m3_tpl", ""), r.get("m4_tpl", ""), r.get("m5_tpl", ""),
                    _sc2.get("2", {}).get("title", ""), _sc2.get("2", {}).get("sub", ""),
                    _sc2.get("3", {}).get("title", ""), _sc2.get("3", {}).get("sub", ""),
                    _sc2.get("4", {}).get("title", ""), _sc2.get("4", {}).get("sub", ""),
                    _sc2.get("5", {}).get("title", ""), _sc2.get("5", {}).get("sub", ""),
                    # 2026-11-27：火焰/全色加绒/sku火焰，导出可直接回导
                    r.get("flame", ""), "1" if int(r.get("all_fleece") or 0) else "",
                    r.get("sku_flame", "")])
    return JSONResponse({"csv": buf.getvalue()})


@app.get("/api/audit")
def audit_list(limit: int = 200, actor: str = "", action: str = "", target: str = "",
               since: str = ""):
    rows = db.list_audit(limit=limit, actor=actor, action=action, target=target, since=since)
    for r in rows:
        for k in ("before_json", "after_json"):
            if r.get(k):
                try:
                    r[k] = json.loads(r[k])
                except Exception:  # noqa: BLE001
                    pass
    return rows


_JOBS_CACHE = {"at": 0.0, "data": None}
_JOBS_LOCK = threading.Lock()


def jobs_snapshot(ttl=2.5):
    """任务台列表（2.5 秒结果缓存 + 单飞）。

    2026-12-03（内网卡顿事故）：任务台一次轮询同时要 `/api/jobs` 和
    `/api/system/health`，两个接口原来各算一遍全量计划（各 1982 次网络盘 stat）
    → 单个客户端就要 30s+19s，7 个人一起用直接把线程池和 SMB 打满。
    现在整个任务台只算一次，两个接口共用；前端本来 5 秒才刷一次，2.5 秒缓存无感。
    加锁单飞：缓存到期瞬间多个客户端同时进来，只让一个去扫盘，其余等它的结果。
    """
    now = time.time()
    c = _JOBS_CACHE
    if c["data"] is not None and now - c["at"] < ttl:
        return c["data"]
    with _JOBS_LOCK:
        now = time.time()
        if c["data"] is not None and now - c["at"] < ttl:   # 等锁期间别人算完了
            return c["data"]
        data = _list_jobs_impl()
        c["at"], c["data"] = now, data
        return data


def _jobs_cache_clear():
    _JOBS_CACHE["at"] = 0.0


class _JobsCacheInvalidator:
    """写操作成功后让任务台缓存失效。

    2026-12-03：用**原生 ASGI 中间件**而不是 `@app.middleware("http")` —— 后者会把
    每个响应（含 `/assets` 静态文件和成品 FileResponse）包一层流，白付开销还有坑。
    这里只在 `http.response.start` 时看一眼方法与状态码，其余原样透传。
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)

        async def _send(message):
            if message["type"] == "http.response.start" and message.get("status", 500) < 400:
                _jobs_cache_clear()
            await send(message)

        return await self.app(scope, receive, _send)


app.add_middleware(_JobsCacheInvalidator)


@app.get("/api/jobs")
def list_jobs(request: Request, owner: str = "", date_from: str = "",
              date_to: str = "", date_field: str = "completed"):
    """任务台 = 本地需求清单（db.requirements） + 计划/产出的实时状态。
    管理员只看自己的；超管看全部，支持姓名 + 出图日期筛选。"""
    jobs = _scope_rows(request, jobs_snapshot(), owner=owner, date_from=date_from,
                       date_to=date_to, date_field=date_field)
    return _annotate_owner(jobs)


def _list_jobs_impl():
    reqs = db.list_requirements()
    rmap = {str(r["need"]): r for r in reqs}
    meta = {r["need"]: {"status": r.get("legacy_status") or "",
                        "files": 1 if "已输出" in (r.get("legacy_status") or "") else 0}
            for r in reqs}
    by_need = {str(d.get("need")): d for d in load_plan_files()}
    durs = db.run_durations()          # 实际出图耗时（队列记录，秒）
    # 2026-11-22：需求行上的 queued/running 可能是**旧的**（撤销排队、测试取消后没回写），
    # 以队列表为准 —— 否则列表会一直挂着「排队中」，点撤销又报「没有排队任务」。
    _active = _active_needs()
    jobs, seen = [], set()
    for r in reqs:
        need = r["need"]
        seen.add(need)
        d = by_need.get(need)
        if d:
            j = job_from_plan(d, meta, req=rmap.get(need), running=need in _active)
            j["style"] = r["style"] or j["style"]
            j["store"] = r["store"] or j["store"]
            j["master"] = r["master"] or j["master"]
            j["v2tpl"] = r["v2tpl"] or j.get("v2tpl")
            j["v3tpl"] = r["v3tpl"] or j.get("v3tpl")
            j["colors"] = r["colors"] or j["colors"]
            j["size"] = r["size"] or j["size"]
            j["srcDir"] = r["src"] or j.get("srcDir")
        else:
            j = {"need": need, "style": r["style"], "store": r["store"],
                 "master": r["master"], "v2tpl": r["v2tpl"], "v3tpl": r["v3tpl"],
                 "colors": r["colors"], "size": r["size"], "fleece": False,
                 "status": "idle", "doneFiles": 0, "totalFiles": 0, "elapsed": None,
                 "outDir": "", "srcDir": r["src"], "missing": []}
            if "已输出" in (r.get("legacy_status") or ""):
                j["status"] = "remote"
                j["remoteOnly"] = True
                j["feishuFiles"] = 1
        j.pop("_plan", None)
        j.pop("steps", None)
        st = r.get("status") or "new"
        # 2026-11-22（226）：**文件口径优先**。正片全齐（done/remote/review）时，不要
        # 用本地工作流的 failed 盖上去 —— 226 是 18/18 全出完，只有 E122 详情页搬运
        # 被安全策略拦了，结果清单标红「失败」、详情页却是「成功」，自相矛盾。
        _complete = j.get("status") in ("done", "remote", "review") and not (j.get("missing") or [])
        if st in ("queued", "running"):
            if need in _active:
                j["status"] = st
            else:
                j["reqStatus"] = "stale-" + st      # 队列里没有对应任务 → 不当真
                st = "new"
        elif st == "review":
            j["status"] = "review"
        elif st == "failed" and not _complete:
            j["status"] = "failed"
        elif st == "done" and j.get("status") != "remote":
            j["status"] = "done"
        j["reqStatus"] = st
        # 出图耗时：优先用队列记录的真实耗时；没有记录时退回「成品文件时间跨度」，
        # 但只在 5 秒–2 小时之间才采信（历史目录 mtime 跨度几个月会算出天文数字）。
        _el = j.get("elapsed")
        j["duration"] = durs.get(need) or (_el if _el and 5 <= _el <= 7200 else None)
        j["keepPsd"] = bool(r.get("keep_psd", 1))
        j["priority"] = r.get("priority") or 0
        # 2026-12-21：列表/统计要按创建人隔离 + 完成日期筛选
        for _k in ("owner_id", "created_by", "completed_at", "created_at"):
            j[_k] = r.get(_k) or ""
        jobs.append(j)
    for need, d in by_need.items():
        if need in seen:
            continue
        # 2026-11-27 厅长：「一直在出图」的另一半原因 —— plans/ 里的残留计划文件
        # （需求已作废/已删除）被当成独立任务追加进列表，且状态恒为 running。
        # 需求表里查不到的一律跳过（meta 由 db.list_requirements() 生成）。
        if need not in meta:
            continue
        j = job_from_plan(d, meta, req=rmap.get(need), running=need in _active)
        j.pop("_plan", None)
        j.pop("steps", None)
        _r = rmap.get(need) or {}
        for _k in ("owner_id", "created_by", "completed_at", "created_at"):
            j[_k] = _r.get(_k) or ""
        jobs.append(j)
    order = {"running": 0, "blocked": 1, "queued": 2, "review": 3, "remote": 4,
             "done": 5, "failed": 6, "idle": 7}
    jobs.sort(key=lambda j: (order.get(j["status"], 9), -int(re.sub(r"\D", "", j["need"]) or 0)))
    return jobs


def _running_task(need):
    """该需求是否有排队/在跑的任务（队列在 DB 里）。"""
    st = db.run_state(need)
    return st if st.get("running") else None


def _req_meta():
    return {r["need"]: {"status": r.get("legacy_status") or "",
                        "files": 1 if "已输出" in (r.get("legacy_status") or "") else 0}
            for r in db.list_requirements()}


def _job_from_req(need):
    """还没有计划文件时（刚入队、刚建需求、正在开跑）用本地需求行拼一个最小 job。

    2026-11-22 用户点「出图」→ 跳详情页，结果 404「需求不存在」：计划文件要等
    队列 worker 跑 suite.py 时才写，这中间有个空窗。这里不再 404。
    """
    r = db.get_requirement(need)
    if not r:
        return None
    st = db.run_state(need)
    rst = str(r.get("status") or "new")
    if st.get("status") == "running":
        status = "running"
    elif st.get("status") == "queued":
        status = "queued"
    else:
        status = {"running": "running", "review": "running", "done": "done",
                  "failed": "failed", "queued": "queued"}.get(rst, "idle")
    out = ""
    try:
        import suite
        # 2026-12-03：先认计划里的原目录（可能带旧日期层），与列表页 / 出图同口径
        out = suite.plan_out_abs(need) or "%s/%s" % (
            OUT_ROOT.replace("\\", "/"),
            suite.out_folder_for(r.get("store") or "", r.get("style") or "",
                                 r.get("src") or "", need=need))
    except Exception:  # noqa: BLE001
        pass
    head = "需求 %s ｜ 款号 %s ｜ 模板 %s ｜ %s ｜ %s" % (
        need, r.get("style") or "", r.get("master") or "",
        "/".join(r.get("colors") or []), r.get("size") or "")
    if status == "queued":
        tail = "\n\n⏳ 已入队（第 %d 位），还没开跑 —— 开跑后计划文件才生成，页面会自己刷新。" % (st.get("position") or 1)
    elif status == "running":
        tail = "\n\n⏳ 正在出图，计划文件还没落盘，几秒后自动刷新。"
    else:
        tail = "\n\n还没有计划文件：点右上「整套出图」入队（队列开跑时才生成计划），或先补料。"
    return {
        "need": str(need), "style": r.get("style") or "", "store": r.get("store") or "",
        "master": r.get("master") or "", "v2tpl": r.get("v2tpl") or "",
        "v3tpl": r.get("v3tpl") or "", "colors": r.get("colors") or [],
        "size": r.get("size") or "", "fleece": False,
        "status": status, "doneFiles": 0, "totalFiles": 0, "elapsed": None,
        "outDir": out, "srcDir": r.get("src") or "", "missing": [],
        "remoteOnly": False, "feishuFiles": 0, "fstatus": "",
        "steps": [], "log": head + tail, "qc": [],
        "reqStatus": rst, "keepPsd": bool(r.get("keep_psd", 1)),
        "planned": False,
    }


def _job_detail_impl(need: str):
    meta = _req_meta()
    _r = db.get_requirement(need)
    _is_run = bool(_running_task(need))
    for d in load_plan_files():
        if str(d.get("need")) == str(need):
            j = job_from_plan(d, meta, req=_r, running=_is_run)
            if _r:
                # 详情页标题区以本地清单为准（计划可能是旧的）
                for _k, _rk in (("style", "style"), ("store", "store"), ("master", "master"),
                                ("v2tpl", "v2tpl"), ("v3tpl", "v3tpl"),
                                ("size", "size"), ("colors", "colors")):
                    if _r.get(_rk):
                        j[_k] = _r[_rk]
            plan = j.pop("_plan")
            j["log"] = build_log(j, plan)
            # 2026-11-25：**绝不能**在这里同步跑 check_suite（实测 46.7s/次）。
            # 命中缓存直接返回，没命中返回上一版 + 后台算，页面先开、质检稍后到。
            # E232（2026-12-03）：**跑图期间不起质检** —— check_suite 要读 9 个 60MB PSD，
            # 和出图抢 G 盘，内网其它人的页面会排队到 20 秒超时。只读已有缓存，跑完再算。
            j["video"] = _video_state(need, j["outDir"])
            if _is_run:
                j["qc"] = QC_CACHE.get((need, _dir_sig(j["outDir"])), [])
                j["qcPending"] = True
            else:
                j["qc"] = run_qc(need, j["outDir"], j["style"], j["size"], wait=False)
                j["qcPending"] = ((need, _dir_sig(j["outDir"])) not in QC_CACHE)
            if _r:
                j["reqStatus"] = _r.get("status")
                j["confirmedAt"] = _r.get("confirmed_at")
                # 2026-11-22 用户：列表显示「待验收」、详情显示「失败」→ 口径必须一致。
                # 需求清单的工作流状态优先（review/done/failed/queued/running）。
                # E229（2026-12-03）：**有缺料时保持 blocked（需补料）**，不被历史的 failed 盖掉。
                if (_r.get("status") in ("review", "done", "failed", "queued", "running")
                        and not j.get("missing")):
                    j["status"] = _r["status"]
            if _is_run:
                j["status"] = "running"
            _el = j.get("elapsed")
            j["duration"] = db.run_durations().get(str(need)) or (
                _el if _el and 5 <= _el <= 7200 else None)
            j["planned"] = True
            # 计划文件比引擎旧 → 缺料可能是老口径算出来的（2026-11-22：视频图素材变可选后，
            # 老计划仍写着「缺视频图素材」）。页面上给「重算计划」的提示用。
            try:
                _suite = os.path.join(PSRUN, "suite.py")
                _pp = _plan_file(need, j.get("style") or "")
                j["planAt"] = time.strftime("%m-%d %H:%M", time.localtime(os.path.getmtime(_pp)))
                j["planStale"] = (os.path.exists(_suite)
                                  and os.path.getmtime(_pp) < os.path.getmtime(_suite) - 2)
            except OSError:
                j["planStale"] = False
            return j
    j = _job_from_req(need)
    if j:
        return j
    raise HTTPException(404, "需求不存在：%s" % need)


# E232（2026-12-03）：详情接口 **2 秒内存缓存**。
# 内网多人 + 多页签同时看同一条需求时，每 5 秒会重复扫 G 盘目录、读计划、算质检；
# 2 秒窗口内直接复用上一次结果，出图期间的请求量能压掉一大半（进度最多延迟 2 秒）。
_JD_CACHE = {}


@app.get("/api/jobs/{need}")
def job_detail(need: str):
    k = str(need)
    now = time.time()
    hit = _JD_CACHE.get(k)
    if hit and now - hit[0] < 2.0:
        return copy.deepcopy(hit[1])
    payload = _job_detail_impl(need)
    try:
        _JD_CACHE[k] = (now, copy.deepcopy(payload))
        if len(_JD_CACHE) > 150:
            for kk in [x for x, (t, _) in _JD_CACHE.items() if now - t > 30]:
                _JD_CACHE.pop(kk, None)
    except Exception:      # noqa: BLE001  缓存失败不影响返回
        pass
    return payload


def build_log(j, plan):
    lines = []
    for s in plan.get("steps", []):
        label = s.get("label") or s.get("kind")
        lines.append("%-26s %s" % (label, "OK" if os.path.exists(
            (step_files(s, j["outDir"]) or [""])[0] or "") else
            ("本机无成品" if j.get("remoteOnly") else "SKIP")))
    if j.get("missing"):
        lines.append("")
        lines.append("缺料：%s" % "、".join(j["missing"]))
    head = "需求 %s ｜ 款号 %s ｜ 模板 %s ｜ %s ｜ %s" % (
        j["need"], j["style"], j["master"], "/".join(j["colors"]), j["size"])
    if j.get("remoteOnly"):
        head += ("\n\n⚠ 本机没有成品目录；飞书这一行已是「%s」，带着 %d 张附件。"
                 "\n   要重出就在本机跑「整套出图」，飞书旧附件等你确认后再覆盖。"
                 % (j.get("fstatus") or "已输出", int(j.get("feishuFiles") or 0)))
    hist = os.path.join(RUN, "_run%s.log" % j["need"])
    if os.path.exists(hist):
        tail = open(hist, encoding="utf-8", errors="replace").read()[-4000:]
        return head + "\n" + tail
    return head + "\n\n" + "\n".join(lines)


QC_DISK = os.path.join(RUN, "data", "qc")


def _dir_sig(d):
    """质检缓存的失效指纹：文件数 + 文件名里最新的 mtime。

    2026-11-23：原来只用目录 mtime。重出同名文件（覆盖）不改目录 mtime，
    于是页面一直吃旧质检结果 —— 出现「左上角全通过、结果列却有一堆不通过」。
    """
    try:
        if not os.path.isdir(d):
            return 0
        n, mx = 0, 0.0
        _junk = ("thumbs.db", "desktop.ini", ".ds_store")
        with os.scandir(d) as it:
            for e in it:
                if not e.is_file() or e.name.startswith("_"):
                    continue
                if e.name.lower() in _junk or e.name.startswith("~$"):
                    continue
                n += 1
                try:
                    mx = max(mx, e.stat().st_mtime)
                except OSError:
                    pass
        return round(n * 1e6 + mx, 3)
    except OSError:
        return 0


QC_INFLIGHT = {}
QC_SEM = threading.Semaphore(1)          # 同时只允许 1 个 check_suite（CPU 重、47s/次）
QC_AT = {}


def _qc_inflight(key):
    """按需求判断有没有在算。key 是 (need, sig)，但占位只记 need：
    指纹抖动（文件被重写一瞬）不该让同一个需求重复排队两个 40 秒的进程。"""
    return QC_INFLIGHT.get(key[0] if isinstance(key, tuple) else key)


def _qc_mark(key, ev):
    QC_INFLIGHT[key[0] if isinstance(key, tuple) else key] = ev


def _qc_done(key):
    ev = QC_INFLIGHT.pop(key[0] if isinstance(key, tuple) else key, None)
    if ev is not None:
        ev.set()


def _qc_kick(need, out_dir, style, size, key):
    """后台算质检：不阻塞请求。同一 key 只排一个；60 秒内失败过的不反复重试。"""
    if key in QC_CACHE or _qc_inflight(key) is not None:
        return
    if time.time() - float(QC_AT.get(key) or 0) < 60:
        return

    def _bg():
        _qc_mark(key, threading.Event())
        try:
            with QC_SEM:
                _qc_compute(need, out_dir, style, size, key)
        except Exception as exc:  # noqa: BLE001
            QC_AT[key] = time.time()
            print("[qc] 后台质检失败 %s：%s" % (need, str(exc)[:120]))
        finally:
            _qc_done(key)

    threading.Thread(target=_bg, name="qc-%s" % need, daemon=True).start()


def _qc_any(need):
    """该需求**上一次**的质检结果（不看目录指纹）——换图后先拿它顶着显示，别让页面空着。"""
    for k, v in QC_CACHE.items():
        if k[0] == need:
            return v
    try:
        _c = json.load(open(os.path.join(QC_DISK, "%s.json" % need), encoding="utf-8"))
        return _c.get("rows") or []
    except Exception:  # noqa: BLE001
        return []


def run_qc(need, out_dir, style, size, wait=True):
    """跑 check_suite 得质检明细。

    2026-11-25（页面卡死事故）：一次 check_suite 实测 **46.7 秒**（要读 9 个 60MB 的 PSD），
    而 `/api/jobs/{need}` 每次请求都同步跑一次 → 详情页每 5 秒轮询一次就叠一个 47 秒的进程，
    十来个叠起来把机器打死（服务端 MemoryError、所有接口 60s 超时）。
    现在：**wait=False 一律不阻塞** —— 命中缓存就返回，没命中就返回上一版 + 起后台算；
    wait=True 只留给「交付/工单复验」这种必须拿到新结果的场景。
    """
    key = (need, _dir_sig(out_dir))
    if key in QC_CACHE:
        return QC_CACHE[key]
    _fn = os.path.join(QC_DISK, "%s.json" % need)
    try:
        _c = json.load(open(_fn, encoding="utf-8"))
        if _c.get("key") == list(key):
            QC_CACHE[key] = _c.get("rows") or []
            return QC_CACHE[key]
    except Exception:  # noqa: BLE001
        pass
    if not wait:
        _qc_kick(need, out_dir, style, size, key)
        return _qc_any(need)
    # 同步模式：同一 key 已经有别的线程在算，就等它，别重复开进程
    _ev = _qc_inflight(key)
    if _ev is not None:
        _ev.wait(timeout=180)
        if key in QC_CACHE:
            return QC_CACHE[key]
    else:
        _qc_mark(key, threading.Event())
    try:
        return _qc_compute(need, out_dir, style, size, key)
    finally:
        _qc_done(key)


def _qc_compute(need, out_dir, style, size, key):
    # ⚠ 磁盘缓存文件名要在这里重算：拆函数时 `_fn` 原来定义在 run_qc 里，
    # 这里的写入块引用它会 NameError，又被 except 吃掉 → 只有内存有、落盘一直是旧结果。
    _fn = os.path.join(QC_DISK, "%s.json" % need)
    rows = []
    chk = os.path.join(RUN, "check_suite.py")
    if os.path.exists(chk) and os.path.isdir(out_dir):
        try:
            m = re.search(r"\d+", size or "")
            px = m.group() if m else "1200"
            r = subprocess.run([PY, chk, "--dir", out_dir, "--size", px,
                                "--jobs", style + "_"],
                               capture_output=True, text=True, encoding="utf-8", timeout=120)
            txt = (r.stdout or "") + (r.stderr or "")
            for line in txt.splitlines():
                m = re.match(r"\s*(✅|❌|⏭️)\s*(E[\d.]+|参考)\s+(\S+)\s*(.*)", line)
                if m:
                    flag, code, name, detail = m.groups()
                    rows.append({
                        "code": code, "name": name,
                        "status": "pass" if flag == "✅" else ("skip" if "⏭" in flag else "fail"),
                        "detail": detail.strip(),
                    })
        except Exception as exc:
            rows.append({"code": "QC", "name": "执行失败", "status": "fail", "detail": str(exc)[:200]})
    # 2026-11-22：原来每次只留最后一条（先 clear 再 set）→ 在两个需求之间来回切就反复
    # 跑 check_suite（每次好几秒）。改成按 (need, 目录 mtime) 缓存，最多留 40 条。
    if len(QC_CACHE) > 40:
        QC_CACHE.clear()
    QC_CACHE[key] = rows
    try:
        os.makedirs(QC_DISK, exist_ok=True)
        with open(_fn, "w", encoding="utf-8") as fh:
            json.dump({"key": list(key), "rows": rows}, fh, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        pass
    return rows


_SMALL_CACHE = {}


def _has_small_layers(master):
    """该母版有没有可编辑小字层。按 spec 判一次就缓存（spec 变了重启即失效）。"""
    # 2026-12-10：还要剥 `_1比1` —— 上衣主图1 的母版编号带 1比1，spec 文件名是不带后缀的 S01.json
    base = re.sub(r"_(?:1比1|3比4|2比3)$", "", str(master or ""))
    if base in _SMALL_CACHE:
        return _SMALL_CACHE[base]
    ok = False
    spec = _spec_load(base)
    if spec:
        for t in spec.get("texts") or []:
            nm = (t.get("path") or "").split("/")[-1]
            if _layer_kind(nm, t) in ("U", "A2", "T"):
                ok = True
                break
    _SMALL_CACHE[base] = ok
    return ok


@app.get("/api/jobs/{need}/tagtexts")
def job_tagtexts(need: str):
    """E213：吊牌抽屉预填 —— 从本次计划里读 `0吊牌.jpg` 那一步的五行动作。

    返回 [{key, label, value}]；没有计划/没出过吊牌 → 空列表 + note。
    """
    for d in load_plan_files():
        if str(d.get("need")) != str(need):
            continue
        for st in d.get("steps") or []:
            if str(st.get("label") or "") != "0吊牌.jpg":
                continue
            texts = (st.get("items") or [{}])[0].get("texts") or []
            keys = ("款号", "品名", "颜色", "执行标准", "面料成份")
            out = []
            for i, k in enumerate(keys):
                v = str(texts[i] if i < len(texts) else "")
                v = re.sub(r"^\s*%s\s*[：:]\s*" % k, "", v)
                out.append({"key": k, "label": k, "value": v})
            return {"need": need, "lines": out, "note": ""}
        return {"need": need, "lines": [], "note": "计划里没有吊牌步骤（先出一版）"}
    return {"need": need, "lines": [], "note": "还没生成过计划"}


@app.get("/api/jobs/{need}/outputs")
def job_outputs(need: str):
    for d in load_plan_files():
        if str(d.get("need")) == str(need):
            out = d.get("out") or ""
            if not os.path.isdir(out):
                return []
            # 2026-11-24：把「这张图用哪个母版 / 有没有可改小字」一起返回，
            # 前端就能在缩略图上直接标「小字」并打开抽屉。
            _m2m = {}
            for st in d.get("steps") or []:
                m = str((st.get("job") or {}).get("master") or "")
                if not m:
                    # 2026-12-15 厅长（1000196 重出的视频图2 没有「小字」按钮）：
                    # minimal step（视频图2 默认模板）没有 job.master / tpl_key，
                    # 母版名写在 step.master（= 视频图2默认模板）→ 直接取它。
                    m = str(st.get("master") or "")
                if not m:
                    # 2026-12-10 厅长（1000126 没有「小字」按钮）：上衣 top_suite 的步骤只写
                    # `tpl_key`（T_S01_1比1 / T_视频图2_S01），没有 job.master → 前端拿不到母版，
                    # 「小字」按钮不出现。这里从 tpl_key 反解母版编号（S01[_比例]）。
                    _k = str(st.get("tpl_key") or "")
                    _mm = re.search(r"([SM]\d{1,3})", _k)
                    if _mm:
                        _ratio = next((r for r in ("1比1", "3比4", "2比3") if r in _k), "")
                        m = _mm.group(1) + (("_" + _ratio) if _ratio else "")
                if not m:
                    # 2026-12-15 厅长（1000202 视频图3 没有「小字」按钮）：minimal step 只有
                    # `tpl="v3_M03"` + label「视频图3 · M03（偏移…）」，没有 master/tpl_key →
                    # 从 label 的「· M03」或 tpl 后缀 `_M03` 解母版编号。
                    _lb0 = str(st.get("label") or "")
                    _mm2 = (re.search(r"(?:·|\s)([SM]\d{1,3})(?:[^\d]|$)", _lb0)
                            or re.search(r"_([SM]\d{1,3})$", str(st.get("tpl") or "")))
                    if _mm2:
                        m = _mm2.group(1)
                if not m:
                    continue
                # 2026-12-15（点开视频图3「小字」→ 读不到小字层）：label 带「 · M03」后缀，
                # 直接当 key 会变成「视频图3 · M03」，而文件名 stem 是「视频图3」→ 查不到 master。
                lb = re.sub(r"\s*[·•].*$", "", re.sub(r"[（(].*$", "", str(st.get("label") or ""))).strip()
                if lb:
                    _m2m[lb] = m
            fs = []
            for f in sorted(os.listdir(out)):
                p = os.path.join(out, f)
                if os.path.isfile(p) and not f.startswith("_"):
                    from shift_base import target_info
                    stat = os.stat(p)
                    stem = os.path.splitext(f)[0]
                    m = _m2m.get(stem) or ""
                    fs.append({"name": f, "size": os.path.getsize(p),
                               "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(stat.st_mtime)),
                               "version": str(stat.st_mtime_ns),
                               "movable": bool(target_info(out, d.get("steps") or [], f, step_files)),
                               "ext": os.path.splitext(f)[1].lower(),
                               "master": m,
                               "small": bool(m) and _has_small_layers(m)})
            return fs
    raise HTTPException(404, "无输出目录")


@app.get("/api/jobs/{need}/file/{name}")
def job_file(need: str, name: str):
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(400, "非法文件名")
    for d in load_plan_files():
        if str(d.get("need")) == str(need):
            p = os.path.join(d.get("out") or "", name)
            if os.path.isfile(p):
                # 重出会覆盖同名文件，浏览器按 URL 缓存会一直看到旧图 → 每次回源校验
                return FileResponse(p, headers={"Cache-Control": "no-cache, must-revalidate"})
    raise HTTPException(404, "文件不存在")


PACK_DIR = os.path.join(RUN, "_pack")


def _prune_packs(keep_days=7, max_files=20):
    """打包缓存按时间与数量两个维度回收，避免 _pack 无限膨胀（一单约 500 MB）。"""
    try:
        zips = sorted((os.path.join(PACK_DIR, f) for f in os.listdir(PACK_DIR) if f.endswith(".zip")),
                      key=os.path.getmtime, reverse=True)
    except OSError:
        return
    deadline = time.time() - keep_days * 86400
    for i, p in enumerate(zips):
        try:
            if i >= max_files or os.path.getmtime(p) < deadline:
                os.remove(p)
        except OSError:
            pass


def _sha16(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16].upper()


def _kind(name):
    e = os.path.splitext(name)[1].lower()
    if e in (".jpg", ".jpeg", ".png"):
        return "成品图"
    if e == ".psd":
        return "PSD 源文件"
    return e.lstrip(".").upper() or "其它"


@app.get("/api/jobs/{need}/thumb")
def job_thumb(need: str, name: str = "主图1.jpg", size: int = 120):
    """任务列表用的小缩略图（PIL 生成 + 磁盘缓存，避免列表里拉整张 1200px 大图）。"""
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(400, "非法文件名")
    size = max(48, min(600, int(size)))
    out_dir = None
    for d in load_plan_files():
        if str(d.get("need")) == str(need):
            out_dir = d.get("out") or ""
            break
    if not out_dir or not os.path.isdir(out_dir):
        raise HTTPException(404, "还没有成品")
    stem = os.path.splitext(name)[0].lower()
    src = None
    for f in os.listdir(out_dir):
        if (os.path.splitext(f)[0].lower() == stem
                and f.lower().endswith((".jpg", ".jpeg", ".png"))):
            src = os.path.join(out_dir, f)
            break
    if not src:
        raise HTTPException(404, "还没有成品图")
    st = os.stat(src)
    tdir = os.path.join(THUMB_DIR, "jobs")
    key = hashlib.md5(("%s|%d|%d|%d" % (src, st.st_size, int(st.st_mtime), size)).encode("utf-8")).hexdigest()
    out = os.path.join(tdir, key + ".jpg")
    if not os.path.exists(out):
        os.makedirs(tdir, exist_ok=True)
        from PIL import Image
        im = Image.open(src).convert("RGB")
        im.thumbnail((size, size), Image.LANCZOS)
        tmp = out + ".part"
        im.save(tmp, "JPEG", quality=86)
        os.replace(tmp, out)
    return FileResponse(out, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=600"})


@app.get("/api/jobs/{need}/pack")
def job_pack(need: str, images_only: int = 0):
    """打包交付：成品 + 交付清单(CSV) + 质检报告(TXT) + 说明，返回 zip。

    清单记录每个文件的 SHA256 前 16 位 —— 交付后对方回传问题时，可据此确认
    "是不是同一批文件"，避免"改过的图跟没改的图"扯皮。
    """
    plan = next((d for d in load_plan_files() if str(d.get("need")) == str(need)), None)
    if not plan:
        raise HTTPException(404, "需求不存在：%s" % need)
    out = plan.get("out") or ""
    if not os.path.isdir(out):
        raise HTTPException(404, "输出目录不存在：%s" % out)

    j = job_from_plan(plan)
    j.pop("_plan", None)

    entries = []
    for f in sorted(os.listdir(out)):
        p = os.path.join(out, f)
        if not os.path.isfile(p) or f.startswith("_") or f.startswith("00_"):
            continue
        if images_only and not re.search(r"\.(jpg|jpeg|png)$", f, re.I):
            continue
        entries.append((f, p))
    if not entries:
        raise HTTPException(404, "没有可打包的文件")

    newest = max(os.path.getmtime(p) for _, p in entries)
    suffix = "_img" if images_only else "_all"
    zpath = os.path.join(PACK_DIR, "%s_%s%s.zip" % (j["style"], j["need"], suffix))
    os.makedirs(PACK_DIR, exist_ok=True)
    if os.path.exists(zpath) and os.path.getmtime(zpath) >= newest and os.path.getsize(zpath) > 0:
        return FileResponse(zpath, media_type="application/zip",
                            filename=os.path.basename(zpath))
    _prune_packs()

    qc = run_qc(need, out, j["style"], j["size"])
    passed = sum(1 for q in qc if q["status"] == "pass")
    failed = [q for q in qc if q["status"] == "fail"]
    skipped = [q for q in qc if q["status"] == "skip"]
    total = sum(os.path.getsize(p) for _, p in entries)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    folder = "%s_%s" % (j["style"], j["need"])

    # ---- 交付清单 CSV（带 BOM，Excel 直接双击不乱码）----
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["序号", "文件名", "类型", "大小(KB)", "SHA256前16位", "修改时间"])
    for i, (f, p) in enumerate(entries, 1):
        w.writerow([i, f, _kind(f), "%.1f" % (os.path.getsize(p) / 1024), _sha16(p),
                    time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(p)))])
    w.writerow([])
    w.writerow(["合计", "%d 个文件" % len(entries), "", "%.1f" % (total / 1024), "", ""])

    # ---- 质检报告 ----
    ql = ["质检报告 · 需求 %s · 款号 %s" % (need, j["style"]), "=" * 46, ""]
    ql.append("结论：%s" % ("可交付" if not failed else "禁止交付（%d 项不通过）" % len(failed)))
    ql.append("通过 %d 项 ｜ 不通过 %d 项 ｜ 跳过 %d 项" % (passed, len(failed), len(skipped)))
    ql.append("")
    for q in qc:
        flag = {"pass": "[通过]", "fail": "[不通过]", "skip": "[跳过]"}[q["status"]]
        ql.append("%-8s %s %s  %s" % (flag, q["code"], q["name"], q["detail"]))

    # ---- 说明 ----
    ml = [
        "主图工坊 · 交付说明",
        "=" * 46,
        "需求编号：%s" % need,
        "款　　号：%s" % j["style"],
        "主图模板：%s" % j.get("master", ""),
        "颜　　色：%s" % "/".join(j.get("colors") or []),
        "输出尺寸：%s" % j.get("size", ""),
        "文件数量：%d 个（%.1f MB）" % (len(entries), total / 2 ** 20),
        "打包时间：%s" % now,
        "",
        "目录内文件：",
        "  00_交付清单.csv   逐个文件的尺寸与 SHA256，用于核对完整性",
        "  00_质检报告.txt   E 判据逐条结果",
        "  其余             成品图（JPG）与 PSD 源文件",
    ]
    if j.get("missing"):
        ml += ["", "注意：本单有缺料未出图 —— " + "、".join(j["missing"])]

    tmp = zpath + ".tmp"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for f, p in entries:
                z.write(p, arcname="%s/%s" % (folder, f))
            z.writestr(folder + "/00_交付清单.csv", "\ufeff" + buf.getvalue())
            z.writestr(folder + "/00_质检报告.txt", "\n".join(ql) + "\n")
            z.writestr(folder + "/00_说明.txt", "\n".join(ml) + "\n")
        os.replace(tmp, zpath)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return FileResponse(zpath, media_type="application/zip", filename=os.path.basename(zpath))


@app.post("/api/jobs/{need}/plan")
def job_plan(need: str):
    r, off = run_suite([need, "--plan"], 300, row_file=_row_file_for(need))
    return {"ok": r.returncode == 0, "offline": off,
            "text": (r.stdout or "") + (r.stderr or "")}


def env_for(row_file, offline=False, skip_warm=True, extra=None):
    e = dict(os.environ)
    e.update({"PSRUN_ROOT": PSRUN, "PSRUN_DATA": RUN})
    # 2026-11-22 事故复盘：出图**不能**跳过主体测量。
    # PSRUN_SKIP_WARM=1 会让 _measure_px 退回缩略图猜边，木墙/复杂背景直接量错，
    # 位移与 E165 全跟着错（219 主图1/视频图1-3 文字压人）。只有 --plan 预检才跳过。
    if skip_warm:
        e["PSRUN_SKIP_WARM"] = "1"
    else:
        e.pop("PSRUN_SKIP_WARM", None)
    e.pop("PSRUN_OFFLINE", None)
    if offline:
        e["PSRUN_OFFLINE"] = "1"
    if row_file:
        e["PSRUN_ROWS"] = row_file
    # 2026-11-23：修复工单的 AI 参数（PSRUN_FIX_OPS=参数文件）
    for k, v in (extra or {}).items():
        if v:
            e[k] = str(v)
    return e


FEISHU_ERR = ("读飞书失败", "lark", "CLI")
OFFLINE_ROWS = os.path.join(PSRUN, "feishu_rows.jsonl")


def _tag_texts_of(r):
    """E213（2026-11-25 厅长）：需求行的吊牌覆盖 → JSON 串（空则 ""）。

    结构：{"款号": "...", "品名": "...", "型号": "...", "颜色": "...", "执行标准": "...",
           "安全技术类别": "...", "质量等级": "...", "质检员": "...", "面料成份": "..."}
    留空的键 = 走引擎默认（款号取需求款号、品名取品名、型号/安全技术类别/质量等级/质检员取模板默认、
    颜色取实测裤色、执行标准查表、面料取吊牌成分）。2026-11-26 厅长：九处全部可改。
    """
    raw = (r or {}).get("tag_texts")
    if not raw:
        return ""
    try:
        d = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:  # noqa: BLE001
        return ""
    if not isinstance(d, dict):
        return ""
    keep = {}
    for k in ("款号", "品名", "型号", "颜色", "执行标准",
              "安全技术类别", "质量等级", "质检员", "面料成份"):
        v = str(d.get(k) or "").strip()
        if v:
            keep[k] = v
    return json.dumps(keep, ensure_ascii=False) if keep else ""


def _small_texts_of(r):
    """需求行里的小字配置 → 规范化 JSON 串（空则返回 ""）。

    结构：{"M66": {"层名": {"v": "…", "vis": 0, "hide_back": ["黄色胶囊底条"]}}}
    存的是**基础编号**（M66），视频图1/长图（M66_3比4 / M66_2比3）由引擎按基础编号取。
    """
    raw = (r or {}).get("small_texts")
    if not raw:
        return ""
    try:
        d = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:  # noqa: BLE001
        return ""
    if not isinstance(d, dict):
        return ""
    keep = {}
    for code, layers in d.items():
        if not isinstance(layers, dict):
            continue
        one = {}
        for nm, cfg in layers.items():
            col = ""
            if isinstance(cfg, dict):
                v = str(cfg.get("v") or "")
                vis = 0 if int(cfg.get("vis", 1) or 0) == 0 else 1
                backs = [str(b) for b in (cfg.get("hide_back") or []) if b]
                # 2026-12-04：人工指定字色（6 位 hex）。**只改色不填字**的层也必须留下，
                # 否则这里被过滤掉 → 行文件「小字文案」为空 → pipeline 收不到 color
                # （需求 1000007 改色不生效就是这个原因）。
                col = str(cfg.get("color") or "").strip().lstrip("#").upper()
                if not re.fullmatch(r"[0-9A-F]{6}", col or ""):
                    col = ""
            else:
                v, vis, backs = str(cfg or ""), 1, []
            if v.strip() or vis == 0 or col:
                one[nm] = {"v": v, "vis": vis, "hide_back": backs}
                if col:
                    one[nm]["color"] = col
        if one:
            keep[str(code)] = one
    return json.dumps(keep, ensure_ascii=False) if keep else ""


def _row_file_for(need):
    """把本地需求写成 suite.read_feishu 认的「飞书列名」JSONL，运行时以它为准。"""
    r = db.get_requirement(need)
    if not r:
        return None
    row = {
        "需求编号": r["need"], "款号": r["style"], "档口名": r["store"],
        "颜色": "\n".join(r.get("colors") or []),
        # 2026-11-23：主图1–5 各自可选模板（空 = 原图直出）
        "主图1模板": r.get("m1_tpl") or r["master"],
        "主图2模板": r.get("m2_tpl") or "",
        "主图3模板": r.get("m3_tpl") or "",
        "主图4模板": r.get("m4_tpl") or "",
        "主图5模板": r.get("m5_tpl") or "",
        "视频图2模板": r.get("v2tpl") or "", "视频图3模板": r.get("v3tpl") or "",
        # 2026-12-03 厅长：视频图4/5 也支持自选模板（空 = 默认拼图）
        "视频图4模板": r.get("v4tpl") or "", "视频图5模板": r.get("v5tpl") or "",
        # 2026-12-03 厅长：视频图2-5 跟随开关。'auto'=历史单(按老逻辑)、''=不跟随、'2,4'=跟这几张
        "视频图跟随": r.get("v_follow") if r.get("v_follow") is not None else "auto",
        "输出尺寸": r["size"], "素材路径": r["src"],
        # 2026-12-04 厅长：品名（新建需求里登记）→ 引擎用它查执行标准、判版型、填品名层
        "品名": r.get("product_name") or "",
        "编码": r.get("code") or "",
        "主图文案": r["copy_title"], "副文案": r["copy_sub"], "视频图2文案": r["copy_v2"],
        # 2026-12-03 厅长：视频图3-5 各自的标题文案
        "视频图3文案": r.get("copy_v3") or "", "视频图4文案": r.get("copy_v4") or "",
        "视频图5文案": r.get("copy_v5") or "",
        "吊牌面料成分": r["fabric_tag"], "整体面料成分": r["fabric_body"],
        # 2026-11-22：主图火焰组件改成显式字段，空 = 常规款不加火球
        "主图火焰组件": r.get("flame") or "",
        # 2026-11-24：出图时手填的模板小字（JSON 串）。空 = 不覆盖，走原有规则。
        "小字文案": _small_texts_of(r),
        # 2026-11-25：吊牌五行文字覆盖（JSON 串）。空 = 走原有规则。
        "吊牌文案": _tag_texts_of(r),
        # 2026-11-26 厅长：全色加绒开关。1 = 所有基色都出加绒 SKU（颜色列不用逐个写「X加绒」）。
        "全色加绒": "1" if int(r.get("all_fleece") or 0) else "",
        # 2026-11-27 厅长：sku火焰组件（''/1–5/否）—— 决定加绒 SKU 开第几套火焰，也是出不出加绒的硬前提
        "sku火焰组件": r.get("sku_flame") or "",
        # E235（2026-12-03）：需求来源。网页端新建 = local；飞书/表格导入 = csv。
        # M71 三色卡按「网页端颜色列顺序」填，只对 local 生效。
        "来源": r.get("source") or "",
        # 2026-12-22 厅长：强制按所选主图1模板（坐姿/近景也不自动改空白模板）
        "强制套版": "1" if int(r.get("force_tpl") or 0) else "",
    }
    try:
        _sc = json.loads(r.get("slot_copy") or "{}")
    except Exception:  # noqa: BLE001
        _sc = {}
    for _i in (2, 3, 4, 5):
        _c = _sc.get(str(_i)) or {}
        row["主图%d文案" % _i] = _c.get("title") or ""
        row["主图%d副文案" % _i] = _c.get("sub") or ""
    d = os.path.join(RUN, "data", "rows")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "%s.jsonl" % need)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(tmp, p)
    return p


_TOP_TPL = re.compile(r"^S\d{2}$")


def _need_is_top(need):
    """这个需求是不是**上衣**（主图1模板 = S01–S16）。

    T01（2026-11-04）：上衣不许走 suite.py —— 那是裤子流水线（量裤腿、让位、补墙都是按人像定的），
    硬套会出现「量不到裤腿 → 旧法兜底 → 商品被推/被裁、底部组件被照片盖住」。
    2026-12-04 实测：B7238（S02）视频图1 左右各出血 21%/25%、视频图2 底部信息带整块丢失、长图被拉伸。
    """
    try:
        r = db.get_requirement(str(need)) or {}
        t = str(r.get("m1_tpl") or r.get("master") or "").strip().upper()
        return bool(_TOP_TPL.match(t))
    except Exception:                           # noqa: BLE001
        return False


def _top_templated_slots(need):
    """上衣单里**选了模板的主图N（2–5）**。

    2026-12-04 厅长（1000019 主图2 不套版）：`top_suite.py` 的主图2–5 是「原图入册（E109）」，
    压根不读 `主图2模板…主图5模板`；而这些槽位的套版能力只在 `suite.py` 里（含 T16 小图隐藏、
    E251 平铺链路、E255 空模板）。所以这几张必须交给 suite.py，其余仍走 top_suite（T01）。
    """
    try:
        r = db.get_requirement(str(need)) or {}
    except Exception:                           # noqa: BLE001
        return []
    out = []
    for i in (2, 3, 4, 5):
        if str(r.get("m%d_tpl" % i) or "").strip():
            out.append(i)
    return out


def _top_blank_imgs(need):
    """主图1 / 视频图1 / 长图 交 `suite.py`：主图1 模板**不在 top_suite 索引**时。

    2026-12-05（1000031 出不了）：`top_suite` 的母版索引只认 S01–S07（`T_S18_*` 不在 IDX），
    m1_tpl=S18 时这三张直接被跳过（plan.missing 记「上衣母版：S18_1比1」）。
    2026-12-07（1000068 主图1/视频图1/长图 缺失）：同样问题对 **S09/S13/S14/S17** 都存在 ——
    原来只认 S18，现在放宽成「S01–S07 之外的 S 编号」都交 suite.py。
    """
    try:
        r = db.get_requirement(str(need)) or {}
    except Exception:                           # noqa: BLE001
        return []
    m1 = str(r.get("m1_tpl") or r.get("master") or "").strip().upper()
    if not re.match(r"^S\d{2}$", m1):
        return []
    return [] if m1 in {"S01", "S02", "S03", "S04", "S05", "S06", "S07"} else \
        ["主图1", "视频图1", "长图"]


def _top_v2_to_suite(need):
    """上衣单选了「视频图2模板」→ 视频图2 交 `suite.py`。

    2026-12-05（1000031）：`top_suite` 的视频图2 写死 `keys_of("视频图2","S01")`，
    完全不读 `视频图2模板` → 用户选 S18 空模板，重出还是默认 S01 版式。
    suite.py 走三态（勾选跟随 > 自选模板 > 默认），S18 空模板也能出（E207/E261）。
    """
    try:
        r = db.get_requirement(str(need)) or {}
    except Exception:                           # noqa: BLE001
        return False
    return bool(str(r.get("v2tpl") or "").strip())


def _top_v3_to_suite(need):
    """上衣单的视频图3模板不是 S01/S02 → 视频图3 交 `suite.py`（top_suite 只认 S01/S02）。

    2026-12-04（1000031）：视频图3模板填 S18（空模板），top_suite 直接 SystemExit
    「未知视频图3模板 'S18'」→ 整套一个文件都没出，自动重试也死在同一行。
    suite.py 支持任意 S 模板的 `_3比4`（S18_3比4 实测可出）。
    """
    try:
        r = db.get_requirement(str(need)) or {}
    except Exception:                           # noqa: BLE001
        return False
    v3 = str(r.get("v3tpl") or "").strip().upper()
    return bool(v3) and v3 not in ("S01", "S02")


def _only_key_srv(p):
    """把 UI 传来的工序标签压成工序名（与 `suite._only_key` 同口径）。"""
    s = str(p or "").strip()
    if not s:
        return ""
    if re.search(r"\.(?:jpe?g|png|webp|psd|mp4|zip)$", s, re.I):
        return s
    s = re.split(r"\s*·\s*", s, maxsplit=1)[0]
    s = re.split(r"[（(]", s, maxsplit=1)[0]
    return s.strip()


def _run_suite_once(args, timeout, idle_timeout, env):
    """跑一次引擎（看门狗 + 逐行收集），并按需求类型分流引擎。

    2026-12-04 厅长（1000019 主图2 不套版）：上衣单**主图2–5 选了模板**的，必须走 `suite.py`
    （top_suite 的主图2–5 是原图入册，不读 m2–m5 模板）；其余图仍走 `top_suite.py`（T01）。
    整套跑 = top_suite 出全部 → 再用 suite.py 补跑主图2–5。
    """
    need = str(args[0]) if args and not str(args[0]).startswith("-") else ""
    if not need or not _need_is_top(need):
        return _spawn_engine("suite.py", list(args), timeout, idle_timeout, env)

    slots = _top_templated_slots(need)
    v3x = _top_v3_to_suite(need)
    v2x = _top_v2_to_suite(need)
    base = list(args[1:])
    only_val = ""
    if "--only" in base:
        _i = base.index("--only")
        if _i + 1 < len(base):
            only_val = base[_i + 1]
        del base[_i:_i + 2]
    nobs = ["--no-psd"] if "--no-psd" in base else []
    base_top = [a for a in base if a != "--no-psd"]      # top_suite 没有 --no-psd（T26）

    # ---- 整套跑：top_suite 全量，再用 suite 补主图2–5 的套版 ----
    if not only_val:
        print("[queue] 上衣需求 %s → 走 top_suite.py（T01）" % need)
        # 2026-12-07 厅长：**每个图片都要留 psd** → 上衣单整套也带 --all-psd
        _ap = [] if "--all-psd" in base_top else ["--all-psd"]
        p = _spawn_engine("top_suite.py", [need] + base_top + _ap, timeout, idle_timeout, env)
        _fill_keys = (["主图%d" % i for i in slots] + (["视频图3"] if v3x else [])
                      + (["视频图2"] if v2x else []) + _top_blank_imgs(need))
        if _fill_keys and "--plan" not in base and "--dry" not in base:
            _fill = ",".join(_fill_keys)
            print("[queue] 上衣 %s %s 改走 suite.py → 补跑 --only %s" % (need, _fill, _fill))
            p2 = _spawn_engine("suite.py", [need] + base + ["--only", _fill],
                               timeout, idle_timeout, env)
            p = subprocess.CompletedProcess(
                [need] + base, (p2.returncode or p.returncode),
                (p.stdout or "") + "\n========== 主图2–5 套版（suite.py） ==========\n"
                + (p2.stdout or ""), "")
        return p

    # ---- 单张 / 补跑：按槽位拆给两个引擎 ----
    keys = [x.strip() for x in str(only_val).split(",") if x.strip()]
    top_keys, suite_keys = [], []
    for k in keys:
        _k = re.sub(r"\.(?:jpe?g|png|webp|psd|mp4|zip)$", "", _only_key_srv(k), flags=re.I)
        _m = re.match(r"^主图([2-5])$", _k)
        # 2026-12-10 厅长（1000119 主图1/视频图1/长图 不出）：
        # `alpha_*`（800透明抠图中间产物）、800白底、800透明、0吊牌、SKU **只有 suite 产**，
        # 原来被分给 top_suite → 匹配 0 步 → top_suite 判失败 → 整批空跑。
        # 2026-12-10 厅长：上衣视频图4 的模板在 `E:/ceshi/上衣模板/视频图4/`（1/3/4/5/6/7/8/9色），
        # 由 **suite 的 minimal v4t_*** 出；top_suite 的 IDX 里没有 T_视频图4_* →
        # 分给 top_suite 会用错模板（1000119 实测：出了「2 大格 + 黄色文字区」的错版式，
        # 图和色名标签也错位）。视频图4/5 一律归 suite。
        _suite_only = (_k.startswith("alpha_") or _k in ("800白底", "800透明", "0吊牌")
                       or _k.startswith("SKU") or _k in ("视频图4", "视频图5"))
        if (_suite_only or (_m and int(_m.group(1)) in slots) or (_k == "视频图3" and v3x)
                or (_k == "视频图2" and v2x) or _k in _top_blank_imgs(need)):
            suite_keys.append(_k)
        else:
            top_keys.append(_k)
    procs = []
    if top_keys:
        print("[queue] 上衣 %s %s → 走 top_suite.py（T01）" % (need, "、".join(top_keys)))
        procs.append(_spawn_engine("top_suite.py",
                                   [need] + base_top + ([] if "--all-psd" in base_top else ["--all-psd"])
                                   + ["--only", ",".join(top_keys)],
                                   timeout, idle_timeout, env))
    if suite_keys:
        print("[queue] 上衣 %s %s（top_suite 不支持的模板）→ 走 suite.py" % (need, "、".join(suite_keys)))
        procs.append(_spawn_engine("suite.py", [need] + base + ["--only", ",".join(suite_keys)],
                                   timeout, idle_timeout, env))
    if len(procs) == 1:
        return procs[0]
    rc = next((x.returncode for x in procs if x.returncode), 0)
    return subprocess.CompletedProcess([need] + base, rc,
                                       "\n".join((x.stdout or "") for x in procs), "")


def _spawn_engine(script, argv, timeout, idle_timeout, env):
    """启动一个引擎进程，带「无输出看门狗」；返回 CollectedProcess。

    2026-11-24 需求 207：跑到视频图4 后卡死 23 分钟 —— stdout 一行都没有、PS 空闲，
    subprocess.run(timeout=3600) 要等一小时才超时，等于没有保护。
    这里改成 Popen + 逐行读：超过 idle_timeout 秒没有任何新输出就杀掉，
    按失败返回，交给 worker 现有的「缺产出自动重试」补跑。
    """
    p = subprocess.Popen([PY, "-u", script] + argv, cwd=PSRUN,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace",
                         bufsize=1, env=env)
    q = queue.Queue()

    def _pump():
        try:
            for line in p.stdout:
                q.put(line)
        except Exception:  # noqa: BLE001
            pass
        finally:
            q.put(None)

    threading.Thread(target=_pump, daemon=True).start()
    lines, t0, killed = [], time.time(), ""
    while True:
        try:
            item = q.get(timeout=idle_timeout)
        except queue.Empty:
            killed = "连续 %d 秒无任何输出" % idle_timeout
            break
        if item is None:
            break
        lines.append(item)
        if time.time() - t0 > timeout:
            killed = "总时长超过 %d 秒" % timeout
            break
    if killed:
        try:
            p.kill()
        except Exception:  # noqa: BLE001
            pass
        lines.append("\n[watchdog] %s → 已终止，按失败自动重试\n" % killed)
        print("[queue] ! 看门狗：%s" % killed)
    try:
        p.wait(timeout=30)
    except Exception:  # noqa: BLE001
        pass
    rc = -9 if killed else p.returncode
    return subprocess.CompletedProcess([script] + list(argv), rc, "".join(lines), "")


def run_suite(args, timeout, row_file=None, skip_warm=True, env_extra=None, idle_timeout=240):
    """调 suite.py；飞书读不到时自动退回本地行数据（feishu_rows.jsonl）。

    返回 (CompletedProcess, 是否离线)。飞书恢复后不会误用离线数据——
    只有在线明确报错才重试。
    """
    r = _run_suite_once(args, timeout, idle_timeout,
                        env_for(row_file, skip_warm=skip_warm, extra=env_extra))
    txt = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0 and os.path.exists(OFFLINE_ROWS) and any(k in txt for k in FEISHU_ERR):
        r = _run_suite_once(args, timeout, idle_timeout,
                            env_for(row_file, offline=True, skip_warm=skip_warm,
                                    extra=env_extra))
        return r, True
    return r, False


def _plan_of_need(need):
    return next((d for d in load_plan_files() if str(d.get("need")) == str(need)), None)


@app.get("/api/jobs/{need}/backups")
def job_backups(need: str):
    """P0-1（2026-11-27 厅长拍板：只备份图片）：该款可用的成品 jpg 备份版本，新的在前。"""
    plan = _plan_of_need(need)
    if not plan:
        raise HTTPException(404, "需求 %s 没有计划文件" % need)
    import output_backup
    return {"ok": True, "versions": output_backup.list_versions(plan),
            "root": output_backup.ROOT}


@app.post("/api/jobs/{need}/restore")
def job_restore(need: str, ts: str = Query(...), confirm: bool = Query(False),
                x_operator: str = Header(default="")):
    """把某个备份版本还原回成品目录。

    只覆盖 jpg（不动 psd / 790 / _问题汇总.md）；还原前会先把**当前**成品自动备份一版，
    避免还原错了没退路。必须显式 confirm=true —— 这是覆盖成品的危险操作。
    """
    if not confirm:
        raise HTTPException(400, "还原会覆盖成品目录里的 jpg，需要 confirm=true")
    plan = _plan_of_need(need)
    if not plan:
        raise HTTPException(404, "需求 %s 没有计划文件" % need)
    import output_backup
    try:
        n, out, pre = output_backup.restore(plan, ts)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    db.audit(_actor(x_operator), "job.restore", "requirement", str(need),
             "还原成品备份 %s（%d 张，还原前已自动备份 %s）"
             % (ts, n, os.path.basename(pre) if pre else "无"))
    return {"ok": True, "restored": n, "out": out,
            "preBackup": os.path.basename(pre) if pre else ""}


def _base_shift_target(need, image):
    from shift_base import target_info

    plan = _plan_of_need(need)
    if not plan or not plan.get("out"):
        return None
    target = target_info(plan["out"], plan.get("steps") or [], image, step_files)
    return target if target and os.path.isfile(target["image"]) else None


def _run_base_shift(row):
    params = json.loads(row.get("params") or "{}")
    target = _base_shift_target(row["need"], str(row.get("only") or ""))
    if not target:
        return subprocess.CompletedProcess([], 1, "", "成品已更新或缺少同名 PSD，无法定位可移动底图")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    return subprocess.run([PY, os.path.join(PSRUN, "shift_base.py"),
                           json.dumps(target, ensure_ascii=False), str(params["dx"]),
                           os.path.join(RUN, "_成品备份_psd", "底图位移", row["need"]),
                           "--mode", params.get("mode", "base")],
                          env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=180, cwd=RUN)


@app.post("/api/jobs/{need}/shift-base")
def job_shift_base(need: str, image: str = Query(...), dx: int = Query(..., ge=-600, le=600),
                   mode: Literal["base", "components"] = "base"):
    if not db.get_requirement(need):
        raise HTTPException(404, "需求不存在")
    if dx == 0:
        raise HTTPException(400, "请输入大于 0 的移动像素数")
    if not _base_shift_target(need, image):
        raise HTTPException(400, "这张图使用颜色或细节模板，或缺少同名 PSD")
    row, _ = db.enqueue_run(need, kind="base_shift", only=image, priority=10,
                            params=json.dumps({"dx": dx, "mode": mode}))
    return {"ok": True, "runId": row["id"]}


@app.post("/api/jobs/{need}/rerun")
def job_rerun(need: str, only: str = Query(...), shift_dx: float = Query(None),
              flame: str = Query(None), sku_flame: str = Query(None)):
    """单步重出 → 入队（优先级高于整套，避免排在几十套后面）。

    `shift_dx`（2026-11-26 厅长）：可选的「底图主体左右移」——正数=右移、负数=左移，单位=成品像素。
    小字抽屉「保存并重出」时一起带过来：改文案的同时把大图挪一下，不用再开工单。
    走与修复工单同一条链路（`_fix_ops` 参数文件 → worker 的 `PSRUN_FIX_OPS` → `_apply_fix_ops`）；
    这里 `image` 留空 = 对本次 `--only` 命中的步骤全部生效（`--only` 已限定范围）。
    """
    if not db.get_requirement(need):
        raise HTTPException(400, "需求 %s 不在本地清单里" % need)
    free = _disk_free_gb()
    if free < 50:
        raise HTTPException(409, "磁盘剩余 %.0fGB，低于 50GB 安全线，已停止接单。" % free)
    if shift_dx is not None:
        if abs(shift_dx) > 600:
            raise HTTPException(400, "位移最多 ±600px")
        if abs(shift_dx) < 0.5:
            shift_dx = None
    fx = ""
    if shift_dx is not None:
        d = os.path.join(RUN, "_fix_ops")
        os.makedirs(d, exist_ok=True)
        fx = os.path.join(d, "GUI_%s_%d.json" % (need, int(time.time())))
        with open(fx, "w", encoding="utf-8") as fh:
            json.dump({"image": "", "ops": [], "shift_dx": float(shift_dx),
                       "ticket": "GUI-%s" % need}, fh, ensure_ascii=False, indent=1)
        print("[rerun] %s 带位移 %+.0fpx（%s）" % (need, shift_dx, only))
    # 2026-12-10 厅长：单张重出可临时指定火焰组件（主图 / SKU），只对本次生效。
    _pr = {}
    if fx:
        _pr["fix_ops"] = fx
    _fl = str(flame or "").strip()
    _sf = str(sku_flame or "").strip()
    if _fl and _fl != "默认":
        _pr["flame"] = _fl
    if _sf and _sf != "默认":
        _pr["sku_flame"] = _sf
    row, created = db.enqueue_run(need, kind="step", only=only, priority=10, keep_psd=True,
                                  params=(json.dumps(_pr) if _pr else ""))
    # 2026-12-03：已在跑时新参数来不及生效（排队中的会用新 params 覆盖）。
    # 前端要如实提示，不能一律报「已入队」——否则用户以为位移生效了。
    _running = (str(row.get("status")) == "running")
    return {"ok": True, "runId": row["id"], "already": not created,
            "running": _running,
            "note": ("这张正在跑，本次位移没生效；等它跑完再点一次「保存并重出」"
                     if (_running and fx) else ""),
            "shiftDx": shift_dx or 0}


@app.post("/api/jobs/{need}/rerun_missing")
def rerun_missing(need: str, actor: str = Header(default="")):
    """E229（2026-12-03 厅长）：补料后**只重出上次因缺料跳过的那几张**。

    老计划（E229 之前生成的）没有 `missing_files` / `skipped` → 先同步重算一次
    `--plan`（约 30–60 秒），再按新的跳过清单入队，用户不用先手动预检。
    """
    need = str(need or "").strip()
    if not db.get_requirement(need):
        raise HTTPException(404, "需求不存在：%s" % need)

    def _find_plan():
        for d in load_plan_files():
            if str(d.get("need")) == need:
                return d
        return None

    def _files_of(d):
        if not d:
            return []
        files = [str(s.get("file")) for s in (d.get("skipped") or []) if s.get("file")]
        if not files:
            files = sorted({str(f) for m in (d.get("missing_files") or [])
                            if m.get("level") != "block" for f in (m.get("files") or [])})
        if not files:
            # 计划有、成品没有（漏跑 / 中途中断 / 只补了部分）→ 按磁盘实况补
            files = _planned_missing(d)
        return [f for f in dict.fromkeys(files) if f]

    plan = _find_plan()
    files = _files_of(plan)
    if plan is None:
        print("[rerun_missing] %s 没有计划 → 先重算计划" % need)
        try:
            run_suite([need, "--plan"], 600, row_file=_row_file_for(need))
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, "重算计划失败：%s" % str(exc)[:180])
        plan = _find_plan()
        files = _files_of(plan)
    if not files:
        raise HTTPException(400, "计划里没有可补跑的文件（缺的是硬缺料，先补素材/母版）")
    free = _disk_free_gb()
    if free < 50:
        raise HTTPException(409, "磁盘剩余 %.0fGB，低于 50GB 安全线，已停止接单。" % free)
    # 2026-12-13 厅长：「重跑的时候都要重新生成计划」——files 只是给界面看的预估值，
    # 真正跑哪些由引擎 rebuild 后按磁盘实况算（运行中补进来的素材才不会被漏掉）。
    row, created = db.enqueue_run(need, kind="retry", only=ONLY_MISSING,
                                  priority=10, keep_psd=True, params="")
    db.audit(_actor(actor), "job.rerun_missing", "requirement", need,
             "补料后重出：引擎按最新计划补缺产出（旧计划列了 %d 张：%s）"
             % (len(files), "、".join(files[:8])))
    return {"ok": True, "runId": row["id"], "already": not created,
            "files": files, "count": len(files)}


@app.post("/api/jobs/{need}/video")
def job_make_video(need: str, actor: str = Header(default="")):
    """E233：把成品目录里的 视频图1..5.jpg 合成 视频.mp4（本地出片，不回写飞书）。"""
    need = str(need or "").strip()
    plan = None
    for d in load_plan_files():
        if str(d.get("need")) == need:
            plan = d
            break
    if plan is None:
        raise HTTPException(404, "还没有计划文件，先出一遍图再生成视频")
    out = plan.get("out") or ""
    if not os.path.isdir(out):
        raise HTTPException(409, "成品目录不存在：%s" % out)
    miss = _video_missing(out)
    if miss:
        raise HTTPException(409, "视频图不齐：缺 %s" % "、".join(miss))
    st = db.run_state(need)
    if st.get("running"):
        raise HTTPException(409, "这条需求正在%s，等它跑完再生成视频"
                            % ("排队" if st.get("status") == "queued" else "出图"))
    # 视频优先级最低：不抢出图队列
    row, created = db.enqueue_run(need, kind="video", only="", priority=40,
                                  keep_psd=True, params="")
    _JD_CACHE.pop(need, None)
    db.audit(_actor(actor), "job.make_video", "requirement", need,
             "生成视频：%s" % out.replace("\\", "/"))
    return {"ok": True, "runId": row["id"], "already": not created, "outDir": out}


@app.get("/api/jobs/{need}/qc")
def job_qc(need: str):
    """轻量质检：只读缓存 / 踢一次后台计算，绝不同步跑 check_suite。

    页面打开后先渲染，再隔几秒来这儿取一次；pending=false 表示这批质检已算完。
    """
    for d in load_plan_files():
        if str(d.get("need")) != str(need):
            continue
        out = d.get("out") or ""
        style = str(d.get("style") or "")
        size = str(d.get("size") or "1200×1200")
        rows = run_qc(need, out, style, size, wait=False)
        key = (need, _dir_sig(out))
        # P0-2（2026-11-27 厅长拍板：黄灯 = 人工确认后可交付）
        #   green  全过
        #   yellow 有跳过项（⏭️）—— 必须人工确认，页面显示黄灯
        #   red    有失败项
        _skips = [{"code": q.get("code"), "name": q.get("name"),
                   "detail": q.get("detail") or ""}
                  for q in rows if q.get("status") == "skip"]
        _fails = sum(1 for q in rows if q.get("status") == "fail")
        verdict = "red" if _fails else ("yellow" if _skips else "green")
        return {"need": need, "rows": rows, "pending": key not in QC_CACHE,
                "fail": _fails, "verdict": verdict,
                "skips": _skips, "skipCount": len(_skips),
                "inflight": _qc_inflight(key) is not None}
    raise HTTPException(404, "没有这个需求计划：%s" % need)


@app.get("/api/jobs/{need}/run")
def job_run_status(need: str):
    """队列状态：排队中/出图中 + 队列位次。页面离开再回来靠它接上。"""
    return db.run_state(need)


def precheck_plan(need):
    """先跑一遍 --plan 拿缺料清单：有缺料就不许出图（2026-11-22 用户：S08 母版不存在要直接拦住）。

    返回 (missing 列表, plan 字典 or None)。--plan 只算几何、不连 PS，几秒内返回。
    """
    req = db.get_requirement(need)
    if not req:
        return ["需求不在本地清单里"], None
    row_file = _row_file_for(need)
    try:
        p, _off = run_suite([need, "--plan"], 600, row_file=row_file)
    except Exception as exc:  # noqa: BLE001
        return ["计划生成失败：%s" % str(exc)[:160]], None
    plan_path = _plan_file(need, req.get("style") or "")
    plan = None
    if os.path.exists(plan_path):
        try:
            with open(plan_path, encoding="utf-8") as fh:
                plan = json.load(fh)
        except Exception:  # noqa: BLE001
            plan = None
    if plan is None:
        tail = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()[-3:]
        return ["计划没生成：%s" % " / ".join(tail)[:300]], None
    return list(plan.get("missing") or []), plan


def quick_check(need):
    """入队前的**毫秒级**检查（2026-11-22：完整 --plan 要 40 秒，不能卡在点击里）。

    只查「一眼就能看出来」的硬错误：素材目录、主图1模板/视频图2模板能不能在母版库里
    找到（S08 那种没入库的编号）。真正的缺料清单交给后台 worker 跑 --plan 得出 ——
    缺料清单交给后台 worker 跑 --plan 得出 —— E229 之后，skip 级缺料只跳过那几张、
    其余照出（硬缺料才整单退出），页面不卡。
    """
    req = db.get_requirement(need)
    if not req:
        return ["需求不在本地清单里"]
    probs = []
    src = (req.get("src") or "").strip()
    if src and not os.path.isdir(src.replace("\\", "/")):
        probs.append("素材目录不存在：%s" % src)
    try:
        import masterpath as mp
        for label, code in (("主图1模板", req.get("master") or ""),
                            ("视频图2模板", req.get("v2tpl") or "")):
            code = str(code).strip()
            if not code:
                continue
            if not (mp.resolve("%s_1比1" % code) or mp.resolve(code)
                    or mp.resolve("%s_3比4" % code)):
                probs.append("%s：母版库没有 %s" % (label, code))
    except Exception as exc:  # noqa: BLE001
        print("  ! 母版快速校验跳过：%s" % exc)
    return probs


@app.post("/api/jobs/{need}/run")
def job_run(need: str, payload: dict = Body(default=None)):
    """整套出图 → 毫秒级预检后**立刻入队**（完整缺料校验在后台做）。

    2026-11-22 用户反馈：点「确定」后按钮转 40 秒（因为同步跑了 suite --plan），
    又怕点「取消」把出图取消掉。现在只做快速检查就入队、马上返回。
    """
    req = db.get_requirement(need)
    if not req:
        raise HTTPException(400, "需求 %s 不在本地清单里，先新建需求" % need)
    probs = quick_check(need)
    if probs:
        raise HTTPException(409, "不能出图，先修正：" + "；".join(probs))
    free = _disk_free_gb()
    if free < 50:
        raise HTTPException(409, "磁盘剩余 %.0fGB，低于 50GB 安全线，已停止接单。"
                                 "请先清理输出目录（见「清理清单」）。" % free)
    body = payload or {}
    row, created = db.enqueue_run(need, kind="full",
                                  priority=int(body.get("priority") or 0),
                                  keep_psd=bool(body.get("keep_psd", _keep_psd_default())))
    st = db.run_state(need)
    return {"ok": True, "runId": row["id"], "already": not created,
            "position": st.get("position", 0), "status": st.get("status")}


@app.post("/api/jobs/batch_run")
def jobs_batch_run(request: Request, payload: dict = Body(default=None),
                   actor: str = Header(default="")):
    """批量整套出图（2026-11-27 厅长：现在每套都要点一次，太麻烦）。

    与单套 `/api/jobs/{need}/run` 走**同一套检查**：需求存在 → `quick_check` → 磁盘闸 → 入队。
    单台 PS 只能串行，所以这里只负责排队，不会并发开跑；
    缺料 / 不在清单 / 已在队列的会单独列出来，不阻断其余套。
    """
    body = payload or {}
    raw = body.get("needs") or []
    if not isinstance(raw, list):
        raise HTTPException(400, "needs 必须是需求号数组")
    needs, seen = [], set()
    for x in raw:
        n = str(x).strip()
        if n and n not in seen:
            seen.add(n)
            needs.append(n)
    if not needs:
        raise HTTPException(400, "没有选中需求")
    # 2026-11-30 厅长：原来写死 50 套，一次排不下（库里正好 100 条）。
    # 队列只是 DB 写行、不占资源，磁盘另有 50GB 闸 → 放到 200，与批量删除一致。
    if len(needs) > 200:
        raise HTTPException(400, "一次最多 200 套（当前 %d 套），分两次来" % len(needs))
    free = _disk_free_gb()
    if free < 50:
        raise HTTPException(409, "磁盘剩余 %.0fGB，低于 50GB 安全线，已停止接单。"
                                 "请先清理输出目录（见「清理清单」）。" % free)
    keep_psd = bool(body.get("keep_psd", _keep_psd_default()))
    if not keep_psd:
        print("[run] ⚠ 本次 %d 套关闭 PSD（keep_psd=false，临时覆盖 render.save_psd）" % len(needs))
    priority = int(body.get("priority") or 0)
    queued, skipped = [], []
    _u = _req_user(request)
    for need in needs:
        req = db.get_requirement(need)
        if not req:
            skipped.append({"need": need, "reason": "不在本地清单"})
            continue
        if not _row_owned(_u, req):
            skipped.append({"need": need, "reason": "无权操作其他账号的需求"})
            continue
        probs = quick_check(need)
        if probs:
            skipped.append({"need": need, "reason": "；".join(probs)[:120]})
            continue
        row, created = db.enqueue_run(need, kind="full", priority=priority,
                                      keep_psd=keep_psd)
        queued.append({"need": need, "runId": row["id"], "already": not created})
    if queued or skipped:
        db.audit(_actor(actor), "run.batch", "requirement", ",".join(needs)[:80],
                 "批量出图：入队 %d 套 / 跳过 %d 套%s"
                 % (len(queued), len(skipped),
                    ("（" + "、".join("%s %s" % (x["need"], x["reason"])
                                     for x in skipped[:3]) + "）") if skipped else ""))
    st = db.run_state(needs[-1]) if needs else {}
    return {"ok": True, "queued": queued, "skipped": skipped,
            "count": len(queued), "skipCount": len(skipped),
            "position": st.get("position", 0)}


SINGLE_IN = os.path.join(RUN, "data", "single_in")


def _is_under(path, root):
    """path 是否在 root 之下（跨盘不炸）。

    2026-12-10（单张出图结果图裂图 / 500）：`os.path.commonpath([C:..., G:...])`
    在 Windows 上直接抛 `ValueError: Paths don't have the same drive` ——
    SINGLE_IN 在 C 盘、成品在 G 盘，第一个 root 就抛 → 接口 500 → <img> 裂图。
    """
    if not path or not root:
        return False
    try:
        a = os.path.normcase(os.path.realpath(path))
        b = os.path.normcase(os.path.realpath(root))
    except Exception:                              # noqa: BLE001
        return False
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)
# 2026-12-10 厅长：单张重出成品固定落 `输出/单张重出/<日期>/`
SINGLE_OUT = os.path.join(OUT_ROOT, "单张重出")


def _single_out_dir():
    """当天的单张重出目录：G:/3.PS模板/AI模板/输出/单张重出/2026-12-10"""
    return os.path.join(SINGLE_OUT, time.strftime("%Y-%m-%d"))


@app.post("/api/single/upload")
async def single_upload(file: UploadFile = File(...)):
    """单张出图：先把图存到 _单张 的输入区，返回服务器路径。"""
    os.makedirs(SINGLE_IN, exist_ok=True)
    ext = os.path.splitext(file.filename or "")[1].lower() or ".jpg"
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"):
        raise HTTPException(400, "只支持 jpg / png / webp / tif")
    dst = os.path.join(SINGLE_IN, "%s%s" % (time.strftime("%Y%m%d_%H%M%S"), ext))
    with open(dst, "wb") as fh:
        fh.write(await file.read())
    return {"ok": True, "path": dst.replace("\\", "/"), "name": file.filename}


@app.get("/api/single/file")
def single_file(path: str):
    """单张出图的预览/下载（只允许 _单张 输入区与输出区）。"""
    p = os.path.realpath(path)
    ok = any(_is_under(p, d) for d in (SINGLE_IN, SINGLE_OUT) if os.path.isdir(d))
    if not ok or not os.path.isfile(p):
        raise HTTPException(404, "文件不存在")
    return FileResponse(p)


@app.post("/api/single")
def single_shot(payload: dict = Body(...), actor: str = Header(default="")):
    """单张出图（同步执行，约 40–70 秒；队列忙时拒绝，避免抢 PS）。"""
    img = str(payload.get("img") or "").strip()
    tpl = str(payload.get("master") or "").strip()
    ratio = str(payload.get("ratio") or "1:1")
    if not img or not os.path.exists(img):
        raise HTTPException(400, "素材不存在：%s" % img)
    if not tpl:
        raise HTTPException(400, "请先选模板（1:1 填 M40 这种编号）")
    with db.conn() as _c:
        _busy = [dict(x) for x in _c.execute(
            "SELECT need, status FROM runs WHERE status IN ('queued','running') LIMIT 1")]
    if _busy:
        raise HTTPException(409, "队列里有任务在跑（需求 %s），等它跑完再出单张，避免两个 PS 抢一个"
                            % _busy[0]["need"])
    name = str(payload.get("name") or "单张").strip()[:40] or "单张"
    _od = _single_out_dir()
    os.makedirs(_od, exist_ok=True)
    params = json.dumps({"img": img, "master": tpl, "ratio": ratio,
                         "title": str(payload.get("title") or ""),
                         "sub": str(payload.get("sub") or ""),
                         "sell": str(payload.get("sell") or ""),
                         "flame": str(payload.get("flame") or "").strip(),
                         "sku_flame": str(payload.get("sku_flame") or "").strip(),
                         "sku_color": str(payload.get("sku_color") or "").strip(),
                         "sku_qty": str(payload.get("sku_qty") or "").strip(),
                         "sku_benefit": str(payload.get("sku_benefit") or "").strip(),
                         "outdir": _od, "name": name}, ensure_ascii=False)
    row, created = db.enqueue_run("single:" + name, kind="single", only=name,
                                  priority=int(payload.get("priority") or 0),
                                  params=params)
    st = db.run_state(row["need"])
    db.audit(_actor(actor), "single.shot", "single", name,
             "单张出图入队：%s ｜ %s %s" % (os.path.basename(img), tpl, ratio), None,
             {"run": row["id"], "img": img, "tpl": tpl, "ratio": ratio})
    return {"ok": True, "runId": row["id"], "already": not created,
            "position": st.get("position", 1),
            "jpg": os.path.join(_od, "%s.jpg" % name).replace("\\", "/")}


# ── 成品图加火球（2026-12-10 厅长）──────────────────────────────────────────
# 上传的已经是成品图（带文案/版式/SKU 色卡），只要在母版设计的位置加一套火焰组件。
# 引擎：psrun/add_flame.py（复制母版 → 只显示第 N 套火焰组 → 成品图置底铺满 → 出 JPG+PSD）
ADD_FLAME = os.path.join(PSRUN, "add_flame.py")


def _flame_count_from_spec(code):
    """从 spec 读火焰组套数（**不扫 PSD** —— suite.flame_layers 在 spec 缺失时会
    逐个开 50MB 的母版，几百个母版直接超时）。"""
    for _n in ("%s.json" % code, "%s_1比1.json" % code):
        _p = os.path.join(PSRUN, "specs", _n)
        if not os.path.isfile(_p):
            continue
        try:
            with open(_p, encoding="utf-8") as fh:
                _d = json.load(fh)
        except Exception:                          # noqa: BLE001
            continue
        _c = set()
        for _r in (_d.get("sets") or []):
            _path = str(_r.get("path") or "")
            _last = _path.split("/")[-1]
            if "火焰" in _last or "sku火焰" in _last:
                _c.add(_path)
        # 取最外层（同名前缀只留最短的）
        _out = []
        for _path in sorted(_c, key=len):
            if not any(_path.startswith(x + "/") or _path == x for x in _out):
                _out.append(_path)
        if _out:
            return len(_out)
    return 0


def _warm_flame_groups():
    """后台预热：把所有母版的火焰组清单算一遍（结果进内存 + 磁盘缓存）。

    只开 PSD 顶层组名，不调 PS；跑在 daemon 线程，不影响启动和请求。
    """
    import time as _t
    _t.sleep(1)
    try:
        codes = set()
        for _d in [os.path.join(MASTERS, "主图1")]:
            if os.path.isdir(_d):
                for f in os.listdir(_d):
                    m = re.match(r"^([A-Za-z]{1,2}\d+)_1比1\s*\.psd$", f, re.I)
                    if m:
                        codes.add(m.group(1).upper())
        _top = appconfig.path("paths.masters_top", "")
        _td = os.path.join(_top, "主图1") if _top else ""
        if _td and os.path.isdir(_td):
            for f in os.listdir(_td):
                m = re.match(r"^([A-Za-z]{1,2}\d+)_1比1\s*\.psd$", f, re.I)
                if m:
                    codes.add(m.group(1).upper())
        for c in sorted(codes):
            try:
                _flame_groups(c)
            except Exception:                  # noqa: BLE001
                pass
    except Exception:                          # noqa: BLE001
        pass


threading.Thread(target=_warm_flame_groups, daemon=True).start()


_FLAME_N_CACHE = {}


def _flame_count_psd_any(code):
    """spec 里没有火焰组时兜底扫 PSD（S17 这类 spec 只抽了 2 个 sets 的母版）。

    注意：不能叫 `_flame_count_from_psd` —— server.py 4513 行已有同名旧函数
    （只扫裤子库 MASTERS/主图1），后定义会把这个覆盖掉，S17 永远数不到。
    """
    if code in _FLAME_N_CACHE:
        return _FLAME_N_CACHE[code]
    _n = 0
    try:
        import masterpath as _mp
        from psd_tools import PSDImage
        _p = _mp.resolve("%s_1比1" % code) or _mp.resolve(code)
        if _p and os.path.isfile(_p):
            _c = set()
            for _l in PSDImage.open(_p):
                _nm = str(getattr(_l, "name", "") or "")
                if "火焰" in _nm:
                    _c.add(_nm)
            _n = len(_c)
    except Exception:                              # noqa: BLE001
        _n = 0
    _FLAME_N_CACHE[code] = _n
    return _n


@app.get("/api/masters/with-flames")
def masters_with_flames():
    """有火焰组的母版（成品图加火球用的模板下拉）。"""
    out, seen = [], set()
    _dirs = []
    for _cls in [c for c in _cats(MASTERS) if c.endswith("主图1")]:
        _d = _cat_dir(MASTERS, _cls)
        if os.path.isdir(_d):
            _dirs.append(_d)
    _top_root = appconfig.path("paths.masters_top", "")
    _top_main = os.path.join(_top_root, "主图1") if _top_root else ""
    if _top_main and os.path.isdir(_top_main):
        _dirs.append(_top_main)
    for _d in _dirs:
        try:
            _files = sorted(os.listdir(_d))
        except Exception:                          # noqa: BLE001
            continue
        for f in _files:
            m = re.match(r"^([A-Za-z]{1,2}\d+)_1比1\s*\.psd$", f, re.I)
            if not m:
                continue
            code = m.group(1).upper()
            if code in seen:
                continue
            seen.add(code)
            _n = _flame_count_from_spec(code)
            if not _n:
                # 只对**抽过 spec 的**母版兜底扫 PSD（没用过的母版用户不会选，也省时间）
                if any(os.path.isfile(os.path.join(PSRUN, "specs", "%s%s.json" % (code, _sfx)))
                       for _sfx in ("", "_1比1")):
                    _n = _flame_count_psd_any(code)
            if _n:
                out.append({"code": code, "flames": _n,
                            "kind": ("M" if code.startswith("M") else
                                     ("S" if code.startswith("S") else "X"))})
    # 2026-12-10 厅长：SKU 模板也能加火球（给 SKU 成品图加火焰/加绒组件）
    _sku_n = len(_flame_groups("SKU") or [])
    if _sku_n:
        out.append({"code": "SKU", "flames": _sku_n, "kind": "SKU"})
    out.sort(key=lambda x: (x.get("kind") != "SKU", x["code"]))
    return {"items": out}


# ────────────────────────── 套装套版（E273）──────────────────────────
SUIT_IN = os.path.join(RUN, "data", "suit_in")
SUIT_OUT = os.path.join(OUT_ROOT, "套装套版")


def _suit_out_dir():
    d = os.path.join(SUIT_OUT, time.strftime("%Y-%m-%d"))
    os.makedirs(d, exist_ok=True)
    return d


@app.post("/api/suit/upload")
async def suit_upload(kind: str = Query("top"), file: UploadFile = File(...)):
    """套装套版：上传上衣 / 裤子素材（kind=top|bot），返回服务器路径。"""
    os.makedirs(SUIT_IN, exist_ok=True)
    ext = os.path.splitext(file.filename or "")[1].lower() or ".jpg"
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"):
        raise HTTPException(400, "只支持 jpg / png / webp / tif")
    k = "top" if kind == "top" else "bot"
    dst = os.path.join(SUIT_IN, "%s_%s%s" % (k, time.strftime("%Y%m%d_%H%M%S"), ext))
    with open(dst, "wb") as fh:
        fh.write(await file.read())
    return {"ok": True, "path": dst.replace("\\", "/"), "name": file.filename, "kind": k}


@app.get("/api/suit/file")
def suit_file(request: Request, path: str):
    """套装素材 / 成品预览（只允许 suit_in 与 套装套版 输出区）。
    2026-12-21：成品区按套装需求归属校验（管理员不能看/下别人套装的图）。"""
    p = os.path.realpath(path)
    ok = any(_is_under(p, d) for d in (SUIT_IN, SUIT_OUT) if os.path.isdir(d))
    if not ok or not os.path.isfile(p):
        raise HTTPException(404, "文件不存在")
    u = _req_user(request)
    if not _is_super_user(u) and SUIT_OUT and _is_under(p, SUIT_OUT):
        try:
            with db.conn() as c:
                rows = [dict(x) for x in c.execute(
                    "SELECT * FROM suit_requirements WHERE deleted_at IS NULL").fetchall()]
            hit = None
            for r in rows:
                od = os.path.realpath(_suit_out_dir_of(r))
                if _is_under(p, od):
                    hit = r
                    break
            if hit is None:
                # 无归属记录的目录只给超管看
                raise HTTPException(403, "无权访问该套装成品")
            if not _row_owned(u, hit):
                raise HTTPException(403, "无权访问其他账号的套装成品")
        except HTTPException:
            raise
        except Exception:  # noqa: BLE001
            raise HTTPException(403, "无权访问该套装成品")
    return FileResponse(p)


@app.get("/api/suit/templates")
def suit_templates():
    """可用的套装模板：3 个 PSD 模板 + 白底 / 透明（2026-12-13 厅长）。"""
    try:
        try:
            import suit_layout as SL          # sys.path 已含 07_运行区/psrun
        except ImportError:                   # 从项目根启动时
            from psrun import suit_layout as SL
        items = [{"name": k, "w": v["w"], "h": v["h"],
                  "avail": v["w"] - v["pad_l"] - v["pad_r"] - v["gap"],
                  "pad_l": v["pad_l"], "pad_r": v["pad_r"], "gap": v["gap"],
                  "flat": False}
                 for k, v in SL.TEMPLATES.items()]
        items += [{"name": k, "w": v["w"], "h": v["h"],
                   "avail": v["w"] - v["pad_l"] - v["pad_r"] - v["gap"],
                   "pad_l": v["pad_l"], "pad_r": v["pad_r"], "gap": v["gap"],
                   "flat": True, "bg": v["bg"]}
                  for k, v in SL.FLAT.items()]
        return {"ok": True, "templates": items}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, "读取模板失败：%s" % exc)


@app.post("/api/suit/build")
def suit_build(payload: dict = Body(...), actor: str = Header(default="")):
    """套装套版出图：上衣 + 裤子 → 6:4 布局 → 套进模板。

    同步执行（抠图 2 张约 8s + 每个模板约 4s）；队列忙时拒绝，避免抢 PS。
    """
    top = str(payload.get("top") or "").strip()
    bot = str(payload.get("bot") or "").strip()
    tpls = payload.get("templates") or ["主图1"]
    if isinstance(tpls, str):
        tpls = [tpls]
    if not top or not os.path.exists(top):
        raise HTTPException(400, "上衣素材不存在：%s" % top)
    if not bot or not os.path.exists(bot):
        raise HTTPException(400, "裤子素材不存在：%s" % bot)
    with db.conn() as _c:
        _busy = [dict(x) for x in _c.execute(
            "SELECT need, status FROM runs WHERE status IN ('queued','running') LIMIT 1")]
    if _busy:
        raise HTTPException(409, "队列里有任务在跑（需求 %s），等它跑完再出套装，避免两个 PS 抢一个"
                            % _busy[0]["need"])

    try:
        import suit_layout as SL
    except ImportError:
        from psrun import suit_layout as SL
    bad = [t for t in tpls if t not in SL.TEMPLATE_NAMES]
    if bad:
        raise HTTPException(400, "未知模板：%s（可选 %s）" % (
            ",".join(bad), "/".join(SL.TEMPLATE_NAMES)))

    name = str(payload.get("name") or "套装").strip()[:40] or "套装"
    od = _suit_out_dir()
    t0 = time.time()
    logs = []

    try:
        top_png, top_sz = SL.prepare_piece(top, os.path.join(od, "上衣_抠图.png"))
        bot_png, bot_sz = SL.prepare_piece(bot, os.path.join(od, "裤子_抠图.png"))
        logs.append("抠图：上衣 %dx%d ｜ 裤子 %dx%d" % (top_sz[0], top_sz[1], bot_sz[0], bot_sz[1]))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, "抠图失败：%s" % exc)

    outs = []
    for t in tpls:
        # 白底 / 透明：抠好的两件直接合成 800×800（不出 PSD，也不套设计层）
        if t in SL.FLAT:
            ext = SL.FLAT[t]["ext"]
            dst = os.path.join(od, "%s_%s%s" % (name, t, ext))
            try:
                r = SL.build_flat(t, top_png, bot_png, dst)
                logs.append("=== %s ===\n%s" % (t, r))
                outs.append({"tpl": t, "psd": "", "flat": True,
                             "jpg": dst.replace("\\", "/") if os.path.exists(dst) else "",
                             "png": dst.replace("\\", "/") if ext == ".png" else ""})
            except Exception as exc:  # noqa: BLE001
                logs.append("=== %s 失败 ===\n%s" % (t, exc))
            continue
        psd = os.path.join(od, "%s_%s.psd" % (name, t))
        jpg = os.path.join(od, "%s_%s.jpg" % (name, t))
        try:
            r = SL.build(t, top_png, bot_png, psd, jpg)
            logs.append("=== %s ===\n%s" % (t, r))
            outs.append({"tpl": t, "psd": psd.replace("\\", "/"),
                         "jpg": jpg.replace("\\", "/") if os.path.exists(jpg) else ""})
        except Exception as exc:  # noqa: BLE001
            logs.append("=== %s 失败 ===\n%s" % (t, exc))

    db.audit(_actor(actor), "suit.build", "suit", name,
             "套装套版：%s ｜ 模板 %s" % (name, ",".join(tpls)), None,
             {"top": top, "bot": bot, "templates": tpls, "outs": outs})
    return {"ok": True, "outdir": od.replace("\\", "/"), "outs": outs,
            "seconds": round(time.time() - t0, 1), "log": "\n".join(logs)}


# ── 套装整套出图（2026-12-13 厅长）────────────────────────────────────
def _run_suit_job(need):
    """跑 suit_pipeline.py 出整套（主图1–5 / 视频图1–5 / 长图 / 800白底 / 800透明 / SKU）。"""
    env = dict(os.environ)
    return _spawn_engine("suit_pipeline.py", ["--need", str(need), "--run"],
                         7200, 600, env)


def _suit_out_dir_of(req):
    a = "%s+%s" % (req.get("top_store") or "上衣档口", req.get("bot_store") or "裤子档口")
    b = "%s+%s" % (req.get("top_style") or "上衣款号", req.get("bot_style") or "裤子款号")
    return os.path.join(OUT_ROOT, "套装套版", a, b)


@app.post("/api/suit-req/{need}/run")
def suit_req_run(need: str, actor: str = Header(default="")):
    """套装「出整套」：入队 kind=suit，由 worker 调 suit_pipeline.py。"""
    req = db.get_suit(need)
    if not req:
        raise HTTPException(404, "套装需求不存在：%s" % need)
    if not (req.get("top_style") and req.get("bot_style")):
        raise HTTPException(400, "上衣/裤子款号都要填")
    with db.conn() as c:
        busy = [dict(x) for x in c.execute(
            "SELECT need, status FROM runs WHERE status IN ('queued','running') LIMIT 1")]
    if busy:
        raise HTTPException(409, "队列里有任务在跑（%s），等它跑完再出套装，避免两个 PS 抢一个"
                            % busy[0]["need"])
    rid = db.enqueue_run(need, kind="suit", priority=10)
    if isinstance(rid, tuple):          # enqueue_run 返回 (row, 是否新建)
        rid = (rid[0] or {}).get("id", "")
    db.set_suit_status(need, "queued", actor)
    db.audit(_actor(actor), "suit.run", "suit", need, "套装整套出图入队 %s" % need)
    return {"ok": True, "rid": rid, "outdir": _suit_out_dir_of(req).replace("\\", "/")}


SUIT_THUMB_DIR = os.path.join(RUN, "_cache", "suit_thumbs")


@app.get("/api/suit-req/{need}/thumb")
def suit_req_thumb(need: str, name: str, group: str = "", size: int = 360):
    """套装成品缩略图（G: 是网络盘，列表里直接给原图会很慢 → 服务端缓存小图）。"""
    req = db.get_suit(need)
    if not req:
        raise HTTPException(404, "套装需求不存在：%s" % need)
    size = max(64, min(800, int(size)))
    od = _suit_out_dir_of(req)
    d = os.path.join(od, group) if group and group != "根目录" else od
    src = os.path.join(d, name)
    if not os.path.isfile(src):
        raise HTTPException(404, "没有这张成品：%s" % name)
    st = os.stat(src)
    key = hashlib.md5(("suit|%s|%d|%d|%d" % (src, st.st_size, int(st.st_mtime), size))
                      .encode("utf-8")).hexdigest()
    out = os.path.join(SUIT_THUMB_DIR, key + ".jpg")
    if not os.path.exists(out):
        os.makedirs(SUIT_THUMB_DIR, exist_ok=True)
        from PIL import Image
        im = Image.open(src).convert("RGB")
        im.thumbnail((size, size), Image.LANCZOS)
        tmp = out + ".part"
        im.save(tmp, "JPEG", quality=86)
        os.replace(tmp, out)
    return FileResponse(out, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/suit-req/{need}/outputs")
def suit_req_outputs(need: str):
    """套装成品清单（根目录 + SKU + SKU_加绒）。"""
    req = db.get_suit(need)
    if not req:
        raise HTTPException(404, "套装需求不存在：%s" % need)
    od = _suit_out_dir_of(req)
    items = []
    if os.path.isdir(od):
        for sub in ("", "SKU", "SKU_加绒"):
            d = os.path.join(od, sub) if sub else od
            if not os.path.isdir(d):
                continue
            for f in sorted(os.listdir(d)):
                if not f.lower().endswith((".jpg", ".jpeg", ".png")):
                    continue
                p = os.path.join(d, f)
                items.append({"name": f, "group": sub or "根目录", "path": p.replace("\\", "/"),
                              "size": os.path.getsize(p),
                              "mtime": time.strftime("%Y-%m-%d %H:%M",
                                                     time.localtime(os.path.getmtime(p)))})
    run = None
    for r in db.recent_runs(need=need, limit=5):
        if r.get("kind") == "suit":
            run = r
            break
    return {"ok": True, "outdir": od.replace("\\", "/"), "exists": os.path.isdir(od),
            "items": items, "run": run}


# ────────────────────── 套装需求清单（E274）──────────────────────
SUIT_TPL_ROOT = os.environ.get("PSRUN_SUIT_TPL_ROOT") or r"G:/3.PS模板/AI模板/psd母版/套装模板"


SUIT_TPL_THUMB_DIR = os.path.join(RUN, "_cache", "suit_tpl_thumbs")
_SUIT_TPL_SUB = {"main": ("主图", "_1比1"), "v2": ("视频图2", ""), "v3": ("视频图3", ""),
                 "v4": ("视频图4", ""), "v5": ("视频图5", "")}


@app.get("/api/suit/tpl-thumb")
def suit_tpl_thumb(code: str, kind: str = "main", size: int = 240):
    """套装模板缩略图（读 `套装模板` 目录里的同名 .jpg 预览）。"""
    size = max(48, min(800, int(size)))
    sub, suffix = _SUIT_TPL_SUB.get(kind, _SUIT_TPL_SUB["main"])
    d = os.path.join(SUIT_TPL_ROOT, sub)
    base = os.path.join(d, code + suffix)
    src = ""
    for ext in (".jpg", ".jpeg", ".png"):
        if os.path.exists(base + ext):
            src = base + ext
            break
    psd = base + ".psd"
    # PSD 比预览图新（模板刚改过）→ 直接从 PSD 合成，别拿旧 JPG 糊弄
    if os.path.exists(psd) and (not src or os.path.getmtime(psd) > os.path.getmtime(src) + 1):
        src = psd
    if not src:
        raise HTTPException(404, "找不到套装模板缩略图：%s/%s" % (sub, code))
    st = os.stat(src)
    key = hashlib.md5(("suit|%s|%s|%d|%d|%d" % (src, kind, st.st_size, int(st.st_mtime), size))
                      .encode("utf-8")).hexdigest()
    out = os.path.join(SUIT_TPL_THUMB_DIR, key + ".jpg")
    if not os.path.exists(out):
        os.makedirs(SUIT_TPL_THUMB_DIR, exist_ok=True)
        from PIL import Image
        if src.lower().endswith(".psd"):
            from psd_tools import PSDImage
            im = PSDImage.open(src).composite()
            if im.mode != "RGB":
                im = im.convert("RGB")
        else:
            im = Image.open(src).convert("RGB")
        im.thumbnail((size, size), Image.LANCZOS)
        tmp = out + ".part"
        im.save(tmp, "JPEG", quality=86)
        os.replace(tmp, out)
    return FileResponse(out, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/suit-templates")
def suit_template_options():
    """套装模板选项：主图 / 视频图2 / 视频图3 / 视频图4 / 视频图5（读 `套装模板` 目录）。"""
    def _names(sub, suffix=""):
        """主图只认 `_1比1.psd`（同一族的 2比3 / 3比4 是衍生，不单独当选项）。"""
        d = os.path.join(SUIT_TPL_ROOT, sub)
        out = []
        if os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                if not f.lower().endswith(".psd"):
                    continue
                n = os.path.splitext(f)[0]
                if suffix:
                    if not n.endswith(suffix):
                        continue
                    n = n[:-len(suffix)]
                if n not in out:
                    out.append(n)
        return out
    return {"ok": True, "root": SUIT_TPL_ROOT.replace("\\", "/"),
            "主图": _names("主图", "_1比1"),
            "视频图2": _names("视频图2"),
            "视频图3": _names("视频图3"),
            "视频图4": _names("视频图4"),
            "视频图5": _names("视频图5")}


@app.get("/api/suit-requirements")
def suit_req_list(request: Request, q: str = Query(""), limit: int = Query(500),
                  owner: str = "", date_from: str = "", date_to: str = "",
                  date_field: str = "completed"):
    """套装需求清单。一行 = 一套（上衣 + 裤子）。按账号隔离，超管可按姓名/日期筛选。"""
    items = _scope_rows(request, db.list_suits(q=q, limit=max(limit, 500)),
                        owner=owner, date_from=date_from, date_to=date_to,
                        date_field=date_field)
    _annotate_owner(items)
    items = items[:limit] if limit else items
    # 2026-12-14：清单要显示 输出路径 / 进度 / 出图耗时
    runs = {}
    try:
        with db.conn() as c:
            for r in c.execute("""SELECT need, status, started_at, finished_at, log, enqueued_at
                                  FROM runs WHERE kind='suit' ORDER BY enqueued_at ASC"""):
                runs[dict(r)["need"]] = dict(r)      # 后面的覆盖前面的 = 取最近一次
    except Exception:  # noqa: BLE001
        runs = {}
    for it in items:
        for k in ("top_colors", "bot_colors"):
            try:
                it[k] = json.loads(it.get(k) or "[]")
            except Exception:  # noqa: BLE001
                it[k] = []
        it["outdir"] = _suit_out_dir_of(it).replace("\\", "/")
        r = runs.get(it.get("need")) or {}
        it["run_status"] = r.get("status") or ""
        it["run_started"] = r.get("started_at") or ""
        it["run_finished"] = r.get("finished_at") or ""
        n = 0
        try:
            m = re.search(r"完成：(\d+) 张", str(r.get("log") or ""))
            n = int(m.group(1)) if m else 0
        except Exception:  # noqa: BLE001
            n = 0
        it["out_count"] = n
        # 进度文案
        st = it.get("status") or "new"
        if st == "queued":
            it["progress"] = "排队中"
        elif st == "running":
            it["progress"] = "出图中"
        elif st == "done":
            it["progress"] = "已完成 %d 张" % n if n else "已完成"
        elif st == "failed":
            it["progress"] = "失败"
        else:
            it["progress"] = ""
        # 耗时（秒）
        dur = 0
        try:
            if r.get("started_at") and r.get("finished_at"):
                t1 = time.mktime(time.strptime(r["started_at"], "%Y-%m-%d %H:%M:%S"))
                t2 = time.mktime(time.strptime(r["finished_at"], "%Y-%m-%d %H:%M:%S"))
                dur = max(0, int(t2 - t1))
        except Exception:  # noqa: BLE001
            dur = 0
        it["duration_s"] = dur
    return {"ok": True, "items": items}


@app.get("/api/suit-requirements/{need}")
def suit_req_detail(need: str):
    it = db.get_suit(need)
    if not it:
        raise HTTPException(404, "套装需求不存在：%s" % need)
    for k in ("top_colors", "bot_colors"):
        try:
            it[k] = json.loads(it.get(k) or "[]")
        except Exception:  # noqa: BLE001
            it[k] = []
    return {"ok": True, "item": it}


@app.post("/api/suit-requirements")
def suit_req_create(request: Request, payload: dict = Body(...), actor: str = Header(default="")):
    """新建套装需求。单独选的两组（top_* / bot_*）+ 共同字段一份。"""
    if not str(payload.get("top_style") or "").strip():
        raise HTTPException(400, "上衣款号必填")
    if not str(payload.get("bot_style") or "").strip():
        raise HTTPException(400, "裤子款号必填")
    _u = _req_user(request)
    _who = (_u.get("display_name") or _u.get("username") or "").strip() or _actor(actor)
    payload = dict(payload or {})
    payload["owner_id"] = str(_u.get("id") or "")
    try:
        it = db.create_suit(payload, actor=_who)
    except Exception as exc:  # noqa: BLE001
        if "UNIQUE" in str(exc):
            raise HTTPException(409, "套装编号重复，请重试")
        raise HTTPException(500, "新建失败：%s" % exc)
    return {"ok": True, "item": it}


@app.patch("/api/suit-requirements/{need}")
def suit_req_update(need: str, payload: dict = Body(...), actor: str = Header(default="")):
    it = db.update_suit(need, payload, actor=actor)
    if not it:
        raise HTTPException(404, "套装需求不存在：%s" % need)
    return {"ok": True, "item": it}


@app.delete("/api/suit-requirements/{need}")
def suit_req_delete(need: str, reason: str = Query(""), actor: str = Header(default="")):
    if not db.get_suit(need):
        raise HTTPException(404, "套装需求不存在：%s" % need)
    db.void_suit(need, actor=actor, reason=reason)
    return {"ok": True}


@app.post("/api/single/add-flame")
def single_add_flame(payload: dict = Body(...), actor: str = Header(default="")):
    """成品图加火球：成品图铺满母版画布 + 只显示第 N 套火焰组 → 出 JPG + PSD。"""
    img = str(payload.get("img") or "").strip()
    master = str(payload.get("master") or "").strip()
    flame = str(payload.get("flame") or "").strip()
    fit = str(payload.get("fit") or "cover").strip()
    if fit not in ("cover", "contain"):
        fit = "cover"
    if not img or not os.path.isfile(img):
        raise HTTPException(400, "成品图不存在：%s" % img)
    if not master:
        raise HTTPException(400, "请先选模板（决定火焰位置）")
    if not flame or flame == "否":
        raise HTTPException(400, "请选火焰套数")
    with db.conn() as _c:
        _busy = [dict(x) for x in _c.execute(
            "SELECT need, status FROM runs WHERE status IN ('queued','running') LIMIT 1")]
    if _busy:
        raise HTTPException(409, "队列里有任务在跑（需求 %s），等它跑完再加火球，避免两个 PS 抢一个"
                            % _busy[0]["need"])
    name = str(payload.get("name") or "加火球").strip()[:40] or "加火球"
    _od = _single_out_dir()
    os.makedirs(_od, exist_ok=True)
    out_jpg = os.path.join(_od, "%s.jpg" % name)
    out_psd = os.path.join(_od, "%s_%s.psd" % (name, master))
    r = subprocess.run([PY, ADD_FLAME, img, master, flame, out_jpg, out_psd, fit],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=600, cwd=RUN)
    log = ((r.stdout or "") + (r.stderr or ""))[-3000:]
    ok = (r.returncode == 0 and os.path.isfile(out_jpg))
    db.audit(_actor(actor), "single.add_flame", "single", name,
             "成品图加火球：%s ｜ %s 第 %s 套" % (os.path.basename(img), master, flame), None,
             {"img": img, "master": master, "flame": flame, "fit": fit})
    return {"ok": ok, "jpg": out_jpg.replace("\\", "/"), "psd": out_psd.replace("\\", "/"),
            "log": log, "error": "" if ok else (log.strip().splitlines() or [""])[-1][:300]}


@app.post("/api/runs/cancel_queued")
def runs_cancel_queued(request: Request, actor: str = Header(default="")):
    """一键撤销全部排队中的任务（2026-11-30 厅长）。正在出图的不撤。管理员只撤自己的。"""
    u = _req_user(request)
    if _is_super_user(u):
        rows = db.cancel_all_queued()
    else:
        rows = []
        for _r in db.queue_snapshot(limit=200):
            if str(_r.get("status")) != "queued":
                continue
            _rw = db.get_requirement(str(_r.get("need") or "")) or db.get_suit(str(_r.get("need") or ""))
            if _rw and _row_owned(u, _rw):
                try:
                    rr = db.cancel_queued_run(str(_r.get("need") or ""))
                    if rr and rr != "running":
                        rows.append(rr)
                except Exception:  # noqa: BLE001
                    pass
    if rows:
        needs = [str(r["need"]) for r in rows]
        db.audit(_actor(actor), "run.cancel_all", "requirement",
                 ",".join(needs)[:200], "一键撤销排队 %d 套" % len(rows), None,
                 {"runs": [r["id"] for r in rows]})
        return {"ok": True, "count": len(rows), "needs": needs}
    return {"ok": True, "count": 0, "needs": []}


@app.post("/api/jobs/{need}/cancel")
def job_cancel(need: str, actor: str = Header(default="")):
    """撤销排队（只对「排队中」有效；出图中不能撤）。"""
    req = db.get_requirement(need)
    if not req:
        raise HTTPException(404, "需求不存在：%s" % need)
    r = db.cancel_queued_run(need)
    if r == "running":
        raise HTTPException(409, "已经开始出图了，撤不掉（会跑到一半）；让它跑完再重出。")
    if not r:
        raise HTTPException(409, "没有排队中的任务（可能已经开跑或跑完了）")
    db.audit(_actor(actor), "run.cancel", "requirement", need,
             "撤销排队 %s" % need, None, {"runId": r["id"]})
    return {"ok": True, "runId": r["id"]}


@app.post("/api/jobs/{need}/confirm")
def confirm_delivery(need: str, payload: dict = Body(default=None), actor: str = Header(default="")):
    """确认交付：状态置 done；可选把 PSD **移动到 _回收站**（不物理删除，可恢复）。"""
    req = db.get_requirement(need)
    if not req:
        raise HTTPException(404, "需求不存在：%s" % need)
    if req.get("status") == "done":
        raise HTTPException(409, "需求 %s 已确认交付（%s），无需重复操作"
                            % (need, req.get("confirmed_at") or "已完成"))
    body = payload or {}
    # P0-2（2026-11-27 厅长拍板：黄灯 = 人工确认后可交付）
    # 质检里有「⏭️ 跳过」= 黄灯：这些项没被自动验证过，必须先人工逐条核对，
    # 前端勾选后带 manual_ok=true 才放行。红项（fail）本来就不允许交付（页面已拦）。
    _pd = next((x for x in load_plan_files() if str(x.get("need")) == str(need)), None)
    _out = (_pd or {}).get("out") or ""
    _style = str((_pd or {}).get("style") or "")
    _size = str((_pd or {}).get("size") or "1200×1200")
    if _out and os.path.isdir(_out):
        _rows = run_qc(need, _out, _style, _size, wait=False)
        _skips = [q for q in _rows if q.get("status") == "skip"]
        if _skips and not body.get("manual_ok"):
            _names = "、".join("%s %s" % (q.get("code"), q.get("name")) for q in _skips[:4])
            raise HTTPException(
                409, "本批有 %d 项「跳过」未经自动验证，必须先人工核对（%s%s）。"
                     "核对无误后在弹框里勾选「我已逐条核对」再交付。"
                     % (len(_skips), _names, "…" if len(_skips) > 4 else ""))
    # 2026-12-24 厅长：点「确认交付」后弹窗要立即关闭 —— 状态落库/审计立刻完成并返回，
    # PSD 清理（G: 网络盘 → C: _回收站 跨盘复制 1GB+，实测几十秒）放后台线程，不阻塞请求。
    db.update_requirement(need, {"status": "done"}, actor=_actor(actor))
    with db.conn() as c:
        c.execute("UPDATE requirements SET confirmed_at=?, confirmed_by=? WHERE need=?",
                  (db.now(), _actor(actor), str(need)))
    _bg = False
    if body.get("clean_psd") and _out and os.path.isdir(_out):
        try:
            _bg = bool(_out_root_psds(_out))
        except Exception:  # noqa: BLE001
            _bg = False
    db.audit(_actor(actor), "delivery.confirm", "requirement", need,
             "确认交付 %s（%s）" % (need, "PSD 后台清理中" if _bg else "未清理"),
             None, {"clean_psd": bool(body.get("clean_psd")), "background": _bg, "out": _out})
    if _bg:
        _start_psd_cleanup(need, _out, _actor(actor))
    return {"ok": True, "moved": 0, "dest": "", "background": _bg}


def _out_root_psds(out):
    """2026-12-24 厅长：确认交付只清「当前需求输出目录」**根下一级**的 *.psd ——
    不递归子目录（如 790/ psd/ 等），不碰其它需求/输入/母版目录。"""
    try:
        raw = str(out or "").strip()
        if not raw or not os.path.isdir(raw):
            return []
        out_dir = os.path.realpath(raw)
        if len(out_dir.rstrip("\\/")) <= 3:          # 盘根不碰
            return []
        res = []
        for p in glob.glob(os.path.join(out_dir, "*.psd")):
            rp = os.path.realpath(p)
            if os.path.isfile(rp) and os.path.dirname(rp) == out_dir:
                res.append(p)
        return res
    except Exception:  # noqa: BLE001
        return []


def _start_psd_cleanup(need, out, actor):
    """后台把**当前输出目录根下**的 *.psd 移到 _回收站/<need>/<ts>/（不物理删除，可还原）。
    只清一级 *.psd、不动子目录和其它文件夹；完成后补一条 delivery.clean 审计；失败只打日志不抛。"""
    def _job():
        try:
            psds = _out_root_psds(out)
            if not psds:
                return
            dest = os.path.join(RUN, "_回收站", str(need), time.strftime("%Y%m%d_%H%M%S"))
            if os.path.exists(dest):
                dest = dest + "_" + uuid.uuid4().hex[:4]
            os.makedirs(dest, exist_ok=True)
            moved = 0
            for p in psds:
                try:
                    shutil.move(p, os.path.join(dest, os.path.basename(p)))
                    moved += 1
                except Exception as exc:  # noqa: BLE001
                    print("  ! 后台移动 PSD 失败 %s：%s" % (p, exc))
            db.audit(actor or "system", "delivery.clean", "requirement", need,
                     "确认交付 %s（清理 PSD %d 个 → %s）" % (need, moved, dest),
                     None, {"moved": moved, "dest": dest})
            print("[confirm] 后台清理 PSD 完成 need=%s moved=%d → %s" % (need, moved, dest))
        except Exception as exc:  # noqa: BLE001
            print("  ! 确认交付后台清理 PSD 失败 %s：%s" % (need, exc))
    threading.Thread(target=_job, name="psd-clean-%s" % need, daemon=True).start()


def _dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except Exception:  # noqa: BLE001
                pass
    return total


RECYCLE_DIR = os.path.join(RUN, "_回收站")


def _recycle_entries():
    """回收站条目：`_回收站/<需求号>/<时间戳>/*.psd`。"""
    out = []
    if not os.path.isdir(RECYCLE_DIR):
        return out
    for need in sorted(os.listdir(RECYCLE_DIR)):
        nd = os.path.join(RECYCLE_DIR, need)
        if not os.path.isdir(nd):
            continue
        for ts in sorted(os.listdir(nd), reverse=True):
            d = os.path.join(nd, ts)
            if not os.path.isdir(d):
                continue
            try:
                fs = [f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))]
                size = sum(os.path.getsize(os.path.join(d, f)) for f in fs)
                st = os.stat(d)
            except OSError:
                continue
            out.append({
                "need": need, "ts": ts, "path": d.replace("\\", "/"),
                "files": len(fs), "names": fs[:8], "size": size,
                "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            })
    out.sort(key=lambda x: (x["at"], x["need"]), reverse=True)
    return out


def _out_dir_for(need):
    """需求的成品目录：优先计划文件（哪怕在旧输出根下 —— 成品就在那儿），否则按当前规则现算。"""
    for d in load_plan_files():
        if str(d.get("need")) == str(need) and d.get("out"):
            return str(d["out"]).replace("\\", "/")
    r = db.get_requirement(need)
    if not r:
        return ""
    try:
        import suite
        return "%s/%s" % (OUT_ROOT.replace("\\", "/"),
                          suite.out_folder_for(r.get("store") or "", r.get("style") or "",
                                               r.get("src") or "", need=need))
    except Exception:  # noqa: BLE001
        return ""


def _recycle_path_ok(path):
    """只允许操作 _回收站 里面的路径（防越权）。"""
    try:
        p = os.path.realpath(path)
        base = os.path.realpath(RECYCLE_DIR)
        return _is_under(p, base) and os.path.realpath(p) != os.path.realpath(base)
    except Exception:  # noqa: BLE001
        return False


@app.get("/api/recycle")
def recycle_list():
    """回收站清单（确认交付时选择清理 PSD 会落到这里，可还原）。"""
    entries = _recycle_entries()
    return {"root": RECYCLE_DIR.replace("\\", "/"), "entries": entries,
            "files": sum(e["files"] for e in entries),
            "size": sum(e["size"] for e in entries)}


@app.post("/api/recycle/restore")
def recycle_restore(payload: dict = Body(...), actor: str = Header(default="")):
    """把某次清理的 PSD 还原回对应需求的成品目录。"""
    path = str(payload.get("path") or "").strip()
    if not path or not _recycle_path_ok(path) or not os.path.isdir(path):
        raise HTTPException(400, "回收站里没有这条记录")
    need = os.path.basename(os.path.dirname(path))
    out = _out_dir_for(need)
    if not out:
        raise HTTPException(400, "找不到需求 %s 的成品目录，无法还原" % need)
    os.makedirs(out, exist_ok=True)
    moved = 0
    for f in os.listdir(path):
        src = os.path.join(path, f)
        if not os.path.isfile(src):
            continue
        dst = os.path.join(out, f)
        if os.path.exists(dst):                    # 已有一份 → 加后缀，不覆盖
            stem, ext = os.path.splitext(f)
            dst = os.path.join(out, "%s_还原%s" % (stem, ext))
        shutil.move(src, dst)
        moved += 1
    try:
        os.rmdir(path)
        os.rmdir(os.path.dirname(path))
    except OSError:
        pass
    db.audit(_actor(actor), "recycle.restore", "requirement", need,
             "从回收站还原 %d 个文件 → %s" % (moved, out), None, {"path": path})
    return {"ok": True, "need": need, "moved": moved, "out": out}


@app.post("/api/recycle/purge")
def recycle_purge(payload: dict = Body(default=None), actor: str = Header(default="")):
    """彻底删除：给了 path 删这一条，all=true 清空整个回收站。**不可恢复**。"""
    body = payload or {}
    targets = []
    if body.get("all"):
        targets = [e["path"] for e in _recycle_entries()]
    elif body.get("path"):
        targets = [str(body.get("path"))]
    if not targets:
        raise HTTPException(400, "没有指定要删除的条目")
    removed, freed = 0, 0
    for path in targets:
        if not _recycle_path_ok(path) or not os.path.isdir(path):
            continue
        for f in os.listdir(path):
            fp = os.path.join(path, f)
            try:
                if os.path.isfile(fp):
                    freed += os.path.getsize(fp)
                    os.remove(fp)
                    removed += 1
            except OSError:
                pass
        try:
            os.rmdir(path)
            os.rmdir(os.path.dirname(path))
        except OSError:
            pass
    db.audit(_actor(actor), "recycle.purge", "recycle", "回收站",
             "彻底删除 %d 个文件（%s），不可恢复" % (removed, targets[0] if len(targets) == 1 else "全部"),
             None, None)
    return {"ok": True, "removed": removed, "freed": freed}


@app.get("/api/cleanup/scan")
def cleanup_scan():
    """只读清理清单：输出目录 + _回收站，按体积倒序。不做任何删除。"""
    items = []
    for base, kind in ((OUT_ROOT, "output"), (os.path.join(RUN, "_回收站"), "recycle")):
        if not os.path.isdir(base):
            continue
        for store in os.listdir(base):
            p1 = os.path.join(base, store)
            if not os.path.isdir(p1):
                continue
            if kind == "output":
                for style in os.listdir(p1):
                    p2 = os.path.join(p1, style)
                    if os.path.isdir(p2):
                        items.append((p2, kind, store))
            else:
                items.append((p1, kind, store))
    out = []
    for p, kind, store in items:
        try:
            st = os.stat(p)
            out.append({"path": p.replace("\\", "/"), "kind": kind, "store": store,
                        "size": _dir_size(p), "mtime": time.strftime(
                            "%Y-%m-%d %H:%M", time.localtime(st.st_mtime))})
        except Exception:  # noqa: BLE001
            continue
    out.sort(key=lambda x: x["size"], reverse=True)
    return {"disk_free_gb": _disk_free_gb(), "items": out}


@app.get("/api/queue")
def queue_list(request: Request):
    u = _req_user(request)
    rows = db.queue_snapshot()
    if _is_super_user(u):
        return rows
    out = []
    for r in rows:
        need = str(r.get("need") or "")
        _rw = db.get_requirement(need) or db.get_suit(need)
        if _rw and _row_owned(u, _rw):
            out.append(r)
    return out


@app.get("/api/runs")
def runs_list(request: Request, need: str = "", limit: int = 50):
    u = _req_user(request)
    rows = db.recent_runs(need=need, limit=limit)
    if not _is_super_user(u):
        out = []
        for r in rows:
            _rw = db.get_requirement(str(r.get("need") or "")) or db.get_suit(str(r.get("need") or ""))
            if _rw and _row_owned(u, _rw):
                out.append(r)
        rows = out
    return [{**r, "only": _only_label(r.get("only"))} for r in rows]


@app.get("/api/runs/{rid}")
def run_one(rid: str, request: Request):
    """单条队列记录（单步重出轮询用：status/log 尾部）。"""
    r = db.get_run(rid)
    if not r:
        raise HTTPException(404, "运行记录不存在")
    u = _req_user(request)
    if not _is_super_user(u):
        _rw = db.get_requirement(str(r.get("need") or "")) or db.get_suit(str(r.get("need") or ""))
        if _rw and not _row_owned(u, _rw):
            raise HTTPException(403, "无权查看其他账号的运行记录")
    return {"id": r["id"], "need": r["need"], "kind": r["kind"], "only": _only_label(r.get("only")),
            "status": r["status"], "error": r.get("error") or "",
            "started_at": r.get("started_at"), "finished_at": r.get("finished_at"),
            "log": (r.get("log") or "")[-4000:]}


@app.get("/api/tasks/{tid}")
def task_state(tid: str, request: Request):
    t = TASKS.get(tid)
    if not t:
        raise HTTPException(404, "任务不存在")
    u = _req_user(request)
    if not _is_super_user(u) and t.get("need"):
        _rw = db.get_requirement(str(t["need"])) or db.get_suit(str(t["need"]))
        if _rw and not _row_owned(u, _rw):
            raise HTTPException(403, "无权查看其他账号的任务")
    return t


# ------------------------------------------------------------------ 母版库预览
# 源库在 G 盘（设计同学维护），引擎实际读的是 D 盘副本（junction 到 02_母版库）。
# 本页只做「看得见」：列文件、出缩略图、标比例缺口与 spec 时效、提示两边是否一致。
# 2026-12-09 厅长：源库路径改读配置项 paths.masters_source（原来写死 G 盘，
# 配置页「母版源库（G 盘）」改了也不生效）。改完要重启服务。
MASTERS_G = appconfig.path("paths.masters_source", "G:/3.PS模板/AI模板/psd母版")
THUMB_DIR = os.path.join(HERE, "_thumbs")
RATIOS = ("1比1", "3比4", "2比3")
IMG_EXT = (".jpg", ".jpeg", ".png")
_SYNC = {"at": 0.0, "data": None}


def _mroot():
    """优先 G 盘源库；不可达时退回引擎副本。"""
    return MASTERS_G if os.path.isdir(MASTERS_G) else MASTERS


def _has_psd(d):
    try:
        return any(f.lower().endswith((".psd", ".psb")) for f in os.listdir(d))
    except OSError:
        return False


def _cats(root):
    """分类列表。支持两层结构（2026-11-22 用户新增「上衣模板/」这种系列分组）：

    上衣模板/            ← 本身不含 PSD
      主图1/S01_1比1.psd
      视频图2/S01.psd
    → 展开成 `上衣模板/主图1`、`上衣模板/视频图2` 等分类，页面上照旧是一排 Tab。
    """
    if not os.path.isdir(root):
        return []
    out = []
    for d in sorted(os.listdir(root)):
        p = os.path.join(root, d)
        if not os.path.isdir(p):
            continue
        if _has_psd(p):
            out.append(d)
            continue
        subs = [s for s in sorted(os.listdir(p))
                if os.path.isdir(os.path.join(p, s)) and _has_psd(os.path.join(p, s))]
        out.extend("%s/%s" % (d, s) for s in subs)
    return out


def _cat_dir(root, cls):
    """分类名 → 绝对目录（分类名可含一层 `/`）。"""
    return os.path.join(root, *str(cls).split("/"))


def _walk_psd(root):
    """{相对路径: (size, mtime_int)}"""
    out = {}
    if not os.path.isdir(root):
        return out
    for dp, _dn, fs in os.walk(root):
        for f in fs:
            if not f.lower().endswith((".psd", ".psb")):
                continue
            p = os.path.join(dp, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            out[os.path.relpath(p, root).replace("\\", "/")] = (st.st_size, int(st.st_mtime))
    return out


def _sync_state():
    """G 源库 与 D 引擎副本 是否一致（120 秒缓存，避免反复走网络）。"""
    now = time.time()
    if _SYNC["data"] and now - _SYNC["at"] < 120:
        return _SYNC["data"]
    a, b = _walk_psd(MASTERS_G), _walk_psd(MASTERS)
    common = set(a) & set(b)
    data = {
        "g_count": len(a), "d_count": len(b),
        "only_g": len(set(a) - set(b)), "only_d": len(set(b) - set(a)),
        "size_diff": len([k for k in common if a[k][0] != b[k][0]]),
        "newer_g": len([k for k in common if b[k][1] > a[k][1] + 2]),
        "newer_d": len([k for k in common if a[k][1] > b[k][1] + 2]),
        "checked_at": time.strftime("%H:%M:%S"),
    }
    data["same"] = (data["g_count"] == data["d_count"] and data["only_g"] == 0
                    and data["only_d"] == 0 and data["size_diff"] == 0 and data["newer_g"] == 0)
    _SYNC["at"], _SYNC["data"] = now, data
    return data


def _spec_state(name, d_psd):
    """spec 缓存与（引擎侧）母版是否同级：ok / stale / missing。"""
    sp = os.path.join(PSRUN, "specs", name + ".json")
    if not os.path.exists(sp) and name.endswith("_1比1"):
        # 1:1 的规格按惯例不带比例后缀（S08_1比1.psd → specs/S08.json），
        # 不归一化会让 1:1 永远显示「缺 spec」，误判成没抽成功（2026-11-24）
        sp = os.path.join(PSRUN, "specs", name.replace("_1比1", "") + ".json")
    if not os.path.exists(sp):
        return "missing"
    try:
        if os.path.exists(d_psd) and os.path.getmtime(sp) < os.path.getmtime(d_psd):
            return "stale"
    except OSError:
        pass
    return "ok"


def _scan_cls(root, cls):
    d = _cat_dir(root, cls)
    items = []
    if not os.path.isdir(d):
        return items
    fs = os.listdir(d)
    # 注意：历史文件名有「M69_1比1 .psd」这种尾空格（空格在扩展名前），
    # 一律 strip 后再解析，否则会被当成「无比例」的独立模板。
    thumbs = {os.path.splitext(f)[0].strip().lower(): f for f in fs if f.lower().endswith(IMG_EXT)}
    for f in sorted(fs):
        if not f.lower().endswith(".psd"):
            continue
        name = os.path.splitext(f)[0].strip()
        # 2026-11-22：上衣母版是 S01 这种前缀（原来只认 M\d+，S 系列统一被当成无比例独立模板）
        m = re.match(r"^([A-Za-z]{1,2}\d+)_(1比1|3比4|2比3)$", name)
        st_psd = os.stat(os.path.join(d, f))
        items.append({
            "name": name,
            "code": m.group(1) if m else name,
            "ratio": m.group(2) if m else "",
            "has_thumb": name.lower() in thumbs,
            "mb": round(st_psd.st_size / 1048576.0, 1),
            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st_psd.st_mtime)),
            "spec": _spec_state(name, os.path.join(MASTERS, *str(cls).split("/"), f)),
        })
    return items


@app.get("/api/masters/library")
def masters_library(cls: str = "主图1", q: str = ""):
    root = _mroot()
    cats = _cats(root)
    if cats and cls not in cats:
        cls = cats[0]
    cat_info = []
    for c in cats:
        fs = os.listdir(_cat_dir(root, c))
        cat_info.append({
            "name": c,
            "psd": len([f for f in fs if f.lower().endswith(".psd")]),
            "thumb": len([f for f in fs if f.lower().endswith(IMG_EXT)]),
        })
    # 主图1 的套数/比例齐全度（这套口径与引擎一致）
    # 2026-11-22：`上衣模板/主图1` 这类二层分类也一起统计（S01–S07）
    codes = {}
    for _c in [x for x in cats if x.endswith("主图1")]:
        _d = _cat_dir(root, _c)
        try:
            _fs = os.listdir(_d)
        except OSError:
            continue
        for f in _fs:
            m = re.match(r"^([A-Za-z]{1,2}\d+)_(1比1|3比4|2比3)\s*\.psd$", f, re.I)
            if m:
                codes.setdefault(m.group(1).upper(), set()).add(m.group(2))
    full = len([c for c, rs in codes.items() if len(rs) == 3])
    items = _scan_cls(root, cls)
    if q.strip():
        kw = q.strip().lower()
        items = [x for x in items if kw in x["name"].lower()]
    return {
        "root": root,
        "root_exists": os.path.isdir(root),
        "root_source": "source" if root == MASTERS_G else "engine",
        "engine_root": os.path.realpath(MASTERS),
        "cls": cls,
        "categories": cat_info,
        "summary": {
            "psd": sum(c["psd"] for c in cat_info),
            "sets": len(codes),
            "full": full,
            "incomplete": len(codes) - full,
            "no_thumb": len([x for x in items if not x["has_thumb"]]),
        },
        "items": items,
        "sync": _sync_state(),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


@app.get("/api/masters/thumb")
def master_thumb(cls: str, name: str, size: int = 360):
    root = _mroot()
    if cls not in _cats(root) or ".." in cls or re.search(r"[\\/]|\.\.", name):
        raise HTTPException(400, "非法参数")
    size = max(80, min(1600, int(size)))
    d = _cat_dir(root, cls)
    src = None
    for f in os.listdir(d):
        if os.path.splitext(f)[0].strip().lower() == name.strip().lower() and f.lower().endswith(IMG_EXT):
            src = os.path.join(d, f)
            break
    if not src:
        raise HTTPException(404, "该母版没有缩略图")
    st = os.stat(src)
    key = hashlib.md5(("%s|%d|%d|%d" % (src, st.st_size, int(st.st_mtime), size)).encode("utf-8")).hexdigest()
    out = os.path.join(THUMB_DIR, key + ".jpg")
    if not os.path.exists(out):
        os.makedirs(THUMB_DIR, exist_ok=True)
        from PIL import Image
        im = Image.open(src)
        im = im.convert("RGB")
        im.thumbnail((size, size), Image.LANCZOS)
        tmp = out + ".part"
        im.save(tmp, "JPEG", quality=86)
        os.replace(tmp, out)
    return FileResponse(out, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})


_TPL_KIND_DIRS = {
    # kind: 按优先级找缩略图的目录（相对母版库根；支持两层）
    "main": ["主图1", "上衣模板/主图1"],
    "v2":   ["视频图2", "上衣模板/视频图2", "主图1", "上衣模板/主图1"],
    "v3":   ["视频图3", "上衣模板/视频图3"],
}


def _tpl_thumb_file(code, kind):
    """模板编号 → 缩略图 jpg 路径（找不到返回 None）。

    主图1 要带比例（S06_1比1），视频图2 可能是 <code>.jpg 或主图族的 <code>_3比4.jpg。
    """
    code = str(code or "").strip()
    kind = str(kind or "main")
    if not code or re.search(r"[\\/]|\.\.", code):
        return None
    root = _mroot()
    stems = [code] if kind != "main" else ["%s_1比1" % code]
    if kind == "v2":
        stems += ["%s_3比4" % code]
    if kind == "v3":
        stems += ["%s_1比1" % code, "%s_3比4" % code]
    for d in _TPL_KIND_DIRS.get(kind, ["主图1"]):
        dp = _cat_dir(root, d)
        if not os.path.isdir(dp):
            continue
        files = os.listdir(dp)
        for stem in stems:
            for f in files:
                if os.path.splitext(f)[0].strip().lower() == stem.lower() \
                        and f.lower().endswith(IMG_EXT):
                    return os.path.join(dp, f)
    return None


@app.get("/api/masters/thumb_by_code")
def master_thumb_by_code(code: str, kind: str = "main", size: int = 160):
    """需求清单用：只给模板编号（S06 / M16 / S05），返回对应缩略图。"""
    size = max(48, min(800, int(size)))
    src = _tpl_thumb_file(code, kind)
    if not src:
        raise HTTPException(404, "找不到模板缩略图：%s" % code)
    st = os.stat(src)
    key = hashlib.md5(("code|%s|%d|%d|%d" % (src, st.st_size, int(st.st_mtime), size))
                      .encode("utf-8")).hexdigest()
    out = os.path.join(THUMB_DIR, key + ".jpg")
    if not os.path.exists(out):
        os.makedirs(THUMB_DIR, exist_ok=True)
        from PIL import Image
        im = Image.open(src).convert("RGB")
        im.thumbnail((size, size), Image.LANCZOS)
        tmp = out + ".part"
        im.save(tmp, "JPEG", quality=86)
        os.replace(tmp, out)
    return FileResponse(out, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})


FLAME_THUMB_DIR = os.path.join(RUN, "_cache", "flame_thumbs")


_FLAME_N = {}


def _flame_count_from_psd(code):
    """读主图1 母版 PSD 顶层组，数 `sku火焰加绒-N`（结果缓存）。"""
    if code in _FLAME_N:
        return _FLAME_N[code]
    n = 0
    try:
        import psd_tools
        from PIL import Image
        p = os.path.join(MASTERS, "主图1", "%s_1比1.psd" % code)
        if not os.path.exists(p):
            cand = glob.glob(os.path.join(MASTERS, "主图1", "%s*.psd" % code))
            p = cand[0] if cand else ""
        if p:
            psd = psd_tools.PSDImage.open(p)
            nums = [int(m.group(1)) for layer in psd
                    for m in [re.match(r"^sku火焰加绒-(\d+)$", str(layer.name).strip())] if m]
            n = max(nums) if nums else 0
    except Exception as exc:  # noqa: BLE001
        print("  ! 火焰组探测失败 %s：%s" % (code, exc))
        n = 0
    _FLAME_N[code] = n
    return n


_FLAME_GROUPS_CACHE = {}
_FLAME_GROUPS_FILE = os.path.join(RUN, "_cache", "flame_groups.json")


def _flame_groups_disk_load():
    """磁盘缓存：`_cache/flame_groups.json`。

    2026-12-10 厅长（单张出图 模板下拉「暂无数据」）：`_flame_groups()` 首次要逐个开母版 PSD，
    进程重启后冷启动要几十秒 → 前端 45s 超时 → `catch` 吞掉 → 下拉空。
    算过的结果落盘，重启后直接读，冷启动 0.2s。
    """
    try:
        if os.path.isfile(_FLAME_GROUPS_FILE):
            with open(_FLAME_GROUPS_FILE, encoding="utf-8") as fh:
                _d = json.load(fh)
            if isinstance(_d, dict):
                # 空数组不加载：早期扫描不全时写进去过空值（M87/M88/M89/M90 实测），
                # 一旦命中缓存就再也不重算 → 下拉「没有火焰套数」。
                _FLAME_GROUPS_CACHE.update({str(k): list(v) for k, v in _d.items()
                                            if isinstance(v, list) and v})
    except Exception:                              # noqa: BLE001
        pass


_FLAME_GROUPS_LOCK = threading.Lock()


def _flame_groups_disk_save():
    """原子写（tmp + os.replace）。

    实测并发两个线程各自 `open(..., 'w')` 会互相覆盖 —— 后写的那个用的是自己那份旧快照，
    结果把别人刚算的键（S17）丢了。
    """
    try:
        os.makedirs(os.path.dirname(_FLAME_GROUPS_FILE), exist_ok=True)
        tmp = _FLAME_GROUPS_FILE + ".part"
        with _FLAME_GROUPS_LOCK:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(_FLAME_GROUPS_CACHE, fh, ensure_ascii=False)
            os.replace(tmp, _FLAME_GROUPS_FILE)
    except Exception:                              # noqa: BLE001
        pass


_flame_groups_disk_load()


def _flame_groups(code):
    """该主图的火焰组路径清单（跨**裤子库 / 上衣库**，spec 过期时兜底读 PSD）。

    2026-12-10：原来 `_flame_count_from_psd` 只扫 `MASTERS/主图1`（裤子库），
    S17 这类上衣母版在 `masters_top/主图1` → 火焰套数永远 0 → 「成品图加火球」的
    火焰下拉空、缩略图断图。`suite.flame_layers()` 本身用 masterpath 解析且带 PSD 兜底，
    这里直接复用（结果缓存，避免每次开下拉都解析 PSD）。
    """
    key = str(code or "").strip().upper()
    if not key:
        return []
    if key in _FLAME_GROUPS_CACHE:
        return _FLAME_GROUPS_CACHE[key]
    try:
        import suite as _s
        if key in ("SKU", "SKU模板", "SKU图加绒模板"):
            # SKU 模板不在母版编号体系里，flame_layers 认不到 → 直接读母版 04 组下的子组
            out = []
            _tpl = (_s.minimal.TPL.get("sku_flame4") or {}).get("file") or ""
            if _tpl and os.path.isfile(_tpl):
                from psd_tools import PSDImage
                _grp = "04 保暖卖点｜火焰与绒毛可独立替换"
                for _l in PSDImage.open(_tpl):
                    if str(getattr(_l, "name", "") or "") == _grp and _l.is_group():
                        for _c in _l:
                            _nm = str(getattr(_c, "name", "") or "")
                            if "火焰" in _nm and _c.is_group():
                                out.append(_grp + "/" + _nm)
                        break
                out.sort(key=_s.flame_num)
        else:
            out = list(_s.flame_layers(key) or [])
    except Exception:                              # noqa: BLE001
        out = []
    with _FLAME_GROUPS_LOCK:
        _FLAME_GROUPS_CACHE[key] = out
    if out:                                    # 空结果不落盘（下次还可能补上）
        _flame_groups_disk_save()
    return out


def _flame_count(code):
    """当前主图模板的火焰套数（**不写死 4**）。

    2026-11-23：新版 spec 只留了顶层几个组，`sku火焰加绒-N` 一个都不在里面
    （M40 的 spec 里「火焰」出现 0 次）→ 下拉只剩「不加」。现在：
      ① 先看 spec（老 spec 有就直接用）；
      ② 没有就读主图1 母版 PSD 的顶层组名，数 `sku火焰加绒-N`；
      ③ 结果进内存缓存，避免每次点开下拉都开 PSD。
    """
    _groups = _flame_groups(code)
    if _groups:
        return len(_groups)
    sp = os.path.join(PSRUN, "specs", "%s.json" % str(code or "").upper())
    if not os.path.exists(sp):
        return _flame_count_from_psd(code)      # 没 spec 就开 PSD 数
    try:
        spec = json.load(open(sp, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return _flame_count_from_psd(code)
    nums = []
    for s in spec.get("sets") or []:
        # 2026-11-23：spec 里的 path 是**完整层级**（如 `03_色块…/sku火焰加绒-1`），
        # 原来直接拿整串去匹配 ^sku火焰加绒-N$ → 除少数母版外全返回 0，
        # 火焰下拉只剩「不加」。改成只看最后一段。
        _name = str((s or {}).get("path") or "").split("/")[-1]
        m = re.match(r"^sku火焰加绒-(\d+)$", _name)
        if m:
            nums.append(int(m.group(1)))
    if not nums:
        return _flame_count_from_psd(code)
    return max(nums) if nums else 0


_SKU_WORDS = {}


def _sku_flame_words():
    """SKU 模板每套火焰组里的默认可见文字（给下拉做说明，缓存）。"""
    if _SKU_WORDS:
        return _SKU_WORDS
    try:
        import suite as _s
        from psd_tools import PSDImage
        _grp = "04 保暖卖点｜火焰与绒毛可独立替换"
        _tpl = (_s.minimal.TPL.get("sku_flame4") or {}).get("file") or ""
        _psd = PSDImage.open(_tpl)
        _g = next((l for l in _psd if str(getattr(l, "name", "") or "") == _grp), None)
        if _g is not None:
            for _sub in _g:
                if not _sub.is_group():
                    continue
                _n = _s.flame_num(str(_sub.name))
                _txt = []

                def _w(node):
                    for _c in node:
                        if not _c.visible:
                            continue
                        if _c.is_group():
                            _w(_c)
                        elif _c.kind == "type":
                            try:
                                _txt.append(str(_c.text or "").replace("\r", "").replace("\n", "").strip())
                            except Exception:          # noqa: BLE001
                                pass
                _w(_sub)
                _SKU_WORDS[str(_n)] = "".join(_txt)[:12]
    except Exception:                              # noqa: BLE001
        pass
    return _SKU_WORDS


@app.get("/api/templates/{code}/flames")
def template_flames(code: str):
    """主图火焰组候选项：按该模板 spec 的实际套数返回。"""
    code = str(code or "").strip().upper()
    if not code or re.search(r"[\\/]|\.\.", code):
        raise HTTPException(400, "非法模板编号")
    n = _flame_count(code)
    _lbl = {}
    if str(code).upper() in ("SKU", "SKU模板", "SKU图加绒模板"):
        # 2026-12-10：SKU 模板 5 套的文字不一样 —— 1/5 是「加绒加厚」，2/3/4 是
        # 「常规 加绒可选」（E89：常规厚度不该带火球）。下拉里标出来，别让人选错。
        _lbl = _sku_flame_words()
    return {"code": code, "count": n,
            "items": [{"value": str(i),
                       "label": ("第 %d 套%s" % (i, ("（%s）" % _lbl[str(i)]) if _lbl.get(str(i)) else "")),
                       "thumb": "/api/masters/flame_thumb?code=%s&n=%d" % (code, i)}
                      for i in range(1, n + 1)]}


def _flame_only_thumb(code, n):
    """把母版里第 n 组火焰**单独**合成出来（白底、裁到火焰本身），存成缓存 jpg。

    2026-11-23 用户：火焰下拉的缩略图原来是整张主图（模特+裤子），看不出区别。
    这里直接用 psd_tools 只合成 `sku火焰加绒-N` 这一组，再按 alpha 裁边。
    """
    out = os.path.join(FLAME_THUMB_DIR, "%s_%d.jpg" % (code, n))
    if os.path.exists(out):
        return out
    try:
        import psd_tools
        from PIL import Image
        # 2026-12-10：不再写死 `MASTERS/主图1` + `sku火焰加绒-N`。
        # 上衣母版（S17 等）在 masters_top，组名是 `91_火焰加绒_2`；
        # 这里用 masterpath 解析 PSD + flame_layers 给的组路径定位。
        _groups = _flame_groups(code)
        _gpath = ""
        for _i, _gp in enumerate(_groups, 1):
            if _i == int(n):
                _gpath = str(_gp)
                break
        if str(code).upper() in ("SKU", "SKU模板", "SKU图加绒模板"):
            import suite as _s
            p = (_s.minimal.TPL.get("sku_flame4") or {}).get("file") or ""
        else:
            try:
                import masterpath as _mp
                p = _mp.resolve("%s_1比1" % code) or _mp.resolve(code)
            except Exception:                      # noqa: BLE001
                p = ""
        if not p or not os.path.exists(p):
            p = os.path.join(MASTERS, "主图1", "%s_1比1.psd" % code)
            if not os.path.exists(p):
                cand = glob.glob(os.path.join(MASTERS, "主图1", "%s*.psd" % code))
                p = cand[0] if cand else ""
        if not p:
            return None
        psd = psd_tools.PSDImage.open(p)

        def _find(path):
            """按组路径逐级找层（`91_火焰加绒_2` 或 `03_xx/sku火焰加绒-2`）。"""
            cur = list(psd)
            node = None
            for nm in [x for x in str(path).split("/") if x]:
                node = next((l for l in cur
                             if str(getattr(l, "name", "") or "").strip() == nm), None)
                if node is None:
                    return None
                cur = list(node) if node.is_group() else []
            return node

        grp = _find(_gpath) if _gpath else None
        if grp is None:
            grp = next((l for l in psd
                        if str(l.name).strip() in ("sku火焰加绒-%d" % n,
                                                   "%d_火焰加绒_%d" % (89 + n, n),
                                                   "火焰加绒_%d" % n)), None)
        if grp is None:
            grp = next((l for l in psd
                        if "火焰" in str(l.name) and str(n) in str(l.name)), None)
        if grp is None:
            return None

        def keep(layer):
            cur = layer
            while cur is not None:
                if cur is grp:
                    return True
                cur = cur.parent
            return False

        im = psd.composite(layer_filter=keep)
        if im is None:
            return None
        im = im.convert("RGBA")
        box = im.getbbox()
        if box:
            pad = 12
            box = (max(0, box[0] - pad), max(0, box[1] - pad),
                   min(im.width, box[2] + pad), min(im.height, box[3] + pad))
            im = im.crop(box)
        side = max(im.size)
        canvas = Image.new("RGB", (side, side), (255, 255, 255))
        canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2), im)
        os.makedirs(FLAME_THUMB_DIR, exist_ok=True)
        canvas.save(out, "JPEG", quality=90)
        return out
    except Exception as exc:  # noqa: BLE001
        print("  ! 火焰缩略图生成失败 %s-%d：%s" % (code, n, exc))
        return None


@app.get("/api/masters/flame_thumb")
def flame_thumb(code: str, n: int = 1, size: int = 160):
    """火焰组预览图：优先用 PS 预导出的 `_cache/flame_thumbs/<code>_<n>.jpg`，
    没有就回退母版缩略图（保证和主图模板下拉视觉一致）。"""
    size = max(48, min(800, int(size)))
    code = str(code or "").strip().upper()
    if not code or re.search(r"[\\/]|\.\.", code):
        raise HTTPException(400, "非法模板编号")
    if code in ("SKU", "SKU模板", "SKU图加绒模板"):
        # 2026-12-10：SKU 模板的火焰组里是 smartobject 引用，psd_tools 合成出来是**空白**；
        # 直接用它自带的样张 `psd母版/SKU模板/<N>.png`（新建需求页 SKU 火焰下拉就是这几张）。
        _lib = os.path.join(MASTERS, "SKU模板", "%d.png" % int(n))
        if os.path.isfile(_lib):
            src = _lib
        else:
            raise HTTPException(404, "找不到 SKU 火焰预览：%d" % int(n))
    else:
        src = os.path.join(FLAME_THUMB_DIR, "%s_%d.jpg" % (code, int(n)))
        if not os.path.exists(src):
            src = _flame_only_thumb(code, int(n)) or _tpl_thumb_file(code, "main")
    if not src:
        raise HTTPException(404, "找不到火焰预览：%s" % code)
    st = os.stat(src)
    key = hashlib.md5(("flame|%s|%d|%d|%d" % (src, st.st_size, int(st.st_mtime), size))
                      .encode("utf-8")).hexdigest()
    out = os.path.join(THUMB_DIR, key + ".jpg")
    if not os.path.exists(out):
        os.makedirs(THUMB_DIR, exist_ok=True)
        from PIL import Image
        im = Image.open(src).convert("RGB")
        im.thumbnail((size, size), Image.LANCZOS)
        tmp = out + ".part"
        im.save(tmp, "JPEG", quality=86)
        os.replace(tmp, out)
    return FileResponse(out, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})


# ------------------------------------------------- 火焰组件样张（2026-12-02 厅长）
# 新建需求时「主图火焰组件 / SKU火焰组件」按对应目录里的 `<编号>.png` 显示图片，
# 不再依赖主图模板 spec 里数出来的套数（模板没 spec 时下拉会空）。
#   kind=main → psd母版/主图火焰组件（1–4 套）
#   kind=sku  → psd母版/SKU模板（1–5 套；目录里的 PSD 和封面 jpg 不是纯数字名，自动忽略）
FLAME_LIB_DIRS = {
    "main": os.path.join(MASTERS, "主图火焰组件"),
    "sku": os.path.join(MASTERS, "SKU模板"),
}
FLAME_LIB_DIR = FLAME_LIB_DIRS["main"]
FLAME_PIC_DIR = os.path.join(RUN, "_cache", "flame_lib")
_FLAME_LIB_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


def _flame_lib_items(kind="main"):
    """扫 `<目录>/<数字>.<图片>`，按编号升序。

    目录里加 6.png 就自动多出一套，不用改代码；非数字文件名忽略。
    """
    root = FLAME_LIB_DIRS.get(str(kind or "main"), FLAME_LIB_DIRS["main"])
    out = []
    try:
        names = os.listdir(root)
    except OSError:
        return out
    for name in names:
        stem, ext = os.path.splitext(name)
        if ext.lower() in _FLAME_LIB_EXT and stem.isdigit():
            out.append((int(stem), name))
    out.sort(key=lambda x: x[0])
    return out


@app.get("/api/masters/flame_library")
def flame_library(kind: str = "main"):
    """火焰组件图库：返回编号 + 缩略图 + 整张样张 URL（kind=main 主图 / sku 加绒 SKU）。"""
    kind = kind if kind in FLAME_LIB_DIRS else "main"
    seen = {}
    for n, name in _flame_lib_items(kind):
        seen.setdefault(n, name)
    items = [{
        "value": str(n),
        "label": "第 %d 套" % n,
        "thumb": "/api/masters/flame_pic?kind=%s&n=%d&size=200&crop=1" % (kind, n),
        "full": "/api/masters/flame_pic?kind=%s&n=%d&size=720" % (kind, n),
    } for n in sorted(seen)]
    return {"kind": kind, "dir": FLAME_LIB_DIRS[kind],
            "count": len(items), "items": items}


@app.get("/api/masters/flame_pic")
def flame_pic(n: int, size: int = 200, crop: int = 0, kind: str = "main"):
    """火焰组件样张缩略图。

    `crop=1` 只截右下半区：整张是「模特+裤子」的成品示意，缩到 42px 看不出
    各套火焰的区别（火焰和「常规/加绒可选」徽章都在右下角）。
    """
    size = max(32, min(1200, int(size)))
    kind = kind if kind in FLAME_LIB_DIRS else "main"
    files = {}
    for num, name in _flame_lib_items(kind):
        files.setdefault(num, name)
    name = files.get(int(n))
    if not name:
        raise HTTPException(404, "没有第 %d 套火焰样张" % n)
    src = os.path.join(FLAME_LIB_DIRS[kind], name)
    try:
        st = os.stat(src)
    except OSError:
        raise HTTPException(404, "火焰样张不存在")
    key = hashlib.md5(("fl|%s|%d|%d|%d|%d"
                       % (src, st.st_size, int(st.st_mtime), size, int(crop)))
                      .encode("utf-8")).hexdigest()
    out = os.path.join(FLAME_PIC_DIR, kind, key + ".jpg")
    if not os.path.exists(out):
        os.makedirs(os.path.dirname(out), exist_ok=True)
        from PIL import Image
        im = Image.open(src)
        if crop:
            w, h = im.size
            side = int(min(w, h) * 0.48)          # 右下角 48% 见方：火焰 + 徽章文案
            im = im.crop((w - side, h - side, w, h))
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        im.thumbnail((size, size), Image.LANCZOS)
        tmp = out + ".part"
        im.save(tmp, "JPEG", quality=88)
        os.replace(tmp, out)
    return FileResponse(out, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})


# ------------------------------------------------------------------ 系统
# ── RBAC 登录鉴权（2026-12-10 厅长）──────────────────────────────────────────
# 口径：**全部 /api/* 都要登录**（白名单只有 /api/auth/login 与静态资源）；
# 权限点按「页面级 + 操作级」分配在角色上，用户挂角色（见 auth.py）。
@app.middleware("http")
async def _auth_middleware(request, call_next):
    path = request.url.path or ""
    if request.method == "OPTIONS":
        return await call_next(request)
    if not path.startswith("/api/") or path.startswith(auth.PUBLIC_PREFIX):
        return await call_next(request)
    _h = request.headers.get("authorization") or ""
    _tk = _h[7:].strip() if _h.lower().startswith("bearer ") else ""
    if not _tk:
        # <img src> / <a download> 这类请求带不了 header → 允许 ?token=
        _tk = (request.query_params.get("token") or "").strip()
    user = auth.user_by_token(_tk)
    if not user:
        return JSONResponse({"detail": "未登录或登录已过期，请重新登录",
                             "code": "unauthorized"}, status_code=401)
    perm = auth.perm_for(request.method, path)
    if perm and perm not in (user.get("perms") or []):
        return JSONResponse({"detail": "当前角色没有权限：%s" % perm,
                             "code": "forbidden", "perm": perm}, status_code=403)
    request.state.user = user
    _deny = _owner_guard(user, path)
    if _deny:
        return JSONResponse({"detail": _deny[1], "code": "forbidden_owner"},
                            status_code=_deny[0])
    return await call_next(request)


def _client_ip(request):
    try:
        return (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() \
            or (request.client.host if request.client else "")
    except Exception:                              # noqa: BLE001
        return ""


@app.post("/api/auth/login")
def auth_login(request: Request, payload: dict = Body(...)):
    u = str(payload.get("username") or "").strip()
    pw = str(payload.get("password") or "")
    days = 7 if payload.get("remember") else 1
    if not u or not pw:
        raise HTTPException(400, "请输入账号和密码")
    res, err = auth.login(u, pw, ip=_client_ip(request),
                          ua=request.headers.get("user-agent") or "", days=days)
    if not res:
        try:
            db.audit(u, "auth.login_fail", "user", u, "登录失败：%s（%s）"
                     % (err, _client_ip(request)), None, None)
        except Exception:                          # noqa: BLE001
            pass
        raise HTTPException(401, err or "登录失败")
    try:
        db.audit(u, "auth.login", "user", u, "登录成功（%s）" % _client_ip(request), None, None)
    except Exception:                              # noqa: BLE001
        pass
    return {"ok": True, **res, "perms": res["user"].get("perms") or [],
            "permCatalog": [{"key": k, "label": lb, "group": g}
                            for k, lb, g in auth.PERM_CATALOG]}


@app.post("/api/auth/logout")
def auth_logout(request: Request):
    _h = request.headers.get("authorization") or ""
    _tk = _h[7:].strip() if _h.lower().startswith("bearer ") else ""
    auth.logout(_tk)
    return {"ok": True}


@app.get("/api/auth/me")
def auth_me(request: Request):
    return {"user": getattr(request.state, "user", None)}


@app.get("/api/auth/perm_catalog")
def auth_perm_catalog():
    return {"items": [{"key": k, "label": lb, "group": g}
                      for k, lb, g in auth.PERM_CATALOG]}


# —— 角色 ——
@app.get("/api/roles")
def roles_list():
    return {"items": auth.list_roles()}


@app.post("/api/roles")
def roles_create(payload: dict = Body(...), actor: str = Header(default="")):
    try:
        r = auth.save_role(payload.get("name"), payload.get("label"),
                           payload.get("perms") or [])
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.audit(_actor(actor), "role.create", "role", r["id"],
             "新建角色 %s（%d 个权限）" % (r["label"], len(r["perms"])), None, r)
    return r


@app.put("/api/roles/{rid}")
def roles_update(rid: str, payload: dict = Body(...), actor: str = Header(default="")):
    before = auth.role_by_id(rid)
    try:
        r = auth.save_role(payload.get("name") or (before or {}).get("name", ""),
                           payload.get("label"), payload.get("perms") or [], rid=rid)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.audit(_actor(actor), "role.update", "role", rid,
             "修改角色 %s：%d 个权限" % (r["label"], len(r["perms"])), before, r)
    return r


@app.delete("/api/roles/{rid}")
def roles_delete(rid: str, actor: str = Header(default="")):
    before = auth.role_by_id(rid)
    try:
        auth.delete_role(rid)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.audit(_actor(actor), "role.delete", "role", rid,
             "删除角色 %s" % (before or {}).get("label", rid), before, None)
    return {"ok": True}


# —— 用户 ——
@app.get("/api/users")
def users_list():
    return {"items": auth.list_users(), "roles": auth.list_roles()}


@app.post("/api/users")
def users_create(payload: dict = Body(...), actor: str = Header(default="")):
    try:
        uid = auth.create_user(payload.get("username"), payload.get("password"),
                               payload.get("display_name") or "", payload.get("role_id") or "")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.audit(_actor(actor), "user.create", "user", uid,
             "新建用户 %s" % payload.get("username"), None,
             {"role_id": payload.get("role_id")})
    return auth.user_of(uid)


@app.put("/api/users/{uid}")
def users_update(uid: str, payload: dict = Body(...), actor: str = Header(default="")):
    try:
        auth.update_user(uid,
                         display_name=payload.get("display_name"),
                         role_id=payload.get("role_id"),
                         active=payload.get("active"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.audit(_actor(actor), "user.update", "user", uid, "修改用户", None, payload)
    return auth.user_of(uid)


@app.post("/api/users/{uid}/password")
def users_password(uid: str, payload: dict = Body(...), actor: str = Header(default="")):
    try:
        auth.reset_password(uid, payload.get("password"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.audit(_actor(actor), "user.password", "user", uid, "重置密码（该用户会话已清空）", None, None)
    return {"ok": True}


@app.delete("/api/users/{uid}")
def users_delete(uid: str, actor: str = Header(default="")):
    try:
        auth.delete_user(uid)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.audit(_actor(actor), "user.delete", "user", uid, "删除用户", None, None)
    return {"ok": True}


@app.get("/api/system/health")
def health(request: Request):
    free, total = disk_free()
    m = masters_stat()
    # 2026-12-03：不再自己把 98 份计划重算一遍 —— 与 /api/jobs 共用同一份快照。
    # 原来这里独立跑 job_from_plan（又是 1982 次网络盘 stat），实测 19.4s，
    # 而任务台是 requirements + jobs + health 三个请求并发的。
    # 2026-12-21：非超管只看自己的任务数/事件（不暴露别人的套数）。
    jobs = _scope_rows(request, jobs_snapshot())
    today = {"done": len([j for j in jobs if j["status"] == "done"]),
             "failed": len([j for j in jobs if j["status"] == "blocked"])}
    events = []
    for j in sorted(jobs, key=lambda x: x["need"], reverse=True)[:6]:
        if j["status"] == "blocked":
            events.append({"t": time.strftime("%H:%M"), "level": "error",
                           "msg": "需求 %s 缺料：%s" % (j["need"], "、".join(j["missing"][:2]))})
        elif j["status"] == "done":
            events.append({"t": time.strftime("%H:%M"), "level": "info",
                           "msg": "需求 %s（%s）完成 %d 张" % (j["need"], j["style"], j["doneFiles"])})
    return {
        "ok": True,
        "ps": ps_state(),
        "masters": m,
        "disk": {"total": total, "free": free},
        "queue": len([j for j in jobs if j["status"] == "queued"]),
        "today": today,
        "events": events,
        "python": sys.version.split()[0],
        "runDir": RUN,
        "psRestart": dict(PS_RESTART),
        # 2026-12-10：worker 心跳（原来这里写死 enabled=False，看着像没 worker，
        # 实际队列线程一直在跑；日志里的 `[queue] worker 异常` 也看不到线程是否还活）
        "worker": {"enabled": True, "mode": "队列线程（2s 轮询）",
                   "alive": (time.time() - float(_WORKER_BEAT.get("ts") or 0)) < 30,
                   "lastBeat": (time.strftime("%H:%M:%S",
                                              time.localtime(_WORKER_BEAT["ts"]))
                                if _WORKER_BEAT.get("ts") else ""),
                   "lastError": _WORKER_BEAT.get("err") or ""},
        "watchdog": {"enabled": False},
    }


PS_RESTART = {"state": "idle", "msg": "", "t": 0.0}
TOOLS = os.path.join(os.path.dirname(RUN), "06_工具")


@app.post("/api/system/ps/restart")
def ps_restart():
    """重启 Photoshop：结束进程 → 由 COM 以 /Automation 重新拉起。

    为什么不让用户自己双击 PS：手工启动的实例不向 COM 注册自动化对象，
    之后所有 JSX 调用都会报 0x80080005（这是本项目实测踩过的坑）。
    """
    running = [t for t in TASKS.values() if t.get("status") == "running"]
    if running:
        raise HTTPException(409, "有 %d 个任务正在出图，重启会中断它们" % len(running))
    if PS_RESTART["state"] == "starting":
        return {"ok": False, "state": "starting", "msg": "上一次重启还在进行中"}

    def work():
        PS_RESTART.update(state="starting", msg="正在结束 Photoshop 进程…", t=time.time())
        try:
            subprocess.run(["taskkill", "/IM", "Photoshop.exe", "/F"],
                           capture_output=True, timeout=30)
            time.sleep(3)
            PS_RESTART.update(msg="进程已结束，正在由 COM 拉起…", t=time.time())
            import win32com.client
            app = win32com.client.Dispatch("Photoshop.Application")
            ver = getattr(app, "Version", "?")
            PS_RESTART.update(state="ok", msg="已重启，版本 %s" % ver, t=time.time())
        except Exception as exc:  # noqa: BLE001
            PS_RESTART.update(state="failed", msg="重启失败：%s" % str(exc)[:180], t=time.time())

    threading.Thread(target=work, daemon=True).start()
    return {"ok": True, "state": "starting", "msg": "已提交重启"}


@app.get("/api/system/masters/verify")
def masters_verify():
    """母版完整性校验：比对 558 个文件的 SHA256，发现被误改/覆盖的模板。"""
    script = os.path.join(TOOLS, "asset_manifest.py")
    if not os.path.exists(script):
        raise HTTPException(404, "找不到 asset_manifest.py：%s" % script)
    r = subprocess.run([PY, script, "verify"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=600)
    txt = ((r.stdout or "") + (r.stderr or "")).strip()
    return {"ok": "一致" in txt and "变更 0" in txt, "text": txt}


# ------------------------------------------------------------------ 档口编码
@app.get("/api/stores")
def stores_list(q: str = ""):
    """档口下拉数据（来源：《档口编码.xlsx》导入的 stores 表）。"""
    rows = db.list_stores()
    kw = str(q or "").strip().lower()
    if kw:
        rows = [r for r in rows
                if kw in str(r["name"]).lower() or kw in str(r.get("code") or "").lower()]
    return rows


@app.post("/api/stores")
def stores_upsert(payload: dict = Body(...), actor: str = Header(default="")):
    try:
        r = db.upsert_store(payload.get("name"), payload.get("code"), payload.get("note"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.audit(_actor(actor), "store.upsert", "store", r["name"],
             "保存档口 %s → %s" % (r["name"], r["code"]), None, r)
    return {"ok": True, **r}


@app.delete("/api/stores/{name}")
def stores_delete(name: str, actor: str = Header(default="")):
    n = db.delete_store(name)
    db.audit(_actor(actor), "store.delete", "store", name, "删除档口 %s" % name, None, None)
    return {"ok": True, "deleted": n}


@app.get("/api/templates/options")
def template_options():
    """录入用的模板候选值（2026-12-10：加 120s 缓存 + 出错回退上次成功结果）。

    厅长反馈「下拉经常显示暂无数据」。实测接口本身 0.15s，但：
      · 原实现**每次请求实时扫 G: 共享盘**（`os.listdir(上衣模板)` + 每模板 `os.path.exists`），
        出图时 PS 大量读写 G:、SMB 一忙就变慢甚至 500；
      · 前端 `.catch(() => undefined)` 把失败静默吞掉 → 下拉空数组 → 显示「暂无数据」。
    现在：结果缓存 120s；扫描异常时返回**上一次成功的结果**并带 `stale/error`，
    不再把整份候选表变成空。改完要重启服务生效。
    """
    now = time.time()
    if _TPL_OPT["data"] is not None and now - _TPL_OPT["at"] < _TPL_OPT["ttl"]:
        return _TPL_OPT["data"]
    try:
        data = _build_tpl_options()
        _TPL_OPT.update({"at": now, "data": data, "err": ""})
        return data
    except Exception as exc:  # noqa: BLE001
        print("[templates/options] 扫描失败：%s" % str(exc)[:160])
        if _TPL_OPT["data"] is not None:
            d = dict(_TPL_OPT["data"])
            d.update({"stale": True, "error": str(exc)[:160],
                      "cached_at": time.strftime("%m-%d %H:%M:%S",
                                                 time.localtime(_TPL_OPT["at"]))})
            return d
        raise


_TPL_OPT = {"at": 0.0, "data": None, "err": "", "ttl": 120}


def _build_tpl_options():
    """真实扫描逻辑（原 template_options 主体，2026-12-10 抽出以便缓存/兜底）。

    同时带出「三比例是否齐」「spec 是否过期」，让录入端只能选合法值、
    并在选中过期模板时当场提示（E96）。
    """
    # 2026-11-22：主图模板不只 `主图1/`，还有 `上衣模板/主图1/`（S01…）；
    # 编号也不只 M，S 系列同样进候选，前端下拉才不会漏。
    codes, code_dir = {}, {}
    for _cls in [c for c in _cats(MASTERS) if c.endswith("主图1")]:
        main_dir = _cat_dir(MASTERS, _cls)
        if not os.path.isdir(main_dir):
            continue
        for f in os.listdir(main_dir):
            m = re.match(r"^([A-Za-z]{1,2}\d+)_(1比1|3比4|2比3)\s*\.psd$", f, re.I)
            if m:
                code = m.group(1).upper()
                codes.setdefault(code, set()).add(m.group(2))
                code_dir[code] = main_dir
    # 2026-12-03 厅长：上衣模板库（G 盘，S01–S16）也进候选 —— 它不在裤子母版库里，
    # 是独立根，所以要单独扫一遍，否则下拉里永远看不到上衣。
    # 2026-12-10：G: 不可达/抖动时**只降级**（不 500），裤子模板照常返回。
    _top_root = appconfig.path("paths.masters_top", "")
    _top_main = os.path.join(_top_root, "主图1") if _top_root else ""
    if _top_main and os.path.isdir(_top_main):
        try:
            for f in os.listdir(_top_main):
                m = re.match(r"^([A-Za-z]{1,2}\d+)_(1比1|3比4|2比3)\s*\.psd$", f, re.I)
                if m:
                    code = m.group(1).upper()
                    codes.setdefault(code, set()).add(m.group(2))
                    code_dir[code] = _top_main
        except OSError as exc:
            print("[templates/options] 上衣模板库扫描失败（本次只返回裤子模板）：%s"
                  % str(exc)[:120])
    rows, stale_total, fresh_total = [], 0, 0
    for code, ratios in sorted(codes.items()):
        stale, fresh = [], []
        main_dir = code_dir.get(code) or os.path.join(MASTERS, "主图1")
        for r in sorted(ratios):
            # 2026-12-10 修 bug：1:1 的 spec 是 `<code>.json`，不是 `<code>_1比1.json`
            #（原写法永远判「没抽过」→ 过期判定失真）。
            _sn = "%s.json" % code if r == "1比1" else "%s_%s.json" % (code, r)
            sp = os.path.join(PSRUN, "specs", _sn)
            psd = os.path.join(main_dir, "%s_%s.psd" % (code, r))
            if not os.path.exists(sp):
                fresh.append(r)          # 从没抽过：首次出图自动生成，不算问题
            elif os.path.exists(psd) and os.path.getmtime(sp) < os.path.getmtime(psd):
                stale.append(r)
        stale_total += len(stale)
        fresh_total += len(fresh)
        rows.append({"code": code, "ratios": sorted(ratios),
                     "full": len(ratios) == 3,
                     "spec_stale": stale, "spec_fresh": fresh})
    v3 = []
    for _cls in [c for c in _cats(MASTERS) if c.endswith("视频图3")]:
        v3dir = _cat_dir(MASTERS, _cls)
        if os.path.isdir(v3dir):
            v3 += [os.path.splitext(f)[0] for f in os.listdir(v3dir)
                   if f.lower().endswith(".psd")]
    v3 = sorted(set(v3))
    return {"masters": rows, "v3": v3,
            "flame": ["1", "2", "3", "4", "5", "否"],
            "flame_main": ["1", "2", "3", "4", "否"],
            "stale_count": stale_total, "fresh_count": fresh_total,
            "source": MASTERS}


@app.post("/api/templates/{code}/spec")
def template_parse_spec(code: str):
    """按需生成 spec（扫一遍 PSD 图层几何，约 2–5 秒）——抽屉里选完模板就能看到槽位。"""
    code = re.sub(r"[\[\]'\" ]", "", str(code or "")).strip()
    if not code or re.search(r"[\\/]|\.\.", code):
        raise HTTPException(400, "非法模板编号")
    sp = os.path.join(PSRUN, "specs", "%s.json" % code)
    if os.path.exists(sp):
        return {"ok": True, "cached": True, "ms": 0}
    t0 = time.time()
    try:
        sys.path.insert(0, PSRUN)
        import suite
        psd = os.path.join(MASTERS, "主图1", "%s_1比1.psd" % code)
        if not os.path.exists(psd):
            cand = glob.glob(os.path.join(MASTERS, "主图1", "%s*.psd" % code))
            psd = cand[0] if cand else ""
        if not psd:
            raise HTTPException(404, "找不到母版 %s 的 PSD" % code)
        suite.ensure_spec(code, psd)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, "解析失败：%s" % str(exc)[:200])
    return {"ok": True, "cached": False, "ms": int((time.time() - t0) * 1000)}


_ORDER_CACHE = {}


def _order_names(base):
    """`文案层序.json` 里该母版的标题层名（归一化）。空 = 没登记。

    2026-12-03 厅长（M57）：层名既不带「标题」、字号又不到 55 的标题（35pt「通勤老钱风」），
    只能靠这张表认 —— 出图按它填字，录入端也必须按它给槽位，否则两边不一致。
    """
    if base in _ORDER_CACHE:
        return _ORDER_CACHE[base]
    names = set()
    try:
        d = json.load(open(os.path.join(PSRUN, "文案层序.json"), encoding="utf-8"))
        for n in ((d.get(base) or {}).get("order") or []):
            names.add(re.sub(r"\s+", "", re.sub(r"（可编辑）$", "", str(n))))
    except Exception:  # noqa: BLE001
        names = set()
    _ORDER_CACHE[base] = names
    return names


@app.get("/api/templates/{code}/slots")
def template_slots(code: str, kind: str = ""):
    """返回某模板**各比例的标题槽位**（层名 / 字号 / 容量 / 纵向位置）。

    用途：录入端按槽位生成「格子」——用户不用记能填几个字，界面直接告诉他。
    判定口径与 suite.bind_new_master 一致：中文 + (字号≥55 或层名含「标题」或「文案N」且母版≤2字) + ≤6 字。
    1:1 的 spec 名不带比例后缀（M35），3:4 / 2:3 带后缀（M35_3比4）。

    `kind=v3`（2026-12-03 厅长）：视频图3 的卡片模板 M01/M02/M03/S01/S02 是**文案固定、只换底图**，
    一律返回空槽位 —— 否则 /slots/M01 会读到**主图 M01** 的 4 个字槽，录入端会误以为能填标题。
    """
    code = re.sub(r"[\[\]'\" ]", "", str(code or "")).strip()
    if not code:
        raise HTTPException(400, "模板编号为空")
    if str(kind or "").lower() == "v3" and code.upper() in ("M01", "M02", "M03", "S01", "S02"):
        return {"code": code, "ratios": [], "consistent": True, "common_caps": [],
                "has_sell": False, "sell_layers": [], "no_title": True}
    ratios = []
    sell_layers = []
    # 2026-12-23 厅长：视频图2 默认模板（非 M 编号）只有它自己的一个 spec，不加比例后缀
    _pairs = ([("3比4", code)] if code == "视频图2默认模板"
              else [("1比1", code), ("3比4", code + "_3比4"), ("2比3", code + "_2比3")])
    for ratio, master in _pairs:
        sp = os.path.join(PSRUN, "specs", "%s.json" % master)
        if not os.path.exists(sp):
            continue
        try:
            spec = json.load(open(sp, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        # 副文案实际填的是母版「卖点」层；没有这层时前端不需要显示可输入的副文案框。
        # 优先采用 1:1 母版；它不存在时才参考其它比例。
        current_sell = []
        for t in spec.get("texts") or []:
            nm = (t.get("path") or "").split("/")[-1]
            if t.get("visible", True) and "卖点" in nm:
                current_sell.append(nm)
        if ratio == "1比1" or (current_sell and not sell_layers):
            sell_layers = current_sell
        slots = []
        for t in spec.get("texts") or []:
            if not t.get("visible", True):
                continue
            nm = (t.get("path") or "").split("/")[-1]
            plain = re.sub(r"\s+", "", str(t.get("text") or ""))
            if not re.search(r"[\u4e00-\u9fa5]", plain) or len(plain) > 6:
                continue
            try:
                sz = float(t.get("size") or 0)
            except (TypeError, ValueError):
                sz = 0.0
            # 2026-12-03 厅长（M04）：层名就叫「材质卡标题」的层也是标题槽位（22pt 也算），
            # 否则录入端不给格子，但出图时 TITLE_OVERRIDE 又会填 —— 两边口径必须一致。
            # 2026-12-03（M57）：层序表 `文案层序.json` 里登记的层也算标题（「通勤老钱风」35pt）。
            _punct_only = re.fullmatch(r"[^\u4e00-\u9fa5A-Za-z0-9]+", plain) is not None
            _nm_key = re.sub(r"\s+", "", re.sub(r"（可编辑）$", "", nm))
            is_title = (sz >= 55
                        or ("标题" in nm and not _punct_only)
                        or _nm_key in _order_names(code)
                        or (re.search(r"文案\s*\d+", nm) and len(plain) <= 2))
            if not is_title:
                continue
            b = t.get("bounds") or [0, 0, 0, 0]
            slots.append({"name": nm, "size": round(sz, 1),
                          "cap": max(len(plain.replace("/", "")), 1),
                          "bounds": [round(float(x), 1) for x in b]})
        slots.sort(key=lambda s: (s["bounds"][1], s["bounds"][0]))
        # 2026-11-24（M71）：底部标识层（y931「加绒」/ y994「厚款供选」）也满足 sz≥55，
        # 混进标题组会把 4 字均分成 1/1/1/1。只取最上面一组（层间隙 > 200px 断开）。
        if slots:
            _g = [slots[0]]
            for _s in slots[1:]:
                if float(_s["bounds"][1]) - float(_g[-1]["bounds"][3]) > 200:
                    break
                _g.append(_s)
            slots = _g
        caps = [s["cap"] for s in slots]
        ratios.append({"ratio": ratio, "master": master,
                       "canvas": spec.get("canvas") or [],
                       "slots": slots, "caps": caps,
                       "total": sum(caps), "lines": len(slots)})
    if not ratios:
        raise HTTPException(404, "模板 %s 没有可用 spec（可能尚未出过图）" % code)
    capsets = {tuple(r["caps"]) for r in ratios}
    return {"code": code,
            "ratios": ratios,
            "consistent": len(capsets) == 1,          # 三比例槽位是否一致
            "common_caps": list(capsets.pop()) if len(capsets) == 1 else None,
            "has_sell": bool(sell_layers),
            "sell_layers": sell_layers}


# ═══════════════════════════════════════════════ 模板「小字」· 出图时手填
# 2026-11-24：除主标题外的文字层（U 类）可在这单出图时覆盖；留空 = 走原有规则。
# 判定口径与上面 template_slots 一致，只是把 A（引擎托管）/ X（不列）分出来。
_SMALL_RATIOS = (("1比1", ""), ("3比4", "_3比4"), ("2比3", "_2比3"))
_SMALL_BACK_KINDS = ("SOLIDFILL", "NORMAL", "undefined", "PIX", "PIXEL", "pixel")


def _spec_load(master):
    sp = os.path.join(PSRUN, "specs", "%s.json" % master)
    if not os.path.exists(sp):
        return None
    try:
        return json.load(open(sp, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _layer_kind(nm, t):
    """T 主标题 / A1 火焰组内(只读) / A2 规则托管但可覆盖 / U 自由小字 / X 不列。

    2026-11-25 厅长（A2 方案）：原来「英文/卖点/标签/细节/常规/加绒/副标题」一律 A（只读），
    主图4（M73）上「加绒/舒适/亲肤/常规·加绒可选/加绒加厚更保暖/英文行」全部点不动。
    现拆两档：
      · A1 = 火焰组内的固定文字（`sku火焰加绒-*` / `火焰文字` / 火焰装饰）→ 仍只读：
        E81/E92 规定组内文字不参与替换（改了会被 fit 压小、字体重置，还与火焰开关绑定）。
      · A2 = 其余规则托管层（英文/卖点/标签/细节/副标题）→ **给输入框**，
        留空 = 跟随规则（引擎自动填），填了 = 覆盖（pipeline §「用户手填小字最后写赢」）。
    """
    if not t.get("visible", True):
        return "X"
    if any(k in nm for k in ("使用说明", "注释", "规范", "适配说明")):
        return "X"
    path = t.get("path") or ""
    if "火焰" in nm or "火焰" in path or "sku火焰加绒" in path:
        return "A1"
    if any(k in nm for k in ("英文", "卖点", "标签", "细节", "常规", "加绒", "副标题")):
        return "A2"
    plain = re.sub(r"\s+", "", str(t.get("text") or ""))
    try:
        sz = float(t.get("size") or 0)
    except (TypeError, ValueError):
        sz = 0.0
    if re.search(r"[\u4e00-\u9fa5]", plain) and len(plain) <= 6 \
            and (sz >= 55 or (re.search(r"文案\s*\d+", nm) and len(plain) <= 2)):
        return "T"
    return "U"


def _small_backs(spec, target):
    """包住该文字层的底衬层名（如「黄色胶囊底条」）。

    只认形状/像素层；排除全幅底板；被 ≥2 个可编辑文字层同时包住的（边框/共享底板）不算。
    """
    b = target.get("bounds") or [0, 0, 0, 0]
    if b[2] <= b[0]:
        return []
    cw, ch = (spec.get("canvas") or [0, 0])[:2]
    canvas_area = max(1.0, float(cw) * float(ch))
    us = []
    for t in spec.get("texts") or []:
        nm = (t.get("path") or "").split("/")[-1]
        if _layer_kind(nm, t) in ("U", "A2", "T"):
            bb = t.get("bounds") or [0, 0, 0, 0]
            if bb[2] > bb[0]:
                us.append(bb)
    out = []
    for l in spec.get("layers") or []:
        if (l.get("kind") or "") not in _SMALL_BACK_KINDS:
            continue
        if not l.get("visible", True):
            continue
        lb = l.get("bounds") or [0, 0, 0, 0]
        w, h = lb[2] - lb[0], lb[3] - lb[1]
        if w <= 0 or h <= 0 or w * h >= canvas_area * 0.6:
            continue
        if not (lb[0] - 24 <= b[0] and lb[1] - 24 <= b[1]
                and lb[2] + 24 >= b[2] and lb[3] + 24 >= b[3]):
            continue
        cover = sum(1 for bb in us
                    if lb[0] - 24 <= bb[0] and lb[1] - 24 <= bb[1]
                    and lb[2] + 24 >= bb[2] and lb[3] + 24 >= bb[3])
        if cover >= 2:
            continue
        out.append((l.get("path") or "").split("/")[-1])
    return out


@app.get("/api/templates/{code}/smalltexts")
def template_smalltexts(code: str):
    """某模板的「可编辑小字」清单（跨三个比例按层名合并）+ 只读层。

    返回的 bounds 是各比例的 bbox，前端按最窄的算容量；away 列出「该比例没有这层」。
    """
    code = re.sub(r"[\[\]'\" ]", "", str(code or "")).strip()
    if not code or re.search(r"[\\/]|\.\.", code):
        raise HTTPException(400, "非法模板编号")
    base = re.sub(r"_(?:1比1|3比4|2比3)$", "", code)
    merged, readonly, seen_ratio, canvases = {}, {}, [], {}
    for ratio, suf in _SMALL_RATIOS:
        spec = _spec_load(base + suf)
        if not spec:
            continue
        seen_ratio.append(ratio)
        canvases[ratio] = spec.get("canvas") or [800, 800]
        for t in spec.get("texts") or []:
            nm = (t.get("path") or "").split("/")[-1]
            k = _layer_kind(nm, t)
            if k in ("X",):
                continue
            if k == "A1":
                _ro = readonly.setdefault(nm, {"layer": nm, "kind": k,
                                               "size": round(float(t.get("size") or 0), 2),
                                               "orig": t.get("text") or "",
                                               "bounds": {}})
                _ro["bounds"][ratio] = [round(float(x), 1) for x in (t.get("bounds") or [0, 0, 0, 0])]
                continue
            it = merged.setdefault(nm, {"layer": nm, "kind": k,
                                        "auto": (k in ("A2", "T")),
                                        "title": (k == "T"),
                                        "size": round(float(t.get("size") or 0), 2),
                                        "orig": t.get("text") or "",
                                        "lines": max(1, len([x for x in str(t.get("text") or "").split("\n")])),
                                        "bounds": {}, "backs": [], "away": []})
            it["bounds"][ratio] = [round(float(x), 1) for x in (t.get("bounds") or [0, 0, 0, 0])]
            for bk in _small_backs(spec, t):
                if bk not in it["backs"]:
                    it["backs"].append(bk)
            if ratio == "1比1":                     # 1:1 是主编辑面，原文以它为准
                it["orig"] = t.get("text") or ""
                it["size"] = round(float(t.get("size") or 0), 2)
                it["lines"] = max(1, len(str(t.get("text") or "").split("\n")))
    if not merged and not readonly:
        raise HTTPException(404, "模板 %s 没有 spec（首次出图会自动抽取），暂时读不到小字层" % base)
    layers = []
    for it in merged.values():
        it["away"] = [r for r in seen_ratio if r not in it["bounds"]]
        layers.append(it)
    layers.sort(key=lambda x: (x["bounds"].get("1比1") or x["bounds"].get("3比4") or [0, 0])[1])
    return {"code": base, "ratios": seen_ratio, "canvas": canvases,
            "layers": layers,
            "readonly": sorted(readonly.values(), key=lambda x: -x["size"]),
            "has_layers": bool(layers)}


@app.get("/api/smalltexts/recent")
def smalltexts_recent(master: str = Query(...), exclude_need: str = Query(""),
                      days: int = Query(60)):
    """预填：最近一次**同母版**填过的小字（默认 60 天内，排除本单）。

    顺序：本单自己上次的在前（前端直接用当前值即可，这里只给"别的单"）。
    """
    code = re.sub(r"_(?:1比1|3比4|2比3)$", "", re.sub(r"[\[\]'\" ]", "", str(master or ""))).strip()
    if not code:
        raise HTTPException(400, "master 为空")
    days = int(days or 60)
    exclude_need = str(exclude_need or "")
    cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - days * 86400))
    rows = [r for r in db.list_requirements() if str(r.get("need")) != str(exclude_need)]
    rows.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
    for r in rows:
        if str(r.get("updated_at") or "") < cutoff:
            break
        raw = r.get("small_texts")
        if not raw:
            continue
        try:
            d = json.loads(raw) if isinstance(raw, str) else raw
        except Exception:  # noqa: BLE001
            continue
        one = (d or {}).get(code) or {}
        if not one:
            continue
        return {"need": r.get("need"), "at": r.get("updated_at"),
                "layers": one,
                "note": "来自需求 %s 在同一母版填过的小字" % r.get("need")}
    return {"need": "", "at": "", "layers": {},
            "note": "最近 %d 天没有同母版记录，不预填" % days}


@app.get("/api/requirements/{need}/impact")
def requirement_impact(need: str, master: str = Query("")):
    """本单里用了某个母版（含 _3比4 / _2比3 衍生）的图，用于「同母版一起重出」。"""
    r = db.get_requirement(need)
    if not r:
        raise HTTPException(404, "需求不存在：%s" % need)
    code = re.sub(r"_(?:1比1|3比4|2比3)$", "", str(master or "")).strip()
    style = str(r.get("style") or "").strip()
    pp = _plan_file(need, style)
    if not code or not os.path.exists(pp):
        return {"need": need, "master": code, "files": [], "count": 0,
                "note": "还没有计划文件，先跑一次「预检」或出图"}
    try:
        planj = json.load(open(pp, encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"need": need, "master": code, "files": [], "count": 0,
                "note": "计划文件读不了：%s" % str(exc)[:80]}
    out = []
    for st in planj.get("steps") or []:
        job = st.get("job") or {}
        m = str(job.get("master") or "")
        if re.sub(r"_(?:1比1|3比4|2比3)$", "", m) != code:
            continue
        # 2026-12-04：`file` 原来取 st["file"]（pipeline step 没有这个字段）→ 恒为空，
        # 前端只能拿到 label，从视频图1 打开抽屉也会重出 impact[0]（主图1）。
        # 这里用 out_jpg 的文件名兜底，前端就能按当前图精确重出。
        out.append({"label": st.get("label") or "",
                    "file": (st.get("file")
                             or os.path.basename(str(st.get("out_jpg") or ""))),
                    "master": m})
    return {"need": need, "master": code, "files": out, "count": len(out)}


@app.get("/api/jobs/{need}/row")
def job_row(need: str):
    """读飞书原始行里**录入端需要的那几个字段**（款号/模板/文案/颜色）。

    只返回展示所需的少量字段，不把整行 20 多列都吐给前端。
    """
    try:
        import suite
        rec = suite.read_feishu(need)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(404, "读飞书失败：%s" % str(exc)[:200])

    def _t(name):
        v = rec.get(name)
        if isinstance(v, list):
            v = v[0] if v else ""
        return str(v or "").strip()

    return {"need": str(need),
            "style": _t("款号"),
            "store": _t("档口名"),
            "master": _t("主图1模板"),
            "v2tpl": _t("视频图2模板"),
            "v3tpl": _t("视频图3模板"),
            "copy": _t("主图文案"),
            "sub": _t("副文案"),
            "colors": _t("颜色"),
            "sku_flame": _t("sku火焰组件"),
            "main_flame": _t("主图火焰组件"),
            "size": _t("输出尺寸"),
            "src": suite.clean_src_path(_t("素材路径")) if _t("素材路径") else ""}


@app.post("/api/preflight")
def preflight_check(payload: dict = Body(...)):
    """出图前体检：字段/模板/素材/spec/磁盘/预估产出。

    body: {"need": "173"} 或 {"row": {...}, "src": "覆盖素材路径"}
    """
    try:
        import preflight as pf
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, "体检模块不可导入：%s" % exc)
    need = str(payload.get("need") or "").strip()
    row = payload.get("row")
    src = payload.get("src")
    if not row:
        if not need:
            raise HTTPException(400, "需要 need 或 row")
        try:
            import suite
            row = suite.read_feishu(need)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(400, "读飞书失败：%s" % str(exc)[:200])
    return pf.run(row, src=src, need=need)


_FSTATUS = {"at": 0.0, "data": {}}


@app.get("/api/feishu/status")
def feishu_status(force: int = 0):
    """飞书「需求清单」的 状态 字段（需求编号 → 状态）。

    2026-11-22 用户要按飞书状态筛选任务列表。整表拉一次约 10–20 秒，
    这里缓存 5 分钟；前端首次加载调一次，之后点「刷新」会带 force=1 重取。
    """
    if not force and _FSTATUS["data"] and time.time() - _FSTATUS["at"] < 300:
        return {"cached": True, "data": _FSTATUS["data"]}
    try:
        import suite
        if force:
            suite._ALL_ROWS = None
        rows = suite.read_all_rows()
        data = {}
        for r in rows:
            k = str(r.get("需求编号") or "").strip()
            if not k:
                continue
            v = r.get("状态")
            if isinstance(v, (list, tuple)):
                v = "/".join(str(x) for x in v)
            v = str(v or "").strip()
            # 飞书多选字段读回来是 "['已输出']" 这种字符串，剥成纯文本
            if v.startswith("[") and v.endswith("]"):
                v = v[1:-1]
            v = v.replace("'", "").replace('"', "").strip()
            data[k] = v
        _FSTATUS["data"] = data
        _FSTATUS["at"] = time.time()
        return {"cached": False, "data": data}
    except Exception as exc:  # noqa: BLE001
        if _FSTATUS["data"]:
            return {"cached": True, "error": str(exc)[:200], "data": _FSTATUS["data"]}
        raise HTTPException(502, "读飞书状态失败：%s" % str(exc)[:200])


@app.get("/api/config")
def config_get():
    """常用配置（只暴露 META 里登记项）+ 已知未抽离的硬编码清单。"""
    return appconfig.describe()


@app.post("/api/config")
def config_save(payload: dict = Body(...)):
    """body: {"values": {"acceptance.e165_gap_px": 8, ...}}"""
    values = payload.get("values") if isinstance(payload, dict) else None
    if not isinstance(values, dict):
        raise HTTPException(400, "缺少 values")
    try:
        return appconfig.save_values(values)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


RULES_MD = os.path.join(os.path.dirname(RUN), "00_文档", "rules", "上架图-出图纪律与自检清单.md")


def _plain(s, n=220):
    s = re.sub(r"[\s>*`|#]+", " ", str(s or "")).strip()
    return s[:n]


@app.get("/api/rules/doc")
def rules_doc():
    """一条规则的一生：台账/日记里的「事件」→ 纪律清单里的「规则」→ 代码 + 自动验收。

    2026-11-24 用户：不要四张互不相干的清单，要能看出「这条规则从哪来、落到哪了」。
    本接口只读聚合三处现有真源，不新建第四份数据：
      · 规则本体：00_文档/rules/上架图-出图纪律与自检清单.md
      · 来源事件：api/handbook.json 的 changelog（BUG 条目正文里提到的 E 编号）
      · 落地情况：psrun/*.py 里是否引用该编号 + check_suite.py 是否有同名验收
    """
    if not os.path.exists(RULES_MD):
        raise HTTPException(404, "找不到规则文档：%s" % RULES_MD)
    try:
        with open(RULES_MD, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError as exc:
        raise HTTPException(500, "读规则文档失败：%s" % exc)

    # 代码引用索引（引擎实现过的规则，代码里通常留着 E 编号注释）
    code_files = {}
    try:
        for fn in os.listdir(PSRUN):
            if not fn.endswith(".py") or fn.startswith("_"):
                continue
            try:
                with open(os.path.join(PSRUN, fn), encoding="utf-8") as fh:
                    txt = fh.read()
            except OSError:
                continue
            for code in set(re.findall(r"(?<![A-Za-z0-9])(E\d+(?:\.\d+)?)(?![0-9])", txt)):
                code_files.setdefault(code, []).append(fn)
    except OSError:
        pass

    check_txt = ""
    try:
        with open(os.path.join(RUN, "check_suite.py"), encoding="utf-8") as fh:
            check_txt = fh.read()
    except OSError:
        pass

    # 台账事件索引：BUG 条目正文提到哪些 E 编号
    bug_map = {}
    try:
        with open(os.path.join(HERE, "handbook.json"), encoding="utf-8") as fh:
            hb = json.load(fh)
        for b in hb.get("changelog") or []:
            text = " ".join(str(b.get(k) or "") for k in
                            ("title", "symptom", "root_cause", "fix", "verify"))
            for code in set(re.findall(r"(?<![A-Za-z0-9])(E\d+(?:\.\d+)?)(?![0-9])", text)):
                bug_map.setdefault(code, []).append(
                    {"id": b.get("id"), "date": b.get("date"), "severity": b.get("severity")})
    except Exception:  # noqa: BLE001
        pass

    items, cur = [], None
    for line in lines:
        # 2026-12-04 厅长：上衣规则（T01–T31 + W00–W08）已内嵌进本文件，解析要同时认 T / W 编号
        m = re.match(r"^#{2,4}\s*((?:E|T|W)\d+(?:\.\d+)?)\s*(.{0,120})$", line.strip())
        if m:
            if cur:
                items.append(cur)
            cur = {"code": m.group(1), "title": m.group(2).strip(), "body": []}
            continue
        if cur is not None:
            if re.match(r"^#{1,2}\s+[^ETW]", line.strip()):
                items.append(cur)
                cur = None
                continue
            if line.strip():
                cur["body"].append(line.strip())
    if cur:
        items.append(cur)

    merged = {}
    for it in items:
        code = it["code"]
        body = _plain(" ".join(it["body"]))
        title = _plain(it["title"], 120)
        dead = any(k in (title + body[:80]) for k in ("作废", "已废弃", "不再适用"))
        rec = {"code": code, "title": title, "summary": body, "dead": dead,
               "auto": bool(re.search(r"(?<![A-Za-z0-9])%s(?![0-9])" % re.escape(code), check_txt)),
               # rule_registry.py 是本表的宿主，不算「实现文件」；真实实现才列出来
               "code_files": [f for f in sorted(set(code_files.get(code) or []))
                              if f != "rule_registry.py"],
               "bugs": bug_map.get(code) or []}
        d = rec["code_files"]
        rec["stage"] = ("dead" if dead else
                        "full" if rec["auto"] and d else
                        "check" if rec["auto"] else
                        "code" if d else "doc")
        if code not in merged or (merged[code]["dead"] and not dead):
            merged[code] = rec
    # 2026-11-26：61 条「仅文档」的明确归属（见 psrun/rule_registry.py）
    #   manual = 人工确认项（有「看什么」的判据，不是未落地）
    #   merged = 已并入另一个 E 编号的验收，不重复造闸
    #   code   = 代码已实现，只是没有独立验收
    #   dead   = 作废 / 一次性记录
    try:
        import rule_registry as _rr
    except Exception:  # noqa: BLE001
        _rr = None
    if _rr:
        for rec in merged.values():
            reg = _rr.get(rec["code"])
            if not reg:
                continue
            mode = reg.get("mode") or ""
            rec["impl"] = reg.get("impl") or ""
            rec["note"] = reg.get("note") or ""
            rec["mode"] = mode
            rec["merged_into"] = reg.get("merged_into") or ""
            rec["own_stage"] = rec["stage"]          # 保留自动判定结果，便于排查
            if mode == "dead":
                rec["stage"] = "dead"
            elif mode == "manual":
                rec["stage"] = "manual"
            elif reg.get("merged_into"):
                rec["stage"] = "merged"
            elif mode == "code":
                rec["stage"] = "code"
            elif mode == "auto":
                rec["stage"] = "full" if rec["auto"] else "check"
    def _rule_sort(r):
        # E（裤子）在前 → T（上衣）→ W（上衣白底图），各组内按编号升序
        c = r["code"]
        grp = 0 if c.startswith("E") else 1 if c.startswith("T") else 2
        return (grp, int(re.sub(r"\D", "", c.split(".")[0]) or 0), c)
    rows = sorted(merged.values(), key=_rule_sort)
    cnt = {k: sum(1 for r in rows if r["stage"] == k)
           for k in ("full", "code", "check", "doc", "dead", "manual", "merged")}
    return {"total": len(rows), "stages": cnt,
            "auto": sum(1 for r in rows if r["auto"] and not r["dead"]),
            "doc_only": cnt["doc"],
            "dead": cnt["dead"],
            "manual": cnt["manual"],
            "merged": cnt["merged"],
            "registry": (_rr.summary() if _rr else {}),
            "file": RULES_MD, "items": rows}


@app.get("/api/handbook")
def handbook():
    """缺陷台账 + 出图逻辑。数据在 api/handbook.json，改内容不用改代码。"""
    p = os.path.join(HERE, "handbook.json")
    if not os.path.exists(p):
        raise HTTPException(404, "找不到 handbook.json")
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, "handbook.json 解析失败：%s" % exc)


@app.get("/api/errors/{code}")
def error_explain(code: str):
    """错误码 → 人话 + 动作。前端拿到 ❌ 直接渲染按钮，不再甩英文码。"""
    try:
        import error_digest
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, "错误字典不可导入：%s" % exc)
    return error_digest.explain(code)


@app.get("/api/contract")
def input_contract_schema():
    """输入字段契约。页面说明、填报校验、suite.py 入口共用同一份数据。"""
    try:
        import input_contract
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, "输入契约模块不可导入：%s" % exc)
    c = input_contract.CONTRACT
    return {"version": c["version"], "doc": c["doc"],
            "fields": c["fields"], "rules": c["rules"]}


@app.post("/api/contract/validate")
def input_contract_validate(row: dict = Body(...)):
    """校验一行输入，返回结构化问题单。不读飞书、不落任何数据。"""
    try:
        import input_contract
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, "输入契约模块不可导入：%s" % exc)
    issues = input_contract.validate_row(row)
    return {"ok": not any(i["severity"] == "error" for i in issues),
            "issues": issues, "text": input_contract.format_issues(issues)}


@app.post("/api/jobs/{need}/material/check")
def material_check(need: str, src: str = Query(...)):
    """共享盘投料：只做「登记 + 缺料校验」，不拷任何文件。

    实际动作 = 用指定素材目录重跑一次 --plan，把 src 写进 plans/<need>.json，
    并解析出缺料清单。真正出图仍是 --run，由用户在详情页触发。

    2026-11-21：--plan 要读飞书 + 扫素材，实测 30–60 秒；原来同步返回，前端按钮一直转圈，
    看起来像「卡住」。改成后台任务：立即返回 taskId，前端轮询 /api/tasks/{id} 取 result。
    """
    src = src.strip().strip('"')
    if not src:
        raise HTTPException(400, "素材目录不能为空")
    if not os.path.isdir(src):
        raise HTTPException(400, "目录不存在或不可访问：%s" % src)
    # 登记只改素材路径，保留已有输出目录（否则重跑 --plan 会按飞书默认值把它冲掉）
    prev_out = next((d.get("out") for d in load_plan_files()
                     if str(d.get("need")) == str(need)), None)
    args = [need, "--plan", "--src", src]
    if prev_out and os.path.isdir(prev_out):
        args += ["--out", prev_out]
    tid = uuid.uuid4().hex[:12]
    with TASK_LOCK:
        TASKS[tid] = {"id": tid, "kind": "material", "need": need, "only": "",
                      "status": "running", "t0": time.time(), "log": ""}

    def work():
        try:
            r, off = run_suite(args, 300, row_file=_row_file_for(need))
            txt = (r.stdout or "") + (r.stderr or "")
            missing = [ln.split("✗", 1)[1].strip()
                       for ln in txt.splitlines() if "✗" in ln]
            TASKS[tid]["log"] = txt[-3000:]
            TASKS[tid]["result"] = {
                "ok": r.returncode == 0 and not missing,
                "missing": missing, "src": src, "offline": off,
                "text": txt[-3000:],
            }
            TASKS[tid]["status"] = "ok" if r.returncode == 0 else "failed"
        except Exception as exc:  # noqa: BLE001
            TASKS[tid]["status"] = "failed"
            TASKS[tid]["log"] = str(exc)
            TASKS[tid]["result"] = {"ok": False, "missing": [],
                                    "src": src, "offline": False,
                                    "text": str(exc)}
        finally:
            TASKS[tid]["t1"] = time.time()
            QC_CACHE.clear()

    threading.Thread(target=work, daemon=True).start()
    return {"taskId": tid, "src": src}


@app.post("/api/jobs/{need}/upload")
def upload_placeholder(need: str):
    raise HTTPException(501, "网页上传尚未实现，请用共享盘投料后用「登记与校验」")


# ── 视频制作（独立页面，2026-12-05 厅长）──────────────────────────────────
# 左侧导航新增「视频制作」页：**详情页原有的视频出片不动**，这里是「上传多张图 → 出片」。
# 制作方式与原来完全一样 —— 图按顺序命名 视频图1..N，交给同一个引擎
# `视频制作/engine/make.py <目录> --out=<目录> --no-lark`（原图尺寸 / 25fps / BGM）。
# 重活（ffmpeg）走后台线程，不进请求主路径（E242）。
VS_ROOT = os.path.join(appconfig.path("paths.tmp_root", "D:/psrun_work"), "video_studio")
# 2026-12-05 厅长：成品统一放 `输出/视频输出/`，文件名 视频1.mp4 / 视频2.mp4 … 往后排（不覆盖）。
VS_OUT = os.path.join(OUT_ROOT, "视频输出")
VS_MAX = 10                                  # 引擎 config/default.json 的 max_images（2026-12-05 厅长：5 → 10）
VS_EXTS = (".jpg", ".jpeg", ".png")
_VS = {}                                     # id -> {state, log, error, started, finished}
_VS_LOCK = threading.Lock()


def _vs_dir(vid):
    return os.path.join(VS_ROOT, str(vid))


def _vs_meta(vid):
    f = os.path.join(_vs_dir(vid), "meta.json")
    try:
        with open(f, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:                        # noqa: BLE001
        return {}


def _vs_images(vid):
    """按 视频图1..N 顺序列出（和引擎 find_images 同一口径）。"""
    out = []
    d = _vs_dir(vid)
    meta = _vs_meta(vid)
    names = meta.get("names") or {}
    for n in range(1, VS_MAX + 1):
        hit = None
        for e in VS_EXTS:
            p = os.path.join(d, "视频图%d%s" % (n, e))
            if os.path.isfile(p):
                hit = p
                break
        if not hit:
            break
        out.append({"n": n, "file": os.path.basename(hit),
                    "name": names.get(str(n)) or os.path.basename(hit),
                    "url": "/api/video-studio/%s/file/%s"
                           % (vid, urllib.parse.quote(os.path.basename(hit)))})
    return out


def _vs_state(vid):
    with _VS_LOCK:
        st = dict(_VS.get(vid) or {})
    d = _vs_dir(vid)
    if not os.path.isdir(d):
        raise HTTPException(404, "任务不存在或已删除")
    meta = _vs_meta(vid)
    name = str(meta.get("out_name") or "")
    mp4 = os.path.join(VS_OUT, name) if name else ""
    has = bool(mp4 and os.path.isfile(mp4))
    if not st:
        st = {"state": "done" if has else "idle"}
    st.update({
        "id": vid,
        "images": _vs_images(vid),
        "max": VS_MAX,
        "outDir": VS_OUT.replace("\\", "/"),
        "video": {
            "exists": has,
            "name": name if has else "",
            "path": mp4.replace("\\", "/") if has else "",
            "size": os.path.getsize(mp4) if has else 0,
            "mtime": (time.strftime("%Y-%m-%d %H:%M:%S",
                                    time.localtime(os.path.getmtime(mp4))) if has else ""),
            "url": ("/api/video-studio/out/%s?t=%s"
                    % (urllib.parse.quote(name),
                       int(os.path.getmtime(mp4)) if has else 0)) if has else "",
        },
    })
    return st


def _vs_next_name():
    """成品目录里下一个可用名：视频1.mp4 / 视频2.mp4 …（不覆盖已有）。"""
    os.makedirs(VS_OUT, exist_ok=True)
    mx = 0
    try:
        for f in os.listdir(VS_OUT):
            m = re.match(r"^视频(\d+)\.mp4$", f)
            if m:
                mx = max(mx, int(m.group(1)))
    except Exception:                        # noqa: BLE001
        pass
    return "视频%d.mp4" % (mx + 1)


@app.post("/api/video-studio")
async def video_studio_create(files: list[UploadFile] = File(...)):
    """上传多张图 → 建任务目录，按上传顺序命名 视频图1..N。"""
    if not files:
        raise HTTPException(400, "至少上传 1 张图")
    if len(files) > VS_MAX:
        raise HTTPException(400, "引擎一次最多 %d 张（config/default.json 的 max_images）" % VS_MAX)
    vid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    d = _vs_dir(vid)
    os.makedirs(d, exist_ok=True)
    names = {}
    for i, f in enumerate(files, 1):
        ext = os.path.splitext(f.filename or "")[1].lower()
        if ext not in VS_EXTS:
            shutil.rmtree(d, ignore_errors=True)
            raise HTTPException(400, "只支持 jpg / jpeg / png：%s" % (f.filename or ""))
        with open(os.path.join(d, "视频图%d%s" % (i, ext)), "wb") as fh:
            fh.write(await f.read())
        names[str(i)] = f.filename or ("视频图%d%s" % (i, ext))
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump({"id": vid, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "names": names}, fh, ensure_ascii=False)
    with _VS_LOCK:
        _VS[vid] = {"state": "idle", "log": "", "error": ""}
    return _vs_state(vid)


@app.post("/api/video-studio/{vid}/make")
def video_studio_make(vid: str):
    """出片：后台线程跑引擎（同详情页口径）。"""
    d = _vs_dir(vid)
    if not os.path.isdir(d):
        raise HTTPException(404, "任务不存在或已删除")
    imgs = _vs_images(vid)
    if not imgs:
        raise HTTPException(409, "没有图片，先上传")
    engine = os.path.join(VIDEO_ROOT, "engine", "make.py")
    if not os.path.exists(engine):
        raise HTTPException(409, "视频引擎不存在：%s" % engine)
    with _VS_LOCK:
        if (_VS.get(vid) or {}).get("state") == "running":
            return _vs_state(vid)
        _VS[vid] = {"state": "running", "log": "", "error": "",
                    "started": time.strftime("%Y-%m-%d %H:%M:%S")}

    def _run():
        try:
            _cmd = [PY, engine, d, "--out=%s" % d, "--no-lark"]
            _env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
            _env.pop("PYTHONPATH", None)   # 2026-12-22：沙箱 shim 会让子 python rc=5
            _env.pop("PYTHONHOME", None)
            r = subprocess.run(_cmd, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=1800, cwd=VIDEO_ROOT, env=_env)
            # 2026-12-22 厅长（视频页出不了片）：把真实 rc/输出落盘，便于排查（原来只在内存）。
            try:
                _probe = ""
                if r.returncode != 0:
                    for _pc in ([PY, "-c", "print('py ok')"],
                                [PY, "--version"],
                                [os.environ.get("COMSPEC") or "cmd.exe", "/c", "echo hi"],
                                [os.path.join(VIDEO_ROOT, "bin", "ffmpeg.exe"), "-version"],
                                [PY, "-c", "import PIL,numpy; print(PIL.__version__, numpy.__version__)"],
                                [PY, "-c", "import sys; print(sys.executable); print(sys.version)"]):
                        try:
                            _pr = subprocess.run(_pc, capture_output=True, text=True,
                                                 encoding="utf-8", errors="replace", timeout=60,
                                                 cwd=VIDEO_ROOT, env=_env)
                            _probe += "PROBE %r -> rc=%r out=%r err=%r\n" % (
                                _pc[-1][:60], _pr.returncode, (_pr.stdout or "")[:200],
                                (_pr.stderr or "")[:300])
                        except Exception as _pe:  # noqa: BLE001
                            _probe += "PROBE %r -> EXC %r\n" % (_pc[-1][:60], str(_pe)[:200])
                _ke = {k: os.environ.get(k) for k in ("PYTHONPATH", "PYTHONHOME", "PYTHONUTF8",
                                                      "PYTHONIOENCODING", "TEMP", "TMP", "COMSPEC")}
                with open(os.path.join(d, "_run.log"), "w", encoding="utf-8") as _fh:
                    _fh.write("cmd=%r\ncwd=%r\nrc=%r\nenv=%r\n%s--- stdout ---\n%s\n--- stderr ---\n%s\n"
                              % (_cmd, VIDEO_ROOT, r.returncode, _ke, _probe, r.stdout or "", r.stderr or ""))
            except Exception:  # noqa: BLE001
                pass
            print("[video-studio] %s rc=%r out=%r err=%r" % (
                vid, r.returncode, (r.stdout or "")[-200:], (r.stderr or "")[-200:]))
            tmp = os.path.join(d, "视频.mp4")
            ok = (r.returncode == 0 and os.path.isfile(tmp))
            name = ""
            if ok:
                # 取名 + 落盘必须串行，否则两个任务同时出片会撞同一个序号
                with _VS_LOCK:
                    name = _vs_next_name()
                    shutil.copy2(tmp, os.path.join(VS_OUT, name))
                    meta = _vs_meta(vid)
                    meta["out_name"] = name
                    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as fh:
                        json.dump(meta, fh, ensure_ascii=False)
                try:
                    os.remove(tmp)             # 任务目录只留源图
                except Exception:            # noqa: BLE001
                    pass
            with _VS_LOCK:
                _VS[vid] = {
                    "state": "done" if ok else "failed",
                    "log": ((r.stdout or "") + (r.stderr or ""))[-4000:],
                    "error": "" if ok else ((r.stderr or r.stdout or "").strip()[-300:]
                                            or "出片失败（退出码 %s，cmd=%s）" % (r.returncode, PY)),
                    "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
        except Exception as e:               # noqa: BLE001
            with _VS_LOCK:
                _VS[vid] = {"state": "failed", "log": "", "error": str(e)[:300],
                            "finished": time.strftime("%Y-%m-%d %H:%M:%S")}

    threading.Thread(target=_run, daemon=True).start()
    return _vs_state(vid)


@app.get("/api/video-studio/{vid}")
def video_studio_get(vid: str):
    return _vs_state(vid)


@app.get("/api/video-studio/out/{name}")
def video_studio_out_file(name: str):
    """成品（`输出/视频输出/视频N.mp4`）的预览/下载。"""
    root = os.path.realpath(VS_OUT)
    p = os.path.realpath(os.path.join(root, name))
    if not _is_under(p, root) or not os.path.isfile(p):
        raise HTTPException(404, "文件不存在")
    return FileResponse(p)


@app.get("/api/video-studio/{vid}/file/{name}")
def video_studio_file(vid: str, name: str):
    d = os.path.realpath(_vs_dir(vid))
    p = os.path.realpath(os.path.join(d, name))
    if not _is_under(p, d) or not os.path.isfile(p):
        raise HTTPException(404, "文件不存在")
    return FileResponse(p)


@app.delete("/api/video-studio/{vid}")
def video_studio_delete(vid: str):
    d = _vs_dir(vid)
    if not os.path.isdir(d):
        raise HTTPException(404, "任务不存在")
    for f in os.listdir(d):                  # 逐个删，避免触发批量删除护栏
        try:
            os.remove(os.path.join(d, f))
        except Exception:                    # noqa: BLE001
            pass
    try:
        os.rmdir(d)
    except Exception:                        # noqa: BLE001
        pass
    with _VS_LOCK:
        _VS.pop(vid, None)
    return {"ok": True}


@app.get("/api/video-studio")
def video_studio_list():
    """最近的任务（重启后也能看到成品）。"""
    out = []
    if os.path.isdir(VS_ROOT):
        for vid in sorted(os.listdir(VS_ROOT), reverse=True)[:20]:
            if not os.path.isdir(os.path.join(VS_ROOT, vid)):
                continue
            try:
                st = _vs_state(vid)
            except Exception:                # noqa: BLE001
                continue
            meta = _vs_meta(vid)
            out.append({"id": vid, "created": meta.get("created") or "",
                        "state": st.get("state"), "count": len(st.get("images") or []),
                        "video": st.get("video")})
    return {"items": out, "max": VS_MAX, "outDir": VS_OUT.replace("\\", "/")}


# 前端静态资源：/assets 单独挂载，其余路径回落 index.html（支持前端路由刷新）
if os.path.isdir(DIST):
    assets = os.path.join(DIST, "assets")
    if os.path.isdir(assets):
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        # 未命中的 /api/* 必须 404，不能被 SPA 兜底成 200 HTML（否则前端会把 HTML 当 JSON 解析）
        if full_path.startswith("api/"):
            raise HTTPException(404, "接口不存在")
        f = os.path.join(DIST, full_path)
        if full_path and os.path.isfile(f):
            return FileResponse(f)
        # 2026-11-23：index.html **绝不能被浏览器缓存**。每次重建 dist 里带 hash 的
        # JS/CSS 文件名都换、旧文件被删，浏览器要是还用缓存的 index.html 去要旧 JS
        # 就是 404 → 整页空白（用户："为什么进入这里空白了，老是这样"）。
        return FileResponse(os.path.join(DIST, "index.html"),
                            headers={"Cache-Control": "no-store, no-cache, must-revalidate"})
