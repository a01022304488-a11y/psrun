# -*- coding: utf-8 -*-
"""appconfig.py —— 全局配置的唯一入口（路径 / 飞书 / 验收阈值 / 出图参数）

设计原则
  · **代码里保留一份 DEFAULTS**：配置文件缺失、损坏、字段缺项都不会让引擎崩；
  · 读取走 `cfg()/get()`，每次按 mtime 自动重载 —— CLI 每次启动即读到最新值；
  · 保存走 `save_values()`：类型校验 + 范围校验 + 原子写 + 备份上一版；
  · 这里只放**运维/业务口径**（路径、账号、阈值），算法内部实现参数不放
    （抽出去反而让代码更难读，也不该由页面改）。

配置文件：D:/psrun/07_运行区/config/psrun.json
可用环境变量 PSRUN_CONFIG 指向别的文件（测试/多机部署用）。
"""
import copy
import json
import os
import shutil
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.dirname(HERE)                       # 07_运行区
DEFAULT_PATH = os.path.join(RUN, "config", "psrun.json")

# ---------------------------------------------------------------- 默认值
DEFAULTS = {
    "paths": {
        "root": "D:/psrun",
        "run_dir": "D:/psrun/07_运行区",
        "masters": "D:/psrun/07_运行区/masters",
        "masters_source": "G:/3.PS模板/AI模板/psd母版",
        # 2026-12-03 厅长：上衣模板库（S01–S16）在 G 盘，独立于裤子母版库
        "masters_top": "G:/3.PS模板/AI模板/psd母版/上衣模板",
        "derived": "D:/psrun/07_运行区/psrun/derived",
        "plans": "D:/psrun/07_运行区/psrun/plans",
        "jobs": "D:/psrun/07_运行区/psrun/jobs",
        "specs": "D:/psrun/07_运行区/psrun/specs",
        "crop": "D:/psrun/07_运行区/psrun/crop",
        "bbox_cache": "D:/psrun/07_运行区/psrun/bbox_cache",
        "output": "D:/psrun/07_运行区/输出",
        "logs": "D:/psrun/07_运行区/_日志",
        # 以下不在页面暴露（改动频率极低），抽出来只为消灭散落硬编码
        "ps_bridge": "D:/psrun/07_运行区/ps-bridge/src",
        "row_cache": "D:/psrun/07_运行区/psrun/feishu_rows.jsonl",
        "aux_tmp": "D:/psrun/07_运行区/psrun/_aux",
        # 2026-12-02 厅长：作图中间件统一放 D 盘（mat / PS 工作副本 / _aux / crop / derived / bbox_cache）
        "tmp_root": "D:/psrun/07_运行区/psrun",
        "mat": "D:/psrun/07_运行区/psrun/mat",
        "work_tmp": "D:/psrun/07_运行区/psrun/_tmp",
        "fur": "D:/psrun/07_运行区/psd/绒毛图片/各种绒毛集合",
        "v3_text": "D:/psrun/07_运行区/psrun/v3_text.json",
    },
    "feishu": {
        # app_token / table_id 属内部资源标识：本机写在 config/psrun.json（不入库），
        # 也可用环境变量 FEISHU_BASE_TOKEN / FEISHU_TABLE_ID 覆盖。
        "base_token": "",
        "table_id": "",
        # lark-cli 需要 node.exe 与 run.js 的绝对路径，跟机器绑定：
        # 用 PSRUN_NODE / PSRUN_LARK_CLI 指定，或在 config/psrun.json 里填。
        "node": "",
        "cli": "",
        "page_size": 500,
    },
    "acceptance": {
        "e165_gap_px": 8,              # E165 文字不压主体：人物右缘与文案左缘的最小间隙
        "e152_card_gap_px": 15,        # E15.2 视频图3 卡片与人物间隙
        "e1_title_gap_px": 8,          # E1 标题两行左右边缘允许差
        "content_full_ratio": 0.98,    # 内容宽度 ≥ 画布 98% 视为满幅误判，改用主体分割
        "bg_uniform_std_max": 40,      # 背景边缘标准差 > 该值 = 实景图，_ink_right_band 失效
        "safe_edge_default_px": 30,    # E161 默认安全边
        "safe_edge_by_label": {        # E161 按产出分档的安全边
            "主图1": 80,
            "视频图1": 50,
            "长图": 20,
            "视频图2": 50,
            "视频图3": 50,
        },
        "shift_min_gap_px": 10,        # 左移后若人物会被裁到 < 该值，则换素材而不是硬移
        "dirty_pct_min": 80,           # 面料成分百分比合计的合法下限
        "dirty_pct_max": 105,          # 合计上限（含氨纶等误差）
        "frame_inset_tol_px": 2,       # E168 框与小图边缘允许偏差
        "max_mid_gap_px": 24,          # 人物与右侧文案块的最大视觉空隙（1200 画布基准）
        "sitting_ratio_max": 0.8,      # 人物框宽高比 ≥ 该值 → 判坐姿/近景，主图1 强制空白模板
    },
    "render": {
        "skip_warm": False,            # True = 跳过「选择主体」预热（PS 卡死时的逃生开关）
        "ps_quit_wait_sec": 5,         # 每张量测后正常退出 PS 的等待秒数
        "jpg_quality": 95,             # 成品 JPG 质量
        # 2026-12-08 厅长：作图产生的 PSD 全部要保存（默认开）。
        # 临时覆盖仍可用 keep_psd=false / --no-all-psd，但会在运行日志留痕。
        "save_psd": True,
    },
    "backup": {
        "enabled": True,               # 整套 --run 且验收通过后自动备份一版
        "keep": 3,                     # jpg 保留最近几版
        # 2026-12-08 厅长：PSD 也要备份。单套 19 张 ≈ 2 GB，所以默认只留 1 版。
        "include_psd": True,
        "keep_psd": 1,
    },
    "preflight": {
        "min_free_gb": 15,             # 体检：磁盘最低余量（低于它判不通过，低于 2 倍给警告）
    },
}


def _merge(base, override):
    """override 覆盖 base（只覆盖已存在的键，未知键忽略，避免脏配置污染）。"""
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _merge(out[k], v)
        elif k in out:
            out[k] = v
    return out


def _config_path():
    return os.environ.get("PSRUN_CONFIG") or DEFAULT_PATH


_CACHE = {"mtime": None, "data": None, "error": "", "path": ""}


def _load():
    p = _config_path()
    mtime = None
    try:
        mtime = os.path.getmtime(p)
    except OSError:
        pass
    if _CACHE["data"] is not None and _CACHE["mtime"] == mtime and _CACHE["path"] == p:
        return _CACHE["data"]
    data, err = copy.deepcopy(DEFAULTS), ""
    if mtime is not None:
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                data = _merge(DEFAULTS, json.load(fh))
        except Exception as exc:  # noqa: BLE001
            err = "配置文件读取失败，已用内置默认值：%s" % exc
    _CACHE.update({"mtime": mtime, "data": data, "error": err, "path": p})
    return data


def reload():
    _CACHE["mtime"] = None
    _CACHE["data"] = None
    return cfg()


def cfg():
    return _load()


def get(dotted, default=None):
    cur = _load()
    for part in str(dotted).split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def path(dotted, default=""):
    """取路径并统一成正斜杠（Windows 下 os 也认）。"""
    v = get(dotted, default)
    return str(v).replace("\\", "/") if v else v


def status():
    p = _config_path()
    return {
        "path": p,
        "exists": os.path.exists(p),
        "updated_at": (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(p)))
                       if os.path.exists(p) else ""),
        "error": _CACHE["error"],
    }


# ---------------------------------------------------------------- 页面元数据
# 只列「常用」的；其余保持默认即可，不在页面上暴露，避免误改。
META = {
    "paths.output":     {"label": "成品输出根", "type": "path", "desc": "按 <档口>/<款号> 落成品", "group": "路径"},
    "paths.masters":    {"label": "母版库（引擎读取）", "type": "path", "desc": "junction → 02_母版库\\masters", "group": "路径"},
    "paths.masters_top": {"label": "上衣模板库", "type": "path", "desc": "S01–S16 上衣母版（主图1 / 视频图2-5）", "group": "路径"},
    "paths.masters_source": {"label": "母版源库（G 盘）", "type": "path", "desc": "母版库预览页扫描这里（2026-12-09 起真正生效；改完要重启服务）", "group": "路径"},
    "paths.logs":       {"label": "运行日志目录", "type": "path", "desc": "周巡检扫这里", "group": "路径"},
    "paths.specs":      {"label": "几何缓存（specs）", "type": "path", "desc": "母版改了要删对应 spec 重抽", "group": "路径"},
    "paths.tmp_root":   {"label": "中间件根目录", "type": "path", "desc": "作图临时件全放这里（默认 D:/psrun_中间件）；改完要重启服务 + 重新出图", "group": "路径"},
    "paths.mat":        {"label": "mat（抠图/合成临时件）", "type": "path", "desc": "每套跑完自动清空（E222）", "group": "路径"},
    "paths.work_tmp":   {"label": "PS 工作副本目录", "type": "path", "desc": "每套母版复制出的 __work.psd，跑完自动删", "group": "路径"},

    "feishu.base_token": {"label": "多维表格 app_token", "type": "string", "desc": "需求清单所在 Base", "group": "飞书"},
    "feishu.table_id":   {"label": "需求清单 table_id", "type": "string", "desc": "出图读取的表", "group": "飞书"},
    "feishu.page_size":  {"label": "单次拉取行数", "type": "int", "min": 50, "max": 2000, "desc": "越大越慢，500 足够", "group": "飞书"},

    "acceptance.e165_gap_px":     {"label": "E165 文字与人物最小间隙", "type": "int", "min": 0, "max": 100, "unit": "px", "desc": "低于此值判不通过", "group": "验收阈值"},
    "acceptance.e152_card_gap_px": {"label": "E15.2 卡片与人物最小间隙", "type": "int", "min": 0, "max": 200, "unit": "px", "desc": "视频图3 专用", "group": "验收阈值"},
    "acceptance.e1_title_gap_px": {"label": "E1 竖排两列最小间隙", "type": "int", "min": 0, "max": 60, "unit": "px", "desc": "竖排两列母版（每层一个字）不粘连的最小间距", "group": "验收阈值"},
    "acceptance.content_full_ratio": {"label": "满幅误判阈值", "type": "float", "min": 0.5, "max": 1.0, "desc": "内容宽度占画布比例超过它，判背景误判", "group": "验收阈值"},
    "acceptance.bg_uniform_std_max": {"label": "纯色背景离散度上限", "type": "int", "min": 0, "max": 120, "desc": "超过即按实景图处理", "group": "验收阈值"},
    "acceptance.safe_edge_default_px": {"label": "默认安全边（E161）", "type": "int", "min": 0, "max": 200, "unit": "px", "desc": "未单独登记的产出用这个", "group": "验收阈值"},
    "acceptance.max_mid_gap_px": {"label": "中缝最大空隙", "type": "int", "min": 0, "max": 200, "unit": "px", "desc": "人物（含手臂）到文案的最大空隙，超过就把人物右移补位；按 1200 画布等比", "group": "验收阈值"},
    "acceptance.frame_inset_tol_px": {"label": "E168 框与小图边缘容差", "type": "int", "min": 0, "max": 20, "unit": "px", "desc": "收窄后框和内嵌小图的贴合边允许差", "group": "验收阈值"},
    "acceptance.shift_min_gap_px": {"label": "左移最小残留间隙", "type": "int", "min": 0, "max": 100, "unit": "px", "desc": "低于则换素材，不硬移", "group": "验收阈值"},
    "acceptance.sitting_ratio_max": {"label": "坐姿判定：人物框宽高比", "type": "float", "min": 0.6, "max": 1.5, "desc": "宽/高 ≥ 该值判坐姿/近景 → 主图1 强制空白模板 M69；站立全身通常 0.37–0.65", "group": "验收阈值"},

    "render.skip_warm":      {"label": "跳过「选择主体」预热", "type": "bool", "desc": "PS 27.4 卡死时的逃生开关；开启后位移用缩略法，精度下降", "group": "出图"},
    "render.ps_quit_wait_sec": {"label": "量测间重启 PS 等待", "type": "int", "min": 0, "max": 60, "unit": "秒", "desc": "太小会连不上", "group": "出图"},
    "render.jpg_quality":    {"label": "成品 JPG 质量", "type": "int", "min": 60, "max": 100, "desc": "体积与清晰度折中", "group": "出图"},
    "render.save_psd":       {"label": "保存全部 PSD", "type": "bool", "desc": "每张交付图都留分层 PSD（默认开）。临时关闭用 keep_psd / --no-all-psd，会在日志留痕", "group": "出图"},

    "backup.enabled":        {"label": "成品备份", "type": "bool", "desc": "整套验收通过后自动备份一版（失败不阻断出图）", "group": "备份"},
    "backup.keep":           {"label": "JPG 保留版数", "type": "int", "min": 0, "max": 20, "desc": "保留最近几版 jpg（默认 3）", "group": "备份"},
    "backup.include_psd":    {"label": "备份含 PSD", "type": "bool", "desc": "PSD 也备份到 _成品备份_psd（单套 ≈ 2 GB，默认开）", "group": "备份"},
    "backup.keep_psd":       {"label": "PSD 保留版数", "type": "int", "min": 0, "max": 10, "desc": "PSD 体积大，默认只留 1 版", "group": "备份"},

    "preflight.min_free_gb":   {"label": "体检：磁盘最低余量", "type": "int", "min": 1, "max": 500, "unit": "GB", "desc": "低于它判不通过；低于 2 倍给警告", "group": "体检"},
}

GROUP_ORDER = ["路径", "飞书", "验收阈值", "出图", "备份", "体检"]

# 已知但**故意没抽**的硬编码：抽出去风险大于收益，先登记在页面上。
LEFTOVERS = [
    {"what": "按款号的版式/标题白名单（V3_PAD_FIX、V2_TITLE_BY_STYLE、TITLE_SPLIT 等）",
     "where": "psrun/suite.py", "why": "属历史补丁，方向应是「按母版结构自动判定」，搬进配置只会把补丁正规化"},
    {"what": "母版槽位表 TITLE_OVERRIDE（按母版编号登记标题槽）",
     "where": "psrun/suite.py", "why": "应并入 specs 自动抽取；人工表只作过渡"},
    {"what": "执行标准/安全类别表 EXEC_STD、SAFETY_CLASS",
     "where": "psrun/suite.py", "why": "属吊牌文案数据，建议进「文案库」而不是运维配置"},
    {"what": "像素算法内部参数（band 38–90%、bg_tol 60、列密度 15% 等）",
     "where": "psrun/suite.py", "why": "改了直接改变量测口径，须配回归样例，不适合页面随手改"},
    {"what": "PS/AI 中间文件路径、JSX 脚本正文",
     "where": "psrun/ps_bbox.py、ps-bridge/src", "why": "与 PS 版本强绑定，按机器部署处理"},
    {"what": "前端展示常量（每行列数、缩略图框比例）",
     "where": "web-ui/src", "why": "属界面设计，不是业务配置"},
    {"what": "旧机路径迁移表（C:/ceshi、C:/tmp/psrun → 新机路径）",
     "where": "psrun/suite.py", "why": "一次性迁移映射，保留是为了读旧 plan；新数据不会再产生旧路径"},
    {"what": "Python / PS 解释器绝对路径（PY_PS、PS_PY）",
     "where": "psrun/suite.py、psrun/ps_bbox.py", "why": "跟机器绑定，已支持环境变量覆盖，写进配置反而会在换机时误导"},
]


def describe():
    """给 /api/config 用：只返回 META 里登记的常用项 + 分组 + 未抽离清单。"""
    data = _load()
    groups = {g: [] for g in GROUP_ORDER}
    for dotted, meta in META.items():
        cur = get(dotted)
        default = DEFAULTS
        for part in dotted.split("."):
            default = default.get(part) if isinstance(default, dict) else None
        groups.setdefault(meta.get("group", "其它"), []).append({
            "key": dotted,
            "label": meta["label"],
            "type": meta["type"],
            "unit": meta.get("unit", ""),
            "desc": meta.get("desc", ""),
            "min": meta.get("min"),
            "max": meta.get("max"),
            "value": cur,
            "default": default,
            "modified": cur != default,
        })
    return {
        "status": status(),
        "groups": [{"name": g, "items": items} for g, items in groups.items() if items],
        "leftovers": LEFTOVERS,
    }


# ---------------------------------------------------------------- 保存
def _coerce(dotted, value):
    meta = META.get(dotted)
    if not meta:
        raise ValueError("不支持的配置项：%s" % dotted)
    t = meta["type"]
    if t == "bool":
        if isinstance(value, bool):
            return value
        s = str(value).strip().lower()
        if s in ("1", "true", "yes", "on", "是"):
            return True
        if s in ("0", "false", "no", "off", "否"):
            return False
        raise ValueError("%s 需要布尔值" % meta["label"])
    if t == "int":
        iv = int(float(str(value).strip()))
        if meta.get("min") is not None and iv < meta["min"]:
            raise ValueError("%s 不能小于 %s" % (meta["label"], meta["min"]))
        if meta.get("max") is not None and iv > meta["max"]:
            raise ValueError("%s 不能大于 %s" % (meta["label"], meta["max"]))
        return iv
    if t == "float":
        fv = float(str(value).strip())
        if meta.get("min") is not None and fv < meta["min"]:
            raise ValueError("%s 不能小于 %s" % (meta["label"], meta["min"]))
        if meta.get("max") is not None and fv > meta["max"]:
            raise ValueError("%s 不能大于 %s" % (meta["label"], meta["max"]))
        return fv
    s = str(value).strip()
    if not s:
        raise ValueError("%s 不能为空" % meta["label"])
    return s.replace("\\", "/") if t == "path" else s


def save_values(values):
    """values: {dotted_key: value} —— 只允许 META 里登记的项。"""
    if not isinstance(values, dict) or not values:
        raise ValueError("没有要保存的配置")
    p = _config_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    current = copy.deepcopy(_load())
    applied = {}
    for dotted, raw in values.items():
        v = _coerce(dotted, raw)
        cur = current
        parts = dotted.split(".")
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        if cur.get(parts[-1]) == v:
            continue
        cur[parts[-1]] = v
        applied[dotted] = v
    if not applied:
        return {"ok": True, "saved": {}, "message": "没有变化"}
    if os.path.exists(p):
        shutil.copy2(p, p + ".bak")
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", errors="replace") as fh:
        json.dump(current, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, p)
    reload()
    return {"ok": True, "saved": applied,
            "message": "已保存 %d 项；新的出图/验收进程立即生效，后台服务重启后刷新路径类配置" % len(applied)}
