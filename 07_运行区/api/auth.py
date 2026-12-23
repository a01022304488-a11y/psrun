# -*- coding: utf-8 -*-
"""auth.py —— RBAC 权限管理 + 登录会话（2026-12-10 厅长）

口径（厅长确认）：
  1. 权限分 **页面级 + 操作级**；
  2. 内置超管 `admin` + **随机强密码**（首次启动打印到控制台 + 写 `data/初始账号.txt`）；
  3. **全部 /api/* 都要登录**（白名单只有登录接口与静态资源）。

数据表（都在 psrun.db）：
  roles     id / name / label / perms(JSON 数组) / builtin / created_at / updated_at
  users     id / username / pwd_hash / salt / display_name / role_id / active / created_at / last_login
  sessions  token_hash / user_id / created_at / expires_at / ip / ua

密码：PBKDF2-HMAC-SHA256，120000 次，16 字节随机 salt（hex 存）。
会话：token 32 字节随机 URL-safe；库里只存 sha256(token)，泄露库也拿不到可用 token。
"""
import hashlib
import json
import os
import re
import secrets
import time
import uuid

import db

RUN = db.RUN
DATA_DIR = db.DATA_DIR

# ── 权限点目录（前端「角色」页按 group 分组勾选）──────────────────────────
PERM_CATALOG = [
    # 页面
    ("page:requirements", "页面 · 需求清单", "页面"),
    ("page:listing", "页面 · 上架信息", "页面"),
    ("page:single", "页面 · 单张出图", "页面"),
    ("page:video", "页面 · 视频制作", "页面"),
    ("page:suit", "页面 · 套装套版", "页面"),
    ("page:stores", "页面 · 档口编码", "页面"),
    ("page:templates", "页面 · 母版库预览", "页面"),
    ("page:handbook", "页面 · 台账与逻辑", "页面"),
    ("page:rules", "页面 · 规则库", "页面"),
    ("page:config", "页面 · 常用配置", "页面"),
    ("page:audit", "页面 · 操作审计", "页面"),
    ("page:ai", "页面 · 大模型", "页面"),
    ("page:system", "页面 · 系统状态", "页面"),
    # 操作
    ("op:run", "操作 · 出图 / 重出 / 批量出图", "操作"),
    ("op:delete", "操作 · 删除需求 / 清空回收站", "操作"),
    ("op:config", "操作 · 修改配置 / 重启 PS", "操作"),
    ("op:user", "操作 · 用户与角色管理", "操作"),
]
PERM_KEYS = [k for k, _, _ in PERM_CATALOG]

BUILTIN_ROLES = {
    "admin": {
        "label": "超级管理员",
        "perms": list(PERM_KEYS),
    },
    "designer": {
        "label": "管理员",          # 2026-12-10 厅长：名字改成「管理员」，权限不变
        "perms": ["page:requirements", "page:listing", "page:single",
                  "page:video", "page:suit", "page:stores", "page:templates", "page:handbook",
                  "page:rules", "op:run"],
    },
    "viewer": {
        "label": "只读（不给出图/删除）",
        "perms": ["page:requirements", "page:listing", "page:single",
                  "page:video", "page:suit", "page:stores", "page:templates", "page:handbook",
                  "page:rules"],
    },
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS roles (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  label TEXT NOT NULL DEFAULT '',
  perms TEXT NOT NULL DEFAULT '[]',
  builtin INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  pwd_hash TEXT NOT NULL,
  salt TEXT NOT NULL,
  display_name TEXT NOT NULL DEFAULT '',
  role_id TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  last_login TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at INTEGER NOT NULL,
  ip TEXT NOT NULL DEFAULT '',
  ua TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
"""

ROLE_PREFIX = {"admin": "超级管理员", "designer": "制图员", "viewer": "只读"}


# ── 密码 ───────────────────────────────────────────────────────────────
def _hash(pwd, salt_hex):
    return hashlib.pbkdf2_hmac("sha256", str(pwd).encode("utf-8"),
                               bytes.fromhex(salt_hex), 120000).hex()


def _new_salt():
    return secrets.token_hex(16)


def hash_password(pwd):
    s = _new_salt()
    return _hash(pwd, s), s


def verify_password(pwd, salt_hex, expect):
    try:
        return secrets.compare_digest(_hash(pwd, salt_hex), str(expect))
    except Exception:                                   # noqa: BLE001
        return False


def gen_password(n=16):
    """随机强密码（去掉容易混的 0O1lI）。"""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789!@#$%"
    return "".join(secrets.choice(alphabet) for _ in range(n))


# ── 初始化 ─────────────────────────────────────────────────────────────
_INITED = {"done": False}


def init():
    """建表 + 灌内置角色 + 首次创建 admin（幂等，重复调用无副作用）。"""
    if _INITED["done"]:
        return
    with db.conn() as c:
        c.executescript(SCHEMA)
        t = db.now()
        for name, spec in BUILTIN_ROLES.items():
            row = c.execute("SELECT id, perms FROM roles WHERE name=?", (name,)).fetchone()
            if not row:
                c.execute("INSERT INTO roles(id,name,label,perms,builtin,created_at,updated_at)"
                          " VALUES(?,?,?,?,1,?,?)",
                          (uuid.uuid4().hex, name, spec["label"],
                           json.dumps(spec["perms"], ensure_ascii=False), t, t))
            else:
                # 内置角色：补齐后**新增**的权限点（不收回已手动勾掉的）
                try:
                    cur = set(json.loads(row["perms"] or "[]"))
                except Exception:                       # noqa: BLE001
                    cur = set()
                add = [p for p in spec["perms"] if p not in cur]
                if add:
                    cur.update(add)
                    c.execute("UPDATE roles SET perms=?, updated_at=? WHERE id=?",
                              (json.dumps(sorted(cur), ensure_ascii=False), t, row["id"]))
        n = c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        if not n:
            role = c.execute("SELECT id FROM roles WHERE name='admin'").fetchone()
            pwd = gen_password()
            h, s = hash_password(pwd)
            c.execute("INSERT INTO users(id,username,pwd_hash,salt,display_name,role_id,"
                      "active,created_at,last_login) VALUES(?,?,?,?,?,?,1,?,'')",
                      (uuid.uuid4().hex, "admin", h, s, "超级管理员", role["id"], t))
            _write_initial("admin", pwd)
    _INITED["done"] = True


def _write_initial(username, pwd):
    msg = ("psrun 主图工坊 —— 初始管理员账号\n"
           "创建时间：%s\n\n"
           "账号：%s\n密码：%s\n\n"
           "登录后请到「权限管理」页修改密码，并给同事建账号（分配角色即可）。\n"
           "本文件只写一次；密码忘了可由管理员在页面上重置。\n" % (db.now(), username, pwd))
    print("\n" + "=" * 64)
    print(msg)
    print("=" * 64 + "\n")
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        p = os.path.join(DATA_DIR, "初始账号.txt")
        if not os.path.exists(p):
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(msg)
    except Exception:                                   # noqa: BLE001
        pass


# ── 角色 / 用户 ────────────────────────────────────────────────────────
def _role_dict(row):
    d = dict(row)
    try:
        d["perms"] = json.loads(d.get("perms") or "[]")
    except Exception:                                   # noqa: BLE001
        d["perms"] = []
    d["builtin"] = bool(d.get("builtin"))
    return d


def list_roles():
    with db.conn() as c:
        return [_role_dict(r) for r in
                c.execute("SELECT * FROM roles ORDER BY builtin DESC, name")]


def role_by_id(rid):
    with db.conn() as c:
        r = c.execute("SELECT * FROM roles WHERE id=?", (str(rid),)).fetchone()
        return _role_dict(r) if r else None


def save_role(name, label, perms, rid=""):
    name = re.sub(r"[^A-Za-z0-9_\-]", "", str(name or "").strip())[:32]
    if not name:
        raise ValueError("角色标识只能英文数字下划线")
    bad = [p for p in (perms or []) if p not in PERM_KEYS]
    if bad:
        raise ValueError("未知权限点：%s" % "、".join(bad[:3]))
    t = db.now()
    with db.conn() as c:
        if rid:
            row = c.execute("SELECT * FROM roles WHERE id=?", (str(rid),)).fetchone()
            if not row:
                raise ValueError("角色不存在")
            if row["builtin"] and row["name"] == "admin" and "op:user" not in (perms or []):
                raise ValueError("超级管理员角色必须保留「用户与角色管理」权限")
            c.execute("UPDATE roles SET label=?, perms=?, updated_at=? WHERE id=?",
                      (str(label or name)[:40], json.dumps(sorted(set(perms or [])),
                                                           ensure_ascii=False), t, str(rid)))
            return role_by_id(rid)
        if c.execute("SELECT 1 FROM roles WHERE name=?", (name,)).fetchone():
            raise ValueError("角色标识已存在：%s" % name)
        nid = uuid.uuid4().hex
        c.execute("INSERT INTO roles(id,name,label,perms,builtin,created_at,updated_at)"
                  " VALUES(?,?,?,?,0,?,?)",
                  (nid, name, str(label or name)[:40],
                   json.dumps(sorted(set(perms or [])), ensure_ascii=False), t, t))
        return role_by_id(nid)


def delete_role(rid):
    with db.conn() as c:
        row = c.execute("SELECT * FROM roles WHERE id=?", (str(rid),)).fetchone()
        if not row:
            raise ValueError("角色不存在")
        if row["builtin"]:
            raise ValueError("内置角色不能删除（可以改权限）")
        n = c.execute("SELECT COUNT(*) n FROM users WHERE role_id=?", (str(rid),)).fetchone()["n"]
        if n:
            raise ValueError("还有 %d 个用户在用这个角色，先改他们的角色" % n)
        c.execute("DELETE FROM roles WHERE id=?", (str(rid),))


def _user_dict(row, with_perms=True):
    d = dict(row)
    d.pop("pwd_hash", None)
    d.pop("salt", None)
    d["active"] = bool(d.get("active"))
    role = role_by_id(d.get("role_id")) if with_perms else None
    d["role"] = role["name"] if role else ""
    d["roleLabel"] = role["label"] if role else ""
    d["perms"] = role["perms"] if role else []
    return d


def list_users():
    with db.conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT id,username,display_name,role_id,active,created_at,last_login"
            " FROM users ORDER BY created_at")]
    roles = {r["id"]: r for r in list_roles()}
    out = []
    for r in rows:
        rl = roles.get(r["role_id"]) or {}
        r["role"] = rl.get("name", "")
        r["roleLabel"] = rl.get("label", "")
        r["active"] = bool(r["active"])
        out.append(r)
    return out


def create_user(username, password, display_name="", role_id=""):
    username = str(username or "").strip()
    if not re.match(r"^[A-Za-z0-9_.\-]{2,32}$", username):
        raise ValueError("账号只能英文/数字/下划线，2–32 位")
    if len(str(password or "")) < 6:
        raise ValueError("密码至少 6 位")
    if not role_id or not role_by_id(role_id):
        raise ValueError("请选择角色")
    h, s = hash_password(password)
    uid = uuid.uuid4().hex
    with db.conn() as c:
        if c.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise ValueError("账号已存在：%s" % username)
        c.execute("INSERT INTO users(id,username,pwd_hash,salt,display_name,role_id,"
                  "active,created_at,last_login) VALUES(?,?,?,?,?,?,1,?,'')",
                  (uid, username, h, s, str(display_name or username)[:40], role_id, db.now()))
    return uid


def update_user(uid, display_name=None, role_id=None, active=None):
    sets, args = [], []
    if display_name is not None:
        sets.append("display_name=?")
        args.append(str(display_name)[:40])
    if role_id is not None:
        if not role_by_id(role_id):
            raise ValueError("角色不存在")
        with db.conn() as c:
            row = c.execute("SELECT username FROM users WHERE id=?", (str(uid),)).fetchone()
        if row and row["username"] == "admin":
            r = role_by_id(role_id)
            if r and r["name"] != "admin":
                raise ValueError("admin 账号必须留在「超级管理员」角色")
        sets.append("role_id=?")
        args.append(role_id)
    if active is not None:
        with db.conn() as c:
            row = c.execute("SELECT username FROM users WHERE id=?", (str(uid),)).fetchone()
        if row and row["username"] == "admin" and not active:
            raise ValueError("admin 账号不能停用")
        sets.append("active=?")
        args.append(1 if active else 0)
    if not sets:
        return
    args.append(str(uid))
    with db.conn() as c:
        c.execute("UPDATE users SET %s WHERE id=?" % ",".join(sets), args)


def reset_password(uid, new_pwd):
    if len(str(new_pwd or "")) < 6:
        raise ValueError("密码至少 6 位")
    h, s = hash_password(new_pwd)
    with db.conn() as c:
        c.execute("UPDATE users SET pwd_hash=?, salt=? WHERE id=?", (h, s, str(uid)))
        c.execute("DELETE FROM sessions WHERE user_id=?", (str(uid),))


def delete_user(uid):
    with db.conn() as c:
        row = c.execute("SELECT username FROM users WHERE id=?", (str(uid),)).fetchone()
        if not row:
            raise ValueError("用户不存在")
        if row["username"] == "admin":
            raise ValueError("admin 账号不能删除")
        c.execute("DELETE FROM sessions WHERE user_id=?", (str(uid),))
        c.execute("DELETE FROM users WHERE id=?", (str(uid),))


# ── 会话 ───────────────────────────────────────────────────────────────
def _th(token):
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def login(username, password, ip="", ua="", days=7):
    with db.conn() as c:
        row = c.execute("SELECT * FROM users WHERE username=?",
                        (str(username or "").strip(),)).fetchone()
        if not row:
            return None, "账号或密码不对"
        if not int(row["active"]):
            return None, "账号已停用，联系管理员"
        if not verify_password(password, row["salt"], row["pwd_hash"]):
            return None, "账号或密码不对"
        token = secrets.token_urlsafe(32)
        now = db.now()
        exp = int(time.time()) + max(1, int(days)) * 86400
        c.execute("INSERT INTO sessions(token_hash,user_id,created_at,expires_at,ip,ua)"
                  " VALUES(?,?,?,?,?,?)",
                  (_th(token), row["id"], now, exp, str(ip)[:64], str(ua)[:160]))
        c.execute("UPDATE users SET last_login=? WHERE id=?", (now, row["id"]))
        c.execute("DELETE FROM sessions WHERE expires_at < ?", (int(time.time()),))
        uid = row["id"]
    return {"token": token, "expiresAt": exp, "user": user_of(uid)}, ""


def user_of(uid):
    with db.conn() as c:
        r = c.execute("SELECT id,username,display_name,role_id,active,created_at,last_login"
                      " FROM users WHERE id=?", (str(uid),)).fetchone()
    return _user_dict(r) if r else None


def user_by_token(token):
    if not token:
        return None
    with db.conn() as c:
        s = c.execute("SELECT * FROM sessions WHERE token_hash=?", (_th(token),)).fetchone()
        if not s:
            return None
        if int(s["expires_at"]) < int(time.time()):
            c.execute("DELETE FROM sessions WHERE token_hash=?", (_th(token),))
            return None
        r = c.execute("SELECT id,username,display_name,role_id,active,created_at,last_login"
                      " FROM users WHERE id=?", (s["user_id"],)).fetchone()
    if not r or not int(r["active"]):
        return None
    return _user_dict(r)


def logout(token):
    if not token:
        return
    with db.conn() as c:
        c.execute("DELETE FROM sessions WHERE token_hash=?", (_th(token),))


# ── 接口 → 权限点映射（只对**确认的敏感前缀**做页面级校验，其余只要求登录）──
_PAGE_MAP = [
    ("/api/requirements", "page:requirements"),
    ("/api/listing", "page:listing"),
    ("/api/jobs", "page:requirements"),
    ("/api/runs", "page:requirements"),
    ("/api/stores", "page:stores"),
    ("/api/audit", "page:audit"),
    ("/api/config", "page:config"),
    ("/api/system", "page:system"),
    ("/api/llm", "page:ai"),
    ("/api/ai", "page:ai"),
    ("/api/rules", "page:rules"),
    ("/api/suggestions", "page:ai"),
    ("/api/cleanup", "page:cleanup"),
    ("/api/repairs", "page:repairs"),
    ("/api/video-studio", "page:video"),
    ("/api/single", "page:single"),
    ("/api/suit", "page:suit"),
    ("/api/templates", "page:templates"),
    ("/api/masters", "page:templates"),
    ("/api/defects", "page:repairs"),
    ("/api/handbook", "page:handbook"),
]

# 需要「操作级」权限的（method, 路径正则）→ 权限点
_OP_RULES = [
    ("POST", r"^/api/jobs/[^/]+/(run|rerun|rerun_all|retry|fix|shift-base$)", "op:run"),
    ("POST", r"^/api/runs/(run|rerun|batch)", "op:run"),
    ("POST", r"^/api/single(/|$)", "op:run"),
    ("POST", r"^/api/video-studio", "op:run"),
    ("DELETE", r"^/api/(requirements|jobs|runs)", "op:delete"),
    ("DELETE", r"^/api/listing", "op:delete"),
    ("POST", r"^/api/listing/batch_delete", "op:delete"),
    ("POST", r"^/api/listing/automation/actions/", "op:run"),
    ("POST", r"^/api/cleanup", "op:delete"),
    ("PUT", r"^/api/config", "op:config"),
    ("POST", r"^/api/config", "op:config"),
    ("POST", r"^/api/system/ps/restart", "op:config"),
    ("(GET|POST|PUT|DELETE)", r"^/api/(users|roles)", "op:user"),
]

PUBLIC_PREFIX = ("/api/auth/login",)


def perm_for(method, path):
    """该请求需要的权限点（None = 登录即可）。"""
    p = str(path or "")
    for rule in _OP_RULES:
        m, rx, perm = rule
        if not re.match(rx, p):
            continue
        if m.startswith("("):
            methods = [x.strip("() ") for x in m.strip("()").split("|")]
            if method.upper() in methods:
                return perm
        elif method.upper() == m:
            return perm
    for prefix, perm in _PAGE_MAP:
        if p.startswith(prefix):
            return perm
    return None


ROLES_LABEL = {"admin": "超级管理员", "designer": "制图员", "viewer": "只读"}
