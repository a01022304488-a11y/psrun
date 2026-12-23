# -*- coding: utf-8 -*-
"""把上衣规则依赖的 E 条款抽成独立文件，并在「上衣-规则.md」§四生成导航表。

为什么需要：
  上衣 T01–T31 / W00–W08 里到处写「照 E### 执行」，但 E 清单有 800+ KB、207 个条目，
  上衣这边既不能通读，也不能只读 T 条款（会漏掉被引用的判据）。
  所以：**原文照录**成 `rules/上衣-依赖E条款.md` 供查，同时在上衣总册 §四 留一张
  「E 编号 → 标题 → 上衣哪条在用」的导航表。

用法：
    python 06_工具/gen_top_e_rules.py            # 重新生成（幂等）
    python 06_工具/gen_top_e_rules.py --check    # 只检查是否最新，不一致退出码 1

约定：
  · E 原文来源：本项目 `00_文档/rules/上架图-出图纪律与自检清单.md`（唯一权威）
  · 引用来源：`上衣-规则.md` §一/§二/§三 里出现的 E 编号
  · 生成的 §四 用 HTML 注释定界，重复运行只替换两标记之间的内容
  · **不要手改** `上衣-依赖E条款.md`，改 E 清单后重跑本脚本
"""
import argparse
import datetime
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DOC = os.path.join(os.path.dirname(HERE), "00_文档", "rules")
E_LIST = os.path.join(DOC, "上架图-出图纪律与自检清单.md")
TOP_RULE = os.path.join(DOC, "上衣-规则.md")
OUT = os.path.join(DOC, "上衣-依赖E条款.md")

START = "<!-- TOP-E-DEPS:START -->"
END = "<!-- TOP-E-DEPS:END -->"

# 上衣旧编号（E130–E144）不是裤子的 E130–E144，不能从 E 清单里抽
SKIP = set(range(130, 145))


def read(p):
    return io.open(p, encoding="utf-8").read()


def e_sections(text):
    heads = [(m.start(), m.group(0)) for m in re.finditer(r"^## E(\d+)[^\n]*$", text, re.M)]
    sec = {}
    for i, (pos, h) in enumerate(heads):
        n = int(re.search(r"E(\d+)", h).group(1))
        end = heads[i + 1][0] if i + 1 < len(heads) else len(text)
        sec.setdefault(n, text[pos:end].strip())
    return sec


def refs_of(text):
    """上衣正文里出现的 E 编号 + 它出现在哪一条 T/W 里"""
    users = {}
    for line in text.split("\n"):
        nums = set(int(x) for x in re.findall(r"\bE(\d{1,3})(?:\.\d+)?\b", line))
        m = re.search(r"\b(T\d{2})(?:\.\d+)?\b", line) or re.search(r"\b(W0\d)\b", line)
        tag = m.group(0) if m else "正文"
        for n in nums:
            users.setdefault(n, set()).add(tag)
    return users


def build_e_file(sec, users, order):
    out = []
    out.append("# 上衣 · 依赖的 E 条款（原文照录）")
    out.append("")
    out.append("> **来源**：`rules/上架图-出图纪律与自检清单.md`（裤子 E 系列）。**本文件是生成物，不要手改**；")
    out.append("> 改 E 清单或改上衣条款后跑 `python 06_工具/gen_top_e_rules.py` 重新生成。")
    out.append("> **用途**：上衣 T01–T31 / W00–W08 里凡是写「照 E### 执行」的，这里给出该条**原文**，")
    out.append("> 上衣不用在 800 KB 的 E 清单里翻编号，也不会因为只读 T 条款而漏判据。")
    out.append("> **编号警告**：E130–E144 是上衣**历史旧编号**（≠ 裤子 E130–E144），对照见附录 B。")
    out.append("> 生成时间 %s ｜ 收录 %d 条" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                                                len([n for n in order if n in sec])))
    out.append("")
    out.append("| # | 条目 | 上衣调用位置 |")
    out.append("|---|---|---|")
    for n in order:
        if n not in sec:
            continue
        title = sec[n].split("\n")[0].lstrip("# ").strip()
        title = re.sub(r"^E%d\s*" % n, "", title) or "（无标题）"
        tag = "、".join(sorted(t for t in users.get(n, set()) if t)) or "正文"
        out.append("| E%d | %s | %s |" % (n, title[:48].replace("|", "\\|"), tag))
    out.append("")
    out.append("---")
    out.append("")
    for n in order:
        if n not in sec:
            continue
        body = sec[n].split("\n")
        head = body[0].lstrip("# ").strip()
        rest = "\n".join(body[1:]).strip("\n")
        out.append("## %s" % head)
        out.append("")
        out.append("> 上衣调用位置：%s" % ("、".join(sorted(t for t in users.get(n, set()) if t)) or "正文"))
        out.append("")
        out.append(rest)
        out.append("")
        out.append("---")
        out.append("")
    out.append("## 附录 A · 引用但已不存在 / 已改号的条目")
    out.append("")
    out.append("| 旧引用 | 现状 |")
    out.append("|---|---|")
    out.append("| **E19**（`上衣-索引` §3 写「EXIF 方向（E19）」） | 现行 E 清单里没有 E19；EXIF 方向条款是 **E37**，"
               "§0.2 第 9 条也指 E37，上衣按 E37 执行。 |")
    out.append("")
    out.append("## 附录 B · 上衣旧编号 E130–E144 ≠ 裤子 E130–E144")
    out.append("")
    top = read(TOP_RULE)
    m = re.search(r"## 旧编号对照[^\n]*\n(.*?)\n## ", top, re.S)
    out.append(m.group(1).strip() if m else "（见 `上衣-规则.md`「旧编号对照」）")
    out.append("")
    return "\n".join(out)


def build_table(sec, users, order):
    lines = [START, "", "### §四 依赖的 E 条款（上衣引用 → 去哪看原文）", ""]
    lines.append("> 上衣条款里凡写「照 E### 执行」的，原文都在 `rules/上架图-出图纪律与自检清单.md`；")
    lines.append("> 为了不用在两万行里翻编号，同一批原文也摘录在 **`rules/上衣-依赖E条款.md`**（生成物）。")
    lines.append("> 本表由 `python 06_工具/gen_top_e_rules.py` 生成，**不要手改**。")
    lines.append("")
    lines.append("| E | 标题 | 上衣哪条在用 |")
    lines.append("|---|---|---|")
    for n in order:
        if n not in sec:
            continue
        title = sec[n].split("\n")[0].lstrip("# ").strip()
        title = re.sub(r"^E%d\s*" % n, "", title) or "（无标题）"
        tag = "、".join(sorted(t for t in users.get(n, set()) if t)) or "正文"
        lines.append("| E%d | %s | %s |" % (n, title[:46].replace("|", "\\|"), tag))
    lines.append("")
    lines.append("共 %d 条。编号 E130–E144 是上衣历史旧编号，**不是**裤子同号条款。" %
                 len([n for n in order if n in sec]))
    lines.append("")
    lines.append(END)
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()

    sec = e_sections(read(E_LIST))
    top = read(TOP_RULE)
    # 扫引用前先去掉 §四 自己（表里全是 E###，否则会自我累积、每跑一次多几条）
    top_ref = re.sub(re.escape(START) + r".*?" + re.escape(END), "", top, flags=re.S)
    users = refs_of(top_ref)
    order = sorted(n for n in users if n not in SKIP)

    e_txt = build_e_file(sec, users, order)
    table = build_table(sec, users, order)

    if START in top and END in top:
        # 用函数替换：表里含 `\|` 之类的反斜杠，直接当 repl 会被当成组引用
        new_top = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _m: table, top, flags=re.S)
    else:
        new_top = top.rstrip("\n") + "\n\n---\n\n" + table + "\n"

    old_e = read(OUT) if os.path.exists(OUT) else ""
    # 生成时间每次不同 → 比较时把它抹掉，否则 --check 永远报不一致
    norm = lambda x: re.sub(r"生成时间 [^｜\n]*", "生成时间 -", x)
    changed = (norm(new_top) != norm(top)) or (norm(e_txt) != norm(old_e))
    if a.check:
        print("最新" if not changed else "不一致：请重跑 gen_top_e_rules.py")
        return 0 if not changed else 1
    io.open(OUT, "w", encoding="utf-8").write(e_txt)
    io.open(TOP_RULE, "w", encoding="utf-8").write(new_top)
    print("写入 %s（%d 条）" % (OUT, len([n for n in order if n in sec])))
    print("上衣-规则.md §四 导航表已更新（%d 行）" % len([n for n in order if n in sec]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
