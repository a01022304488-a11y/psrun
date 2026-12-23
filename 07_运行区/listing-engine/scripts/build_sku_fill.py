# -*- coding: utf-8 -*-
"""价格库存表(xlsx) -> SKU 填充清单(json)
支持两种表头：
  A) 旧 4 列：颜色-尺码 | 价格 | 库存 | 商家编码
  B) 页面同款 6 列：颜色分类 | 尺码大小 | 价格 | 现货库存 | SKUID | 商家编码
     （颜色列合并单元格→向下填充；尺码带备注「M（建议90-110斤）」→取前缀）
用法: python build_sku_fill.py --xlsx <表.xlsx> --out <sku_fill.json>
输出: [{"spec":"宝蓝色加绒-M","color":"宝蓝色加绒","size":"M","price":149,"stock":10000,"code":"SPZZ-413-绒-宝蓝色加绒-M"}]
自检: 行数=色×码; 库存唯一; 价格≤2档; 编码无重复无空; 尺码只允许 M/L/XL/2XL/3XL/4XL
"""
import argparse, json, re, sys
import openpyxl

SIZES = ["XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL", "5XL", "6XL", "7XL", "8XL", "均码"]
def size_ok(x):
    """Support the workbench's letter and numeric size codes."""
    return x in SIZES or bool(re.fullmatch(r"\d{2,3}", str(x)))

def norm_size(s):
    s = str(s or "").strip()
    s = re.split(r"[（(]", s)[0].strip()
    return s

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--xlsx", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args()
    wb = openpyxl.load_workbook(a.xlsx, data_only=True); ws = wb.worksheets[0]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]

    hi = None
    for i, r in enumerate(rows[:10]):
        cells = [str(c or "") for c in r]
        if any("颜色" in c for c in cells) and any(("尺码" in c) or ("规格" in c) for c in cells):
            hi = i; break
    if hi is None: print("FAIL 找不到表头(颜色/尺码)"); sys.exit(1)
    hdr = [str(c or "").strip() for c in rows[hi]]
    def col(keys):
        for k in keys:
            for i, h in enumerate(hdr):
                if k in h: return i
        return None
    c_spec = col(["颜色-尺码"])
    c_color = col(["颜色分类"]); c_size = col(["尺码大小"])
    c_price = col(["价格"]); c_stock = col(["现货库存", "库存"]); c_code = col(["商家编码", "商品编码"])
    if None in (c_price, c_stock, c_code) or (c_spec is None and (c_color is None or c_size is None)):
        print("FAIL 表头缺列", hdr); sys.exit(1)

    out = []; last_color = ""
    for r in rows[hi+1:]:
        # 颜色向下填充（合并单元格只有首行有值）
        if c_spec is not None:
            spec = str(r[c_spec] or "").strip()
        else:
            if r[c_color] not in (None, ""): last_color = str(r[c_color]).strip()
            color = last_color; size = norm_size(r[c_size])
            spec = f"{color}-{size}" if (color and size) else ""
        if not spec or spec.startswith(("合计", "说明")): break
        color, size = spec.rsplit("-", 1); size = norm_size(size); spec = f"{color}-{size}"
        try:
            price = int(float(r[c_price])); stock = int(float(r[c_stock])); code = str(r[c_code] or "").strip()
        except Exception:
            print("FAIL 数值解析", spec, r); sys.exit(1)
        out.append({"spec": spec, "color": color, "size": size, "price": price, "stock": stock, "code": code})

    errs = []
    specs = [x["spec"] for x in out]; codes = [x["code"] for x in out]
    if any(not x["code"] for x in out): errs.append("有空编码")
    if len(set(codes)) != len(codes): errs.append("编码重复")
    if len(set(specs)) != len(specs): errs.append("规格重复")
    stocks = set(x["stock"] for x in out); prices = set(x["price"] for x in out)
    if len(stocks) != 1: errs.append(f"库存不唯一 {stocks}")
    if len(prices) > 2: errs.append(f"价格超过两档 {prices}")
    colors = set(x["color"] for x in out); sizes = set(x["size"] for x in out)
    bad_size = {x for x in sizes if not size_ok(x)}
    if bad_size: errs.append(f"尺码异常 {bad_size}")
    if len(out) != len(colors) * len(sizes): errs.append("行数 != 颜色×码数")
    if errs: print("FAIL", "; ".join(errs)); sys.exit(1)
    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"OK {len(out)} 行 | 颜色 {len(colors)} × 码 {len(sizes)} | 价格 {sorted(prices)} | 库存 {list(stocks)[0]} -> {a.out}")

if __name__ == "__main__":
    main()
