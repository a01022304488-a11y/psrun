# -*- coding: utf-8 -*-
"""mk_rows.py —— 把 plans/*.json 反推成飞书行格式，生成离线需求数据 feishu_rows.jsonl

用途：内网/离线时 suite.py 读不到飞书，用本文件产出的 jsonl 顶上。
  生成： python mk_rows.py
  运行： set PSRUN_OFFLINE=1   （或 set PSRUN_ROWS=<jsonl 路径>）
字段名与飞书多维表列名一致（suite.build_plan 直接按列名取值）。
"""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PLANS = os.path.join(HERE, "psrun", "plans")
CHART = os.path.join(HERE, "zhutu", "套图")
OUT = os.path.join(HERE, "psrun", "feishu_rows.jsonl")


def main():
    have = set(os.listdir(CHART)) if os.path.isdir(CHART) else set()
    rows, skipped = [], 0
    for f in sorted(glob.glob(os.path.join(PLANS, "*.json"))):
        if os.path.basename(f).startswith("_"):
            continue
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            skipped += 1
            continue
        need, style = str(d.get("need") or "").strip(), str(d.get("style") or "").strip()
        if not need or not style:
            skipped += 1
            continue
        src = os.path.join(CHART, style).replace("\\", "/")
        if style not in have:                       # 素材不在本机就沿用计划里的旧路径
            src = str(d.get("src") or "")
        t = d.get("texts") or {}
        rows.append({
            "需求编号": need,
            "款号": style,
            "颜色": "\n".join(d.get("colors") or []),
            "主图1模板": d.get("master") or "",
            "视频图2模板": d.get("v2tpl") or "",
            "视频图3模板": d.get("v3tpl") or "",
            "主图火焰组件": "" if d.get("flame") in (None, "") else str(d.get("flame")),
            "sku火焰组件": "1" if d.get("fleece") else "否",
            "输出尺寸": d.get("size") or "1200×1200",
            "素材路径": src,
            "成品位置": str(d.get("out") or "").replace("\\", "/"),
            "主图文案": t.get("标题01") or "",
            "副文案": t.get("副文案") or "",
            "视频图2文案": t.get("视频图2文案") or "",
            "吊牌面料成分": d.get("fabric") or "",
            "整体面料成分": d.get("fabric_sheet") or "",
            "品名": d.get("pname") or "",
            "record_id": d.get("record_id") or "",
        })
    with open(OUT, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("导出 %d 条 → %s（跳过 %d）" % (len(rows), OUT, skipped))
    ready = [r["需求编号"] for r in rows if r["款号"] in have]
    print("素材齐备可跑: %d 条 → %s" % (len(ready), " ".join(ready)))


if __name__ == "__main__":
    sys.exit(main())
