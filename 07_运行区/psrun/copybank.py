"""主图文案库桥接（项目级 skill: apparel-selling-copy）

职责：
  1. 读 `.workbuddy/skills/apparel-selling-copy/references/copy-library.json`（180 条原创候选）
  2. 按**已确认事实**（成分比例 / 针织梭织 / 加绒 / 裤装）筛条目，未确认的特征一律不认
  3. 按 **E108 禁用词** 过滤，按**槽位字数**取等长写法

优先级：`rules/` > 本模块 > 词库。词库只提供候选，不改变 E104 的字数与分隔符规则。
"""
import json
import os
import re

LIB = r"D:/psrun/.workbuddy/skills/apparel-selling-copy/references/copy-library.json"

_ENTRIES = None
_CTX = {"fabric": "", "pname": "", "fleece": False, "facts": set()}


def entries():
    global _ENTRIES
    if _ENTRIES is None:
        try:
            with open(LIB, encoding="utf-8", errors="replace") as fh:
                _ENTRIES = json.load(fh).get("entries") or []
        except Exception:  # noqa: BLE001
            _ENTRIES = []
    return _ENTRIES


def _pcts(fab):
    """面料串 → {成分: 占比}。E112：**两种写法都要认**（`72.4%棉` 与 `棉71.4%`），
    旧实现只认「百分比在前」→ `棉71.4%…` 被记成 71.4% 氨纶、总占比判脏 → 事实集全丢
    （100%棉/含棉 都认不出，禁用词也失效）。"""
    out = {}
    s = (fab or "").strip()
    # 2026-11-05（需求120）：飞书面料串可能带「成分:」/「常规成份:」/「加绒款成份：」前缀，
    # 前缀会让「成分在前」分支整体错位一格（65.9% 棉被吃成 23.4% 棉）→ 事实集丢「含棉」。
    # 「成分」与「成份」两种写法都认。
    s = "\n".join(re.sub(r"^\s*(?:(?:常规|加绒)\s*款?\s*)?(?:面料\s*)?成\s*[分份]\s*[:：]\s*",
                         "", ln).strip() for ln in re.split(r"[\r\n]+", s))
    s = re.sub(r"[\r\n]+", "", s).strip()
    if re.match(r"^[一-龥（）()]", s):
        pat = r"([一-龥（）()]+?)\s*([\d.]+)\s*%"
        for pm in re.finditer(pat, s):
            try:
                k = pm.group(1).strip()
                out[k] = out.get(k, 0.0) + float(pm.group(2))
            except ValueError:
                pass
    else:
        for pm in re.finditer(r"([\d.]+)\s*%\s*([一-龥（）()]+)", s):
            try:
                k = pm.group(2).strip()
                out[k] = out.get(k, 0.0) + float(pm.group(1))
            except ValueError:
                pass
    return out


def facts(fabric="", pname="", fleece=False):
    """已确认特征集合 —— 只放**能证明**的，猜不到的一律不放。"""
    f = set()
    p = _pcts(fabric)
    tot = sum(p.values())
    dirty = bool(p) and (tot > 105 or tot < 80)
    if p and not dirty:
        cotton = p.get("棉", 0.0)
        if cotton >= 99.5 and len(p) == 1:
            f.add("100%棉")
        if cotton > 0:
            f.add("含棉")
        if p.get("莱赛尔", 0.0) > 0:
            f.add("含莱赛尔")
        for nm, feat in (("涤纶", "含涤纶"), ("聚酯", "含涤纶"), ("锦纶", "含锦纶"),
                         ("羊毛", "含羊毛"), ("亚麻", "含麻"), ("麻", "含麻")):
            if p.get(nm, 0.0) > 0:
                f.add(feat)
        known = [k for k, v in p.items() if v > 0]
        if len(known) >= 2:
            f.add("混纺")
    if "针织" in (fabric or "") or "针织" in (pname or ""):
        f.add("针织")
    if "梭织" in (fabric or "") or "梭织" in (pname or ""):
        f.add("梭织")
    if "牛仔裤" in (pname or "") or "牛仔" in (fabric or ""):
        f.add("牛仔")
    if "裤" in (pname or ""):
        f.add("裤装")
    if fleece:
        f.update(("加绒", "保暖"))
    return f


def set_context(fabric="", pname="", fleece=False):
    _CTX.update({"fabric": fabric or "", "pname": pname or "", "fleece": bool(fleece),
                 "facts": facts(fabric, pname, fleece)})
    return _CTX["facts"]


def _ok(entry, ban=()):
    txt = entry.get("text") or ""
    if any(b in txt for b in (ban or ())):
        return False
    return set(entry.get("requires") or []) <= _CTX["facts"]


def pick(n, ban=(), limit=0):
    """同字数候选（已按事实与禁用词过滤），按库内顺序。"""
    out = []
    for e in entries():
        t = e.get("text") or ""
        if len(t) != int(n) or not _ok(e, ban):
            continue
        if t not in out:
            out.append(t)
        if limit and len(out) >= limit:
            break
    return out


# 材质词族：同族等长替换（纯棉 / 含棉 / 莱赛尔）
_MAT_FAMILY = (("纯棉", ("100%棉",)), ("含棉", ("含棉",)), ("莱赛尔", ("含莱赛尔",)))


def _family(word):
    w = str(word or "")
    if "棉" in w:
        return "纯棉" if ("纯" in w or "100%" in w) else "含棉"
    if "莱赛尔" in w or "天丝" in w:
        return "莱赛尔"
    return None


def fit_material(word, n, ban=()):
    """材质词按槽位字数取库内等长写法；没有等长的返回 None（调用方回落词池）。"""
    fam = _family(word)
    if not fam:
        return None
    req = {"纯棉": "100%棉", "含棉": "含棉", "莱赛尔": "含莱赛尔"}[fam]
    if req not in _CTX["facts"]:
        return None
    cands = [e["text"] for e in entries()
             if req in (e.get("requires") or []) and len(e.get("text") or "") == int(n)
             and not any(b in e["text"] for b in (ban or ()))]
    if not cands:
        return None
    # 100%棉优先精确写法（100%棉 > 纯棉面料）；含棉优先「含棉面料」
    cands.sort(key=lambda t: (0 if t.startswith(("100%", "纯棉", "含棉")) else 1, len(t)))
    return cands[0]


if __name__ == "__main__":
    for fab, pname, fl in (("100%棉", "休闲裤", False),
                           ("72%棉 28%聚酯纤维", "休闲裤", False),
                           ("100%莱赛尔", "休闲裤", False),
                           ("60%棉 40%聚酯纤维", "针织裤", False)):
        fs = set_context(fab, pname, fl)
        print("==", fab, pname, "| facts:", "/".join(sorted(fs)))
        print("   4字候选:", pick(4)[:8])
        print("   fit_material(纯棉|含棉, 4):", fit_material("纯棉" if "100%棉" in fs else "含棉", 4))
