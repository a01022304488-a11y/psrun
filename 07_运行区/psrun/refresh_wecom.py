# -*- coding: utf-8 -*-
"""刷新企微《制图上架登记表》快照。

用法（在 07_运行区 目录下）：
    .venv\\Scripts\\python.exe psrun\\refresh_wecom.py

做的事：
  1. wecom-cli 拉表 → 落 `psrun/wecom_table.csv`（快照，Python 侧只读它）
  2. 解析 → 落 `psrun/wecom_rows.jsonl`（缓存，供 by_need 快速取）
  3. 打印读到的需求行数与前几条摘要

如果 wecom-cli 起不来（未安装 / 未授权 / 被宿主安全策略拦），
脚本会保留旧快照并给出明确提示，不会把数据清空。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def main():
    try:
        import wecom_sheet
    except Exception as exc:  # noqa: BLE001
        print("[x] 导入 wecom_sheet 失败：%s" % exc)
        return 2

    try:
        n = wecom_sheet.refresh_snapshot()
        print("[ok] 表快照已刷新：%d 行 → %s" % (n, wecom_sheet.SNAPSHOT))
    except Exception as exc:  # noqa: BLE001
        print("[x] 拉表失败：%s" % str(exc)[:300])
        if os.path.exists(wecom_sheet.SNAPSHOT):
            print("    沿用旧快照：%s" % wecom_sheet.SNAPSHOT)
        else:
            print("    且没有旧快照，本轮无数据可用")
        return 1

    rows = wecom_sheet.read_rows()
    print("[ok] 有效需求 %d 条（款号为空的占位行已跳过）" % len(rows))
    for r in rows[:10]:
        print("    需求%-4s %-6s %-8s 模板%-4s 编码%-24s 颜色%s" % (
            r.get("需求编号"), r.get("档口名") or "-", r.get("款号") or "-",
            r.get("主图1模板") or "-", r.get("通用编码") or "-",
            (r.get("颜色") or "-")[:24]))
    if len(rows) > 10:
        print("    …")
    return 0


if __name__ == "__main__":
    sys.exit(main())
