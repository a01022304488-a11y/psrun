# -*- coding: utf-8 -*-
"""三张表：AI识图表 / 文字信息表 / 基础信息表（整合）。"""
import os

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from gen_size import chart_grid
from manifest import top_recognition_fields

XL_PRIMARY = "FF4472C4"
XL_LIGHT = "FFD9E2F3"
XL_BORDER = "FFBFBFBF"
XL_DARK = "FF1F3864"
XL_WARN = "FFFFF2CC"
XL_OK = "FFC6EFCE"
XL_GRAY = "FFF2F2F2"

thin = Side(style="thin", color=XL_BORDER)
BORDER = Border(left=thin, right=thin, top=thin, bottom=thin)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)

# 可视觉判读的字段
AI_FIELDS = ["腰型", "裤型", "裤长", "裤脚口款式", "裤门襟", "弹力", "风格",
             "图案", "流行元素", "服饰工艺", "功能", "下摆设计",
             "服装口袋样式", "组合件数", "适用人群", "厚度", "是否加绒",
             "适用季节", "商品类型"]

# 文字信息表额外字段
TEXT_EXTRA = ["商品品名", "面料卖点", "执行标准"]

# 基础信息表 42 字段 → (显示名, 取值 key)
BASE_FIELDS = [
    ("腰型", "腰型"), ("裤型", "裤型"), ("裤长", "裤长"),
    ("裤脚口款式", "裤脚口款式"), ("裤门襟", "裤门襟"), ("弹力", "弹力"),
    ("风格", "风格"), ("图案", "图案"), ("流行元素", "流行元素"),
    ("服饰工艺", "服饰工艺"), ("功能", "功能"), ("下摆设计", "下摆设计"),
    ("服装口袋样式", "服装口袋样式"), ("组合件数", "组合件数"), ("适用人群", "适用人群"),
    ("面料材质", "面料材质"), ("里料材质", "里料材质"), ("辅料材质", "辅料材质"),
    ("材质成分含量", "材质成分含量"), ("里料材质成分含量", "里料材质成分含量"),
    ("厚度", "厚度"), ("是否加绒", "是否加绒"), ("是否加大码", "是否加大码"),
    ("适用季节", "适用季节"), ("产地", "产地"), ("商品类型", "商品类型"),
    ("安全等级", "安全等级"), ("拉链品牌", "拉链品牌"), ("克重", "克重"),
    ("上市时间", "上市时间"), ("商品标题", "商品标题"), ("导购短标题", "导购短标题"),
    ("货号", "货号"), ("颜色分类", "颜色分类"), ("颜色分类·添加规格图", "颜色分类·添加规格图"),
    ("尺码分类·添加规格图", "尺码分类·添加规格图"), ("尺码大小", "尺码大小"),
    ("尺码表数值", "尺码表数值"), ("尺码备注", "尺码备注"),
    ("价格", "价格"), ("现货库存", "现货库存"), ("商家编码", "商家编码"),
]
PANTS_FIELDS = {"腰型", "裤型", "裤长", "裤脚口款式", "裤门襟"}

# 应留空（平台易自己编）的字段
SHOULD_EMPTY = {"里料材质", "里料材质成分含量", "拉链品牌", "克重", "辅料材质"}


def _sheet(wb, title, sub, headers, widths):
    ws = wb.active
    ws.title = title
    n = len(headers)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=n)
    c = ws.cell(row=1, column=1, value=sub)
    c.font = Font(name="微软雅黑", size=12, bold=True, color=XL_DARK)
    c.fill = PatternFill("solid", fgColor=XL_LIGHT)
    c.alignment = LEFT
    ws.row_dimensions[1].height = 30
    for j, h in enumerate(headers, 1):
        cell = ws.cell(row=2, column=j, value=h)
        cell.font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFFFF")
        cell.fill = PatternFill("solid", fgColor=XL_PRIMARY)
        cell.alignment = CENTER
        cell.border = BORDER
    ws.row_dimensions[2].height = 26
    for j, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = "A3"
    return ws


def build_ai(proj, data, out_path):
    """AI识图表：纯视觉判读值。"""
    ai = data.get("ai_read") or {}
    wb = openpyxl.Workbook()
    ws = _sheet(wb, "AI识图",
                f"{proj['stall']}-{proj['style_no']} AI识图表｜只靠商品图视觉判断，不读图上文字",
                ["字段", "AI识图值", "可信度", "说明"], [20, 26, 10, 34])

    visual_fields = top_recognition_fields(proj.get("category")) or AI_FIELDS
    for i, f in enumerate(visual_fields):
        rr = 3 + i
        v = (ai.get(f) or "").strip()
        ws.cell(row=rr, column=1, value=f)
        ws.cell(row=rr, column=2, value=v)
        ws.cell(row=rr, column=3, value="★★★★★" if v else "—")
        ws.cell(row=rr, column=4, value="" if v else "图上判断不出，需人工确认")
        for j in range(1, 5):
            cell = ws.cell(row=rr, column=j)
            cell.border = BORDER
            cell.font = Font(name="微软雅黑", size=10, bold=(j == 1))
            cell.alignment = LEFT if j in (1, 2, 4) else CENTER
        if not v:
            ws.cell(row=rr, column=2).fill = PatternFill("solid", fgColor=XL_WARN)

    ws.auto_filter.ref = f"A2:D{2 + len(visual_fields)}"

    mr = 3 + len(visual_fields) + 1
    meta = data.get("_meta") or {}
    ws.cell(row=mr, column=1, value=f"识别模型：{meta.get('model', '')}｜送图 {meta.get('count', 0)} 张 / {meta.get('sent_kb', 0)} KB")
    ws.cell(row=mr, column=1).font = Font(name="微软雅黑", size=9, color=XL_BORDER)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    wb.save(out_path)
    return out_path


def build_text(proj, data, out_path):
    """文字信息表：只从图上印的文字里提取。"""
    tx = data.get("text_read") or {}
    fab = data.get("fabric") or {}
    chart = data.get("size_chart") or {}

    wb = openpyxl.Workbook()
    ws = _sheet(wb, "文字信息",
                f"{proj['stall']}-{proj['style_no']} 文字信息表｜只提取图上印的文字，不做视觉推断",
                ["字段", "文字信息值", "等级", "出处"], [22, 34, 10, 34])

    rows = []
    # 品名 / 卖点 / 标准
    for f in TEXT_EXTRA:
        rows.append((f, (tx.get(f) or "").strip(), "详情页文案"))
    # 属性（文字版）
    for f in top_recognition_fields(proj.get("category")) or AI_FIELDS:
        rows.append((f, (tx.get(f) or "").strip(), "详情页文案"))
    # 吊牌
    outer = fab.get("outer") or []
    if outer:
        rows.append(("面料材质", " ".join(f"{x.get('name','')}{x.get('pct','')}%" for x in outer if x.get("name")), "吊牌"))
    if fab.get("lining"):
        rows.append(("里料材质", " ".join(f"{x.get('name','')}%{x.get('pct','')}" for x in fab["lining"] if x.get("name")), "吊牌"))
    if fab.get("standard"):
        rows.append(("执行标准", fab["standard"], "吊牌"))
    if fab.get("safety_class"):
        rows.append(("安全等级", fab["safety_class"], "吊牌"))
    if fab.get("origin"):
        rows.append(("产地", fab["origin"], "吊牌"))
    # 尺码表
    if chart.get("found"):
        rows.append(("尺码表", f"{len(chart.get('columns') or [])} 列 × {len(chart.get('rows') or {})} 码", f"详情页第 {chart.get('source_index', '?')} 张"))

    for i, (f, v, src) in enumerate(rows):
        rr = 3 + i
        ws.cell(row=rr, column=1, value=f)
        ws.cell(row=rr, column=2, value=v)
        ws.cell(row=rr, column=3, value="★★★★★" if v else "—")
        ws.cell(row=rr, column=4, value=src if v else "")
        for j in range(1, 5):
            cell = ws.cell(row=rr, column=j)
            cell.border = BORDER
            cell.font = Font(name="微软雅黑", size=10, bold=(j == 1))
            cell.alignment = LEFT if j in (1, 2, 4) else CENTER
        if not v:
            ws.cell(row=rr, column=2).fill = PatternFill("solid", fgColor=XL_WARN)

    ws.auto_filter.ref = f"A2:D{2 + len(rows)}"

    # 尺码表明细
    if chart.get("found") and chart.get("columns"):
        SEC = 3 + len(rows) + 2
        cols = chart["columns"]
        ws.cell(row=SEC, column=1, value="尺码表明细（原样抄录，未换算）")
        ws.cell(row=SEC, column=1).font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFFFF")
        ws.cell(row=SEC, column=1).fill = PatternFill("solid", fgColor=XL_PRIMARY)
        for j, h in enumerate(["尺码"] + list(cols), 1):
            cell = ws.cell(row=SEC + 1, column=j, value=h)
            cell.font = Font(name="微软雅黑", size=10, bold=True)
            cell.fill = PatternFill("solid", fgColor=XL_LIGHT)
            cell.alignment = CENTER
            cell.border = BORDER
        for i, (sz, vals) in enumerate((chart.get("rows") or {}).items()):
            rr = SEC + 2 + i
            for j, v in enumerate([sz] + list(vals), 1):
                cell = ws.cell(row=rr, column=j, value=v)
                cell.font = Font(name="微软雅黑", size=10, bold=(j == 1))
                cell.alignment = CENTER
                cell.border = BORDER

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    wb.save(out_path)
    return out_path


def _has_fleece(proj):
    return any(c.get("fleece") for c in (proj.get("colors") or []))


def _clean_safety(v):
    """GB 18401-2010 B类 → B类"""
    import re as _re
    m = _re.search(r"([ABC]\s*类)", str(v or ""))
    return m.group(1).replace(" ", "") if m else (str(v or "").strip())


def _clean_craft(v):
    """服饰工艺只留织造工艺；侧边条纹/明线属图案，清掉"""
    s2 = str(v or "").strip()
    if not s2:
        return ""
    for ok in ("针织", "梭织", "机织", "涂层", "水洗", "刺绣"):
        if ok in s2:
            return ok
    if any(bad in s2 for bad in ("条纹", "明线", "抽绳", "印花", "贴袋", "侧边")):
        return ""
    return s2


def build_base(proj, data, out_path):
    """基础信息表：AI识图 + 文字信息 整合后的最终值。"""
    import rules

    merged = data.get("merged") or {}
    ai = data.get("ai_read") or {}
    tx = data.get("text_read") or {}
    fab = data.get("fabric") or {}
    chart = data.get("size_chart") or {}
    top_fields = top_recognition_fields(proj.get("category"))
    base_fields = BASE_FIELDS
    if top_fields:
        base_fields = list(dict.fromkeys(
            [(field, field) for field in top_fields] + [entry for entry in BASE_FIELDS if entry[0] not in PANTS_FIELDS]
        ))

    v, src, note = {}, {}, {}

    def put(k, val, s, n=""):
        v[k] = "" if val is None else str(val).strip()
        src[k] = s if v[k] else ""
        if n:
            note[k] = n

    # 视觉/文字属性
    for f in top_fields or AI_FIELDS:
        mv = (merged.get(f) or "").strip()
        if mv:
            put(f, mv, "AI识图+文字")
        elif (ai.get(f) or "").strip():
            put(f, ai[f], "AI识图")
        elif (tx.get(f) or "").strip():
            put(f, tx[f], "文字信息")

    # ---------- 规则覆盖（比看图判断可靠） ----------
    fleece = _has_fleece(proj)
    if top_fields:
        put("是否加绒", "是" if fleece else "否", "规格登记")
    elif fleece:
        put("是否加绒", "是", "项目有加绒色·规则")
        put("厚度", "加绒加厚款", "项目有加绒色·规则")
        put("适用季节", "秋冬", "加绒款·规则")
    else:
        put("是否加绒", "否", "全部常规色·规则")
        put("厚度", "厚款", "全部常规色·规则")
        if not v.get("适用季节"):
            put("适用季节", "秋冬", "默认值")

    # 适用人群固定「通用」（厅长 2026-12-16 口径，不按识图结果/白名单其它值）
    put("适用人群", "通用", "厅长口径·固定")

    # 工艺只保留织造工艺
    if not top_fields and v.get("服饰工艺"):
        c2 = _clean_craft(v["服饰工艺"])
        if c2 != v["服饰工艺"]:
            put("服饰工艺", c2, src.get("服饰工艺", "") + "(已清洗)" if c2 else "看图误判·清空",
                "" if c2 else "模型把「侧边条纹」当工艺，已清空，需人工选针织/梭织")

    # 安全等级去 GB 号
    if v.get("安全等级"):
        put("安全等级", _clean_safety(v["安全等级"]), src.get("安全等级", ""))

    # 材质
    outer = fab.get("outer") or []
    if outer:
        put("面料材质", " ".join(f"{x.get('name','')}{x.get('pct','')}%" for x in outer if x.get("name")), "吊牌")
        pcts = [x.get("pct") for x in outer if isinstance(x.get("pct"), (int, float))]
        if pcts:
            # 主成分 ±5 个百分点（棉 64% → 59%(含)-69%(不含)）
            m = int(max(pcts))
            lo, hi = m - 5, m + 5
            put("材质成分含量", f"{lo}%(含)-{hi}%(不含)", "吊牌推算")
    else:
        put("面料材质", "", "吊牌缺", "吊牌没识别到成分，需人工补")

    if fab.get("lining"):
        put("里料材质", " ".join(f"{x.get('name','')}{x.get('pct','')}%" for x in fab["lining"] if x.get("name")), "吊牌")
    else:
        put("里料材质", "", "吊牌无", "平台可能自动填值，需清空")

    put("辅料材质", "", "吊牌无", "平台可能自动填值，需清空")
    put("里料材质成分含量", "", "吊牌无", "平台可能自动填值，需清空")
    put("拉链品牌", "", "无拉链", "平台可能自动填值，需清空")
    put("克重", "", "吊牌无", "平台可能自动填值，需清空")

    # 吊牌其余
    put("安全等级", fab.get("safety_class") or "B类", "吊牌" if fab.get("safety_class") else "默认值")
    put("产地", fab.get("origin") or "中国大陆", "吊牌" if fab.get("origin") else "默认值")

    # 规则算
    put("货号", rules.project_item_no(proj), "项目登记")
    put("上市时间", "2026", "默认值")
    put("是否加大码", "是" if "4XL" in (proj.get("sizes") or []) else "否", "按尺码段")

    colors = proj.get("colors") or []
    fl = " / ".join(c["name"] for c in colors if c.get("fleece"))
    nm = " / ".join(c["name"] for c in colors if not c.get("fleece"))
    put("颜色分类", (fl + " → " if fl and nm else fl) + nm, "项目登记")
    put("尺码大小", "/".join(proj.get("sizes") or []), "项目登记")
    put("颜色分类·添加规格图", "打开", "规则")
    put("尺码分类·添加规格图", "关闭", "规则")

    pn, pf = rules.sale_price(proj), rules.sale_price(proj, True)
    put("价格", " / ".join(label + str(value) for label, value in (("常规 ", pn), ("加绒 ", pf))
                            if value is not None), "项目登记" if proj.get("sale_normal") is not None or
        proj.get("sale_fleece") is not None else "成本价查档")
    put("现货库存", "每行 10000", "规则")
    put("商家编码", f"{len(rules.expand_sku(proj))} 条（见价格表）", "规则")
    put("尺码表数值", (f"详情页第 {chart.get('source_index','?')} 张，{len(chart.get('columns') or [])} 列 × {len(chart.get('rows') or {})} 码"
                      if chart.get("found") else "详情页未识别到，仅兜底"), "AI识图" if chart.get("found") else "兜底表")
    sizes = proj.get("sizes") or rules.DEFAULT_SIZES
    headers, size_rows = chart_grid(sizes, proj.get("category") or "休闲裤", chart)
    put("尺码备注", f"{sum(bool(row[-1]) for row in size_rows)} 条（按建议体重）", "详情优先，缺项查通用表")
    put("商品标题", "", "平台 AI 推荐", "上架时点「AI 推荐」取")
    put("导购短标题", "", "标题解析", "上架时从标题解析，≤12 字")

    wb = openpyxl.Workbook()
    if proj.get("id"):
        wb.properties.identifier = f"listing-project:{proj['id']}"
    ws = _sheet(wb, "基础信息表",
                f"{proj['stall']}-{proj['style_no']} 基础信息表｜AI识图 + 文字信息 整合后的最终值，上架照此填",
                ["字段", "最终值", "来源", "核对状态", "备注"], [20, 42, 16, 10, 32])

    for i, (label, key) in enumerate(base_fields):
        rr = 3 + i
        val = v.get(key, "")
        ws.cell(row=rr, column=1, value=label)
        ws.cell(row=rr, column=2, value=val)
        ws.cell(row=rr, column=3, value=src.get(key, ""))
        ws.cell(row=rr, column=4, value="待核对" if val else "留空")
        ws.cell(row=rr, column=5, value=note.get(key, ""))
        for j in range(1, 6):
            cell = ws.cell(row=rr, column=j)
            cell.border = BORDER
            cell.font = Font(name="微软雅黑", size=10, bold=(j == 1))
            cell.alignment = LEFT if j in (1, 2, 5) else CENTER
        if not val:
            ws.cell(row=rr, column=2).fill = PatternFill("solid", fgColor=XL_WARN)
        if key in SHOULD_EMPTY and not val:
            ws.cell(row=rr, column=5).fill = PatternFill("solid", fgColor=XL_WARN)

    LAST = 2 + len(base_fields)
    ws.auto_filter.ref = f"A2:E{LAST}"

    # 尺码表
    SEC = LAST + 3
    c = ws.cell(row=SEC, column=1, value="尺码表（详情优先，身高体重缺项用通用表）")
    c.font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFFFF")
    c.fill = PatternFill("solid", fgColor=XL_PRIMARY)
    c.alignment = LEFT
    ws.row_dimensions[SEC].height = 26

    for j, h in enumerate(headers, 1):
        cell = ws.cell(row=SEC + 1, column=j, value=h)
        cell.font = Font(name="微软雅黑", size=10, bold=True)
        cell.fill = PatternFill("solid", fgColor=XL_LIGHT)
        cell.alignment = CENTER
        cell.border = BORDER

    for i, vals in enumerate(size_rows):
        rr = SEC + 2 + i
        for j, val in enumerate(vals, 1):
            cell = ws.cell(row=rr, column=j, value=val)
            cell.font = Font(name="微软雅黑", size=10, bold=(j == 1))
            cell.alignment = CENTER
            cell.border = BORDER

    meta = data.get("_meta") or {}
    MR = SEC + 2 + len(sizes) + 2
    for k, t in enumerate([
        f"识别模型：{meta.get('model','')}｜送图 {meta.get('count',0)} 张 / {meta.get('sent_kb',0)} KB",
        "比对顺序：AI识图表 / 文字信息表 → 本表整合值 → 上架后与平台实际值逐项核对。",
        "标黄=建议留空；备注里写「平台可能自动填值」的，上架后必须在平台确认为空。",
    ]):
        cell = ws.cell(row=MR + k, column=1, value=t)
        cell.font = Font(name="微软雅黑", size=9, color=XL_BORDER)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    wb.save(out_path)
    return out_path
