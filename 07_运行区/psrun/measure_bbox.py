# -*- coding: utf-8 -*-
"""v6：逐行找「最长连续主体段」→ 取分位得到裤腿左右缘（阴影被墙隔开时天然排除）

对 y 55%–90% 每一行：
  该行墙色 = 左右各 4% 列中位色
  非背景 = |ΔL| > 25 或 色度差 > 0.025
  取该行最长的连续非背景段（宽 ≥ 4% 画布宽）
再对所有行的段左/右端点取 10% / 90% 分位 → 裤腿左右缘
"""
import os
import numpy as np
from PIL import Image, ImageDraw, ImageOps

CASES = [
    ("9909", "主图1", "主图素材/主图1.jpg", 1200, 1200),
    ("9909", "视频图2", "视频图素材/视频图2.jpg", 750, 1000),
    ("9909", "视频图3", "视频图素材/视频图3.jpg", 750, 1000),
    ("9911", "主图1", "主图素材/主图1.jpg", 1200, 1200),
    ("9911", "视频图2", "视频图素材/视频图2.jpg", 750, 1000),
    ("9911", "视频图3", "视频图素材/视频图3.jpg", 750, 1000),
    ("9914", "主图1", "主图素材/主图1.jpg", 1200, 1200),
    ("9914", "视频图2", "视频图素材/视频图2.jpg", 750, 1000),
    ("9914", "视频图3", "视频图素材/视频图3.jpg", 750, 1000),
]
ROOT = "D:/psrun/07_运行区/zhutu/套图"
OUT = "D:/psrun/07_运行区/psrun/_tmp/bbox_check"
os.makedirs(OUT, exist_ok=True)


def lum(x):
    return x[..., 0] * 0.299 + x[..., 1] * 0.587 + x[..., 2] * 0.114


def chroma(x):
    return x / (x.sum(-1, keepdims=True) + 1e-6)


def runs(flags):
    """返回所有 True 连续段 [(len, start, end)]"""
    out, s = [], None
    for i, v in enumerate(flags):
        if v and s is None:
            s = i
        elif not v and s is not None:
            out.append((i - s, s, i - 1))
            s = None
    if s is not None:
        out.append((len(flags) - s, s, len(flags) - 1))
    return out


def analyze(im, long_side=900):
    SW, SH = im.size
    k = long_side / float(max(SW, SH))
    w, h = max(1, int(SW * k)), max(1, int(SH * k))
    a = np.asarray(im.resize((w, h), Image.LANCZOS)).astype(np.float32)
    n = max(2, int(w * 0.04))
    L = lum(a)
    dc = np.abs(chroma(a) - chroma(((np.median(a[:, :n], axis=1) +
                                     np.median(a[:, -n:], axis=1)) / 2.0))[:, None, :]).max(2)
    Lw = lum((np.median(a[:, :n], axis=1) + np.median(a[:, -n:], axis=1)) / 2.0)[:, None]
    nb = (np.abs(L - Lw) > 25) | (dc > 0.025)
    min_w = int(w * 0.04)
    lefts, rights, cols = [], [], []
    for y in range(int(h * 0.55), int(h * 0.90)):
        rr = sorted(runs(nb[y]), reverse=True)
        if not rr or rr[0][0] < min_w:
            continue
        # 取最长的两段（裤子可能是两条腿分开），合并其范围
        pick = [r for r in rr[:2] if r[0] >= min_w]
        l = min(p[1] for p in pick)
        r = max(p[2] for p in pick)
        # 两段之间若间隔很大（>35% 宽），只取最长那段（避免把墙上人影也算进来）
        if len(pick) == 2:
            gap = max(pick[0][1], pick[1][1]) - min(pick[0][2], pick[1][2])
            if gap > w * 0.35:
                l, r = pick[0][1], pick[0][2]
        lefts.append(l)
        rights.append(r)
        cols.append(tuple(int(v) for v in np.median(
            a[y, l:r + 1][(np.abs(L[y, l:r + 1] - Lw[y, 0]) > 25) |
                          (dc[y, l:r + 1] > 0.025)].reshape(-1, 3), axis=0)))
    if not lefts:
        return None
    lx = int(np.percentile(lefts, 10))
    rx = int(np.percentile(rights, 90))
    pcol = tuple(int(v) for v in np.median(np.array(cols), axis=0))
    return dict(w=w, h=h, left=lx, right=rx, pcol=pcol,
                nrow=len(lefts))


for style, tag, rel, W, H in CASES:
    p = os.path.join(ROOT, style, rel)
    im = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
    r = analyze(im)
    if not r:
        print("%s %-6s 量不出" % (style, tag))
        continue
    SW, SH = im.size
    s = max(W / float(SW), H / float(SH))
    ws, hs = SW * s, SH * s
    bx, by = (W - ws) / 2.0, (H - hs) / 2.0
    fx = lambda c: c / float(r["w"]) * ws + bx
    kx0, kx1 = fx(r["left"]), fx(r["right"])
    print("%s %-6s 裤色%s 行数%d | 裤腿 x %.0f–%.0f 宽%.0f"
          % (style, tag, r["pcol"], r["nrow"], kx0, kx1, kx1 - kx0))
    big = im.resize((int(ws + 0.5), int(hs + 0.5)), Image.LANCZOS)
    canvas = Image.new("RGB", (W, H), (255, 255, 255))
    canvas.paste(big, (int(bx), int(by)))
    d = ImageDraw.Draw(canvas)
    wd = max(2, W // 320)
    for x in (kx0, kx1):
        d.line([(x, 0), (x, H)], fill=(0, 190, 0), width=wd)
    canvas.resize((int(W * 0.45), int(H * 0.45)), Image.LANCZOS).save(
        os.path.join(OUT, "%s_%s.jpg" % (style, tag)), quality=92)
