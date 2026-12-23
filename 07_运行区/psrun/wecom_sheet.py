# -*- coding: utf-8 -*-
"""从企业微信《制图上架登记表》读取制图需求行。

2026-12-01 起，制图信息不再从飞书读，改由本模块从企微在线表格拉取。

表结构（27 列，A1:AA200）：
    A 档口名    B 款号    C 品名    D 编码    E 款式编码
    F 常规拿货价  G 加绒拿货价
    H 吊牌面料成分  I 整体面料成分
    J 主图1模板   K 主图1标题文案   L 主图2模板   M 主图2标题文案
    N 主图3模板   O 主图3标题文案   P 主图4模板   Q 主图4标题文案
    R 主图5模板   S 主图5标题文案
    T 视频图2模板  U 视频图2标题文案
    V 颜色  W 尺寸  X 素材路径  Y 成品路径  Z sku火焰组件  AA 主图火焰组件

三条硬规则（厅长 2026-12-01 定）：
  1. **需求编号 = Excel 行号**（表头占第 1 行，第一条数据是第 2 行 → 需求编号 2）
  2. **通用编码前缀 = 档口名拼音首字母大写**（观朗 → GL，戈力盾 → GLD）
  3. 班尼路编码暂不实现，编码列只按通用编码处理

对外的 `read_rows()` 返回**飞书口径的字段名**，让上层（api/server.py 的 seed）改动最小。
"""
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

DOCID = "e3_AQcAyQYRAEYCNXTDeu7liT2iU1Uyf"
SHEET_NAME = "工作表1（1）"
CLI = "wecom-cli"
CACHE = os.path.join(HERE, "wecom_rows.jsonl")
SNAPSHOT = os.path.join(HERE, "wecom_table.csv")      # 表快照：外部刷新后落盘，Python 只读

# 企微列名 → 飞书口径字段名（None = 该列不在旧口径里，用原名透传）
COLMAP = {
    "档口名": "档口名",
    "款号": "款号",
    "品名": "品名",
    "编码": "编码",
    "款式编码": "款式编码",
    "常规拿货价": "常规拿货价",
    "加绒拿货价": "加绒拿货价",
    "吊牌面料成分": "吊牌面料成分",
    "整体面料成分": "整体面料成分",
    "主图1模板": "主图1模板",
    "主图1标题文案": "主图文案",
    "主图2模板": "主图2模板",
    "主图2标题文案": "主图2文案",
    "主图3模板": "主图3模板",
    "主图3标题文案": "主图3文案",
    "主图4模板": "主图4模板",
    "主图4标题文案": "主图4文案",
    "主图5模板": "主图5模板",
    "主图5标题文案": "主图5文案",
    "视频图2模板": "视频图2模板",
    "视频图2标题文案": "视频图2文案",
    "颜色": "颜色",
    "尺寸": "输出尺寸",
    "素材路径": "素材路径",
    "成品路径": "成品位置",
    "sku火焰组件": "sku火焰组件",
    "主图火焰组件": "主图火焰组件",
}

# 视频图3 固定走 M03（表里没有这一列）
VIDEO3_TPL = "M03"


def _clean(v):
    """文本清洗：Markdown 链接 → 纯文本，去首尾引号与换行。"""
    t = str(v or "")
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = t.strip().strip('"\'').strip()
    return t


def _norm_size(v):
    """`1200*1200` / `1000x1000` → `1200×1200`（与 db 默认值同口径）。"""
    t = _clean(v)
    m = re.search(r"(\d+)\s*[×xX*]\s*(\d+)", t)
    return "%s×%s" % (m.group(1), m.group(2)) if m else (t or "1200×1200")


def store_prefix(name):
    """档口名 → 编码前缀（拼音首字母大写）。观朗→GL，戈力盾→GLD，中贯→ZG。"""
    n = _clean(name)
    if not n:
        return ""
    try:
        from pypinyin import lazy_pinyin, Style
        return "".join(lazy_pinyin(n, style=Style.FIRST_LETTER)).upper()
    except Exception:  # noqa: BLE001
        return ""


def _pick_code(raw_code, store, style):
    """编码列取值。

    表里 D 列现在填的是「通用编码」四个字当提示，不是真编码；
    判据：含 `-` 且长度 ≥6 才当成已填编码，否则按「档口前缀-款号」拼。
    """
    c = _clean(raw_code)
    if c and "-" in c and len(c) >= 6:
        return c
    return universal_code(store, style)


def universal_code(store, style, color=None, size=None):
    """拼通用编码：`档口前缀-款号-…`。表里 D 列已填完整编码时优先用表里的。"""
    p = store_prefix(store)
    s = _clean(style)
    return "-".join(x for x in (p, s) if x)


def _cli_cmd():
    """定位 wecom-cli 的可执行入口。

    它常是 npm 全局装的 .cmd/.sh 包装脚本，Windows 上 Python 直接调 `wecom-cli`
    会报找不到。按优先级探测：环境变量 → PATH → WorkBuddy 内置目录 → node + js。
    """
    env = os.environ.get("WECOM_CLI")
    if env and os.path.exists(env):
        return [env]
    hit = shutil.which(CLI)
    if hit:
        return [hit]
    base = os.path.expanduser("~/.workbuddy/binaries/node/cli-connector-packages")
    for name in ("wecom-cli.cmd", "wecom-cli"):
        p = os.path.join(base, name)
        if os.path.exists(p):
            return [p]
    # 兜底：node 直跑 js
    node = os.path.expanduser("~/.workbuddy/binaries/node/versions")
    js = os.path.join(base, "node_modules", "@wecom", "cli", "bin", "wecom.js")
    if os.path.exists(js) and os.path.isdir(node):
        for v in sorted(os.listdir(node), reverse=True):
            exe = os.path.join(node, v, "node.exe")
            if os.path.exists(exe):
                return [exe, js]
    raise RuntimeError("找不到 wecom-cli（可设环境变量 WECOM_CLI 指向可执行文件）")


def _run_cli(args, timeout=120):
    cmd = _cli_cmd() + args
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout,
                           shell=False)
    except FileNotFoundError:
        raise RuntimeError("找不到 %s，请先 npm install -g @wecom/cli" % CLI)
    if p.returncode != 0:
        raise RuntimeError("wecom-cli 调用失败：%s" % (p.stderr or p.stdout)[:300])
    return p.stdout


def _sheet_id():
    raw = _run_cli(["sheet", "get", "--json", json.dumps({"docid": DOCID})])
    d = json.loads(raw)
    for s in d.get("sheets") or []:
        if s.get("title") == SHEET_NAME:
            return s["sheet_id"]
    raise RuntimeError("未找到子表《%s》" % SHEET_NAME)


def _read_csv(sheet_id):
    payload = json.dumps({"docid": DOCID, "sheet_id": sheet_id, "mode": "csv"})
    raw = _run_cli(["sheet", "ranges", "get", "--json", payload])
    d = json.loads(raw)
    if d.get("error"):
        raise RuntimeError("读表失败：%s" % d["error"].get("message"))
    content = d.get("content")
    if content is None:
        fp = d.get("file_path")
        if not fp:
            return []
        fp = fp.replace("\\\\?\\", "")
        with open(fp, encoding="utf-8", errors="replace") as fh:
            content = fh.read()
    return list(csv.reader(io.StringIO(content)))


STATUS_COL = "制图状态"
STATUS_DOING = "制作中"
STATUS_DONE = "已完成"


def _status_col_index():
    """按表头名找「制图状态」的列号（0 起）。找不到返回 None。"""
    table = fetch_raw()
    if not table:
        return None
    for i, name in enumerate([_clean(c) for c in table[0]]):
        if name == STATUS_COL:
            return i
    return None


def _col_index(name):
    """按表头名找列号（0 起）。找不到返回 None。"""
    table = fetch_raw()
    if not table:
        return None
    for i, nm in enumerate([_clean(c) for c in table[0]]):
        if nm == name:
            return i
    return None


def set_cells(need, values):
    """按「列名：值」写某一需求行的单元格，逐格写。

    `need` 就是 Excel 行号（第 2 行 = 需求 2），所以 start_row = need - 1。
    返回 {列名: True/False}；写失败不抛异常（出图不该因为回写失败而中断）。
    """
    out = {}
    try:
        row = int(str(need).strip()) - 1
    except (TypeError, ValueError):
        print("[warn] 需求编号 %r 不是行号，跳过回写" % need)
        return {k: False for k in values}
    sid = None
    for name, val in values.items():
        col = _col_index(name)
        if col is None:
            print("[warn] 表里没有「%s」列，跳过" % name)
            out[name] = False
            continue
        if sid is None:
            sid = _sheet_id()
        payload = {
            "docid": DOCID,
            "sheet_id": sid,
            "grid_data": {
                "start_row": row,
                "start_column": col,
                "rows": [{"values": [{"cell_value": {"text": str(val)},
                                      "data_type": "TEXT",
                                      "cell_format": {}}]}],
            },
        }
        try:
            raw = _run_cli(["sheet", "contents", "update", "--json",
                            json.dumps(payload, ensure_ascii=False)])
            d = json.loads(raw)
            if d.get("error"):
                print("[warn] 写「%s」失败：%s" % (name, str(d["error"].get("message"))[:120]))
                out[name] = False
            else:
                out[name] = True
        except Exception as exc:  # noqa: BLE001
            print("[warn] 写「%s」异常：%s" % (name, str(exc)[:120]))
            out[name] = False
    return out


def read_row(need):
    """读回某一行的 {列名: 值}，用于独立复核。"""
    table = fetch_raw(prefer_snapshot=False)
    try:
        i = int(str(need).strip()) - 1
    except (TypeError, ValueError):
        return {}
    if not table or i >= len(table):
        return {}
    hdr = [_clean(c) for c in table[0]]
    cells = table[i]
    return {h: (_clean(cells[j]) if j < len(cells) else "")
            for j, h in enumerate(hdr) if h}


def set_status(need, status):
    """把某需求的「制图状态」写成指定值。

    `need` 就是 Excel 行号（第 2 行 = 需求 2），所以 start_row = need - 1。
    写失败不抛异常（出图不该因为回写状态而失败），返回 True/False。
    """
    col = _status_col_index()
    if col is None:
        print("[warn] 表里没有「%s」列，跳过状态回写" % STATUS_COL)
        return False
    try:
        row = int(str(need).strip()) - 1
    except (TypeError, ValueError):
        print("[warn] 需求编号 %r 不是行号，跳过状态回写" % need)
        return False
    payload = {
        "docid": DOCID,
        "sheet_id": _sheet_id(),
        "grid_data": {
            "start_row": row,
            "start_column": col,
            "rows": [{"values": [{"cell_value": {"text": str(status)},
                                  "data_type": "TEXT",
                                  "cell_format": {}}]}],
        },
    }
    try:
        raw = _run_cli(["sheet", "contents", "update", "--json",
                        json.dumps(payload, ensure_ascii=False)])
        d = json.loads(raw)
        if d.get("error"):
            print("[warn] 状态回写失败：%s" % str(d["error"].get("message"))[:120])
            return False
        return True
    except Exception as exc:  # noqa: BLE001
        print("[warn] 状态回写异常：%s" % str(exc)[:120])
        return False


def fetch_raw(prefer_snapshot=True):
    """取原始二维表（含表头行）。

    优先读 SNAPSHOT（由 `refresh_snapshot.bat` / 外部命令落盘），
    没有快照才回头调 CLI —— 服务进程里起子进程可能被宿主安全策略拦，
    所以把「拉表」和「解析」解耦：拉表一次落盘，解析随便读。
    """
    if prefer_snapshot and os.path.exists(SNAPSHOT) \
            and os.path.getsize(SNAPSHOT) > 100:
        with open(SNAPSHOT, encoding="utf-8", errors="replace") as fh:
            return list(csv.reader(io.StringIO(fh.read())))
    return _read_csv(_sheet_id())


def refresh_snapshot():
    """拉一次表并落盘快照，返回行数。外部脚本 / 定时任务调用。"""
    table = _read_csv(_sheet_id())
    if not table:
        raise RuntimeError("表为空")
    with open(SNAPSHOT, "w", encoding="utf-8", errors="replace", newline="") as fh:
        csv.writer(fh).writerows(table)
    return len(table) - 1


def parse_table(table):
    """把二维表解析成需求行（不去拉表，便于单测）。"""
    if not table:
        return []
    header = [_clean(c) for c in table[0]]
    idx = {name: i for i, name in enumerate(header) if name}

    rows, ragged = [], []
    for r_i, cells in enumerate(table[1:], start=2):        # 行号从 2 开始
        if len(cells) != len(header) and any(_clean(c) for c in cells):
            ragged.append((r_i, len(cells), len(header)))
        def get(col):
            i = idx.get(col)
            return _clean(cells[i]) if i is not None and i < len(cells) else ""

        style = get("款号")
        if not style:
            continue        # 款号为空 = 模板占位行（表里 200 行只有十几个真需求）

        row = {"需求编号": str(r_i), "record_id": "", "状态": "", "行号": r_i}
        for cn, fn in COLMAP.items():
            row[fn] = get(cn)
        row["输出尺寸"] = _norm_size(get("尺寸"))
        row["视频图3模板"] = VIDEO3_TPL
        row["副文案"] = ""                                   # 程序按槽位生成
        row["档口前缀"] = store_prefix(get("档口名"))
        row["编码"] = _pick_code(get("编码"), get("档口名"), style)   # 契约字段名
        rows.append(row)

    if ragged:
        # 列数与表头不一致 → 该行可能整体错位，报出来但不中断
        print("[warn] 列数不一致的行：%s（期望 %d 列）" % (
            ", ".join("第%d行=%d列" % x for x in ragged[:5]), len(header)))
    return rows


def read_rows(save_cache=True):
    """读全部有效需求行（款号为空的占位行会被跳过）。"""
    rows = parse_table(fetch_raw())
    if save_cache:
        try:
            with open(CACHE, "w", encoding="utf-8", errors="replace") as fh:
                for r in rows:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        except Exception:  # noqa: BLE001
            pass
    return rows


def read_cache():
    if not os.path.exists(CACHE):
        return []
    out = []
    with open(CACHE, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def by_need(need):
    for r in read_cache() or read_rows():
        if str(r.get("需求编号")) == str(need):
            return r
    return None


if __name__ == "__main__":
    rows = read_rows()
    print("读到 %d 条" % len(rows))
    for r in rows[:8]:
        print("  需求%-4s 款号%-8s 档口%-6s 前缀%-4s 编码%-28s 模板%-4s 颜色%s" % (
            r["需求编号"], r["款号"] or "-", r["档口名"] or "-", r["档口前缀"] or "-",
            r["通用编码"] or "-", r["主图1模板"] or "-", r["颜色"] or "-"))
    if len(rows) > 8:
        print("  …")
    print("缓存：", CACHE)
