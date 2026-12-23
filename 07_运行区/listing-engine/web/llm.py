# -*- coding: utf-8 -*-
"""大模型调用：一次读完整个详情图目录 + 吊牌 → 三组结果（AI识图 / 文字信息 / 整合）。

设置页配 base / key / model，走 OpenAI 兼容的 /chat/completions。
"""
import base64
import io
import json
import logging
import os
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from PIL import Image

# 详情页动辄 20+ 张，压狠一点控制 token
DETAIL_MAX_SIDE = 1100
DETAIL_QUALITY = 80
TAG_MAX_SIDE = 1400
TAG_QUALITY = 85
_LOG = logging.getLogger(__name__)
_RESULT_SECTIONS = ("size_chart", "fabric", "ai_read", "text_read", "merged")

PROMPT = """你是服装电商信息录入助手。我给你一组商品素材图，顺序是：先若干张「商品详情页长图」，最后 1 张是「吊牌/水洗标」（可能没有）。请全部看完再回答。

必须严格按下面 JSON 结构输出，不要解释、不要用 markdown 代码块：

{
  "size_chart": {
    "found": true,
    "columns": ["腰围", "坐围"],
    "unit": "cm",
    "rows": {"M": [68, 105], "L": [72, 109]},
    "height_weight": {"M": ["165-170", "100-120斤"], "L": ["170-175", "120-135斤"]},
    "source_indices": [6],
    "source_index": 6
  },
  "fabric": {
    "outer": [{"name": "棉", "pct": 64}],
    "lining": null,
    "standard": "",
    "safety_class": "",
    "origin": ""
  },
  "ai_read": {
    "腰型": "", "裤型": "", "裤长": "", "裤脚口款式": "", "裤门襟": "",
    "弹力": "", "风格": "", "图案": "", "流行元素": "", "服饰工艺": "",
    "功能": "", "下摆设计": "", "服装口袋样式": "", "组合件数": "",
    "适用人群": "", "厚度": "", "是否加绒": "", "适用季节": "", "商品类型": ""
  },
  "text_read": {
    "腰型": "", "裤型": "", "裤长": "", "裤脚口款式": "", "裤门襟": "",
    "弹力": "", "风格": "", "图案": "", "流行元素": "", "服饰工艺": "",
    "功能": "", "下摆设计": "", "服装口袋样式": "", "组合件数": "",
    "适用人群": "", "厚度": "", "是否加绒": "", "适用季节": "", "商品类型": "",
    "商品品名": "", "面料卖点": "", "执行标准": ""
  },
  "merged": {
    "腰型": "", "裤型": "", "裤长": "", "裤脚口款式": "", "裤门襟": "",
    "弹力": "", "风格": "", "图案": "", "流行元素": "", "服饰工艺": "",
    "功能": "", "下摆设计": "", "服装口袋样式": "", "组合件数": "",
    "适用人群": "", "厚度": "", "是否加绒": "", "适用季节": "", "商品类型": ""
  }
}

三组结果的区别（重要）：
- ai_read：**只看商品图/模特图/平铺图**，靠视觉判断出来的属性（版型、风格、图案、加绒与否等）。读不到就留空。
- text_read：**只从图上印的文字**里提取（详情页文案、表格、吊牌文字）。包括尺码表旁的说明、面料卖点、执行标准等。读不到就留空。
- merged：把上面两组交叉后的**最终建议值**。两者一致直接用；冲突时选可信度高的；都没有留空。

读图要点（容易错，务必按这个看）：
- 列名必须**照抄图上的汉字**，不要改写、不要近义替换（图上写「脾围」就输出「脾围」，不要写成「腿围」或「腿宽」）。
- 找「厚度指数」「加绒」「夹棉」这类标识：详情页常有图标或文字标着「厚度指数：加绒/加厚/适中」。若出现「加绒」「夹棉」字样或火焰/绒毛图标，则 是否加绒=是、厚度=加绒加厚款。
- 服饰工艺只填**织造工艺**（针织 / 梭织 / 机织 / 涂层），不要填「侧边条纹」「明线」这类图案装饰——那些属于 图案 / 流行元素。
- 安全等级只填等级本身（B类 / C类 / A类），不要带 GB 编号。
- 适用季节要结合加绒判断：加了绒多半是秋冬，不要只看模特图穿的多少。

尺码表规则：
1. 尺码表可能出现在任何一张详情图里，也可能没有。要逐张看。
2. size_chart.columns 按图中从左到右的真实列名（不含「尺码」那一列）。体重列保留原始单位（斤或 kg）。
3. rows 的 key 用图中码数原文（M/L/XL/2XL/3XL/4XL 等）；每行数值顺序必须与 columns 一致。
4. 数值照抄，不要换算、不要推测。图上是区间（如 165-170）就原样输出字符串。
5. source_indices 填【所有】含尺码信息的图的序号数组（从 1 开始，按我给图顺序）。
   通常 1 张（尺寸数值表），有时 2 张（尺寸数值表 + 建议体重/试穿建议表），最多 2 张，一张都别漏。
   source_index 填「尺寸数值表」那张的序号（columns/rows 的出处）；没有尺码表时 source_indices 给 []、source_index 给 -1。
6. 完全没有尺码数值或建议时 found 置 false，columns、rows、height_weight 留空。
7. 尺码图里常另有「尺码推荐参考表 / 建议体重表」，含 码数、身高(CM)、体重(斤) 三列，
   这个表【也要读】并填进 height_weight：key=码数原文，value=[身高区间, 体重区间]（区间原样保留，如 "155-165"）。
   它可能和尺寸数值表在同一张图的上下两块，也可能是另一张图（是另一张图时 source_indices 必须把它也包含进去）。
   按尺码记录图上能明确对应的推荐信息（有体重没有身高时，用 ["", "110-125斤"]）。体重保留图上单位，有单位才写，缺值留空。没有建议则给空对象。

材质规则：fabric 只写吊牌上真实印有的成分；没有里料就 lining 置 null，不要编造。
所有建议值用简短中文（2-6 字），不确定就留空字符串。
示例里的尺码、列名和数值只说明格式。以图片为准，缺值用空字符串。属性组保留对象结构，组内可省略空字段。
只输出 JSON，第一个字符必须是 {，最后一个字符必须是 }。
"""


def wl_section(wl_values):
    """把平台字段值白名单拼进提示词（2026-12-16：AI识图/文字信息直接出平台原词）"""
    if not wl_values:
        return ""
    lines = []
    for f, vals in wl_values.items():
        if vals:
            lines.append(f"- {f}：{'、'.join(str(v) for v in vals)}")
    if not lines:
        return ""
    return ("\n\n【平台可选值白名单（最高优先级，必须逐字选）】\n" + "\n".join(lines) +
            "\n以上每个字段的值必须从对应白名单里【逐字原样】选一个（如白名单写「宽松型」就只能写「宽松型」，不能写「宽松」；"
            "写「微弹力」不能写「微弹」）。白名单里没有合适的就留空字符串，禁止近义词、口语、自造词或数字+量词（如「1件」）。"
            "同义多值只取白名单中的那一个原词。")


def material_prompt(wl_values, top_category=None, top_fields=None):
    if not top_category:
        return PROMPT + wl_section(wl_values)
    start = PROMPT.index("\n{\n") + 1
    end = PROMPT.index("\n}\n", start) + 2
    shape = json.loads(PROMPT[start:end])
    chart = shape["size_chart"]
    chart["columns"] = ["衣长", "胸围", "肩宽", "袖长"]
    chart["rows"] = {"M": [66, 104, 44, 60], "L": [68, 108, 46, 61]}
    attributes = dict.fromkeys(top_fields or [], "")
    shape["ai_read"] = attributes
    shape["text_read"] = {**attributes, "商品品名": "", "面料卖点": "", "执行标准": ""}
    shape["merged"] = attributes
    return (PROMPT[:start] + json.dumps(shape, ensure_ascii=False, indent=2) + PROMPT[end:]
            + f"\n本商品登记为上衣「{top_category}」。只读取该类目字段，不填写裤装属性。"
              "衣长、胸围、肩宽和袖长以详情实际列名及数值为准。羽绒填充物、绒子含量与充绒量仅在素材明确标注时写入。"
            + wl_section(wl_values))


def _encode(path, max_side, quality):
    im = Image.open(path).convert("RGB")
    w, h = im.size
    scale = min(1.0, max_side / max(w, h))
    if scale < 1.0:
        im = im.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True)
    return base64.b64encode(buf.getvalue()).decode(), im.size, len(buf.getvalue())


def open_url(req, timeout=240):
    """2026-12-16：本机环境变量里的 HTTP(S)_PROXY 可能指向已关闭的旧本地代理（WinError 10061）。
    先直连（不走代理），失败再回退默认（走环境代理）。"""
    try:
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return op.open(req, timeout=timeout)
    except Exception:
        return urllib.request.urlopen(req, timeout=timeout)


def _post(url, key, payload, timeout=240):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {key}")
    try:
        with open_url(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode()[:500]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code}: {body}")


def _fix_json(raw):
    """常见毛病兜底：中文引号、尾逗号、多余控制字符（2026-12-16：19 报 Expecting ',' delimiter）"""
    s = raw.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    s = re.sub(r",\s*([}\]])", r"\1", s)
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    return s


def _extract_json(text):
    s = (text or "").strip()
    s = re.sub(r"^```(?:json)?", "", s).strip()
    s = re.sub(r"```$", "", s).strip()
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j < i:
        raise RuntimeError("模型没有返回完整的 JSON 对象")
    raw = s[i:j + 1]
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e1:
        try:
            return json.loads(_fix_json(raw))
        except json.JSONDecodeError:
            raise RuntimeError(f"模型返回的 JSON 不合法（第 {e1.lineno} 行第 {e1.colno} 列）") from None


def _validate_material(data):
    if not isinstance(data, dict) or any(not isinstance(data.get(name), dict) for name in _RESULT_SECTIONS):
        raise RuntimeError("识图结果缺少尺码、成分或商品信息")
    chart = data["size_chart"]
    measurements = chart.get("rows") or {}
    recommendations = chart.get("height_weight") or {}
    if (not isinstance(chart.get("found"), bool) or not isinstance(measurements, dict)
            or not isinstance(recommendations, dict) or (chart["found"] and not (measurements or recommendations))):
        raise RuntimeError("识图返回的尺码表结构不完整")
    if not (measurements or recommendations or any(
            value for section in _RESULT_SECTIONS[1:] for value in data[section].values())):
        raise RuntimeError("识图结果中没有可用的尺码、成分或商品信息")
    return data


def _material_response(response):
    choices = response.get("choices") if isinstance(response, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return {}, "unknown", {}, ""
    choice = choices[0]
    message, usage = choice.get("message"), response.get("usage")
    message = message if isinstance(message, dict) else {}
    usage = usage if isinstance(usage, dict) else {}
    finish = choice.get("finish_reason")
    if finish not in ("stop", "length", "content_filter", "tool_calls", "insufficient_system_resource", "aborted"):
        finish = "unknown"
    text = message.get("content")
    if isinstance(text, list):
        text = "".join(item["text"] for item in text if isinstance(item, dict)
                       and item.get("type") in {"text", "output_text"} and isinstance(item.get("text"), str))
    return message, finish, usage, text.strip() if isinstance(text, str) else ""


def _token_usage(usage):
    details = usage.get("completion_tokens_details")
    return {key: value for key, value in {
        "completion_tokens": usage.get("completion_tokens"),
        "reasoning_tokens": details.get("reasoning_tokens") if isinstance(details, dict) else None,
    }.items() if type(value) is int}


def _read_recognition(base, key, model, content, note):
    deepseek = urlsplit(base).hostname == "api.deepseek.com"
    attempts = []
    last_finish = ""
    last_error = None
    for attempt in range(2):
        budget = 10000 if deepseek else 4000
        if last_finish == "length":
            budget = 16384 if deepseek else 8192
        if attempt:
            prompt = content[0]["text"] + (
                "\n这次请直接输出紧凑、完整的一个 JSON 对象。检查尺码表每行的值、逗号和括号。"
                "保留五个对象及图片上的实际尺码数据，可省略属性组内的空字段。"
            )
            parts = [{"type": "text", "text": prompt}, *content[1:]]
        else:
            parts = content
        payload = {"model": model, "messages": [{"role": "user", "content": parts}],
                   "temperature": 0, "max_tokens": budget}
        if not attempt:
            payload["response_format"] = {"type": "json_object"}
        elif deepseek:
            payload["reasoning_effort"] = "low"
        try:
            response = _post(f"{base}/chat/completions", key, payload)
        except RuntimeError as error:
            # Some OpenAI-compatible endpoints only accept plain text output.
            if attempt or not any(marker in str(error) for marker in ("response_format", "json_object", "HTTP 400")):
                raise
            last_error = RuntimeError("接口未接受 JSON 输出参数")
            continue

        message, finish, usage, text = _material_response(response)
        last_finish = finish
        stats = {"finish_reason": finish, "output_chars": len(text), "max_tokens": budget, **_token_usage(usage)}
        attempts.append(stats)
        if finish == "content_filter" or message.get("refusal"):
            raise RuntimeError("识图服务拒绝返回结果（内容审核）")
        try:
            if finish == "length":
                raise RuntimeError("识图结果达到输出上限，正文可能被截断")
            if finish in {"insufficient_system_resource", "aborted"}:
                raise RuntimeError("识图服务中断了本次生成")
            if not text:
                raise RuntimeError("识图模型返回空白正文")
            return _validate_material(_extract_json(text)), usage, attempts
        except RuntimeError as error:
            last_error = error
            _LOG.warning("识图结果不可用 [%s] 第 %s 次 %s (%s)", note, attempt + 1, error, stats)

    detail = f"（停止原因 {last_finish}，正文 {attempts[-1]['output_chars']} 字符）" if attempts else ""
    raise RuntimeError(f"{last_error or '识图失败'}，已调整参数重试{detail}")


def read_material(settings, detail_files, tag_img_path=None, model=None,
                  batch_note=None, wl_values=None, top_category=None, top_fields=None):
    """一次传全部详情图 + 吊牌。

    detail_files: 详情图绝对路径列表（按命名顺序）
    """
    base = (settings.get("llm_base") or "").rstrip("/")
    key = settings.get("llm_key") or ""
    mdl = model or settings.get("llm_model") or ""
    if not base or not key or not mdl:
        raise RuntimeError("还没配置大模型：设置页填 Base URL / API Key / 模型")
    if not detail_files and not tag_img_path:
        raise RuntimeError("既没有详情图也没有吊牌图")

    content = [{"type": "text", "text": material_prompt(wl_values, top_category, top_fields)}]
    meta = []
    total = 0

    for i, p in enumerate(detail_files):
        if not os.path.exists(p):
            continue
        b64, sz, nbytes = _encode(p, DETAIL_MAX_SIDE, DETAIL_QUALITY)
        total += nbytes
        meta.append({"kind": "detail", "idx": i + 1, "file": os.path.basename(p),
                     "size": f"{sz[0]}x{sz[1]}", "kb": round(nbytes / 1024)})
        content.append({"type": "text", "text": f"第 {i + 1} 张（详情页）："})
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})

    if tag_img_path and os.path.exists(tag_img_path):
        b64, sz, nbytes = _encode(tag_img_path, TAG_MAX_SIDE, TAG_QUALITY)
        total += nbytes
        meta.append({"kind": "tag", "idx": len(detail_files) + 1,
                     "file": os.path.basename(tag_img_path),
                     "size": f"{sz[0]}x{sz[1]}", "kb": round(nbytes / 1024)})
        content.append({"type": "text", "text": f"第 {len(detail_files) + 1} 张（吊牌/水洗标）："})
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})

    data, usage, attempts = _read_recognition(base, key, mdl, content, batch_note or "资料生成")
    data["_meta"] = {
        "model": mdl,
        "images": meta,
        "sent_kb": round(total / 1024),
        "count": len(meta),
        "usage": usage,
        "attempts": attempts,
        "note": batch_note or "",
    }
    return data
