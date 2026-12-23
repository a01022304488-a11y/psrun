# -*- coding: utf-8 -*-
"""rembg 抠图对比：与现有 PIL「四边连通白」算法比质量。

用法：
  D:/psrun/07_运行区/rembg_env/Scripts/python.exe cmp_cutout.py <src.jpg> <out_dir> [model]
  例：cmp_cutout.py "…/2727/主图素材/白底.jpg" D:/psrun/07_运行区/cutcmp u2net

产物：
  <out_dir>/pil_800.png        现有算法（pil_ops.transparent）
  <out_dir>/rembg_800.png      rembg 抠图（原分辨率抠 → 再缩到 800）
  <out_dir>/cmp_800.png        左右并排 + 灰底（看边缘光晕/残留）
  <out_dir>/edge_*.png         边缘 300×300 放大对比
控制台打印指标：alpha 覆盖率、边缘半透像素比、边缘近白残留率。
"""
import os
import sys
import time

import numpy as np
from PIL import Image

sys.path.insert(0, "D:/psrun/07_运行区/psrun")

W = H = 800


def fit_rgba(rgba, w=W, h=H):
    k = min(w / rgba.width, h / rgba.height)
    nw, nh = int(round(rgba.width * k)), int(round(rgba.height * k))
    im = rgba.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    canvas.paste(im, ((w - nw) // 2, (h - nh) // 2), im)
    return canvas


def edge_stats(rgba):
    """边缘质量指标：半透像素比（抗锯齿是否平滑）、边缘近白残留率（白边/光晕）。"""
    a = np.asarray(rgba).astype(np.int16)
    al = a[..., 3]
    semi = float(((al > 8) & (al < 247)).mean())
    # 边缘 = alpha 在 3×3 内既非全 0 也非全 255 的位置
    solid = al >= 250
    empty = al <= 5
    edge = (~solid) & (~empty)
    rgb = a[..., :3]
    near_white = (rgb.min(2) >= 235)
    resid = float((edge & near_white).mean()) if edge.any() else 0.0
    return {"alpha_cover": float((al > 8).mean()), "semi_ratio": semi,
            "edge_white_resid": resid, "edge_px": int(edge.sum())}


def main():
    src, out_dir = sys.argv[1], sys.argv[2]
    model = sys.argv[3] if len(sys.argv) > 3 else "u2net"
    os.makedirs(out_dir, exist_ok=True)

    # 1) 现有 PIL 算法
    import pil_ops
    t0 = time.time()
    pil_out = os.path.join(out_dir, "pil_800.png")
    pil_ops.transparent(src, pil_out, W, H)
    t_pil = time.time() - t0

    # 2) rembg（原分辨率抠，再整图缩到 800 —— 与 E109 的「原图入册」口径一致）
    from rembg import remove, new_session
    t0 = time.time()
    sess = new_session(model)
    im = Image.open(src).convert("RGB")
    cut = remove(im, session=sess)          # RGBA，原分辨率
    t_rembg = time.time() - t0
    rb = fit_rgba(cut)
    rb_path = os.path.join(out_dir, "rembg_800.png")
    rb.save(rb_path)

    # 3) 指标
    p, r = Image.open(pil_out).convert("RGBA"), Image.open(rb_path).convert("RGBA")
    sp, sr = edge_stats(p), edge_stats(r)
    print("模型 %s ｜ PIL %.1fs ｜ rembg %.1fs（原图 %dx%d）" % (model, t_pil, t_rembg, im.width, im.height))
    for k in ("alpha_cover", "semi_ratio", "edge_white_resid"):
        print("  %-16s PIL %8.4f   rembg %8.4f" % (k, sp[k], sr[k]))

    # 4) 并排图（灰底显白边）
    def on_gray(x):
        bg = Image.new("RGB", x.size, (128, 128, 128))
        bg.paste(x, (0, 0), x)
        return bg
    cmp_im = Image.new("RGB", (W * 2 + 12, H), (40, 40, 40))
    cmp_im.paste(on_gray(p), (0, 0))
    cmp_im.paste(on_gray(r), (W + 12, 0))
    cmp_im.save(os.path.join(out_dir, "cmp_800.png"))

    # 5) 边缘放大（取 alpha 边缘的 bbox 中心 300×300 两倍放大）
    al = np.asarray(r).astype(np.int16)[..., 3]
    ys, xs = np.nonzero((al > 8) & (al < 250))
    if len(xs):
        cx, cy = int(np.median(xs)), int(np.median(ys))
        box = (max(0, cx - 90), max(0, cy - 90), min(W, cx + 90), min(H, cy + 90))
        for tag, img in (("pil", p), ("rembg", r)):
            crop = on_gray(img).crop(box).resize(((box[2] - box[0]) * 2, (box[3] - box[1]) * 2),
                                                 Image.NEAREST)
            crop.save(os.path.join(out_dir, "edge_%s.png" % tag))
    print("产物：", out_dir)


if __name__ == "__main__":
    main()
