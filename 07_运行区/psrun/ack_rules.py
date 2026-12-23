# -*- coding: utf-8 -*-
"""读规则确认（开工前置）

用法（读完 rules/ 后立刻执行）：
    python ack_rules.py "§0 + E3 + E15.2 + E22 + E25 + E27 + E29 + E31 + E32"

会写入 D:/psrun/07_运行区/psrun/_rules_ack.json（时间戳 + 条目清单 + 当天款号）。
suite.py --run 会校验该文件：不存在或超过 2 小时 → 直接拒绝执行。
"""
import json
import os
import sys
import time

ACK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_rules_ack.json")
MAX_AGE_H = 2.0


def write_ack(items, need=None):
    rec = {"ts": time.time(),
           "time": time.strftime("%Y-%m-%d %H:%M:%S"),
           "need": need,
           "items": items}
    json.dump(rec, open(ACK, "w", encoding="utf-8", errors="replace"), ensure_ascii=False, indent=1)
    return rec


def check_ack(need=None):
    """返回 (ok, msg)"""
    if not os.path.exists(ACK):
        return False, ("没有读规则记录（%s 不存在）。先 Read §0 与本次产出的相关 E 条目，"
                       "再跑 ack_rules.py 登记。" % ACK)
    try:
        rec = json.load(open(ACK, encoding="utf-8", errors="replace"))
    except Exception as exc:  # noqa: BLE001
        return False, "读规则记录损坏：%s" % exc
    age = (time.time() - float(rec.get("ts") or 0)) / 3600.0
    if age > MAX_AGE_H:
        return False, ("读规则记录已过期（%.1f 小时前，上限 %.0f 小时）。请重新读一遍 §0 + 相关 E 条目再登记。"
                       % (age, MAX_AGE_H))
    if need and str(rec.get("need") or "") not in ("", str(need)):
        return False, ("读规则记录是给需求 %s 登记的，本次是需求 %s。每个需求都要重新读、重新登记。"
                       % (rec.get("need"), need))
    return True, "已读 %s（%s）" % (rec.get("items"), rec.get("time"))


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("items", nargs="?", default="§0 + 相关 E 条目")
    ap.add_argument("--need", default=None, help="需求编号")
    a = ap.parse_args()
    r = write_ack(a.items, a.need)
    print("已登记读规则：%s（需求 %s）" % (r["items"], r["need"] or "-"))
