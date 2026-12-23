# -*- coding: utf-8 -*-
"""登记站点：SQLite 存储。需求编号 = 主键 ID，不单独建字段。"""
import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
import config

DB_PATH = str(config.DATA_DIR / "hub.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS project (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,   -- 需求编号
    path_raw      TEXT NOT NULL,                       -- 素材目录原样
    path_norm     TEXT NOT NULL,                       -- 正斜杠版
    stall         TEXT NOT NULL,                       -- 档口名
    style_no      TEXT NOT NULL,                        -- 款号（去 -1/-2）
    category      TEXT NOT NULL DEFAULT '休闲裤',        -- 类目：休闲裤/牛仔裤/卫衣/POLO衫/T恤/夹克/棉衣
    pref          TEXT NOT NULL DEFAULT '',             -- 档口前缀（编码用）
    code_type     TEXT NOT NULL DEFAULT '通用编码',      -- 编码类型：通用编码/班尼路
    baleno_style_code TEXT NOT NULL DEFAULT '',         -- 班尼路款式编码（如 SK26313M1663）
    cost_normal   REAL,                                 -- 成本价-常规
    cost_fleece   REAL,                                 -- 成本价-加绒
    sale_normal   REAL,
    sale_fleece   REAL,
    workbuddy_item_no TEXT NOT NULL DEFAULT '',
    colors_json   TEXT NOT NULL DEFAULT '[]',           -- [{name,fleece}]
    sizes_json    TEXT NOT NULL DEFAULT '["M","L","XL","2XL","3XL","4XL"]',
    status        TEXT NOT NULL DEFAULT '待上架',       -- 上架状态：待上架/上架中/已上架
    gen_status    TEXT NOT NULL DEFAULT '待生成',       -- 信息表：待生成/生成中/已生成
    product_id    TEXT,
    note          TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS setting (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workbuddy_listing (
    source_id TEXT PRIMARY KEY,
    need TEXT NOT NULL UNIQUE,
    project_id INTEGER NOT NULL UNIQUE,
    fingerprint TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workbuddy_preflight (
    source_id TEXT PRIMARY KEY,
    source_path TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    expected_detail TEXT NOT NULL,
    report_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS listing_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL UNIQUE,
    state TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    stage TEXT NOT NULL DEFAULT '',
    changed_at REAL NOT NULL,
    previous_status TEXT
);

CREATE TABLE IF NOT EXISTS material_job (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch TEXT NOT NULL,
    project_id INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued',
    step INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    UNIQUE(batch, project_id)
);
CREATE INDEX IF NOT EXISTS material_job_project ON material_job(project_id, id);
CREATE INDEX IF NOT EXISTS material_job_state ON material_job(state, id);
"""

DEFAULT_SETTINGS = {
    "llm_base": "https://api.deepseek.com",
    "llm_key": "",
    "llm_model": "deepseek-flash",
    "browser_profile": "Profile 1",
    "stock": "10000",
    "stall_prefix_json": json.dumps({
        "中贯": "ZG", "观朗": "GL", "卡斯牛": "KSN",
        "尚品针织": "SP", "冰猿": "BY",
    }, ensure_ascii=False),
}


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


SCHEMA_VER = "3"


def _migrate(c):
    """v3：拆两维状态 —— status=上架状态，gen_status=信息表生成状态。"""
    cols = {r["name"] for r in c.execute("PRAGMA table_info(project)").fetchall()}
    if "gen_status" not in cols:
        c.execute("ALTER TABLE project ADD COLUMN gen_status TEXT NOT NULL DEFAULT '待生成'")
    if "code_type" not in cols:
        c.execute("ALTER TABLE project ADD COLUMN code_type TEXT NOT NULL DEFAULT '通用编码'")
    if "category" not in cols:
        c.execute("ALTER TABLE project ADD COLUMN category TEXT NOT NULL DEFAULT '休闲裤'")
    if "baleno_style_code" not in cols:
        c.execute("ALTER TABLE project ADD COLUMN baleno_style_code TEXT NOT NULL DEFAULT ''")
    for name, kind in (("sale_normal", "REAL"), ("sale_fleece", "REAL"),
                       ("workbuddy_item_no", "TEXT NOT NULL DEFAULT ''")):
        if name not in cols:
            c.execute(f"ALTER TABLE project ADD COLUMN {name} {kind}")
    queue_cols = {r["name"] for r in c.execute("PRAGMA table_info(listing_queue)").fetchall()}
    if "previous_status" not in queue_cols:
        c.execute("ALTER TABLE listing_queue ADD COLUMN previous_status TEXT")
    if "stage" not in queue_cols:
        c.execute("ALTER TABLE listing_queue ADD COLUMN stage TEXT NOT NULL DEFAULT ''")
    ver = c.execute("SELECT v FROM setting WHERE k='schema_ver'").fetchone()
    if not ver or ver["v"] != SCHEMA_VER:
        # 旧值是混合语义：待生成/已生成/已上架
        c.execute("UPDATE project SET gen_status='已生成' WHERE status IN ('已生成','已上架')")
        c.execute("UPDATE project SET status='已上架' WHERE status='已上架'")
        c.execute("UPDATE project SET status='待上架' WHERE status IN ('待生成','已生成')")
        c.execute("INSERT INTO setting(k,v) VALUES('schema_ver',?) "
                  "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (SCHEMA_VER,))


def init():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with conn() as c:
        c.executescript(SCHEMA)
        for k, v in DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO setting(k,v) VALUES(?,?)", (k, v))
        _migrate(c)


def get_settings():
    with conn() as c:
        rows = c.execute("SELECT k,v FROM setting").fetchall()
    return {r["k"]: r["v"] for r in rows}


def set_settings(d):
    with conn() as c:
        for k, v in d.items():
            c.execute("INSERT INTO setting(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))


def list_queue():
    with conn() as c:
        rows = c.execute("""SELECT q.*, p.stall, p.style_no, p.status AS project_status, p.product_id
                            FROM listing_queue q LEFT JOIN project p ON p.id=q.project_id ORDER BY q.id""").fetchall()
    return [dict(row) for row in rows]


def queue_item(pid):
    with conn() as c:
        row = c.execute("SELECT * FROM listing_queue WHERE project_id=?", (pid,)).fetchone()
    return dict(row) if row else None


def enqueue(pid):
    with conn() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("DELETE FROM listing_queue WHERE project_id=? AND state NOT IN ('queued','launching','running')", (pid,))
        c.execute("""INSERT OR IGNORE INTO listing_queue(project_id,state,changed_at,previous_status)
                     SELECT id,'queued',?,status FROM project WHERE id=?""", (time.time(), pid))
        row = c.execute("SELECT * FROM listing_queue WHERE project_id=?", (pid,)).fetchone()
    return dict(row)


def set_queue_state(pid, previous, state, message="", *, stage=""):
    if isinstance(previous, str):
        previous = (previous,)
    placeholders = ",".join("?" for _ in previous)
    with conn() as c:
        result = c.execute(f"UPDATE listing_queue SET state=?,message=?,stage=?,changed_at=? WHERE project_id=? AND state IN ({placeholders})",
                           (state, message, stage, time.time(), pid, *previous))
    return result.rowcount == 1


def reconcile_listing_id(pid, queue_id, queue_state, product_id):
    """Restore a confirmed ID only to the same unresolved listing attempt."""
    if queue_state not in ("review", "published") or not re.fullmatch(r"[0-9]{8,26}", product_id):
        return False
    status = "发布待核对" if queue_state == "review" else "已发布（下架）"
    with conn() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("""SELECT p.status, p.product_id FROM listing_queue q
                           JOIN project p ON p.id=q.project_id
                           WHERE q.id=? AND q.project_id=? AND q.state=?""",
                        (queue_id, pid, queue_state)).fetchone()
        if not row or row["status"] != status or row["product_id"]:
            return False
        c.execute("""UPDATE project SET status='已发布（下架）',product_id=?,updated_at=datetime('now','localtime')
                     WHERE id=?""", (product_id, pid))
        c.execute("""UPDATE listing_queue SET state='published',message='',stage='',changed_at=?
                     WHERE id=?""", (time.time(), queue_id))
        return True


def list_projects(status=None, q=None, gen=None):
    sql = "SELECT * FROM project"
    where, args = [], []
    if status:
        where.append("status=?")
        args.append(status)
    if gen:
        where.append("gen_status=?")
        args.append(gen)
    if q:
        where.append("(stall LIKE ? OR style_no LIKE ? OR CAST(id AS TEXT) LIKE ?)")
        args += [f"%{q}%"] * 3
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC"
    with conn() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def get_project(pid):
    with conn() as c:
        r = c.execute("SELECT * FROM project WHERE id=?", (pid,)).fetchone()
    return dict(r) if r else None


def create_project(d):
    with conn() as c:
        cur = c.execute(
            """INSERT INTO project(path_raw,path_norm,stall,style_no,category,pref,code_type,baleno_style_code,cost_normal,cost_fleece,colors_json,sizes_json,note)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (d["path_raw"], d["path_norm"], d["stall"], d["style_no"], d.get("category", "休闲裤"),
             d.get("pref", ""), d.get("code_type", "通用编码"), d.get("baleno_style_code", ""),
             d.get("cost_normal"), d.get("cost_fleece"), d.get("colors_json", "[]"),
             d.get("sizes_json", '["M","L","XL","2XL","3XL","4XL"]'), d.get("note", "")))
        return cur.lastrowid


def update_project(pid, d):
    """部分更新：只改传入的字段，未传的保持原值（避免误清空）。"""
    allowed = ["path_raw", "path_norm", "stall", "style_no", "category", "pref",
               "code_type", "baleno_style_code",
               "cost_normal", "cost_fleece", "colors_json", "sizes_json", "note"]
    fields = [k for k in allowed if k in d]
    if not fields:
        return
    sql = ("UPDATE project SET " + ",".join(f"{k}=?" for k in fields) +
           ",updated_at=datetime('now','localtime') WHERE id=?")
    with conn() as c:
        c.execute(sql, [d[k] for k in fields] + [pid])


_KEEP_PRODUCT_ID = object()


def set_status(pid, status, product_id=_KEEP_PRODUCT_ID):
    """status = 上架状态：待上架 / 上架中 / 已上架。"""
    with conn() as c:
        if product_id is not _KEEP_PRODUCT_ID:
            c.execute("UPDATE project SET status=?,product_id=?,updated_at=datetime('now','localtime') WHERE id=?", (status, product_id, pid))
        else:
            c.execute("UPDATE project SET status=?,updated_at=datetime('now','localtime') WHERE id=?", (status, pid))


def set_gen_status(pid, gen_status):
    """gen_status = 资料状态：待生成 / 生成中 / 已生成 / 生成失败。"""
    with conn() as c:
        c.execute("UPDATE project SET gen_status=?,updated_at=datetime('now','localtime') WHERE id=?",
                  (gen_status, pid))


def create_material_jobs(batch, ids):
    with conn() as c:
        c.executemany("INSERT INTO material_job(batch,project_id) VALUES (?,?)", [(batch, pid) for pid in ids])
        c.executemany("UPDATE project SET gen_status='生成中' WHERE id=?", [(pid,) for pid in ids])


def material_jobs(batch=None, *, latest_per_project=False):
    with conn() as c:
        if batch is None and not latest_per_project:
            recent = c.execute("SELECT batch FROM material_job ORDER BY id DESC LIMIT 1").fetchone()
            if not recent:
                return []
            batch = recent["batch"]
        sql = """SELECT j.*, p.stall, p.style_no, p.gen_status
                 FROM material_job j LEFT JOIN project p ON p.id=j.project_id"""
        if latest_per_project:
            rows = c.execute(sql + " WHERE j.id IN (SELECT max(id) FROM material_job GROUP BY project_id)").fetchall()
        else:
            rows = c.execute(sql + " WHERE j.batch=? ORDER BY j.id", (batch,)).fetchall()
    return [dict(row) for row in rows]


def reserve_material_jobs(limit):
    with conn() as c:
        c.execute("BEGIN IMMEDIATE")
        running = c.execute("SELECT count(*) FROM material_job WHERE state='running'").fetchone()[0]
        rows = c.execute("SELECT * FROM material_job WHERE state='queued' ORDER BY id LIMIT ?",
                         (max(0, limit - running),)).fetchall()
        c.executemany("UPDATE material_job SET state='running', step=1 WHERE id=?", [(row["id"],) for row in rows])
    return [dict(row) for row in rows]


def set_material_step(job_id, step):
    with conn() as c:
        c.execute("UPDATE material_job SET step=? WHERE id=? AND state='running'", (step, job_id))


def finish_material_job(job_id, pid, success, message=""):
    with conn() as c:
        updated = c.execute("UPDATE material_job SET state=?, message=? WHERE id=? AND state='running'",
                            ("succeeded" if success else "failed", message, job_id))
        if updated.rowcount:
            c.execute("UPDATE project SET gen_status=?,updated_at=datetime('now','localtime') WHERE id=?",
                      ("已生成" if success else "生成失败", pid))


def recover_material_jobs():
    with conn() as c:
        c.execute("UPDATE material_job SET state='failed', message='服务重启，生成已中断，请重新生成' WHERE state='running'")
        c.execute("""UPDATE project SET gen_status='生成失败'
                     WHERE gen_status='生成中' AND id NOT IN
                     (SELECT project_id FROM material_job WHERE state='queued')""")


def delete_project(pid):
    with conn() as c:
        c.execute("DELETE FROM project WHERE id=?", (pid,))
