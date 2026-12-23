# -*- coding: utf-8 -*-
"""输入契约校验 —— 配置驱动，零业务分支。

设计约束（对应「规则不应该硬编码」）：
  · 字段规范、阈值、词表全部在 CONTRACT 里，是**数据**不是代码；
  · 校验器只按 kind 分派到通用 CHECKS，不写 `if 字段 == '颜色'` 这类分支；
  · 新增字段 / 收紧口径只改 CONTRACT，不改校验逻辑；
  · 只读输入，不修数据、不猜语义、不兜底 —— 不合规直接输出结构化问题单。

用法:
    python input_contract.py --schema            # 导出 JSON 规范（供页面/其它系统读）
    python input_contract.py --doc               # 生成 Markdown 字段表（供说明文档）
    python input_contract.py --check <jsonl>     # 校验整张行数据表
    python input_contract.py --row  '<json>'     # 校验单行
    python input_contract.py --selftest          # 内置正/反例自检

被 suite.py / api/server.py 调用:
    issues = validate_row(rec)                    # list[dict]
    errs   = [i for i in issues if i["severity"] == "error"]
"""
import argparse
import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ────────────────────────────────────────────────────────────── 契约数据
# 改口径请只改这里。kind 决定走哪个通用校验器，params 是它的参数。
CONTRACT = {
    "version": "2026-11-20",
    "doc": "00_文档/rules/上架图-输入契约与校验说明.md",
    "rules": {
        "markdown_link": r"\[[^\]]*\]\([^)]*\)",
        "instruction_markers": [
            "文案跟模板", "跟模板一样", "都是：", "都是:", "按模板", "照模板",
            "请按", "请照", "说明：", "说明:", "备注：", "备注:", "同上", "保持原样",
            "跟之前一样", "不用改",
        ],
        "label_prefixes": ["主标题", "副标题"],
        "sentence_punct": ["。", "，", ",", "；", ";"],
        "max_copy_len": 24,
        "max_id_len": 64,
        "max_color_len": 12,
        "forbidden_in_id": ["/", "\\", "\n", "\r", "\t"],
        "color_split": r"[\r\n,，、;；/\s]+",
        "fleece_suffix": "加绒",
        "md_hint": "E103：飞书单元格被客户端/AI 回复污染成 Markdown 链接，程序会把整串当路径。请只填纯文本。",
        "copy_hint": "这里只填**要印到图上的标题**，不填口径说明。说明句请写进备注列，不要写进文案列。",
    },
    "fields": [
        {"name": "需求编号", "required": True, "kind": "id", "desc": "飞书需求序号，跑图命令的参数",
         "example": "132", "pitfall": "空值 / 与本地快照不一致（E121）"},
        {"name": "款号", "required": True, "kind": "id", "desc": "成品目录名，须与飞书一致",
         "example": "H820", "pitfall": "本地快照过期会整套白跑（E121）"},
        # 2026-12-01：制图信息改由企微《制图上架登记表》读取，新增以下字段
        {"name": "档口名", "required": True, "kind": "id", "desc": "输出目录第一级；同时决定通用编码前缀（拼音首字母大写）",
         "example": "观朗", "pitfall": "空值算不出成品路径（E95），也算不出编码前缀"},
        {"name": "品名", "required": False, "kind": "text", "desc": "吊牌品名 + 反查执行标准，不参与版式",
         "example": "休闲裤", "pitfall": "带空格/异体字会影响版型判定"},
        {"name": "编码", "required": False, "kind": "text",
         "desc": "通用编码，如 `GL-26621-绒-星空蓝色加绒-4XL`；填「通用编码」四字或留空 → 按「档口前缀-款号」自动拼",
         "example": "GL-26621", "pitfall": "不含 `-` 且长度 <6 会被当成未填，走自动拼"},
        {"name": "款式编码", "required": False, "kind": "text",
         "desc": "班尼路编码反查键；通用编码时不参与计算（2026-12-01 班尼路反查暂未实现）",
         "example": "", "pitfall": "填了也不会影响通用编码流程"},
        {"name": "颜色", "required": True, "kind": "colors", "desc": "登记颜色，空格/换行/逗号分隔；「X加绒」= 该色出加绒 SKU，不是独立颜色",
         "example": "藏蓝色 灰色 黑色 藏蓝色加绒 灰色加绒 黑色加绒",
         "pitfall": "「藏青色加绒」被当成第 4 个常规色（需求132 A4）；文件名带 (3) 会被印到图上（E56.4）"},
        # 2026-11-22：新增「上衣模板」后编号是 S01/S08（不再只有 M 系列）
        {"name": "主图1模板", "required": True, "kind": "regex",
         "params": {"pattern": r"^[A-Za-z]{1,2}\d+[A-Za-z0-9_]*$", "allow_empty": False},
         "desc": "主图1 / 视频图1 / 长图共用的母版编号（M 裤装 / S 上衣）", "example": "M71",
         "pitfall": "旧列名「模板编号」仍兼容，但建议统一用新列名"},
        # 2026-11-23：主图1–5 各自可选模板（空 = 原图直出）；主图2–5 另有自己的文案
        {"name": "主图2模板", "required": False, "kind": "regex",
         "params": {"pattern": r"^[A-Za-z]{1,2}\d+[A-Za-z0-9_]*$", "allow_empty": True},
         "desc": "主图2 的母版；留空 = 原图直出（不套版）", "example": "M71", "pitfall": "空 ≠ 报错，是「不套模板」"},
        {"name": "主图3模板", "required": False, "kind": "regex",
         "params": {"pattern": r"^[A-Za-z]{1,2}\d+[A-Za-z0-9_]*$", "allow_empty": True},
         "desc": "主图3 的母版；留空 = 原图直出", "example": "M40", "pitfall": ""},
        {"name": "主图4模板", "required": False, "kind": "regex",
         "params": {"pattern": r"^[A-Za-z]{1,2}\d+[A-Za-z0-9_]*$", "allow_empty": True},
         "desc": "主图4 的母版；留空 = 原图直出", "example": "M40", "pitfall": ""},
        {"name": "主图5模板", "required": False, "kind": "regex",
         "params": {"pattern": r"^[A-Za-z]{1,2}\d+[A-Za-z0-9_]*$", "allow_empty": True},
         "desc": "主图5 的母版；留空 = 原图直出", "example": "M40", "pitfall": ""},
        {"name": "主图2文案", "required": False, "kind": "text",
         "desc": "主图2 的标题/主文案（只在该位套模板时用）", "example": "宽松直筒", "pitfall": ""},
        {"name": "主图2副文案", "required": False, "kind": "text",
         "desc": "主图2 的副文案", "example": "高腰显瘦", "pitfall": ""},
        {"name": "主图3文案", "required": False, "kind": "text", "desc": "主图3 主文案", "example": "", "pitfall": ""},
        {"name": "主图3副文案", "required": False, "kind": "text", "desc": "主图3 副文案", "example": "", "pitfall": ""},
        {"name": "主图4文案", "required": False, "kind": "text", "desc": "主图4 主文案", "example": "", "pitfall": ""},
        {"name": "主图4副文案", "required": False, "kind": "text", "desc": "主图4 副文案", "example": "", "pitfall": ""},
        {"name": "主图5文案", "required": False, "kind": "text", "desc": "主图5 主文案", "example": "", "pitfall": ""},
        {"name": "主图5副文案", "required": False, "kind": "text", "desc": "主图5 副文案", "example": "", "pitfall": ""},
        {"name": "视频图2模板", "required": False, "kind": "regex",
         "params": {"pattern": r"^[A-Za-z]{1,2}\d+[A-Za-z0-9_]*$", "allow_empty": True},
         "desc": "视频图2 专用母版", "example": "M70", "pitfall": "留空时走默认母版"},
        # 2026-12-03 厅长：视频图3 和视频图2 一样，**所有模板都能选**；
        # M01/M02/M03/S01/S02 走卡片模板，其它 Mxx 用它自己的 3:4。留空才兜底 M03。
        {"name": "视频图3模板", "required": False, "kind": "regex",
         "params": {"pattern": r"^[A-Za-z]{1,2}\d+[A-Za-z0-9_]*$", "allow_empty": True},
         "desc": "视频图3 自选模板（任意母版；卡片类 M01/M02/M03/S01/S02 走固定卡片）",
         "example": "M16", "pitfall": "留空 = 兜底 M03（卡片）；填非卡片模板时按它的 3:4 出图"},
        # 2026-12-03 厅长：视频图4/5 也能自选模板（空 = 默认拼图）
        {"name": "视频图4模板", "required": False, "kind": "regex",
         "params": {"pattern": r"^[A-Za-z]{1,2}\d+[A-Za-z0-9_]*$", "allow_empty": True},
         "desc": "视频图4 自选母版（用它的 3:4 出单张）", "example": "M16",
         "pitfall": "留空 = 按颜色数拼图；填了就不再拼图"},
        {"name": "视频图5模板", "required": False, "kind": "regex",
         "params": {"pattern": r"^[A-Za-z]{1,2}\d+[A-Za-z0-9_]*$", "allow_empty": True},
         "desc": "视频图5 自选母版（用它的 3:4 出单张）", "example": "M22",
         "pitfall": "留空 = 四宫格"},
        {"name": "视频图跟随", "required": False, "kind": "text",
         "desc": "视频图2-5 跟随主图N 的开关", "example": "2,4",
         "pitfall": "auto = 历史单（主图N 有模板就跟随）；空 = 都不跟随；'2,4' = 只跟随这两张"},
        {"name": "主图火焰组件", "required": False, "kind": "enum",
         "params": {"values": ["1", "2", "3", "4", "否", "是"], "allow_empty": True},
         "desc": "主图侧开哪一套火焰；空 = 母版默认", "example": "3", "pitfall": "填 0 / 无 / 空白字符串都可能被当成未填"},
        {"name": "sku火焰组件", "required": False, "kind": "enum",
         # 2026-11-20：飞书该字段的实际选项是 1 / 否 / 2 / 3 / 4 / 5，**默认值 5**，
         # 全表 90 行在用。契约以前只写到 4，把 5 判成非法 → 173–177 等整批被拦。
         # 枚举以飞书字段定义为准（见 `base +field-list`），不要凭印象手写。
         "params": {"values": ["1", "2", "3", "4", "5", "否", "是"], "allow_empty": True},
         "desc": "SKU 加绒图开哪一套火焰；控制开哪套，不控制出几张（E107）", "example": "3",
         "pitfall": "张数由颜色列有没有写「X加绒」决定，不由此字段决定；5 暂按第 4 套处理（母版只有 1–4）"},
        {"name": "全色加绒", "required": False, "kind": "enum",
         "params": {"values": ["1", "是", "true"], "allow_empty": True},
         "desc": "全色加绒开关：1 = 所有基色都出加绒 SKU（颜色列不用逐个写「X加绒」）",
         "example": "1", "pitfall": "只在 sku火焰组件=1–5 时生效；否/空 → 一律不出加绒"},
        {"name": "强制套版", "required": False, "kind": "enum",
         "params": {"values": ["1", "是", "true"], "allow_empty": True},
         "desc": "强制按所选主图1模板：坐姿/近景素材也不自动改用空白模板 M69/S18",
         "example": "1", "pitfall": "打开后坐姿素材文案可能被人物压住，出图后需目检"},
        {"name": "输出尺寸", "required": False, "kind": "regex",
         "params": {"pattern": r"^\d+\s*[×xX*]\s*\d+$", "allow_empty": True},
         "desc": "主图边长，格式 宽×高", "example": "1200×1200", "pitfall": "写成 1200*1200 之外的自由文本会解析失败"},
        {"name": "素材路径", "required": False, "kind": "path", "desc": "共享盘素材目录，可由 --src 覆盖",
         "example": "G:/3.PS模板/AI模板/输入/冰猿/H820",
         "pitfall": "飞书会自动把 `3.PS` 识别成域名链接（API 返回 `[3.PS](http://3.PS)`，表格里仍显示纯文本），引擎已自动还原、不再阻断；真正要避免的是首尾引号和换行"},
        {"name": "状态", "required": False, "kind": "readonly",
         "desc": "回写结果字段，**不作为输入**", "example": "已输出", "pitfall": "手填会被回写覆盖"},
        {"name": "成品位置", "required": False, "kind": "readonly",
         "desc": "回写结果字段，**不作为输入**；程序按「档口名/款号」自动算（E95）",
         "example": "", "pitfall": "填了旧值会把输出目录钉死"},
        {"name": "主图文案", "required": False, "kind": "copy",
         "desc": "要印到主图1 的标题；留空 = 保持母版原文（E153）。支持 `主标题：X / 副标题：Y` 结构",
         "example": "三色可选", "pitfall": "写成一句口径说明会触发 E122 乱截断（需求132 A3）"},
        {"name": "副文案", "required": False, "kind": "copy",
         "desc": "主图副文案；**留空由程序按模板槽位数生成**（copy_gen），字数与模板一致",
         "example": "针织显瘦 垂顺显高", "pitfall": "同主图文案：不要写说明句；手填则原样使用"},
        {"name": "视频图2文案", "required": False, "kind": "copy",
         "desc": "视频图2 的两行标题；与主图文案是两个不同母版（E28）",
         "example": "羊毛绒 弯刀裤", "pitfall": "拿主图文案当视频图2文案会改掉已给定的副标题（E162）"},
        {"name": "吊牌面料成分", "required": False, "kind": "text",
         "desc": "吊牌面料串，允许换行与「成分：/常规成份：/加绒款成份：」前缀（E145）",
         "example": "聚酯纤维98.2% 氨纶1.8%", "pitfall": "录入换行切断成分词（E115/E151/E154）"},
        {"name": "整体面料成分", "required": False, "kind": "text",
         "desc": "0面料成分图用的串；可能是同款多色汇总（E84）",
         "example": "棉71.4% 氨纶1.4%", "pitfall": "只认一种写法会让 E108 禁用词整条失效（E112）"},
        {"name": "品名", "required": False, "kind": "text",
         "desc": "吊牌品名，也用于反查执行标准", "example": "休闲裤", "pitfall": "带空格/异体字会影响版型判定"},
        # 2026-11-24：出图时手填的模板小字（由「成品页 → 改小字」写入，人工不用填）
        {"name": "小字文案", "required": False, "kind": "opaque",
         "desc": "该单出图时要覆盖的模板小字（JSON，按母版分组）", "example": "",
         "pitfall": "只由页面写入；留空 = 不覆盖，走原有硬编码/规则"},
        # 2026-11-25：吊牌五行文字覆盖（由「成品页 → 吊牌」写入，人工不用填）
        {"name": "吊牌文案", "required": False, "kind": "opaque",
         "desc": "吊牌五行（款号/品名/颜色/执行标准/面料成份）的手填覆盖（JSON）", "example": "",
         "pitfall": "只由页面写入；留空的键 = 走默认规则（款号取需求、标准查表、面料取吊牌成分）"},
        {"name": "record_id", "required": False, "kind": "opaque",
         "desc": "飞书行 ID，回写用；程序不解析", "example": "recXXXX", "pitfall": "—"},
    ],
}


# ────────────────────────────────────────────────────────────── 通用校验器
def _as_text(v):
    """飞书字段常是 ['是'] / None / 数字，统一成字符串（与 suite.txt 口径一致）。"""
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return "\n".join(str(x) for x in v)
    return str(v)


def _issue(field, code, severity, value, expect, hint):
    return {"field": field, "code": code, "severity": severity,
            "value": value, "expect": expect, "hint": hint}


def _md_polluted(s, rules):
    return bool(re.search(rules["markdown_link"], s))


def _check_id(v, p, r, f):
    out = []
    if not v.strip():
        out.append(_issue(f, "REQUIRED", "error", "（空）", "非空标识", "必填，且与飞书登记一致"))
        return out
    if any(c in v for c in r["forbidden_in_id"]):
        out.append(_issue(f, "ID_CHAR", "error", v[:60], "不含路径分隔符/换行", "只填编号或款号，不要填路径"))
    if len(v) > r["max_id_len"]:
        out.append(_issue(f, "ID_TOO_LONG", "error", v[:60], "≤%d 字" % r["max_id_len"], "疑似把整段说明填进了编号列"))
    return out


def _check_enum(v, p, r, f):
    if not v.strip():
        if not p.get("allow_empty", False):
            return [_issue(f, "REQUIRED", "error", "（空）", " / ".join(p["values"]), "必填")]
        return []
    if v.strip() not in p["values"]:
        return [_issue(f, "NOT_IN_ENUM", "error", v[:60], " / ".join(p["values"]), "只填规定值；空表示走默认")]
    return []


def _check_regex(v, p, r, f):
    if not v.strip():
        if not p.get("allow_empty", False):
            return [_issue(f, "REQUIRED", "error", "（空）", p["pattern"], "必填")]
        return []
    if not re.search(p["pattern"], v.strip()):
        return [_issue(f, "BAD_FORMAT", "error", v[:60], p["pattern"], "格式不符合约定，见说明文档")]
    return []


def _check_colors(v, p, r, f):
    out = []
    if not v.strip():
        return [_issue(f, "REQUIRED", "error", "（空）", "至少一个颜色", "颜色列必填")]
    if _md_polluted(v, r):
        out.append(_issue(f, "MARKDOWN_LINK", "error", v[:60], "纯文本颜色名", r["md_hint"]))
    parts = [c.strip() for c in re.split(r["color_split"], v) if c.strip()]
    bases, has_fleece = [], False
    for c in parts:
        if len(c) > r["max_color_len"]:
            out.append(_issue(f, "COLOR_TOO_LONG", "warn", c[:40], "≤%d 字" % r["max_color_len"], "疑似把说明或文件名填进了颜色列"))
        if re.search(r"\(\d+\)", c):
            out.append(_issue(f, "COLOR_SEQ_SUFFIX", "warn", c[:40], "不带 (3) 之类的序号", "E56.4：文件名序号会被印到图上"))
        base = c[:-len(r["fleece_suffix"])] if c.endswith(r["fleece_suffix"]) else c
        if base != c:
            has_fleece = True
        bases.append(base)
    dup = sorted({b for b in bases if bases.count(b) > 1})
    if dup:
        out.append(_issue(f, "DUP_BASE_COLOR", "warn", "、".join(dup), "同一基色只出现一次",
                          "E107：同一基色的常规色 + 加绒标记是合法的，但重复基色会让视频图4 选错格数"))
    if has_fleece:
        out.append(_issue(f, "FLEECE_SUFFIX", "info", "含加绒标记", "自动剥成基色 + 加绒标记",
                          "E107：不会生成第 4 个常规色；张数由加绒标记决定"))
    return out


def _check_copy(v, p, r, f):
    """文案列：挡住「口径说明句」，放行显式主/副标题结构。"""
    out = []
    if not v.strip():
        return [_issue(f, "EMPTY_COPY", "info", "（空）", "留空 = 保持母版原文", "E153：飞书没写文案时不自行生成")]
    if _md_polluted(v, r):
        out.append(_issue(f, "MARKDOWN_LINK", "error", v[:60], "纯文本", r["md_hint"]))
    hit = [m for m in r["instruction_markers"] if m in v]
    if hit:
        out.append(_issue(f, "SUSPECT_INSTRUCTION", "error", v[:80], "只填标题文字",
                          "%s 命中说明句标记 %s；%s" % (f, "、".join(hit), r["copy_hint"])))
    labelled = any(v.lstrip().startswith(x + "：") or v.lstrip().startswith(x + ":")
                   for x in r["label_prefixes"])
    if not labelled:
        punct = [c for c in r["sentence_punct"] if c in v]
        if punct:
            out.append(_issue(f, "SENTENCE_PUNCT", "error", v[:80], "标题不含句读标点",
                              "%s 含 %s，疑似整句说明；%s" % (f, "".join(punct), r["copy_hint"])))
        if len(v.strip()) > r["max_copy_len"]:
            out.append(_issue(f, "COPY_TOO_LONG", "error", "%d 字" % len(v.strip()),
                              "≤%d 字" % r["max_copy_len"],
                              "过长会触发 E122 按槽位截断，成品标题错乱；%s" % r["copy_hint"]))
    else:
        if not any(x + "：" in v or x + ":" in v for x in ["主标题"]):
            out.append(_issue(f, "LABEL_INCOMPLETE", "warn", v[:80], "主标题 + 副标题成对（或都不带标签）",
                              "E144/E163：只给副标题标签会让整串被当主标题"))
    return out


def _check_path(v, p, r, f):
    out = []
    if not v.strip():
        return []
    if _md_polluted(v, r):
        # 2026-11-20（需求143 用户确认）：飞书会把 `3.PS` 这类片段自动识别成域名
        # 并转成超链接 —— 表格 UI 里显示的仍是纯文本，API 返回的却是
        # `G:\[3.PS](http://3.PS)模板\...`。**整列素材路径都长这样，不是人填错**。
        # 引擎侧 `clean_src_path()` 早已能无损还原，因此这里不该阻断：
        #   · 还原后是合法绝对路径（盘符 / UNC）→ info 提示，自动兼容，放行；
        #   · 还原后仍不是路径（如 `[H820](https://example.com/a)`）→ 才是真脏，error。
        fixed = re.sub(r"\[([^\]\[]+)\]\([^)]*\)", r"\1", v).strip()
        if re.match(r"(?i)^[a-z]:[\\/]|^\\\\|^//", fixed):
            out.append(_issue(f, "MD_LINK_AUTOFIX", "info", v[:80], "纯目录路径",
                              "飞书把 3.PS 自动识别成链接；引擎已还原为 %s，无需处理"
                              % fixed[:60]))
        else:
            out.append(_issue(f, "MARKDOWN_LINK", "error", v[:80], "纯目录路径", r["md_hint"]))
    if v.strip().startswith(('"', "'")) or v.strip().endswith(('"', "'")):
        out.append(_issue(f, "QUOTED_PATH", "error", v[:80], "不带引号", "E103：引号会被当路径的一部分"))
    if "\n" in v.strip() or "\r" in v.strip():
        out.append(_issue(f, "MULTILINE_PATH", "error", v[:80], "单行路径", "路径里不要换行"))
    return out


def _check_text(v, p, r, f):
    out = []
    if not v.strip():
        return []
    if _md_polluted(v, r):
        out.append(_issue(f, "MARKDOWN_LINK", "error", v[:80], "纯文本", r["md_hint"]))
    return out


def _check_readonly(v, p, r, f):
    if v.strip():
        return [_issue(f, "READONLY_FIELD", "warn", v[:60], "留空",
                       "E95：成品位置是回写结果，不作为输入；程序按档口名/款号自动计算")]
    return []


def _check_opaque(v, p, r, f):
    return []


CHECKS = {
    "id": _check_id, "enum": _check_enum, "regex": _check_regex,
    "colors": _check_colors, "copy": _check_copy, "path": _check_path,
    "text": _check_text, "readonly": _check_readonly, "opaque": _check_opaque,
}


# ────────────────────────────────────────────────────────────── 对外接口
def validate_row(row):
    """校验一行飞书数据，返回结构化问题单（error / warn / info）。不抛异常、不改数据。"""
    r = CONTRACT["rules"]
    out = []
    for f in CONTRACT["fields"]:
        name = f["name"]
        if name not in row:
            if f["required"]:
                out.append(_issue(name, "MISSING_FIELD", "error", "（缺列）", "该列存在",
                                  "飞书表缺少必填列 %s，见 %s" % (name, CONTRACT["doc"])))
            continue
        value = _as_text(row.get(name))
        if not value.strip() and f["required"]:
            out.append(_issue(name, "REQUIRED", "error", "（空）", "非空", "必填列不能留空"))
        fn = CHECKS.get(f["kind"])
        if fn is None:
            out.append(_issue(name, "UNKNOWN_KIND", "error", f["kind"], "已注册的 kind", "契约配置写错了 kind"))
            continue
        out.extend(fn(value, f.get("params") or {}, r, name))
    for extra in sorted(set(row) - {f["name"] for f in CONTRACT["fields"]}):
        if extra.startswith("_"):
            continue
        out.append(_issue(extra, "UNKNOWN_FIELD", "info", _as_text(row.get(extra))[:40],
                          "已在契约登记的字段", "新字段请先登记进 CONTRACT 再使用，避免没人校验"))
    return out


def format_issues(issues):
    """人读问题单。error 阻断，warn/info 只提示。"""
    lines = []
    for i in issues:
        mark = {"error": "✗", "warn": "!", "info": "·"}[i["severity"]]
        lines.append("  %s [%s] %s ｜ 当前值：%s" % (mark, i["field"], i["code"], i["value"]))
        lines.append("      期望：%s" % i["expect"])
        lines.append("      处理：%s" % i["hint"])
    return "\n".join(lines)


def assert_row(row):
    """fail-fast 入口：有 error 就抛 ValueError，问题单写进异常文本。"""
    issues = validate_row(row)
    errs = [i for i in issues if i["severity"] == "error"]
    if errs:
        raise ValueError("输入契约未通过（%d 项错误）\n%s" % (len(errs), format_issues(errs)))
    return issues


def schema_json():
    return json.dumps(CONTRACT, ensure_ascii=False, indent=2)


def doc_markdown():
    """从契约数据生成字段表 —— 文档与校验器不会漂移。"""
    out = ["| 字段 | 必填 | 类型 | 说明 | 合法值 / 示例 | 常见填错 |",
           "|---|---|---|---|---|---|"]
    kind_cn = {"id": "标识", "enum": "枚举", "regex": "格式", "colors": "颜色列",
               "copy": "文案", "path": "路径", "text": "文本", "readonly": "只读", "opaque": "透传"}
    for f in CONTRACT["fields"]:
        legal = f.get("example") or ""
        p = f.get("params") or {}
        if p.get("values"):
            legal = " / ".join(p["values"])
        elif p.get("pattern"):
            legal = "`%s`" % p["pattern"]
        if not f["required"]:
            legal = "可留空；" + legal
        out.append("| `%s` | %s | %s | %s | %s | %s |" % (
            f["name"], "是" if f["required"] else "否", kind_cn.get(f["kind"], f["kind"]),
            f["desc"].replace("|", "\\|"), legal.replace("|", "\\|"),
            f["pitfall"].replace("|", "\\|")))
    return "\n".join(out)


def _selftest():
    good = {"需求编号": "132", "款号": "H820", "颜色": "藏蓝色 灰色 黑色 藏蓝色加绒 灰色加绒 黑色加绒",
            "主图1模板": "M71", "视频图2模板": "M70", "视频图3模板": "M03",
            "主图火焰组件": "3", "sku火焰组件": "3", "输出尺寸": "1200×1200",
            "素材路径": "G:/3.PS模板/AI模板/输入/冰猿/H820", "成品位置": "",
            "主图文案": "三色可选", "副文案": "锁温保暖", "视频图2文案": "羊毛绒 弯刀裤",
            "吊牌面料成分": "聚酯纤维98.2% 氨纶1.8%", "整体面料成分": "棉71.4%",
            "品名": "休闲裤", "record_id": "rec1"}
    labelled = dict(good, 主图文案="主标题：零束缚\n副标题：锁温保暖")
    bad = dict(good, 主图文案="文案跟模板一样，都是：三色可选")
    path_bad = dict(good, 素材路径="[H820](https://example.com/a)")
    color_bad = dict(good, 颜色="藏蓝色 灰色 黑色 藏青色加绒 黑色 (3)")
    missing = {k: v for k, v in good.items() if k != "颜色"}
    cases = [
        ("合法行", good, 0), ("显式主/副标题结构", labelled, 0),
        ("说明句当标题（需求132 A3）", bad, 1), ("Markdown 污染路径（E103）", path_bad, 1),
        ("颜色列脏值", color_bad, 0), ("缺必填列", missing, 1),
    ]
    ok = True
    for name, row, min_err in cases:
        issues = validate_row(row)
        errs = [i for i in issues if i["severity"] == "error"]
        warns = [i for i in issues if i["severity"] != "error"]
        hit = "PASS" if (len(errs) >= min_err if min_err else not errs) else "FAIL"
        if hit == "FAIL":
            ok = False
        print("%s  %-28s error=%d warn/info=%d" % (hit, name, len(errs), len(warns)))
        for e in errs[:3]:
            print("        ✗ %s %s" % (e["field"], e["code"]))
    print("\n自检：%s" % ("全部通过" if ok else "有失败用例"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="飞书输入契约校验（配置驱动）")
    ap.add_argument("--schema", action="store_true", help="导出 JSON 规范")
    ap.add_argument("--doc", action="store_true", help="生成 Markdown 字段表")
    ap.add_argument("--check", metavar="JSONL", help="校验整张行数据表")
    ap.add_argument("--row", metavar="JSON", help="校验单行（JSON 字符串）")
    ap.add_argument("--selftest", action="store_true", help="内置正/反例自检")
    a = ap.parse_args()
    if a.schema:
        print(schema_json())
        return 0
    if a.doc:
        print(doc_markdown())
        return 0
    if a.selftest:
        return _selftest()
    if a.row:
        issues = validate_row(json.loads(a.row))
        print(format_issues(issues) or "（无问题）")
        return 1 if any(i["severity"] == "error" for i in issues) else 0
    if a.check:
        n = bad = 0
        with open(a.check, encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                if not ln.strip():
                    continue
                row = json.loads(ln)
                n += 1
                issues = validate_row(row)
                errs = [i for i in issues if i["severity"] == "error"]
                if errs:
                    bad += 1
                    print("需求 %s：%d 项错误" % (row.get("需求编号", "?"), len(errs)))
                    print(format_issues(errs))
        print("共 %d 行，%d 行不合规" % (n, bad))
        return 1 if bad else 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())

# ── 已实现规则索引（2026-11-25 核对）──────────────────────────────────────
#   E46  颜色列允许空格/逗号/顿号分隔          → 58 行
#   E107 「颜色+加绒」不是独立颜色，剥成基色 + 标记 → 212 行

