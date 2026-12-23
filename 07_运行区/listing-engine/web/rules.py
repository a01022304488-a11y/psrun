# -*- coding: utf-8 -*-
"""业务规则：路径解析 / 价格档 / 编码 / 兜底尺码表 / 素材扫描。"""
import json
import os
import re
import stat
from pathlib import Path

# ---------- 成本价 → 上架价（AGENTS.md §3 固化） ----------
TIERS = [
    (13, 20, 109), (21, 27, 119), (28, 34, 129), (35, 41, 139),
    (42, 48, 149), (49, 55, 159), (56, 62, 169), (63, 69, 179),
    (70, 76, 189), (77, 83, 199), (84, 90, 209), (91, 97, 219),
    (98, 104, 229), (105, 111, 369), (112, 118, 379), (119, 125, 389),
    (126, 132, 399), (133, 139, 409), (140, 146, 419), (147, 153, 429),
    (154, 160, 439), (161, 167, 449), (168, 174, 459),
]


def price_of(cost):
    """成本价查档；不在表里就取最接近档或原价向上取整到 9。"""
    if cost is None or cost == "":
        return None
    c = float(cost)
    for lo, hi, p in TIERS:
        if lo <= c <= hi:
            return p
    if c < TIERS[0][0]:
        return TIERS[0][2]
    return TIERS[-1][2]


def sale_price(project, fleece=False):
    variant = "fleece" if fleece else "normal"
    direct = project.get("sale_" + variant)
    return direct if direct is not None else price_of(project.get("cost_" + variant))


# ---------- 裤装字母码兜底（skill 尺码兜底表 §1 / §1A） ----------
FALLBACK_WEIGHT = {
    "S": "80-90", "M": "90-110", "L": "110-125", "XL": "125-145",
    "2XL": "145-160", "3XL": "160-180", "4XL": "180-210",
    "5XL": "210-230", "6XL": "230-250",
}
FALLBACK_HEIGHT = {
    "M": "165-170", "L": "170-175", "XL": "175-180",
    "2XL": "180-185", "3XL": "185-190", "4XL": "190-195",
}
DEFAULT_SIZES = ["M", "L", "XL", "2XL", "3XL", "4XL"]


# ---------- 路径解析 ----------
def parse_path(raw):
    """G:\\3.PS模板\\AI模板\\输出\\观朗\\26611  →  (档口=观朗, 款号=26611)
       G:\\3.PS模板\\AI模板\\输出\\中贯\\9860-1 →  (档口=中贯, 款号=9860)
    """
    s = str(raw or "").strip().strip('"').strip("'")
    if not s:
        return None
    normalized = s.replace("\\", "/")
    norm = re.sub(r"/+", "/", normalized).rstrip("/")
    if normalized.startswith("//"):
        norm = "/" + norm
    p = Path(norm)
    style_dir = p.name
    if not style_dir:
        return None
    style_no = re.sub(r"-\d+$", "", style_dir).strip()
    stall = p.parent.name.strip()
    return {"path_raw": s, "path_norm": norm, "stall": stall,
            "style_no": style_no, "style_dir": style_dir}


def validate_material_source(project):
    """Accept a literal style or the workbench's numbered output folder, e.g. 9025-1."""
    source = parse_path(project.get("path_norm"))
    style = (project.get("style_no") or "").strip()
    stall = (project.get("stall") or "").strip()
    prefix = (project.get("pref") or "").strip()
    if not source or not style or not stall:
        raise ValueError("缺少素材目录、档口或款号，请核对登记信息")
    if (style.casefold() not in {source["style_dir"].casefold(), source["style_no"].casefold()}
            or source["stall"].casefold() not in {stall.casefold(), prefix.casefold()}):
        raise ValueError(f"素材目录 {source['stall']}/{source['style_dir']} 与登记的档口款号 {stall}-{style} 不符，请核对素材路径")
    return source


# ---------- 素材扫描 ----------
# 非颜色素材：主图/视频图/白底/吊牌/长图/已选/透明/800 等
EXCLUDE_COLOR = re.compile(
    r"(^(主图|视频图|白底|吊牌|详情|尺码|长图|已选|透明|800|0)|"
    r"(白底|吊牌|长图|已选|透明)$)", re.I)


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
SIZE_IMAGE_NAME = re.compile(r"尺码|尺寸表|尺寸图|尺寸信息|size[\s_-]*(?:chart|guide|info|table)", re.I)


def detail_image_files(path_norm):
    folder = Path(path_norm) / "790"
    def natural_key(file):
        parts = re.split(r"(\d+)", file.name.casefold())
        return [int(part) if index % 2 else part for index, part in enumerate(parts)], file.name
    return sorted((file for file in folder.iterdir()
                   if file.is_file() and file.suffix.lower() in IMAGE_EXTENSIONS), key=natural_key)


def size_image_info(detail_files, recognition=None, root_candidates=()):
    """Use the exact filenames sent to recognition, even if the directory order later changes."""
    chart = (recognition or {}).get("size_chart") or {}
    names = {file.name for file in detail_files}
    if chart.get("found"):
        metadata = ((recognition or {}).get("_meta") or {}).get("images") or []
        submitted = {str(item.get("idx")): item.get("file") for item in metadata
                     if isinstance(item, dict) and item.get("kind") == "detail"}
        indices = [chart.get("source_index"), *(chart.get("source_indices") or [])]
        match = dict.fromkeys(f"790/{submitted[str(index)]}" for index in indices
                              if isinstance(submitted.get(str(index)), str) and submitted[str(index)] in names)
        if match:
            return "recognized", list(match)
    named = [f"790/{file.name}" for file in detail_files if SIZE_IMAGE_NAME.search(file.stem)]
    named.extend(name for name in root_candidates if SIZE_IMAGE_NAME.search(Path(name).stem))
    if named:
        return "named", named
    if chart.get("found"):
        return "unmapped", []
    if not detail_files:
        return "missing", []
    return ("not_detected" if chart.get("found") is False else "pending"), []


def scan_dir(path_norm, recognition=None):
    """扫素材目录，返回颜色候选 / 各类素材计数。"""
    p = Path(path_norm)
    out = {"exists": False, "colors": [], "main": 0, "t34": 0,
           "detail": 0, "tag": False, "white": False, "video": False,
           "size_img": None, "size_imgs": [], "size_img_state": "missing", "errors": [], "error_kind": ""}
    try:
        status = p.stat()
    except FileNotFoundError:
        drive_available = True
        if p.drive:
            try:
                Path(p.anchor).stat()
            except OSError:
                drive_available = False
        if not drive_available:
            out["error_kind"] = "drive_unavailable"
            out["errors"].append(f"WorkBuddy 上架服务无法访问 {p.drive} 盘，请确认共享盘已连接后重试。")
        else:
            out["error_kind"] = "not_found"
            out["errors"].append("目录不存在，请核对完整路径")
        return out
    except PermissionError:
        out["error_kind"] = "permission_denied"
        out["errors"].append("网页服务没有读取此目录的权限；请在可以访问素材的桌面会话中启动服务。")
        return out
    except OSError as error:
        out["error_kind"] = "access_error"
        out["errors"].append(f"无法访问目录：{error}")
        return out
    if not stat.S_ISDIR(status.st_mode):
        out["error_kind"] = "not_directory"
        out["errors"].append("输入的路径不是文件夹")
        return out
    out["exists"] = True

    try:
        files = [f.name for f in p.iterdir() if f.is_file()]
    except PermissionError:
        out["error_kind"] = "permission_denied"
        out["errors"].append("目录存在，但网页服务没有读取目录内容的权限。")
        return out
    except OSError as e:
        out["error_kind"] = "access_error"
        out["errors"].append(f"读取失败 {e}")
        return out

    size_candidates = []
    for f in files:
        low = f.lower()
        if not low.endswith((".jpg", ".jpeg", ".png")):
            if low.endswith(".mp4"):
                out["video"] = True
            continue
        stem = os.path.splitext(f)[0]
        if re.match(r"^主图\d+$", stem):
            out["main"] += 1
        elif re.match(r"^视频图\d+$", stem):
            out["t34"] += 1
        elif stem in ("800白底", "白底"):
            out["white"] = True
        elif stem in ("0吊牌", "吊牌"):
            out["tag"] = True
        elif SIZE_IMAGE_NAME.search(stem):
            size_candidates.append(f)
        elif EXCLUDE_COLOR.match(stem):
            pass
        else:
            out["colors"].append(stem)

    det = p / "790"
    if det.is_dir():
        try:
            dets = detail_image_files(p)
            out["detail"] = len(dets)
            out["size_img_state"], out["size_imgs"] = size_image_info(dets, recognition, sorted(size_candidates))
        except Exception as e:
            out["errors"].append(f"790 读取失败 {e}")
    else:
        out["errors"].append("缺少 790/ 详情图目录")
        out["size_img_state"], out["size_imgs"] = size_image_info([], recognition, sorted(size_candidates))
    if out["size_imgs"]:
        out["size_img"] = out["size_imgs"][0]

    # 颜色按用户习惯排序：加绒词优先（这里只做去重，加绒标记由页面勾选）
    seen, uniq = set(), []
    for c in out["colors"]:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    out["colors"] = uniq
    return out


def guess_fleece(color_name):
    """文件名带「加绒」就默认勾上加绒。"""
    return "加绒" in color_name


# ---------- 编码 ----------
def item_code(pref, style_no, is_fleece, color, size):
    thick = "绒" if is_fleece else "厚"
    return f"{pref}-{style_no}-{thick}-{color}-{size}"


def item_no(pref, style_no):
    return f"{pref}-{style_no}"


def project_item_no(project):
    return project.get("workbuddy_item_no") or (
        item_no(project["pref"], project["style_no"]) if project.get("pref") else "")


def project_item_code(project, fleece, color, size):
    thick = "绒" if fleece else "厚"
    parent = project_item_no(project) or item_no("", project.get("style_no") or "")
    return f"{parent}-{thick}-{color}-{size}"


# ---------- SKU 展开 ----------
def expand_sku(proj):
    """按 颜色（加绒在前） × 尺码 展开 48 行。"""
    # 优先用 enrich/_hydrate_sku 补全后的内存字段（颜色以素材目录为准、尺码以 AI 码段为准）
    colors = proj.get("colors") if isinstance(proj.get("colors"), list) and proj.get("colors") else json.loads(proj.get("colors_json") or "[]")
    sizes = proj.get("sizes") if isinstance(proj.get("sizes"), list) and proj.get("sizes") else (json.loads(proj.get("sizes_json") or "[]") or DEFAULT_SIZES)
    code_type = proj.get("code_type") or "通用编码"
    baleno_map = proj.get("baleno_map") or {}
    pn = sale_price(proj)
    pf = sale_price(proj, True)

    fleece = [c for c in colors if c.get("fleece")]
    normal = [c for c in colors if not c.get("fleece")]
    rows = []
    for c in fleece + normal:
        name = c["name"]
        is_f = bool(c.get("fleece"))
        for s in sizes:
            general = project_item_code(proj, is_f, name, s)
            rows.append({
                "spec": f"{name}-{s}",
                "color": name,
                "size": s,
                "fleece": is_f,
                "price": pf if is_f else pn,
                "stock": 10000,
                "code": (baleno_map.get((name, s)) or "") if code_type in {"班尼路", "班尼路编码"} else general,
                "general_code": general,
            })
    return rows


def size_block(proj, detail_chart=None):
    """尺码表：详情页有列就用，身高体重兜底补。"""
    sizes = json.loads(proj.get("sizes_json") or "[]") or DEFAULT_SIZES
    out = []
    for s in sizes:
        row = {"size": s,
               "height": FALLBACK_HEIGHT.get(s, ""),
               "weight": FALLBACK_WEIGHT.get(s, ""),
               "note": f"建议{FALLBACK_WEIGHT.get(s, '')}斤" if FALLBACK_WEIGHT.get(s) else ""}
        if detail_chart and s in detail_chart.get("rows", {}):
            row["detail"] = detail_chart["rows"][s]
        out.append(row)
    return out


def _min_num(v):
    """'165-170' → 165；'90-110' → 90"""
    import re as _re
    nums = _re.findall(r"\d+(?:\.\d+)?", str(v or ""))
    if not nums:
        return None
    f = float(nums[0])
    return int(f) if f == int(f) else f


def size_guide(code):
    """单个尺码的备注 + 身高/体重下限（平台尺码表只收单值）。"""
    w = FALLBACK_WEIGHT.get(code, "")
    h = FALLBACK_HEIGHT.get(code, "")
    return {
        "note": f"建议{w}斤" if w else "",
        "weight": w,
        "height": h,
        "height_min": _min_num(h),
        "weight_min": _min_num(w),
    }


# ---------------- 档口名 → 商家编码前缀（拼音首字母大写） ----------------
# 口径：前缀由档口名自动生成，不手填、不沿用上一批。
# 无第三方依赖：用 GB2312 一级汉字按拼音排序的声母边界表。
_BOUND = [
    (0xB0A1, "A"), (0xB0C5, "B"), (0xB2C1, "C"), (0xB4EE, "D"),
    (0xB6EA, "E"), (0xB7A2, "F"), (0xB8C1, "G"), (0xB9FE, "H"),
    (0xBBF7, "J"), (0xBFA6, "K"), (0xC0AC, "L"), (0xC2E8, "M"),
    (0xC4C3, "N"), (0xC5B6, "O"), (0xC5BE, "P"), (0xC6DA, "Q"),
    (0xC8BB, "R"), (0xC8F6, "S"), (0xCBFA, "T"), (0xCDDA, "W"),
    (0xCEF4, "X"), (0xD1B9, "Y"), (0xD4D1, "Z"), (0xD7FA, None),
]


def char_initial(ch):
    """单个汉字的拼音声母（大写）；非中文或非一级汉字返回空串。"""
    if not ("\u4e00" <= ch <= "\u9fff"):
        return ""
    try:
        raw = ch.encode("gb2312")
    except UnicodeEncodeError:
        return ""
    if len(raw) != 2:
        return ""
    code = (raw[0] << 8) | raw[1]
    if code < _BOUND[0][0] or code >= _BOUND[-1][0]:
        return ""
    for i in range(len(_BOUND) - 1):
        lo, letter = _BOUND[i]
        if lo <= code < _BOUND[i + 1][0]:
            return letter or ""
    return ""


def dangkou_prefix(name):
    """档口名 → 编码前缀，如 浅杜→QD、尚品针织→SPZZ、Q8→Q8。"""
    out = []
    for ch in (name or "").strip():
        if "\u4e00" <= ch <= "\u9fff":
            ini = char_initial(ch)
            if ini:
                out.append(ini)
        elif ch.isalnum():
            out.append(ch.upper())
    return "".join(out)
