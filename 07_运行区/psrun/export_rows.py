# -*- coding: utf-8 -*-
"""导出飞书需求表 → feishu_rows.jsonl（供内网离线模式使用）

在外网机器上跑一次：
    python export_rows.py                 # 写到 D:/psrun/07_运行区/psrun/feishu_rows.jsonl
    python export_rows.py --out D:/rows.jsonl

拷到内网机器后，用：
    set PSRUN_OFFLINE=1
    python suite.py 89 --plan
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from suite import NODE, LARK_RUN, BASE_TOKEN, TABLE_ID  # noqa: E402

CWD = "D:/psrun"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="D:/psrun/07_运行区/psrun/feishu_rows.jsonl")
    a = ap.parse_args()

    r = subprocess.run(
        [NODE, LARK_RUN, "base", "+record-list", "--base-token", BASE_TOKEN,
         "--table-id", TABLE_ID, "--limit", "2000"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=CWD, timeout=180)
    if r.returncode != 0:
        print("✗ 读飞书失败：%s" % (r.stderr or r.stdout)[:400])
        return 1
    info = json.loads(r.stdout)
    src = info.get("record_file")
    if not src or not os.path.exists(src):
        print("✗ 没拿到 record_file")
        return 1
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    shutil.copy2(src, a.out)
    n = sum(1 for line in open(a.out, encoding="utf-8", errors="replace") if line.strip())
    print("✓ 已导出 %d 条需求 → %s" % (n, a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
