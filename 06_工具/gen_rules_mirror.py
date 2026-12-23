# -*- coding: utf-8 -*-
"""把 rules/上衣-规则.md 全文镜像到 rules/上架图-出图纪律与自检清单.md 的「上衣规则」一节。

为什么需要：
  网页「规则」页（/api/rules/doc）只读清单文件，上衣规则若只放在独立文件里，页面上看不到。
  手工复制会漂（改一处忘一处），所以固化成脚本：**源文件唯一，清单里是生成物**。

用法：
    python 06_工具/gen_rules_mirror.py            # 重新生成
    python 06_工具/gen_rules_mirror.py --check    # 只检查是否最新（不写），不一致退出码 1

约定：
  · 源文件：00_文档/rules/上衣-规则.md（唯一可改的地方）
  · 目标：  00_文档/rules/上架图-出图纪律与自检清单.md
  · 镜像段用 HTML 注释定界，重复运行只替换两标记之间的内容（幂等）
      <!-- MIRROR:TOP:START -->
      <!-- MIRROR:TOP:END -->
  · 标题整体降 1 级（源 # → 镜像 ## 由节标题承担，源 ## → ###），保证嵌套在一个二级节下
"""
import os
import re
import sys
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DOC = os.path.join(os.path.dirname(HERE), "00_文档", "rules")
SRC = os.path.join(DOC, "上衣-规则.md")
DST = os.path.join(DOC, "上架图-出图纪律与自检清单.md")

START = "<!-- MIRROR:TOP:START -->"
END = "<!-- MIRROR:TOP:END -->"
HEAD_MARK = re.compile(r"^##\s*上衣规则")


def shift(text, n=1):
    out, fence = [], False
    for ln in text.splitlines():
        if ln.strip().startswith("```"):
            fence = not fence
            out.append(ln)
            continue
        if not fence:
            m = re.match(r"^(#{1,6})(\s+)", ln)
            if m:
                lvl = min(6, len(m.group(1)) + n)
                ln = "#" * lvl + ln[len(m.group(1)):]
        out.append(ln)
    return "\n".join(out)


def source_body():
    lines = open(SRC, encoding="utf-8").read().splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    while lines and not lines[0].strip():
        lines = lines[1:]
    body = "\n".join(lines).rstrip()
    head = re.search(r"^#\s*(.+)$", open(SRC, encoding="utf-8").readline().strip() or "")
    title = (head.group(1) if head else "上衣规则").strip()
    codes = sorted(set(re.findall(r"(?m)^#+\s*([TW]\d+)", body)),
                   key=lambda c: (c[0], int(c[1:])))
    return title, body, codes


def build_block():
    title, body, codes = source_body()
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    nT = sum(1 for c in codes if c.startswith("T"))
    nW = sum(1 for c in codes if c.startswith("W"))
    head = [
        START,
        "## %s —— 镜像自 `rules/上衣-规则.md`" % title,
        "",
        "> **本节由脚本生成，勿手改。** 源文件 `rules/上衣-规则.md`（唯一正文）；"
        "生成器 `06_工具/gen_rules_mirror.py`。",
        "> 改上衣规则 → 改源文件 → `python 06_工具/gen_rules_mirror.py`。"
        " 生成时间 %s ｜ T %d 条 / W %d 条。" % (stamp, nT, nW),
        "",
        shift(body, 1),
        END,
    ]
    return "\n".join(head)


def rebuild(text, block):
    """替换两标记之间；无标记则按旧格式（## 上衣规则 … 到下一个 ## ）替换。"""
    if START in text and END in text:
        i = text.index(START)
        j = text.index(END) + len(END)
        return text[:i] + block + text[j:]

    lines = text.splitlines()
    a = next((k for k, l in enumerate(lines) if HEAD_MARK.match(l)), None)
    if a is None:
        raise SystemExit("! 清单里找不到「## 上衣规则」节，也没有镜像标记；请先手工建一个占位节")
    # 结束边界必须认「下一个 E/G/B 编号节」——不能只找下一个 `## `：
    # 旧镜像里的 T 条款本身就写成 `## T01`，只找 `## ` 会停在 `## 怎么用`，把整段旧正文留下（2026-12-04 踩过）
    b = next((k for k in range(a + 1, len(lines))
              if re.match(r"^##\s+(?:E|G|B)\d", lines[k])), None)
    if b is None:
        raise SystemExit("! 「## 上衣规则」后面找不到下一个 E/G/B 编号节，无法确定边界")
    new = lines[:a] + block.splitlines() + [""] + lines[b:]
    return "\n".join(new)


def _norm(text):
    """校验时抹掉时间戳（否则每次跑都「不是最新」）。条数仍参与比较。"""
    return re.sub(r"生成时间 \d{4}-\d{2}-\d{2} \d{2}:\d{2}", "生成时间 <ts>", text)


def main():
    check = "--check" in sys.argv
    src = open(DST, encoding="utf-8").read()
    block = build_block()
    out = rebuild(src, block)
    if check:
        if _norm(out) != _norm(src):
            print("! 清单里的上衣镜像不是最新，请运行：python 06_工具/gen_rules_mirror.py")
            sys.exit(1)
        print("OK 镜像已是最新")
        return
    if out == src:
        print("· 无变化")
        return
    open(DST, "w", encoding="utf-8").write(out)
    print("已写入镜像：%d 行 → %s" % (len(block.splitlines()), DST))
    print("清单总行数：%d" % len(out.splitlines()))


if __name__ == "__main__":
    main()
