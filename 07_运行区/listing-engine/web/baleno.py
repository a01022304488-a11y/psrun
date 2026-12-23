"""Resolve the supplier SKU codes for a registered Baleno style."""
import json
import os
import re
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import config

THICKNESS_LABELS = {"薄", "厚"}
STYLE_LABEL = re.compile(r"(常规|加绒|薄|厚)(?:款)?\s*(?:[0-9][A-Za-z0-9-]*\s*:|[:+]|加(?=[A-Za-z0-9]))?\s*")
STYLE_CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def enabled(project):
    return (project.get("code_type") or "").strip() in {"班尼路", "班尼路编码"}


def style_codes(value):
    """Extract exact supplier codes from plain values or labeled spreadsheet cells."""
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    if text.startswith('"') and text.endswith('"'):
        text = text[1:-1].strip()
    if not text:
        raise ValueError("请填写班尼路款式编码")

    def clean_code(code):
        return code.upper() if re.fullmatch(r"(?:SK)?[0-9][A-Z0-9]*", code, re.I) else code

    parts = STYLE_LABEL.split(text)
    if len(parts) == 1 and STYLE_CODE.fullmatch(text):
        return {None: clean_code(text)}
    if len(parts) > 1 and not parts[0]:
        styles = {}
        for label, code in zip(parts[1::2], parts[2::2]):
            code = code.strip(" \t\r\n,;、/")
            if label in styles or not STYLE_CODE.fullmatch(code):
                break
            styles[label] = clean_code(code)
        else:
            if styles.keys() <= THICKNESS_LABELS or styles.keys() <= {"常规", "加绒"}:
                if len(styles) == 2 and len(set(styles.values())) == 1:
                    return {None: next(iter(styles.values()))}
                return styles
    raise ValueError("班尼路款式编码请填单个编码，或用「常规/加绒」「薄/厚」逐项标注")


def style_family(style):
    if style.startswith("SK"):
        return "SK"
    return "BO" if style.startswith("98") else ""


def fetch(style):
    style = str(style or "").strip()
    if not style:
        raise ValueError("请填写班尼路款式编码")
    config_values = {}
    if config.BALENO_CONFIG.is_file():
        try:
            config_values = json.loads(config.BALENO_CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError("无法读取本机班尼路接口配置") from exc
    base = os.environ.get("BALENO_API_BASE") or config_values.get("base_url")
    key = os.environ.get("BALENO_API_KEY") or config_values.get("api_key")
    if not base or not key:
        raise ValueError("缺少本机班尼路接口配置")
    path = base.strip().rstrip("/")
    if not path.endswith("/api/open/v1/products"):
        path += "/api/open/v1/products"
    request = Request(path + "?" + urlencode({"style_code": style}), headers={"Accept": "application/json"})
    request.add_unredirected_header("X-API-Key", key)
    try:
        with urlopen(request, timeout=20) as response:
            body = json.load(response)
    except HTTPError as exc:
        msg = "鉴权失败，请核对本机接口 Key" if exc.code == 401 else f"接口返回 HTTP {exc.code}"
        raise ValueError(f"班尼路{msg}") from exc
    except (URLError, TimeoutError, ValueError) as exc:
        raise ValueError("班尼路接口连接失败或响应格式错误") from exc
    data = body.get("data") if isinstance(body, dict) and body.get("code") == 0 else None
    if not isinstance(data, dict) or str(data.get("style_code") or "").strip() != style or not isinstance(data.get("items"), list):
        raise ValueError("班尼路接口的返回款式或数据格式与请求不一致")
    return data["items"]


def normalized(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or "")))


def thickness_color(name):
    name = normalized(name)
    mark = (re.search(r"[-_/(]?(薄款|薄|加厚款|加厚|厚款|厚)\)?$", name)
            or re.match(r"(薄款|加厚款|加厚|厚款|[薄厚](?=[-_/]))[-_/]?", name))
    if mark:
        return ("薄" if "薄" in mark[1] else "厚"), name[:mark.start()] + name[mark.end():]
    return None, name


def sku_style_label(styles, name, fleece):
    if None in styles:
        return None
    if styles.keys() & THICKNESS_LABELS:
        label, _ = thickness_color(name)
        if label:
            return label
        if len(styles) == 1:
            return next(iter(styles))
        return "厚" if fleece else "薄"
    return "加绒" if fleece else "常规"


def spec(item):
    parts = [part.strip(" -－—") for part in normalized(item.get("color_spec")).split(";") if part.strip(" -－—")]
    if len(parts) < 2:
        return "", ""
    return parts[0], parts[-1].upper().removesuffix("码")


def resolve(project, colors, sizes):
    styles = style_codes(project.get("baleno_style_code"))
    colors = list(colors)
    variants = {color["name"]: sku_style_label(styles, color["name"], color.get("fleece")) for color in colors}
    required = set(variants.values())
    missing_styles = required - styles.keys()
    if missing_styles:
        raise ValueError("请填写班尼路" + "、".join(sorted(missing_styles)) + "款式编码")

    records = {}
    for variant, style in styles.items():
        if variant not in required:
            continue
        for item in fetch(style):
            if not isinstance(item, dict) or item.get("style_code", style) != style:
                continue
            color, size = spec(item)
            code = str(item.get("product_code") or "").strip()
            if not color or not size or not code:
                continue
            fleece = None
            if variant in THICKNESS_LABELS:
                mark, color = thickness_color(color)
                if mark and mark != variant:
                    continue
                if variant == "厚":
                    color = color.removesuffix("加绒")
            elif variant is None:
                end = re.split(r"[-—－]", normalized(item.get("supplier_style_code")))[-1]
                if end in {"绒", "加绒"} or "加绒" in color:
                    fleece = True
                elif end in {"薄", "厚", "常规", "不加绒"}:
                    fleece = False
            else:
                fleece = variant == "加绒"
            names = {color}
            if fleece is True and not color.endswith("加绒"):
                names.add(color + "加绒")
            for name in names:
                records.setdefault((variant, name, size), []).append((fleece, code))

    resolved, missing, ambiguous = {}, [], []
    for color in colors:
        name = color["name"]
        fleece = bool(color.get("fleece"))
        variant = variants[name]
        key_color = normalized(name)
        if variant in THICKNESS_LABELS:
            _, key_color = thickness_color(name)
        if variant == "厚":
            key_color = key_color.removesuffix("加绒")
        for size in sizes:
            matching = records.get((variant, key_color, normalized(size).upper().removesuffix("码")), [])
            explicit = {code for thickness, code in matching if thickness is fleece}
            possible = explicit or {code for thickness, code in matching if thickness is None}
            if len(possible) == 1:
                resolved[(name, size)] = next(iter(possible))
            else:
                (ambiguous if possible else missing).append(f"{name}/{size}")
    if missing or ambiguous:
        parts = [label + " " + "、".join(keys[:8]) + (f" 等{len(keys)}项" if len(keys) > 8 else "")
                 for label, keys in (("缺少", missing), ("重码歧义", ambiguous)) if keys]
        raise ValueError("班尼路款式 " + " / ".join(styles.values()) + "：" + "，".join(parts))
    if len(resolved) != len(set(resolved.values())):
        raise ValueError("班尼路接口给不同规格返回了相同商品编码")
    return resolved
