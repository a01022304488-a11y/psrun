# -*- coding: utf-8 -*-
"""副文案生成：按所选模板的卖点槽位数，产出等字数的卖点串。

规则（厅长 2026-12-01）：
  · 槽位数**由所选模板决定**，不是固定 8 字；
  · 内容从「标题文案 + 品名 + 面料成分」提炼；
  · 生成结果字数应等于槽位数，超出由出图端截断、不足隐藏。

槽位数怎么算（三级，见 `slots_of`）：
  1. 母版已拆字 → `Mxx-文案-NN` 的层数
  2. 未拆 → 层名含「卖点」的层里中文总字数
  3. 兜底 → `04_文案` 下字号 18–45 的中文层字数合计
  4. 都算不出 → 8（最常见）

对外只两个函数：
    slots_of(master)                      → int
    make_copy(title, product, fabric, n)  → str（精确 n 个汉字）
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC_DIR = os.path.join(HERE, "specs")

DEFAULT_SLOTS = 8

# ---- 卖点词库 ----
# 面料词：每个关键词只取一条，避免「针织针织」这种重复
# 面料词统一用「纯材质名」，不带特性字 —— 否则会和后面的特性词撞（"针织垂顺" + "垂顺显高"）
FABRIC_WORDS = [
    ("莱赛尔", "莱赛尔"), ("莫代尔", "莫代尔"), ("灯芯绒", "灯芯绒"),
    ("羊毛", "羊毛"), ("羊绒", "羊绒"), ("醋酸", "醋酸"), ("天丝", "天丝"),
    ("竹节", "竹节"), ("针织", "针织"), ("牛仔", "牛仔"),
    ("棉", "纯棉"), ("绒", "加绒"),
]

# 特性词按字数分组，组内按优先级。同一 2 字片段不重复出现
F4 = ["垂顺显高", "亲肤舒适", "挺括有型", "不易起皱", "宽松遮肉",
      "百搭通勤", "锁温保暖", "轻盈透气", "弹力不勒", "免烫抗皱"]
F3 = ["不变形", "不起球", "显腿长", "不挑人", "显气质", "很耐穿"]
F2 = ["显瘦", "垂感", "舒适", "保暖", "透气", "轻薄", "百搭", "亲肤"]

# 字数组合模式：按顺序填入，第 1 位优先材质词
PATTERNS = {
    2: [[2]],
    3: [[3], [2, 1]],
    4: [[2, 2], [4]],
    5: [[2, 3], [3, 2], [2, 2, 1]],
    6: [[2, 4], [4, 2], [3, 3], [2, 2, 2]],
    7: [[2, 2, 3], [3, 4], [4, 3]],
    8: [[2, 2, 4], [2, 3, 3], [4, 4]],
    9: [[4, 4, 1], [3, 3, 3], [4, 3, 2]],
    10: [[4, 4, 2], [3, 3, 4], [2, 4, 4]],
    12: [[4, 4, 4], [3, 3, 3, 3]],
}

STYLE_WORDS = ["美式", "复古", "老钱", "潮牌", "休闲", "商务", "通勤", "工装", "运动"]


def _cjk_len(s):
    return sum(1 for c in str(s or "") if "\u4e00" <= c <= "\u9fa5")


def slots_of(master):
    """某母版的卖点槽位数。算不出返回 DEFAULT_SLOTS。"""
    m = str(master or "").strip()
    if not m:
        return DEFAULT_SLOTS
    p = os.path.join(SPEC_DIR, m + ".json")
    if not os.path.exists(p):
        return DEFAULT_SLOTS
    try:
        d = json.load(open(p, encoding="utf-8", errors="replace"))
    except Exception:  # noqa: BLE001
        return DEFAULT_SLOTS
    texts = [t for t in (d.get("texts") or [])
             if "火焰" not in t["path"] and "说明" not in t["path"] and "规范" not in t["path"]]

    split = [t for t in texts
             if re.match(r"^%s-文案-\d+$" % re.escape(m), t["path"].split("/")[-1])]
    if split:
        return len(split)

    n = 0
    for t in texts:
        if "卖点" not in t["path"].split("/")[-1]:
            continue
        n += _cjk_len(re.sub(r"\s+", "", t.get("text") or ""))
    if n:
        return n

    n = 0
    for t in texts:
        if "/" not in t["path"]:
            continue
        try:
            sz = float(t.get("size") or 0)
        except (TypeError, ValueError):
            sz = 0.0
        if not (18 <= sz <= 45):
            continue
        leaf = t["path"].split("/")[-1]
        if re.search(r"英文|标签|色卡|尺码|价格", leaf):
            continue
        n += _cjk_len(re.sub(r"\s+", "", t.get("text") or ""))
    return n or DEFAULT_SLOTS


def _grams(w):
    """一个词的 2 字片段集合，用于去重（垂顺显高 → {垂顺,顺显,显高}）。"""
    w = str(w or "")
    return {w[i:i + 2] for i in range(len(w) - 1)}


def _pick_fabric(fabric, product):
    """挑一条面料词（纯材质名）。"""
    blob = "%s %s" % (fabric or "", product or "")
    for kw, w in FABRIC_WORDS:
        if kw in blob:
            return w
    return ""


def _pool_for(ln, blocked):
    """按所需字数取候选词，跳过与已选片段重复的。"""
    src = {4: F4, 3: F3, 2: F2}.get(ln, [])
    for w in src:
        if not (_grams(w) & blocked):
            return w
    return ""


def make_copy(title="", product="", fabric="", n=DEFAULT_SLOTS):
    """生成卖点串，字数尽量等于 n（模板槽位数）。

    顺序：面料词 → 标题里的风格词 → 通用特性词，按 PATTERNS 的字数组合填入，
    每填一条就把它占用的 2 字片段登记为「已用」，后续不再选重叠的词，
    避免出现「针织垂顺 垂顺显高」这种重复。
    """
    n = max(2, int(n or DEFAULT_SLOTS))
    fab = _pick_fabric(fabric, product)

    # 标题里的风格词（2 字），只取一个
    style = ""
    t = str(title or "")
    for w in STYLE_WORDS:
        if w in t:
            style = w
            break

    best, best_bounds = "", []
    for pat in PATTERNS.get(n, [[2, 2, 2, 2]]):
        chosen, blocked, ok = [], set(), True
        for i, ln in enumerate(pat):
            w = ""
            if i == 0 and _cjk_len(fab) == ln:
                w = fab
            if not w and style and len(pat) >= 2 and i == len(pat) - 1 and ln == 2:
                if not (_grams(style) & blocked):
                    w = style
            if not w:
                w = _pool_for(ln, blocked)
            if not w:
                ok = False
                break
            chosen.append(w)
            blocked |= _grams(w)
        if ok:
            text = "".join(chosen)
            if len(text) > len(best):
                best = text
                best_bounds = []
                acc = 0
                for w in chosen:
                    acc += len(w)
                    best_bounds.append(acc)
        if _cjk_len(best) == n:
            break

    text = best or fab
    if _cjk_len(text) > n:
        out, c = [], 0
        for ch in text:
            if "\u4e00" <= ch <= "\u9fa5":
                if c >= n:
                    break
                c += 1
            out.append(ch)
        text = "".join(out)

    # n>=8 时在**词边界**插一个空格，读起来分两段（M01 母版本身是「亲肤舒适 显高显瘦」）
    if n >= 8 and _cjk_len(text) == n and " " not in text and best_bounds:
        mid = n // 2
        cut = min(best_bounds, key=lambda b: abs(b - mid))
        if 2 <= cut <= len(text) - 2:
            text = text[:cut] + " " + text[cut:]
    return text


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("槽位抽样：", {m: slots_of(m) for m in
                    ["M01", "M02", "M05", "M08", "M71", "M73", "M82"]})
    for args in [("针织弯刀", "针织弯刀裤", "聚酯纤维98.2% 氨纶1.8%", 8),
                 ("纯棉直筒", "休闲裤", "棉100%", 5),
                 ("羊毛垂顺", "阔腿裤", "羊毛70% 聚酯纤维30%", 6),
                 ("醋酸", "西裤", "醋酸65% 涤纶35%", 4)]:
        out = make_copy(*args)
        print("%-12s n=%d -> %r（%d 字）" % (args[0], args[3], out, _cjk_len(out)))
