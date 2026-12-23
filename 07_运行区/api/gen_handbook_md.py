# -*- coding: utf-8 -*-
"""把 api/handbook.json 渲染成可读的 Markdown（后台页面与文档同源）。

用法：python gen_handbook_md.py
输出：D:/psrun/00_文档/复盘/<updated>_缺陷台账与出图逻辑.md
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "handbook.json")
OUT_DIR = r"D:/psrun/00_文档/复盘"


def main():
    with open(SRC, encoding="utf-8") as fh:
        d = json.load(fh)
    L = []
    L.append("# 缺陷台账与出图逻辑")
    L.append("")
    L.append("> 更新于 %s。本文由 `D:/psrun/07_运行区/api/handbook.json` 生成，" % d["updated"])
    L.append("> 后台「台账与逻辑」页面读同一份数据；改内容请改 JSON 再重新生成本文。")
    L.append("")
    L.append(d["intro"])
    L.append("")

    L.append("## 一、缺陷台账（%d 条）" % len(d["changelog"]))
    L.append("")
    L.append("| 编号 | 日期 | 等级 | 标题 |")
    L.append("|---|---|---|---|")
    for b in d["changelog"]:
        L.append("| %s | %s | %s | %s |" % (b["id"], b["date"], b["severity"], b["title"]))
    L.append("")
    for b in d["changelog"]:
        L.append("### %s　%s" % (b["id"], b["title"]))
        L.append("")
        L.append("- **日期**：%s　**等级**：%s" % (b["date"], b["severity"]))
        L.append("- **现象**：%s" % b["symptom"])
        L.append("- **根因**：%s" % b["root_cause"])
        L.append("- **修法**：%s" % b["fix"])
        L.append("- **验证**：%s" % b["verify"])
        L.append("- **影响面**：%s" % b["scope"])
        L.append("- **涉及文件**：" + "、".join("`%s`" % f for f in b["files"]))
        L.append("")

    L.append("## 二、出图逻辑（%d 步）" % len(d["pipeline"]))
    L.append("")
    for s in d["pipeline"]:
        L.append("%d. **%s**（`%s`）" % (s["step"], s["name"], s["code"]))
        L.append("   %s" % s["desc"])
    L.append("")

    L.append("## 三、硬约定（%d 条）" % len(d["conventions"]))
    L.append("")
    for i, c in enumerate(d["conventions"], 1):
        L.append("%d. %s" % (i, c))
    L.append("")
    L.append("---")
    L.append("")
    L.append("本文只记录已修复的缺陷与现行逻辑，不构成新规则；行为变更仍需人工确认。")

    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, "%s_缺陷台账与出图逻辑.md" % d["updated"])
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("已生成：%s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
