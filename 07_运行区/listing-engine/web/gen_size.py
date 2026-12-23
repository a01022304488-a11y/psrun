# -*- coding: utf-8 -*-
"""尺码表.xlsx（2026-12-15 新增产物）

  列：尺码 | 详情页尺码列（腰围/坐围/… 由 LLM 读图）| 身高(cm) | 体重(斤) | 尺码备注
  身高/体重：详情页有就用详情页的（LLM size_chart），没有就按 rules 兜底表补
"""
import json
import re

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

import rules
import config


def chart_rows(sheet):
    """Older exports have the item title above the header and a source note below the data."""
    rows = sheet.iter_rows(values_only=True)
    first = next(rows, (None,))
    legacy = str(first[0] or "").strip().endswith(" 尺码表")
    if not legacy:
        yield first
    for row in rows:
        if legacy and str(row[0] or "").startswith("数据来源："):
            break
        yield row


def read_sizes(path):
    """Read the size column in worksheet order, preserving numeric codes as text."""
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook["尺码表"] if "尺码表" in workbook.sheetnames else workbook.worksheets[0]
        rows = chart_rows(sheet)
        if str(next(rows, (None,))[0] or "").strip() not in {"尺码", "尺码大小"}:
            raise ValueError("尺码表第一列缺少尺码表头")
        sizes = [str(row[0]).strip() for row in rows if row[0] is not None and str(row[0]).strip()]
    finally:
        workbook.close()
    if not sizes:
        raise ValueError("尺码表没有可用的尺码")
    if len(sizes) != len(set(sizes)):
        raise ValueError("尺码表存在重复尺码，请核对后重新生成价格表")
    return sizes


def format_range(value, unit, *, source_unit=None):
    if isinstance(value, (list, tuple)):
        value = "-".join(str(part) for part in value if part not in (None, ""))
    match = re.fullmatch(r"(?:建议\s*)?(\d+(?:\.\d+)?)\s*(?:[-－—–~～至]\s*(\d+(?:\.\d+)?)\s*)?(cm|厘米|斤|kg|公斤|千克)?",
                         str(value if value is not None else "").strip(), re.I)
    if not match:
        return ""
    lower, upper, stated_unit = match.groups()
    stated_unit = stated_unit or source_unit
    allowed = {"cm", "厘米"} if unit == "cm" else {"斤", "kg", "公斤", "千克"}
    if stated_unit and stated_unit.lower() not in allowed:
        return ""
    if stated_unit and stated_unit.lower() in {"kg", "公斤", "千克"}:
        lower = f"{float(lower) * 2:g}"
        upper = f"{float(upper) * 2:g}" if upper else None
    if upper and float(upper) < float(lower):
        return ""
    return f"{lower}-{upper}" if upper else lower


def format_interval(value, unit, *, source_unit=None):
    interval = format_range(value, unit, source_unit=source_unit)
    lower, separator, upper = interval.partition("-")
    return interval if separator and float(lower) < float(upper) else ""


def single_measurement(value, size, name):
    measurement = format_range(value, "cm")
    if not measurement or "-" in measurement:
        raise ValueError(f"尺码 {size} 的{name}需要一个实测数值：{value}")
    return measurement


def chart_grid(sizes, category, size_chart):
    """Build the same size rows for the workbook, summary and listing manifest."""
    cols = list(size_chart.get("columns") or []) if size_chart.get("found", True) else []
    detail_rows = {str(size).strip().upper(): values for size, values in (size_chart.get("rows") or {}).items()}
    recommendations = {str(size).strip().upper(): values for size, values in (size_chart.get("height_weight") or {}).items()}
    height_index = next((i for i, col in enumerate(cols) if "身高" in str(col)), None)
    weight_index = next((i for i, col in enumerate(cols) if "体重" in str(col)), None)
    weight_unit = "kg" if weight_index is not None and re.search(r"kg|公斤|千克", str(cols[weight_index]), re.I) else None
    detail_indices = [i for i, col in enumerate(cols) if col and not re.search(r"身高|体重|备注", str(col))]
    is_pants = "裤" in category
    reference = {}
    if is_pants:
        source = config.REFERENCES_DIR / "尺码兜底表.json"
        reference = json.loads(source.read_text(encoding="utf-8"))["mens_pants_recommendations"]["height_cm_and_weight_jin"]
    use_other_height_fallback = height_index is None and not any(row and row[0] for row in recommendations.values())

    def cell(values, index):
        value = values[index] if index is not None and index < len(values) else None
        return None if isinstance(value, str) and value.strip() in {"", "-", "–", "—", "无", "未提供"} else value

    headers = ["尺码"] + [cols[i] for i in detail_indices] + ["身高(cm)", "体重(斤)", "尺码备注"]
    rows = []
    for size in sizes:
        code = str(size).strip().upper()
        details = detail_rows.get(code) or []
        recommendation = recommendations.get(code) or []
        if is_pants:
            default_height, default_weight = reference.get(code, ("", ""))
        else:
            default_height = rules.FALLBACK_HEIGHT.get(code, "") if use_other_height_fallback else ""
            default_weight = rules.FALLBACK_WEIGHT.get(code, "")
        height = (format_interval(cell(recommendation, 0), "cm")
                  or format_interval(cell(details, height_index), "cm") or default_height)
        weight = (format_interval(cell(recommendation, 1), "斤")
                  or format_interval(cell(details, weight_index), "斤", source_unit=weight_unit) or default_weight)
        measurements = [cell(details, i) for i in detail_indices]
        rows.append([size, *measurements, height, weight, f"建议{weight}斤" if weight else ""])
    return headers, rows


def build(proj, out_path, size_chart=None):
    sizes = proj.get("sizes") if isinstance(proj.get("sizes"), list) and proj.get("sizes") \
        else (json.loads(proj.get("sizes_json") or "[]") or rules.DEFAULT_SIZES)
    hdr, rows = chart_grid(sizes, proj.get("category") or "休闲裤", size_chart or {})

    wb = openpyxl.Workbook()
    wb.properties.title = f"{proj['stall']}-{proj['style_no']} 尺码表"
    if proj.get("id"):
        wb.properties.identifier = f"listing-project:{proj['id']}"
    ws = wb.active
    ws.title = "尺码表"
    for j, h in enumerate(hdr, 1):
        c = ws.cell(row=1, column=j, value=h)
        c.font = Font(name="微软雅黑", size=10, bold=True)

    for i, vals in enumerate(rows, 2):
        for j, v in enumerate(vals, 1):
            if 1 < j <= len(hdr) - 3 and v not in (None, ""):
                measurement = single_measurement(v, vals[0], hdr[j - 1])
                if not isinstance(v, (int, float)):
                    v = measurement
            ws.cell(row=i, column=j, value=v)

    for j in range(1, len(hdr) + 1):
        ws.column_dimensions[get_column_letter(j)].width = 10 if j > 1 else 6
    ws.column_dimensions[get_column_letter(len(hdr))].width = 14
    wb.save(out_path)
    return {"path": out_path, "rows": len(rows), "cols": list((size_chart or {}).get("columns") or [])}
