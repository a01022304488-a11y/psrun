# -*- coding: utf-8 -*-
"""整体面料成分图（E84 / E86 / E87）：纯白底，宽固定 790，高度按行数固定步进。

样图：`G:/2.助理上架商品/2026秋冬/Q8/1108无影墙 10-22/详情790/0面料成分.png`（790×195，2 色）
2026-10-27 用户逐项指定：
  · 标题与正文**都是仿粗体**（不是粗体字重）→ 4× 超采样，再按 2px / 1px 描边 = 等效 0.5 / 0.25px 仿粗
  · 行高 / 间距 / 行距 / 字体字号**全部固定**（下表常量，不随内容自适应）
  · 每个含量成分之间、冒号之后各留 **1 个空格**（`60.8%棉⎵24.5%聚酯纤维 …`）

实测标定（E87）：标题 宋体34px 仿粗 → 墨迹 145×31、竖笔画 3px / 横笔画 2px；
                正文 宋体22px 仿粗 → 墨迹高 20、竖笔画 2px / 横笔画 1px。
"""
import os
import re

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- 固定版式（勿改）
WIDTH = 790            # 图宽固定
S = 4                  # 超采样倍数（做出亚像素级仿粗 + 平滑边缘）
TITLE_STROKE = 2       # 标题仿粗 = 2/4 px = 实际 0.5px（对照样图 竖笔画 2→3px）
BODY_STROKE = 1        # 正文仿粗 = 1/4 px = 实际 0.25px（对照样图 竖笔画 1→2px）

TITLE = "面料成分："
FONT_TITLE = r"C:/Windows/Fonts/simsun.ttc"   # 宋体，仿粗由描边实现
FONT_BODY = r"C:/Windows/Fonts/simsun.ttc"
TITLE_PX = 34          # 标题字号（px = pt@72ppi）
BODY_PX = 22           # 正文字号

TITLE_INK = (42, 31)   # 标题墨迹左上角
BODY_INK_X = 77        # 正文墨迹左缘（= 边距 42 + 缩进 35）
BODY_INK_Y = 83        # 正文首行墨迹顶（= 标题顶 31 + 标题行高 52）
LINE_PITCH = 50        # 正文行距（固定）
INDENT = BODY_INK_X - TITLE_INK[0]   # 缩进 35（固定）
BODY_MAX_W = 665       # 正文最大行宽（超出才折行）
INK_H = 20             # 正文单行墨迹高（固定值，不量）
BOTTOM_PAD = 42        # 底留白（固定）

# 锁定值（2026-10-27 用户确认「笔画贴合」，此后**只换文字内容**）—— 见 rules/0面料成分-固定模板规格.md
LOCKED = {
    "width": 790,              # 图宽
    "title_font": "宋体 simsun.ttc + 仿粗 2/4px",
    "title_px": 34,            # 标题字号
    "body_font": "宋体 simsun.ttc + 仿粗 1/4px",
    "body_px": 22,             # 正文字号
    "title_ink": (42, 31),     # 标题墨迹左上
    "title_lh": 52,            # 标题行高（→正文首行顶 83）
    "indent": 35,              # 正文缩进（墨迹左 77）
    "pitch": 50,               # 行距
    "max_w": 665,              # 正文最大行宽
    "ink_h": 20,               # 单行墨迹高
    "bottom_pad": 42,          # 底留白
    "height_formula": "83+50*(行数-1)+20+42  ← 图高不固定，随飞书颜色行数变",
}


def verify(path, rows=2):
    """按 LOCKED 逐项核对成品（尺寸 / 标题墨迹 / 正文行位置与行距 / 行宽）。返回 (ok, 行列表)。"""
    import numpy as np
    im = Image.open(path).convert("L")
    a = np.asarray(im).astype(int) < 160
    out = []
    ok = True

    def chk(name, got, want, tol=1):
        nonlocal ok
        good = abs(got - want) <= tol
        ok = ok and good
        out.append("  %s %-22s 实测 %-6s 锁定 %-6s %s"
                   % ("✅" if good else "❌", name, got, want, "" if good else "← 不符"))

    chk("图宽", im.size[0], LOCKED["width"], 0)
    want_h = BODY_INK_Y + LINE_PITCH * (rows - 1) + INK_H + BOTTOM_PAD
    chk("图高（%d 行）" % rows, im.size[1], want_h, 0)

    ys = np.where(a.sum(1) > 0)[0]
    if not len(ys):
        return False, ["  ❌ 整张空白"]
    groups, cur = [], [ys[0]]
    for y in ys[1:]:
        if y - cur[-1] <= 2:
            cur.append(y)
        else:
            groups.append((cur[0], cur[-1]))
            cur = [y]
    groups.append((cur[0], cur[-1]))

    g0 = groups[0]
    cols = np.where(a[g0[0]:g0[1] + 1].sum(0) > 0)[0]
    chk("标题 墨迹左", int(cols[0]), LOCKED["title_ink"][0])
    chk("标题 墨迹顶", int(g0[0]), LOCKED["title_ink"][1])
    chk("标题 墨迹高", int(g0[1] - g0[0] + 1), 32, 2)
    if len(groups) > 1:
        b0 = groups[1]
        bc = np.where(a[b0[0]:b0[1] + 1].sum(0) > 0)[0]
        chk("正文 首行墨迹左", int(bc[0]), BODY_INK_X)
        chk("正文 首行墨迹顶", int(b0[0]), BODY_INK_Y)
        chk("正文 行宽", int(bc[-1] - bc[0] + 1) <= LOCKED["max_w"] + 2, True, 0)
    for i, g in enumerate(groups[1:-1], start=1):
        chk("第%d→%d行 行距" % (i, i + 1), int(groups[i + 1][0] - g[0]), LOCKED["pitch"], 1)
    out.append("  —— %s" % ("全部符合锁定规格" if ok else "有项目不符，禁止交付"))
    return ok, out


def _font(path, px):
    if os.path.exists(path):
        try:
            return ImageFont.truetype(path, px * S)
        except Exception:  # noqa: BLE001
            pass
    for p in (FONT_BODY, r"C:/Windows/Fonts/NotoSerifSC-VF.ttf", r"C:/Windows/Fonts/msyh.ttc"):
        if os.path.exists(p):
            return ImageFont.truetype(p, px * S)
    return ImageFont.load_default()


# ---------------------------------------------------------------- 文本处理
def parse(text):
    """字段 → 每个颜色一条（自带的「面料成分：」标题行丢掉）"""
    rows = []
    for raw in re.split(r"[\r\n]+", str(text or "")):
        s = raw.strip()
        if not s:
            continue
        if re.fullmatch(r"面料\s*成分\s*[:：]?", s):
            continue
        # E140：字段首行的「面料成分：」常与内容写在同一行（需求119）
        #       → 标题由模板固定输出，前缀必须剥掉，否则图上出现两遍「面料成分：」
        s = re.sub(r"^面料\s*成分\s*[:：]\s*", "", s).strip()
        if not s:
            continue
        rows.append(s)
    return rows


def normalize_line(s):
    """成分之间、冒号之后各留 1 个空格（用户 2026-10-27 指定）：`60.8%棉⎵24.5%聚酯纤维`。

    - 只动空白，**不改数字、不改成分名、不改冒号全半角**；
    - `1.0%其他纤维` 这类尾巴原样保留。
    """
    s = re.sub(r"[ \t\u3000]+", " ", s.strip())
    m = re.match(r"^(.*?[：:])\s*(.*)$", s)
    head, rest = (m.group(1), m.group(2)) if m else ("", s)
    parts = re.findall(r"\d[\d.]*%[^0-9]*", rest)
    if len(parts) >= 2:
        rest = " ".join(p.strip() for p in parts)
        # 2026-11-05 需求121：成分段用「、」分隔时不能在顿号后再补空格（`莱赛尔、 34.3%`）
        rest = re.sub(r"、\s+", "、", rest)
    return (head + " " + rest).strip() if head else rest


def _wrap(draw, s, font, max_w):
    """按像素宽折行：**优先断在空格处**（E57：不许切断数字/成分名），单词本身超宽才逐字切。
    max_w 用 1× 尺寸，内部按 S 换算"""
    def w(t):
        return draw.textlength(t, font=font)

    out, cur = [], ""
    for tok in [t for t in re.split(r"(?<= )", s) if t]:      # 保留空格在词尾
        if w(cur + tok) <= max_w * S or not cur:
            if w(cur + tok) <= max_w * S:
                cur += tok
                continue
        if cur:
            out.append(cur.rstrip())
            cur = ""
        if w(tok) <= max_w * S:
            cur = tok
            continue
        for ch in tok:                                        # 单词超宽 → 逐字兜底
            if w(cur + ch) <= max_w * S or not cur:
                cur += ch
            else:
                out.append(cur)
                cur = ch
    if cur.strip():
        out.append(cur.rstrip())
    return out


def _ink_offset(s, font, stroke):
    """墨迹相对绘制点的偏移（在 S 倍画布上量，返回 S 倍坐标）"""
    import numpy as np
    w = int(font.size * len(s) * 2) + 80
    probe = Image.new("L", (w, font.size * 4 + 60), 255)
    ImageDraw.Draw(probe).text((font.size, font.size), s, font=font, fill=0,
                               stroke_width=stroke, stroke_fill=0)
    a = np.asarray(probe).astype(int) < 200
    ys = np.where(a.sum(1) > 0)[0]
    xs = np.where(a.sum(0) > 0)[0]
    if not len(ys) or not len(xs):
        return 0, 0
    return xs[0] - font.size, ys[0] - font.size


# ---------------------------------------------------------------- 出图
def render(text, out_path, width=WIDTH):
    rows = [normalize_line(r) for r in parse(text)]
    if not rows:
        return None
    fT, fB = _font(FONT_TITLE, TITLE_PX), _font(FONT_BODY, BODY_PX)

    tmp = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    blocks = [_wrap(tmp, r, fB, BODY_MAX_W) for r in rows]
    n_lines = sum(len(b) for b in blocks)
    h = BODY_INK_Y + LINE_PITCH * (n_lines - 1) + INK_H + BOTTOM_PAD

    im = Image.new("RGB", (width * S, h * S), (255, 255, 255))
    d = ImageDraw.Draw(im)

    tdx, tdy = _ink_offset(TITLE, fT, TITLE_STROKE)
    d.text((TITLE_INK[0] * S - tdx, TITLE_INK[1] * S - tdy), TITLE, font=fT,
           fill=(20, 20, 20), stroke_width=TITLE_STROKE, stroke_fill=(20, 20, 20))

    bdx, bdy = _ink_offset(rows[0], fB, BODY_STROKE)
    y = BODY_INK_Y * S - bdy
    for lines in blocks:
        for ln in lines:
            d.text((BODY_INK_X * S - bdx, y), ln, font=fB, fill=(26, 26, 26),
                   stroke_width=BODY_STROKE, stroke_fill=(26, 26, 26))
            y += LINE_PITCH * S

    im = im.resize((width, h), Image.LANCZOS)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    im.save(out_path, quality=95, subsampling=0)
    return im.size


if __name__ == "__main__":
    import sys
    demo = ("黑色: 60.8%棉24.5%聚酯纤维13.7%再生纤维素纤维 1.0%其他纤维\n"
            "怀旧蓝: 63%棉 20.7%聚酯纤维 15.7%再生纤维素纤维 0.6%其他纤维")
    if "--check" in sys.argv:
        # 自检：2 行 / 4 行各出一张，逐项核对锁定规格（字体/字号/行高/行距/边距是否被改坏）
        four = demo + "\n黑灰色: 47.4%棉46.6%聚酯纤维6%其他纤维\n复古蓝: 49%棉 29.2%聚酯纤维19.5%再生纤维素纤维2.3%其他纤维"
        allok = True
        for tag, txt, rows in (("2 行", demo, 2), ("4 行", four, 4)):
            tmp = r"D:/psrun/07_运行区/_fabric_check_%d.jpg" % rows
            size = render(txt, tmp)
            ok, lines = verify(tmp, rows=rows)
            allok = allok and ok
            print("【%s】%s" % (tag, size))
            print("\n".join("    " + x.strip() for x in lines))
        print("   锁定参数：" + "、".join("%s=%s" % (k, v) for k, v in LOCKED.items()))
        print("   —— 图高按行数自适应：2 行 195 / 4 行 295（公式固定，不锁死）")
        sys.exit(0 if allok else 1)
    t = sys.argv[1] if len(sys.argv) > 1 else demo
    o = sys.argv[2] if len(sys.argv) > 2 else r"D:/psrun/07_运行区/psrun/_tmp/0面料成分_样图.jpg"
    print(render(t, o))
    print(o)
