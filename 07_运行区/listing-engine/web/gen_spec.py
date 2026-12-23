# -*- coding: utf-8 -*-
"""商品规格.xlsx（2026-12-15 新增产物）：单列「商品规格」，按颜色分类顺序（加绒在前→常规在后）"""
import json

import openpyxl
from openpyxl.styles import Font


def build(proj, out_path):
    colors = proj.get("colors") if isinstance(proj.get("colors"), list) and proj.get("colors") else json.loads(proj.get("colors_json") or "[]")
    fleece = [c for c in colors if c.get("fleece")]
    normal = [c for c in colors if not c.get("fleece")]
    vals = [c["name"] for c in fleece + normal]

    wb = openpyxl.Workbook()
    wb.properties.title = f"{proj['stall']}-{proj['style_no']} 商品规格"
    if proj.get("id"):
        wb.properties.identifier = f"listing-project:{proj['id']}"
    ws = wb.active
    ws.title = "商品规格"
    ws["A1"] = "商品规格"
    ws["A1"].font = Font(bold=True)
    for i, v in enumerate(vals, 2):
        ws.cell(row=i, column=1, value=v)
    ws.column_dimensions["A"].width = 18
    wb.save(out_path)
    return {"path": out_path, "values": vals}
