# -*- coding: utf-8 -*-
"""preflight.py —— 出图前体检：把「跑到一半才炸」的问题提前到点击之前。

六项：
  1. contract  字段规范（复用 input_contract，与 suite 入口同一份数据）
  2. template  模板可用（编号在母版库存在、三比例是否齐）
  3. material  素材完整（目录在、三个子目录在、每个颜色有 SKU 图）
  4. spec      几何缓存时效（spec 是否落后母版 psd = E96）
  5. disk      磁盘余量（PS scratch 曾把 C 盘吃到 6.4GB）
  6. output    预估产出（常规/加绒 SKU 张数）

设计约束：
  · **不调 build_plan**（那要扫素材+算位移，5–10 秒）；本模块要秒级返回；
  · 每项独立 try，单项异常不影响其它项；
  · 返回结构固定，前端不需要判断字段是否存在。
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import appconfig  # noqa: E402

MASTERS = appconfig.path("paths.masters", r"D:/psrun/07_运行区/masters")
SPEC_DIR = appconfig.path("paths.specs", os.path.join(HERE, "specs"))
RATIOS = ("1比1", "3比4", "2比3")
MIN_FREE_GB = int(appconfig.get("preflight.min_free_gb", 15))


def _item(msg, level="error", field="", code=""):
    return {"msg": msg, "level": level, "field": field, "code": code}


def _check(key, label, fn, *args):
    try:
        ok, items = fn(*args)
    except Exception as e:  # noqa: BLE001
        return {"key": key, "label": label, "ok": False,
                "items": [_item("检查失败：%s" % str(e)[:120], "error")]}
    return {"key": key, "label": label, "ok": ok, "items": items}


# ---------------------------------------------------------------- 1 契约
def _contract(rec):
    from input_contract import validate_row
    items = []
    for i in validate_row(rec):
        items.append(_item(i["hint"], i["severity"], i["field"], i["code"]))
    errs = [i for i in items if i["level"] == "error"]
    return (not errs), items


# ---------------------------------------------------------------- 2 模板
def _template_parts(name):
    """返回该模板在母版库里的实际文件名（按比例），缺的返回 None。"""
    import masterpath as mp
    out = {}
    for r in RATIOS:
        hit = mp.resolve("%s_%s" % (name, r)) if name else None
        out[r] = os.path.basename(hit) if hit else None
    return out


def _template(rec):
    import masterpath as mp
    items = []
    ok = True
    for field, label in (("主图1模板", "主图1"), ("视频图2模板", "视频图2"),
                         ("视频图3模板", "视频图3")):
        name = str(rec.get(field) or "").strip()
        name = re.sub(r"[\[\]'\" ]", "", name)
        if not name:
            items.append(_item("%s 未填，走默认" % label, "info", field))
            continue
        if label == "视频图3":
            hit = mp.resolve("视频图3/%s" % name) or mp.resolve(name)
            if hit:
                items.append(_item("%s = %s" % (label, os.path.basename(hit)), "info", field))
            else:
                ok = False
                items.append(_item("%s「%s」在母版库找不到" % (label, name), "error", field,
                                   "NOT_IN_ENUM"))
            continue
        parts = _template_parts(name)
        if not any(parts.values()):
            ok = False
            items.append(_item("%s「%s」在母版库找不到" % (label, name), "error", field,
                               "NOT_IN_ENUM"))
            continue
        miss = [r for r, v in parts.items() if not v]
        if miss:
            ok = False
            items.append(_item("%s %s 缺 %s（现有 %s）"
                               % (label, name, "/".join(miss),
                                  "/".join(r for r, v in parts.items() if v)),
                               "error", field, "RATIO_MISSING"))
        else:
            items.append(_item("%s %s 三比例齐全" % (label, name), "info", field))
    return ok, items


# ---------------------------------------------------------------- 3 素材
def _dir(src, *names):
    for n in names:
        p = os.path.join(src, n)
        if os.path.isdir(p):
            return p
    return None


def _imgs(d):
    if not d:
        return []
    ext = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff")
    return [f for f in os.listdir(d) if f.lower().endswith(ext) and not f.startswith("~$")]


def _material(rec, src):
    """只做「在不在、够不够」的粗检；精确缺料仍由 --plan 报。"""
    from suite import color_key
    items = []
    if not src:
        return False, [_item("素材路径为空", "error", "素材路径")]
    if not os.path.isdir(src):
        return False, [_item("素材目录不存在：%s" % src, "error", "素材路径")]

    raw = str(rec.get("颜色") or "")
    craw = [c.strip() for c in re.split(r"[\r\n,，、;；/\s]+", raw) if c.strip()]
    fleece_cols, colors = [], []
    for c in craw:
        base = re.sub(r"加绒$", "", c).strip()
        if base and base != c:
            fleece_cols.append(base)
        nm = base or c
        if nm and color_key(nm) not in [color_key(x) for x in colors]:
            colors.append(nm)

    sku = _dir(src, "SKU素材", "SKU图素材")
    main = _dir(src, "主图素材")
    vdo = _dir(src, "视频图素材")
    # 2026-11-22（需求221）：供应商常把图片平铺在根目录，没有三个子夹。
    # 与 suite.scan 同一口径：按文件名归类，别在这里误报「缺」。
    # 2026-11-22 晚：子夹**存在但为空**也算平铺；视频图素材是非必须的（缺就用主图素材顶）。
    flat = not (_imgs(sku) or _imgs(main) or _imgs(vdo))
    if flat:
        files = _imgs(src)
        f_main = [f for f in files if "主图" in f or "白底" in f]
        f_vid = [f for f in files if "视频图" in f]
        f_sku = [f for f in files if f not in f_main and f not in f_vid]
        items.append(_item(
            "素材目录是平铺的（无 主图/视频图/SKU 子夹）→ 按文件名归类：主图 %d / 视频图 %d / SKU %d"
            % (len(f_main), len(f_vid), len(f_sku)), "info"))
    else:
        for label, d in (("SKU素材", sku), ("主图素材", main)):
            items.append(_item("%s：%s" % (label, "在" if d else "缺"),
                               "info" if d else "warn"))
        items.append(_item(
            "视频图素材：%s" % ("在" if _imgs(vdo) else "缺（非必须 → 用主图素材出视频图）"),
            "info"))

    ok = True
    if sku or flat:
        have = {color_key(os.path.splitext(os.path.basename(f))[0])
                for f in (f_sku if flat else _imgs(sku))}
        lack = [c for c in colors if color_key(c) not in have]
        if lack:
            ok = False
            items.append(_item("SKU 缺色图：%s" % "、".join(lack), "error", "颜色",
                               "MATERIAL_MISSING"))
        else:
            items.append(_item("SKU %d 色齐全" % len(colors), "info"))
    _n_main = len(f_main) if flat else (len(_imgs(main)) if main else 0)
    if _n_main:
        items.append(_item("主图素材 %d 张" % _n_main, "info" if _n_main >= 5 else "warn"))
    return ok, items


# ---------------------------------------------------------------- 4 坐姿
def _main_photo(src):
    """主图1 素材（与 suite 的排序口径一致：主图素材里「主图 (1)」优先）。"""
    d = _dir(src, "主图素材")
    if not d:
        # 平铺目录：主图就在根目录
        if not any(os.path.isdir(os.path.join(src, n)) for n in
                   ("视频图素材", "SKU素材", "SKU图素材", "SKU图")):
            d = src
        else:
            return None
    imgs = [f for f in _imgs(d) if "小图" not in f and "视频图" not in f and "白底" not in f]
    if not imgs:
        return None
    def _key(f):
        s = os.path.splitext(f)[0].replace(" ", "")
        return (0 if s in ("主图(1)", "主图1") else 1, s)
    return os.path.join(d, sorted(imgs, key=_key)[0])


def _sitting(rec, src):
    """坐姿/近景素材只能套空白模板 M69（2026-11-21 用户规定）。

    判据 = 主体人物框 宽/高（ps_bbox 缓存，秒级）。站立全身 0.37–0.65，坐姿/近景 0.94+。
    这里只**提示**；真正的强制切换在 suite.build_plan（会自动改 M69 并写问题汇总）。
    """
    p = _main_photo(src)
    if not p:
        return True, [_item("找不到主图1 素材，跳过坐姿判定", "info")]
    try:
        import ps_bbox
        ratio = ps_bbox.person_ratio(p)
    except Exception as e:  # noqa: BLE001
        return True, [_item("坐姿判定跳过：%s" % str(e)[:80], "info")]
    if ratio is None:
        return True, [_item("主图1 还没量过主体（首次开跑会量），暂不判坐姿", "info")]
    thr = float(appconfig.get("acceptance.sitting_ratio_max", 0.8))
    master = re.sub(r"[\[\]'\" ]", "", str(rec.get("主图1模板") or "").strip())
    if ratio >= thr:
        if master.upper().startswith("M69"):
            return True, [_item("坐姿/近景素材（宽高比 %.2f）→ 空白模板 %s，符合"
                                % (ratio, master), "info", "主图1模板")]
        return True, [_item(
            "坐姿/近景素材（人物框宽高比 %.2f ≥ %.2f）：只能套空白模板 M69，"
            "当前填的是 %s → 开跑会自动改 M69" % (ratio, thr, master or "空（默认）"),
            "warn", "主图1模板", "SITTING_NEEDS_BLANK")]
    return True, [_item("站立素材（人物框宽高比 %.2f）→ 可套 %s"
                        % (ratio, master or "任意模板"), "info", "主图1模板")]


# ---------------------------------------------------------------- 5 spec
def _spec(rec):
    import masterpath as mp
    items = []
    stale, fresh_need = [], []
    names = set()
    for field in ("主图1模板", "视频图2模板"):
        n = re.sub(r"[\[\]'\" ]", "", str(rec.get(field) or "").strip())
        if n:
            names.add(n)
    for n in names:
        for r in RATIOS:
            psd = mp.resolve("%s_%s" % (n, r))
            if not psd:
                continue
            sp = os.path.join(SPEC_DIR, "%s_%s.json" % (n, r))
            if not os.path.exists(sp):
                # 从没抽过：首次出图会自动生成，不算问题
                fresh_need.append("%s_%s" % (n, r))
            elif os.path.getmtime(sp) < os.path.getmtime(psd):
                d = (os.path.getmtime(psd) - os.path.getmtime(sp)) / 86400.0
                stale.append("%s_%s（落后 %.1f 天）" % (n, r, d))
    if stale:
        items.append(_item("几何缓存过期：%s" % "、".join(stale[:6]) +
                           ("…" if len(stale) > 6 else ""), "warn", "", "E96"))
    if fresh_need:
        items.append(_item("首次出图会自动抽取：%s" % "、".join(fresh_need[:6]) +
                           ("…" if len(fresh_need) > 6 else ""), "info"))
    if not stale and not fresh_need:
        items.append(_item("几何缓存均为最新", "info"))
    return (not stale), items


# ---------------------------------------------------------------- 5 磁盘
def _disk(_=None):
    import shutil
    items = []
    ok = True
    for d in ("C", "D", "E"):
        try:
            _t, _u, free = shutil.disk_usage(d + ":/")
        except Exception:  # noqa: BLE001
            continue
        gb = free / 2 ** 30
        lvl = "error" if gb < MIN_FREE_GB else ("warn" if gb < MIN_FREE_GB * 2 else "info")
        if lvl == "error":
            ok = False
        items.append(_item("%s 盘剩余 %.1f GB" % (d, gb), lvl))
    return ok, items


# ---------------------------------------------------------------- 6 产出
def _output(rec):
    from suite import flame_variant
    raw = str(rec.get("颜色") or "")
    craw = [c.strip() for c in re.split(r"[\r\n,，、;；/\s]+", raw) if c.strip()]
    fleece_cols, colors = [], []
    for c in craw:
        base = re.sub(r"加绒$", "", c).strip()
        if base and base != c:
            fleece_cols.append(base)
        nm = base or c
        if nm and nm not in colors:
            colors.append(nm)
    sv = flame_variant(str(rec.get("sku火焰组件") or "").strip().strip("[]'\""))
    fleece_on = sv is not None and sv >= 1
    n_sku = len(colors) + (len(fleece_cols) if fleece_on else 0)
    items = [_item("常规 SKU %d 张" % len(colors), "info")]
    if fleece_cols:
        if fleece_on:
            items.append(_item("加绒 SKU %d 张（%s）"
                               % (len(fleece_cols), "、".join(fleece_cols)), "info"))
        else:
            items.append(_item("颜色列写了加绒（%s），但 sku火焰组件=%s 不开加绒 → 不会出加绒图"
                               % ("、".join(fleece_cols), rec.get("sku火焰组件")),
                               "warn", "sku火焰组件", "FLEECE_OFF"))
    items.append(_item("合计约 %d 张（含主图/视频图/长图/吊牌）" % (n_sku + 15), "info"))
    return True, items


# ---------------------------------------------------------------- 入口
def run(rec, src=None, need=None):
    """rec = 飞书行 dict；src 可覆盖素材路径。返回结构化体检单。"""
    import suite
    need = need or str(rec.get("需求编号") or "")
    style = str(rec.get("款号") or "")
    store = str(rec.get("档口名") or "")
    src = src or suite.clean_src_path(str(rec.get("素材路径") or ""))

    checks = [
        _check("contract", "字段规范", _contract, rec),
        _check("template", "模板可用", _template, rec),
        _check("sitting", "坐姿判定", _sitting, rec, src),
        _check("material", "素材完整", _material, rec, src),
        _check("spec", "几何缓存", _spec, rec),
        _check("disk", "磁盘余量", _disk),
        _check("output", "预估产出", _output, rec),
    ]
    errs = sum(1 for c in checks for i in c["items"] if i["level"] == "error")
    warns = sum(1 for c in checks for i in c["items"] if i["level"] == "warn")
    return {"need": need, "style": style, "store": store, "src": src,
            "ok": errs == 0, "errors": errs, "warns": warns, "checks": checks}


if __name__ == "__main__":
    import json
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import suite
    for n in sys.argv[1:]:
        rec = suite.read_feishu(n)
        r = run(rec)
        print("=== 需求 %s（%s / %s）→ %s（error %d / warn %d）"
              % (n, r["style"], r["store"], "可开跑" if r["ok"] else "不可开跑",
                 r["errors"], r["warns"]))
        for c in r["checks"]:
            print("  [%s] %s" % ("✓" if c["ok"] else "✗", c["label"]))
            for i in c["items"]:
                if i["level"] != "info":
                    print("      %-5s %s" % (i["level"], i["msg"]))
