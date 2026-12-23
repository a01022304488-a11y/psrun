# -*- coding: utf-8 -*-
"""价格库存商品编码表（2026-12-15 新版：与抖店「价格库存」页同款 6 列格式）

  第1行表头：颜色分类 | 尺码大小 | 价格 | 现货库存 | SKUID | 商家编码
  每行一个 SKU，尺码按尺码表顺序展开，颜色分类列按每色实际尺码数合并。
"""
import openpyxl
import os
import re
import tempfile
from pathlib import Path
from zipfile import BadZipFile
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

import rules
import baleno

COLS = ["颜色分类", "尺码大小", "价格", "现货库存", "SKUID", "商家编码"]


def saved_baleno_codes(path, style, skus):
    if not path or not Path(path).is_file():
        return {}
    try:
        styles = baleno.style_codes(style)
        expected = {sku["general_code"]: styles.get(baleno.sku_style_label(styles, sku["color"], sku["fleece"]))
                    for sku in skus}
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            if "编码对应" not in book.sheetnames:
                return {}
            return {general:code for _, _, general, code, recorded_style in
                    book["编码对应"].iter_rows(min_row=2, max_col=5, values_only=True)
                    if general and code and recorded_style and recorded_style == expected.get(general)}
        finally:
            book.close()
    except (OSError, ValueError, BadZipFile, KeyError):
        return {}


def _write_mapping(workbook, rows, styles):
    name = "编码对应"
    if name in workbook.sheetnames:
        del workbook[name]
    sheet = workbook.create_sheet(name)
    sheet.append(["颜色分类", "尺码大小", "通用编码", "班尼路编码", "班尼路款式编码"])
    for row in rows:
        style = styles[baleno.sku_style_label(styles, row["color"], row["fleece"])]
        sheet.append([row["color"], row["size"], row["general_code"], row["code"], style])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for column, width in {"A":18, "B":12, "C":40, "D":28, "E":24}.items():
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"


def apply_baleno_codes(path, project, colors, sizes):
    """Repair the bound task copy using the supplier lookup and preserve its prices and stock."""
    codes = baleno.resolve(project, colors, sizes)
    workbook = openpyxl.load_workbook(path)
    try:
        sheet = workbook.worksheets[0]
        for number, cells in enumerate(sheet.iter_rows(max_row=10, values_only=True), 1):
            columns = {str(name or "").strip(): i for i, name in enumerate(cells, 1)}
            spec = columns.get("颜色-尺码")
            color_column, size_column = columns.get("颜色分类"), columns.get("尺码大小")
            code_column = columns.get("商家编码") or columns.get("商品编码")
            if code_column and (spec or (color_column and size_column)):
                break
        else:
            raise ValueError("班尼路价格表缺少颜色、尺码或商家编码列")

        seen, color = set(), ""
        for row in range(number + 1, sheet.max_row + 1):
            if spec:
                pair = str(sheet.cell(row, spec).value or "").strip()
                if not pair or pair.startswith(("合计", "说明")):
                    break
                color, separator, size = pair.rpartition("-")
                if not separator:
                    raise ValueError(f"价格表第 {row} 行缺少颜色或尺码")
            else:
                color = str(sheet.cell(row, color_column).value or color).strip()
                size = str(sheet.cell(row, size_column).value or "").strip()
                if not size or color.startswith(("合计", "说明")):
                    break
            size = re.split(r"[（(]", size, maxsplit=1)[0].strip()
            key = (color, size)
            if key not in codes or key in seen:
                raise ValueError(f"价格表规格 {color}/{size} 与当前班尼路商品不一致或重复")
            seen.add(key)
            sheet.cell(row, code_column, codes[key])
        if seen != set(codes):
            raise ValueError("价格表缺少当前班尼路商品的颜色或尺码")
        if "编码对应" in workbook.sheetnames:
            del workbook["编码对应"]
        workbook.save(path)
    finally:
        workbook.close()
    return codes


def build(proj, out_path, *, sizes):
    """Expand every color using the size workbook's list."""
    if not sizes:
        raise ValueError("缺少尺码表中的尺码")
    rows = rules.expand_sku({**proj, "sizes": sizes})
    if baleno.enabled(proj):
        colors = {row["color"]: {"name":row["color"], "fleece":row["fleece"]} for row in rows}
        codes = baleno.resolve(proj, colors.values(), sizes)
        for row in rows:
            row["code"] = codes[(row["color"], row["size"])]

    wb = openpyxl.Workbook()
    wb.properties.title = f"{proj['stall']}-{proj['style_no']} 价格库存商品编码表"
    if proj.get("id"):
        wb.properties.identifier = f"listing-project:{proj['id']}"
    ws = wb.active
    ws.title = "价格库存"
    for j, h in enumerate(COLS, 1):
        c = ws.cell(row=1, column=j, value=h)
        c.font = Font(name="微软雅黑", size=10, bold=True)

    for i, r in enumerate(rows):
        rr = 2 + i
        vals = [r.get("color") or r["spec"].rsplit("-", 1)[0], r.get("size") or r["spec"].rsplit("-", 1)[1],
                r["price"], r["stock"], "-", r["code"]]
        for j, v in enumerate(vals, 1):
            ws.cell(row=rr, column=j, value=v)

    # 颜色分类：同一颜色连续 n=len(sizes) 行合并
    n = len(sizes)
    i = 2
    while i <= 1 + len(rows):
        if n > 1:
            ws.merge_cells(start_row=i, start_column=1, end_row=i + n - 1, end_column=1)
        ws.cell(row=i, column=1).alignment = Alignment(vertical="center", horizontal="left")
        i += n

    for j, w in {1: 14, 2: 10, 3: 8, 4: 10, 5: 8, 6: 32}.items():
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = "A2"
    if baleno.enabled(proj):
        _write_mapping(wb, rows, baleno.style_codes(proj["baleno_style_code"]))

    target = Path(out_path)
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.stem}-", suffix=".xlsx", dir=target.parent)
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        wb.save(temp_path)
        temp_path.replace(target)
    finally:
        wb.close()
        temp_path.unlink(missing_ok=True)
    return {"path": out_path, "rows": len(rows), "fleece_rows": sum(1 for r in rows if r.get("fleece"))}
