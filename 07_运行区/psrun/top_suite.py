# -*- coding: utf-8 -*-
"""top_suite.py —— 上衣（T_）套图生成入口

背景：suite.py 是裤子流水线（M01–M68 母版 + 人物位移 + 绿线），上衣母版 S01–S07 是
平铺白底版式，没有人物可移，几何完全不同。本文件只做上衣，裤子仍走 suite.py。

口径来源：
  · ps/top_defaults.json（默认模板、空模板、视频图4 色数映射、比例、尺寸）
  · ps/top_index.json（30 套母版的文字层 / 窗口 / 组开关）
  · rules/上衣-索引.md（哪些裤子条款不适用）
  · 裤子侧共用：SKU（模板与火焰组）、吊牌、输出目录 E95/E127、详情页 E122、批量纪律 E120

用法：
  python top_suite.py 125 --plan
  python top_suite.py 125 --run
  python top_suite.py 125 --run --only 主图1
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, r"C:/Users/Administrator/WorkBuddy/2026-10-16-13-28-36/ps-suite-mcp/src")

PROJ = "C:/Users/Administrator/WorkBuddy/主图制作"
MASTERS = PROJ + "/ps/masters_top"
INDEX_P = PROJ + "/ps/top_index.json"
DEF_P = PROJ + "/ps/top_defaults.json"

import suite  # noqa: E402  共用：读飞书/输出目录/扫素材/吊牌文案/火焰组
import minimal  # noqa: E402

PY_PS = r"C:/yingdaoRPA/ShadowBot/shadowbot-6.3.39/python/python.exe"
REMBG_PY = r"C:/tmp/rembg_env/Scripts/python.exe"

WHITE = (255, 255, 255)

# 主图1 主体可用区域（相对画布 0–1）。判据：文字/小图在哪一侧，主体就让到另一侧。
# S01/S02/S04/S05/S07 文字在左 → 主体偏右；S03 文字+小图在右 → 主体偏左；S06 文字在底 → 主体占上方。
HERO_BOX = {
    "S01": (0.17, 0.02, 1.00, 0.99),
    "S02": (0.17, 0.02, 1.00, 0.99),
    "S03": (0.00, 0.00, 0.75, 0.99),
    "S04": (0.17, 0.02, 1.00, 0.99),
    "S05": (0.20, 0.00, 1.00, 0.99),
    "S06": (0.00, 0.00, 1.00, 0.896),   # T23：素材底边 = 文字上边 727 − 10 = 717
    "S07": (0.17, 0.02, 1.00, 0.99),
}
BLANK_BOX = (0.06, 0.05, 0.94, 0.95)

# 文案（飞书「主图文案」为空 → 按款式补；字数向母版对齐，不超槽位）
COPY = {
    # 134（三先森 877 · S07）：飞书「主图文案」= 主标题：松弛感（3 字）
    # 2026-11-09 厅长拍板：「松弛感 只保留一行大字」→ 整词放槽位 2（去哪，45pt 大字），
    # 槽位 3（都能穿）置空隐藏（s07_t2="" → 层隐藏），单行直读。
    "877": {
        "s07_t1": "松弛感", "s07_t2": "",
    },
    "8803": {
        # 224（与道 8803 · S05 空版式只有英文两槽）：飞书主图文案为空 → 按款式生成
        # 8803 是纯色翻领卫衣，只写风格词，不编造面料/性能
        "s05_title": "RELAXED",
        "s05_sub": "SOFT DAILY WEAR\nEASY TO STYLE, SIMPLE FIT.",
    },
    "832": {
        "s05_title": "POLO",
        "s05_sub": "COLOR BLOCK DESIGN\nLONG SLEEVE, EASY TO WEAR.",
        "v2_title": "撞色拼接 潮流百搭",
        "v2_sell_a": "柔软舒适", "v2_eng_a": "COMFORTABLE",
        "v2_sell_b": "透气性好", "v2_eng_b": "VENTILATION",
        "v3_title": "撞色拼接 不挑身材",
        "v3_desc": "翻领设计/撞色拼接/挺括有型",
    },
    "3015": {
        "s03_t1": "宽松", "s03_t2": "显瘦",
        "s03_en": "LOOSE AND SLIM", "s03_mark": "DAOTUSI",
        "v2_title": "柔软亲肤 简约百搭",
        "v2_sell_a": "柔软舒适", "v2_eng_a": "COMFORTABLE",
        "v2_sell_b": "保暖性好", "v2_eng_b": "WARMTH",
        "v3_title": "柔软亲肤 不挑身材",
        "v3_desc": "简约纯色/柔软针织/百搭通勤",
    },
    "5503": {
        "s01_t1": "「重磅」", "s01_t2": "格纹卫衣",
        "s01_i1": "亲肤舒适", "s01_i2": "立体裁剪", "s01_i3": "平整抗皱",
        "v2_title": "格纹翻领 重磅保暖",
        "v2_sell_a": "柔软舒适", "v2_eng_a": "COMFORTABLE",
        "v2_sell_b": "保暖性好", "v2_eng_b": "WARMTH",
        "v3_title": "格纹翻领 挺括有型",
        "v3_desc": "拉链设计/格纹翻领/加厚保暖",
    },
    "B7238": {
        # 1000019（尼诗贝 B7238 · S02 三比例同层名）：飞书主图文案 = 慵懒老钱风
        # S02 母版是「重磅 / 卫衣」两行竖排 → 按 2+3 拆，主图1 / 视频图1 / 长图 三张同源同文案（T18.2）
        "s02_t1": "慵懒", "s02_t2": "老钱风",
    },
    "5616": {
        "v2_title": "华夫格纹 复古百搭",
        "v2_sell_a": "柔软舒适", "v2_eng_a": "COMFORTABLE",
        "v2_sell_b": "弹性好穿", "v2_eng_b": "ELASTIC",
        "v3_title": "华夫格纹 舒适有型",
        "v3_desc": "亨利领口/华夫格纹/宽松版型",
    },
}

# 上衣模板里「文案层 → 新文案」的映射（按层名前缀，避免 path 里括号/斜杠出错）
TEXT_MAP = {
    "主图1": {
        "S01": [("主标题_", "s01_t1"), ("副标题_", "s01_t2"),
                ("图标说明_亲肤", "s01_i1"), ("图标说明_立体", "s01_i2"),
                ("图标说明_平整", "s01_i3")],
        "S03": [("主标题_宽松", "s03_t1"), ("主标题_显瘦", "s03_t2"),
                ("英文_宽松显瘦", "s03_en"), ("英文_原图标识", "s03_mark")],
        "S02": [("主标题_重磅", "s02_t1"), ("主标题_卫衣", "s02_t2")],
        # 2026-12-23：S04 原来没有映射（主图文案永远进不去）
        "S04": [("主标题_重磅", "s04_t1"), ("副标题_圆领卫衣", "s04_t2"),
                ("图标说明_亲肤", "s04_i1"), ("图标说明_挺括", "s04_i2")],
        "S05": [("英文主标题", "s05_title"), ("英文说明", "s05_sub")],
        "S07": [("主标题_去哪", "s07_t1"), ("主标题_都能穿", "s07_t2")],
    },
    # 视频图1 / 长图 与主图1 同一套 S07 母版与文案（T18.2 三张同源同文案）
    # S02 的 3:4 / 2:3 母版与 1:1 同层名（主标题_重磅 / 主标题_卫衣）→ 三张同文案；
    # 规则按层名前缀匹配，S07 的层在 S02 里不存在，互不干扰。
    "视频图1": [("主标题_去哪", "s07_t1"), ("主标题_都能穿", "s07_t2"),
             ("主标题_重磅", "s02_t1"), ("主标题_卫衣", "s02_t2")],
    "长图": [("主标题_去哪", "s07_t1"), ("主标题_都能穿", "s07_t2"),
           ("主标题_重磅", "s02_t1"), ("主标题_卫衣", "s02_t2")],
    # 视频图2 / 视频图3 / 视频图5：**只换素材，文案一律保留母版**
    # （2026-11-04 用户明确：「文案都不需要改变」）→ 这里不登记任何映射。
}


def tag_fabric(fab):
    """吊牌面料串：成分段**逐行**输出（E154.2 / E187）。

    母版文字框逐字断行，会在「成分名 + 百分比」中间断开
    （1000016 实测印成 `聚丙烯腈纤维(腈纶)` / `49% 聚酯纤维30.1%` —— 百分比掉到下一行）。
    这里在 `space_parts` 归一后的「段 + 空格」上再拆一层，段间插硬换行，
    每行都是完整的一段「纤维名+百分比」。
    """
    t = suite.space_parts(fab)
    segs = [x for x in t.split(" ") if x.strip()]
    if len(segs) <= 1:
        return "面料成份：%s" % t
    # 标签独占第一行：吊牌文字框只有 ~150px 宽，「面料成份：」+ 第一段会超宽，
    # wrapToWidth 会把「49%」单独甩到下一行（1000016 实测）。标签单独一行后
    # 每段都能拿到整行宽度，纤维名和百分比就不会分家。
    return "面料成份：\n" + "\n".join(segs)


def jload(p):
    return json.load(open(p, encoding="utf-8", errors="replace"))


IDX = jload(INDEX_P)

# 2026-12-09 厅长（1000107 提示「素材路径不存在」）：真因是**索引里没有 S17/S18**。
# `ps/top_index.json` 是从「主图制作/ps/specs」汇总的，而那边现在只剩裤子 M 规格，
# 上衣 S 规格全在本运行副本的 specs/ 里 → 索引 30 条只到 S10，S17/S18 查不到母版
# → 报「✗ 缺料：上衣母版 T_S18_1比1」→ 硬缺料不执行。
# 这里做兜底：索引缺的 T_Sxx_* 直接从本地 specs/ 补（字段结构一致）。
try:
    import glob as _glob
    # 带比例后缀的 spec 优先（S17_1比1.json 比旧的 S17.json 新、层名更准）；
    # 否则 S17.json 的 T_S17_1比1 别名会先占位，把新 spec 挡掉。
    _sp_files = sorted(_glob.glob(os.path.join(HERE, "specs", "S*.json")),
                       key=lambda _p: 0 if any(_r in _p for _r in ("_1比1", "_2比3", "_3比4")) else 1)
    for _sp_p in _sp_files:
        _sp_n = os.path.splitext(os.path.basename(_sp_p))[0]
        _sp_k = "T_%s" % _sp_n
        # 2026-12-21 厅长（1000288 火焰组件没打开）：**本机 specs 优先覆盖旧索引**。
        # `ps/top_index.json` 里 T_S01..S07_1比1/3比4/2比3 的 master 还指着旧机副本
        # （主图制作/ps/masters_top/…，只有 7 层、没有 90–93 火焰组 / BO / SK）→
        # top_suite 用旧母版出图，火焰组 show/hide 全 MISS，成品 PSD 也没有那几组。
        # 现在本地有对应 spec（master 指向 G 盘现行上衣模板）就覆盖索引记录。
        with open(_sp_p, encoding="utf-8", errors="replace") as _sp_fh:
            _sp_j = json.load(_sp_fh)
        _rec = {
            "canvas": _sp_j.get("canvas"),
            "master": _sp_j.get("master"),
            # spec 的 smart_objects 用 bounds，索引用 box → 统一成 box（否则 so_list KeyError）
            "smart_objects": [dict(_o, box=(_o.get("box") or _o.get("bounds") or [0, 0, 0, 0]))
                              for _o in (_sp_j.get("smart_objects") or [])],
            "texts": _sp_j.get("texts") or [],
            "windows": _sp_j.get("windows") or [],
            "group_switches": _sp_j.get("group_switches") or [],
            "counts": _sp_j.get("counts") or {},
        }
        IDX[_sp_k] = _rec
        # 1:1 的 spec 文件名不带比例（specs/S18.json），但 keys_of 查的是 T_S18_1比1
        if not any(r in _sp_n for r in ("_1比1", "_2比3", "_3比4")):
            IDX["%s_1比1" % _sp_k] = _rec
except Exception as _e_idx:          # noqa: BLE001
    print("   ! 上衣规格兜底补索引失败：%s" % _e_idx)
DEF = jload(DEF_P)


def keys_of(kind, name, ratio=None):
    """上衣 spec 键：T_<图类>[_<模板>][_<比例>]"""
    if kind == "主图1":
        return "T_%s_%s" % (name, ratio)
    if kind == "视频图4":
        return "T_视频图4_%s" % name
    if kind == "视频图5":
        return "T_视频图5"
    return "T_%s_%s" % (kind, name)


def master_is_scene(key):
    """模板大图是「模特实景」（四角非纯白）还是「平铺白底」（四角白）——看母版同名 JPG 的四角"""
    rec = IDX.get(key) or {}
    psd = rec.get("master") or ""
    jpg = os.path.splitext(psd)[0] + ".jpg"
    if not os.path.exists(jpg):
        return False
    try:
        from PIL import Image
        im = Image.open(jpg).convert("RGB")
        w, h = im.size
        pts = [(2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3)]
        return not all(min(im.getpixel(p)) >= 248 for p in pts)
    except Exception:  # noqa: BLE001
        return False


def master_of(key):
    rec = IDX.get(key)
    return rec["master"] if rec else None


def rec_of(key):
    return IDX.get(key)


def so_list(key):
    """母版里「可替换的智能对象」：[(path, box)] —— 主图 + 固定窗口，按 01/配色N 排序"""
    rec = IDX[key]
    out = []
    for s in rec.get("smart_objects") or []:
        p = s["path"]
        if not p.startswith(("01_", "02_")):
            continue          # 98/99 = 隐藏参考层；03 = 装饰图标（不替换）
        out.append((p, [round(v) for v in s["box"]]))
    main = [x for x in out if x[0].startswith("01_")]
    slots = [x for x in out if not x[0].startswith("01_")]
    # 2026-12-10 厅长（1000119 主图1/视频图1/长图 一直缺料）：S17_3比4 的主商品层在
    # **根层**、名字是 `主商品_替换素材`（没有 01_ 前缀）→ 被上面的前缀过滤丢掉 →
    # top_job 报「未找到照片层」→ 三张全失败。兜底：没有 01_ 主商品时认路径含「主商品」的。
    if not main:
        _cand = [(str(_s.get("path")), [round(v) for v in (_s.get("box") or _s.get("bounds") or [])])
                 for _s in (rec.get("smart_objects") or [])
                 if "主商品" in str(_s.get("path") or "")]
        if _cand:
            main = _cand[:1]
            slots = [x for x in slots if x[0] != main[0][0]]

    def sk(x):
        # 槽位编号：配色01…09（视频图4）/ 配色小图_N（主图1 S03·S05）。
        # 2026-11-05：原正则 `配色0?(\d)` 匹配不到「配色小图_3」，导致主图1 小图槽
        # 按字符串长度排序（实际变成 3/2/1 倒序），少图时填错格 → 已修正为按编号升序。
        m = re.search(r"配色(?:小图_)?0?(\d)", x[0])
        if m:
            return (0, int(m.group(1)))
        order = {"领口": 1, "袖口": 2, "口袋": 3, "后领": 4}
        for k, v in order.items():
            if k in x[0]:
                return (1, v)
        return (2, len(x[0]))
    slots.sort(key=sk)
    return main, slots


def text_recs(key):
    # 2026-12-13：IDX 缺条目不许把整单拖死（--only 重出视频图1 曾被 T_视频图4_6色 拖崩）
    e = IDX.get(key)
    if not e:
        print("   ! top_index 缺条目 %s（母版换了没重建索引？）→ 该步不填文本，继续" % key)
        return []
    return e.get("texts") or []


SPECS = PROJ + "/ps/specs"


def _find_layer_path(key, name):
    """按层名（最后一段）在 spec 里找完整路径（hide_back 用）。"""
    nm = str(name or "").strip()
    if not nm:
        return ""
    for l in spec_layers(key):
        p = str(l.get("path") or "")
        if p == nm or p.endswith("/" + nm):
            return p
    return ""


def spec_layers(key):
    p = os.path.join(SPECS, "%s.json" % key)
    if not os.path.exists(p):
        return []
    return jload(p).get("layers") or []


# ---------------------------------------------------------------- 素材
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")


def list_imgs(d):
    if not os.path.isdir(d):
        return []
    return [os.path.join(d, f) for f in sorted(os.listdir(d))
            if f.lower().endswith(IMG_EXT) and not f.startswith("~$")]


def N(p):
    """归一化文件名：去扩展名/空格/括号/下划线，保留中文与字母数字"""
    b = os.path.splitext(os.path.basename(p))[0]
    return re.sub(r"[\s\-_（）()\[\]【】]", "", b)


def _sub_files(src, names, picker=None):
    """取某个素材子夹的文件；**子夹不存在时退回「全平铺」目录**（2026-12-04）。

    网页端登记的素材路径是平铺目录（`主图1.jpg`、`米色.jpg`、`视频图2.jpg` 混在一起），
    没有「主图素材/视频图素材/SKU素材」三个子夹 → 原来 map_main/map_video/map_sku 全部读空，
    上衣直接判「素材为空」停止（T30）。这里按文件名归类兜底，不动用户目录。
    """
    for nm in names:
        d = os.path.join(src, nm)
        if os.path.isdir(d):
            fs = list_imgs(d)
            if fs:
                return fs
    if any(os.path.isdir(os.path.join(src, nm)) for nm in names):
        return []
    fs = list_imgs(src)
    return [f for f in fs if picker(f)] if picker else fs


def map_main(src):
    """主图素材 → {'主图1':…, '主图2':…, '白底':…, '小图':[…]}

    实际素材命名很乱（主图 (1) / 主图1 (1) / 主图1.jpg 混用），上衣统一在这里归一：
    · 白底：名字带「白底/white」，否则按四角纯白识别
    · 小图：名字含「小图」
    · 主图1：显式「主图1」(不带括号序号) > 「主图 (1)」/「主图1 (1)」> 「主图1」序号的第 1 张
    · 主图2–5：对应的 (N) 或 主图N
    """
    files = _sub_files(src, ["主图素材"],
                       lambda f: bool(re.search(r"主图|白底|white|小图", N(f), re.I)))
    out, warn = {}, []
    white = [f for f in files if re.search(r"白底|white", N(f), re.I)]
    rest = [f for f in files if f not in white]
    subs = [f for f in rest if "小图" in N(f)]
    rest = [f for f in rest if f not in subs]
    if subs:
        out["小图"] = sorted(subs, key=suite.natural_key)
    if white:
        out["白底"] = white[0]
    elif rest:
        out["白底"] = rest[0]
        warn.append("主图素材无「白底」命名 → 回退用 %s" % os.path.basename(rest[0]))

    # 主图1
    hero = None
    for pat in (r"^主图0?1$", r"^主图0?1（?1）?$", r"^主图（?1）?$"):
        hit = [f for f in rest if re.fullmatch(pat, N(f))]
        if hit:
            hero = hit[0]
            break
    if hero:
        out["主图1"] = hero
        rest = [f for f in rest if f != hero]
    # 主图2–5
    for i in range(2, 6):
        hit = [f for f in rest if re.fullmatch(r"主图0?1（?%d）?" % i, N(f))]
        if not hit:
            hit = [f for f in rest if re.fullmatch(r"主图0?%d$" % i, N(f))]
        if hit:
            out["主图%d" % i] = hit[0]
            rest = [f for f in rest if f != hit[0]]
        else:
            warn.append("主图素材缺 主图%d" % i)
    if "主图1" not in out and "白底" in out:
        out["主图1"] = out["白底"]
        warn.append("主图素材无「主图1」→ 用白底图作主图1")
    return out, warn


def map_video(src):
    files = _sub_files(src, ["视频图素材"], lambda f: N(f).startswith("视频图"))
    out, warn = {}, []
    for f in files:
        n = N(f)
        if re.fullmatch(r"视频图2", n):
            out["视频图2"] = f
        elif re.fullmatch(r"视频图3", n):
            out["视频图3"] = f
    if "视频图3" not in out:
        alt = [f for f in files if re.fullmatch(r"视频图", N(f))]
        if alt:
            out["视频图3"] = alt[0]
            warn.append("视频图素材无「视频图3」→ 用 %s 顶替" % os.path.basename(alt[0]))
    v5 = []
    for i in range(1, 5):
        hit = [f for f in files if re.fullmatch(r"视频图5（?%d）?" % i, N(f))]
        if not hit:
            hit = [f for f in files if re.fullmatch(r"视频图5.?.?%d" % i, N(f))]
        if hit:
            v5.append(hit[0])
    if v5:
        out["视频图5"] = v5
    for k, n in (("视频图2", 1), ("视频图3", 1), ("视频图5", 4)):
        if k not in out:
            warn.append("视频图素材缺 %s" % k)
        elif k == "视频图5" and len(out[k]) < 4:
            warn.append("视频图5 只有 %d 张（需 4 张）" % len(out[k]))
    return out, warn


# 飞书色名 ↔ 素材文件名（素材命名不合规时只读映射，不改素材名 —— E47）
COLOR_ALIAS = {
    "3015": {"订杏": "订杏色", "花宝蓝": "宝蓝色", "黄绿色": "黄灰色", "咖啡": "咖啡色",
             "浅花杏": "浅花杏色", "浅灰绿": "浅灰绿色", "深灰": "深灰色",
             "黄绿色加绒": "黄灰色", "浅绿灰色加绒": "浅灰绿色"},
    "5616": {"浅灰色": "灰色2", "卡其色": "杏色"},
}


def map_sku(src, colors, style=""):
    """颜色名 → 素材；精确 → 别名表 → 去「色」字 → 双向包含（E47 只读不改名）"""
    files = _sub_files(src, ["SKU图素材", "sku素材", "SKU素材"],
                       lambda f: not re.match(r"^(主图|视频图|白底)", N(f)) and "小图" not in N(f))
    files = [f for f in files if "加绒" not in N(f)]
    alias = COLOR_ALIAS.get(str(style), {})
    out, missing = {}, []
    used = set()

    def norm_c(s):
        s = re.sub(r"加绒$", "", str(s))
        return re.sub(r"色$", "", s.strip())

    for c in colors:
        is_fl = "加绒" in str(c)
        target = alias.get(c, c)
        base = norm_c(target)
        hit = [f for f in files if N(f) == target or norm_c(N(f)) == base]
        if not hit:
            hit = [f for f in files if base and base in norm_c(N(f))]
        if not hit:
            hit = [f for f in files if norm_c(N(f)) and norm_c(N(f)) in base]
        if not is_fl:
            hit = [f for f in hit if f not in used]
        if hit:
            out[c] = hit[0]
            if not is_fl:
                used.add(hit[0])
        else:
            missing.append(c)
    return out, missing


# ---------------------------------------------------------------- 抠图 / 白底合成
def corner_white(path, tol=250):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    w, h = im.size
    pts = [(2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3)]
    return all(min(im.getpixel(p)) >= tol for p in pts)


def cutout(src, tag):
    """rembg 抠图（E110/E113）：先出原图尺寸透明图，交给 PS 入册时再缩。"""
    out_dir = os.path.join(HERE, "_top_tmp")
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, "%s_cut.png" % tag)
    if os.path.exists(dst) and os.path.getmtime(dst) >= os.path.getmtime(src):
        return dst
    if not os.path.exists(REMBG_PY):
        return None
    r = subprocess.run([REMBG_PY, os.path.join(HERE, "cutout_rembg.py"), src, dst,
                        "birefnet-general-lite", "--full"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    if r.returncode != 0 or not os.path.exists(dst):
        print("   抠图失败：%s" % (r.stdout or r.stderr)[-200:])
        return None
    clip_alpha_to_content(dst, src)
    return dst


def clip_alpha_to_content(cut_png, src, tol=10):
    """把抠图 alpha 在「原图纯白区域」内清零（2026-11-07，5503 实测）。

    现象：rembg 把白底图底部一片浅色背景判成主体（5503 白底 1440 高，alpha 一直到 1440，
    而入册后应与 800白底 的内容底一致），alpha bbox 比原图内容多出 106px → 透明图贴底、
    判据（W05：两图 bbox 一致）不过。
    做法：算**原图**非白内容的外包框（通道差 > tol），框外的 alpha 一律置 0。
    **不改画布尺寸、不缩放、不裁切**，只是把误判为不透明的背景像素清掉。
    """
    try:
        from PIL import Image, ImageChops
        im = Image.open(cut_png).convert("RGBA")
        s = Image.open(src).convert("RGB")
        if im.size != s.size:
            return
        # 逐像素掩码（不是外包框）：原图接近纯白的像素一律不算内容。
        # 5503 实测：原图底部 1334–1440 是极淡背景（与白差 10–25），外包框法清不掉，
        # 抠图后那片仍是 alpha 253 的实心白 → 透明图贴底。
        diff = ImageChops.difference(s, Image.new("RGB", s.size, (255, 255, 255))).convert("L")
        mask = diff.point(lambda v: 255 if v > 25 else 0)
        try:
            from PIL import ImageFilter
            mask = mask.filter(ImageFilter.MaxFilter(3))   # 膨胀 1px，别削商品边缘
        except Exception:  # noqa: BLE001
            pass
        if not mask.getbbox():
            return
        a = ImageChops.multiply(im.getchannel("A"), mask)
        # 浅色衣身（水洗/扎染白卫衣）会被 tol 掩码误清出**内部孔洞**（134 米白实测）
        # → 把不与画布边缘连通的封闭透明区回填为不透明（只保留与边缘连通的真背景）。
        # 注意：孔洞不影响 bbox，所以「有没有变」必须比较像素而不是 bbox。
        # 纯 PIL 实现（跑 --run 的 yingdao 解释器没有 numpy/scipy）。
        try:
            from PIL import ImageDraw
            m = a.point(lambda v: 255 if v == 0 else 0)      # 透明区=白
            w, h = m.size
            pm = m.load()
            for x in range(w):                                # 从四边向内 floodfill 标记真背景
                for y in (0, h - 1):
                    if pm[x, y] == 255:
                        ImageDraw.floodfill(m, (x, y), 128)
            for y in range(h):
                for x in (0, w - 1):
                    if pm[x, y] == 255:
                        ImageDraw.floodfill(m, (x, y), 128)
            holes = m.point(lambda v: 255 if v == 255 else 0)  # 未被淹到的 = 封闭孔洞
            a = ImageChops.lighter(a, holes)                   # 孔洞回填 alpha=255
            hist = holes.histogram()
            if hist[255]:
                print("   alpha 封闭孔洞回填 %d px（浅色衣身防误清）" % hist[255])
        except Exception as exc:  # noqa: BLE001
            print("   ! 孔洞回填跳过：%s" % exc)
        changed = ImageChops.difference(a, im.getchannel("A")).getbbox()
        if not changed:
            return
        im.putalpha(a)
        im.save(cut_png)
        print("   抠图 alpha 清理：原图接近白的区域已清零（mask bbox %s）" % (mask.getbbox(),))
    except Exception as exc:  # noqa: BLE001
        print("   ! alpha 清理跳过：%s" % exc)


def dot_rgb(path):
    """色点取色：素材中心 1/4 区域平均色（与实物一致，不做名称映射）"""
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        w, h = im.size
        im = im.crop((int(w * .3), int(h * .3), int(w * .7), int(h * .7))).resize((1, 1))
        return list(im.getpixel((0, 0)))
    except Exception:  # noqa: BLE001
        return None


def dot_png(rgb, w, h):
    """生成一枚实心圆点 PNG（4 倍超采样抗锯齿），尺寸 = 母版圆点框"""
    try:
        from PIL import Image, ImageDraw
        W, H = int(max(4, w)), int(max(4, h))
        k = 4
        im = Image.new("RGBA", (W * k, H * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.ellipse([0, 0, W * k - 1, H * k - 1], fill=(rgb[0], rgb[1], rgb[2], 255))
        im = im.resize((W, H), Image.LANCZOS)
        os.makedirs(os.path.join(HERE, "_top_tmp"), exist_ok=True)
        p = os.path.join(HERE, "_top_tmp", "dot_%02x%02x%02x_%dx%d.png"
                         % (rgb[0], rgb[1], rgb[2], W, H))
        im.save(p)
        return p.replace("\\", "/")
    except Exception:  # noqa: BLE001
        return None


def image_tone(path):
    """衣服主色：取画面中部 40%×35% 区域，剔除背景（近白/近灰）后的通道中位数"""
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        w, h = im.size
        im = im.crop((int(w * .30), int(h * .35), int(w * .70), int(h * .70))).resize((40, 40))
        px = list(im.getdata())
        keep = [p for p in px if min(p) < 200 and not (max(p) - min(p) < 10 and sum(p) / 3 > 150)]
        keep = keep or px
        out = []
        for ch in range(3):
            v = sorted(q[ch] for q in keep)
            out.append(v[len(v) // 2])
        return out
    except Exception:  # noqa: BLE001
        return None


def tone_dist(a, b):
    return sum((a[i] - b[i]) ** 2 for i in range(3)) ** 0.5


def hero_color(mm, plan, sm):
    """吊牌「颜色」= **主图1 的实物色**（裤子 `tag_color` 同口径）

    原来直接取飞书颜色列第一项，遇到「首色 ≠ 主图1 颜色」就自相矛盾
    （3015：颜色列首色「订杏」，主图1 是咖啡）。这里按主图1 实拍色找最接近的登记色名。
    """
    hero = mm.get("主图1") or mm.get("白底")
    if not hero:
        return plan["colors"][0] if plan["colors"] else ""
    t = image_tone(hero)
    if not t:
        return plan["colors"][0] if plan["colors"] else ""
    best, bd = None, None
    for c in plan["colors"]:
        if "加绒" in c:
            continue
        p = sm.get(c) or sm.get(re.sub(r"加绒$", "", c))
        tt = image_tone(p) if p else None
        if not tt:
            continue
        d = tone_dist(t, tt)
        if bd is None or d < bd:
            best, bd = c, d
    if best and plan["colors"] and best != plan["colors"][0]:
        plan["warnings"].append(
            "吊牌颜色按主图1 实物取「%s」（飞书首色是「%s」）"
            % (best, plan["colors"][0]))
    return best or plan["colors"][0]


def ps_person_green(path):
    """**裤子的测量法**（E53.7）：PS「选择主体」AI 分割 + 身高 40%–62% 分 8 条与选区求交
    + 鲁棒取最宽处 → 返回 (整人左缘, 整人右缘, 绿线左缘, 绿线右缘)，均归一化。

    直接复用裤子的 `ps_bbox` 模块（缓存 `bbox_cache/<md5>.json`，按源文件 mtime 失效）。
    """
    try:
        import ps_bbox
        from PIL import Image
        w, h = Image.open(path).size
        m = ps_bbox.measure(path, w, h)
        if not m:                                   # 无缓存 → 现量一次（一个 PS 会话）
            ps_bbox.warm([(path, w, h)], verbose=True)
            m = ps_bbox.measure(path, w, h)
        if not m:
            return None
        pl, pr = m["person"]
        gl, gr = m["pants"]
        return (pl / float(w), pr / float(w), gl / float(w), gr / float(w))
    except Exception as exc:  # noqa: BLE001
        print("   ! 主体选择不可用（%r）→ 退回色差法" % (exc,))
        return None


def scene_measure(path, thr=38, x_min=0.0):
    """量模特素材：返回 (整人 bbox 归一化, 绿线左缘归一化)

    上衣沿用裤子的口径（E53.7 / T11）：
      · **绿线** = 中段躯干左缘（身高 40%–62% 分 8 条求交后鲁棒取最宽）→ **位移唯一依据**
      · **红线** = 整人 bbox（含袖/手/帽）→ 仅参考，不参与位移
    识别优先 PS「选择主体」；PS 不可用时退回「与墙色差」法（仅兜底，精度差，会打提示）。
    """
    got = ps_person_green(path)
    if got:
        pl, pr, gl, gr = got
        bb = (pl, 0.0, pr, 1.0)
        print("   主体选择：整人 %.3f–%.3f ｜ 绿线 %.3f–%.3f（袖手外扩 %.3f）"
              % (pl, pr, gl, gr, pl - gl))
        return bb, gl, gr
    # ---- 兜底：与墙色差法（PS 不可用）
    try:
        from PIL import Image
        N = 240
        im = Image.open(path).convert("RGB").resize((N, N))
        px = im.load()
        corners = [px[0, 0], px[N - 1, 0], px[0, N - 1], px[N - 1, N - 1]]
        bg = [sorted(c[i] for c in corners)[2] for i in range(3)]
        x0i = int(round(x_min * N))
        rows = {}
        for y in range(N):
            xs = [x for x in range(x0i, N)
                  if abs(px[x, y][0] - bg[0]) + abs(px[x, y][1] - bg[1])
                  + abs(px[x, y][2] - bg[2]) > thr * 3]
            if xs:
                rows[y] = xs
        if not rows:
            return None, None, None
        ys = list(rows)
        y0, y1 = min(ys), max(ys)
        xs_all = [x for v in rows.values() for x in v]
        bbox = (min(xs_all) / float(N), y0 / float(N),
                max(xs_all) / float(N), y1 / float(N))
        a = int(y0 + (y1 - y0) * 0.40)
        b = max(a + 1, int(y0 + (y1 - y0) * 0.62))
        lefts = sorted(min(rows[y]) for y in range(a, b + 1) if y in rows)
        if not lefts:
            return bbox, None, None
        lefts = lefts[int(len(lefts) * 0.1): max(1, int(len(lefts) * 0.9))]
        g = lefts[len(lefts) // 2] / float(N)
        return bbox, g, g
    except Exception:  # noqa: BLE001
        return None, None, None


def scene_bbox(path, thr=38):
    """兼容旧调用：只要整人 bbox（红线口径）"""
    r = scene_measure(path, thr)
    return r[0] if r else None


def template_person_left(key):
    """量**模板 JPG** 里人物的左缘（只扫右 60% 区域，避开模板自带的标题字）

    上衣版「参考线」：裤子用红绿线的位置做基准，上衣就用模板里人物的实际位置做基准。
    """
    rec = IDX.get(key) or {}
    jpg = os.path.splitext(rec.get("master") or "")[0] + ".jpg"
    if not os.path.exists(jpg):
        return None
    try:
        from PIL import Image
        im = Image.open(jpg).convert("RGB")
        W, H = im.size
        band = im.crop((int(W * 0.30), 0, W, H)).resize((160, 160))
        px = list(band.getdata())
        w2 = h2 = 160
        corners = [px[0], px[w2 - 1], px[(h2 - 1) * w2], px[h2 * w2 - 1]]
        bg = [sorted(c[i] for c in corners)[len(corners) // 2] for i in range(3)]
        xs = []
        for y in range(h2):
            row = y * w2
            for x in range(w2):
                r, g, b = px[row + x]
                if abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2]) > 90:
                    xs.append(x)
        if not xs:
            return None
        return 0.30 + (min(xs) / float(w2)) * 0.70
    except Exception:  # noqa: BLE001
        return None


def is_white_flat(path):
    """四角接近纯白 → 平铺白底素材（用于 A 方案 contain 判定）。"""
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        w, h = im.size
        k = max(4, min(w, h) // 20)
        for b in ((0, 0, k, k), (w - k, 0, w, k), (0, h - k, k, h), (w - k, h - k, w, h)):
            if min(im.crop(b).resize((1, 1), Image.BILINEAR).getpixel((0, 0))) < 235:
                return False
        return True
    except Exception:  # noqa: BLE001
        return False


def frame_offx(path, box, thr=34):
    """cover 进窗口时，把「素材内容中心」对到窗口中心（只移动、不缩放）。

    2026-11-21（8803 实测）：平台给的素材常是 1:1 特写、衣身顶到画面左边（左 margin 0），
    窗口（视频图2 863/750、视频图3 598/659、视频图4 355/479）按居中 cover 会把袖子切掉。
    这里只算 P.off_x：内容中心差多少移多少，上限 = 铺满后左右各有的余量（不会露白）。
    移动属「窗口内等比缩放和移动」，不构成预裁（E109 仍成立）。
    """
    try:
        from PIL import Image, ImageChops
        import statistics
        im = Image.open(path).convert("RGB")
        iw, ih = im.size
        bw, bh = box[2] - box[0], box[3] - box[1]
        if bw <= 1 or bh <= 1 or not iw or not ih:
            return 0
        k = max(bw / float(iw), bh / float(ih))       # cover 系数
        nw = iw * k
        cs = max(8, min(iw, ih) // 16)
        px = []
        for bx, by in ((0, 0), (iw - cs, 0), (0, ih - cs), (iw - cs, ih - cs)):
            px += list(im.crop((bx, by, bx + cs, by + cs)).getdata())
        bgc = tuple(int(statistics.median([p[i] for p in px])) for i in range(3))
        mask = ImageChops.difference(im, Image.new("RGB", im.size, bgc)).convert("L").point(
            lambda v: 255 if v > thr else 0)
        g = 128
        m2 = mask.resize((g, g), Image.BILINEAR).point(lambda v: 255 if v > 40 else 0)
        bb = m2.getbbox()
        if not bb:
            return 0
        x0 = bb[0] / float(g) * iw * k
        x1 = bb[2] / float(g) * iw * k
        base_left = (bw - nw) / 2.0                  # fitSO 居中后图片左缘（相对窗口）
        c_center = base_left + (x0 + x1) / 2.0
        off = bw / 2.0 - c_center
        lim = max(0.0, (nw - bw) / 2.0)               # 同 fitSO 的对称夹取
        return round(max(-lim, min(lim, off)), 2)
    except Exception:  # noqa: BLE001
        return 0


def dark_bar_top(key, min_cov=0.35, dark=130, min_h=12):
    """底部**偏黑色组件**（深色信息条/黑底板）的顶边 y（母版坐标）。

    2026-12-11 厅长（上衣视频图2）：素材上边缘贴画幅顶、**下边缘贴这个组件的顶边**、左右居中。
    判据走**像素**（母版预览 JPG 从底部往上扫）：连续行「深色像素覆盖率 ≥30%」的最上一行。
    比按层名猜（信息底板/蓝色底板…）稳 —— S01/S06 的层名并不带这些词。
    返回 None 表示没找到（调用方退回整幅 cover）。
    """
    rec = IDX.get(key) or {}
    ch = int((rec.get("canvas") or [750, 1000])[1])
    # 2026-12-11 厅长（1000142，对比手改版定稿）：S01 视频图2 的深色底板顶边 = **863**
    # （手改版素材下边缘 862、组件黑线 868）。母版预览里示例图的黑裤子与底板亮度太接近，
    # 像素法在 769 / 941 / 977 之间摇摆 → 这里对已知模板**用常量钉死**，像素法只兜未知模板。
    _known = {"S01": 863}
    # key 可能是 T_S01_3比4 / S01_3比4 / S01 —— 统一取出 S 编号
    _kk = str(key).lstrip("T_")
    _sid0 = _kk.split("_")[0] if "_" in _kk else _kk
    if _sid0 in _known:
        _v = _known[_sid0]
        if 0 < _v < ch:
            return _v
    jpg = ""
    # 母版路径以 **spec** 为准（top_index.json 里的 master 是旧机器路径，已失效）
    try:
        # 视频图2 的模板在 `masters_top/视频图2/<S01>.jpg`（与主图1 的 S01_3比4.psd 不是同一张）
        _sid = str(key).split("_")[1] if "_" in str(key) else str(key)
        _cands = []
        for _root in (str(suite.appconfig.get("paths.masters_top") or ""), str(MASTERS or "")):
            if _root:
                _cands.append(os.path.join(_root, "视频图2", "%s.jpg" % _sid))
        _sp = os.path.join(HERE, "specs", "%s.json" % str(key).lstrip("T_"))
        if os.path.exists(_sp):
            with open(_sp, encoding="utf-8", errors="replace") as _f:
                _mp = str(json.load(_f).get("master") or "")
            if _mp:
                _cands.append(os.path.splitext(_mp)[0] + ".jpg")
        if rec.get("master"):
            _cands.append(os.path.splitext(str(rec.get("master")))[0] + ".jpg")
        jpg = next((p for p in _cands if p and os.path.exists(p)), "")
    except Exception:      # noqa: BLE001
        jpg = ""
    if not jpg or not os.path.exists(jpg):
        b = bar_top(key)
        return b
    try:
        from PIL import Image as _PI
        import numpy as _np
        im = _PI.open(jpg).convert("RGB")
        if im.height != ch:
            im = im.resize((int(round(im.width * ch / float(im.height))), ch))
        a = _np.asarray(im).astype(int)
        H = a.shape[0]
        top = None
        gap = 0                      # 允许中间断开几行（深色条里夹着白色圆角框/文字）
        for y in range(H - 1, -1, -1):
            row = a[y]
            cov = float((row.mean(axis=1) < dark).mean())
            if cov >= min_cov:
                top = y
                gap = 0
            else:
                gap += 1
                # 2026-12-11 厅长（1000142「下边又没顶边」）：原来允许断 28 行，会把模特深色裤子
                # 连成一串 → 顶边算到 769（裤腿位置），真组件在 939。收紧到 3 行，
                # 只容忍黑条内部的细缝/描边。
                if gap > 4:
                    break
        # 2026-12-11 厅长（1000142，对比手改版后定稿）：
        #   厅长版素材下边缘 ≈ **862**、组件黑线 y=868 → 组件顶边 **863**。
        #   判据用「深色(亮度<130)覆盖率 ≥35%」：既能认到 863 那块深灰底板，
        #   又不会一路滑到 977 的纯黑条（那样素材会多铺 115px、盖掉底板）。
        #   0.55/105 会得 977（太深），0.30/105 会得 769（模特黑裤子，太高）。
        if top is None:
            return bar_top(key)
        if H - top < min_h:            # 太薄（比如1px分隔线）→ 当没有
            return bar_top(key)
        return top
    except Exception:      # noqa: BLE001
        return bar_top(key)


def bar_top(key):
    """母版底部「整幅压底组件」（蓝条/深灰信息底板）的顶边 y（母版坐标）

    判据：图层底边贴画布底（≥ H−2）且高度 > 20 → 视作底部条。
    视频图2 的照片层底边要对齐到这里（用户 2026-11-05）。
    """
    rec = IDX.get(key) or {}
    ch = float((rec.get("canvas") or [750, 1000])[1])
    for l in spec_layers(key):
        nm = l["path"].split("/")[-1]
        if not any(k in nm for k in ("信息底板", "蓝色底板", "底色底板", "底部色块")):
            continue
        b = l.get("bounds") or []
        if len(b) == 4 and (b[3] - b[1]) > 20 and b[3] >= ch - 2:
            return b[1]
    return None


def content_side(key):
    """母版的内容块在左还是在右（文字层 + 小图窗的中心点计数）

    · `left`  —— S05 一类：文字/小图在左，人物让开左边
    · `right` —— S03 一类：文字/小图在右，人物让开右边（方向相反）
    """
    rec = IDX.get(key) or {}
    cw = float((rec.get("canvas") or [800, 800])[0])
    ch = float((rec.get("canvas") or [800, 800])[1])
    # 文字整体压在底部（S06 一类）→ bottom：主体只占上方，底部留给文案（2026-11-05）
    ys = []
    for t in rec.get("texts") or []:
        b = t.get("box") or []
        if len(b) == 4 and b[3] > 0:
            ys.append((b[1] + b[3]) / 2.0)
    if ys and sum(ys) / len(ys) > ch * 0.72:
        return "bottom"
    left = right = 0
    for t in list(rec.get("texts") or []) + list(rec.get("windows") or []):
        b = t.get("box") or []
        if len(b) != 4:
            continue
        if (b[0] + b[2]) / 2.0 < cw * 0.5:
            left += 1
        else:
            right += 1
    return "right" if right > left else "left"


def layout_left(key):
    """该母版「右侧内容」的左缘比例（文字层 + 小图窗取最小）——内容在右的母版让位用"""
    rec = IDX.get(key) or {}
    cw = float((rec.get("canvas") or [800, 800])[0])
    lefts = []
    for t in list(rec.get("texts") or []) + list(rec.get("windows") or []):
        b = t.get("box") or []
        if len(b) == 4 and b[0] > cw * 0.55:
            lefts.append(b[0] / cw)
    return min(lefts) if lefts else 1.0


def layout_right(key):
    """该母版「左侧内容」的右缘比例（文字层 + 小图窗取最大）——上衣要让开的就是它"""
    rec = IDX.get(key) or {}
    cw = float((rec.get("canvas") or [800, 800])[0])
    rights = []
    for t in rec.get("texts") or []:
        b = t.get("box") or []
        if len(b) == 4 and b[2] < cw * 0.6:
            rights.append(b[2] / cw)
    for w in rec.get("windows") or []:
        b = w.get("box") or []
        if len(b) == 4 and b[2] < cw * 0.6:
            rights.append(b[2] / cw)
    return max(rights) if rights else 0.0


# 各图可**独立**追加的固定右移（单位 = 成品像素，2026-11-05 用户：
# 「上衣的主图1、视频图1、长图的黄框间距可以不同。只修改主图1，让主图1的服装向右移动30像素」）
# → 三张的间隙不再强求一致，这里按图给死增量，不影响其它两张。
# 键 = (款号, 图名)；**按款限定**，否则其它款会跟着多移（3015 曾误吃 832 的 +30）
# T22（2026-11-05 用户）：主图1 基础位移算出后，沿让位方向再追加 30 **成品像素**；
# 按款例外写进 EXTRA_RIGHT_PX（同样成品像素，覆盖默认值，不叠加）
MAIN_EXTRA_PX = 30
EXTRA_RIGHT_PX = {}

# 主图1 大图**强制用「已选模特大图」**的款号（2026-11-05 用户：「3015 中主图1 的大图底图用错」）
# 这些款即使是平铺版式母版（S01/S03），也把 `主图素材/主图1` 当大图整幅 cover，而不是用 `白底.jpg`。
HERO_MODEL_STYLES = {"3015"}

# 更细粒度：只对 **(款号, 主图1模板)** 这一组合强制用「已选模特大图」。
# 2026-11-05 用户返修：「S01_832 中主图1 的素材用错了，修改，只修改这一个」
# （832 的 S05 本来就走模特大图，其它模板套不受影响）
HERO_MODEL_TPLS = {("832", "S01")}

# 槽位名命中这些词 = 图片类槽位（模特/小图/细节），没素材时必须隐藏；
# 不命中的（如「蓝绿渐变说明底」）是装饰组件，属母版版式，无素材也保留（2026-11-05）
SLOT_IS_PIC = re.compile(r"(模特|小图|领口|袖口|口袋|后领)")


# T27（2026-11-06 用户：「将这个规则复制一份加入到上衣规则中」）：**任何左右位移，
# 衣身（肩线→下摆）都必须距画布左右边缘 ≥ 该产出的安全边** —— 两条并行、冲突取更小。
# 与裤子 E161 同源同值；量的对象是衣身，不是裤子。
SAFE_EDGE_PX = 30
SAFE_EDGE_BY_LABEL = {
    "主图1": 80,
    "视频图1": 50,
    "视频图2": 50,
    "视频图3": 50,
    "长图": 20,
}


# 空模板（白底图）的**固定左右留白**（成品像素，2026-11-06 用户：「按照上面这组数据固定住」）
# 来源：空模板_5616 实测 主图1 214 / 视频图1 67 / 长图 40 —— 以后所有白底空模板都按这组固定值
FLAT_PAD_BY_LABEL = {
    "主图1": 214,
    "视频图1": 67,
    "长图": 40,
}


def flat_pad_for(label=""):
    """空模板该产出的固定左右留白（像素）；未登记回落安全边。"""
    s_ = str(label or "")
    for k, v in FLAT_PAD_BY_LABEL.items():
        if s_.startswith(k):
            return v
    return safe_edge_for(label)


def blank_pad_box(src, W, H, pad):
    """空模板「原图入册 + 固定留白」：算出智能对象的 box（画布坐标）与缩放比。

    智能对象内容仍是**原始文件**（E109），靠 box 尺寸/位置控制显示 —— box 可以超出画布，
    超出部分被画布自然裁掉，内容因此能精确落在「左右各 pad 像素」的位置上。
    """
    from PIL import Image, ImageChops
    im = Image.open(src).convert("RGB")
    bb = ImageChops.difference(
        im, Image.new("RGB", im.size, (255, 255, 255))).convert("L").point(
        lambda v: 255 if v > 10 else 0).getbbox() or (0, 0, im.width, im.height)
    cw, ch = bb[2] - bb[0], bb[3] - bb[1]
    k = (W - 2 * pad) / float(cw)
    if ch * k > H:                       # 内容过高 → 按高缩（留白变大）
        k = H / float(ch)
    dw, dh = im.width * k, im.height * k
    x0 = pad - bb[0] * k
    y0 = (H - ch * k) / 2.0 - bb[1] * k
    return [x0, y0, x0 + dw, y0 + dh]


def fit_blank_pad(src, W, H, pad, tag):
    """空模板专用：把素材裁到内容 bbox 后，按「左右各留 pad 像素」精确合成到 W×H 白底。

    为什么不用 contain 框：contain 的实际留白取决于素材自带白边/内容占比，同一个 pad 出来的
    留白会漂（5616 实测 pad=214 出来 336）。这里直接把内容缩到 `W-2pad` 宽再居中贴，
    留白一像素不差；只有内容过高（缩到该宽度会高出画布）时才退化为按高缩，留白变大并打日志。
    """
    try:
        from PIL import Image, ImageChops
        im = Image.open(src).convert("RGB")
        bb = ImageChops.difference(
            im, Image.new("RGB", im.size, (255, 255, 255))).convert("L").point(
            lambda v: 255 if v > 10 else 0).getbbox()
        if not bb:
            return src
        im2 = im.crop(bb)
        tw = max(1, W - 2 * pad)
        k = min(tw / float(im2.width), H / float(im2.height))
        nw, nh = max(1, int(round(im2.width * k))), max(1, int(round(im2.height * k)))
        out = Image.new("RGB", (W, H), (255, 255, 255))
        out.paste(im2.resize((nw, nh), Image.LANCZOS), ((W - nw) // 2, (H - nh) // 2))
        d = os.path.join(HERE, "_top_tmp")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "%s_blankpad_%dx%d.png" % (tag, W, H))
        out.save(path)
        real = (W - nw) // 2
        if real != pad:
            print("   空模板 %s：内容过高 → 左右留白 %d（目标 %d，按高缩）" % (tag, real, pad))
        return path.replace("\\", "/")
    except Exception:  # noqa: BLE001
        return src


def fit_blank_bottom(src, W, H, tag):
    """空模板 · 实景/特写素材：**按宽缩放 → 底边对齐 → 上边用同源墙色补满**。

    2026-11-21 11:31 厅长口径（8803）：
      「主图1用空模板，下边对齐，上边修复白边，截图时不要把服装截没有」
    · 按宽缩放 = 服装完整（不裁两侧）；底边贴画布底 = 下边对齐；
    · 上方差额不用白边，取素材顶部**纯墙区域**（内容 bbox 以上）垂直延展补满；
    · 只做同源像素拉伸/羽化，不合成假背景（A7 / T24）。
    """
    try:
        from PIL import Image, ImageChops, ImageFilter
        import statistics
        im = Image.open(src).convert("RGB")
        sw, sh = im.size
        k = W / float(sw)
        nw, nh = W, max(1, int(round(sh * k)))
        scaled = im.resize((nw, nh), Image.LANCZOS)
        gap = H - nh
        out = Image.new("RGB", (W, H), (255, 255, 255))
        if gap <= 0:
            # 按宽缩放就高出画布 → 改为按高缩（宁可两侧留白也不裁服装），再居中
            k2 = H / float(sh)
            nw2, nh2 = max(1, int(round(sw * k2))), H
            out.paste(im.resize((nw2, nh2), Image.LANCZOS), ((W - nw2) // 2, 0))
            print("   空模板 %s：按宽缩放会高出画布 → 按高缩（服装完整优先）" % tag)
        else:
            # 量素材内容 bbox（四角中位色差）：用于上缘取墙 + 水平居中
            cs = max(8, min(sw, sh) // 16)
            px = []
            for bx, by in ((0, 0), (sw - cs, 0), (0, sh - cs), (sw - cs, sh - cs)):
                px += list(im.crop((bx, by, bx + cs, by + cs)).getdata())
            bgc = tuple(int(statistics.median([p[i] for p in px])) for i in range(3))
            mask = ImageChops.difference(im, Image.new("RGB", im.size, bgc)).convert("L").point(
                lambda v: 255 if v > 34 else 0)
            g = 128
            bb = mask.resize((g, g), Image.BILINEAR).point(lambda v: 255 if v > 40 else 0).getbbox()
            ctop = int(bb[1] / float(g) * sh) if bb else sh
            # 2026-11-21：服装在画布内**水平居中**（原素材左重右空 → 直接贴左会 8px 贴边）
            dx = 0
            if bb:
                cx0 = bb[0] / float(g) * nw
                cx1 = bb[2] / float(g) * nw
                dx = int(round((W - (cx1 - cx0)) / 2.0 - cx0))
                # 缺口只能取**对侧纯墙**：右移量 ≤ 右侧墙宽，左移量 ≤ 左侧墙宽（各留 2px 余量）
                if dx > 0:
                    dx = min(dx, max(0, int(W - cx1) - 2))
                elif dx < 0:
                    dx = max(dx, -max(0, int(cx0) - 2))
            body = Image.new("RGB", (W, nh), bgc)
            body.paste(scaled, (dx, 0))
            # 左/右缺口用**对侧纯墙**镜像补（缺口 > 0 时，对侧余量必须够，够不到就缩 dx）
            if dx > 0:
                body.paste(scaled.crop((W - dx, 0, W, nh)).transpose(Image.FLIP_LEFT_RIGHT), (0, 0))
            elif dx < 0:
                body.paste(scaled.crop((0, 0, -dx, nh)).transpose(Image.FLIP_LEFT_RIGHT), (W + dx, 0))
            strip_h = max(6, min(int(nh * 0.06), max(6, int(ctop * k) - 6), gap))
            # 2026-11-21：改用**向上镜像拼接**（不是把几行拉伸）——接缝行与照片顶行同一行，
            # 天然连续；木纹按原尺度延续，不会拉成长条。
            block = body.crop((0, 0, W, max(6, min(strip_h, gap))))
            bh = block.size[1]
            fill = Image.new("RGB", (W, gap))
            y, flip = gap, False
            while y > 0:
                h = min(bh, y)
                piece = block.transpose(Image.FLIP_TOP_BOTTOM) if flip else block
                fill.paste(piece.crop((0, bh - h, W, bh)), (0, y - h))
                y -= h
                flip = not flip
            out.paste(fill, (0, 0))
            out.paste(body, (0, gap))
            # 2026-11-21：接缝不再用高斯模糊（会压出一条暗带），改为**亮度线性过渡**：
            # 补墙最后 band 行按权重把均值从填充墙色渐变到照片首行，纹理不动、无台阶。
            try:
                from PIL import ImageStat
                band = min(60, gap)
                above = out.crop((0, gap - 1, W, gap))
                below = out.crop((0, gap, W, gap + 1))
                fa = ImageStat.Stat(above).mean
                fb = ImageStat.Stat(below).mean
                delta = [fb[i] - fa[i] for i in range(3)]
                if any(abs(v) > 0.5 for v in delta):
                    rows = []
                    for i in range(band):
                        wgt = (i + 1) / float(band)
                        rows.append(tuple(max(0, min(255, int(round(abs(delta[k]) * wgt))))
                                          for k in range(3)))
                    grad = Image.new("RGB", (1, band))
                    grad.putdata(rows)
                    patch = out.crop((0, gap - band, W, gap))
                    gimg = grad.resize((W, band), Image.NEAREST)
                    # ImageChops.add 不吃负数：变暗走 subtract，变亮走 add
                    fixed = (ImageChops.subtract(patch, gimg)
                             if sum(delta) < 0 else ImageChops.add(patch, gimg))
                    out.paste(fixed, (0, gap - band))
            except Exception:  # noqa: BLE001
                pass
            print("   空模板 %s：按宽缩放 %dx%d → 底边对齐，上方补墙 %dpx（源顶墙 %dpx 延展）"
                  % (tag, nw, nh, gap, strip_h))
        d = os.path.join(HERE, "_top_tmp")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "%s_blankpad_%dx%d.png" % (tag, W, H))
        out.save(path)
        return path.replace("\\", "/")
    except Exception as exc:  # noqa: BLE001
        print("   空模板 %s：底边对齐合成失败 %r" % (tag, exc))
        return src


def safe_edge_for(label=""):
    """该产出允许的最小边距（像素）。未登记用默认 30。"""
    s_ = str(label or "")
    for k, v in SAFE_EDGE_BY_LABEL.items():
        if s_.startswith(k):
            return v
    return SAFE_EDGE_PX


def frame_hero(src, W, H, want_left, tag, gap=0.0375, extra=0, side="left", label=""):
    """上衣版位移：**按绿线平移 + 缺口镜像补背景**（照裤子 E53.7 / T11）

    · 绿线 = 人物中段躯干缘（位移唯一依据）；红线（整人 bbox）只作参考
    · `side="left"`（内容在左，如 S05）：绿线**左缘** ≥ 内容右缘 + pad → **右移**、左侧补墙
    · `side="right"`（内容在右，如 S03）：绿线**右缘** ≤ 内容左缘 − pad → **左移**、右侧补墙
    · **禁止**压缩/裁小人物（裤子 B8 / E15.2）：只平移，不缩放
    """
    try:
        from PIL import Image
        r = scene_measure(src)
        if not r or r[1] is None:
            return src, None
        bb, green, green_r = r
        green_r = green if green_r is None else green_r
        im0 = Image.open(src).convert("RGB")
        w, h = im0.size
        k = max(W / float(w), H / float(h))          # cover
        cw, ch = int(round(w * k)), int(round(h * k))
        base = im0.resize((cw, ch), Image.LANCZOS)
        off_x, off_y = (cw - W) // 2, (ch - H) // 2
        A = base.crop((off_x, off_y, off_x + W, off_y + H))
        dst = os.path.join(HERE, "_top_tmp", "%s_hero_%dx%d.png" % (tag, W, H))
        os.makedirs(os.path.dirname(dst), exist_ok=True)

        _edge = safe_edge_for(label)
        if side == "right":
            # 内容在右：绿线右缘让开，人物左移，右侧镜像补墙
            gr_px = green_r * w * k - off_x
            target = (want_left - gap) * W
            need = max(0.0, gr_px - target) + extra
            if need <= 0.5:
                A.save(dst)
                print("   量绿线右缘 %.3f → 目标 %.3f（画布 %dpx）：已让开 %dpx，静止%s"
                      % (green_r, green_r, int(target), int(-need),
                         "（含追加 %dpx）" % extra if extra else ""))
                return dst.replace("\\", "/"), green_r
            _cap_l = max(0.0, (bb[0] * w * k - off_x) - _edge)   # T27：衣身左缘 ≥ 安全边
            _raw = min(need, W * 0.45)
            shift = int(round(min(_raw, _cap_l)))
            if shift < int(round(_raw)) - 0:
                print("   · T27 位移夹取：%d → %d（%s 衣身左缘保留 %dpx）"
                      % (int(round(_raw)), shift, label or "本图", _edge))
            B = Image.new("RGB", (W, H))
            B.paste(A.crop((shift, 0, W, H)), (0, 0))
            strip = A.crop((max(0, W - shift), 0, W, H)).transpose(Image.FLIP_LEFT_RIGHT)
            B.paste(strip.resize((shift, H), Image.LANCZOS), (W - shift, 0))
            B.save(dst)
            got = (gr_px - shift) / float(W)
            print("   量绿线右缘 %.3f → 目标 %.3f（画布 %dpx）：左移 %dpx%s，右侧镜像补墙"
                  % (green_r, got, int(target), shift,
                     "（含追加 %dpx）" % extra if extra else ""))
            return dst.replace("\\", "/"), got

        green_px = green * w * k - off_x             # 绿线在 A 上的横坐标
        target = (want_left + gap) * W
        need = max(0.0, target - green_px) + extra   # 让开量取 ≥0，再叠追加量
        if need <= 0.5:
            A.save(dst)
            print("   量绿线 %.3f → 目标 %.3f（画布 %dpx）：已让开 %dpx，静止%s"
                  % (green, green, int(target), int(-need),
                     "（含追加 %dpx）" % extra if extra else ""))
            return dst.replace("\\", "/"), green

        _cap_r = max(0.0, (W - _edge) - (bb[2] * w * k - off_x))   # T27：衣身右缘 ≥ 安全边
        _raw = min(need, W * 0.45)
        shift = int(round(min(_raw, _cap_r)))
        if shift < int(round(_raw)):
            print("   · T27 位移夹取：%d → %d（%s 衣身右缘保留 %dpx）"
                  % (int(round(_raw)), shift, label or "本图", _edge))
        if shift <= 0:
            # 2026-11-21：T27 夹到 0 时不再走镜像（原来 crop 宽 0 → resize 报错，被吞成「量绿线失败」）
            A.save(dst)
            print("   量绿线 %.3f → 目标 %.3f（画布 %dpx）：已顶安全边 %dpx，静止不位移"
                  % (green, green, int(target), _edge))
            return dst.replace("\\", "/"), green
        B = Image.new("RGB", (W, H))
        B.paste(A.crop((0, 0, W - shift, H)), (shift, 0))
        strip = A.crop((0, 0, max(6, shift), H)).transpose(Image.FLIP_LEFT_RIGHT)
        B.paste(strip.resize((shift, H), Image.LANCZOS), (0, 0))
        B.save(dst)
        got = (green_px + shift) / float(W)
        print("   量绿线 %.3f → 目标 %.3f（画布 %dpx）：右移 %dpx%s，左侧镜像补墙"
              % (green, got, int(target), shift,
                 "（含追加 %dpx）" % extra if extra else ""))
        return dst.replace("\\", "/"), got
    except Exception as exc:  # noqa: BLE001
        print("   量绿线失败：%r" % (exc,))
        return src, None


def trim_white_pil(src, tag):
    """裁掉白底四周纯白余量（留 3% 边距）；PIL 版，不依赖 numpy（本机 PS 解释器没有）"""
    try:
        from PIL import Image, ImageChops
        im = Image.open(src).convert("RGB")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        mask = ImageChops.difference(im, bg).convert("L").point(lambda v: 255 if v > 12 else 0)
        bb = mask.getbbox()
        if not bb:
            return src
        W, H = im.size
        px, py = int((bb[2] - bb[0]) * .03), int((bb[3] - bb[1]) * .03)
        box = (max(0, bb[0] - px), max(0, bb[1] - py),
               min(W, bb[2] + px), min(H, bb[3] + py))
        if box[2] - box[0] >= W * .98 and box[3] - box[1] >= H * .98:
            return src
        os.makedirs(os.path.join(HERE, "_top_tmp"), exist_ok=True)
        out = os.path.join(HERE, "_top_tmp", "%s_trim.png" % tag)
        im.crop(box).save(out)
        print("   裁白边 %s %dx%d → %dx%d" % (os.path.basename(src), W, H,
                                              box[2] - box[0], box[3] - box[1]))
        return out.replace("\\", "/")
    except Exception:  # noqa: BLE001
        return src


def extend_edge(jpg, px=4):
    """把画布四边各 px 行/列用紧邻的内容延展铺满（T21）

    视频图4 的格子图片层在「配色NN_固定显示窗口」组内、带矩形蒙版 —— 把 box 外扩也没用，
    素材仍被蒙版裁在格子里，画布四周那 4px 模板黑框露出来。导出后按内容边沿延展盖上，
    不裁商品、不动母版。
    """
    try:
        from PIL import Image
        im = Image.open(jpg).convert("RGB")
        W, H = im.size
        if px <= 0 or min(W, H) <= px * 2:
            return False
        out = im.copy()
        out.paste(im.crop((0, px, W, px + 1)).resize((W, px), Image.NEAREST), (0, 0))
        out.paste(im.crop((0, H - px - 1, W, H - px)).resize((W, px), Image.NEAREST), (0, H - px))
        # 左右取「已经跳过黑框」的第 px 列（x=px / W-px-1）作为源，再延展到边上
        ih2 = H - px * 2
        strip_l = out.crop((px, px, px + 1, H - px)).resize((px, ih2), Image.NEAREST)
        strip_r = out.crop((W - px - 1, px, W - px, H - px)).resize((px, ih2), Image.NEAREST)
        out.paste(strip_l, (0, px))
        out.paste(strip_r, (W - px, px))
        # 四角补齐
        out.paste(out.crop((px, px, px + 1, px + 1)).resize((px, px), Image.NEAREST), (0, 0))
        out.paste(out.crop((W - px - 1, px, W - px, px + 1)).resize((px, px), Image.NEAREST), (W - px, 0))
        out.paste(out.crop((px, H - px - 1, px + 1, H - px)).resize((px, px), Image.NEAREST), (0, H - px))
        out.paste(out.crop((W - px - 1, H - px - 1, W - px, H - px)).resize((px, px), Image.NEAREST), (W - px, H - px))
        out.save(jpg, quality=95)
        return True
    except Exception:  # noqa: BLE001
        return False


def v3_window_img(src, tag, box=(65, 150, 685, 880), W=750, H=1000):
    """把素材做成「白底 + 中间矩形人像窗」整幅图（T19.2）

    S02 类「整幅商品」模板套真人照时，直接 cover 会让头顶压住英文副标题；
    这里按 S01 的窗口观感合成：窗内 cover 贴顶（保头），窗外纯白，窗沿 1px 浅灰描边。
    """
    try:
        from PIL import Image, ImageDraw
        d = os.path.join(HERE, "_top_tmp")
        os.makedirs(d, exist_ok=True)
        out = os.path.join(d, "%s_s02win.png" % tag)
        x0, y0, x1, y1 = box
        bw, bh = x1 - x0, y1 - y0
        im = Image.open(src).convert("RGB")
        k = max(bw / float(im.width), bh / float(im.height))
        nw, nh = max(1, int(round(im.width * k))), max(1, int(round(im.height * k)))
        im2 = im.resize((nw, nh), Image.LANCZOS)
        left = max(0, (nw - bw) // 2)
        im2 = im2.crop((left, 0, left + bw, bh))
        canvas = Image.new("RGB", (W, H), (255, 255, 255))
        canvas.paste(im2, (x0, y0))
        ImageDraw.Draw(canvas).rectangle([x0 - 1, y0 - 1, x1, y1],
                                         outline=(214, 214, 214), width=1)
        canvas.save(out)
        return out.replace("\\", "/")
    except Exception:  # noqa: BLE001
        return src


def garment_for(plan, src_white):
    """主图1/视频图1/长图 的主体素材：白底已是纯白 → 裁白边后直接用；否则抠图拿 alpha 版"""
    tag = "%s_%s" % (plan["num"], plan["style"])
    if corner_white(src_white):
        return trim_white_pil(src_white, tag)
    cut = cutout(src_white, tag)
    if cut:
        return cut
    plan["warnings"].append("白底非纯白且抠图不可用 → 直接用白底图（会带浅灰底块）")
    return src_white


# ---------------------------------------------------------------- plan
TOP_TPLS = ("S01", "S02", "S03", "S04", "S05", "S06", "S07")


# 2026-12-23 厅长：S01/S02/S03/S04/S05/S07 全部支持「主图文案」覆盖对应标题层。
# caps = 两行标题槽位字数 [主标题, 副标题]（S05 是英文模板，单独处理）
TITLE_SLOT_CAPS = {"S01": [2, 4], "S02": [2, 2], "S03": [2, 2],
                   "S04": [2, 4], "S07": [2, 3]}
TITLE_COPY_KEYS = {"S01": ("s01_t1", "s01_t2"), "S02": ("s02_t1", "s02_t2"),
                   "S03": ("s03_t1", "s03_t2"), "S04": ("s04_t1", "s04_t2"),
                   "S07": ("s07_t1", "s07_t2")}


def row_title_copy(tpl1, copy_title):
    """把需求里的「主图文案」拆成该模板标题层的 key（2026-12-04 厅长；2026-12-23 扩到 S01–S05/S07）。

    - S01/S04：主标题(2 字) + 副标题(4 字)；主图文案超首槽就拆，≤2 字放单行第一槽。
    - S02/S03：两行 2+2；超 2 字按 2+2 拆。
    - S07：两行 2+3；沿用 877 口径「≤4 字按单行放第 1 槽、第 2 槽隐藏」，5 字以上按 2+3 拆。
    - S05（纯英文模板）：主图文案 → 英文主标题；有换行时余下行 → 英文说明。
    """
    s = re.sub(r"\s+", "", str(copy_title or ""))
    _tp = str(tpl1 or "").upper()
    if _tp == "S05":
        raw = str(copy_title or "").strip()
        if not raw:
            return {}
        lns = [x.strip() for x in re.split(r"[\r\n]+", raw) if x.strip()]
        out = {"s05_title": lns[0]}
        if len(lns) > 1:
            out["s05_sub"] = "\n".join(lns[1:])
        return out
    if not s:
        return {}
    caps = TITLE_SLOT_CAPS.get(_tp)
    kn = TITLE_COPY_KEYS.get(_tp)
    if not caps or not kn:
        return {}
    k1, k2 = kn
    if _tp == "S07":
        if len(s) <= 4:
            return {k1: s, k2: ""}
        return {k1: s[:caps[0]], k2: s[caps[0]:]}
    if len(s) <= caps[0]:
        return {k1: s, k2: ""}
    return {k1: s[:caps[0]], k2: s[caps[0]:]}

def norm_tpl(tpl):
    """模板名归一：'blank'/'空'/'none'/'' → ''（空模板）；其余取 S0N 大写。
    2026-11-05 新增，供「模板×款号 对照批跑」按参数强制指定主图1模板。"""
    t = str(tpl or "").strip()
    if t.lower() in ("", "blank", "none", "空", "空模板", "-"):
        return ""
    t = t.upper()
    if t not in TOP_TPLS:
        raise SystemExit("未知主图1模板 %r（可选 %s / blank）" % (tpl, "/".join(TOP_TPLS)))
    return t


def build(num, src=None, out=None, tpl=None, v3tpl=None, v3img=None, all_psd=False,
          hero3_psd=False):
    """tpl=None → 用飞书「主图1模板」；tpl='blank' → 空模板；tpl='S0x' → 强制该模板（对照批跑用）"""
    rec = suite.read_feishu(str(num))
    if not rec:
        raise SystemExit("飞书里找不到需求 %s" % num)
    # 2026-12-22：网页需求字段（SKU模板/是否双拼）存在 DB → 合并进 rec（与 suite._norm 同源）
    try:
        import sqlite3 as _sq_t
        _dbp_t = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "data", "psrun.db")
        if os.path.exists(_dbp_t):
            _cx_t = _sq_t.connect(_dbp_t)
            _rx_t = _cx_t.execute("select sku_tpl, sku_pair from requirements where need=?",
                                  (str(num),)).fetchone()
            _cx_t.close()
            if _rx_t:
                rec = dict(rec)
                if str(_rx_t[0] or "").strip():
                    rec["sku_tpl"] = str(_rx_t[0]).strip()
                rec["sku_pair"] = str(_rx_t[1] or "").strip()
    except Exception:  # noqa: BLE001
        pass
    style = suite.txt(rec.get("款号")).strip()
    store = suite.txt(rec.get("档口名")).strip()
    src = src or suite.clean_src_path(suite.txt(rec.get("素材路径")))
    if not os.path.isdir(src):
        # E103：飞书「素材路径」常被 Markdown 链接化 → 用 输出根同级 输入/<档口>/<款号> 兜底
        cand = "G:/3.PS模板/AI模板/输入/%s/%s" % (store, style)
        if os.path.isdir(cand):
            print("   飞书素材路径无效（%s）→ 用 %s" % (src, cand))
            src = cand
    size = suite.txt(rec.get("输出尺寸")).split("\n")[0] or "1200×1200"
    side = int(re.findall(r"\d+", size)[0]) if re.findall(r"\d+", size) else 1200
    colors = [c.strip() for c in re.split(r"[\r\n,，、;；/\s]+", suite.txt(rec.get("颜色"))) if c.strip()]
    tpl1 = norm_tpl(tpl) if tpl is not None else suite.txt(rec.get("主图1模板")).strip()
    v3tpl = (str(v3tpl).strip().upper() if v3tpl
             else (suite.txt(rec.get("视频图3模板")).strip()
                   or DEF["categories"]["视频图3"]["default"]))
    v3_ext = v3tpl not in ("S01", "S02")
    if v3_ext:
        # 2026-12-04（1000031 整套失败）：视频图3模板填 S18（空模板）时，top_suite 只认 S01/S02，
        # 原来直接 SystemExit → 整套一个文件都不出，自动重试也死在同一行。
        # 这里不再中断：跳过 top_suite 的视频图3，交给 suite.py（它支持任意 S 模板的 _3比4）。
        print("   ! 视频图3模板 %s 不在 top_suite 支持范围（S01/S02）→ 视频图3 交 suite.py 出" % v3tpl)
    sku_fl = suite.flame_variant(suite.txt(rec.get("sku火焰组件")).strip())
    pname = (suite.txt(rec.get("品名")).strip() or "卫衣")
    fabric = suite.txt(rec.get("吊牌面料成分")).strip()

    # 2026-12-07：传 need —— 该需求已有计划就**沿用计划里的目录**（E228 ①），
    # 否则 top_suite 用老口径、suite 补跑用 E228 新建 款号-1，同一单被拆成两个目录。
    folder = suite.out_folder_for(store, style, src, need=str(num))
    out = out or ("%s/%s" % (suite.OUT_ROOT, folder))

    # 2026-12-04 厅长（1000019 主图1 文案没换）：需求里的「主图文案」优先于写死的 COPY[款号]。
    _copy = dict(COPY.get(style, {}))
    _row_t = suite.txt(rec.get("主图文案")).strip()
    _rc = row_title_copy(tpl1, _row_t)
    if _rc:
        _copy.update(_rc)
        print("   文案：主图文案「%s」→ %s 模板按槽位拆 %s（覆盖 COPY）"
              % (_row_t, tpl1, json.dumps(_rc, ensure_ascii=False)))
    elif _row_t and tpl1 not in TITLE_SLOT_CAPS:
        print("   文案：主图文案「%s」，%s 模板没有槽位映射 → 用 COPY/母版原文"
              % (_row_t, tpl1))

    # 2026-12-21 厅长（1000288 选了主图火焰组件没打开）：top_suite 之前只读 sku火焰组件，
    # 主图1/视频图1/长图 的「主图火焰组件」完全没接 → 火焰组一直是母版默认隐藏。
    _flame_want = (suite.txt(rec.get("主图火焰组件")).strip()
                   or suite.txt(rec.get("是否加火焰组件")).strip()
                   or suite.txt(rec.get("是否加火焰")).strip())
    _fo = str(os.environ.get("PSRUN_FLAME") or "").strip()
    if _fo:
        _flame_want = _fo
        print("   · 单张重出指定主图火焰组件 = %s（本次生效，不改需求）" % _fo)
    plan = {"num": str(num), "style": style, "store": store, "src": src, "out": out,
            "side": side, "colors": colors, "tpl1": tpl1, "v3tpl": v3tpl,
            "sku_flame": sku_fl, "flame": _flame_want, "pname": pname, "fabric": fabric,
            "sku_tpl": str(rec.get("sku_tpl") or "").strip(),
            "sku_pair": str(rec.get("sku_pair") or rec.get("是否双拼") or "").strip().lower()
                        in ("1", "true", "yes", "y", "是", "on", "双拼"),
            "blank": not tpl1, "steps": [], "missing": [], "warnings": [], "all_psd": all_psd,
            "issues": [], "copy": _copy, "small_texts": {}}
    # 2026-12-10 厅长：上衣也支持「小字」覆盖（和裤子同口径：{母版base: {层名: {v,vis,hide_back}}}）
    try:
        _st_raw = rec.get("小字文案") or ""
        _st_d = json.loads(_st_raw) if isinstance(_st_raw, str) else _st_raw
        if isinstance(_st_d, dict):
            plan["small_texts"] = _st_d
    except Exception:                              # noqa: BLE001
        plan["small_texts"] = {}
    if v3_ext:
        plan["warnings"].append(
            "视频图3模板 %s 不在 top_suite 支持范围（S01/S02）→ 视频图3 由 suite.py 出" % v3tpl)

    mm, w1 = map_main(src)
    vv, w2 = map_video(src)
    sm, miss = map_sku(src, colors, style)
    plan["warnings"] += w1 + w2
    if miss:
        plan["warnings"].append("SKU素材缺色：%s" % "、".join(miss))
    plan["paths"] = {"main": mm, "video": vv, "sku": sm}
    # T30 / E185（2026-11-09 厅长规定）：素材张数决定「空」还是「不全」
    def _cnt(d):
        return sum(len(v) if isinstance(v, (list, tuple)) else 1 for v in d.values())
    plan["src_images"] = _cnt(mm) + _cnt(vv) + _cnt(sm)
    plan["tag_color"] = hero_color(mm, plan, sm)
    # 主图1 配色圆点：按飞书颜色顺序 + 对应 SKU 素材取实色
    plan["dots"] = [(c, sm[c]) for c in colors if "加绒" not in c and c in sm]
    for i in range(1, 6):
        if "主图%d" % i not in mm:
            plan["missing"].append("主图素材：主图%d" % i)
    if "白底" not in mm:
        plan["missing"].append("主图素材：白底")
    for k in ("视频图2", "视频图3"):
        if k not in vv:
            plan["missing"].append("视频图素材：%s" % k)
    if len(vv.get("视频图5") or []) < 4:
        plan["missing"].append("视频图素材：视频图5 需 4 张，只有 %d 张" % len(vv.get("视频图5") or []))

    # ---- 主图1 / 视频图1 / 长图：大图 = 模特大图（E2「已选」只给这三张）
    # 模板大图本身是「模特实景」的（S05 一类，四角非白）→ 直接用模特大图整幅 cover；
    # 模板是「平铺白底」的（S01/S03 一类）→ 用白底平铺图（裁边后 contain 进版式区）。
    tpl_name = tpl1 or DEF["categories"]["主图1"]["default"]
    # T18（2026-11-05 用户定稿）：大图**一律**用「已选」= 主图素材/主图1*，与母版平铺/实景无关；
    # 母版类型只决定「怎么摆」（实景整幅 cover / 平铺按内容让位），不决定「用哪张图」。
    # 空模板例外：纯白底 + 主体 contain，塞整幅模特图就不是空模板了。
    # HERO_MODEL_STYLES / HERO_MODEL_TPLS 已降级为空集，只留作个别历史款的例外名单。
    force_model = not plan["blank"]
    # 「用哪张图」看 T18（一律已选大图「主图1*」）；
    # 「怎么摆」看素材本身：四角纯白 = 平铺白底 → contain 进版式区（整幅 cover 会把商品放大裁边）；
    # 四角非白 = 模特/实景 → 整幅 cover + 绿线让位（2026-11-05 5503/5616 实测）
    hero_raw = mm.get("主图1") or mm.get("白底")
    flat_hero = bool(hero_raw) and corner_white(hero_raw)
    scene = force_model and not flat_hero
    plan["hero_scene"] = scene
    plan["hero_flat"] = flat_hero
    if scene:
        hero = hero_raw
        plan["warnings"].append("主图1 大图用已选大图「%s」整幅 cover（T18 三张同源，模板 %s）"
                                % (os.path.basename(hero or "-"), tpl_name))
    elif plan["blank"]:
        # 空模板：一律**原图入册、不裁不抠**（2026-11-06 用户：「主图1 按原图入册直接出」）
        # 主图1 原图直出；视频图1 / 长图 在 build 循环里按固定留白合成（T27.4）
        hero = hero_raw
        plan["warnings"].append("空模板：用「%s」原图入册、不裁切"
                                % os.path.basename(hero_raw or "-"))
    else:
        # 2026-12-08 厅长：主图1 **直接替换素材**（不裁白边、不抠图、不移动），
        # 品牌字压在素材白边上。裁白边/抠图只在视频图1/长图（且仅 S17）里做。
        hero = hero_raw
        plan["warnings"].append("主图1 大图用已选大图「%s」（平铺白底素材 → contain 进版式区，模板 %s）"
                                % (os.path.basename(hero_raw or "-"), tpl_name))
        if not plan["blank"]:
            plan["warnings"].append("主图1 大图用已选大图「%s」（平铺白底素材 → contain 进版式区，模板 %s）"
                                    % (os.path.basename(hero_raw or "-"), tpl_name))
    plan["hero"] = hero

    for label, ratio, canvas, is_psd in (
            ("主图1", "1比1", (side, side), True),
            ("视频图1", "3比4", (750, 1000), False),
            ("长图", "2比3", (800, 1200), False)):
        key = keys_of("主图1", tpl_name, ratio)
        # 2026-12-09 厅长：**S18 是空模板** —— 主图1/视频图1/长图 必须交 suite.py
        #（center_only：只替换层 2 等比 cover 居中、不测量、不位移、不加 01T）。
        # IDX 兜底把 S18 补进来后，top_suite 会误用 hero_full 自己出 →
        # 素材用错 + 裁头（1000107 视频图1 实测）。这里直接跳过，不记 missing。
        if str(tpl_name).upper() == "S18":
            continue
        if key not in IDX:
            plan["missing"].append("上衣母版：%s" % key)
            continue
        native = tuple((IDX.get(key) or {}).get("canvas") or [0, 0])
        hero_img = hero
        if plan["blank"] and hero_raw and label != "主图1" and not corner_white(hero_raw):
            # 2026-11-21 11:31 厅长：空模板 + 实景/特写素材 → 按宽缩放（不裁服装）、
            # 底边对齐画布底、上方白边改用同源墙色补满。
            _comp = fit_blank_bottom(hero_raw, native[0], native[1],
                                     "%s_%s_%s" % (plan["num"], plan["style"], ratio))
            if _comp and os.path.abspath(_comp) != os.path.abspath(hero_raw):
                hero_img = _comp
                plan.setdefault("blank_boxes", {})[label] = [0, 0, native[0], native[1]]
                plan["warnings"].append(
                    "%s：空模板 按宽缩放 + 底边对齐 + 上方补墙（不裁服装、不留白边）" % label)
        if plan["blank"] and hero_img and hero_raw and label != "主图1" \
                and corner_white(hero_raw):
            # 主图1 不套固定留白（原图直出）；视频图1/长图 按 T27.4 固定留白，
            # 但**素材仍是原图**（E109），只靠 box 控制显示位置/大小
            _pad = FLAT_PAD_BY_LABEL.get(label)
            if _pad:
                try:
                    plan.setdefault("blank_boxes", {})[label] = blank_pad_box(
                        hero_img, native[0], native[1], _pad)
                    plan["warnings"].append("%s：固定左右留白 %dpx（原图入册 + box 定位）"
                                            % (label, _pad))
                except Exception:  # noqa: BLE001
                    pass
        if plan.get("hero_scene"):
            # 上衣版「移动量」：量人物左缘 → 让开左侧文字/小图（裤子是量右缘让开卡片）
            # 上衣版参考基准 = 左侧内容（文字/小图）右缘；人物已让开就不动，
            # 让不开才按差额放大裁切（等价裤子：量人物右缘 → 已让开不动，不足才位移/换素材 E42）
            # 内容在左（S05）→ 让开左缘；内容在右（S03）→ 让开右缘，方向相反
            side_c = content_side(key)
            plan["hero_side"] = side_c
            if side_c == "bottom":
                # 内容在底：不做横向让位，靠 top_job 把主体限制在 HERO_BOX（上方）内
                want = None
            else:
                want = layout_left(key) if side_c == "right" else layout_right(key)
            # 追加位移按「成品像素」给，这里换算到母版像素（主图1 母版 800 → 成品 1200）
            # T22：追加只对「主图1 且大图是模特/实景」生效（平铺白底走 contain，无位移也就无追加）
            _dflt = MAIN_EXTRA_PX if (label == "主图1" and plan.get("hero_scene")) else 0
            _extra_px = EXTRA_RIGHT_PX.get((plan["style"], label), _dflt)
            extra_n = int(round(_extra_px * native[0] / float(canvas[0])))
            # 2026-12-10 厅长（E274）：主图1/视频图1/长图 = **原图直入**，不再预合成
            # （frame_hero 会 cover + 镜像补墙生成 750x1000 之类的小图，等于把素材裁死）。
            # 几何与位移交给 top_job 的 _raw_cover_box 算。
            _raw3 = label in ("主图1", "视频图1", "长图")
            if side_c != "bottom" and not _raw3:
                hero_img, _got = frame_hero(hero, native[0], native[1], want,
                                            "%s_%s_%s" % (plan["num"], plan["style"], ratio),
                                            extra=extra_n, side=side_c, label=label)
                if _got is not None:
                    plan.setdefault("hero_shifts", {})[label] = round(_got, 3)
        job = top_job(plan, key, "主图1", "%s.jpg" % label, native,
                      hero_img=hero_img, aux=(mm.get("小图") or []), tpl_name=tpl_name,
                      # 2026-11-21：--psd3 → 视频图1 / 长图 也留 PSD（默认只主图1，T26）
                      psd=(os.path.join(out, "%s_%s_%s.psd" % (label, tpl_name, ratio))
                           .replace("\\", "/") if (is_psd or hero3_psd) else None))
        if label == "主图1" and (side, side) != native:
            job["resize"] = [side, side]     # 主图1 跟飞书「输出尺寸」（母版是 800²）
        # 2026-12-10 厅长：交付尺寸固定（视频图1 750×1000 / 长图 800×1200），
        # 不能跟母版真实尺寸走 —— 重抽 spec 后 canvas 变成母版尺寸（1200×1600），
        # 出的图就不是交付尺寸了（1000119 实测）。
        if tuple(canvas) != native:
            job["resize"] = [canvas[0], canvas[1]]
        plan["steps"].append({"kind": "top", "tpl_key": key, "label": label,
                              "file": "%s.jpg" % label, "job": job, "canvas": native,
                              "tpl_name": tpl_name})

    # ---- 视频图2
    # 2026-12-05（1000031）：这里原来写死 S01，完全不读「视频图2模板」。
    # 客户选了自选/空模板 → 交 suite.py（三态：跟随 > 自选 > 默认），top_suite 不再出这张。
    _v2tpl = suite.txt(rec.get("视频图2模板")).strip().upper()
    if _v2tpl:
        print("   ! 视频图2模板 %s → 视频图2 交 suite.py 出（top_suite 只认 S01）" % _v2tpl)
        plan["warnings"].append("视频图2模板 %s → 视频图2 由 suite.py 出" % _v2tpl)
    _k2 = keys_of("视频图2", "S01")
    job = top_job(plan, _k2, "视频图2", "视频图2.jpg", (750, 1000),
                  hero_img=(vv.get("视频图2") or hero), aux=[], cover=True)
    # 2026-12-11 厅长（1000142）：上衣视频图2 口径在 build 里**最后钉一次** ——
    # 上边缘贴画幅顶、下边缘贴底部深色组件顶边、左右居中（素材矩形居中）。
    # 前面满幅入册 / 蓝条顶(863) / T24 会反复改 photos，这里以 dark_bar_top 为最终值。
    try:
        # 2026-12-11 定稿：S01 视频图2 的深色底板顶边 = 863（手改版实测 862/868）。
        # 直接取常量，不再依赖 dark_bar_top 的 key 形态（调用链里 key 有多种写法，
        # 曾因 'S01_3比4' 取不到而回落到像素法的 941）。
        _ctb = 863 if "S01" in str(_k2) else dark_bar_top(_k2)
        if _ctb and job.get("photos"):
            # 2026-12-11 厅长（1000142「下边又没顶边」）：**框宽必须等于素材等比宽度**，
            # 否则 contain 按窄边缩放 → 高不足 ctb → 下面留空。
            # 素材按高撑满 ctb：nw = 素材宽 × (ctb/素材高)，框 = [居中x0, 0, x0+nw, ctb]。
            # 2026-12-11 厅长定稿（截图确认）：**宽先铺满 750、上下同时撑到组件顶**，
            # 等比缩放取 max(750/素材宽, ctb/素材高)，超出画布的部分左右裁掉、居中 ——
            # 这就是「整体等比例拉伸到上下两边紧贴」，不再按窄边 contain。
            job["photos"][0]["box"] = [0.0, 0.0, 750.0, float(_ctb)]
            job["photos"][0]["mode"] = "cover"
            job["photos"][0]["off_y"] = 0
            job["photos"][0]["off_x"] = 0
            print("   视频图2 钉死：框 [0,0,750,%d] + cover（宽铺满 750、上下撑到组件顶、超出裁齐）"
                  % _ctb)
    except Exception as _e:      # noqa: BLE001
        print("   ! 视频图2 钉死失败：%s" % _e)
    if not _v2tpl:
        plan["steps"].append({"kind": "top", "tpl_key": keys_of("视频图2", "S01"),
                          "label": "视频图2", "file": "视频图2.jpg", "job": job,
                          "canvas": (750, 1000), "tpl_name": "S01"})

    # ---- 视频图3（模板由飞书给，S01/S02）
    # **两个模板的填充目标相反**（2026-11-05 核对母版后修）：
    #   S01：01_主图 = 深灰底板（含细边框/标题区），02_.../正面模特图片_固定显示窗口 [75,146,673,805] 放人像
    #        → 底图**不换**，素材填那个窗口（原来写 no_main=True + aux=[] 两个都不填 → 整幅退回母版示例图）
    #   S02：01_主图 = 整幅商品图，02 = 蓝绿渐变说明底（装饰）
    #        → 底图**要换**，装饰不填也不隐藏
    k3 = keys_of("视频图3", v3tpl if v3tpl in ("S01", "S02") else "S01")
    v3pic = v3img or vv.get("视频图3") or hero
    if v3_ext:
        pass          # 视频图3 交 suite.py（见 build() 开头 v3_ext 说明）
    elif (v3tpl or "S01") == "S02":
        # 真人/实景素材 → 自动开窗（T19.2），否则头顶会压英文副标题；平铺白底素材照旧整幅 cover
        # S02 一律开窗（2026-11-05 实测两次）：它的整幅区与顶部绿标题/两行英文重叠，
        # 只要是「商品撑满画幅」的素材（真人照、铺满的平铺图）就会压字；开窗才能保证不压。
        if v3pic and not v3img:
            win = v3_window_img(v3pic, "%s_%s" % (plan["num"], plan["style"]))
            if win != v3pic:
                plan["warnings"].append("视频图3（S02）：真人素材 → 自动开人像窗 %s"
                                        % os.path.basename(win))
                v3pic = win
        job = top_job(plan, k3, "视频图3", "视频图3.jpg", (750, 1000),
                      hero_img=v3pic, aux=[], cover=True)
    else:
        job = top_job(plan, k3, "视频图3", "视频图3.jpg", (750, 1000),
                      hero_img=None, aux=[v3pic] if v3pic else [], cover=True, no_main=True)
    if not v3_ext:
        plan["steps"].append({"kind": "top", "tpl_key": k3, "label": "视频图3",
                              "file": "视频图3.jpg", "job": job, "canvas": (750, 1000),
                              "tpl_name": v3tpl})

    # ---- 视频图4（按 SKU 颜色数选模板）
    n4 = len([c for c in colors if "加绒" not in c])
    v4key, slots4 = pick_v4(n4, plan)
    if v4key:
        imgs = [sm.get(c) for c in plan["colors4"]]
        # 空槽用素材里的「视频图4…背面…」补（1000093：2 色借 3 色模板）
        # 仅「2 色套 3 色模板」这种情况才补背面（1/3/4/5/8/9 色都是满槽，不补）
        _plain4 = [c for c in (plan.get("colors") or []) if "加绒" not in c]
        _need4 = (int(slots4 or 0) - len([x for x in imgs if x])
                  if (len(_plain4) == 2 and int(slots4 or 0) == 3) else 0)
        if _need4 > 0:
            _bk = v4_back_imgs(plan, _need4)
            if _bk:
                imgs = [x for x in imgs if x] + _bk
                # 关键：必须同步扩展 colors4 —— v4_labels 按 len(colors4) 判定「多余色名」，
                # 不同步的话第 3 槽的 颜色名称_3 会被判多余 → 连整个窗口组一起隐藏
                #（1000093 实测：背面图补进去了，但格子还是被 hide 掉）。
                # 2026-12-09 厅长：补进来的背面图，标签直接写「背面」（不写色名）
                for _b in _bk:
                    plan["colors4"].append("背面")
                plan["warnings"].append(
                    "视频图4：空槽补背面素材 %s（色名 %s）"
                    % ("、".join(os.path.basename(b) for b in _bk),
                       "、".join(plan["colors4"][len(plan["colors4"]) - len(_bk):])))
                print("   视频图4 空槽补背面：%s" % "、".join(os.path.basename(b) for b in _bk))
        # 2026-12-07 厅长：1色模板的 `01_主图像与背景` 就是替换槽 → 素材走 main，不走配色小图
        _v4_single = bool((DEF["categories"]["视频图4"]["map"].get(str(n4)) or {})
                          .get("single_main"))
        if _v4_single and imgs:
            job = top_job(plan, v4key, "视频图4", "视频图4.jpg", (750, 1000),
                          hero_img=imgs[0], aux=[], no_main=False)
        else:
            job = top_job(plan, v4key, "视频图4", "视频图4.jpg", (750, 1000),
                          hero_img=None, aux=imgs, no_main=True)
        v4_labels(job, v4key, plan)
        # 存一份 PSD 到 _top_tmp，供字号闸核对（不进交付目录）
        os.makedirs(os.path.join(HERE, "_top_tmp"), exist_ok=True)
        job["psd"] = os.path.join(HERE, "_top_tmp", "%s_视频图4.psd" % style).replace("\\", "/")
        plan["steps"].append({"kind": "top", "tpl_key": v4key, "label": "视频图4",
                              "file": "视频图4.jpg", "job": job, "canvas": (750, 1000),
                              "tpl_name": v4key.split("_")[-1]})

    # ---- 视频图5（固定 4 窗口）
    job = top_job(plan, keys_of("视频图5", "视频图5"), "视频图5", "视频图5.jpg", (750, 1000),
                  hero_img=None, aux=(vv.get("视频图5") or []), no_main=True)
    plan["steps"].append({"kind": "top", "tpl_key": keys_of("视频图5", "视频图5"),
                          "label": "视频图5", "file": "视频图5.jpg", "job": job,
                          "canvas": (750, 1000), "tpl_name": "视频图5"})

    # ---- SKU（裤子模板共用，火焰组按 sku火焰组件）
    plan["steps"] += sku_steps(plan, sm)

    # ---- 吊牌
    if colors:
        std = suite.exec_std_for(pname) or "FZ/T 73020-2019"
        _color0 = plan.get("tag_color") or (colors[0] if colors else "")
        # 吊牌行数跟 minimal 的 tag 模板对齐：网页端（2026-11-26 起）是 9 行
        # （款号/品名/型号/颜色/执行标准/安全技术类别/质量等级/质检员/面料成份），
        # 主图制作旧版是 5 行。少一行 build_jobs 直接抛 ValueError。
        _ntx = len(((minimal.TPL.get("tag") or {}).get("texts")) or [])
        if _ntx >= 9:
            _lines = ["款号：%s" % style,
                      "品名：%s" % pname,
                      "型号：%s" % getattr(suite, "TAG_MODEL_DEFAULT", "L码(170/76A)"),
                      "颜色：%s" % _color0,
                      "执行标准：%s" % std,
                      "安全技术类别：%s" % getattr(suite, "SAFETY_CLASS", "GB 18401-2010 B类"),
                      "质量等级：%s" % getattr(suite, "TAG_GRADE", "合格品"),
                      "质检员：%s" % getattr(suite, "TAG_INSPECTOR", "03"),
                      tag_fabric(fabric)]
        else:
            _lines = ["款号：%s" % style, "品名：%s" % pname, "颜色：%s" % _color0,
                      "执行标准：%s" % std, tag_fabric(fabric)]
        plan["steps"].append({"kind": "minimal", "tpl": "tag", "label": "0吊牌",
                              "items": [{"tag": "tag", "file": "0吊牌.jpg", "photos": [],
                                         "texts": _lines}]})

    # ---- 主图2–5 / 800白底 / 800透明（原图入册，E109）
    # 2026-12-23 厅长（1000330 S18 主图2-5 没补背景）：上衣 plain 原来直接原图 contain 进方画布，
    # 3:4 素材左右各留 200px 白边。和裤子 M61/M86 同口径：非方图先 pad_lr 预合成
    # （按高撑满 + 左右边缘列延展补背景），plain 步用 1200×1200 合成图。
    for i in range(2, 6):
        p = mm.get("主图%d" % i)
        if p:
            _sp = p
            try:
                from PIL import Image as _PIm
                _w0, _h0 = _PIm.open(p).size
                if _w0 > 0 and _h0 > 0 and abs(float(_w0) / float(_h0) - float(side) / float(side)) > 0.01:
                    _sp = suite._pad_lr_pre(plan, p, side, side, align="center",
                                            tag="主图%d" % i)
                    print("   主图%d 非方图 %dx%d → pad_lr 预合成（上下对齐 + 左右补背景）：%s"
                          % (i, _w0, _h0, os.path.basename(_sp)))
            except Exception as _e:             # noqa: BLE001
                print("   ! 主图%d pad_lr 预合成失败（用原图）：%s" % (i, str(_e)[:80]))
                _sp = p
            plan["steps"].append({"kind": "plain", "label": "主图%d" % i,
                                  "src": _sp, "w": side, "h": side})
    if mm.get("白底"):
        plan["steps"].append({"kind": "plain", "label": "800白底", "src": mm["白底"],
                              "w": 800, "h": 800})
        # 800透明：白底转透明一律走 rembg（E110/E113），与白底本身是不是纯白无关
        alpha = cutout(mm["白底"], "%s_%s_w" % (plan["num"], style))
        plan["steps"].append({"kind": "alpha", "label": "800透明", "src": mm["白底"],
                              "alpha": alpha, "w": 800, "h": 800})
    if all_psd:
        fill_psd_paths(plan, out)
    return plan


def fill_psd_paths(plan, out):
    """--all-psd：给**每个步骤**都补 PSD 输出路径，整目录所有图都留 PSD（2026-11-05 用户要求）

    · top 步骤（主图1/视频图1–5/长图）：job["psd"]；主图1 已按 T06 命名 `主图1_<S0x>_<比例>.psd` 保留
    · minimal 步骤（SKU 常规/加绒、0吊牌）：每个 item 一件 PSD，与 jpg 同名
    · plain / alpha（主图2–5、800白底、800透明）：keep_psd=True，由 run_step 写进成品目录
    """
    out = out.replace("\\", "/")
    for s in plan["steps"]:
        if s.get("kind") == "top" and s.get("job"):
            j = s["job"]
            if not str(j.get("psd") or "").startswith(out):
                j["psd"] = "%s/%s.psd" % (out, s["label"])
        elif s.get("kind") == "minimal":
            s["psd"] = True
            for it in s.get("items") or []:
                it["psd"] = "%s/%s.psd" % (out, os.path.splitext(it["file"])[0])
        elif s.get("kind") in ("plain", "alpha"):
            s["keep_psd"] = True


def v4_back_imgs(plan, need):
    """素材里「视频图4…背面…」的图 → 补进视频图4 的空槽。

    2026-12-09 厅长（1000093）：2 色借 3 色模板，第 3 槽空着；补充了
    `视频图4红色_背面.jpg` 却没被用上 —— pick_v4 只按颜色列取 SKU 图，
    根本不扫素材里的背面图。
    """
    if need <= 0:
        return []
    src = plan.get("src") or ""
    out = []
    try:
        for f in sorted(os.listdir(src)):
            if "背面" not in f:
                continue
            if not f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                continue
            # 2026-12-21 厅长：背面图放在素材**根目录**（和其它素材同一个目录），
            # 命名三种都认：视频图4<色>_背面 / 视频图4<色>背面 / <颜色>背面
            out.append(os.path.join(src, f).replace("\\", "/"))
    except Exception:  # noqa: BLE001
        return []
    return out[:need]


def pick_v4(n_colors, plan):
    """上衣视频图4：按 SKU 颜色数选模板（1/3/4/5/8色；2色借3色；6-7色不管）"""
    m = DEF["categories"]["视频图4"]["map"].get(str(n_colors))
    plain = [c for c in plan["colors"] if "加绒" not in c]
    if not m or not m.get("psd"):
        plan["warnings"].append("视频图4：%d 色无对应模板（上衣只做 1/3/4/5/8/9 色）→ 跳过" % n_colors)
        plan["colors4"] = []
        return None, 0
    slots = m["slots"]
    plan["colors4"] = plain[:slots]
    if len(plain) > slots:
        plan["warnings"].append("视频图4：登记 %d 色 > 模板 %d 槽，取前 %d 色"
                                % (len(plain), slots, slots))
    return keys_of("视频图4", m["psd"]), slots


def color_label(c):
    """裤子的色名口径（suite.color_label）：≤3 字原样；≥4 字去掉尾部「色」（烟雾灰色→烟雾灰）"""
    c = str(c).strip()
    if len(c) >= 4 and c.endswith("色"):
        return c[:-1]
    return c


def _plate_path(key, i):
    """色卡层（颜色标签底_N）的**真实**路径。

    2026-12-07（1000063 视频图4 报「未找到色卡层」）：4色/8色 模板改版后，标签底从
    `03_装饰图标与底板（独立可编辑）/颜色标签底_N` 搬进了各自的窗口组
    （`02_独立图片与固定窗口/配色NN_xxx_固定显示窗口/颜色标签底_N`）。这里按 spec 实际层找，
    找不到才退回老路径。
    """
    tail = "颜色标签底_%d" % i
    for l in spec_layers(key):
        p = str(l.get("path") or "")
        if p == tail or p.endswith("/" + tail):
            return p
    return "03_装饰图标与底板（独立可编辑）/%s" % tail


def v4_labels(job, key, plan):
    """视频图4 只改两样：**颜色名文字** + **黄色小卡片**（2026-11-04 用户定稿）

    · 字号**不变**；字数超过卡片容量 → 卡片延伸，需要几个字就延伸几个字的量
    · 竖排（3/4/5色）：卡片**底边固定**，向上延伸；字数少于模板 → 向下缩小（左右宽距不缩）
    · 横排（8/9色）：卡片**左边固定**，向右延伸 / 向右缩短
    · 色名 = 飞书登记全名，不截字、不去尾（延伸卡片来容纳）
    · 色名与格子一一对应：第 N 个色 → `配色0N` 窗口 + `颜色名称_N` + `颜色标签底_N`
    """
    cols = plan.get("colors4") or []
    for t in text_recs(key):
        base = t["path"].split("/")[-1]
        m = re.search(r"颜色名称_(\d+)", base)
        if not m:
            continue
        i = int(m.group(1))
        if i > len(cols):
            job["hide"].append(t["path"])
            # 2026-12-09（1000104 视频图4 文字全没了）：只有文字层在**窗口组内**（4色/8色 新版结构）
            # 才连父组一起隐藏（= 隐藏那一格）。3色.psd 的文字层在 `04_文案（原生可编辑）` 组里，
            # 隐藏父组会把标题/副标题/说明/英文/其余色名一起干掉。
            _grp = t["path"].rsplit("/", 1)[0]
            if "固定显示窗口" in _grp or "配色" in _grp:
                job["hide"].append(_grp)
            continue
        shown = cols[i - 1]
        vertical = "\n" in t["text"]
        stage = _plate_path(key, i)
        if vertical:
            tx = {"path": t["path"], "text": "\r".join(list(shown)), "anchor": "center",
                  "fit_w": 0, "block": {"base": stage, "mode": "v"}}
        else:
            tx = {"path": t["path"], "text": shown, "anchor": "center",
                  "fit_w": 0, "block": {"base": stage, "mode": "h"}}
        job["texts"].append(tx)

    n_slot = len(so_list(key)[1])
    for idx, (path, _b) in enumerate(so_list(key)[1], 1):
        if idx > len(cols):
            grp = path.rsplit("/", 1)[0]
            if grp not in job["hide"]:
                job["hide"].append(grp)
    if len(cols) < n_slot:
        plan["warnings"].append("视频图4：模板 %d 槽 > 颜色 %d 个 → 空槽整组隐藏（不上示例图）"
                                % (n_slot, len(cols)))


# SKU 素材的固定左右留白（成品像素，800 画布）。None = 沿用模板 cover（左右铺满）
# 2026-11-06 用户：「sku 的素材左右留白固定为 214」
SKU_PAD_X = None      # 2026-11-06 13:26 用户：白底 SKU 左右留白不固定，直接原图入册、铺满

# 白底素材的**内容底边目标 y**（T20）：红色曲线信息带顶边 693。
# 注意：01 黄带在 674–692 也有一条，但商品照片层在它之上、框到 693 ——
# **成品里红带上方不应该出现黄色组件**（2026-11-06 用户：「红色组件上面没有黄色组件了，你怎么还有」），
# 所以内容底按 693 走，照片正常盖住那条黄带，不要为了露黄条去挪照片层。
SKU_FLAT_BOTTOM = 693


def sku_pad_box(path, flat, pad=SKU_PAD_X):
    """SKU：原图入册 + 固定左右留白（同 T27.4 思路）。

    返回 (box, "contain")：box 尺寸 = 图缩放后尺寸，内容左右各 pad，
    内容底边仍按 T20（白底 693 / 模特 765）对齐。
    """
    from PIL import Image, ImageChops
    im = Image.open(path).convert("RGB")
    # 阈值 25（像素 <230）而不是 10：素材四周常有很淡的投影/渐变（~240），
    # 算进 bbox 会让缩放偏小、商品偏一侧（5503 灰色实测左边留 270 而右边 214）。
    bb = ImageChops.difference(
        im, Image.new("RGB", im.size, (255, 255, 255))).convert("L").point(
        lambda v: 255 if v > 25 else 0).getbbox() or (0, 0, im.width, im.height)
    cx0, cy0, cx1, cy1 = bb
    cw, ch = cx1 - cx0, cy1 - cy0
    W = 800
    k = (W - 2 * pad) / float(cw)
    target = SKU_FLAT_BOTTOM if flat else 765
    # 框 = 整图框（宽 = iw*k，留白精确 214；contain 时 scale 正好 = k，不再缩放），
    # 但**框底钉在 target**：图底边 = target，白底像素不会越过 674 去盖黄条。
    # 代价：内容底 = target − 底部白边×k（5616 约 18px，其中多为淡阴影，视觉上贴着黄条）。
    x0 = pad - cx0 * k
    y0 = target - im.height * k
    return [x0, y0, x0 + im.width * k, y0 + im.height * k], "contain"


def sku_flat_layout(path):
    """白底 SKU：返回 (box, off_y) —— 框底钉 674，商品下摆也贴 674。

    · 框固定 `[0, 674−800, 800, 674]`：图 1:1 时恰好 800×800，框外（674 以下）任何
      残留阴影被裁掉，黄色组件 674–692 完整露出。
    · 下摆位置只用**中间 50% 宽度**算 bbox（素材两侧常有细长阴影一直到底，
      用整幅 bbox 会把商品当成"到底"，反而让短款商品悬空）。
    """
    from PIL import Image
    im = Image.open(path).convert("RGB")
    w, h = im.size
    k = 800.0 / w
    # 框 = **图缩放后的显示矩形**（宽正好 800，高 h·k），框底钉 674。
    # contain 时 scale = min(800/800, hk/hk) = 1，图不再缩放也不再越界 →
    # 图底精确落在 674，674 以下无任何像素，黄色组件完整露出。
    # 不能用 off_y 推：智能对象不受框裁剪，推多了图底会越过 674 把黄条盖掉。
    bh = h * k
    return [0, SKU_FLAT_BOTTOM - bh, 800, SKU_FLAT_BOTTOM], 0


def sku_trim_bottom(path, tag):
    """SKU 白底素材：只裁掉**底部白边**（不缩放、不重绘、不动左右），让内容底边能贴到黄条 674。

    为什么要裁：照片层框底钉在 674 后，图底白边会把内容往上顶（5616 实测黑色 18px、浅灰 50px，
    各色不齐）。裁掉底白边后内容底 = 框底 = 674，红带上方黄条完整且各色一致。
    """
    try:
        from PIL import Image, ImageChops
        im = Image.open(path).convert("RGB")
        bb = ImageChops.difference(
            im, Image.new("RGB", im.size, (255, 255, 255))).convert("L").point(
            lambda v: 255 if v > 10 else 0).getbbox()
        if not bb:
            return path
        pad_bottom = im.height - bb[3]
        if pad_bottom <= 2:          # 底白边可忽略 → 不动素材
            return path
        d = os.path.join(HERE, "_top_tmp", "sku_trim")
        os.makedirs(d, exist_ok=True)
        out = os.path.join(d, "%s.png" % tag)
        im.crop((0, 0, im.width, bb[3])).save(out)
        return out.replace("\\", "/")
    except Exception:  # noqa: BLE001
        return path


def sku_offy(path, flat):
    """E83：平铺白底 → 内容底 y=688（底部留白 5px）；模特/实景 → 照片底边 765。
    模板照片框是 [0,-107,800,693]（800×800 的整幅框，中心 y=293），cover 后按内容 bbox 反算位移。"""
    try:
        from PIL import Image, ImageChops
        im = Image.open(path).convert("RGB")
        w, h = im.size
        # 全像素 bbox（2026-11-06 修）：原来每 4px 采样，漏掉底部很淡的阴影/渐变
        # （卡其/灰色素材底行是 ~250 的近白），算出内容底偏高 20px，图底盖住黄条。
        bb = ImageChops.difference(
            im, Image.new("RGB", (w, h), (255, 255, 255))).convert("L").point(
            lambda v: 255 if v > 10 else 0).getbbox()
        if not bb:
            return 0
        x0, x1, y0, y1 = bb[0], bb[2], bb[1], bb[3]
        k = max(800.0 / w, 800.0 / h)          # cover（左右铺满画布）
        bottom = (y1 - h / 2.0) * k + 293      # 内容底在画布上的落点
        # T20（2026-11-06 修正）：**白底图**素材 → 内容底边 = **黄色组件顶边 674**
        #   （原来对齐红带顶边 693，商品白底会把红带上方那 19px 黄条整条盖掉 → 用户「红色组件上面没有黄色组件」）
        # 模特/实景仍按 T08.2 的红色组件底边 765
        target = SKU_FLAT_BOTTOM if flat else 765
        return round(target - bottom)
    except Exception:  # noqa: BLE001
        return 0


# 2026-11-09 用户口径（SKU）：**不替换** 母版里这张「商品原大图」智能对象，
# 素材图另起一层放在它**上一层**（母版原图留档不动）。
SKU_SO_LAYER = ("02 商品照片｜固定显示蒙版｜替换智能对象/"
                "商品原大图_3189×3189_双击替换完整原图")
SKU_COVER_LAYER = "02A_商品素材（覆盖在母版原图上层）"


def sku_item(plan, color, path, tag, hide=None, show=None):
    """SKU 单色 item：按**素材类型 + 是否空模板**分流（T20.2 / T20.3）

    · **白底平铺素材**（`is_flat_lay` 或四角纯白）
        - 裁掉底部白边（`sku_trim_bottom`）→ 内容底能精确贴 674
        - 框宽按留白算：**空模板** = `SKU_PAD_X`(214)；**其它套** = 0（铺满 800，同母版原版式）
        - 框底钉 674（黄色组件顶边）→ 红带上方黄条完整露出
    · **模特/实景素材**：照母版，cover 进模板框，内容底 = 765
      （照片本身不透明，黄条本来就该被它盖住 —— 母版原设计如此）
    """
    flat = suite.is_flat_lay(path) or corner_white(path)
    it = {"tag": tag, "file": "%s.jpg" % color, "photos": [path], "texts": [color],
          # SKU 专用：素材放「商品原大图」上一层，而不是替换它
          "above": SKU_SO_LAYER, "layer_name": SKU_COVER_LAYER}
    if hide:
        it["hide"] = hide
    if show:
        it["show"] = show
    if flat and SKU_PAD_X:
        # 可选：固定左右留白（SKU_PAD_X 设成数字时启用）；默认 None = 不固定
        src = sku_trim_bottom(path, tag)
        bx, md = sku_pad_box(src, True, SKU_PAD_X)
        it.update({"photos": [src], "box": bx, "mode": md, "off_y": 0})
    elif flat:
        # 白底 SKU（2026-11-06 13:47 用户口径，参考其手改成功的 空模板_5616/黑色.psd）：
        #   **原图入册**（不裁不缩不合成）；
        #   素材**上边对齐模板顶 0**、**下边对齐红色组件顶 693** → 高度按 693 铺满；
        #   水平居中（左右超出由画布裁掉）。
        #   height 模式：scale = 693/图高，宽 = 图宽×scale，居中。
        it.update({"box": [0, 0, 800, SKU_FLAT_BOTTOM], "mode": "height", "off_y": 0,
                   # 两侧各 ~54px 会露母版原图浅灰底 → 组内垫纯白（2026-11-09 用户「还要处理一下侧边背景」）
                   "white_under": True})
    else:
        it["off_y"] = sku_offy(path, False)
    return it


def sku_steps(plan, sm):
    """SKU（E107）：常规每基色 1 张（4 套火焰全关）；
    加绒 = 颜色列点名的「X加绒」；颜色列一个都没写且 sku火焰组件=1–5 → **全部基色**都出加绒。"""
    steps = []
    G = "04 保暖卖点｜火焰与绒毛可独立替换"
    # 2026-11-11 厅长：SKU 模板新增第 5 套 `sku火焰加绒-5`，飞书 `sku火焰组件` 也加了 5 → 一一对应
    groups = ["sku火焰加绒-1", "sku火焰加绒-2", "sku火焰加绒-3",
              "sku火焰加绒-4", "sku火焰加绒-5"]
    hide_all = [G + "/" + g for g in groups]
    var = plan["sku_flame"] or 0
    base_of = lambda c: re.sub(r"加绒$", "", str(c))

    # 基色（去重、保持飞书顺序）
    bases = []
    for c in plan["colors"]:
        b = base_of(c)
        if b not in bases:
            bases.append(b)
    named = [c for c in plan["colors"] if "加绒" in c]

    plain_map = {c: sm[c] for c in bases if c in sm}
    if plain_map:
        items = []
        for c, p in plain_map.items():
            _it = sku_item(plan, c, p, "sku_%s" % c, hide_all)
            items.append(_it)
        steps.append({"kind": "minimal", "tpl": "sku_flame4", "items": items,
                      "label": "SKU常规 ×%d" % len(items)})

    # 加绒集合：显式点名 > 全色（E107.2）
    if var and named:
        fleece_names = named
    elif var:
        fleece_names = [b + "加绒" for b in bases]
        if bases:
            plan["warnings"].append(
                "颜色列未写「X加绒」但 sku火焰组件=%s → 按 E107 全色加绒：%s"
                % (var, "、".join(fleece_names)))
    else:
        fleece_names = []
        if named:
            plan["warnings"].append(
                "颜色列有加绒色但 sku火焰组件为空/否 → 按 E107 不出加绒 SKU")

    if fleece_names:
        # 2026-11-21 修：原写 min(var, 4) - 1 —— 2026-11-11 加第 5 套后没跟着改，
        # 导致 sku火焰组件=5 时算成第 4 套（8803 实测加绒图开的是 -4）。上限应跟 groups 长度走。
        sel = groups[max(0, min(int(var), len(groups)) - 1)]
        items, lack = [], []
        for c in fleece_names:
            p = sm.get(c) or sm.get(base_of(c))
            if not p:
                lack.append(c)
                continue
            _it = sku_item(plan, c, p, "fl_%s" % c,
                           [G + "/" + g for g in groups if g != sel],
                           [G + "/" + sel])
            items.append(_it)
        if lack:
            plan["warnings"].append("SKU加绒素材缺失 → 这些不出图：%s" % "、".join(lack))
        if items:
            steps.append({"kind": "minimal", "tpl": "sku_flame4", "items": items,
                          "label": "SKU加绒 ×%d（第 %d 套火焰）" % (len(items), var)})

    # ── 2026-12-22 厅长：SKU 双拼（是否双拼=1）—— 与 suite 同口径（上衣单专用引擎也要出）──
    if plan.get("sku_pair"):
        units = []
        for b in bases:
            p = sm.get(b)
            if p:
                units.append({"kind": "常规", "label": b, "src": p})
        for c in (fleece_names or []):
            p = sm.get(c) or sm.get(base_of(c))
            if p:
                units.append({"kind": "加绒", "label": c, "src": p})
        blank_sku = str(plan.get("sku_tpl") or "").strip().lower() in (
            "blank", "无字", "无字模板", "sku_blank")
        pair_tpl = "sku_pair_blank" if blank_sku else "sku_pair"
        sel_num = min(max(int(var or 5), 1), 5)
        sel_grp = "sku火焰加绒-%d" % sel_num
        if blank_sku:
            sides = ("素材1", "素材2")
        else:
            sides = ("02_独立图片与固定窗口/左侧黑色商品_固定显示窗口",
                     "02_独立图片与固定窗口/右侧黑色商品_固定显示窗口")
        pair_items = []
        for i in range(len(units)):
            for j in range(i, len(units)):
                a, b = units[i], units[j]
                if a["kind"] == "加绒" and b["kind"] == "常规":
                    l, r = a, b
                elif a["kind"] == "常规" and b["kind"] == "加绒":
                    l, r = b, a
                else:
                    l, r = a, b
                combo = "%s+%s" % (l["label"], r["label"])
                fn = re.sub(r'[\\/:*?"<>|]', "", combo) + ".jpg"
                hide, show = [], []
                for side, u in ((sides[0], l), (sides[1], r)):
                    gs = ["%s/sku火焰加绒-%d" % (side, n) for n in range(1, 6)]
                    if u["kind"] == "加绒":
                        hide += [g for g in gs if g != "%s/%s" % (side, sel_grp)]
                        show.append("%s/%s" % (side, sel_grp))
                    else:
                        hide += gs
                pair_items.append({
                    "tag": "sku_pair_%02d" % len(pair_items),
                    "file": fn, "photos": [l["src"], r["src"]],
                    "texts": ([l["label"], r["label"]] if blank_sku else [combo]),
                    "hide": hide, "show": show,
                })
        if pair_items:
            steps.append({"kind": "minimal", "tpl": pair_tpl, "items": pair_items,
                          "label": "SKU双色 ×%d（%s模板）" % (
                              len(pair_items), "无字" if blank_sku else "通用")})
            print("   SKU双拼：%d 个款式单元 → %d 张双色图（%s模板）"
                  % (len(units), len(pair_items), "无字" if blank_sku else "通用"))
    return steps


def _raw_cover_box(src, W, H):
    """上衣三张的「原图直入」几何：按画布**高**铺满、左右出血、位移按测量算（E274）。

    2026-12-10 厅长（126）：智能对象里要放**原图**（不预裁、不预合成、不补背景），
    尺寸按画布高铺满，左右超出画布由画布裁；位移用「主体 bbox」算：
      · 1:1 画布 → 主体水平居中（左右留白相等）；
      · 竖版（3:4 / 2:3）→ 主体右缘贴画布右边（留 8px 视觉余量），允许左侧文字被压一点点。
    返回 (box_px, shift, note)。
    """
    from PIL import Image
    import numpy as _np
    im = Image.open(src).convert("RGB")
    SW, SH = im.size
    scale = float(H) / float(SH)
    nw = SW * scale
    x0 = (W - nw) / 2.0
    _a = _np.asarray(im).astype(int)
    _m = (255 - _a).max(axis=2) > 18              # 非白 = 主体（含衣服/人/阴影外的实体）
    _cols = _np.where(_m.any(axis=0))[0]
    if len(_cols):
        L, R = x0 + _cols.min() * scale, x0 + _cols.max() * scale
    else:
        L, R = x0, x0 + nw
    if abs(W - H) < 3:                            # 1:1 → 主体居中
        shift = ((W - R) - L) / 2.0
    else:                                          # 竖版 → 右缘贴边留 8px
        shift = (W - 8.0) - R
    shift = min(shift, (W - 1.0) - R)              # 不出画（右）
    shift = max(shift, 1.0 - L)                    # 不出画（左）
    shift_i = int(round(shift))
    box = [x0 + shift_i, 0.0, x0 + shift_i + nw, float(H)]
    note = ("原图直入 %d×%d → 按高铺满 %.0f×%d，位移 %+dpx（主体 %.0f..%.0f）"
            % (SW, SH, nw, H, shift_i, L + shift_i, R + shift_i))
    return box, shift_i, note


def _edge_extend_bg(src, W, H, x0, x1, tag):
    """生成「边缘列延展」的整幅背景图（2026-12-10 厅长）。

    主图1 素材右移后左侧会露出白边；按素材**最左/最右一列像素**向两侧延展，
    做成一张画布大小的背景图，铺在「01_主图像」智能对象**下面**，缺口就与素材背景连成一片。
    """
    from PIL import Image
    import numpy as _np
    try:
        im = Image.open(src).convert("RGB")
        SW, SH = im.size
        nw = max(1, int(round(x1 - x0)))
        small = im.resize((nw, H), Image.LANCZOS)
        a = _np.asarray(small)
        canvas = Image.new("RGB", (W, H), (255, 255, 255))
        canvas.paste(small, (int(round(x0)), 0))
        if x0 > 0.5:                                  # 左侧缺口 → 最左列向右复制？不：向左延展
            left = a[:, 0:1, :]
            strip = _np.repeat(left, int(round(x0)), axis=1)
            canvas.paste(Image.fromarray(strip, "RGB"), (0, 0))
        if x1 < W - 0.5:                              # 右侧缺口 → 最右列向右延展
            right = a[:, -1:, :]
            strip = _np.repeat(right, int(round(W - x1)), axis=1)
            canvas.paste(Image.fromarray(strip, "RGB"), (int(round(x1)), 0))
        d = os.path.join(HERE, "_top_tmp")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "%s_bgx.png" % tag).replace("\\", "/")
        canvas.save(p)
        return p
    except Exception as _e:  # noqa: BLE001
        print("   ! 边缘延展背景失败：%s" % _e)
        return ""


# ── 2026-12-23 厅长：S01/S02/S03/S04/S05/S07 主图组件不许遮住上衣 ──────────────
# 和裤子一致：先量**上衣左右缘**，让服装边缘距模板边 20px、距组件 20px。
TOP_FIT_TPLS = ("S01", "S02", "S03", "S04", "S05", "S07")
TOP_FIT_PAD = 20.0
_TOP_EDGE_MEMO = {}


def _top_spec_file(key):
    nm = str(key or "").lstrip("T_")
    if nm.endswith("_1比1"):
        nm = nm[:-len("_1比1")]
    return os.path.join(HERE, "specs", nm + ".json")


def _top_safe_x(key, W):
    """该模板安全横向区 [xl, xr]：画布边缘 20px + 左右组件外缘 20px。"""
    p = _top_spec_file(key)
    if not os.path.exists(p):
        return None
    try:
        d = jload(p)
    except Exception:                       # noqa: BLE001
        return None
    left, right = [], []
    for l in (d.get("layers") or []):
        path = str(l.get("path") or "")
        if not l.get("visible", True):
            continue
        if any(k in path for k in ("火焰", "99_", "制作规范", "原始JPG", "主图像", "隐藏")):
            continue
        b = l.get("bounds") or []
        if len(b) < 4:
            continue
        x0, y0, x1, y1 = [float(v) for v in b[:4]]
        if x1 - x0 <= 1 or y1 - y0 <= 1:
            continue
        if (x1 - x0) > W * 0.75:             # 整幅装饰不算组件
            continue
        if x1 <= W * 0.45:
            left.append(x1)
        elif x0 >= W * 0.55:
            right.append(x0)
    xl, xr = TOP_FIT_PAD, float(W) - TOP_FIT_PAD
    if left:
        xl = max(xl, max(left) + TOP_FIT_PAD)
    if right:
        xr = min(xr, min(right) - TOP_FIT_PAD)
    if xr - xl < W * 0.18:
        return None
    return xl, xr


def _measure_top_edges(src):
    """量上衣在素材里的左右缘（+ 上下缘）：背景色差 bbox（与裤子同一路数：背景中位色 + 通道差）。"""
    if src in _TOP_EDGE_MEMO:
        return _TOP_EDGE_MEMO[src]
    res = None
    try:
        from PIL import Image
        import numpy as _np
        im = Image.open(src).convert("RGB")
        SW, SH = im.size
        sc = min(1.0, 420.0 / float(max(SW, SH)))
        nw, nh = max(8, int(round(SW * sc))), max(8, int(round(SH * sc)))
        a = _np.asarray(im.resize((nw, nh), Image.BILINEAR)).astype(float)
        ring = _np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
        bg = _np.median(ring, axis=0)
        flat = float((_np.abs(ring - bg).max(axis=1) <= 18).mean())
        d = _np.abs(a - bg).max(axis=2)
        m = d > (26.0 if flat >= 0.55 else 36.0)
        cols = _np.where(m.sum(axis=0) >= max(2, int(round(nh * 0.02))))[0]
        rows = _np.where(m.sum(axis=1) >= max(2, int(round(nw * 0.02))))[0]
        if len(cols) and len(rows):
            res = {
                "left": float(cols.min()) / nw * SW,
                "right": float(cols.max() + 1) / nw * SW,
                "top": float(rows.min()) / nh * SH,
                "bottom": float(rows.max() + 1) / nh * SH,
                "sw": SW, "sh": SH,
                "bg_flat": flat >= 0.55, "flat_ratio": flat,
            }
    except Exception as _e:                 # noqa: BLE001
        print("   ! 上衣量缘失败：%s" % str(_e)[:80])
    _TOP_EDGE_MEMO[src] = res
    return res


def _fit_top_hero(key, tpl_name, src, W, H, tag):
    """S01–S05/S07：按上衣左右缘排进安全区（组件/画布各留 20px）。返回 dict 或 None。"""
    if str(tpl_name or "").upper() not in TOP_FIT_TPLS:
        return None
    safe = _top_safe_x(key, W)
    m = _measure_top_edges(src)
    if not safe or not m:
        print("   ! 上衣测缘不可用（%s）→ 回退原图直入" % tpl_name)
        return None
    if not m.get("bg_flat"):
        # 复杂实景背景：边缘延展会花 → 保留原图直入
        print("   · 上衣测缘：%s 背景非纯色（flat=%.2f）→ 保留原图直入"
              % (os.path.basename(src), m.get("flat_ratio") or 0))
        return None
    xl, xr = safe
    gl, gr, gt, gb = m["left"], m["right"], m["top"], m["bottom"]
    gw, gh = max(1.0, gr - gl), max(1.0, gb - gt)
    PAD = TOP_FIT_PAD
    s_w = (xr - xl) / gw
    s_h = (H - 2 * PAD) / gh
    sc = min(s_w, s_h)
    if sc <= 0.01:
        return None
    gx = xl + ((xr - xl) - gw * sc) / 2.0
    gy = PAD + ((H - 2 * PAD) - gh * sc) / 2.0
    ix, iy = gx - gl * sc, gy - gt * sc
    nw, nh = m["sw"] * sc, m["sh"] * sc
    box = [ix, iy, ix + nw, iy + nh]
    # 缺口背景：按边缘像素延展（白底=白；棚拍灰墙=墙色），垫在底图下面
    bgp = ""
    try:
        from PIL import Image
        import numpy as _np
        sw_i, sh_i = max(1, int(round(nw))), max(1, int(round(nh)))
        arr = _np.asarray(Image.open(src).convert("RGB").resize((sw_i, sh_i), Image.LANCZOS))
        xs = _np.clip((_np.arange(W) - ix).astype(int), 0, sw_i - 1)
        ys = _np.clip((_np.arange(H) - iy).astype(int), 0, sh_i - 1)
        canvas = arr[_np.ix_(ys, xs)]
        d = os.path.join(HERE, "_top_tmp")
        os.makedirs(d, exist_ok=True)
        bgp = os.path.join(d, "%s_topbg.png" % tag).replace("\\", "/")
        Image.fromarray(canvas).save(bgp)
    except Exception as _e:                 # noqa: BLE001
        print("   ! 上衣留白背景生成失败：%s" % str(_e)[:80])
        bgp = ""
    note = ("上衣测缘 %s：衣缘 %.0f..%.0f → 安全区 %.0f..%.0f（20px）缩放 %.3f → %.0f..%.0f"
            % (os.path.basename(src)[:18], gl, gr, xl, xr, sc,
               gx, gx + gw * sc))
    return {"box": box, "bg": bgp, "note": note}


def top_job(plan, key, kind, filename, canvas, hero_img, aux, psd=None, cover=False,
            no_main=False, tpl_name=""):
    """构造 minimal.render 的 job：主图 SO + 固定窗口 + 文案"""
    rec = rec_of(key)
    if not rec:
        return None
    mains, slots = so_list(key)
    photos, texts = [], []
    _raw_gap = None
    _fit_top_bg = None
    W, H = canvas
    sx, sy = W / float(rec["canvas"][0]), H / float(rec["canvas"][1])

    def box(b):
        return [b[0] * sx, b[1] * sy, b[2] * sx, b[3] * sy]

    if not no_main and mains:
        tpl_name = tpl_name or plan["tpl1"] or DEF["categories"]["主图1"]["default"]
        hb = HERO_BOX.get(tpl_name, BLANK_BOX) if kind == "主图1" else (0, 0, 1, 1)
        box_px = [hb[0] * W, hb[1] * H, hb[2] * W, hb[3] * H]
        mode = "cover" if (cover or kind != "主图1" or plan["blank"] is False and kind != "主图1") \
            else "contain"
        # 2026-12-07 A 方案（厅长要求对比）：视频图3 的**平铺白底素材**改 contain 完整显示，
        # 不再 cover 整幅把毛衣裁成上半身；模特/实景素材仍 cover。
        # 2026-12-11 厅长（上衣视频图2）：素材**上边缘贴画幅顶、下边缘贴底部偏黑组件顶边、左右居中**。
        # 做法：把可用框直接算成 [x0, 0, W-x0, comp_top]（宽度 = 素材按 comp_top 等比缩放后的宽，
        # 居中），再用 contain —— 素材高 = 框高，正好上下贴边、左右居中，不变形。
        if kind == "视频图2" and hero_img:
            _ct = None
            try:
                _ct = dark_bar_top(key)
            except Exception:      # noqa: BLE001
                _ct = None
            if _ct and 0 < _ct < H:
                try:
                    from PIL import Image as _PIs
                    _im = _PIs.open(hero_img)
                    _sw, _sh = _im.size
                    _sc = float(_ct) / float(_sh)
                    _nw = _sw * _sc
                    _x0 = (W - _nw) / 2.0
                    box_px = [max(0.0, _x0), 0.0, min(float(W), _x0 + _nw), float(_ct)]
                    mode = "contain"
                    print("   视频图2 上贴顶/下贴黑条 %d、左右居中（素材 %dx%d ×%.3f → 宽 %.0f）"
                          % (_ct, _sw, _sh, _sc, _nw))
                except Exception as _e:      # noqa: BLE001
                    print("   ! 视频图2 stack 计算失败（退回 cover）：%s" % _e)
        if kind == "视频图3" and mode == "cover" and is_white_flat(hero_img):
            mode = "contain"
            # 2026-12-07 厅长：白框内 contain（框 = 65,150,685,880），别整幅 ——
            # 整幅会被顶部标题/底部三点压到，缩进白框后组件不遮服装。
            _pd = W * 0.02
            box_px = [65 * sx + _pd, 150 * sy + _pd, 685 * sx - _pd, 880 * sy - _pd]
            print("   视频图3 平铺素材 → contain 进白框 %s（A 方案，组件不遮）"
                  % [round(v) for v in box_px])
        if kind == "主图1":
            if plan.get("hero_scene"):
                # 已选大图 cover。内容在左/右（S01/S03/S05）→ 整幅，靠 frame_hero 横向让位；
                # 内容在底（S06）→ 主体限制在 HERO_BOX 的上方区域，底部留给文案（2026-11-05）
                mode = "cover"
                if plan.get("hero_side") == "bottom":
                    # 01 主图图层没有剪贴蒙版，cover 超出的部分不会被裁 → 只能用 contain
                    hb2 = HERO_BOX.get(tpl_name, (0.0, 0.0, 1.0, 0.76))
                    box_px = [hb2[0] * W, hb2[1] * H, hb2[2] * W, hb2[3] * H]
                    mode = "contain"
                else:
                    box_px = [0, 0, W, H]
            elif plan["blank"]:
                # T24（2026-11-05 用户）：
                #   主图1 → 原图入册不裁切，contain 进 6% 白框
                #   视频图1 / 长图 → 按高铺满（上下对齐）+ 左右居中，两侧超出自然裁（height 模式，不缩小）
                lbl = filename.rsplit(".", 1)[0]
                _e = safe_edge_for(lbl)
                _bb_ = (plan.get("blank_boxes") or {}).get(filename.rsplit(".", 1)[0])
                if _bb_:
                    # 原图入册 + 精确 box（尺寸正好等于图缩放后尺寸 → contain 不缩放）
                    mode = "contain"
                    box_px = _bb_
                elif False:
                    pass
                elif "blankpad" in str(hero_img or ""):
                    # build 里已按固定留白精确合成（左/右 = FLAT_PAD_BY_LABEL），整幅 contain 不缩放
                    mode = "contain"
                    box_px = [0, 0, W, H]
                elif filename.startswith("主图1"):
                    # 空模板：素材已在 build 里按固定留白精确合成（fit_blank_pad），
                    # 这里整幅 contain 即不缩放，留白一像素不差
                    mode = "contain"
                    box_px = [0, 0, W, H]
                else:
                    # T24 例外：按高铺满后若两侧会裁到**商品**，改 contain 适当缩小
                    mode = "height"
                    box_px = [0, 0, W, H]
                    try:
                        from PIL import Image, ImageChops
                        import statistics
                        # 2026-11-21（8803 实测）：原来只判白底素材，实景/特写素材漏判 ——
                        # 主图 (1) 是 1:1 特写、衣身占宽 85%，按高铺满到 3:4/2:3 会把左袖切掉 187px。
                        # 改为对全部空模板素材都量「内容 bbox（四角中位色差）」，超宽就 contain。
                        # 注：这里只能用 PIL（PS 解释器无 numpy）。
                        _im = Image.open(hero_img).convert("RGB")
                        _iw, _ih = _im.size
                        _cs = max(8, min(_iw, _ih) // 16)
                        _px = []
                        for _bx, _by in ((0, 0), (_iw - _cs, 0), (0, _ih - _cs), (_iw - _cs, _ih - _cs)):
                            _px += list(_im.crop((_bx, _by, _bx + _cs, _by + _cs)).getdata())
                        _bgc = tuple(int(statistics.median([p[i] for p in _px])) for i in range(3))
                        _bg = Image.new("RGB", _im.size, _bgc)
                        _thr = 12 if plan.get("hero_flat") else 34
                        _mask = ImageChops.difference(_im, _bg).convert("L").point(
                            lambda v: 255 if v > _thr else 0)
                        # 先降到 160 宽再取 bbox，滤掉孤立噪点（衣身/墙面颗粒不算内容）
                        _grid = 128
                        _m2 = _mask.resize((_grid, _grid), Image.BILINEAR).point(
                            lambda v: 255 if v > 40 else 0)
                        _bb = _m2.getbbox()
                        if _bb:
                            _cw = (_bb[2] - _bb[0]) / float(_grid) * _iw
                            _scaled = _cw * (H / float(_ih))
                            if _scaled > W * 1.002:
                                # 整幅 contain，不预裁不预缩（E109）
                                mode = "contain"
                                box_px = [0, 0, W, H]
                                plan["warnings"].append(
                                    "%s：空模板按高铺满会裁到服装（内容宽 %.0f > 画布 %d）"
                                    "→ 改 contain 缩小（T24 例外）"
                                    % (filename.rsplit(".", 1)[0], _scaled, W))
                    except Exception:  # noqa: BLE001
                        pass
            else:
                # 平铺白底版式（S01/S03 一类）：contain 进让开文字的版式区
                mode = "contain"
        off_y = 0
        if kind == "主图1" and plan.get("hero_scene") and plan.get("hero_side") == "bottom" \
                and mode == "cover":
            # 贴顶 cover：只裁底（脚），不裁头，底部空给文案
            try:
                from PIL import Image
                sw, sh = Image.open(hero_img).size
                bw2, bh2 = box_px[2] - box_px[0], box_px[3] - box_px[1]
                k2 = max(bw2 / float(sw), bh2 / float(sh))
                # 默认居中会让图顶探出框外、裁掉头；+dy 把图顶压回框顶 → 只裁底
                off_y = (sh * k2 - bh2) / 2.0
            except Exception:  # noqa: BLE001
                off_y = 0
        if kind == "视频图2":
            # 2026-11-05 用户：「视频图2 的素材底部对齐下面的蓝色组件的顶部」
            # → 照片框底边 = 蓝条顶边（母版 863），多余部分裁在**底部**（贴顶，不裁头）
            # 2026-12-11 厅长（1000142）：**深色组件顶边优先**（769），退回旧「蓝条顶」（863）。
            # 之前这里写死 bar_top，把上面按 dark_bar_top 算好的框又覆盖回 863 → 图顶不贴画幅。
            bar = dark_bar_top(key) or bar_top(key)
            if bar:
                bh_px = bar * sy
                box_px = [0, 0, W, bh_px]
                # 2026-12-07 A 方案（厅长要求对比）：**平铺白底素材**改 contain 完整显示，
                # 不再 cover 裁下摆；模特/实景素材仍 cover + 裁底。
                _flat = False
                try:
                    from PIL import Image as _Im2
                    _im2 = _Im2.open(hero_img).convert("RGB")
                    _w2, _h2 = _im2.size
                    _k2 = max(4, min(_w2, _h2) // 20)
                    _flat = all(min(_im2.crop(b).resize((1, 1), _Im2.BILINEAR).getpixel((0, 0))) >= 235
                                for b in ((0, 0, _k2, _k2), (_w2 - _k2, 0, _w2, _k2),
                                          (0, _h2 - _k2, _k2, _h2), (_w2 - _k2, _h2 - _k2, _w2, _h2)))
                except Exception:  # noqa: BLE001
                    _flat = False
                mode = "contain" if _flat else "cover"
                if _flat:
                    # 2026-12-07 厅长：contain 也要等比缩小一点，别让组件贴住服装
                    _pd = W * 0.04
                    box_px = [_pd, _pd, W - _pd, bh_px - _pd]
                try:
                    from PIL import Image
                    sw, sh = Image.open(hero_img).size
                    k2 = max(W / float(sw), bh_px / float(sh))
                    off_y = max(0.0, (sh * k2 - bh_px) / 2.0)
                except Exception:  # noqa: BLE001
                    off_y = 0
                if mode == "contain":
                    off_y = 0
                print("   视频图2 照片底边 → 蓝条顶 y=%.0f（%s）"
                      % (bh_px, "平铺素材 contain 完整显示" if mode == "contain"
                         else "cover 裁底 %.0fpx" % off_y))
        _offx = 0
        # 2026-11-21 11:17 厅长：视频图2/3/4 的素材图必须**左右居中** → 默认 off_x=0；
        # T31 的避裁平移改为显式开关（TOP_WINDOW_OFFX=1）才启用，不再默认生效。
        if mode == "cover" and kind != "主图1" and os.environ.get("TOP_WINDOW_OFFX") == "1":
            _offx = frame_offx(hero_img, box_px)
            if abs(_offx) > 0.5:
                print("   %s 照片窗口内移动 %.1fpx（避裁衣身）" % (kind, _offx))
        # 2026-12-08 厅长：**1:1 / 2:3 / 3:4 全画幅、主图1 + 视频图1/2/3 + 长图**统一走满幅入册：
        # 等比 contain 不裁、不左右位移，底部文字压服装才上移，上下补素材边缘色。
        # 2026-12-10 厅长：主图1 / 视频图1 / 长图 = **原图直入**（不裁、不合成、不补背景）
        if (kind in ("主图1", "视频图1", "长图")
                and hero_img and os.path.exists(hero_img)):
            _ft3 = _fit_top_hero(key, tpl_name, hero_img, W, H,
                                 "%s_%s_%s" % (plan.get("num"), plan.get("style"),
                                               filename.rsplit(".", 1)[0]))
            if _ft3:
                box_px = _ft3["box"]
                mode = "contain"
                off_y = 0
                _offx = 0
                _raw_gap = None
                _fit_top_bg = _ft3.get("bg") or ""
                print("   " + _ft3["note"])
            else:
                try:
                    _box3, _sh3, _note3 = _raw_cover_box(hero_img, W, H)
                    box_px = _box3
                    _raw_gap = (float(box_px[0]), float(box_px[2]))
                    mode = "cover"
                    off_y = 0
                    _offx = 0
                    print("   " + _note3)
                except Exception as _e:  # noqa: BLE001
                    plan["warnings"].append("%s 原图直入失败（回落旧逻辑）：%s" % (kind, _e))
        # 2026-12-11 厅长（1000142 截图：「对齐是靠补边补出来的，没有整体拉伸」）：
        # 视频图2 **不许走满幅入册**（hero_full_img 会 contain + 上下补素材边缘色，
        # 补出来的墙当成素材边 → 看着贴边其实没放大）。视频图2 直接用原素材 cover。
        elif (kind in ("视频图3",)
                and hero_img and os.path.exists(hero_img)):
            try:
                from hero_full import hero_full_img, hero_full_note
            except Exception:  # noqa: BLE001
                import importlib.util as _ilu
                _sp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hero_full.py")
                _spec = _ilu.spec_from_file_location("hero_full", _sp)
                _hf = _ilu.module_from_spec(_spec)
                _spec.loader.exec_module(_hf)
                hero_full_img, hero_full_note = _hf.hero_full_img, _hf.hero_full_note
            _hfW, _hfH = W, H
            if kind == "视频图2":
                _b2 = bar_top(key)
                if _b2:
                    _hfH = max(1, int(round(_b2 * sy)))      # 照片区到蓝条顶
            _tt = None
            # 视频图2/3 的照片区是**独立展示区**（视频图2 到蓝条顶、视频图3 是白框），
            # 区内的文字/小图是版式的一部分，不做避让；只有主图1/视频图1/长图 那种
            # 「素材直接压在整幅版式上」的才需要避开底部文字。
            _do_avoid = kind in ("主图1", "视频图1", "长图")
            try:
                if not _do_avoid:
                    raise ValueError("skip")
                # 文字顶要从 **spec 文件**算（IDX 的 rec 里没有 texts）；
                # key 形如 T_S17_3比4 → spec 名 S17_3比4
                # key 形如 T_视频图2_S01 / T_主图1_S17_3比4 → 取模板名 + 按画布补比例
                _tpl_k = str(key).split("_")[-1]
                if "_" in str(key) and str(key).split("_")[-1] in ("3比4", "2比3", "1比1"):
                    # spec 文件 1:1 不带比例后缀（S02.json），3比4/2比3 才带（S01_3比4.json）
                    _sp_name = (str(key).split("_")[-2] if _tpl_k == "1比1"
                                else "%s_%s" % (str(key).split("_")[-2], _tpl_k))
                else:
                    _r = ("1比1" if abs(W - H) < 1 else
                          ("3比4" if abs(W / float(H) - 0.75) < 0.02 else "2比3"))
                    _sp_name = _tpl_k if _r == "1比1" else "%s_%s" % (_tpl_k, _r)
                _sp_path = os.path.join(suite.SPECS, "%s.json" % _sp_name)
                if os.path.exists(_sp_path):
                    with open(_sp_path, encoding="utf-8", errors="replace") as _fh:
                        _spj = json.load(_fh)
                    _tt0 = suite.flat_text_top(_spj)
                    if _tt0:
                        _tt = _tt0 * sy
            except Exception:  # noqa: BLE001
                _tt = None
            # 文字 + 组件都要避让（E165/E169）：把 spec 里全部禁区 bounds 换算到交付坐标
            _hf_boxes = None
            try:
                _spj2 = None
                _sp_p2 = os.path.join(suite.SPECS, "%s.json" % _sp_name)
                if os.path.exists(_sp_p2):
                    with open(_sp_p2, encoding="utf-8", errors="replace") as _fh2:
                        _spj2 = json.load(_fh2)
                if _spj2:
                    _hf_boxes = [[float(b[0]) * sx, float(b[1]) * sy,
                                  float(b[2]) * sx, float(b[3]) * sy]
                                 for b in suite._flat_forbidden(_spj2)]
            except Exception:  # noqa: BLE001
                _hf_boxes = None
            # 有 boxes（文字+组件全避让）就不再叠加 text_top 上移，否则左侧图标的顶边
            # 会被当成「底部文字」把服装多推 300px（1000099 实测）。
            if _hf_boxes:
                _tt = None
            # 2026-12-08 厅长：**主图1 的白底图直接替换素材，不移动不缩小**
            #（白边留着，品牌字压在白边上不压服装）；视频图1/2/3、长图才裁白边 + 避让。
            _is_m1 = (filename.rsplit(".", 1)[0] == "主图1")
            _is_s17 = ("S17" in str(key))
            if _is_m1 or not _is_s17:
                _hf_boxes = None
                _tt = None
            # 2026-12-08 厅长：S17 的**视频图 + 长图** = 左右边框对齐 + 上下居中 + 补边缘色；
            # S17 的**主图**保持原口径（原图入册 + 上衣底部不被文字遮挡）。
            _is_main = filename.rsplit(".", 1)[0].startswith("主图")
            _hf_mode = "width" if (_is_s17 and not _is_main) else "contain"
            if _is_s17 and not _is_main:
                _hf_boxes = None
                _tt = None
            try:
                _cimg, _sh = hero_full_img(hero_img, _hfW, _hfH, _tt, 20,
                                           (255, 255, 255), _hf_boxes,
                                           # 2026-12-10 厅长：S17 主图是**原图入册**（不裁白边、
                                           # 不放大）；只有视频图/长图才裁白边。
                                           # 2026-12-10 厅长：上衣一律**不裁白边**（原图入册），
                                           # 位移后原背景照用；确实露白才按素材外圈逐列延展。
                                           trim=False,
                                           mode=_hf_mode)
                _d = os.path.join(HERE, "_top_tmp")
                os.makedirs(_d, exist_ok=True)
                _p2 = os.path.join(_d, "%s_%s_%s_hf.png"
                                   % (plan.get("num"), plan.get("style"),
                                      filename.rsplit(".", 1)[0])).replace("\\", "/")
                _cimg.save(_p2)
                hero_img = _p2
                mode = "contain"
                box_px = [0, 0, _hfW, _hfH]
                off_y = 0
                print("   " + hero_full_note(_sh, _tt, 40))
            except Exception as _e:  # noqa: BLE001
                plan["warnings"].append("%s 满幅入册失败（回落原逻辑）：%s" % (kind, _e))
        # 2026-12-11 厅长（1000142）：视频图2 **最后钉死** —— 上贴画幅顶、下贴深色组件顶、
        # 左右居中。前面几段（满幅入册 / 蓝条顶 / T24）会反复覆盖 box_px，这里一次性以
        # dark_bar_top 为准，避免又被改成 863。
        if kind == "视频图2":
            _ct2 = None
            try:
                _ct2 = dark_bar_top(key)
            except Exception:      # noqa: BLE001
                _ct2 = None
            if _ct2 and 0 < _ct2 < H:
                _nw3 = float(W)
                try:
                    from PIL import Image as _PIs2
                    _o3 = str(vv.get("视频图2") or hero or "")
                    _sw3, _sh3 = _PIs2.open(_o3 if os.path.exists(_o3) else str(hero_img)).size
                    _nw3 = float(_sw3) * (float(_ct2) / float(_sh3))
                except Exception:      # noqa: BLE001
                    pass
                _x03 = (W - _nw3) / 2.0
                box_px = [_x03, 0, _x03 + _nw3, float(_ct2)]
                mode = "contain"        # 框宽 = 素材等比宽 → 上下同时贴边、左右居中
                off_y = 0
                off_x = 0
                print("   视频图2 钉死：框 [%.1f,0,%.1f,%d]（上下同时贴边）" % (_x03, _x03 + _nw3, _ct2))
        photos.append({"path": mains[0][0], "box": box_px, "mode": mode,
                       "image": hero_img, "off_y": off_y, "off_x": _offx})
    extra_slot_hide = []
    if slots:
        for i, (path, b) in enumerate(slots):
            if i < len(aux):
                bb = list(b)
                if kind == "视频图4":
                    # T21（2026-11-05 用户）：模板四周有 4px 纯黑外框，最外圈格子外扩到画布边缘把它盖掉
                    if bb[0] <= 10:
                        bb[0] = 0
                    if bb[1] <= 10:
                        bb[1] = 0
                    if bb[2] >= W - 10:
                        bb[2] = W
                    if bb[3] >= H - 12:
                        bb[3] = H
                _b2 = box(bb)
                _ox = (frame_offx(aux[i], _b2)
                       if os.environ.get("TOP_WINDOW_OFFX") == "1" else 0)
                photos.append({"path": path, "box": _b2, "mode": "cover", "image": aux[i],
                               "off_x": _ox})
                continue
            # E21/T16：小图/模特/细节槽位少放 → 隐藏多余槽位（窗口 + 独立边框），**不许残留母版旧图**
            # 但仅限「图片类」槽位：像视频图3_S02 的「蓝绿渐变说明底」是装饰组件，没素材也要留着
            parts = path.split("/")
            grp = parts[1] if len(parts) > 1 else ""
            if grp and SLOT_IS_PIC.search(grp):
                extra_slot_hide.append("02_独立图片与固定窗口/" + grp)
                extra_slot_hide.append("03_装饰图标与底板（独立可编辑）/"
                                       + grp.replace("_固定显示窗口", "_独立边框"))
            elif not grp:
                extra_slot_hide.append(path)
        if len(aux) < len(slots):
            if extra_slot_hide:
                plan["warnings"].append("%s：小图槽位 %d 个，素材只有 %d 张 → 多余槽位已隐藏（E21）"
                                        % (kind, len(slots), len(aux)))
            else:
                plan["warnings"].append("%s：窗口槽位 %d 个，素材 %d 张（装饰类槽位保留母版）"
                                        % (kind, len(slots), len(aux)))

    # 文案
    cp = plan["copy"]
    hide_extra = []
    # 2026-12-23 厅长：S 模板三张同母版族（主图1/视频图1/长图）→ 视频图1/长图也用主图1 的按模板映射
    # （原来只列 S02/S07 → S01/S03/S04/S05 的视频图1/长图 文案不生效）
    if kind in ("主图1", "视频图1", "长图"):
        rules = TEXT_MAP["主图1"].get(tpl_name, []) or TEXT_MAP.get(kind, [])
    else:
        rules = TEXT_MAP.get(kind, [])
    for t in text_recs(key):
        base = t["path"].split("/")[-1]
        val = None
        for prefix, ck in rules:
            if base.startswith(prefix):
                val = cp.get(ck)
                break
        if val is None:
            continue
        if val == "":
            # 空文案 = 该行不要了（厅长「只保留一行大字」）→ 隐藏文字层，不写空串
            hide_extra.append(t["path"])
            continue
        texts.append({"path": t["path"], "text": val, "anchor": "left", "fit_w": 0})

    # 2026-12-10 厅长：**小字覆盖**（网页「小字」抽屉保存的 {母版: {层名: {v,vis,hide_back}}}）。
    # 上衣原来只有 TEXT_MAP 的标题/副标题能改，其它层改不了 → 抽屉存了也不生效。
    # 口径与裤子 pipeline 一致：vis=0 → 隐藏该层；v 非空 → 改写；hide_back → 连底条一起隐藏。
    _st_all = plan.get("small_texts") or {}
    _mcode = re.search(r"([SM]\d{1,3})", str(key))
    _mbase = _mcode.group(1) if _mcode else ""
    _ov = (_st_all.get(_mbase) if _mcode else None) or {}
    # 2026-12-22 厅长（1000308 字色不生效）：字色按**具体图**存（上衣主图1 写 `S02_1比1`、
    # 视频图1 `S02_3比4`、长图 `S02_2比3`），文案/显隐按母版族 `S02`。把精确键的 color 合并进来。
    _exact = re.sub(r"^T_", "", str(key))
    _ov_all = {str(k): dict(v) for k, v in _ov.items() if isinstance(v, dict)}
    if _exact and _exact != _mbase:
        for _k2, _v2 in (_st_all.get(_exact) or {}).items():
            if isinstance(_v2, dict) and _v2.get("color"):
                _ov_all.setdefault(_k2, {})["color"] = _v2["color"]
    if _ov_all:
        _have = {x["path"] for x in texts}
        for t in text_recs(key):
            _nm = t["path"].split("/")[-1]
            _cfg = _ov_all.get(_nm)
            if not isinstance(_cfg, dict):
                continue
            if int(_cfg.get("vis", 1) or 0) == 0:
                if t["path"] not in hide_extra:
                    hide_extra.append(t["path"])
                for _bk in (_cfg.get("hide_back") or []):
                    _bp = _find_layer_path(key, _bk)
                    if _bp and _bp not in hide_extra:
                        hide_extra.append(_bp)
                continue
            _v = _cfg.get("v")
            _col = str(_cfg.get("color") or "").strip().lstrip("#").upper()
            if not re.fullmatch(r"[0-9A-F]{6}", _col or ""):
                _col = ""
            if t["path"] in _have:
                # TEXT_MAP 已经生成文字的层（如 主标题）→ 只补 color
                if _col:
                    for _x in texts:
                        if _x.get("path") == t["path"]:
                            _x["color"] = _col
                continue
            if (_v is None or str(_v) == "") and not _col:
                continue
            _item = {"path": t["path"], "text": (str(_v) if _v not in (None, "") else ""),
                     "anchor": "left", "fit_w": 0}
            if _v is None or str(_v) == "":
                _item["keep_text"] = True      # 只改色不改字：JSX 跳过改名，保留母版原文
            if _col:
                _item["color"] = _col
            texts.append(_item)
            _have.add(t["path"])

    hide, show, overlays = [], [], []
    hide += extra_slot_hide + hide_extra
    # 配色圆点：母版是 8 个画死的纯色形状层（PS 27 的 setd 改色被拒）→
    # 隐藏母版圆点，按实际颜色生成同尺寸圆点 PNG 覆盖上去（色值取自对应 SKU 素材）
    dots = [] if (plan["blank"] and kind == "主图1") else \
        [l for l in spec_layers(key) if "配色圆点_" in l["path"]]
    if dots:
        dots.sort(key=lambda l: int(re.search(r"配色圆点_(\d+)", l["path"]).group(1)))
        for i, l in enumerate(dots):
            if i >= len(plan.get("dots") or []):
                hide.append(l["path"])
                continue
            _nm, p = plan["dots"][i]
            rgb = dot_rgb(p)
            if not rgb:
                hide.append(l["path"])
                continue
            b = [round(v) for v in (l.get("bounds") or [])]
            if len(b) != 4:
                continue
            hide.append(l["path"])
            img = dot_png(rgb, b[2] - b[0], b[3] - b[1])
            if img:
                overlays.append({"image": img,
                                 "box": [b[0] * sx, b[1] * sy, b[2] * sx, b[3] * sy]})

    if plan["blank"] and kind == "主图1":
        for g in ("04_文案（原生可编辑）", "03_装饰图标与底板（独立可编辑）",
                  "01B_小图底板（独立可编辑）", "02_独立图片与固定窗口"):
            hide.append(g)

    # 2026-12-21 厅长（1000288）：主图1/视频图1/长图 按「主图火焰组件」开对应 `9x_火焰加绒_N`
    # （与 suite.flame_kv_multi 同口径；1–4 只开第 N 套，否/空全关；S 模板母版默认全隐藏，
    # 不接这个字段选了也永远不亮）。
    _fname = str(filename or "")
    if _fname in ("主图1.jpg", "视频图1.jpg", "长图.jpg") and tpl_name:
        _mk = tpl_name + ("" if _fname == "主图1.jpg"
                          else ("_3比4" if _fname == "视频图1.jpg" else "_2比3"))
        try:
            _fkv, _fnote = suite.flame_kv_multi(_mk, plan.get("flame"))
        except Exception as _e:  # noqa: BLE001
            _fkv, _fnote = {}, "ERR %s" % str(_e)[:60]
        for _nm in (_fkv.get("show_layers") or []):
            _nm = str(_nm).split("/")[-1]
            if _nm not in show:
                show.append(_nm)
            if _nm in hide:
                hide.remove(_nm)
        for _nm in (_fkv.get("hide_layers") or []):
            _nm = str(_nm).split("/")[-1]
            if _nm not in hide:
                hide.append(_nm)
        print("   火焰组件：%s ｜ 主图火焰组件=%s → %s"
              % (_mk, plan.get("flame") or "空", _fnote))
    job = {"tag": "%s_%s" % (kind, plan["style"]), "file": filename,
           "photos": photos, "texts": texts, "hide": hide, "show": show}
    # 2026-12-23：上衣测缘留白 → 边缘延展背景垫底（底图按安全区摆放，四周缺口同源补齐）
    if _fit_top_bg:
        job["bg_image"] = _fit_top_bg
        job["bg_box"] = [0.0, 0.0, float(W), float(H)]
        job["bg_mode"] = "cover"
        print("   上衣测缘留白背景 → %s" % os.path.basename(_fit_top_bg))
    # 2026-12-10 厅长：位移后左右露白 → 用素材**边缘列**延展成背景图，垫在底图下面
    elif _raw_gap and (_raw_gap[0] > 0.5 or _raw_gap[1] < W - 0.5):
        _bgp = _edge_extend_bg(hero_img, W, H, _raw_gap[0], _raw_gap[1],
                               "%s_%s_%s" % (plan.get("num"), plan.get("style"),
                                             filename.rsplit(".", 1)[0]))
        if _bgp:
            job["bg_image"] = _bgp
            job["bg_box"] = [0.0, 0.0, float(W), float(H)]
            job["bg_mode"] = "cover"
            print("   边缘列延展补左右缺口 → %s" % os.path.basename(_bgp))
    if overlays:
        job["overlays"] = overlays
    if psd:
        job["psd"] = psd
    return job


# ---------------------------------------------------------------- run
def run_step(ps, step, plan):
    out_dir = plan["out"]
    os.makedirs(out_dir, exist_ok=True)
    kind = step["kind"]
    if kind == "top":
        job = step["job"]
        if not job:
            return False, "母版缺失"
        W, H = step["canvas"]
        if job.get("resize"):
            W, H = job["resize"]
        code = minimal.JSX_LIB + minimal.JSX_RUN % {
            "jobs": minimal._js([job]),
            "tpl": minimal._js(rec_of(step["tpl_key"])["master"]),
            "out": minimal._js(out_dir.replace("\\", "/")),
            "quality": "95",
            "psd": "true" if job.get("psd") else "false",
            # 2026-12-22：minimal.JSX_RUN 新增 %(shrink)s（SKU 双拼/无字模板缩 800 用），
            # top_suite 这里漏传 → 所有 kind=top 步（主图1/视频图1/长图/视频图3-5）KeyError('shrink')。
            "shrink": minimal._js(job.get("shrink") or step.get("shrink")),
        }
        # 主图1 跟飞书「输出尺寸」：母版是 800²，出图前整画布等比放大（版式与字号同比）
        _resize = ("if (J.resize){ var RW=J.resize[0], RH=J.resize[1];"
                   " if (Math.abs(doc.width.as('px')-RW)>0.5 ||"
                   " Math.abs(doc.height.as('px')-RH)>0.5){"
                   " doc.resizeImage(UnitValue(RW,'px'), UnitValue(RH,'px'), 72,"
                   " ResampleMethod.BICUBICSHARPER); } }\n    ")
        code = code.replace("var outPath = OUT", _resize + "var outPath = OUT")
        r = ps.run_jsx(code)
        raw = r.get("result") or ""
        rec = {"ok": False, "lines": [], "fail": None}
        for ln in raw.split("\n"):
            if not ln.strip() or ln == "OK":
                continue
            rec["lines"].append(ln)
            if "|OK" in ln:
                rec["ok"] = True
            if "|FAIL|" in ln:
                rec["fail"] = ln.split("|FAIL|")[-1]
        for ln in rec["lines"]:
            if "|MISS" in ln or os.environ.get("TOP_DEBUG"):
                print("    " + ln)
        if rec["ok"] and step["label"] == "视频图4" and extend_edge(
                os.path.join(out_dir, step["file"]), 4):
            print("   视频图4 四边黑框已用边沿延展补掉（T21）")
        return bool(rec["ok"]), rec.get("fail") or ""
    if kind == "minimal":
        os.makedirs(out_dir, exist_ok=True)
        _psd = bool(step.get("psd"))
        pj = minimal.build_jobs(step["tpl"], step["items"], out_dir, psd=_psd)
        res = minimal.render(ps, pj, out_dir, quality=95, psd=_psd)
        bad = [r for r in res if not r.get("ok")]
        return (not bad), ("; ".join(str(r.get("fail")) for r in bad) if bad else "")
    if kind == "alpha":
        # 2026-11-06 用户口径：透明图 = **原图抠图 → 整幅入册（不裁切、不按 alpha bbox 缩放）**。
        # 先用 PIL 把抠图整幅 contain 到 800×800，再让 plain_psd 以 1:1 摆放这张派生图，
        # 避免 PS 按透明层 bounds 缩放把商品放大一圈。
        ok, msg = alpha_png(step, out_dir)
        if ok and step.get("keep_psd") and step.get("alpha"):
            W = H = int(step.get("w") or 800)
            psd = os.path.join(out_dir, "%s.psd" % step["label"]).replace("\\", "/")
            img = os.path.join(out_dir, "%s.png" % step["label"])
            # 2026-12-09 厅长：**必须 --no-export**。img 是 alpha_png() 刚写出的正确交付件
            # （整幅 contain，衣服不放大）；plain_psd 若导出，会用 PS 的透明层 bounds 版本
            # 覆盖它（1000104 实测 461×541 → 679×798）。PSD 只做留档。
            cmd = [PY_PS, os.path.join(HERE, "plain_psd.py"), step["src"], psd, img,
                   str(W), str(H), "--alpha", img, "--no-export"]
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
            if r.returncode != 0:
                print("   800透明 PSD 生成失败：%s" % (r.stderr or r.stdout)[-200:])
        return ok, msg
    if kind == "plain":
        src = step["src"]
        W, H = step["w"], step["h"]
        img = os.path.join(out_dir, "%s.jpg" % step["label"])
        tmpd = os.path.join(HERE, "_top_tmp")
        os.makedirs(tmpd, exist_ok=True)
        psd = (os.path.join(out_dir, "%s.psd" % step["label"]) if step.get("keep_psd")
               else os.path.join(tmpd, "%s_%s.psd" % (plan["style"], step["label"])))
        psd = psd.replace("\\", "/")
        cmd = [PY_PS, os.path.join(HERE, "plain_psd.py"), src, psd, img, str(W), str(H)]
        _pfit = str(step.get("fit") or "").strip().lower()
        if _pfit == "cover":
            cmd.append("--cover")
        elif _pfit in ("height", "fit-h"):
            cmd.append("--fit-h")
        elif _pfit in ("stretch_w", "stretch-w"):
            cmd.append("--stretch-w")
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        return r.returncode == 0, (r.stdout or r.stderr)[-300:]
    return False, "未知步骤类型 %s" % kind


def alpha_png(step, out_dir):
    """800透明：抠图整幅 contain 到 800×800（与 800白底 同幅同位置）

    E113：先出原图尺寸透明图再入册缩到 800。**不能**按 alpha 图层 bounds 缩放 ——
    PS 的透明图层 bounds 只含不透明像素，按它 contain 会把商品放大 15–20%（用户：「看起来放大了」）。
    """
    cut = step.get("alpha")
    if not cut or not os.path.exists(cut):
        return False, "抠图不可用"
    try:
        from PIL import Image
        im = Image.open(cut).convert("RGBA")
        W = H = int(step.get("w") or 800)
        k = min(W / float(im.width), H / float(im.height))      # contain 整幅
        nw, nh = max(1, int(round(im.width * k))), max(1, int(round(im.height * k)))
        im = im.resize((nw, nh), Image.LANCZOS)
        canvas = Image.new("RGBA", (W, H), (255, 255, 255, 0))
        canvas.paste(im, ((W - nw) // 2, (H - nh) // 2), im)
        out = os.path.join(out_dir, "800透明.png")
        os.makedirs(out_dir, exist_ok=True)
        canvas.save(out)
        return True, ""
    except Exception as exc:  # noqa: BLE001
        return False, repr(exc)[:200]


def print_plan(plan):
    print("=" * 78)
    print("需求 %s ｜ %s ｜ 款号 %s ｜ 主图1模板 %s%s"
          % (plan["num"], plan["store"] or "-", plan["style"],
             plan["tpl1"] or "空", "（空模板）" if plan["blank"] else ""))
    print("输出 %s（E95/E127）" % plan["out"])
    print("素材 %s" % plan["src"])
    print("颜色 %d：%s" % (len(plan["colors"]), " ".join(plan["colors"])))
    print("SKU火焰组件 %s ｜ 视频图3模板 %s ｜ 主图边长 %d"
          % (plan["sku_flame"], plan["v3tpl"], plan["side"]))
    print("-" * 78)
    for i, s in enumerate(plan["steps"], 1):
        extra = ""
        if s["kind"] == "top":
            extra = "母版 %s" % os.path.basename(rec_of(s["tpl_key"])["master"])
        elif s["kind"] == "minimal":
            extra = "%d 份" % len(s["items"])
        print("%2d. %-10s %-46s %s" % (i, s["label"], extra,
                                       "OK" if not plan["missing"] else ""))
    if plan["missing"]:
        print("✗ 缺料：%s" % "；".join(plan["missing"]))
    else:
        print("✓ 缺料：无")
    for w in plan["warnings"]:
        print("⚠ %s" % w)


def _write_plan(plan):
    """2026-12-07 厅长：top_suite 也必须写计划（need → out）。

    原来 top_suite **不写** plans/*.json → 页面端与 suite 补跑用 `out_folder_for(need)`
    读不到输出目录 → E228「目录已有成品就新建 款号-1」→ 同一单被拆成两个目录、
    页面指向空目录（1000068 拆成 B7187 / B7187-1；1000072 页面指向不存在的 W250930-1）。
    只补 need/style/store/src/out，**保留**已有计划里的其它字段（suite 写的 steps 等）。
    """
    import json as _json
    d = os.path.join(HERE, "plans")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:                        # noqa: BLE001
        return
    need = str(plan.get("num") or "").strip()
    for name in {need, str(plan.get("style") or "").strip()}:
        if not name:
            continue
        p = os.path.join(d, name + ".json")
        old = {}
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    old = _json.load(fh)
            except Exception:                # noqa: BLE001
                old = {}
        if not isinstance(old, dict):
            old = {}
        old["need"] = need or str(old.get("need") or "")
        for k in ("style", "store", "src", "out"):
            v = plan.get(k)
            if v:
                old[k] = v
        # 计划里没有 steps（第一次跑）→ 写 top_suite 的 steps，让页面端能数出成品张数。
        # top_suite 的 step 只有 `file`（相对名），页面端 `step_files()` 认的是
        # out_img/out_jpg/out/out_psd → 这里补成绝对路径，否则页面还是 0 张。
        # 2026-12-11 厅长（1000142 视频图2 口径不生效）：原来只在「没有 steps」时才写，
        # 旧计划里 suite 写的视频图2（box=[0,0,750,863]）永远冲不掉 → 页面/补跑一直按老口径。
        # 改成**按 label 合并覆盖**：同 label 用本次的 step 替换，不同 label 保留旧的，
        # 这样 --only 补跑也不会把整套 steps 删掉。
        if plan.get("steps") and old.get("steps"):
            _nw_map = {}
            for st in plan["steps"]:
                _lb = str(st.get("label") or "")
                if _lb:
                    _nw_map[_lb] = st
            _merged, _hit = [], set()
            for st in old["steps"]:
                _lb = str(st.get("label") or "")
                if _lb in _nw_map:
                    _merged.append(_nw_map[_lb])
                    _hit.add(_lb)
                else:
                    _merged.append(st)
            for _lb, st in _nw_map.items():
                if _lb not in _hit:
                    _merged.append(st)
            old["steps"] = _merged
        if not old.get("steps") and plan.get("steps"):
            _out = str(plan.get("out") or "")
            _steps = []
            for st in plan["steps"]:
                st = dict(st)
                if st.get("file") and not any(st.get(k) for k in
                                              ("out_img", "out_jpg", "out", "out_psd")):
                    st["out_img"] = os.path.join(_out, st["file"])
                elif (st.get("kind") in ("plain", "alpha") and not st.get("file")
                        and st.get("label")):
                    # plain/alpha 步骤只有 label（成品名就是 label），补出绝对路径
                    _ext = ".png" if st.get("kind") == "alpha" else ".jpg"
                    st["out_img"] = os.path.join(_out, str(st["label"]) + _ext)
                _steps.append(st)
            old["steps"] = _steps
        try:
            with open(p, "w", encoding="utf-8", errors="replace") as fh:
                _json.dump(old, fh, ensure_ascii=False, indent=1)
        except Exception as exc:             # noqa: BLE001
            print("   ! 计划写入失败 %s：%s" % (p, str(exc)[:60]))


# ---------------------------------------------------------------- --only 匹配
# 2026-12-09 厅长：补料后重出 / 单步重出必须真的跑起来。
# 原来这里是 `if a.only and a.only not in s["label"]` —— **整串子串匹配**，
# 收到逗号串（如 `800白底,视频图4`）必然 0 步，引擎 10 秒结束还记 ok（1000104 实测）。
# 现在对齐 suite.only_steps：逗号拆分 + 产出文件名 / 去后缀 / 工序标签 任一命中即可，
# 支持 * 通配与前缀匹配。
_ONLY_EXT = re.compile(r"\.(?:jpe?g|png|webp|psd|mp4|zip)$", re.I)


def _only_key(p):
    """把「工序标签」压成稳定键（对齐 suite._only_key，E239）。

    `视频图3 · S01（偏移 +0.0…）` → `视频图3`；`主图3（S17 套模板）` → `主图3`；
    `视频图4.jpg` → `视频图4`。
    """
    s = str(p or "").strip()
    if not s:
        return ""
    s = _ONLY_EXT.sub("", s)
    for sep in (" · ", "·", "（", "("):
        if sep in s:
            s = s.split(sep)[0].strip()
    return s


def _only_keys(raw):
    """--only 支持逗号分隔的多个产出；同时补一份「压过的键」提高命中率。"""
    out = []
    for x in str(raw or "").split(","):
        x = x.strip()
        if not x:
            continue
        out.append(x)
        k = _only_key(x)
        if k and k != x:
            out.append(k)
    return out


def _only_hit(step, pats):
    """步骤是否命中 --only；pats 为空 = 不过滤（全量）。"""
    if not pats:
        return True
    import fnmatch
    names, stems = [], []

    def _add(f):
        if not f:
            return
        n = os.path.basename(str(f))
        names.append(n)
        stems.append(os.path.splitext(n)[0])

    _add(step.get("file"))
    for it in (step.get("items") or []):
        _add(it.get("file"))
    label = str(step.get("label") or "")
    texts = names + stems + [label, _only_key(label)]

    def _hit(text, pat):
        if not text:
            return False
        if fnmatch.fnmatchcase(text, pat):
            return True
        return (not any(c in pat for c in "*?[")) and text.startswith(pat)

    return any(_hit(t, p) for t in texts for p in pats)


def _fix_shift_dx():
    """读 worker 传的 PSRUN_FIX_OPS 里的 shift_dx（2026-12-13）。

    厅长：「小字中移动的那个是不能受任何限制的，以后任何一张图用小字那里位移素材都必须成功」。
    上衣单的图（主图1/视频图1/长图/视频图3–5）由 top_suite 出，原来**完全不认**位移
    （连 PSRUN_FIX_OPS 都没读）→ 用户填几次都无效。
    """
    p = os.environ.get("PSRUN_FIX_OPS") or ""
    if not p or not os.path.isfile(p):
        return 0
    try:
        d = json.load(open(p, encoding="utf-8"))
        return int(round(float(d.get("shift_dx") or 0)))
    except Exception:  # noqa: BLE001
        return 0


def _missing_step_files(plan):
    """按**刚重建的计划**列出产出还缺的文件名（--only-missing 用）。

    2026-12-13 厅长：「重跑的时候都要重新生成计划」——补跑清单不能在服务端用旧计划算，
    必须由引擎扫描完最新素材、rebuild 之后现场算（1000172 视频图4 就是这样漏掉的）。
    """
    out = plan.get("out") or ""
    miss = []
    for s in plan.get("steps") or []:
        if s.get("kind") == "pil":
            continue
        fs = []
        if s.get("kind") == "minimal":
            fs = [os.path.join(out, it["file"]) for it in (s.get("items") or []) if it.get("file")]
        else:
            for k in ("file", "out_img", "out_jpg", "out"):
                v = s.get(k)
                if v:
                    fs = [v if os.path.isabs(str(v)) else os.path.join(out, str(v))]
                    break
        if not fs:
            continue
        if all(os.path.exists(f) for f in fs):
            continue
        for f in fs:
            n = os.path.basename(f)
            if not os.path.exists(f) and n not in miss:
                miss.append(n)
    return miss


def _apply_fix_shift(plan, only):
    """把人工位移套到 `--only` 命中的 top 步骤上（2026-12-13 厅长：不受任何限制）。

    实现：`minimal.fitSO()` 里 `off_x` 在 cover 模式下会被**夹紧**到 `[bw-nw, 0]`
    （素材刚好铺满时区间退化成 [0,0] → 位移永远无效）。这里
      1) 打开 `job["allow_over"] = True`（跳过夹紧，缺口由 bg_image 边缘延展层盖住）；
      2) 把 `shift_dx`（成品像素）按 `canvas_w/out_w` 换算成母版像素，累加进 `photos[].off_x`。
    不做任何间隙/边界校验 —— 用户填多少就移多少。
    """
    dx = _fix_shift_dx()
    if not dx or abs(dx) < 1:
        return 0
    pats = _only_keys(only)
    n = 0
    for s in plan.get("steps") or []:
        if s.get("kind") != "top" or not _only_hit(s, pats):
            continue
        job = s.get("job") or {}
        cw = float((s.get("canvas") or [0, 0])[0] or 0)
        _rs = job.get("resize") or []
        ow = float(_rs[0] if _rs else cw) or cw
        sc = (cw / ow) if (cw and ow) else 1.0
        ox = dx * sc
        job["allow_over"] = True
        for ph in (job.get("photos") or []):
            try:
                ph["off_x"] = float(ph.get("off_x") or 0) + ox
            except (TypeError, ValueError):
                ph["off_x"] = ox
        n += 1
        print("   · 人工位移 %+dpx 已应用到「%s」（off_x=%+.1f 母版px，已放开夹紧，不校验间隙）"
              % (dx, str(s.get("label"))[:16], ox))
    return n


def main():
    os.environ.setdefault("PSRUN_ROWS", os.path.join(HERE, "feishu_rows.jsonl"))
    ap = argparse.ArgumentParser()
    ap.add_argument("num")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--src")
    ap.add_argument("--out")
    ap.add_argument("--only", default="")
    ap.add_argument("--only-missing", dest="only_missing", action="store_true",
                    help="只跑「产出文件还不存在」的步骤；清单按**本次重建的计划**算"
                         "（服务端中断续跑 / 补料后重出用）")
    ap.add_argument("--move-detail", action="store_true")
    ap.add_argument("--tpl", default=None,
                    help="强制主图1模板 S01–S07 / blank（默认用飞书「主图1模板」）")
    ap.add_argument("--v3tpl", default=None,
                    help="强制视频图3模板 S01/S02（默认用飞书「视频图3模板」）")
    ap.add_argument("--v3img", default=None,
                    help="视频图3 用指定图片（覆盖素材，用于试做窗口版等）")
    # 2026-12-07 厅长：「每个图片都需要留 psd 文件」→ 默认全留，
    # 需要省空间时显式加 --no-all-psd。
    # 2026-12-08：默认值改读 render.save_psd（配置项统一管三条链路）。
    try:
        import appconfig  # noqa: WPS433
        _cfg_all_psd = bool(appconfig.get("render.save_psd", True))
    except Exception:  # noqa: BLE001
        _cfg_all_psd = True
    ap.add_argument("--all-psd", dest="all_psd", action="store_true", default=_cfg_all_psd,
                    help="每张图都留 PSD（默认读 render.save_psd，当前 %s）" % _cfg_all_psd)
    ap.add_argument("--no-all-psd", dest="all_psd", action="store_false",
                    help="不全部留 PSD（只主图1，旧行为）")
    ap.add_argument("--psd3", action="store_true",
                    help="主图1/视频图1/长图 三张都留 PSD（默认只主图1，T26）")
    ap.add_argument("--no-detail", action="store_true",
                    help="不搬详情页（对照批跑必须加，否则会把素材里的 790 目录 rename 走）")
    a = ap.parse_args()
    if not a.all_psd:
        print("⚠ 本次未全量留 PSD（--no-all-psd 或 render.save_psd=false）：只主图1 留 PSD")

    plan = build(a.num, a.src, a.out, tpl=a.tpl, v3tpl=a.v3tpl, v3img=a.v3img,
                 all_psd=a.all_psd, hero3_psd=a.psd3)
    # 2026-12-13 厅长：重跑一律按**最新素材重建的计划**算补跑清单
    if getattr(a, "only_missing", False):
        _miss = _missing_step_files(plan)
        if not _miss:
            _write_plan(plan)
            print("\n· --only-missing：计划 %d 步的产出都在磁盘上，无需补跑" % len(plan.get("steps") or []))
            return 0
        a.only = ",".join(_miss)
        print("\n· --only-missing：按最新计划补 %d 张（%s）"
              % (len(_miss), "、".join(_miss[:10]) + ("…" if len(_miss) > 10 else "")))
    # 2026-12-13 厅长：小字抽屉的人工位移**不受任何限制** → 上衣链路也要照做
    _apply_fix_shift(plan, a.only)
    _write_plan(plan)          # 2026-12-07：need → out 落盘，页面端/补跑不再漂到 款号-1
    print_plan(plan)
    # T30 级①（2026-11-09 厅长规定）：素材目录一张图都没有 → 停止任务
    if not plan.get("src_images"):
        print("\n⛔ 素材为空 → 任务停止（T30 / E185）")
        print("   素材目录：%s" % plan.get("src"))
        print("   递归找不到任何图片（jpg/jpeg/png/webp/tif）。")
        print("   已做：不建输出目录、不连接 PS、不搬详情页、不回写飞书。")
        print("   补齐「SKU素材 / 主图素材 / 视频图素材」后重跑。")
        return 2
    if a.plan or not a.run:
        return 0

    if plan["missing"]:
        print("\n⚠ 缺料 %d 项 → 按 T30 只出有素材的图（残套，不写飞书、不算交付）。"
              % len(plan["missing"]))

    import ps_com
    ps = ps_com.PSCom()
    for d in ps.list_documents():
        try:
            ps.activate_document(d["name"])
            ps.close(save=False)
        except Exception:  # noqa: BLE001
            pass

    okn = 0
    matched = 0
    only_pats = _only_keys(a.only)
    for s in plan["steps"]:
        if not _only_hit(s, only_pats):
            continue
        matched += 1
        try:
            ok, msg = run_step(ps, s, plan)
        except Exception as exc:  # noqa: BLE001  E120：遇错不停
            ok, msg = False, repr(exc)[:300]
        print("%s %-12s %s" % ("✓" if ok else "✗", s["label"], "" if ok else msg))
        if ok:
            okn += 1
        else:
            plan["issues"].append({"kind": "失败步骤", "msg": "%s：%s" % (s["label"], msg)})

    # 2026-12-09 厅长：--only 一个步骤都没命中 = 空跑，必须判失败（原来记 ok，页面看不出没跑）
    if only_pats and matched == 0:
        # 2026-12-10 厅长：--only 里的名字可能全是**别的引擎**产的（如 alpha_* 只有 suite 产），
        # 这时 top_suite 匹配 0 步是正常的，**不能判失败**（否则整批空跑，主图1/视频图1/长图
        # 一张都不出，1000119 实测）。只提示，退出码 0，由 server 汇总判断。
        print("  计划里现有步骤：%s" % "、".join(str(x.get("label")) for x in plan["steps"][:20]))
        print("· --only 在 top_suite 没匹配到步骤（可能由 suite 产出）：%s" % ", ".join(only_pats))
        return 0

    # 详情页（E122）—— 只在**生产输出目录**搬，试跑（--out 到临时目录）不动素材
    if a.no_detail:
        print("（--no-detail：跳过详情页搬移）")
    elif os.path.abspath(plan["out"]).replace("\\", "/").startswith(
            suite.OUT_ROOT.replace("\\", "/")):
        try:
            moved = suite.move_detail_pages(plan["src"], plan["out"], plan)
            if moved:
                print("✓ 详情页 → 790/（%s）" % moved)
        except Exception as exc:  # noqa: BLE001
            plan["issues"].append({"kind": "详情页", "msg": repr(exc)[:200]})
    else:
        print("（试跑：跳过详情页搬移，避免动素材）")

    if plan["issues"] or plan["warnings"]:
        suite.write_issues(plan)
        print("→ 问题汇总 %s/_问题汇总.md" % plan["out"])
    print("完成 %d / %d 步%s" % (okn, len(plan["steps"]),
                              ("（--only 命中 %d 步）" % matched) if only_pats else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
