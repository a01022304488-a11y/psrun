# -*- coding: utf-8 -*-
"""db.py —— 本地 SQLite 元数据库（2026-11-22 起为「需求清单」的唯一来源）

设计口径（与用户确认）：
  · 单机、3–5 人、低并发 → SQLite + WAL，单进程 uvicorn；
  · 只存元数据（需求 / 队列 / 审计），PSD/JPG 仍在文件系统，库里只存路径；
  · 不做程序化硬删除：需求软删（deleted_at），审计只增不改；
  · 主键一律 UUID，需求编号只是人看的业务号（续号 max+1）。
"""
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime

from listing_categories import requirement_category, validate_category

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.dirname(HERE)
DATA_DIR = os.path.join(RUN, "data")
DB_PATH = os.environ.get("PSRUN_DB") or os.path.join(DATA_DIR, "psrun.db")

_LOCK = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS requirements (
    id            TEXT PRIMARY KEY,
    need          TEXT NOT NULL UNIQUE,
    style         TEXT DEFAULT '',
    store         TEXT DEFAULT '',
    colors        TEXT DEFAULT '[]',
    master        TEXT DEFAULT '',
    v2tpl         TEXT DEFAULT '',
    v3tpl         TEXT DEFAULT '',
    v_follow      TEXT,                       -- 视频图2-5 跟随主图N：NULL=历史单(按老逻辑)、''=不跟随、'2,4'=跟这几张
    flame         TEXT DEFAULT '',            -- 主图火焰组件：'' / 1 / 2 / 3 / 4 / 否
    m1_tpl        TEXT DEFAULT '',            -- 主图1 模板（旧字段 master 的别名，逐步统一）
    m2_tpl        TEXT DEFAULT '',            -- 主图2 模板；空 = 原图直出
    m3_tpl        TEXT DEFAULT '',
    m4_tpl        TEXT DEFAULT '',
    m5_tpl        TEXT DEFAULT '',
    slot_copy     TEXT DEFAULT '{}',          -- 每位文案：{"2":{"title":"","sub":""},...}
    v4tpl         TEXT DEFAULT '',            -- 视频图4 拼图模板覆盖（空=按颜色数自动）
    v5tpl         TEXT DEFAULT '',            -- 视频图5 拼图模板覆盖
    size          TEXT DEFAULT '1200×1200',
    src           TEXT DEFAULT '',
    copy_title    TEXT DEFAULT '',
    copy_sub      TEXT DEFAULT '',
    copy_v2       TEXT DEFAULT '',
    copy_v3       TEXT DEFAULT '',            -- 2026-12-03：视频图3 自己的标题文案
    copy_v4       TEXT DEFAULT '',            -- 视频图4 自己的标题文案
    copy_v5       TEXT DEFAULT '',            -- 视频图5 自己的标题文案
    fabric_tag    TEXT DEFAULT '',
    fabric_body   TEXT DEFAULT '',
    priority      INTEGER DEFAULT 0,
    note          TEXT DEFAULT '',
    status        TEXT DEFAULT 'new',
    keep_psd      INTEGER DEFAULT 1,
    confirmed_at  TEXT,
    confirmed_by  TEXT,
    source        TEXT DEFAULT 'local',
    record_id     TEXT,
    legacy_status TEXT DEFAULT '',
    product_name  TEXT DEFAULT '',            -- 品名（企微表 C 列）
    code          TEXT DEFAULT '',            -- 编码（企微表 D 列）
    created_at    TEXT,
    updated_at    TEXT,
    created_by    TEXT,
    owner_id      TEXT DEFAULT '',            -- 归属账号（隔离用；users.id）
    completed_at  TEXT DEFAULT '',            -- 出图完成时间（工作量统计按此日期）
    deleted_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_req_need ON requirements(need);
CREATE INDEX IF NOT EXISTS idx_req_status ON requirements(status);

-- 2026-11-22：档口编码（从《档口编码.xlsx》导入，新建需求时下拉选择）
CREATE TABLE IF NOT EXISTS stores (
    name       TEXT PRIMARY KEY,
    code       TEXT DEFAULT '',
    note       TEXT DEFAULT '',
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS runs (
    id           TEXT PRIMARY KEY,
    need         TEXT NOT NULL,
    kind         TEXT NOT NULL DEFAULT 'full',
    only         TEXT DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'queued',
    priority     INTEGER DEFAULT 0,
    keep_psd     INTEGER DEFAULT 1,
    retry        INTEGER DEFAULT 0,
    enqueued_at  TEXT,
    started_at   TEXT,
    finished_at  TEXT,
    log          TEXT DEFAULT '',
    error        TEXT DEFAULT '',
    params       TEXT DEFAULT '',           -- 2026-11-23：kind='single' 的参数 JSON
    pid          INTEGER DEFAULT 0,         -- 2026-11-24：跑这一单的进程号（查孤儿用）
    beat_at      TEXT DEFAULT ''            -- 2026-11-24：心跳；超时未更新 = 进程已死
);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status, priority DESC, enqueued_at);

CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    actor       TEXT DEFAULT '',
    action      TEXT NOT NULL,
    target_type TEXT DEFAULT '',
    target_id   TEXT DEFAULT '',
    summary     TEXT DEFAULT '',
    before_json TEXT,
    after_json  TEXT,
    source      TEXT DEFAULT 'web',
    host        TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts DESC);
CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_log(target_type, target_id);

CREATE TABLE IF NOT EXISTS defect_tags (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    need     TEXT NOT NULL,
    image    TEXT DEFAULT '',
    types    TEXT DEFAULT '[]',
    note     TEXT DEFAULT '',
    actor    TEXT DEFAULT '',
    source   TEXT DEFAULT 'web',
    regions    TEXT DEFAULT '[]',           -- 多问题：[{type,bbox,note,expect}]
    expect     TEXT DEFAULT '',
    status     TEXT DEFAULT 'open',         -- open/fixing/check/done/ignored/blocked
    ticket_no  TEXT DEFAULT '',
    fix_action TEXT DEFAULT '',
    fix_label  TEXT DEFAULT '',
    fix_reason TEXT DEFAULT '',
    fix_source TEXT DEFAULT '',
    fix_params TEXT DEFAULT '{}',
    run_id     TEXT DEFAULT '',
    resolved_at TEXT DEFAULT '',
    resolved_by TEXT DEFAULT '',
    last_error TEXT DEFAULT '',
    updated_at TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_defect_need ON defect_tags(need);

CREATE TABLE IF NOT EXISTS rules (
    id          TEXT PRIMARY KEY,
    scope_type  TEXT NOT NULL,          -- style | master | global
    scope_value TEXT DEFAULT '',
    key         TEXT NOT NULL,          -- fill / crop_left / shift / template / ...
    value       TEXT NOT NULL,
    note        TEXT DEFAULT '',
    enabled     INTEGER DEFAULT 1,
    created_at  TEXT,
    updated_at  TEXT,
    updated_by  TEXT
);
CREATE INDEX IF NOT EXISTS idx_rules_scope ON rules(scope_type, scope_value);

CREATE TABLE IF NOT EXISTS suggestions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    need        TEXT NOT NULL,
    image       TEXT DEFAULT '',
    types       TEXT DEFAULT '[]',
    action      TEXT DEFAULT '',
    params      TEXT DEFAULT '{}',
    reason      TEXT DEFAULT '',
    confidence  REAL DEFAULT 0,
    model       TEXT DEFAULT '',
    status      TEXT DEFAULT 'new',      -- new | applied | ignored
    handled_at  TEXT,
    handled_by  TEXT
);
CREATE INDEX IF NOT EXISTS idx_sug_need ON suggestions(need, status);

-- 2026-12-12 厅长：上架信息（从需求清单点「同步到上架信息」带过来的待上架条目）
CREATE TABLE IF NOT EXISTS listing_info (
    id          TEXT PRIMARY KEY,
    need        TEXT NOT NULL UNIQUE,        -- 需求编号（一条需求只留一条上架信息，重复同步=更新）
    created_by  TEXT DEFAULT '',             -- 创建人（需求的新建人）
    owner_id    TEXT DEFAULT '',             -- 归属账号（users.id；按创建人隔离）
    store       TEXT DEFAULT '',             -- 档口
    style       TEXT DEFAULT '',             -- 款号
    category    TEXT DEFAULT '',
    source      TEXT DEFAULT 'sync',         -- sync=从制图需求同步，manual=独立登记
    code        TEXT DEFAULT '',             -- 编码：通用 / 班尼路
    goods_code  TEXT DEFAULT '',             -- 商品编码（人填）
    colors      TEXT DEFAULT '[]',           -- 颜色（JSON 数组）
    out_dir     TEXT DEFAULT '',             -- 成品路径
    status      TEXT DEFAULT '待上架',        -- 待上架 / 已上架 / 暂缓
    price_normal TEXT DEFAULT '',            -- 常规价格（元，人填；空=未填）
    price_fleece TEXT DEFAULT '',            -- 加绒价格（元，人填；空=未填）
    note        TEXT DEFAULT '',
    synced_at   TEXT DEFAULT '',             -- 最近一次从需求同步的时间
    synced_by   TEXT DEFAULT '',             -- 谁点的同步
    updated_at  TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_listing_need ON listing_info(need);

CREATE TABLE IF NOT EXISTS llm_calls (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    ts                TEXT NOT NULL,
    kind              TEXT DEFAULT 'triage',
    need              TEXT DEFAULT '',
    model             TEXT DEFAULT '',
    prompt_tokens     INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    cost_cny          REAL DEFAULT 0,
    ok                INTEGER DEFAULT 0,
    shadow            INTEGER DEFAULT 1,
    result_json       TEXT,
    error             TEXT DEFAULT ''
);
"""

REQ_FIELDS = ("need", "style", "store", "colors", "master", "v2tpl", "v3tpl", "v_follow", "flame",
              "m1_tpl", "m2_tpl", "m3_tpl", "m4_tpl", "m5_tpl", "slot_copy", "v4tpl", "v5tpl", "size",
              "src", "copy_title", "copy_sub", "copy_v2", "copy_v3", "copy_v4", "copy_v5",
              "fabric_tag", "fabric_body",
              "small_texts",                     # 2026-11-24：出图时手填的小字（按母版分组的 JSON）
              "tag_texts",                       # 2026-11-25：吊牌五行文字覆盖（JSON）
              "all_fleece",                      # 2026-11-26 厅长：全色加绒开关（1=所有基色都出加绒 SKU）
              "sku_flame",                       # 2026-11-27 厅长：sku火焰组件（''/1/2/3/4/5/否）
              "product_name",                    # 2026-12-01 厅长：品名（企微表 C 列，填吊牌用）
              "code",                            # 2026-12-01 厅长：编码（企微表 D 列，通用/班尼路）
              "s17_tag",                        # 2026-12-12 厅长：S17 标牌 SK/BO（SK=标牌层_黑、BO=标牌层_白、空=都不开）
              "sku_tpl",                        # 2026-12-18 厅长：SKU 模板（''=通用模板 / 'blank'=SKU无字模板）
              "sku_pair",                       # 2026-12-22 厅长：是否双拼（1=按双色模板两两配对出双色 SKU）
              "force_tpl",                      # 2026-12-22 厅长：强制按所选主图1模板套版（坐姿/近景素材也不自动改空模板）
              "category", "priority", "note", "status", "keep_psd")


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def conn():
    os.makedirs(DATA_DIR, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA busy_timeout=5000")
        c.execute("PRAGMA foreign_keys=ON")
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def seed_stores():
    """首次启动时从 data/stores_seed.json 灌档口编码（表空才灌，不覆盖手工修改）。"""
    path = os.path.join(DATA_DIR, "stores_seed.json")
    if not os.path.exists(path):
        return 0
    with conn() as c:
        n = c.execute("SELECT COUNT(*) FROM stores").fetchone()[0]
        if n:
            return 0
        try:
            rows = json.load(open(path, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return 0
        t = now()
        c.executemany("INSERT OR IGNORE INTO stores(name,code,note,created_at,updated_at) VALUES (?,?,'',?,?)",
                      [(str(r.get("name")).strip(), str(r.get("code") or "").strip(), t, t)
                       for r in rows if str(r.get("name") or "").strip()])
        return c.total_changes


def list_stores():
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT name,code,note FROM stores ORDER BY name")]


def upsert_store(name, code, note=""):
    name = str(name or "").strip()
    if not name:
        raise ValueError("档口名不能为空")
    with _LOCK, conn() as c:
        t = now()
        c.execute("""INSERT INTO stores(name,code,note,created_at,updated_at) VALUES (?,?,?,?,?)
                     ON CONFLICT(name) DO UPDATE SET code=excluded.code, note=excluded.note,
                                                     updated_at=excluded.updated_at""",
                  (name, str(code or "").strip(), str(note or "").strip(), t, t))
    return {"name": name, "code": str(code or "").strip()}


def delete_store(name):
    with _LOCK, conn() as c:
        c.execute("DELETE FROM stores WHERE name=?", (str(name).strip(),))
        return c.total_changes


def init():
    os.makedirs(DATA_DIR, exist_ok=True)
    with conn() as c:
        c.executescript(SCHEMA)
        row = c.execute("SELECT version FROM schema_version").fetchone()
        if not row:
            c.execute("INSERT INTO schema_version(version) VALUES (1)")
        cols = [x[1] for x in c.execute("PRAGMA table_info(runs)").fetchall()]
        if "retry" not in cols:
            c.execute("ALTER TABLE runs ADD COLUMN retry INTEGER DEFAULT 0")
        rcols = [x[1] for x in c.execute("PRAGMA table_info(requirements)").fetchall()]
        _rcols = [row[1] for row in c.execute("PRAGMA table_info(runs)").fetchall()]
        if "params" not in _rcols:
            c.execute("ALTER TABLE runs ADD COLUMN params TEXT DEFAULT ''")
        # 2026-11-24：出图中断（服务重启/进程被杀）后 runs 行永远停在 running，
        # 页面就一直显示「进行中·出图中…」。加 pid + 心跳，超时自动判死。
        if "pid" not in _rcols:
            c.execute("ALTER TABLE runs ADD COLUMN pid INTEGER DEFAULT 0")
        if "beat_at" not in _rcols:
            c.execute("ALTER TABLE runs ADD COLUMN beat_at TEXT DEFAULT ''")
        if "flame" not in rcols:
            # 2026-11-22：主图火焰组件改成显式字段（'' = 不加火球）
            c.execute("ALTER TABLE requirements ADD COLUMN flame TEXT DEFAULT ''")
        # 2026-11-23：主图1–5 各自可选模板（空=原图直出）+ 每位文案
        for _col in ("m1_tpl", "m2_tpl", "m3_tpl", "m4_tpl", "m5_tpl"):
            if _col not in rcols:
                c.execute("ALTER TABLE requirements ADD COLUMN %s TEXT DEFAULT ''" % _col)
        if "slot_copy" not in rcols:
            c.execute("ALTER TABLE requirements ADD COLUMN slot_copy TEXT DEFAULT '{}'")
        if "v4tpl" not in rcols:
            c.execute("ALTER TABLE requirements ADD COLUMN v4tpl TEXT DEFAULT ''")
        if "v5tpl" not in rcols:
            c.execute("ALTER TABLE requirements ADD COLUMN v5tpl TEXT DEFAULT ''")
        for _c in ("copy_v3", "copy_v4", "copy_v5"):
            if _c not in rcols:
                # 2026-12-03 厅长：视频图3-5 也要能填自己的标题文案（和视频图2 一样）
                c.execute("ALTER TABLE requirements ADD COLUMN %s TEXT DEFAULT ''" % _c)
        if "v_follow" not in rcols:
            # 2026-12-03 厅长：视频图2-5 与主图2-5 解耦。
            #   'auto'   = 历史单（沿用「主图N 有模板就跟随」，重跑结果不变）
            #   ''       = 明确不跟随（新建需求默认）
            #   '2,4'    = 只跟随这两张
            c.execute("ALTER TABLE requirements ADD COLUMN v_follow TEXT")
            c.execute("UPDATE requirements SET v_follow='auto' WHERE v_follow IS NULL")
        if "all_fleece" not in rcols:
            # 2026-11-26 厅长：新建需求「颜色」后面加「全色加绒」开关。
            # 1 = 所有基色都出加绒 SKU（不用在颜色列逐个写「X加绒」）；0 = 按「X加绒」点名出。
            c.execute("ALTER TABLE requirements ADD COLUMN all_fleece INTEGER DEFAULT 0")
        if "sku_flame" not in rcols:
            # 2026-11-27 厅长：对齐飞书「sku火焰组件」—— 决定 SKU 加绒图开第几套火焰，也是出不出加绒的硬前提。
            #   ''=未填 / 1–5=开第 N 套 / 否=全关（不出加绒）
            c.execute("ALTER TABLE requirements ADD COLUMN sku_flame TEXT DEFAULT ''")
        # 2026-11-24：模板「小字」按需求存 —— 出图时覆盖，留空 = 不覆盖
        #   {"M66": {"专柜品质-立体有型（可编辑）": {"v": "...", "vis": 0, "hide_back": ["黄色胶囊底条"]}}}
        if "small_texts" not in rcols:
            c.execute("ALTER TABLE requirements ADD COLUMN small_texts TEXT DEFAULT '{}'")
        # 2026-11-25 厅长：吊牌里的信息也要能改（款号/品名/颜色/执行标准/面料成份）
        if "tag_texts" not in rcols:
            c.execute("ALTER TABLE requirements ADD COLUMN tag_texts TEXT DEFAULT '{}'")
        # 2026-12-01：制图信息改由企微《制图上架登记表》读取，新增品名与编码
        if "product_name" not in rcols:
            c.execute("ALTER TABLE requirements ADD COLUMN product_name TEXT DEFAULT ''")
        for field in ("category", "s17_tag", "sku_tpl"):
            if field not in rcols:
                c.execute("ALTER TABLE requirements ADD COLUMN %s TEXT DEFAULT ''" % field)
        if "sku_pair" not in rcols:
            # 2026-12-22 厅长：SKU「是否双拼」开关（1=按双色模板两两配对，单色 SKU 照常出）
            c.execute("ALTER TABLE requirements ADD COLUMN sku_pair INTEGER DEFAULT 0")
        if "force_tpl" not in rcols:
            # 2026-12-22 厅长：强制按所选主图1模板（坐姿/近景素材不自动改空白模板 M69/S18）
            c.execute("ALTER TABLE requirements ADD COLUMN force_tpl INTEGER DEFAULT 0")
        if "code" not in rcols:
            c.execute("ALTER TABLE requirements ADD COLUMN code TEXT DEFAULT ''")
        # 老数据：master（主图1模板）搬进 m1_tpl
        c.execute("UPDATE requirements SET m1_tpl=master WHERE (m1_tpl IS NULL OR m1_tpl='') AND master<>''")
        # 2026-11-23：缺陷记录升级为可闭环的修复工单
        dcols = [row[1] for row in c.execute("PRAGMA table_info(defect_tags)").fetchall()]
        for _col, _ddl in (
            ("regions", "TEXT DEFAULT '[]'"),
            ("expect", "TEXT DEFAULT ''"),
            ("status", "TEXT DEFAULT 'open'"),
            ("ticket_no", "TEXT DEFAULT ''"),
            ("fix_action", "TEXT DEFAULT ''"),
            ("fix_label", "TEXT DEFAULT ''"),
            ("fix_reason", "TEXT DEFAULT ''"),
            ("fix_source", "TEXT DEFAULT ''"),
            ("fix_params", "TEXT DEFAULT '{}'"),
            ("run_id", "TEXT DEFAULT ''"),
            ("resolved_at", "TEXT DEFAULT ''"),
            ("resolved_by", "TEXT DEFAULT ''"),
            ("last_error", "TEXT DEFAULT ''"),
            ("updated_at", "TEXT DEFAULT ''"),
        ):
            if _col not in dcols:
                c.execute("ALTER TABLE defect_tags ADD COLUMN %s %s" % (_col, _ddl))
        # 2026-12-12 厅长：上架信息要填「常规价格 / 加绒价格」
        lcols = [row[1] for row in c.execute("PRAGMA table_info(listing_info)").fetchall()]
        for _col in ("price_normal", "price_fleece", "code", "goods_code", "category"):
            if _col not in lcols:
                c.execute("ALTER TABLE listing_info ADD COLUMN %s TEXT DEFAULT ''" % _col)
        if "source" not in lcols:
            c.execute("ALTER TABLE listing_info ADD COLUMN source TEXT DEFAULT 'sync'")
        # 2026-12-21 厅长：账号信息隔离 + 工作量统计
        if "owner_id" not in lcols:
            c.execute("ALTER TABLE listing_info ADD COLUMN owner_id TEXT DEFAULT ''")
        if "owner_id" not in rcols:
            c.execute("ALTER TABLE requirements ADD COLUMN owner_id TEXT DEFAULT ''")
        if "completed_at" not in rcols:
            c.execute("ALTER TABLE requirements ADD COLUMN completed_at TEXT DEFAULT ''")
        _has_suit = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='suit_requirements'").fetchone()
        if _has_suit:
            scols = [row[1] for row in c.execute("PRAGMA table_info(suit_requirements)").fetchall()]
            if "owner_id" not in scols:
                c.execute("ALTER TABLE suit_requirements ADD COLUMN owner_id TEXT DEFAULT ''")
            if "completed_at" not in scols:
                c.execute("ALTER TABLE suit_requirements ADD COLUMN completed_at TEXT DEFAULT ''")
        # 历史缺陷只补缺失字段，不能把已有工单的 updated_at 每次启动改回创建时间
        for _r in c.execute("SELECT id, ts, status, ticket_no, updated_at FROM defect_tags").fetchall():
            _n = str(_r["ticket_no"] or "")
            _st = str(_r["status"] or "")
            _up = str(_r["updated_at"] or "")
            if not _n:
                c.execute("UPDATE defect_tags SET ticket_no=? WHERE id=?",
                          ("R%05d" % int(_r["id"]), int(_r["id"])))
            if not _st:
                c.execute("UPDATE defect_tags SET status='open' WHERE id=?", (int(_r["id"]),))
            if not _up:
                c.execute("UPDATE defect_tags SET updated_at=? WHERE id=?",
                          (str(_r["ts"] or ""), int(_r["id"])))
        # 旧标记没存图片，但备注里写了「主图4」 → 自动补到对应成品，避免老工单全部无法执行
        for _r in c.execute("SELECT id,image,note FROM defect_tags WHERE COALESCE(image,'')=''").fetchall():
            _m = re.search(r"(主图|视频图|长图)\s*([0-9]*)", str(_r["note"] or ""))
            if _m:
                _img = _m.group(1) + (_m.group(2) or "") + ".jpg"
                c.execute("UPDATE defect_tags SET image=? WHERE id=?", (_img, int(_r["id"])))
    try:
        seed_stores()
    except Exception as exc:  # noqa: BLE001
        print("[db] 档口种子导入失败：%s" % exc)


def row_dict(r):
    if r is None:
        return None
    d = dict(r)
    try:
        d["colors"] = json.loads(d.get("colors") or "[]")
    except Exception:  # noqa: BLE001
        d["colors"] = []
    return d


def list_requirements(include_deleted=False):
    with conn() as c:
        q = "SELECT * FROM requirements"
        if not include_deleted:
            q += " WHERE deleted_at IS NULL"
        q += " ORDER BY CAST(need AS INTEGER) DESC, need DESC"
        return [row_dict(r) for r in c.execute(q).fetchall()]


def get_requirement(need):
    with conn() as c:
        r = c.execute("SELECT * FROM requirements WHERE need=? AND deleted_at IS NULL",
                      (str(need),)).fetchone()
        return row_dict(r)


def next_need():
    with conn() as c:
        rows = c.execute("SELECT need FROM requirements").fetchall()
    nums = []
    for r in rows:
        try:
            nums.append(int(str(r["need"]).strip()))
        except Exception:  # noqa: BLE001
            continue
    return str((max(nums) if nums else 0) + 1)


def create_requirement(data, actor=""):
    category = validate_category(data.get("category"))
    with _LOCK, conn() as c:
        need = str(data.get("need") or "").strip() or next_need()
        if (c.execute("SELECT 1 FROM requirements WHERE need=?", (need,)).fetchone()
                or c.execute("SELECT 1 FROM listing_info WHERE need=? AND source='manual'", (need,)).fetchone()):
            raise ValueError("需求编号 %s 已存在" % need)
        rid = str(uuid.uuid4())
        created = now()
        c.execute("""INSERT INTO requirements
            (id,need,style,store,colors,master,v2tpl,v3tpl,v_follow,flame,size,src,copy_title,copy_sub,
             copy_v2,copy_v3,copy_v4,copy_v5,
             fabric_tag,fabric_body,priority,note,status,keep_psd,source,record_id,legacy_status,
             m1_tpl,m2_tpl,m3_tpl,m4_tpl,m5_tpl,slot_copy,v4tpl,v5tpl,small_texts,tag_texts,
             all_fleece,sku_flame,created_at,updated_at,created_by,product_name,code,s17_tag,sku_tpl,sku_pair,category,owner_id,force_tpl)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (rid, need, data.get("style", ""), data.get("store", ""),
             json.dumps(data.get("colors") or [], ensure_ascii=False),
             data.get("master", ""), data.get("v2tpl", ""), data.get("v3tpl", ""),
             (None if data.get("v_follow") is None else str(data.get("v_follow"))),
             str(data.get("flame") or ""),
             data.get("size", "1200×1200"), data.get("src", ""),
             data.get("copy_title", ""), data.get("copy_sub", ""), data.get("copy_v2", ""),
             data.get("copy_v3", ""), data.get("copy_v4", ""), data.get("copy_v5", ""),
             data.get("fabric_tag", ""), data.get("fabric_body", ""),
             int(data.get("priority") or 0), data.get("note", ""),
             data.get("status", "new"), 1 if data.get("keep_psd", True) else 0,
             data.get("source", "local"), data.get("record_id", ""),
             data.get("legacy_status", ""),
             str(data.get("m1_tpl") or data.get("master") or ""),
             str(data.get("m2_tpl") or ""), str(data.get("m3_tpl") or ""),
             str(data.get("m4_tpl") or ""), str(data.get("m5_tpl") or ""),
             (data.get("slot_copy") if isinstance(data.get("slot_copy"), str)
              else json.dumps(data.get("slot_copy") or {}, ensure_ascii=False)),
             str(data.get("v4tpl") or ""), str(data.get("v5tpl") or ""),
             (data.get("small_texts") if isinstance(data.get("small_texts"), str)
              else json.dumps(data.get("small_texts") or {}, ensure_ascii=False)),
             (data.get("tag_texts") if isinstance(data.get("tag_texts"), str)
              else json.dumps(data.get("tag_texts") or {}, ensure_ascii=False)),
             1 if data.get("all_fleece") else 0,
             str(data.get("sku_flame") or ""),
             created, created, actor,
             str(data.get("product_name") or ""), str(data.get("code") or ""),
             str(data.get("s17_tag") or ""), str(data.get("sku_tpl") or ""),
             1 if data.get("sku_pair") else 0, category,
             str(data.get("owner_id") or ""),
             1 if data.get("force_tpl") else 0))
    audit(actor, "requirement.create", "requirement", need,
          "新建需求 %s（款号 %s）" % (need, data.get("style", "")),
          None, data)
    return get_requirement(need)


def _norm(v):
    if isinstance(v, (list, tuple)):
        return json.dumps(list(v), ensure_ascii=False)
    return v


def update_requirement(need, patch, actor=""):
    cur = get_requirement(need)
    if not cur:
        raise KeyError(need)
    # 2026-11-24：改「主图1模板」时同步 m1_tpl，否则 _row_file_for 里的
    # `m1_tpl or master` 会拿旧 m1_tpl 盖住新值（编辑模板看起来没生效）。
    patch = dict(patch or {})
    if "master" in patch and "m1_tpl" not in patch:
        patch["m1_tpl"] = patch.get("master") or ""
    before, after, sets, vals = {}, {}, [], []
    for k, v in (patch or {}).items():
        if k not in REQ_FIELDS or k == "need":
            continue
        if k == "category":
            v = validate_category(v)
        v = _norm(v)
        if k in ("keep_psd", "sku_pair", "force_tpl"):
            v = 1 if v else 0
        old = cur.get(k)
        if _norm(old) == v:
            continue
        before[k] = old
        after[k] = v
        sets.append("%s=?" % k)
        vals.append(v)
    if not sets:
        return cur, {}
    # 2026-12-21：进入「待验收/已完成」记出图完成时间（只写第一次；工作量统计按此日期）
    if str(patch.get("status") or "").strip() in ("review", "done") \
            and not str(cur.get("completed_at") or "").strip():
        sets.append("completed_at=?")
        vals.append(now())
    sets.append("updated_at=?")
    vals.append(now())
    vals.append(need)
    with _LOCK, conn() as c:
        c.execute("UPDATE requirements SET %s WHERE need=?" % ",".join(sets), vals)
    if before:
        audit(actor, "requirement.update", "requirement", need,
              "修改需求 %s：%s" % (need, "、".join(before.keys())), before, after)
    return get_requirement(need), {"before": before, "after": after}


# ────────────── 套装需求（E274）：一行 = 一套（上衣 + 裤子）──────────────
# 单独选：档口/款号/品名/颜色/全色加绒/素材路径/吊牌成分/整体成分（top_* / bot_* 各一份）
# 共同生效：尺寸/主图1-5模板/视频图2-5模板/火焰/备注（单份字段）
SUIT_SCHEMA = """
CREATE TABLE IF NOT EXISTS suit_requirements (
  id            TEXT PRIMARY KEY,
  need          TEXT NOT NULL UNIQUE,
  top_store     TEXT DEFAULT '', top_style    TEXT DEFAULT '',
  top_product_name TEXT DEFAULT '', top_colors TEXT DEFAULT '[]',
  top_all_fleece INTEGER DEFAULT 0, top_src   TEXT DEFAULT '',
  top_fabric_tag TEXT DEFAULT '', top_fabric_body TEXT DEFAULT '',
  bot_store     TEXT DEFAULT '', bot_style    TEXT DEFAULT '',
  bot_product_name TEXT DEFAULT '', bot_colors TEXT DEFAULT '[]',
  bot_all_fleece INTEGER DEFAULT 0, bot_src   TEXT DEFAULT '',
  bot_fabric_tag TEXT DEFAULT '', bot_fabric_body TEXT DEFAULT '',
  size TEXT DEFAULT '', m1_tpl TEXT DEFAULT '', m2_tpl TEXT DEFAULT '',
  m3_tpl TEXT DEFAULT '', m4_tpl TEXT DEFAULT '', m5_tpl TEXT DEFAULT '',
  v2tpl TEXT DEFAULT '', v3tpl TEXT DEFAULT '', v4tpl TEXT DEFAULT '', v5tpl TEXT DEFAULT '',
  flame TEXT DEFAULT '', sku_flame TEXT DEFAULT '', note TEXT DEFAULT '',
  status TEXT DEFAULT 'new',
  created_at TEXT, updated_at TEXT, created_by TEXT DEFAULT '', owner_id TEXT DEFAULT '',
  completed_at TEXT DEFAULT '', deleted_at TEXT
)
"""


def ensure_suit_table():
    with _LOCK, conn() as c:
        c.execute(SUIT_SCHEMA)
        scols = [row[1] for row in c.execute("PRAGMA table_info(suit_requirements)").fetchall()]
        if "owner_id" not in scols:
            c.execute("ALTER TABLE suit_requirements ADD COLUMN owner_id TEXT DEFAULT ''")
        if "completed_at" not in scols:
            c.execute("ALTER TABLE suit_requirements ADD COLUMN completed_at TEXT DEFAULT ''")


SUIT_FIELDS = [
    "top_store", "top_style", "top_product_name", "top_colors", "top_all_fleece",
    "top_src", "top_fabric_tag", "top_fabric_body",
    "bot_store", "bot_style", "bot_product_name", "bot_colors", "bot_all_fleece",
    "bot_src", "bot_fabric_tag", "bot_fabric_body",
    "size", "m1_tpl", "m2_tpl", "m3_tpl", "m4_tpl", "m5_tpl",
    "v2tpl", "v3tpl", "v4tpl", "v5tpl",
    "flame", "sku_flame", "note",
]


def next_suit_need():
    """套装编号：套装S + 4 位序号（与需求的纯数字号区分开）。"""
    ensure_suit_table()
    with _LOCK, conn() as c:
        rows = c.execute("SELECT need FROM suit_requirements WHERE need LIKE '套装S%'").fetchall()
    mx = 0
    for r in rows:
        try:
            mx = max(mx, int(str(r["need"])[3:]))
        except Exception:  # noqa: BLE001
            continue
    return "套装S%04d" % (mx + 1)


def create_suit(data, actor=""):
    ensure_suit_table()
    need = str(data.get("need") or "").strip() or next_suit_need()
    row = {"id": str(uuid.uuid4()), "need": need, "created_at": now(),
           "updated_at": now(), "created_by": actor,
           "owner_id": str(data.get("owner_id") or ""), "completed_at": ""}
    for k in SUIT_FIELDS:
        v = data.get(k)
        if k.endswith("_colors"):
            v = json.dumps(v if isinstance(v, list) else [], ensure_ascii=False)
        elif k.endswith("_all_fleece"):
            v = 1 if v in (1, "1", True, "true", "是") else 0
        row[k] = "" if v is None else v
    cols = ",".join(row.keys())
    ph = ",".join("?" * len(row))
    with _LOCK, conn() as c:
        c.execute("INSERT INTO suit_requirements (%s) VALUES (%s)" % (cols, ph),
                  tuple(row.values()))
    audit(actor, "suit.create", "suit", need, "新建套装需求 %s" % need)
    return get_suit(need)


def get_suit(need):
    ensure_suit_table()
    with _LOCK, conn() as c:
        r = c.execute("SELECT * FROM suit_requirements WHERE need=? AND deleted_at IS NULL",
                      (str(need),)).fetchone()
    return dict(r) if r else None


def list_suits(q="", limit=500):
    ensure_suit_table()
    sql = ("SELECT * FROM suit_requirements WHERE deleted_at IS NULL")
    args = []
    if q:
        sql += (" AND (need LIKE ? OR top_style LIKE ? OR bot_style LIKE ?"
                " OR top_store LIKE ? OR bot_store LIKE ?)")
        k = "%" + q + "%"
        args = [k] * 5
    sql += " ORDER BY created_at DESC LIMIT ?"
    args.append(int(limit))
    with _LOCK, conn() as c:
        return [dict(x) for x in c.execute(sql, args)]


def update_suit(need, patch, actor=""):
    ensure_suit_table()
    sets, args = [], []
    for k, v in (patch or {}).items():
        if k not in SUIT_FIELDS:
            continue
        if k.endswith("_colors"):
            v = json.dumps(v if isinstance(v, list) else [], ensure_ascii=False)
        elif k.endswith("_all_fleece"):
            v = 1 if v in (1, "1", True, "true", "是") else 0
        sets.append("%s=?" % k)
        args.append("" if v is None else v)
    if not sets:
        return get_suit(need)
    sets.append("updated_at=?")
    args.append(now())
    args.append(str(need))
    with _LOCK, conn() as c:
        c.execute("UPDATE suit_requirements SET %s WHERE need=?" % ",".join(sets), args)
    audit(actor, "suit.update", "suit", need, "修改套装需求 %s" % need)
    return get_suit(need)


def set_suit_status(need, status, actor=""):
    """套装需求状态：new/queued/running/done/failed。"""
    ensure_suit_table()
    with _LOCK, conn() as c:
        if str(status) in ("done", "review"):
            c.execute("UPDATE suit_requirements SET status=?, updated_at=?,"
                      " completed_at=CASE WHEN COALESCE(completed_at,'')='' THEN ? ELSE completed_at END"
                      " WHERE need=?", (status, now(), now(), str(need)))
        else:
            c.execute("UPDATE suit_requirements SET status=?, updated_at=? WHERE need=?",
                      (status, now(), str(need)))
    if actor:
        audit(actor, "suit.status", "suit", need, "套装 %s → %s" % (need, status))


def void_suit(need, actor="", reason=""):
    ensure_suit_table()
    with _LOCK, conn() as c:
        c.execute("UPDATE suit_requirements SET deleted_at=?, status='void', updated_at=?"
                  " WHERE need=?", (now(), now(), str(need)))
    audit(actor, "suit.void", "suit", need, "删除套装需求 %s %s" % (need, reason))


def void_requirement(need, actor="", reason=""):
    with _LOCK, conn() as c:
        c.execute("UPDATE requirements SET deleted_at=?, status='void', updated_at=? WHERE need=?",
                  (now(), now(), str(need)))
    audit(actor, "requirement.void", "requirement", need, "作废需求 %s %s" % (need, reason), None, None)


LISTING_STATUS = ("待上架", "已上架", "暂缓")


def _listing_dict(r):
    if r is None:
        return None
    d = dict(r)
    if "requirement_product_name" in d:
        product_name = d.pop("requirement_product_name")
        category = d.pop("requirement_category")
        if not d["category"]:
            d["category"] = requirement_category({"category": category, "product_name": product_name})
    try:
        d["colors"] = json.loads(d.get("colors") or "[]")
    except Exception:  # noqa: BLE001
        d["colors"] = []
    return d


def list_listing():
    """上架信息列表：最近同步的排前面。"""
    with conn() as c:
        return [_listing_dict(r) for r in c.execute(
            """SELECT l.*, r.category AS requirement_category, r.product_name AS requirement_product_name
               FROM listing_info l LEFT JOIN requirements r ON l.need=r.need AND r.deleted_at IS NULL
               ORDER BY l.synced_at DESC, l.need DESC""").fetchall()]


def get_listing(lid):
    with conn() as c:
        r = c.execute("SELECT * FROM listing_info WHERE id=?", (str(lid),)).fetchone()
        return _listing_dict(r)


def get_listing_by_need(need):
    with conn() as c:
        r = c.execute("SELECT * FROM listing_info WHERE need=?", (str(need),)).fetchone()
        return _listing_dict(r)


def upsert_listing(need, data, actor=""):
    """把需求同步到上架信息（按 need 唯一）。

    已有记录按需求更新类目和素材信息，保留在上架页面填写的编码、价格和状态。
    返回 (行, 是否新建)。
    """
    need = str(need or "").strip()
    if not need:
        raise ValueError("需求编号不能为空")
    t = now()
    colors = json.dumps(data.get("colors") or [], ensure_ascii=False)
    category = validate_category(data.get("category"))
    with _LOCK, conn() as c:
        row = c.execute("SELECT id, code, source FROM listing_info WHERE need=?", (need,)).fetchone()
        if row:
            if row["source"] == "manual":
                raise ValueError("编号已用于独立上架记录")
            code = str(row["code"] or "") or str(data.get("code") or "").strip()
            c.execute("""UPDATE listing_info SET created_by=?,owner_id=CASE WHEN COALESCE(owner_id,'')='' THEN ? ELSE owner_id END,
                         store=?,style=?,category=?,code=?,colors=?,out_dir=?,
                         synced_at=?,synced_by=?,updated_at=? WHERE need=?""",
                      (str(data.get("created_by") or ""), str(data.get("owner_id") or ""),
                       str(data.get("store") or ""),
                       str(data.get("style") or ""), category, code, colors, str(data.get("out_dir") or ""),
                       t, str(actor or ""), t, need))
            created = False
        else:
            c.execute("""INSERT INTO listing_info
                (id,need,created_by,owner_id,store,style,category,code,colors,out_dir,status,note,
                 synced_at,synced_by,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (str(uuid.uuid4()), need, str(data.get("created_by") or ""),
                       str(data.get("owner_id") or ""),
                       str(data.get("store") or ""), str(data.get("style") or ""), category,
                       str(data.get("code") or ""), colors,
                       str(data.get("out_dir") or ""), "待上架", "", t, str(actor or ""), t))
            created = True
    audit(actor, "listing.sync", "listing", need,
          "%s上架信息 %s（款号 %s）" % ("同步" if created else "更新", need,
                                       data.get("style") or ""),
          None, {"need": need, "store": data.get("store"), "style": data.get("style"),
                 "category": category, "colors": data.get("colors"), "out_dir": data.get("out_dir")})
    return get_listing_by_need(need), created


def create_listing(data, actor=""):
    """Register an independent listing without creating a drawing requirement."""
    store, style = (str(data.get(key) or "").strip() for key in ("store", "style"))
    if not store or not style or re.search(r'[\\/:*?"<>|\r\n]', store + style):
        raise ValueError("请填写有效的档口和款号")
    category = validate_category(data.get("category"), required=True)
    raw_colors = data.get("colors")
    if not isinstance(raw_colors, list):
        raise ValueError("请填写至少一种颜色")
    colors = list(dict.fromkeys(c.strip() for c in raw_colors if isinstance(c, str) and c.strip()))
    if not colors or any(re.search(r'[\\/:*?"<>|\r\n]', c) for c in colors):
        raise ValueError("请填写有效的颜色")
    out = str(data.get("out_dir") or "").strip().replace("\\", "/").rstrip("/")
    if not re.match(r"^(?:[A-Za-z]:/|//).+", out):
        raise ValueError("请填写成品目录的完整路径")
    code = str(data.get("code") or "通用").strip()
    if code not in ("通用", "班尼路"):
        raise ValueError("编码只能是通用或班尼路")
    goods = str(data.get("goods_code") or "").strip()
    prices = [_listing_price(data.get(key)) for key in ("price_normal", "price_fleece")]
    lid, ts = str(uuid.uuid4()), now()
    with _LOCK, conn() as c:
        c.execute("BEGIN IMMEDIATE")
        # Keep independent listing numbers outside the drawing requirements' sequence.
        serial = time.time_ns() // 1_000_000
        latest = c.execute("SELECT MAX(CAST(need AS INTEGER)) FROM listing_info WHERE source='manual'").fetchone()[0]
        need = str(max(serial, (latest or 0) + 1))
        existing = c.execute(
            "SELECT need FROM listing_info WHERE store=? AND style=? AND out_dir=? COLLATE NOCASE",
            (store, style, out),
        ).fetchone()
        if existing:
            raise ValueError("这款商品的成品目录已有上架需求 %s，请打开该记录" % existing["need"])
        c.execute("""INSERT INTO listing_info
            (id,need,created_by,owner_id,store,style,category,source,code,goods_code,colors,out_dir,
             price_normal,price_fleece,synced_at,updated_at)
            VALUES (?,?,?,?,?,?,?,'manual',?,?,?,?,?,?,?,?)""",
                  (lid, need, actor, str(data.get("owner_id") or ""), store, style, category, code, goods,
                   json.dumps(colors, ensure_ascii=False), out, *prices, ts, ts))
    row = get_listing(lid)
    audit(actor, "listing.create", "listing", need, "新建上架需求 %s" % need, None, row)
    return row


def _listing_price(value):
    from decimal import Decimal, InvalidOperation

    price = str(value if value is not None else "").strip()
    if not price:
        return ""
    try:
        amount = Decimal(price)
        if amount.is_finite() and 0 < amount <= 999999 and amount == amount.quantize(Decimal("0.01")):
            return format(amount.normalize(), "f")
    except InvalidOperation:
        pass
    raise ValueError("售价需大于 0，最多保留两位小数")


def update_listing(lid, patch, actor=""):
    """改上架信息（状态 / 备注 / 手工修正档口款号颜色等）。"""
    cur = get_listing(lid)
    if not cur:
        raise KeyError(lid)
    allowed = ("status", "note", "store", "style", "colors", "out_dir", "created_by",
               "price_normal", "price_fleece", "code", "goods_code")
    before, after, sets, vals = {}, {}, [], []
    for k, v in (patch or {}).items():
        if k not in allowed:
            continue
        if k == "colors":
            if isinstance(v, str):
                v = [x.strip() for x in re.split(r"[/,，、;；\s]+", v) if x.strip()]
            v = json.dumps(list(v or []), ensure_ascii=False)
        else:
            v = str(v if v is not None else "")
        if k == "status" and v not in LISTING_STATUS:
            raise ValueError("状态只能是：%s" % " / ".join(LISTING_STATUS))
        if k == "code" and v not in ("", "通用", "班尼路"):
            raise ValueError("编码只能是：通用 / 班尼路")
        if k in ("price_normal", "price_fleece"):
            v = _listing_price(v)
        old = cur.get(k)
        if k == "colors":
            old = json.dumps(old or [], ensure_ascii=False)
        if old == v:
            continue
        before[k] = old
        after[k] = v
        sets.append("%s=?" % k)
        vals.append(v)
    if not sets:
        return cur, {}
    sets.append("updated_at=?")
    vals.append(now())
    vals.append(str(lid))
    with _LOCK, conn() as c:
        c.execute("UPDATE listing_info SET %s WHERE id=?" % ",".join(sets), vals)
    audit(actor, "listing.update", "listing", cur.get("need") or str(lid),
          "修改上架信息 %s：%s" % (cur.get("need"), "、".join(before.keys())), before, after)
    return get_listing(lid), {"before": before, "after": after}


def delete_listing(lid, actor=""):
    """从上架信息里删掉一条（只删这张表，不动需求 / 成品）。"""
    row = get_listing(lid)
    if not row:
        return 0
    with _LOCK, conn() as c:
        c.execute("DELETE FROM listing_info WHERE id=?", (str(lid),))
        n = c.total_changes
    audit(actor, "listing.delete", "listing", row.get("need") or str(lid),
          "删除上架信息 %s" % (row.get("need"),), row, None)
    return n


def audit(actor, action, target_type, target_id, summary="", before=None, after=None,
          source="web", host=""):
    """写审计。**失败不许影响业务**。

    2026-11-27：批量导入时 SQLite 偶发 `attempt to write a readonly database`
    （WAL 文件被外部连接换过，几秒后自愈）。原来 audit() 直接抛，导致
    create_requirement 已经提交成功、接口却报 error —— 用户看到「几条出错」，
    实际数据全进了。这里吞掉并打日志，重试一次。
    """
    args = (now(), actor or "", action, target_type, str(target_id), summary,
            json.dumps(before, ensure_ascii=False) if before is not None else None,
            json.dumps(after, ensure_ascii=False) if after is not None else None,
            source, host)
    for attempt in (1, 2):
        try:
            with _LOCK, conn() as c:
                c.execute("""INSERT INTO audit_log
                    (ts,actor,action,target_type,target_id,summary,before_json,after_json,source,host)
                    VALUES (?,?,?,?,?,?,?,?,?,?)""", args)
            return
        except Exception as exc:  # noqa: BLE001
            if attempt == 2:
                print("[audit] 写审计失败（已忽略，不影响业务）：%s" % exc)
            else:
                time.sleep(0.2)


def list_audit(limit=200, actor="", action="", target="", since=""):
    q = "SELECT * FROM audit_log WHERE 1=1"
    args = []
    if actor:
        q += " AND actor=?"
        args.append(actor)
    if action:
        q += " AND action=?"
        args.append(action)
    if target:
        q += " AND target_id=?"
        args.append(str(target))
    if since:
        q += " AND ts>=?"
        args.append(since)
    q += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    with conn() as c:
        return [dict(r) for r in c.execute(q, args).fetchall()]


# ------------------------------------------------------------------ 队列
def enqueue_run(need, kind="full", only="", priority=0, keep_psd=True, retry=0, params=""):
    """入队；同一需求已有排队/在跑的同类任务时直接复用，不重复开跑。"""
    # 先清掉心跳断了的孤儿 running 行，否则「复用」会把任务挂到死记录上
    try:
        reap_stale_runs(120)
    except Exception:  # noqa: BLE001
        pass
    with _LOCK, conn() as c:
        # 2026-11-24（需求206）：去重原来只比 need+kind，不看 only ——
        # 「主图4」在跑时，再点「主图2/3+视频图2/3」的重出会被当成重复任务直接吞掉。
        r = None
        # 每次底图位移都是相对偏移，按入队顺序执行。
        if kind != "base_shift":
            r = c.execute("""SELECT * FROM runs WHERE need=? AND kind=? AND only=? AND status IN ('queued','running')
                             ORDER BY enqueued_at DESC LIMIT 1""",
                          (str(need), kind, only)).fetchone()
        if r:
            # 2026-12-03 厅长：复用排队任务时**新参数不能丢**。
            # 旧逻辑直接返回旧行 → 用户改位移连点三次 30px，三个 fix_ops 文件全被吞，
            # 成品仍是上一次 20px 的版本（需求 1000005 实测）。
            # 排队中 → 用新 params 覆盖（最后一次为准）；已在跑 → 原样返回，调用方负责提示。
            if (str(r["status"]) == "queued"
                    and (params or "") != (r["params"] or "")):
                c.execute("UPDATE runs SET params=?, priority=MAX(priority, ?) WHERE id=?",
                          (params or "", int(priority), r["id"]))
                r = c.execute("SELECT * FROM runs WHERE id=?", (r["id"],)).fetchone()
            return dict(r), False
        rid = str(uuid.uuid4())
        c.execute("""INSERT INTO runs (id,need,kind,only,status,priority,keep_psd,retry,enqueued_at,params)
                     VALUES (?,?,?,?, 'queued', ?, ?, ?, ?, ?)""",
                  (rid, str(need), kind, only, int(priority),
                   1 if keep_psd else 0, int(retry), now(), params or ""))
        # 单张出图不对应需求行，别去改需求状态
        if kind not in ("single", "base_shift"):
            c.execute("UPDATE requirements SET status='queued', updated_at=? WHERE need=?",
                      (now(), str(need)))
        row = c.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
    # 2026-11-22 用户：操作记录里别出现 step / full 这种内部词
    _what = ("开始重出「%s」" % only) if (only and kind != "full") else "开始整套出图"
    audit("system", "run.enqueue", "requirement", need, _what, None,
          {"run": rid, "priority": priority})
    return dict(row), True


def cancel_queued_run(need):
    """撤销排队中的任务（2026-11-22 用户要求）。

    只撤 status='queued' 的：正在跑的**不允许**（会跑到一半，产出残缺）。
    返回被撤的 run 行；没有排队任务返回 None；已经在跑返回 "running"。
    """
    with _LOCK, conn() as c:
        c.execute("BEGIN IMMEDIATE")
        run = c.execute("SELECT * FROM runs WHERE need=? AND status='running' LIMIT 1",
                        (str(need),)).fetchone()
        if run:
            return "running"
        r = c.execute("""SELECT * FROM runs WHERE need=? AND status='queued'
                         ORDER BY enqueued_at DESC LIMIT 1""", (str(need),)).fetchone()
        if not r:
            return None
        c.execute("UPDATE runs SET status='cancelled', finished_at=?, error='用户撤销排队' WHERE id=?",
                  (now(), r["id"]))
        # 需求退回「未开始」（有成品就退回待验收，别把已出的图说成没跑过）
        out = (dict(r).get("out") or "")
        c.execute("UPDATE requirements SET status=CASE WHEN status IN ('queued','running') "
                  "THEN 'new' ELSE status END, updated_at=? WHERE need=?", (now(), str(need)))
    return dict(r)


def cancel_all_queued():
    """一键撤销**所有排队中**的任务（2026-11-30 厅长）。

    正在跑的（status='running'）一律不动 —— 撤了会产出残缺。
    只撤 queued，返回被撤的行（含 need / run id）。
    """
    with _LOCK, conn() as c:
        c.execute("BEGIN IMMEDIATE")
        rows = c.execute("SELECT id,need,kind,only FROM runs WHERE status='queued'").fetchall()
        if not rows:
            return []
        c.execute("UPDATE runs SET status='cancelled', finished_at=?, error='一键撤销排队' "
                  "WHERE status='queued'", (now(),))
        for r in rows:
            n = str(r["need"])
            # 该需求还有别的任务在跑 → 需求状态别退（不然列表会显示「未开跑」但实际在出图）
            if c.execute("SELECT 1 FROM runs WHERE need=? AND status='running' LIMIT 1",
                         (n,)).fetchone():
                continue
            c.execute("UPDATE requirements SET status='new', updated_at=? "
                      "WHERE need=? AND status='queued'", (now(), n))
    return [dict(r) for r in rows]


def claim_next_run():
    with _LOCK, conn() as c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("""SELECT * FROM runs WHERE status='queued'
                         ORDER BY priority DESC, enqueued_at ASC, rowid ASC LIMIT 1""").fetchone()
        if not r:
            return None
        c.execute("UPDATE runs SET status='running', started_at=? WHERE id=?", (now(), r["id"]))
        if r["kind"] != "base_shift":
            c.execute("UPDATE requirements SET status='running', updated_at=? WHERE need=?",
                      (now(), r["need"]))
        return dict(r)


def finish_run(rid, status, log="", error=""):
    with conn() as c:
        r = c.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
        if not r:
            return
        c.execute("UPDATE runs SET status=?, finished_at=?, log=?, error=?, pid=0 WHERE id=?",
                  (status, now(), (log or "")[-20000:], (error or "")[:2000], rid))
        if r["kind"] == "base_shift":
            return
        if status == "ok":
            _t = now()
            c.execute("UPDATE requirements SET status='review', updated_at=?,"
                      " completed_at=CASE WHEN COALESCE(completed_at,'')='' THEN ? ELSE completed_at END"
                      " WHERE need=?", (_t, _t, r["need"]))
        elif status == "failed":
            c.execute("UPDATE requirements SET status='failed', updated_at=? WHERE need=?",
                      (now(), r["need"]))


def beat_run(rid, pid=0):
    """心跳：worker 每 10 秒盖一次。进程被杀 → 心跳停 → 被判死。"""
    with conn() as c:
        c.execute("UPDATE runs SET beat_at=?, pid=? WHERE id=? AND status='running'",
                  (now(), int(pid or 0), rid))


def _reap(rows, c, max_idle, reason):
    """把给定 running 行标成 interrupted（调用方负责事务）。"""
    dead = []
    for r in rows:
        last = str(r["beat_at"] or r["started_at"] or "")
        if not last:
            continue
        if _elapsed(last) <= max_idle:
            continue
        c.execute("""UPDATE runs SET status='interrupted', finished_at=?, pid=0, error=?
                     WHERE id=? AND status='running'""",
                  (now(), reason, r["id"]))
        c.execute("""UPDATE requirements SET status='failed', updated_at=?
                     WHERE need=? AND status IN ('queued','running')""", (now(), r["need"]))
        dead.append(dict(r))
    return dead


def reap_stale_runs(max_idle=120):
    """心跳超过 max_idle 秒没更新的 running 行 → interrupted。

    2026-11-24：需求 207 跑到 视频图4 后服务被重启，runs 行一直挂 running，
    页面三条工序永远「进行中」。worker 死了没人回写，只能靠心跳判死。
    """
    with _LOCK, conn() as c:
        c.execute("BEGIN IMMEDIATE")
        rows = c.execute("SELECT id, need, started_at, beat_at FROM runs "
                         "WHERE status='running'").fetchall()
        return _reap(rows, c, max_idle,
                     "出图中断：心跳超过 %d 秒未更新（服务重启或进程被杀）" % max_idle)


def interrupt_all_running(reason="服务重启中断"):
    """服务启动时调用：上一进程留下的 running/queued 全部判死（还没人跑它们）。"""
    with _LOCK, conn() as c:
        c.execute("BEGIN IMMEDIATE")
        # kind / keep_psd 供「中断续跑」判断：只补整套（full），单张重出不自动补
        rows = c.execute("SELECT id, need, kind, keep_psd, started_at, beat_at FROM runs "
                         "WHERE status='running'").fetchall()
        dead = _reap(rows, c, -1, reason)
        for r in dead:
            c.execute("UPDATE runs SET error=? WHERE id=?", (reason, r["id"]))
        return dead


def run_state(need):
    with conn() as c:
        r = c.execute("""SELECT * FROM runs WHERE need=? AND status IN ('queued','running')
                         ORDER BY CASE status WHEN 'running' THEN 0 ELSE 1 END,
                                  priority DESC, enqueued_at ASC LIMIT 1""", (str(need),)).fetchone()
        if not r:
            return {"running": False}
        d = dict(r)
        pos = 0
        if d["status"] == "queued":
            pos = c.execute("""SELECT COUNT(*) FROM runs WHERE status='queued'
                               AND (priority > ? OR (priority = ? AND enqueued_at < ?))""",
                            (d["priority"], d["priority"], d["enqueued_at"])).fetchone()[0] + 1
        return {"running": True, "status": d["status"], "runId": d["id"],
                "kind": d["kind"], "only": d["only"], "position": pos,
                "elapsed": _elapsed(d.get("started_at"))}


def _secs_between(a, b):
    """两个 'YYYY-MM-DD HH:MM:SS' 之间秒数；解析不了返回 0。"""
    if not a or not b:
        return 0
    try:
        from datetime import datetime as _dt
        fmt = "%Y-%m-%d %H:%M:%S"
        return round((_dt.strptime(b, fmt) - _dt.strptime(a, fmt)).total_seconds(), 1)
    except Exception:  # noqa: BLE001
        return 0


def run_durations():
    """每个需求「最近一次出图」的实际耗时（秒）。

    2026-11-22：需求清单要「出图耗时」列。用 runs 表的 started_at→finished_at，
    比按成品文件 mtime 猜（老目录跨度几个月）靠谱得多。正在跑的按当前已用时间算。
    """
    with conn() as c:
        # 只认「跑成功」的和「正在跑」的：失败/中断那次的耗时没参考价值
        # （224 就有一条失败 run 只跑了 18 秒，显示成 0′18″ 会误导）
        rows = c.execute("""SELECT need, status, started_at, finished_at FROM runs
                            WHERE started_at IS NOT NULL AND status IN ('done','running')
                            ORDER BY started_at ASC""").fetchall()
    out = {}
    for r in rows:
        secs = _elapsed(r["started_at"]) if r["status"] == "running" \
            else _secs_between(r["started_at"], r["finished_at"])
        if secs and secs > 0:
            out[str(r["need"])] = int(round(secs))    # 升序遍历 → 最后一次覆盖前面的
    return out


def _elapsed(started_at):
    if not started_at:
        return 0
    try:
        from datetime import datetime as _dt
        return round((_dt.now() - _dt.strptime(started_at, "%Y-%m-%d %H:%M:%S")).total_seconds(), 1)
    except Exception:  # noqa: BLE001
        return 0


def queue_snapshot(limit=50):
    with conn() as c:
        rows = c.execute("""SELECT * FROM runs WHERE status IN ('queued','running')
                            ORDER BY CASE status WHEN 'running' THEN 0 ELSE 1 END,
                                     priority DESC, enqueued_at ASC LIMIT ?""", (limit,)).fetchall()
    out = []
    for i, r in enumerate(rows, 1):
        d = dict(r)
        d["position"] = i
        d["elapsed"] = _elapsed(d.get("started_at"))
        out.append(d)
    return out


def get_run(rid):
    with conn() as c:
        r = c.execute("SELECT * FROM runs WHERE id=?", (str(rid),)).fetchone()
        return dict(r) if r else None


def recent_runs(need="", limit=50):
    q = "SELECT * FROM runs WHERE 1=1"
    args = []
    if need:
        q += " AND need=?"
        args.append(str(need))
    q += " ORDER BY enqueued_at DESC LIMIT ?"
    args.append(int(limit))
    with conn() as c:
        return [dict(r) for r in c.execute(q, args).fetchall()]


# ------------------------------------------------------------------ 缺陷 / 规则 / LLM
def _defect_dict(r):
    if not r:
        return None
    d = dict(r)
    for k, default in (("types", []), ("regions", []), ("fix_params", {})):
        try:
            d[k] = json.loads(d.get(k) or ("[]" if default == [] else "{}"))
        except Exception:  # noqa: BLE001
            d[k] = default
    d["status"] = str(d.get("status") or "open")
    d["ticket_no"] = str(d.get("ticket_no") or ("R%05d" % int(d.get("id") or 0)))
    d["updated_at"] = d.get("updated_at") or d.get("ts") or ""
    return d


def add_defect(need, types, image="", note="", actor="", regions=None, expect="", source="web"):
    """创建修复工单。regions 为多问题列表；老调用只传 types 也能兼容。"""
    regions = regions or []
    clean_regions = []
    type_set = [str(x).strip() for x in (types or []) if str(x).strip()]
    for item in regions:
        if not isinstance(item, dict):
            continue
        _t = str(item.get("type") or "").strip()
        _bbox = item.get("bbox")
        if not isinstance(_bbox, dict):
            _bbox = None
        _r = {"type": _t, "bbox": _bbox, "whole": bool(item.get("whole")),
              "note": str(item.get("note") or "").strip(),
              "expect": str(item.get("expect") or "").strip()}
        clean_regions.append(_r)
        if _t and _t not in type_set:
            type_set.append(_t)
    if not type_set:
        raise ValueError("至少选一个缺陷类型")
    t = now()
    with _LOCK, conn() as c:
        cur = c.execute("""INSERT INTO defect_tags
            (ts,need,image,types,note,actor,source,regions,expect,status,
             fix_action,fix_reason,fix_params,run_id,last_error,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,'open','','','{}','','',?)""",
            (t, str(need), str(image or ""), json.dumps(type_set, ensure_ascii=False),
             str(note or "").strip(), actor, source,
             json.dumps(clean_regions, ensure_ascii=False), str(expect or "").strip(), t))
        rid = cur.lastrowid
        c.execute("UPDATE defect_tags SET ticket_no=? WHERE id=?", ("R%05d" % int(rid), rid))
    audit(actor, "defect.tag", "requirement", need,
          "创建修复工单 R%05d：%s" % (rid, "、".join(type_set)), None,
          {"types": type_set, "image": image, "note": note,
           "regions": clean_regions, "expect": expect})
    return get_defect(rid)


def get_defect(rid):
    with conn() as c:
        return _defect_dict(c.execute("SELECT * FROM defect_tags WHERE id=?",
                                      (int(rid),)).fetchone())


def list_defects(need="", days=30, limit=500, status="", type=""):
    q = "SELECT * FROM defect_tags WHERE ts >= datetime('now', 'localtime', ?)"
    args = ["-%d days" % int(days)]
    if need:
        q += " AND need=?"
        args.append(str(need))
    if status == "active":
        q += " AND status IN ('open','fixing','check','blocked')"
    elif status:
        q += " AND status=?"
        args.append(status)
    q += " ORDER BY COALESCE(updated_at, ts) DESC, id DESC LIMIT ?"
    args.append(int(limit))
    with conn() as c:
        out = [_defect_dict(r) for r in c.execute(q, args).fetchall()]
    if type:
        out = [x for x in out if type in (x.get("types") or [])]
    return out


def update_defect(rid, patch, actor=""):
    allowed = ("status", "fix_action", "fix_label", "fix_reason", "fix_source",
               "fix_params", "regions", "run_id", "last_error", "resolved_at",
               "resolved_by", "image", "expect")
    sets, args = [], []
    for k, v in (patch or {}).items():
        if k not in allowed:
            continue
        if k in ("fix_params", "regions") and not isinstance(v, str):
            v = json.dumps(v or ({} if k == "fix_params" else []), ensure_ascii=False)
        sets.append("%s=?" % k)
        args.append(v)
    if not sets:
        return get_defect(rid)
    sets.append("updated_at=?")
    args.append(now())
    args.append(int(rid))
    with _LOCK, conn() as c:
        c.execute("UPDATE defect_tags SET %s WHERE id=?" % ",".join(sets), args)
    if actor:
        audit(actor, "defect.update", "defect", str(rid),
              "更新修复工单 R%05d" % int(rid), None, patch)
    return get_defect(rid)


def finish_ticket_for_run(run_id, ok, error=""):
    """worker 跑完：按 run_id 把对应工单推到「待验收」或退回「待修」。"""
    with _LOCK, conn() as c:
        row = c.execute("SELECT id,status FROM defect_tags WHERE run_id=? ORDER BY id DESC LIMIT 1",
                        (str(run_id),)).fetchone()
        if not row:
            return None
        st = "check" if ok else "open"
        c.execute("""UPDATE defect_tags SET status=?, last_error=?, updated_at=? WHERE id=?""",
                  (st, "" if ok else str(error or "")[:500], now(), int(row["id"])))
        return get_defect(int(row["id"]))


def tickets_in_fixing():
    """卡在「修复中」的工单 + 它那次运行的真实状态。

    2026-11-25：服务重启会把 running 运行判成 interrupted，但工单没人回写，
    永远停在「修复中」，页面看着就是「修复任务卡着不动」。启动时和看门狗里收口。
    """
    with conn() as c:
        rows = c.execute("""SELECT t.*, r.status AS run_status, r.finished_at AS run_finished
                            FROM defect_tags t LEFT JOIN runs r ON r.id = t.run_id
                            WHERE t.status='fixing' ORDER BY t.id""").fetchall()
    return [dict(r) for r in rows]


def release_ticket(tid, reason):
    """把工单退回「待修」，并清掉 run_id（下次修复重新关联）。"""
    return update_defect(int(tid), {"status": "open", "last_error": str(reason or "")[:400],
                                    "run_id": ""}, actor="system")


def ticket_summary(days=30):
    rows = list_defects(days=days, limit=5000)
    counts = {k: 0 for k in ("open", "fixing", "check", "done", "ignored", "blocked")}
    for r in rows:
        st = r.get("status") or "open"
        counts[st] = counts.get(st, 0) + 1
    return {"total": len(rows), "by_status": counts}


def defect_summary(days=30):
    rows = list_defects(days=days, limit=5000)
    by_type, by_need, by_day, by_status = {}, {}, {}, {}
    for r in rows:
        for t in r["types"]:
            by_type[t] = by_type.get(t, 0) + 1
        by_need[r["need"]] = by_need.get(r["need"], 0) + 1
        day = (r["ts"] or "")[:10]
        by_day[day] = by_day.get(day, 0) + 1
        st = r.get("status") or "open"
        by_status[st] = by_status.get(st, 0) + 1
    return {"total": len(rows), "by_type": by_type, "by_need": by_need,
            "by_day": by_day, "by_status": by_status}


def list_rules(scope_type="", scope_value=""):
    q = "SELECT * FROM rules WHERE 1=1"
    args = []
    if scope_type:
        q += " AND scope_type=?"
        args.append(scope_type)
    if scope_value:
        q += " AND scope_value=?"
        args.append(scope_value)
    q += " ORDER BY updated_at DESC"
    with conn() as c:
        return [dict(r) for r in c.execute(q, args).fetchall()]


def upsert_rule(scope_type, scope_value, key, value, note="", actor=""):
    with _LOCK, conn() as c:
        r = c.execute("""SELECT * FROM rules WHERE scope_type=? AND scope_value=?
                         AND key=?""", (scope_type, scope_value, key)).fetchone()
        t = now()
        if r:
            c.execute("""UPDATE rules SET value=?, note=?, enabled=1, updated_at=?,
                         updated_by=? WHERE id=?""", (value, note, t, actor, r["id"]))
            rid = r["id"]
            before = {"value": r["value"], "note": r["note"]}
        else:
            rid = str(uuid.uuid4())
            c.execute("""INSERT INTO rules (id,scope_type,scope_value,key,value,note,
                         enabled,created_at,updated_at,updated_by)
                         VALUES (?,?,?,?,?,?,1,?,?,?)""",
                      (rid, scope_type, scope_value, key, value, note, t, t, actor))
            before = None
    audit(actor, "rule.save", "rule", rid,
          "保存规则 %s/%s/%s=%s" % (scope_type, scope_value, key, value), before,
          {"value": value, "note": note})
    return rid


def recent_llm(limit=50):
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM llm_calls ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]


def llm_stats(month_prefix=None):
    p = month_prefix or now()[:7]
    with conn() as c:
        r = c.execute("""SELECT COUNT(*) n, COALESCE(SUM(cost_cny),0) c,
                         COALESCE(SUM(ok),0) ok FROM llm_calls WHERE ts LIKE ?""",
                      (p + "%",)).fetchone()
    return {"month": p, "calls": r["n"], "cost_cny": round(r["c"] or 0, 4), "ok": r["ok"]}


def log_llm(kind, need, model, prompt_tokens, completion_tokens, cost_cny,
            ok, shadow, result_json=None, error=""):
    with conn() as c:
        c.execute("""INSERT INTO llm_calls (ts,kind,need,model,prompt_tokens,completion_tokens,
                     cost_cny,ok,shadow,result_json,error) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                  (now(), kind, str(need), model, int(prompt_tokens or 0),
                   int(completion_tokens or 0), float(cost_cny or 0), 1 if ok else 0,
                   1 if shadow else 0,
                   json.dumps(result_json, ensure_ascii=False) if result_json else None,
                   (error or "")[:500]))


def add_suggestion(need, image, result, model=""):
    types = [d.get("type", "") for d in (result.get("defects") or []) if d.get("type")]
    sug = result.get("suggestion") or {}
    conf = max([float(d.get("confidence") or 0) for d in (result.get("defects") or [])] or [0])
    with _LOCK, conn() as c:
        c.execute("""INSERT INTO suggestions (ts,need,image,types,action,params,reason,
                     confidence,model,status) VALUES (?,?,?,?,?,?,?,?,?, 'new')""",
                  (now(), str(need), image, json.dumps(types, ensure_ascii=False),
                   str(sug.get("action") or ""),
                   json.dumps(sug.get("params") or {}, ensure_ascii=False),
                   "；".join(d.get("reason", "") for d in (result.get("defects") or []))[:500],
                   conf, model))
        rid = c.execute("SELECT last_insert_rowid() i").fetchone()["i"]
    return rid


def list_suggestions(need="", status="new", limit=100):
    q = "SELECT * FROM suggestions WHERE 1=1"
    args = []
    if need:
        q += " AND need=?"
        args.append(str(need))
    if status:
        q += " AND status=?"
        args.append(status)
    q += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    with conn() as c:
        out = []
        for r in c.execute(q, args).fetchall():
            d = dict(r)
            for k, dv in (("types", []), ("params", {})):
                try:
                    d[k] = json.loads(d.get(k) or ("[]" if k == "types" else "{}"))
                except Exception:  # noqa: BLE001
                    d[k] = dv
            out.append(d)
        return out


def handle_suggestion(sid, status, actor=""):
    with _LOCK, conn() as c:
        c.execute("UPDATE suggestions SET status=?, handled_at=?, handled_by=? WHERE id=?",
                  (status, now(), actor, int(sid)))
    audit(actor, "suggestion.%s" % status, "suggestion", sid,
          "处理 AI 建议 #%s → %s" % (sid, status), None, None)
