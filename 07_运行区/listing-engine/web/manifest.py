"""生成上架脚本（listing.mjs）要的 manifest。

数据来源：
  - 项目登记（档口/款号/前缀/颜色/尺码/成本价）
  - data/<档口>-<款号>-llm.json（LLM 读图结果：尺码表 + 尺码表在第几张）
  - rules 兜底表（备注 / 身高体重）

产物：data/<档口>-<款号>-manifest.json
"""
import json
import os
import re
import datetime
import hashlib
from pathlib import Path

import rules
import config
from gen_size import chart_grid

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = str(config.DATA_DIR)
RUN_DIR = str(config.RUNTIME_DIR)
SCRIPT = str(config.AUTOMATION_SCRIPT)

# 平台尺码表 5 列 ← LLM 识别的列名映射
COL_ALIAS = {
    "腰围": ["腰围", "腰"],
    "臀围": ["坐围", "臀围", "坐围/臀围"],
    "裤长": ["裤长", "裤长(cm)", "外长"],
}



# 上架要逐项填的属性字段（顺序即填表顺序）
ATTR_FIELDS = [
    "腰型", "裤型", "裤长", "裤脚口款式", "裤门襟",
    "弹力", "风格", "图案", "流行元素", "服饰工艺",
    "功能", "下摆设计", "服装口袋样式", "组合件数",
    "适用人群", "面料材质", "材质成分含量",
    "厚度", "是否加绒", "是否加大码", "适用季节",
    "产地", "商品类型", "安全等级", "上市时间", "货号",
]

# 这些字段即使有值也不往页面填（页面自动生成 / 别处处理）
ATTR_SKIP = {
    "商品标题", "导购短标题", "颜色分类", "颜色分类·添加规格图",
    "尺码分类·添加规格图", "尺码大小", "尺码表数值", "尺码备注",
    "价格", "现货库存", "商家编码",
}


def read_fields(xlsx_path, fields_order=None, values_wl=None, dropped=None, category=""):
    """从基础信息表读「字段 -> 最终值」。

    fields_order: 该类目的字段集（决定哪些字段会被读、按什么顺序）；空则用 ATTR_FIELDS
    values_wl:    {字段: [合法值...]}；非空时做值校验，不在白名单的值丢弃并记入 dropped
    dropped:      list，收集被丢弃的「字段=值」及原因
    """
    fields_order = fields_order or ATTR_FIELDS
    dropped = dropped if dropped is not None else []
    if not os.path.exists(xlsx_path):
        return {}
    try:
        import openpyxl
        wb = openpyxl.load_workbook(xlsx_path, data_only=True)
        ws = wb.active
    except Exception:
        return {}

    raw = {}
    for r in range(1, min(ws.max_row, 200) + 1):
        f = ws.cell(r, 1).value
        v = ws.cell(r, 2).value
        if not f:
            continue
        f = str(f).strip()
        if f in ATTR_SKIP:
            continue
        if f not in fields_order:
            # 该字段不属于当前类目（如把「腰型」填到 POLO衫 上）→ 丢弃并留痕
            if f in ATTR_FIELDS and category:
                dropped.append(f"{f}={v}（{category} 类目无此字段）")
            continue
        if v is None or str(v).strip() == "":
            continue
        val = str(v).strip()
        if values_wl and values_wl.get(f):
            parts = [x for x in re.split(r"[、,，/]", val) if x.strip()]
            ok = [x for x in parts if x.strip() in values_wl[f]]
            bad = [x for x in parts if x.strip() not in values_wl[f]]
            if bad:
                dropped.append(f"{f}={val}（白名单无：{'、'.join(x.strip() for x in bad)}）")
            if not ok:
                continue
            val = ok[0].strip() if len(ok) == 1 else "、".join(x.strip() for x in ok)
        raw[f] = val

    return {f: raw[f] for f in fields_order if f in raw}


def _min_of(val):
    """'165-170' / '165~170' / 165 → 165"""
    if val is None or val == "":
        return None
    s = str(val).strip()
    nums = re.findall(r"\d+(?:\.\d+)?", s)
    if not nums:
        return None
    v = float(nums[0])
    return int(v) if v == int(v) else v


def _pick_column(columns, key):
    for i, c in enumerate(columns or []):
        cc = str(c).replace(" ", "").replace("（cm）", "").replace("(cm)", "")
        for alias in COL_ALIAS[key]:
            if alias in cc:
                return i
    return None


def read_recognition(cache):
    try:
        result = Path(cache).read_text(encoding="utf-8")
        data = json.loads(result)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def material_recognition(project, out_dir):
    stem = f"{project['stall']}-{project['style_no']}"
    directory = Path(out_dir)
    recognition = read_recognition(directory / f"{stem}-llm.json")
    source = (recognition.get("_meta") or {}).get("source_dir")
    if not source:
        source = read_recognition(directory / f"{stem}-manifest.json").get("src")
    if source and Path(source) != Path(project["path_norm"]):
        return {}
    return recognition


def build_chart(recognition, sizes, category, det_files):
    """Resolve size previews and return the detail images that supplied them."""
    chart = {}
    notes = {}
    sc = recognition.get("size_chart") or {}
    _, size_imgs = rules.size_image_info(det_files, recognition)
    headers, resolved_rows = chart_grid(sizes, category, sc)
    measure_indices = [_pick_column(headers[1:-3], field) for field in ("腰围", "臀围", "裤长")]
    for code, *values, height, weight, note in resolved_rows:
        measurements = [_min_of(values[i]) if i is not None else None for i in measure_indices]
        chart[code] = [*measurements, _min_of(height), _min_of(weight)]
        notes[code] = note

    return chart, notes, size_imgs, bool(sc.get("found"))


WL_JSON = str(config.REFERENCES_DIR / "field-whitelist.json")


def load_wl_json():
    """读 data/field-whitelist.json。"""
    if not os.path.exists(WL_JSON):
        return {}
    try:
        with open(WL_JSON, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def fields_for(category):
    """按类目取 (字段顺序表, 值白名单)。类目未知回退休闲裤字段集 + 空值白名单。"""
    cats = (load_wl_json().get("categories") or {})
    cat = cats.get(category) or {}
    order = cat.get("fields_order") or []
    vals = cat.get("values") or {}
    if not order:
        return list(ATTR_FIELDS), {}
    return list(order), vals


def top_recognition_fields(category):
    if category not in config.TOP_CATEGORY_ALIASES:
        return []
    reserved = ATTR_SKIP | {"品牌", "货号", "产地", "安全等级", "安全类别", "上市时间", "面料材质",
                            "材质成分含量", "里料材质", "里料材质成分含量", "辅料材质", "裤长"}
    return [field for field in fields_for(category)[0] if field not in reserved]


def load_whitelist(category="休闲裤"):
    """兼容旧调用：返回该类的 {字段: [合法值]}。"""
    _, vals = fields_for(category)
    if vals:
        return vals
    fp = str(config.REFERENCES_DIR / "字段值白名单.md")
    wl = {}
    if os.path.exists(fp):
        try:
            for line in open(fp, encoding="utf-8"):
                m = re.match(r"^- \*\*(.+?)\*\*[（(]?\d*[）)]?[:：](.*)$", line.strip())
                if m:
                    key = m.group(1).strip()
                    v2 = [v.strip() for v in re.split(r"[、,]", m.group(2)) if v.strip()]
                    if key and v2:
                        wl[key] = v2
        except Exception:
            pass
    return wl


def validate_cached_category(project):
    category = project.get("category")
    if category not in config.LISTING_CATEGORIES:
        raise ValueError("请先在需求中选择商品类目")
    data = material_recognition(project, config.project_dir(project["id"]))
    name = str((data.get("text_read") or {}).get("商品品名") or "").strip()
    upper = re.search(r"上衣|毛衣|毛针织衫|针织衫|羊毛衫|羊绒衫|开衫|卫衣|绒衫|帽衫|衬衫|衬衣|夹克|羽绒服|棉服|棉衣|T恤|POLO衫", name, re.I)
    pants = re.search(r"裤", name)
    if bool(upper) == bool(pants):
        return
    if bool(upper) != (category in config.TOP_CATEGORY_ALIASES):
        raise ValueError(f"识图品名「{name}」与登记类目「{category}」不一致，请核对类目和资料后再上架")


def build(proj, settings=None, out_dir=None):
    """proj 需已 enrich（含 colors/sizes/price_*）。返回 (manifest dict, path)。"""
    out_dir = str(out_dir or config.project_dir(proj["id"]))
    settings = settings or {}
    stall = proj["stall"]
    style = proj["style_no"]
    stem = f"{stall}-{style}"

    colors = proj.get("colors") or []
    sizes = proj.get("sizes") or rules.DEFAULT_SIZES

    # 全属性（来自基础信息表）：按类目取字段集，并按该类值白名单校验
    category = proj.get("category") or "休闲裤"
    fields_order, values_wl = fields_for(category)
    dropped_fields = []
    base_file = Path(out_dir) / f"{stem}-基础信息表.xlsx"
    base_digest = hashlib.sha256(base_file.read_bytes()).hexdigest() if base_file.is_file() else None
    fields = read_fields(base_file,
                         fields_order=fields_order, values_wl=values_wl,
                         dropped=dropped_fields, category=category)
    top_categories = config.TOP_CATEGORY_ALIASES.get(category)
    if not fields and not top_categories:
        fields = {"\u539a\u5ea6": "\u52a0\u7ed2\u52a0\u539a\u6b3e" if any(c.get("fleece") for c in colors) else "\u539a\u6b3e",
                  "\u662f\u5426\u52a0\u7ed2": "\u662f" if any(c.get("fleece") for c in colors) else "\u5426"}

    fields_raw = dict(fields)
    if not top_categories:
        fields_raw = read_fields(base_file,
                                 fields_order=fields_order, category=category)

    # 主图视频：目录里找 mp4（可能命名不完全一致）
    video = ""
    for cand in ("\u89c6\u9891.mp4", "\u4e3b\u56fe\u89c6\u9891.mp4", "video.mp4"):
        fp = os.path.join(proj["path_norm"].replace("/", os.sep), cand)
        if os.path.exists(fp):
            video = fp
            break

    det_dir = Path(proj["path_norm"]) / "790"
    det_files = rules.detail_image_files(proj["path_norm"]) if det_dir.is_dir() else []
    recognition = material_recognition(proj, out_dir)
    chart, notes, size_imgs, chart_found = build_chart(recognition, sizes, category, det_files)
    size_img = size_imgs[0] if size_imgs else ""

    hhmm = datetime.datetime.now().strftime("%Y%m%d%H%M%S%f")
    man = {
        "id": proj["id"],
        "stall": stall,
        "style_no": style,
        "pref": proj.get("pref") or "",
        "profile": settings.get("browser_profile") or "Profile 1",
        "task_name": f"{config.TASK_PREFIX}{proj['id']}-{re.sub(r'[^A-Za-z0-9_-]', '_', style)}-{hhmm}",
        "src": proj["path_norm"],
        "out_dir": out_dir,
        "xlsx": os.path.join(out_dir, f"{stem}-价格库存商品编码表.xlsx"),
        # 「建议补充区」要上传的 4 样（2026-12-13 厅长口径）
        "tag": os.path.join(proj["path_norm"].replace("/", os.sep), "0吊牌.jpg"),
        "base_xlsx": str(base_file),
        "base_digest": base_digest,
        "size_xlsx": os.path.join(out_dir, f"{stem}-尺码表.xlsx"),
        "spec_xlsx": os.path.join(out_dir, f"{stem}-商品规格.xlsx"),
        "title": "",
        "short_title": "",
        "title_short": "",
        "size_img_abs": os.path.join(proj["path_norm"].replace("/", os.sep), size_imgs[0].replace("/", os.sep)) if size_imgs else "",
        "size_imgs_abs": [os.path.join(proj["path_norm"].replace("/", os.sep), x.replace("/", os.sep)) for x in size_imgs],
        "log": os.path.join(out_dir, f"{style}-run.log"),
        "colors": colors,
        "sizes": sizes,
        "notes": notes,
        "chart": chart,
        "fields": fields,
        "fields_raw": fields_raw,
        "video": video,
        "item_no": rules.project_item_no(proj),
        "size_img": size_img,
        "size_imgs": size_imgs,
        "short_title": "",
        "chart_found": chart_found,
        "fields_whitelist": values_wl,
        "category": category,
        "fields_dropped": dropped_fields,
        "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    if top_categories:
        man["top_category_aliases"] = top_categories

    path = os.path.join(out_dir, f"{stem}-manifest.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)
    return man, path


def command(manifest_path):
    """生成启动命令的环境变量片段（供 schtasks 用）。"""
    return f'MANIFEST={manifest_path}'
