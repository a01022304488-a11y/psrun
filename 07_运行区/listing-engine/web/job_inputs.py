"""Freeze the workbooks and interpreted rows for exactly one listing run."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import openpyxl

import config
import baleno
import gen_price
import gen_size
import rules


def read_chart(path):
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook["尺码表"] if "尺码表" in workbook.sheetnames else workbook.worksheets[0]
        rows = gen_size.chart_rows(sheet)
        headers = [str(cell or "").strip() for cell in next(rows)]
        chart = {}
        for row in rows:
            size = str(row[0] or "").strip()
            if not size:
                continue
            fields = {}
            note = ""
            for name, cell in zip(headers[1:], row[1:]):
                value = str(cell).strip() if cell is not None else ""
                if not name or not value:
                    continue
                if "备注" in name:
                    note = value
                elif "身高" in name or "体重" in name:
                    height = "身高" in name
                    unit = "cm" if height else "斤"
                    source_unit = "kg" if not height and any(token in name.lower() for token in ("kg", "公斤", "千克")) else None
                    interval = gen_size.format_interval(value, unit, source_unit=source_unit)
                    if not interval:
                        raise ValueError(f"尺码 {size} 的{name}需要有效区间（下限小于上限）")
                    fields["身高" if height else "体重"] = interval.split("-")
                else:
                    fields[name] = [gen_size.single_measurement(value, size, name)]
            chart[size] = {"fields": fields, "note": note}
        return chart
    finally:
        workbook.close()


def prepare(project, manifest):
    """Bind numbered demand, item number and input hashes before the browser opens."""
    source_info = rules.validate_material_source(project)
    item_no = rules.project_item_no(project)
    if (not item_no or manifest.get("item_no") != item_no or
            any(project[field] != manifest.get(field) for field in ("id", "stall", "style_no")) or
            Path(manifest["src"]) != Path(source_info["path_norm"])):
        raise ValueError("上架清单的需求编号、档口、货号或素材目录与登记不一致")
    for key in ("tag", "video"):
        if manifest.get(key) and Path(manifest[key]).parent != Path(manifest["src"]):
            raise ValueError("吊牌或视频不属于本款素材目录")
    directory = config.RUNTIME_DIR / "jobs" / manifest["task_name"]
    directory.mkdir(parents=True, exist_ok=False)
    stem = f"{project['stall']}-{project['style_no']}"
    names = {"xlsx": "价格库存商品编码表", "size_xlsx": "尺码表",
             "spec_xlsx": "商品规格", "base_xlsx": "基础信息表"}
    inputs = {}
    for key, name in names.items():
        filename = f"{stem}-{name}.xlsx"
        if Path(filename).name != filename:
            raise ValueError("档口名或款号含有路径分隔符")
        source = Path(manifest[key]).resolve()
        if source != config.project_dir(project["id"]) / filename or not source.is_file():
            raise ValueError(f"需求 #{project['id']} 缺少对应的{filename}")
        target = directory / filename
        shutil.copyfile(source, target)
        manifest[key] = str(target)
        inputs[key] = target

    if hashlib.sha256(inputs["base_xlsx"].read_bytes()).hexdigest() != manifest.get("base_digest"):
        raise ValueError("读取属性后基础信息表已变化，请核对后重新入队")
    colors = {color["name"]: color for color in manifest["colors"]}
    for key in names:
        workbook = openpyxl.load_workbook(inputs[key], read_only=True, data_only=True)
        try:
            title = (workbook.properties.title or "").strip()
            if key == "base_xlsx":
                # Older base sheets identify the item by a row, without a workbook title.
                rows = workbook.active.iter_rows(max_col=2, max_row=200, values_only=True)
                first, *data = rows
                heading = str(first[0] or "").strip()
                numbers = [str(value or "").strip() for field, value in data if str(field).strip() == "货号"]
                if numbers != [item_no]:
                    raise ValueError(f"基础信息表货号与需求不符，预期 {item_no}，表内为 {'、'.join(numbers) or '空'}")
                if heading != "字段" and not heading.startswith(stem + " 基础信息表"):
                    raise ValueError(f"基础信息表内的档口款号与 {stem} 不符")
            else:
                if key == "size_xlsx" and title in ("", "OpenXML Workbook"):
                    title = str(workbook.active["A1"].value or "").strip()
                if title != f"{stem} {names[key]}":
                    raise ValueError(f"{names[key]}内的档口款号与 {stem} 不符或缺失，请核对后重新生成该表")
            owner = workbook.properties.identifier or ""
            if owner.startswith("listing-project:") and owner != f"listing-project:{project['id']}":
                raise ValueError(f"{names[key]}属于其他需求，当前需求 #{project['id']}，表内需求 #{owner.split(':')[-1]}")
            if key == "spec_xlsx":
                specs = [str(row[0]).strip() for row in workbook.active.iter_rows(min_row=2, values_only=True) if row[0]]
                if len(specs) != len(colors) or set(specs) != set(colors):
                    raise ValueError("商品规格表与需求的颜色不一致")
        finally:
            workbook.close()

    sizes = gen_size.read_sizes(inputs["size_xlsx"])
    chart = read_chart(inputs["size_xlsx"])
    if not colors or list(chart) != sizes:
        raise ValueError("商品颜色或尺码表不完整")
    supplier_codes = gen_price.apply_baleno_codes(inputs["xlsx"], project, colors.values(), sizes) if baleno.enabled(project) else None
    fill_path = directory / f"{stem}-sku_fill.json"
    result = subprocess.run([sys.executable, str(config.SCRIPTS_DIR / "build_sku_fill.py"),
                             "--xlsx", str(inputs["xlsx"]), "--out", str(fill_path)],
                            capture_output=True, encoding="utf-8", errors="replace", timeout=60)
    if result.returncode:
        raise ValueError("价格表校验失败：" + (result.stdout + result.stderr)[-800:])
    sku_rows = json.loads(fill_path.read_text(encoding="utf-8"))
    expected = {(color, size) for color in colors for size in sizes}
    if len(sku_rows) != len(expected) or {(row["color"], row["size"]) for row in sku_rows} != expected:
        raise ValueError("价格表的颜色或尺码与本需求不匹配，请重新生成价格表")
    for row in sku_rows:
        color, size = row["color"], row["size"]
        variant = "加绒" if colors[color].get("fleece") else "常规"
        expected_price = rules.sale_price(project, colors[color].get("fleece"))
        if expected_price is not None and row["price"] != expected_price:
            raise ValueError(f"需求 #{project['id']} {variant}价应为 {expected_price} 元，"
                             f"价格表 {row['spec']} 为 {row['price']} 元，请核对后重新生成价格表")
        code = supplier_codes[(color, size)] if supplier_codes is not None else rules.project_item_code(
            project, colors[color].get("fleece"), color, size)
        if row["code"] != code:
            raise ValueError(f"SKU {row['spec']} 的商家编码不属于当前款")

    size_path = directory / f"{stem}-size_ranges.json"
    size_path.write_text(json.dumps(chart, ensure_ascii=False, indent=2), encoding="utf-8")
    inputs.update(fill=fill_path, size_data=size_path)
    manifest.update(sizes=sizes, notes={size: row["note"] for size, row in chart.items() if row["note"]},
                    code_type="班尼路" if supplier_codes is not None else "通用编码",
                    baleno_style_code=project.get("baleno_style_code", "") if supplier_codes is not None else "",
                    log=str(directory / "run.log"), out_dir=str(directory),
                    binding={"project_id": project["id"], "stem": stem, "item_no": manifest["item_no"],
                             "inputs": {kind: {"file": file.name, "sha256": hashlib.sha256(file.read_bytes()).hexdigest()}
                                        for kind, file in inputs.items()}})
    manifest_path = directory / f"{stem}-manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest_path, fill_path, size_path
