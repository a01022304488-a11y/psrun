"""把生成的 xlsx 转成可渲染的 HTML 表格（预览用）。

不做像素级还原，只保证：合并单元格正确、表头可辨、数值可读、加绒行有底色。
"""
import os
import openpyxl
from openpyxl.utils import get_column_letter

MAX_ROWS = 400
MAX_COLS = 40


def _color(cell):
    """取单元格填充色的 #rrggbb，无填充返回空。"""
    try:
        f = cell.fill
        if not f or not f.fgColor:
            return ""
        rgb = f.fgColor.rgb
        if isinstance(rgb, str) and len(rgb) == 8 and rgb not in ("00000000", "FFFFFFFF"):
            r, g, b = rgb[2:4], rgb[4:6], rgb[6:8]
            if r.lower() == g.lower() == b.lower() == "ff":
                return ""
            return "#" + r + g + b
    except Exception:
        pass
    return ""


def _text(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return ("%g" % v)
    return str(v)


def sheet_to_html(ws, max_rows=MAX_ROWS, max_cols=MAX_COLS):
    """返回 (thead_html, tbody_html, cols_count)。"""
    nrow = min(ws.max_row, max_rows)
    ncol = min(ws.max_column, max_cols)

    # 合并单元格
    start_span = {}
    covered = set()
    for rng in ws.merged_cells.ranges:
        r0, c0, r1, c1 = rng.min_row, rng.min_col, rng.max_row, rng.max_col
        start_span[(r0, c0)] = (r1 - r0 + 1, c1 - c0 + 1)
        for rr in range(r0, r1 + 1):
            for cc in range(c0, c1 + 1):
                if (rr, cc) != (r0, c0):
                    covered.add((rr, cc))

    rows_html = []
    for r in range(1, nrow + 1):
        tds = []
        for c in range(1, ncol + 1):
            if (r, c) in covered:
                continue
            cell = ws.cell(r, c)
            val = cell.value
            txt = _text(val)
            span = start_span.get((r, c))
            attr = ""
            if span:
                if span[0] > 1:
                    attr += f' rowspan="{span[0]}"'
                if span[1] > 1:
                    attr += f' colspan="{span[1]}"'
            bg = _color(cell)
            style = f' style="background:{bg}"' if bg else ""
            cls = "n" if isinstance(val, (int, float)) else ""
            bold = " font-weight:600" if (cell.font and cell.font.bold) else ""
            if bold:
                style = (style[:-1] + ';font-weight:600"') if style else ' style="font-weight:600"'
            tds.append(f'<td class="{cls}"{attr}{style}>{_esc(txt)}</td>')
        rows_html.append("<tr>" + "".join(tds) + "</tr>")

    # 表头行数（2026-12-16 修正）：
    #   新版 6 列价格表 / 尺码表 / 商品规格表：第 1 行就是表头 → head_n=1（否则第 2 行数据会被吞进 thead，
    #   它的 rowspan=6 跨 thead/tbody 失效 → 该组 L..4XL 行少一列、整体左移，正是 9860 截图的样子）
    #   旧版表：第 1 行是大标题、第 2 行才是表头 → head_n=2
    try:
        _a1 = str(ws.cell(1, 1).value or "").strip()
    except Exception:
        _a1 = ""
    _hdr1 = {"颜色分类", "颜色-尺码", "尺码", "商品规格"}
    head_n = 1 if _a1 in _hdr1 else 2
    head_n = min(head_n, len(rows_html))
    thead = "<thead>" + "".join(rows_html[:head_n]) + "</thead>" if head_n else ""
    tbody = "<tbody>" + "".join(rows_html[head_n:]) + "</tbody>"
    return thead, tbody, ncol


def _esc(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def xlsx_sheets(path, max_rows=MAX_ROWS):
    """读 xlsx，返回 [{name, rows, cols, thead, tbody}]。"""
    wb = openpyxl.load_workbook(path, data_only=True)
    out = []
    for ws in wb.worksheets:
        head, body, cols = sheet_to_html(ws, max_rows)
        out.append({
            "name": ws.title,
            "rows": min(ws.max_row, max_rows),
            "cols": cols,
            "thead": head,
            "tbody": body,
        })
    return out


def json_pairs(path):
    """manifest 之类的小 JSON → [(key, value)] 或嵌套转字符串。"""
    import json
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    rows = []
    for k, v in d.items():
        if isinstance(v, (dict, list)):
            v = json.dumps(v, ensure_ascii=False)
        rows.append((k, _text(v)))
    return rows
