# -*- coding: utf-8 -*-
"""pil_ops.py —— 纯缩放的图直出（不进 Photoshop）

  fit_white    等比缩放到画布内、居中贴白底          → JPG
  transparent  白底转透明（四角取中位色做阈值）      → PNG

用法
  python pil_ops.py fit_white <src> <out> <w> <h>
  python pil_ops.py transparent <src> <out> <w> <h> [tol]
"""
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from PIL import Image, ImageOps  # noqa: E402
import numpy as np  # noqa: E402


def _open(src):
    """按 EXIF 方向打开（2026-10-21 8606 事故：手机拍的「白底.JPG」带 orientation=8，
    不转正就出成横躺的裤子，用户问「为什么把我的白底图旋转了」）。"""
    im = Image.open(src)
    try:
        return ImageOps.exif_transpose(im)
    except Exception:  # noqa: BLE001
        return im


def _fit(im, w, h):
    s = min(w / im.width, h / im.height)
    nw, nh = max(1, int(round(im.width * s))), max(1, int(round(im.height * s)))
    return im.resize((nw, nh), Image.LANCZOS), nw, nh


def fit_white(src, out, w, h):
    im = _open(src).convert("RGB")
    im, nw, nh = _fit(im, w, h)
    bg = Image.new("RGB", (w, h), (255, 255, 255))
    bg.paste(im, ((w - nw) // 2, (h - nh) // 2))
    bg.save(out, quality=95, subsampling=0)
    print("OK %s  %dx%d (缩放 %.3f → %dx%d)" % (out, w, h, nw / _open(src).width, nw, nh))


def transparent(src, out, w, h, tol=22):
    """白底转透明。

    不能用「全图白色阈值」：扎染/水洗面料本身有大量浅色区域，会被当成白底一起删掉。
    改成从四边向内扫描的连通背景（逐行/逐列 cumprod，遇到非白即停），
    只删「从边缘走得到」的白，衣物内部的浅色保留。
    """
    im = _open(src).convert("RGB")
    a = np.asarray(im).astype(int)
    d = np.abs(a - 255).max(2)
    white = (d <= tol)

    left = np.cumprod(white, axis=1).astype(bool)
    right = np.cumprod(white[:, ::-1], axis=1)[:, ::-1].astype(bool)
    top = np.cumprod(white, axis=0).astype(bool)
    bottom = np.cumprod(white[::-1, :], axis=0)[::-1].astype(bool)
    bg = left | right | top | bottom

    alpha = np.where(bg, 0, 255).astype(np.uint8)
    rgba = Image.fromarray(np.dstack([a.astype(np.uint8), alpha]), "RGBA")
    rgba, nw, nh = _fit(rgba, w, h)
    canvas = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    canvas.paste(rgba, ((w - nw) // 2, (h - nh) // 2), rgba)
    canvas.save(out)
    keep = float((alpha > 0).mean())
    print("OK %s  %dx%d (保留 %.1f%% 不透明)" % (out, w, h, keep * 100))


def white_from_alpha(src, out, w, h):
    """透明 PNG → 纯白底 JPG（E231，2026-12-03 厅长）。

    场景：素材名叫「白底」但实际是实景图 → 先 rembg 抠成透明，再由这一步
    把透明图放在纯白画布上，覆盖成品 `800白底.jpg`。
    等比 contain 居中，四角保证纯白（E178 判据 ≥245）。
    """
    im = _open(src).convert("RGBA")
    im.thumbnail((w, h), Image.LANCZOS)
    canvas = Image.new("RGB", (w, h), (255, 255, 255))
    canvas.paste(im, ((w - im.width) // 2, (h - im.height) // 2), im)
    canvas.save(out, "JPEG", quality=95)
    print("OK %s  %dx%d（透明图 + 纯白底）" % (out, w, h))


if __name__ == "__main__":
    op, src, out, w, h = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
    if op == "fit_white":
        fit_white(src, out, w, h)
    elif op == "transparent":
        transparent(src, out, w, h, int(sys.argv[6]) if len(sys.argv) > 6 else 18)
    elif op == "white_from_alpha":
        white_from_alpha(src, out, w, h)
    else:
        raise SystemExit("未知操作: %s" % op)
