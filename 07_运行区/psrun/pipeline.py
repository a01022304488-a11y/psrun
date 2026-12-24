# -*- coding: utf-8 -*-
"""服装主图通用流水线（规格驱动，单命令跑完一张图）—— psrun 副本（新增 pile 绒毛槽位支持）

用法: python pipeline.py job.json
      python pipeline.py job.json --dry     # 只做素材预处理与校验，不动 PS

job.json 字段:
{
  "master": "M02",                       # 母版名（读 specs/<master>.json）
  "out_psd": "...", "out_jpg": "...",
  "canvas": [1200, 1200],                # 目标画布（不等母版则整画布等比缩放）
  "hero": {"src": "C:/.../已选.jpg", "crop": null},   # crop=[fx1,fy1,fx2,fy2] 可选，限定人物区
  "background": {"policy": "column"},    # column=边缘列延伸 / mirror=镜像 / none
  "pile": {"src": "C:/.../深灰超柔绒.jpg"},  # 绒面材质槽位（M06 等），整图等比铺满，不裁切
  "aux": [{"src": "...", "crop": [0.38,0.2,0.7,0.52]}],   # 顺序 = 母版小图顺序
  "texts": { ... }                       # 见 TEXTS 说明
}
"""
import io
import json
import os
import re
import shutil
import sys
import time

import appconfig  # noqa: E402
SRC = appconfig.path("paths.ps_bridge", "D:/psrun/07_运行区/ps-bridge/src")
sys.path.insert(0, SRC)

from PIL import Image, ImageFilter, ImageChops  # noqa: E402

# 2026-10-21 (E37)：手机拍的素材带 EXIF orientation（8606 白底/视频图5 是 8 号），
# PIL 默认不转正 → 出图横躺。这里把 Image.open 统一包一层 exif_transpose，
# 与 PS 打开时的方向保持一致。
try:
    from PIL import Image as _PILImage, ImageOps as _PILImageOps
    if not getattr(_PILImage, "_exif_patched", False):
        _orig_pil_open = _PILImage.open
        def _pil_open_exif(fp, *a, **k):
            _im = _orig_pil_open(fp, *a, **k)
            try:
                return _PILImageOps.exif_transpose(_im)
            except Exception:  # noqa: BLE001
                return _im
        _PILImage.open = _pil_open_exif
        _PILImage._exif_patched = True
except Exception:  # noqa: BLE001
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import masterpath as mp  # noqa: E402

MASTER_DIR = mp.ROOT          # 2026-10-26 新结构：按图类分文件夹，取图走 mp.resolve()
SPEC_DIR = os.path.join(HERE, "specs")
# 2026-12-02 厅长：中间件统一放 D 盘（路径来自 config paths.tmp_root / paths.mat）
_TMP_ROOT = appconfig.path("paths.tmp_root", HERE)
WORK_DIR = appconfig.path("paths.mat", os.path.join(_TMP_ROOT, "mat"))

# 繁体字体 -> 简体替代（§7 已知坑：正黑体缺简体字形）
FONT_FIX = {
    "MicrosoftJhengHeiBold": "MicrosoftYaHei-Bold",
    "MicrosoftJhengHeiLight": "MicrosoftYaHeiLight",
    "MicrosoftJhengHeiRegular": "MicrosoftYaHei",
}

# 背景纹理阈值
TEXTURE_SIGMA = 3.0

_T0 = [time.time()]


def tick(label):
    now = time.time()
    dt = now - _T0[-1]
    _T0.append(now)
    print("  [%6.1fs] %s" % (dt, label))
    return dt


# ---------------------------------------------------------------- 素材预处理

def _lanczos():
    try:
        return Image.Resampling.LANCZOS
    except AttributeError:
        return Image.LANCZOS


def _shift_canvas(im, dx):
    """把整幅画面横向平移 dx px（>0 左移、缺口在右；<0 右移、缺口在左），缺口用边缘列延展补齐。

    2026-12-13 厅长：「小字」抽屉里人工填的位移**不受任何限制** —— 所以这里**不做任何
    边界钳制**（不判主体是否出画、不判残留间隙），填多少就移多少。
    """
    from PIL import Image as _I
    W, H = im.size
    canvas = _I.new("RGB", (W, H), (255, 255, 255))
    canvas.paste(im, (-dx, 0))
    if dx > 0:
        sw = min(dx, W)
        edge = canvas.crop((W - sw - 1, 0, W - sw, H))
        canvas.paste(edge.resize((sw, H), _I.NEAREST), (W - sw, 0))
    elif dx < 0:
        sw = min(-dx, W)
        edge = canvas.crop((sw, 0, sw + 1, H))
        canvas.paste(edge.resize((sw, H), _I.NEAREST), (0, 0))
    return canvas


def build_pure_bg(full, bx0, by0, bw, bh, obj_thresh=46):
    """生成**纯场景**背景（不含人物、背包等主体）。

    逐行以该行最右端像素为墙色基准 → 自右向左找第一个非墙像素 xr
    → [0, xr] 替换为墙色，[xr+1, bw) 保留原像素。
    """
    W, H = full.size
    x0, y0 = int(round(bx0)), int(round(by0))
    sx0, sy0 = max(0, x0), max(0, y0)
    sx1, sy1 = min(W, x0 + bw), min(H, y0 + bh)
    core = full.crop((sx0, sy0, sx1, sy1))
    base = Image.new("RGB", (bw, bh))
    pad_l, pad_t = sx0 - x0, sy0 - y0
    base.paste(core, (pad_l, pad_t))
    if pad_l > 0 and core.width > 0:
        base.paste(core.crop((0, 0, 1, core.height)).resize((pad_l, core.height)),
                   (0, pad_t))
    right = pad_l + core.width
    if right < bw and core.width > 0:
        base.paste(core.crop((core.width - 1, 0, core.width, core.height))
                   .resize((bw - right, core.height)), (right, pad_t))
    bot = pad_t + core.height
    if pad_t > 0:
        base.paste(base.crop((0, pad_t, bw, pad_t + 1)).resize((bw, pad_t)), (0, 0))
    if bot < bh:
        base.paste(base.crop((0, bot - 1, bw, bot)).resize((bw, bh - bot)), (0, bot))

    try:
        box = Image.Resampling.BOX
    except AttributeError:
        box = Image.BOX
    wallimg = base.crop((max(0, bw - 8), 0, bw, bh)).resize((1, bh), box) \
                  .resize((bw, bh), Image.NEAREST)
    diff = ImageChops.difference(base, wallimg)
    r, g, b = diff.split()
    m = ImageChops.lighter(ImageChops.lighter(r, g), b)
    try:
        from PIL import ImageFilter
        mask = m.point(lambda v: 255 if v > obj_thresh else 0) \
                .filter(ImageFilter.MinFilter(7)).filter(ImageFilter.MaxFilter(7))
    except Exception:
        mask = m.point(lambda v: 255 if v > obj_thresh else 0)

    xr_by_row = []
    for y in range(bh):
        bb = mask.crop((0, y, bw, y + 1)).getbbox()
        xr_by_row.append((bb[2] - 1) if bb else -1)

    import statistics as _st
    xr_max = max(xr_by_row) if xr_by_row else -1
    stripe_x0 = min(bw - 1, max(0, xr_max + 1))
    stripe_w = bw - stripe_x0
    rug = 0.0
    mode = "flat"
    tiled = None
    if stripe_w >= 30:
        probe = base.crop((stripe_x0, 0, bw, bh))
        vals = []
        for y in range(0, bh, 6):
            row = [sum(probe.getpixel((x, y))) / 3.0 for x in range(0, stripe_w, 3)]
            if len(row) > 2:
                vals.append(_st.pstdev(row))
        rug = (sum(vals) / len(vals)) if vals else 0.0
        if rug > TEXTURE_SIGMA:
            mode = "tile"
            tiled = _mirror_tile(probe, bw, bh)
    print("   bg 纹理: 墙面横向 σ=%.2f（阈值 %s）→ 模式=%s%s"
          % (rug, TEXTURE_SIGMA, mode,
             "" if mode == "flat" else "，条带宽 %dpx 镜像平铺（保留纹理）" % stripe_w))

    out = base.copy()
    cleaned = 0
    for y in range(bh):
        xr = xr_by_row[y]
        if xr <= 0:
            continue
        if mode == "tile" and tiled is not None:
            out.paste(tiled.crop((0, y, xr + 1, y + 1)), (0, y))
        else:
            out.paste(wallimg.getpixel((bw - 1, y)), (0, y, xr + 1, y + 1))
        cleaned += xr + 1
    print("   bg 纯化: %d 像素（%.1f%%）替换为同源墙面，主体已抹除"
          % (cleaned, cleaned * 100.0 / max(bw * bh, 1)))
    return out


def _fill_side(stripe, n, H):
    """把一条同源条带延伸成 n 宽：σ ≤ TEXTURE_SIGMA 逐行取色（flat），否则镜像平铺。"""
    import statistics as _st2
    sw = stripe.width
    vals = []
    for y in range(0, H, 6):
        row = [sum(stripe.getpixel((x, y))) / 3.0 for x in range(0, sw, 3)]
        if len(row) > 2:
            vals.append(_st2.pstdev(row))
    rug = (sum(vals) / len(vals)) if vals else 0.0
    if rug > TEXTURE_SIGMA:
        return _mirror_tile(stripe, n, H), "tile", rug
    import numpy as _np
    col = _np.asarray(stripe).astype("float32").mean(axis=1)
    return Image.fromarray(_np.repeat(col[:, None, :], n, axis=1).astype("uint8")), "flat", rug


def _stripe_is_clean(stripe, obj_thresh=40, tol=0.02):
    """取样条带里有没有主体（裤子/道具）：与条带最外侧 8 列均值差 > obj_thresh 的像素占比。

    视频图3 的素材里人物常常顶到画面边缘 —— 直接拿边缘 24px 取色会把裤腿色铺满整个缺口，
    成品看起来像「多了半条腿」。这里先判干净，不干净就不补（交回上层回落）。

    E126（2026-11-03 需求116·26606）：**小缺口**（≤40px）时条带只有 24px 宽，
    虚化景深背景的横向纹理差异就会占 5–7%，被 2% 的 tol 判成「含主体」→ 补背景失败，
    上层回落夹紧 → 右侧露白（26606 视频图3 实测露 23px 白底）。
    小缺口的条带窄、且只延伸几十像素，即使有背景纹理也看不出接缝 → tol 放宽到 10%；
    真主体顶边（裤腿/道具）占比远高于 10%，照旧拦得住。
    """
    w, h = stripe.size
    if w < 6:
        return False, 1.0
    try:
        box = Image.Resampling.BOX
    except AttributeError:
        box = Image.BOX
    ref = stripe.crop((w - 8, 0, w, h)).resize((1, h), box).resize((w, h), Image.NEAREST)
    diff = ImageChops.difference(stripe, ref)
    r, g, b = diff.split()
    m = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > obj_thresh else 0)
    bad = m.histogram()[255] / float(w * h)
    return bad <= tol, bad


def build_bg_canvas(photo, x0, W, H, min_stripe=24):
    """把照片按左缘 x0 贴进 W×H 画布，**左右缺口**都用同源背景延伸填满。

    2026-11-03 用户明确口径：视频图3 这类固定窗口图**上下要和素材对齐**
    （按高度铺满、上下不裁），横向位移后左右不足的部分用同源背景补 ——
    官方第6版 §2「移动留下的缺口用原背景克隆/印章在独立补背景层补齐」。

    底图智能对象仍是原图，这张只是 PSD 里压在主图**下面**的背景层，不是合成图。
    返回 (canvas, info)；无缺口（照片本身盖满画布）时返回 (None, info)。
    """
    pw, ph = photo.size
    x0 = int(round(x0))
    left_gap = max(0, x0)
    right_gap = max(0, W - (x0 + pw))
    info = {"ok": False, "left": left_gap, "right": right_gap, "x0": x0, "photo_w": pw}
    if left_gap == 0 and right_gap == 0:
        info["why"] = "照片本身已盖满画布，不需要背景层"
        return None, info
    if ph != H:
        info["why"] = "照片高度 %d ≠ 画布高 %d（必须按高度铺满）" % (ph, H)
        return None, info

    canvas = Image.new("RGB", (W, H))
    L = min(min_stripe, max(6, pw // 4))
    # E126：小缺口（≤40px）用放宽的 tol —— 细条带里虚化背景的横向纹理差异会占 5–7%，
    # 用 2% 会误判「含主体」导致补背景失败、上层回落夹紧后露白。
    def _tol(gap):
        return 0.10 if gap <= 40 else 0.02
    if left_gap:
        band = photo.crop((0, 0, L, H))
        clean, bad = _stripe_is_clean(band, tol=_tol(left_gap))
        if not clean:
            info["why"] = "左侧取样条带含主体（%.1f%% 像素偏离墙面），补背景会把裤腿铺开" % (bad * 100)
            return None, info
        patch, mode, rug = _fill_side(band, left_gap, H)
        canvas.paste(patch, (0, 0))
        info.update(left_mode=mode, sigma_l=rug)
    if right_gap:
        band = photo.crop((pw - L, 0, pw, H))
        clean, bad = _stripe_is_clean(band, tol=_tol(right_gap))
        if not clean:
            info["why"] = "右侧取样条带含主体（%.1f%% 像素偏离墙面），补背景会把裤腿铺开" % (bad * 100)
            return None, info
        patch, mode, rug = _fill_side(band, right_gap, H)
        canvas.paste(patch, (x0 + pw, 0))
        info.update(right_mode=mode, sigma_r=rug)

    sx0, sx1 = max(0, -x0), min(pw, W - x0)
    canvas.paste(photo.crop((sx0, 0, sx1, H)), (max(0, x0), 0))
    info["ok"] = True
    return canvas, info


def build_bg_extend(photo, need, min_stripe=30, obj_thresh=46):
    """把 cover 后的照片**向右延伸** need px，供「先位移、后补缺口」（A7 第 4 步）。

    和 build_pure_bg 是同一套口径（同样用 TEXTURE_SIGMA 分档、同样要求干净条带够宽），
    区别在于：build_pure_bg 做**全画布纯化**（把主体抹成墙），这里只生成缺口要用的那块背景，
    **照片本身一个像素都不改** —— 底图智能对象仍是原始文件（E109 不破），
    补边是 PSD 里一个独立图层，不是预合成图（2026-11-03 用户定调）。

    flat：逐行取条带均值（同源墙/地色）向右铺 —— 等价于印章在同源背景上取样；
    tile：条带有纹理（σ > TEXTURE_SIGMA）→ AB|BA 镜像平铺，保留纹理不抹平。

    返回 (ext, info)。ext 尺寸 (W+need)×H，左段是原照片、右段是延伸背景；
    右侧找不到干净条带（人/道具顶到右缘）时返回 (None, info)。
    """
    W, H = photo.size
    need = int(round(need))
    if need <= 0:
        return None, {"ok": False, "why": "位移为 0，不需要补背景"}
    if need > W:
        return None, {"ok": False, "why": "缺口 %dpx 超过画布宽 %dpx，超出位移合理性" % (need, W)}

    try:
        box = Image.Resampling.BOX
    except AttributeError:
        box = Image.BOX
    wallimg = photo.crop((max(0, W - 8), 0, W, H)).resize((1, H), box).resize((W, H), Image.NEAREST)
    diff = ImageChops.difference(photo, wallimg)
    r, g, b = diff.split()
    m = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mask = m.point(lambda v: 255 if v > obj_thresh else 0)

    xr_max = -1
    for y in range(H):
        bb = mask.crop((0, y, W, y + 1)).getbbox()
        if bb:
            xr_max = max(xr_max, bb[2] - 1)
    stripe_x0 = min(W - 1, max(0, xr_max + 1))
    stripe_w = W - stripe_x0
    if stripe_w < min_stripe:
        return None, {"ok": False,
                      "why": "右侧干净背景只剩 %dpx（< %dpx），人物/道具顶到边缘，延伸会带出主体"
                             % (stripe_w, min_stripe)}

    stripe = photo.crop((stripe_x0, 0, W, H))
    import statistics as _st
    vals = []
    for y in range(0, H, 6):
        row = [sum(stripe.getpixel((x, y))) / 3.0 for x in range(0, stripe_w, 3)]
        if len(row) > 2:
            vals.append(_st.pstdev(row))
    rug = (sum(vals) / len(vals)) if vals else 0.0

    if rug > TEXTURE_SIGMA:
        mode = "tile"
        tail = _mirror_tile(stripe, need, H)
    else:
        mode = "flat"
        import numpy as _np
        col = _np.asarray(stripe).astype("float32").mean(axis=1)          # (H,3) 逐行同源色
        tail = Image.fromarray(_np.repeat(col[:, None, :], need, axis=1).astype("uint8"))

    ext = Image.new("RGB", (W + need, H))
    ext.paste(photo, (0, 0))
    ext.paste(tail, (W, 0))
    return ext, {"ok": True, "mode": mode, "sigma": rug,
                 "stripe_x0": stripe_x0, "stripe_w": stripe_w, "need": need}


def _trim_white(im, tol=14):
    """裁掉四周背景边（平铺图常见：4280×4280 里人物只占中间一块）。

    2026-12-07 修：原来按「绝对白 > 246」判，白底带一点压缩噪点/浅灰阴影就整张判成
    「非白覆盖 99.5%」→ 一个像素都不裁（1000083 主图 4280×4280 原样保留，contain 后人物只占 75%）。
    改成**与四角背景色比差异**：|像素-背景色| > tol 才算前景，白底/浅灰底都适用。
    """
    try:
        import numpy as _np
        a = _np.asarray(im.convert("RGB")).astype(int)
        H, W, _ = a.shape
        k = max(4, min(H, W) // 20)
        corners = [a[:k, :k], a[:k, -k:], a[-k:, :k], a[-k:, -k:]]
        bg = _np.median(_np.concatenate([c.reshape(-1, 3) for c in corners]), axis=0)
        m = _np.abs(a - bg).max(axis=2) > tol
        if not m.any():
            return im
        ys, xs = _np.where(m)
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        if (y1 - y0) < 16 or (x1 - x0) < 16:
            return im
        if (y1 - y0) * (x1 - x0) > 0.995 * W * H:
            return im
        return im.crop((x0, y0, x1, y1))
    except Exception:  # noqa: BLE001
        return im


def _pad_window_edges(canvas, small, bx0, by0, W, H, band=8, edge_src=None):
    """窗口外缺口补背景：**只取边缘像素的颜色填纯色，绝不搬/拉伸素材像素**。

    2026-12-07 厅长：「不要拉伸素材图……背景补齐应该是按照边缘像素的颜色，
    把其他没有背景的像素做成这样一个颜色。」
      · 上缺口 ← 素材顶部 band 行的中位色
      · 下缺口 ← 底部 band 行中位色
      · 左/右缺口 ← 左/右 band 列中位色
      · 四角 ← 对应角块中位色
    素材本身只做等比 cover（只裁、不缩放变形）。
    """
    try:
        import numpy as _np
        bw, bh = small.size
        # 2026-12-07 厅长：补背景颜色必须取**大图素材原图**的边缘（平铺图原图边缘=白底），
        # 不能取裁过白边的图（边缘是衣服本体，会补成衣服色）。
        _es = edge_src if edge_src is not None else small
        _ew = max(8, _es.width // 8)
        _eh = max(8, _es.height // 8)
        a = _np.asarray(_es.convert("RGB").resize((_ew, _eh))).astype(int)
        band = max(1, min(band, _ew, _eh))

        def _med(blk):
            return tuple(int(v) for v in _np.median(blk.reshape(-1, 3), axis=0))

        top, bot = _med(a[:band]), _med(a[-band:])
        left, right = _med(a[:, :band]), _med(a[:, -band:])
        if by0 > 0:
            canvas.paste(Image.new("RGB", (bw, by0), top), (bx0, 0))
        if by0 + bh < H:
            canvas.paste(Image.new("RGB", (bw, H - by0 - bh), bot), (bx0, by0 + bh))
        if bx0 > 0:
            canvas.paste(Image.new("RGB", (bx0, bh), left), (0, by0))
        if bx0 + bw < W:
            canvas.paste(Image.new("RGB", (W - bx0 - bw, bh), right), (bx0 + bw, by0))
        for (cx, cy, h, w, blk) in (
                (0, 0, by0, bx0, a[:band, :band]),
                (bx0 + bw, 0, by0, W - bx0 - bw, a[:band, -band:]),
                (0, by0 + bh, H - by0 - bh, bx0, a[-band:, :band]),
                (bx0 + bw, by0 + bh, H - by0 - bh, W - bx0 - bw, a[-band:, -band:])):
            if h > 0 and w > 0:
                canvas.paste(Image.new("RGB", (w, h), _med(blk)), (cx, cy))
    except Exception as _e:  # noqa: BLE001
        print("   ! 边缘色补背景失败（回落纯色）：%s" % _e)


def build_composite(cfg, W, H):
    """用户指定工序：新建 W×H 白底 -> 素材整图**等比**放大到 W×H -> 按模板平移
    -> 缺失侧边用「仿制图章式」同源镜像条带补齐（不含 AI 填充）。

    cfg: {"src": "...", "shift_x": 112, "shift_y": 0, "fill": "mirror"}
         shift_x > 0 = 素材左移（右侧留缺口）；shift_x < 0 = 右移（左侧留缺口）
    """
    im = Image.open(cfg["src"]).convert("RGB")
    SW, SH = im.size
    # contain：主商品窗口比素材窄很多（M02 480/800）时，cover 会切掉 30% 商品；
    # 人物比版式可用区略宽（差几 %）时：整图按比例缩小一点、贴左，背景用素材右列
    # 逐行铺满 —— 既保住人物完整、又不压右侧文案，还不会像 contain 那样出现色块（E25）
    if cfg.get("fit") == "shrink":
        k = float(cfg.get("scale_k") or 1.0)
        s = max(W / float(SW), H / float(SH)) * k
        nw, nh = int(round(SW * s)), int(round(SH * s))
        small = im.resize((nw, nh), _lanczos())
        x0 = int(cfg.get("x0", 0))
        y0 = max(0, int(round((H - nh) / 2.0)))
        import numpy as _np
        arr = _np.asarray(small).astype(int)
        sw = max(2, nw // 10)
        rows = _np.median(arr[:, -sw:], axis=1).astype(int)
        bg = _np.zeros((H, 3), dtype=int)
        for yy in range(H):
            bg[yy] = rows[min(max(yy - y0, 0), nh - 1)]
        canvas = Image.fromarray(_np.tile(bg[:, None, :], (1, W, 1)).astype("uint8"))
        canvas.paste(small, (x0, y0))
        print("   composite shrink: 源 %dx%d --x%.6f(k=%.4f)--> %dx%d 贴左 x=%d y=%d，"
              "背景按右侧列逐行铺满"
              % (SW, SH, s, k, nw, nh, x0, y0))
        return canvas
    # E251（2026-12-04 厅长）：**平铺图** —— 按模板「服装位」等比 contain + 同源背景外推。
    # 平铺照是整幅铺满的，直接 cover 会压住模板左侧/底部的文案与组件（需求 1000019）。
    # 2026-12-07 厅长：满幅入册（1:1 / 2:3 / 3:4 全画幅）—— 等比 contain 不裁、
    # 不左右位移，底部文字压服装才整体上移，上下补素材边缘色，左右留模板背景。
    # 2026-12-11 厅长（1000157 主图1）：**素材上下对齐模板边框、左右补背景**。
    # 竖长素材（如 1056×2336）按高撑满画布，左右不足的部分用**素材边缘列延展**补，
    # 不放大、不裁切、不变形。
    if cfg.get("fit") == "pad_lr":
        _sc = float(H) / float(im.height)          # 按高撑满
        _nw = int(round(im.width * _sc))
        _nh = int(H)
        _small = im.resize((_nw, _nh), _lanczos())
        _canvas = Image.new("RGB", (W, H), (255, 255, 255))
        # 2026-12-15（厅长：「向左移动了 100 像素，重出没变化」）：
        # **pad_lr 必须吃 shift_x** —— 工单 E215 只改 composite.shift_x，这里不读就白改。
        # 语义同别处：正数 = 主体左移（图往左跑，左侧溢出裁、右侧缺口补边）。
        _sh = float(cfg.get("shift_x") or 0)
        _base = 0 if str(cfg.get("align") or "center") == "left" else (W - _nw) // 2
        _x0 = int(round(_base - _sh))              # 平移后的左缘（可负）
        _clip_l = max(0, -_x0)                     # 左侧溢出裁掉
        _paste_x = max(0, _x0)
        _vis_w = min(_nw - _clip_l, W - _paste_x)
        if _vis_w > 0:
            _canvas.paste(_small.crop((_clip_l, 0, _clip_l + _vis_w, H)), (_paste_x, 0))
        # 2026-12-20（1000250 M86 视频图1/长图）：边缘列硬拉伸在有地面纹理处会拉出横条 →
        # cfg["soft"]=True 时补边条高斯模糊（半径随缺口宽度 5~14px），墙面/地面过渡柔和。
        _soft = bool(cfg.get("soft"))
        _rad = max(3.5, min(14.0, max(_paste_x, W - (_paste_x + max(0, _vis_w))) / 22.0))
        if _paste_x > 0:                           # 左侧缺口 → 用第一列（平移后的真实左缘）向左延展
            _src_col = min(_nw - 1, _clip_l)
            _le = _small.crop((_src_col, 0, _src_col + 1, H)).resize((_paste_x, H), _lanczos())
            if _soft:
                from PIL import ImageFilter as _PIF2
                _le = _le.filter(_PIF2.GaussianBlur(_rad))
            _canvas.paste(_le, (0, 0))
        _right_edge = _paste_x + max(0, _vis_w)
        if _right_edge < W:                        # 右侧缺口 → 用最右列向右延展
            _src_col = min(_nw - 1, _clip_l + max(1, _vis_w) - 1)
            _re = _small.crop((_src_col, 0, _src_col + 1, H)).resize((W - _right_edge, H), _lanczos())
            if _soft:
                from PIL import ImageFilter as _PIF2
                _re = _re.filter(_PIF2.GaussianBlur(_rad))
            _canvas.paste(_re, (_right_edge, 0))
        print("   composite pad_lr: 素材 %dx%d 按高→%dx%d shift_x=%+.0f 左缘 %d，补左 %d / 补右 %d（边缘列延展%s）"
              % (im.width, im.height, _nw, _nh, _sh, _x0, _paste_x,
                 W - _right_edge if _right_edge < W else 0, "+模糊" if _soft else ""))
        return _canvas

    # 2026-12-10 厅长（1000125）：**位移照旧、缺口补背景**（不是裁切换构图）。
    # 素材先 cover 铺满画布，再按 shift 平移，腾出的条带用**该侧边缘列延展**填满。
    # 主体人物位置与原来一致（A/B 规则不变），只是右边不再露白。
    if cfg.get("fit") == "shift_extend":
        # shift_x > 0 = 素材左移（右侧留缺口）；< 0 = 右移（左侧留缺口）
        _sx = int(round(float(cfg.get("shift_x") or 0)))
        _sy = int(round(float(cfg.get("shift_y") or 0)))
        _sc = max(W / float(im.width), H / float(im.height))
        _bw, _bh = int(round(im.width * _sc)), int(round(im.height * _sc))
        _base = im.resize((_bw, _bh), _lanczos())
        _cx, _cy = (_bw - W) // 2, (_bh - H) // 2
        _core = _base.crop((_cx, _cy, _cx + W, _cy + H))
        _out = _core.copy()
        if _sx > 0:                       # 内容左移 → 右侧留缺口，用原图最右列延展
            _out = Image.new("RGB", (W, H), (255, 255, 255))
            _out.paste(_core.crop((_sx, 0, W, H)), (0, 0))
            _edge = _core.crop((W - 1, 0, W, H)).resize((_sx, H), _lanczos())
            _out.paste(_edge, (W - _sx, 0))
        elif _sx < 0:                      # 内容右移 → 左侧留缺口，用最左列延展
            _n = -_sx
            _edge = _core.crop((0, 0, 1, H)).resize((_n, H), _lanczos())
            _out2 = Image.new("RGB", (W, H), (255, 255, 255))
            _out2.paste(_edge, (0, 0))
            _out2.paste(_core.crop((0, 0, W - _n, H)), (_n, 0))
            _out = _out2
        print("   composite shift_extend: 源 %dx%d --x%.4f--> 裁 %dx%d，位移 %+d/%+d，"
              "缺口按边缘列延展（不改构图）" % (im.width, im.height, _sc, W, H, _sx, _sy))
        return _out

    # 2026-12-10 厅长（1000125 主图1/视频图2 右侧露白）：**位移改用裁切实现**。
    # 原来「整幅置入 + 图层位移」→ 素材右移后右边露 117/29px 纯白；
    # 现在先把素材 cover 放大到铺满画布，再按位移量**裁切**，素材永远盖满，不会露白。
    if cfg.get("fit") == "cover_crop":
        _sx = float(cfg.get("shift_x") or 0)
        _sy = float(cfg.get("shift_y") or 0)
        _sc = max(W / float(im.width), H / float(im.height))
        _nw, _nh = int(round(im.width * _sc)), int(round(im.height * _sc))
        _big = im.resize((_nw, _nh), _lanczos())
        _left = int(round((_nw - W) / 2.0 - _sx))
        _top = int(round((_nh - H) / 2.0 - _sy))
        _left = max(0, min(_left, _nw - W))
        _top = max(0, min(_top, _nh - H))
        _canvas = _big.crop((_left, _top, _left + W, _top + H))
        print("   composite cover_crop: 源 %dx%d --x%.4f--> %dx%d，位移 %+.0f/%+.0f 用裁切实现（不露白）"
              % (im.width, im.height, _sc, W, H, _sx, _sy))
        return _canvas

    if cfg.get("fit") == "hero_full":
        try:
            from hero_full import hero_full_img, hero_full_note
        except Exception:  # noqa: BLE001
            import importlib.util as _ilu
            _sp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hero_full.py")
            _spec = _ilu.spec_from_file_location("hero_full", _sp)
            _hf = _ilu.module_from_spec(_spec)
            _spec.loader.exec_module(_hf)
            hero_full_img, hero_full_note = _hf.hero_full_img, _hf.hero_full_note
        _tt = cfg.get("text_top")
        # 2026-12-08 厅长：服装底距文字 **20 像素**就行（原来 40 → 上移过多）
        _gap = float(cfg.get("text_gap", 20))
        _outside = tuple(int(v) for v in (cfg.get("outside_color") or (255, 255, 255)))
        _boxes = cfg.get("boxes")
        _trim = bool(cfg.get("trim", True))
        _mode = str(cfg.get("hf_mode") or "contain")
        # 2026-12-10 厅长：透明素材（主图3/5 这类）不补背景，缺口直接纯白
        _plain_bg = bool(cfg.get("plain_bg"))
        # 2026-12-10（E274）：补背景方式由 job 指定 —— 上衣 S* 用「逐列拉边」（取背景色），
        # 其余（裤子等）仍是旧的「中位色纯色块」。默认 solid，保持旧行为不变。
        _edge = str(cfg.get("edge") or "solid")
        _canvas, _shift = hero_full_img(im, W, H, _tt, _gap, _outside, _boxes, _trim, _mode,
                                        plain_bg=_plain_bg, edge=_edge)
        print("   " + hero_full_note(_shift, _tt, _gap))
        print("   composite hero_full: 源 %dx%d → 画布 %dx%d（contain 不裁）"
              % (im.size[0], im.size[1], W, H))
        # 2026-12-13 厅长：「小字」抽屉里人工填的位移**不受任何限制** —— 满幅入册之后也要照做。
        _sx = int(round(float(cfg.get("shift_x") or 0)))
        if _sx:
            _canvas = _shift_canvas(_canvas, _sx)
            print("   人工位移 %+dpx：满幅入册后整体平移，缺口用边缘列延展补齐（不钳制）" % _sx)
        return _canvas

    if cfg.get("fit") == "flat":
        box = cfg.get("box") or [0, 0, W, H]
        bx0, by0, bx1, by1 = [float(v) for v in box]
        bw, bh = max(1.0, bx1 - bx0), max(1.0, by1 - by0)
        src_im = _trim_white(im) if cfg.get("trim_white") else im
        SW2, SH2 = src_im.size
        _mode = str(cfg.get("flat_mode") or "contain")
        if _mode == "cover":
            # 独立窗口：填满窗口（窗口就是设计好的展示区），超出居中裁掉
            s = max(bw / float(SW2), bh / float(SH2))
            nw, nh = int(round(SW2 * s)), int(round(SH2 * s))
            _full = src_im.resize((nw, nh), _lanczos())
            _cw, _ch = int(round(bw)), int(round(bh))
            cx = max(0, (nw - _cw) // 2)
            cy = max(0, (nh - _ch) // 2)
            small = _full.crop((cx, cy, min(nw, cx + _cw), min(nh, cy + _ch)))
            px, py = int(round(bx0)), int(round(by0))
        else:
            # 整幅+禁区：完整不裁，等比放进可用区
            s = min(bw / float(SW2), bh / float(SH2))
            # 2026-12-07（1000083 视频图2「还没修好」）：素材是**宽构图**（宽高比 0.70），
            # 可用区是窄条（435×1000）→ contain 按宽缩，高度只剩 62%，下方一大片空。
            # 判据：contain 后高度 < 可用区 80% 且素材比可用区更宽 → 改按高 cover（裁左右）。
            if (SH2 * s) < bh * 0.80 and (SW2 / float(SH2)) > (bw / float(bh)):
                print("   ! 素材偏宽（%.2f vs 区 %.2f）→ 改按高 cover 铺满，左右裁切"
                      % (SW2 / float(SH2), bw / float(bh)))
                s = max(bw / float(SW2), bh / float(SH2))
                nw, nh = int(round(SW2 * s)), int(round(SH2 * s))
                _full = src_im.resize((nw, nh), _lanczos())
                _cw, _ch = int(round(bw)), int(round(bh))
                cx = max(0, (nw - _cw) // 2)
                cy = max(0, (nh - _ch) // 2)
                small = _full.crop((cx, cy, min(nw, cx + _cw), min(nh, cy + _ch)))
                px, py = int(round(bx0)), int(round(by0))
                _mode = "cover"
            else:
                nw, nh = int(round(SW2 * s)), int(round(SH2 * s))
                small = src_im.resize((nw, nh), _lanczos())
                px = int(round(bx0 + (bw - nw) / 2.0))
                py = int(round(by0 + (bh - nh) / 2.0))
        import numpy as _np
        # 同源背景：取**原图**四周边缘的中位色整幅填充（trim 后边缘是衣服，不能用）
        _arr = _np.asarray(im.resize((max(8, SW // 8), max(8, SH // 8)))).astype(int)
        _edge = _np.concatenate([_arr[0], _arr[-1], _arr[:, 0], _arr[:, -1]], axis=0)
        bgc = tuple(int(v) for v in _np.median(_edge, axis=0))
        canvas = Image.new("RGB", (W, H), bgc)
        canvas.paste(small, (px, py))
        # 2026-12-07 厅长：窗口外按**裤子 stretch 口径**用边缘条带拉伸补齐，不再纯色块
        if _mode == "cover" and cfg.get("edge_pad", True):
            _pad_window_edges(canvas, small, px, py, W, H, edge_src=im)
        print("   composite flat(%s): 源 %dx%d → 裁白边 %dx%d → 放 %dx%d 到 %s，"
              "缺口按边缘像素色填充"
              % (_mode, SW, SH, SW2, SH2, small.width, small.height,
                 [int(v) for v in box]))
        return canvas
    # 改成「等比放进窗口、其余留白」，保证服装完整（E15.3）
    if cfg.get("fit") == "contain":
        bw = int(cfg.get("box_w") or W)
        s = min(bw / float(SW), H / float(SH))
        nw, nh = int(round(SW * s)), int(round(SH * s))
        x0, y0 = int(round((bw - nw) / 2.0)), int(round((H - nh) / 2.0))
        small = im.resize((nw, nh), _lanczos())
        if cfg.get("edge_extend"):
            # 人物比版式可用区宽时整图缩进左区；空出的区域按「素材右侧墙列的逐行颜色」
            # 横向铺满 —— 墙面渐变、地面高度都连续，看不出方块边界（E25）
            import numpy as _np
            arr = _np.asarray(small).astype(int)
            sw = max(2, nw // 10)              # 右侧 10% 列当墙样（人物在左，这里是纯背景）
            rows = _np.median(arr[:, -sw:], axis=1).astype(int)
            bg = _np.zeros((H, 3), dtype=int)
            for yy in range(H):
                bg[yy] = rows[min(max(yy - y0, 0), nh - 1)]
            canvas = Image.fromarray(
                _np.tile(bg[:, None, :], (1, W, 1)).astype("uint8"))
            canvas.paste(small, (x0, y0))
            print("   composite contain+extend: 源 %dx%d --x%.6f--> %dx%d 放进 %dx%d，"
                  "背景按右侧墙列逐行横向铺满"
                  % (SW, SH, s, nw, nh, bw, H))
            return canvas
        canvas = Image.new("RGB", (W, H), (255, 255, 255))
        canvas.paste(small, (x0, y0))
        print("   composite contain: 源 %dx%d --x%.6f--> %dx%d 放进窗口 %dx%d（商品完整，无裁切）"
              % (SW, SH, s, nw, nh, bw, H))
        return canvas
    # cover_win：窄窗口母版（M02 480×800）+ 真人场景素材（无白边可裁）：
    # 按窗口高度等比铺满（正方形源 → 按高缩，左右超出被固定窗口隐藏，§2.1 纪律），
    # 人物像母版一样顶天立地；contain 会把整图缩进窗口 → 人变小、上下露白（8555 事故）
    if cfg.get("fit") == "cover_win":
        bw = int(cfg.get("box_w") or W)
        s = max(bw / float(SW), H / float(SH))
        nw, nh = int(round(SW * s)), int(round(SH * s))
        small = im.resize((nw, nh), _lanczos())
        x0, y0 = int(round((bw - nw) / 2.0)), int(round((H - nh) / 2.0))
        canvas = Image.new("RGB", (W, H), (255, 255, 255))
        canvas.paste(small, (x0, y0))
        print("   composite cover_win: 源 %dx%d --x%.6f--> %dx%d 铺满窗口 %dx%d（左右超出被窗口隐藏）"
              % (SW, SH, s, nw, nh, bw, H))
        return canvas
    s = max(W / SW, H / SH)                      # 等比放大到铺满（两轴同一系数）
    nw, nh = int(round(SW * s)), int(round(SH * s))
    im = im.resize((nw, nh), _lanczos())
    x0, y0 = (nw - W) // 2 + int(cfg.get("off_x", 0)), (nh - H) // 2 + int(cfg.get("off_y", 0))
    U = im.crop((x0, y0, x0 + W, y0 + H))
    print("   composite 等比: 源 %dx%d --x%.6f--> %dx%d (无轴向差异)"
          % (SW, SH, s, W, H))

    dx, dy = int(cfg.get("shift_x", 0)), int(cfg.get("shift_y", 0))
    fill = cfg.get("fill", "mirror")             # mirror=镜像条带；stretch=边缘列横向拉伸
    canvas = Image.new("RGB", (W, H), (255, 255, 255))
    canvas.paste(U, (-dx, -dy))
    if dx > 0:                                   # 左移 -> 右侧缺口
        sw = min(dx, W)
        if fill == "stretch":
            # 纯墙/纯地面的场景用「缺口左缘一列横向复制」，无镜像重影、无接缝
            edge = canvas.crop((W - sw - 1, 0, W - sw, H))
            canvas.paste(edge.resize((sw, H), Image.NEAREST), (W - sw, 0))
            print("   composite 左移 %dpx，右侧 %dpx 缺口 -> 边缘列横向拉伸补齐（无重影）"
                  % (dx, sw))
        else:
            m = cfg.get("mirror_src")            # 自定义取样区左端（默认缺口左侧同宽条带）
            m = int(W - 2 * sw) if m is None else int(m)
            if m < 0 or m + sw > W - sw:         # 取样区不得落进缺口内
                print("   ! mirror_src=%d 越界，回落默认取样 %d" % (m, W - 2 * sw))
                m = W - 2 * sw
            src_strip = canvas.crop((m, 0, m + sw, H))
            canvas.paste(src_strip.transpose(Image.FLIP_LEFT_RIGHT), (W - sw, 0))
            print("   composite 左移 %dpx，右侧 %dpx 缺口 -> 同源镜像补齐（取样 x∈[%d,%d]，接缝处像素连续）"
                  % (dx, sw, m, m + sw))
    elif dx < 0:                                 # 右移 -> 左侧缺口
        sw = min(-dx, W)
        if fill == "stretch":
            edge = canvas.crop((sw, 0, sw + 1, H))
            canvas.paste(edge.resize((sw, H), Image.NEAREST), (0, 0))
            print("   composite 右移 %dpx，左侧 %dpx 缺口 -> 边缘列横向拉伸补齐" % (-dx, sw))
        elif fill in ("blur", "stretch_blur"):
            # 2026-11-23（226 视频图1「左边多一只手臂」）：边缘是手臂/人物时，
            # 镜像会把肢体复制出一条假的；改成拉伸填充，不再出现第二只手。
            # 2026-12-02（需求2 主图4）：原做法取「缺口右缘 1 列」横向拉满 + 大半径模糊
            # （`sw//3`，主图4 缺口 372 → 半径 124），把**墙脚线拉成一条硬边横杠**
            # （实测 y=900 跳变 15、y=1100 跳变 20）。改为：
            #   ① 取缺口外侧 1..min(sw-1,120) 列的**逐行均值**成一条色带（不是单列）；
            #   ② 横向铺满缺口；
            #   ③ 小半径模糊 6px（保留竖直渐变，不糊成一片）；
            #   ④ 接缝右侧 14px 与原图线性羽化，接缝逐像素连续。
            bw = max(1, min(sw - 1, 120))
            strip = canvas.crop((sw, 0, sw + bw, H))
            band = strip.resize((1, H), Image.BILINEAR).resize((sw, H), Image.NEAREST)
            band = band.filter(ImageFilter.GaussianBlur(6))
            # 接缝羽化：band 右缘 14px 与真实背景做横向渐变混合
            fe = min(14, sw)
            if fe > 0:
                right = canvas.crop((sw, 0, sw + fe, H))
                band_r = band.crop((sw - fe, 0, sw, H))
                for i in range(fe):                      # i=0 靠左（band 为主）→ i=fe 靠右（原图为主）
                    k = i / float(fe)
                    canvas.paste(Image.blend(band_r.crop((i, 0, i + 1, H)),
                                             right.crop((i, 0, i + 1, H)), k),
                                 (sw - fe + i, 0))
            canvas.paste(band.crop((0, 0, sw - fe, H)), (0, 0))
            print("   composite 右移 %dpx，左侧 %dpx 缺口 -> 边条均值(宽%d)+小模糊+羽化(%dpx)补齐"
                  % (-dx, sw, bw, fe))
        else:
            src_strip = canvas.crop((sw, 0, 2 * sw, H))
            canvas.paste(src_strip.transpose(Image.FLIP_LEFT_RIGHT), (0, 0))
            print("   composite 右移 %dpx，左侧 %dpx 缺口 -> 同源镜像条带补齐" % (-dx, sw))
    if dy:
        print("   ! composite 纵向平移 %dpx（一般不需要，画布高度已铺满）" % dy)
    return canvas


def _frame_of(rec, CW, CH):
    """SO 的**内容框** = 变换四角（不是组窗口 bounds），clamp 到画布内"""
    c = rec.get("corners")
    if c:
        pts = [float(v) for v in c.split(",")]
        xs, ys = pts[0::2], pts[1::2]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    else:
        b = rec["bounds"]
        x0, y0, x1, y1 = b[0], b[1], b[2], b[3]
    return [max(0.0, x0), max(0.0, y0), min(float(CW), x1), min(float(CH), y1)]


def _use_frame(rec, CW, CH):
    """内容框与 SO 内嵌画布长宽比一致 -> 可整框裁切（等比，不变形）"""
    f = _frame_of(rec, CW, CH)
    cv = rec.get("soCanvas")
    if not cv:
        return False, f
    tw, th = [int(v) for v in cv.split("x")]
    fw, fh = f[2] - f[0], f[3] - f[1]
    if tw <= 0 or th <= 0 or fw <= 0 or fh <= 0:
        return False, f
    return abs(fw / fh - tw / th) <= 0.02, f


def _mirror_tile(stripe, w, h):
    """全高干净条带 AB|BA 镜像平铺，铺满 w×h。"""
    out = Image.new("RGB", (w, h))
    sw = stripe.width
    if sw <= 0:
        return out
    flip = stripe.transpose(Image.FLIP_LEFT_RIGHT)
    x = w - sw
    use = stripe
    while x > -sw:
        out.paste(use.crop((max(0, -x), 0, min(sw, w - x), h)), (max(0, x), 0))
        use = flip if use is stripe else stripe
        x -= sw
    return out


def sample_window(canvas, x0, y0, w, h, policy="column"):
    """从渲染大图里取 (x0,y0,w,h) 窗口；越界部分用边缘列/行复制（或镜像）补齐"""
    CW, CH = canvas.size
    pad_l, pad_t = max(0, int(-x0)), max(0, int(-y0))
    pad_r, pad_b = max(0, int(x0 + w - CW)), max(0, int(y0 + h - CH))
    if policy == "none":
        x0 = max(0, min(x0, CW - w))
        y0 = max(0, min(y0, CH - h))
        return canvas.crop((int(x0), int(y0), int(x0) + w, int(y0) + h))
    sx0, sy0 = max(0, int(x0)), max(0, int(y0))
    sx1, sy1 = min(CW, int(x0 + w)), min(CH, int(y0 + h))
    core = canvas.crop((sx0, sy0, sx1, sy1))
    out = Image.new("RGB", (w, h))
    out.paste(core, (pad_l, pad_t))
    if pad_l:
        if policy == "mirror":
            src = canvas.crop((sx0, sy0, sx0 + pad_l, sy1)).transpose(Image.FLIP_LEFT_RIGHT)
            out.paste(src, (pad_l - src.width, pad_t))
        else:
            for i in range(pad_l):
                out.paste(core.crop((0, 0, 1, core.height)), (i, pad_t))
    if pad_r:
        if policy == "mirror":
            src = canvas.crop((sx1 - pad_r, sy0, sx1, sy1)).transpose(Image.FLIP_LEFT_RIGHT)
            out.paste(src, (pad_l + core.width, pad_t))
        else:
            for i in range(pad_r):
                out.paste(core.crop((core.width - 1, 0, core.width, core.height)),
                          (pad_l + core.width + i, pad_t))
    if pad_t:
        for i in range(pad_t):
            out.paste(out.crop((0, pad_t, w, pad_t + 1)), (0, i))
    if pad_b:
        for i in range(pad_b):
            out.paste(out.crop((0, pad_t + core.height - 1, w, pad_t + core.height)),
                      (0, pad_t + core.height + i))
    return out


def prep_assets(job, spec):
    """生成全部替换素材：hero / bg / pile / aux，全部严格等于目标智能对象画布尺寸"""
    out = {}
    hero_cv = None
    roles = guess_roles(spec)
    # 2026-11-05（需求120 · M73_1比1）：用户改模板时把主图 SO 栅格化了 → 没有 SMARTOBJECT 可替换。
    # 兜底：把同名普通图层当「hero 占位」，照片改由 hero_original() 新建智能对象承载
    # （不修改母版库；E109 原图入册口径不变）。
    # 2026-12-20 厅长（1000250 重出主图1 没换素材）：M86 的主图是**栅格层**
    # `模特与服装原图`（pixel）+ 另一个 `背景延展`（pixel 含「背景」→ roles["background"]）。
    # 原条件 `not roles.get("background")` 被后者挡住 → 不进兜底 → 没 hero → 母版示例留在成品。
    # 放宽：只要有 background 也允许从栅格里找 hero；关键字补「模特与服装/服装原图/模特原图」。
    if not roles.get("hero"):
        _rast = [l for l in (spec.get("layers") or [])
                 if str(l.get("kind")) == "NORMAL"
                 and re.search(r"主图|主商品|大图素材|模特与服装|服装原图|模特原图", l["path"])]
        if _rast:
            _h = dict(_rast[0])
            _h["soCanvas"] = "%dx%d" % (int(spec["canvas"][0]), int(spec["canvas"][1]))
            roles["hero"] = _h
            roles["_hero_raster"] = True
            # 2026-12-20：M86 还有 `左上角修补` / `右下角修补` 两个 pixel 层（母版示例图上的
            # 补丁块）—— 换素材后变成白块压在成品上，一并隐藏。
            roles["_hero_raster_layers"] = [x["path"] for x in _rast] + [
                l["path"] for l in (spec.get("layers") or [])
                if str(l.get("kind")) == "NORMAL" and "修补" in str(l.get("path") or "")]
            print("   ! 母版主图 SO 已栅格化 → 照片改由「新建智能对象」承载，原图层稍后隐藏")
    if not roles.get("hero"):
        # 2026-12-21（1000279 M78/M77 不出图根因之一）：M78 主图是 pixel「已选 (2)」（bbox 超出
        # 画布左缘）、M77 是 SO「已选」—— 层名既不带「主图/主商品」，也不是 keyword 命中 →
        # hero 空 → 不换素材、不加 01T。兜底：**面积最大的非背景/火焰/文案层**当 hero
        # （SO → 正常 replace；像素 → `_hero_raster` 新建 01T）。
        _skip = re.compile(
            r"背景|底色|白底|火焰|火球|sku|文案|标题|说明|规范|字体|修补|小图|图标|logo|边框|蒙版|圆窗")
        _cw, _ch = float(spec["canvas"][0]), float(spec["canvas"][1])
        _cands = []
        for _l in (spec.get("layers") or []):
            _k = str(_l.get("kind") or "")
            if _k not in ("NORMAL", "SMARTOBJECT"):
                continue
            _p = str(_l.get("path") or "")
            if _skip.search(_p) or "sku火焰加绒" in _p or "制作规范" in _p:
                continue
            _b = _l.get("bounds") or [0, 0, 0, 0]
            _w, _h = float(_b[2]) - float(_b[0]), float(_b[3]) - float(_b[1])
            if _w <= 8 or _h <= 8:
                continue
            _area = (max(0.0, min(_w, _cw)) * max(0.0, min(_h, _ch))) / (_cw * _ch)
            if _area < 0.25:
                continue
            _cands.append((_area, _k, _l))
        if _cands:
            _cands.sort(key=lambda x: -x[0])
            _area, _k, _l = _cands[0]
            _hp = str(_l.get("path") or "")
            if _k == "SMARTOBJECT":
                roles["hero"] = _l
                print("   ! 兜底主商品层（面积 %.0f%%·SO）：%s" % (_area * 100, _hp))
            else:
                _h = dict(_l)
                _h["soCanvas"] = "%dx%d" % (int(spec["canvas"][0]), int(spec["canvas"][1]))
                roles["hero"] = _h
                roles["_hero_raster"] = True
                roles["_hero_raster_layers"] = [_hp] + [
                    l["path"] for l in (spec.get("layers") or [])
                    if str(l.get("kind")) == "NORMAL" and "修补" in str(l.get("path") or "")]
                print("   ! 兜底主商品层（面积 %.0f%%·像素，新建 01T 承载）：%s" % (_area * 100, _hp))
    hero_rec = roles.get("hero")

    if roles.get("_hero_raster"):
        hero_rec = None          # 普通图层不能 replace_smart；照片走 hero_original 新建 SO
    bg_rec = roles.get("background")
    pile_rec = roles.get("pile")
    aux_recs = roles.get("aux", [])
    # T16（上衣规则，2026-12-04 落地）：小图素材少于模板槽位 → **隐藏多余槽位**，
    # 不许残留母版自带的示例图（S03_5503 曾出现「别人的黑色立领外套」）。
    # 只对上衣（主图1 = S 系列）生效，裤子侧不动，避免历史单重出变样。
    if str(job.get("master") or "").upper().startswith("S"):
        _an16 = len(job.get("aux") or [])
        if _an16 < len(aux_recs):
            job.setdefault("hide_layers", [])
            for _r16 in aux_recs[_an16:]:
                _p16 = _r16.get("path")
                if _p16 and _p16 not in job["hide_layers"]:
                    job["hide_layers"].append(_p16)
            print("   T16 小图槽位 %d / 素材 %d → 隐藏多余槽位 %d 个"
                  % (len(aux_recs), _an16, len(aux_recs) - _an16))

    # E217（2026-12-04 扩充：上衣空模板 S18）：只替换底图层 —— 不做合成/背景/小图预处理。
    # 否则 `00_白色背景` 会被合成图顶掉，空模板自带的纯白底就没了。
    # 2026-12-11 厅长（1000157 主图1）：**pad_lr 例外** —— 空模板也要合成，
    # 因为「上下贴边 + 左右补背景」就是要用素材边缘列顶掉母版的纯白底。
    if job.get("center_only") and str((job.get("composite") or {}).get("fit") or "") != "pad_lr":
        print("   空模板：跳过合成/背景/小图预处理（只替换底图层）")
        return {}, roles

    # ---- 素材按**交付分辨率**生成（2026-10-27 用户：图不要先压小再放进去）----
    # 交付画布比母版画布大时（M38/M01 等 800 → 1200），旧做法先在 800 合成，
    # 再由 PS 把整画布放大 1.5 倍 = 降采样后又插值，细节损失约 45%（实测梯度能量 4.70 vs 8.46）。
    # 现在按 交付尺寸 × K 生成素材，只重采样一次（4750 → 1200）；
    # 版式不受影响：pipeline 随后的 align() 会把内容缩回原来的母版窗口/槽位框，
    # 而智能对象内部保留的是高分辨率像素。
    CW0, CH0 = [int(v) for v in spec["canvas"]]
    K = 1.0
    if job.get("canvas"):
        try:
            K = max(1.0, float(job["canvas"][0]) / float(CW0))
        except (TypeError, ValueError, ZeroDivisionError):
            K = 1.0

    def cvsize(rec):
        s = rec.get("soCanvas")
        if not s:
            # E85（2026-10-27 · M69 空模板实测）：spec 抽内嵌画布时会报
            # 「命令"选择"当前不可用」，soCanvas 缺失 → 原来直接抛错整步失败。
            # 退到 corners（内嵌四角，未缩放时等于画布）→ 再退 bounds。
            c = str(rec.get("corners") or "")
            try:
                v = [float(x) for x in c.split(",")]
                w = int(round(v[2] - v[0]))
                h = int(round(v[5] - v[1]))
            except Exception:  # noqa: BLE001
                b = rec.get("bounds") or [0, 0, 0, 0]
                w, h = int(round(b[2] - b[0])), int(round(b[3] - b[1]))
            w, h = max(1, w), max(1, h)
            print("   ! %s 缺 soCanvas，按内嵌四角 %dx%d 处理" % (rec.get("path"), w, h))
            return max(1, int(round(w * K))), max(1, int(round(h * K)))
        w, h = s.split("x")
        return max(1, int(round(int(w) * K))), max(1, int(round(int(h) * K)))

    # ---- composite 模式（用户指定工序：等比铺满 + 平移 + 印章补边）----
    comp_cfg = job.get("composite")
    if comp_cfg:
        # 合成分辨率 = 交付尺寸（K=1 时就是母版画布，行为与旧版完全一致）
        CW, CH = int(round(CW0 * K)), int(round(CH0 * K))
        if K != 1.0:
            comp_cfg = dict(comp_cfg)
            # 2026-11-23（217 主图4「多一只脚」）：shift_x/shift_y 是 suite 按**成品画布**
            # （例如 1200）算出来的像素值，合成时不能再乘 K（母版→成品倍率）。
            # 再乘一次会让右移量从 242 变成 363，左侧镜像条带扫到鞋，复制出假脚。
            # 只缩放以母版坐标记录的偏移/取样点。
            for kk in ("off_x", "off_y", "mirror_src"):
                if comp_cfg.get(kk):
                    comp_cfg[kk] = float(comp_cfg[kk]) * K
            # E281（2026-12-21 1000282 主图1 放大）：suite 在 12-10（1000122）已按
            # `_Kb = job.canvas[0] / spec.canvas[0]` 把 flat box 换算成交付坐标
            # （800 母版 → 1200 画布：513×800 → 769.5×1200）。这里**不能再乘一次 K**
            # （曾把 box 变成 1154×1800：素材放 754×1800 超出 1200 画布被裁头裁脚，
            # 随后「按内容框 0..800 裁切再放大到 1200」→ 整张放大 1.5 倍）。
            # 只保留 off_x / off_y / mirror_src 这类母版坐标偏移的换算。
        _pre = str(comp_cfg.get("precomposed") or "")
        if _pre and os.path.exists(_pre):
            # 2026-12-20（238 长图 50px 口径）：suite 已按服装左右边距预合成整幅 → 直接用，
            # composite["src"] 仍是原素材，量测/验收不受影响。
            comp = Image.open(_pre).convert("RGB")
            if comp.size != (int(CW), int(CH)):
                comp = comp.resize((int(CW), int(CH)), _lanczos())
            print("   composite 预合成图直用：%s（%dx%d）" % (os.path.basename(_pre), CW, CH))
        else:
            comp = build_composite(comp_cfg, int(CW), int(CH))
        out["composite"] = comp
        # hero_full 会在 cfg 里回写 shift_y（文字避让上移量）→ 同步回 job，主流程才读得到
        for _kk in ("shift_x", "shift_y"):
            if _kk in comp_cfg and isinstance(job.get("composite"), dict):
                job["composite"][_kk] = comp_cfg[_kk]
        for tag, rec in (("hero", hero_rec), ("background", bg_rec)):
            if not rec:
                continue
            tw, th = cvsize(rec)
            # 主商品窗口不占满画布的母版（M02：hero 只占左侧 480/800）：
            # 背景层若也灌整张 composite，右半会露出商品，把右侧文案区压住 →
            # 用 composite 最右一列横向铺满，得到与画面同色的纯背景
            if tag == "background" and comp_cfg.get("bg_mode") == "edge":
                edge = comp.crop((CW - 1, 0, CW, CH)).resize((CW, CH), Image.NEAREST)
                out[tag] = _cover(edge, tw, th)
                print("   %-10s <- composite 右缘列铺满（主商品窗口外的区域保持纯背景）" % tag)
                continue
            usef, f = _use_frame(rec, CW0, CH0)          # 内容框是**母版坐标**，裁切要 ×K
            if usef:
                # 内容框与内嵌画布同比例：按框裁切后等比缩放（M02 hero 480x800 之类）
                crop = comp.crop((int(round(f[0] * K)), int(round(f[1] * K)),
                                  int(round(f[2] * K)), int(round(f[3] * K))))
                out[tag] = crop.resize((tw, th), _lanczos())
                print("   %-10s <- composite 按内容框 %s 裁切 -> %dx%d（等比，无变形）"
                      % (tag, [round(v) for v in f], tw, th))
            else:
                # 2026-12-07 厅长「重出的还是被拉伸」：composite 是**画幅比例**（如 3:4 的 750×1000），
                # SO 内层画布可能是**方形**（S18_3比4 = 1220×1220）→ 直接 resize 就是非等比拉伸。
                # 改成等比 cover 到内层尺寸（只缩放 + 裁切，比例不变）。
                out[tag] = _cover(comp, tw, th)
                print("   %-10s <- composite 等比 cover 到 SO 画布 %dx%d（不拉伸，超出裁切）"
                      % (tag, tw, th))
        # 绒面 / 小图照旧
        pile = job.get("pile")
        if pile and pile.get("src") and pile_rec:
            tw, th = cvsize(pile_rec)
            im = Image.open(pile["src"]).convert("RGB")
            out["pile"] = _cover(im, tw, th)
            print("   pile 绒毛: %s -> %dx%d 等比铺满"
                  % (os.path.basename(pile["src"]), tw, th))
        # 小图「原图入册」：只在 PIL 里**裁**（保持原生像素，不缩放），
        # 尺寸/取景交给 PS 的自由变换（align_cover），溢出由「固定显示窗口」组蒙版裁。
        # 注：不直接灌整幅原图 —— 每个槽位会因此多背 5–13MB，PSD 轻松破 100MB。
        # E142（2026-11-04 用户规定「小图也需要原图入册」）：job 带 aux_original 时
        # **跳过这里的 PIL 裁切**，改由后面 `fit_original(crop=…)` 把整张原图灌进 SO，
        # 再用自由变换取景 —— 智能对象里保留原始像素，不再有预裁产物。
        if not job.get("aux_original"):
            for i, a in enumerate(job.get("aux", [])):
                if i >= len(aux_recs):
                    break
                tw, th = cvsize(aux_recs[i])          # 目标框尺寸（母版坐标 ×K）
                # E157：圆形小图保留 alpha（.convert("RGB") 会把圆遮罩洗成实底）
                im = Image.open(a["src"])
                if im.mode in ("P", "LA", "PA") or "transparency" in im.info:
                    im = im.convert("RGBA")
                elif im.mode != "RGBA":
                    im = im.convert("RGB")
                out.setdefault("aux", []).append(
                    _native_crop(im, tw, th, a.get("crop"), max_scale=AUX_MAX_SCALE,
                                 anchor=_aux_anchor(a.get("src"))))
        return out, roles

    src = job["hero"]["src"]
    crop = job["hero"].get("crop")
    orig = Image.open(src).convert("RGB")
    OW, OH = orig.size
    if crop:
        cbox = [crop[0] * OW, crop[1] * OH, crop[2] * OW, crop[3] * OH]
    else:
        cbox = [0.0, 0.0, OW, OH]
    cw, chh = cbox[2] - cbox[0], cbox[3] - cbox[1]

    if hero_rec:
        tw, th = cvsize(hero_rec)
        S = max(tw / cw, th / chh)                    # hero cover scale
        RW, RH = int(round(OW * S)), int(round(OH * S))
        full = orig.resize((RW, RH), _lanczos())
        hero_x0 = cbox[0] * S + (cw * S - tw) / 2.0
        hero_y0 = cbox[1] * S + (chh * S - th) / 2.0
        out["hero"] = full.crop((int(round(hero_x0)), int(round(hero_y0)),
                                 int(round(hero_x0)) + tw, int(round(hero_y0)) + th))
        hero_cv = (tw, th)
    else:
        full = orig
        hero_x0 = hero_y0 = 0.0

    if bg_rec:
        bw, bh = cvsize(bg_rec)
        policy = job.get("background", {}).get("policy", "column")
        # 与 hero 的**左/上边缘严格对齐**（不是中心对齐）
        bx0 = hero_x0
        by0 = hero_y0
        over = max(0.0, -bx0) + max(0.0, bx0 + bw - full.width)
        print("   bg 取样: 源渲染 %dx%d, 窗口 x0=%.1f y0=%.1f %dx%d, 需延伸 %.0f%%"
              % (full.width, full.height, bx0, by0, bw, bh, over / bw * 100))
        if over / bw > 0.45:
            print("   ! 延伸比例过高，建议收紧 hero.crop 或改 policy=mirror")
        if job.get("background", {}).get("pure", True):
            out["background"] = build_pure_bg(full, bx0, by0, bw, bh)
        else:
            out["background"] = sample_window(full, bx0, by0, bw, bh, policy)

    # 绒面材质槽位（M06 等）：整张绒毛图等比铺满窗口，不做破坏性裁切（A5）
    pile = job.get("pile")
    if pile and pile.get("src"):
        if not pile_rec:
            print("  ! job 给了 pile 但母版无绒面槽位，忽略")
        else:
            tw, th = cvsize(pile_rec)
            im = Image.open(pile["src"]).convert("RGB")
            out["pile"] = _cover(im, tw, th)
            print("   pile 绒毛: %s -> %dx%d 等比铺满" % (os.path.basename(pile["src"]), tw, th))

    # 小图：原图入册（同上，只裁不缩，交给 run() 在 PS 里变换）
    for i, a in enumerate(job.get("aux", [])):
        if i >= len(aux_recs):
            print("  ! job.aux 数量超过母版小图槽位，多余项忽略")
            break
        tw, th = cvsize(aux_recs[i])
        # E157（2026-11-05）：圆形小图必须保留 alpha —— 原来这里 `.convert("RGB")`
        # 把圆形遮罩洗成实底，成品变回方块。
        im = Image.open(a["src"])
        if im.mode in ("P", "LA", "PA") or "transparency" in im.info:
            im = im.convert("RGBA")
        elif im.mode != "RGBA":
            im = im.convert("RGB")
        out.setdefault("aux", []).append(
            _native_crop(im, tw, th, a.get("crop"), max_scale=AUX_MAX_SCALE,
                         anchor=_aux_anchor(a.get("src"))))
    return out, roles


def _aux_anchor(src):
    """小图裁切锚点 = **裤子**中心的横向比例（0–1）；量不到返回 None（退回几何中心）。

    2026-11-25 厅长「只量裤子、每次重算」：原来读 `ps_bbox.pants_center_ratio`
    （PS 选择主体 + 文件 mtime 缓存），现在直接走 `pants_edges`（现场算，排除上衣/背包）。
    """
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import pants_edges
        from PIL import Image, ImageOps
        m = pants_edges.measure(src, 750, 1000)
        if not m or not m.get("confident"):
            return None
        sw, sh = ImageOps.exif_transpose(Image.open(src)).size
        k = max(750.0 / sw, 1000.0 / sh)
        ws = sw * k
        bx = (750.0 - ws) / 2.0
        c = (float(m["left"]) + float(m["right"])) / 2.0
        return max(0.0, min(1.0, (c - bx) / ws))
    except Exception:  # noqa: BLE001
        return None


def _native_crop(im, tw, th, crop=None, max_scale=4.0, anchor=None):
    """按目标框比例，从素材里裁出**最大**一块（保持原生像素，不缩放）。
    crop 给了归一化框（E70 面料圆图特写）就先按它裁，再在框内取同比例最大区域。
    max_scale：相对目标框的线性余量上限（默认 4×，槽位 158×279 → 632×1116）。
    不封顶的话每个槽位要背 5–13MB，一套图 PSD 直接破百 MB，且肉眼无收益。"""
    W, H = im.size
    if crop:
        x0, y0 = int(crop[0] * W), int(crop[1] * H)
        x1, y1 = int(crop[2] * W), int(crop[3] * H)
        box = (max(0, x0), max(0, y0), min(W, x1), min(H, y1))
    else:
        box = (0, 0, W, H)
    im = im.crop(box)
    w, h = im.size
    want = float(tw) / float(th)
    if w / float(h) > want:                 # 太宽 → 两侧裁
        nw = int(round(h * want))
        if anchor is None:
            x = (w - nw) // 2
        else:
            # 2026-11-21（浅杜/1810 视频图1 第一张小图裁掉左腿、右侧一大片背景）：
            # 按「裤腿中心」定位裁剪窗口，不再按图片几何中心；窗口仍夹在画面内。
            x = int(round(float(anchor) * w - nw / 2.0))
            x = max(0, min(w - nw, x))
        im = im.crop((x, 0, x + nw, h))
    else:                                   # 太高 → 上下裁
        nh = int(round(w / want))
        y = (h - nh) // 2
        im = im.crop((0, y, w, y + nh))
    if max_scale:                      # None = 完全不封顶（PSRUN_ORIG=1）
        cap = int(round(tw * max_scale))
        if im.width > cap:
            nh2 = int(round(im.height * cap / float(im.width)))
            im = im.resize((cap, nh2), _lanczos())
    return im


def _cover(im, tw, th):
    W, H = im.size
    s = max(tw / W, th / H)
    nw, nh = int(round(W * s)), int(round(H * s))
    im = im.resize((nw, nh), _lanczos())
    x0, y0 = (nw - tw) // 2, (nh - th) // 2
    return im.crop((x0, y0, x0 + tw, y0 + th))


# ---------------------------------------------------------------- 角色推断

# 固定装饰槽位：虽是智能对象，但属于版式固定组件，**不参与 aux 配对**
# M04「棉花材质卡」= 固定棉花装饰卡（用户 2026-10-23 明确：棉花是固定组件，
# 两张小图只放下面两个「配色01/配色02」）。不排除它的后果：
# 1) 它占掉一张素材，2) 它的替换静默失效（组内 SO、上面压白卡），
# 3) 三个比例的槽位坐标不同（2比3 里棉花卡 x=55 而配色格 x=54）→ 同一份素材在不同比例错位。
# 原图入册的像素余量上限（相对**交付宽度**）。母版 800 → 交付 1200 时：
#   2.5 → 原图最多置入 3000px（PSD 约 40MB，画质已远超肉眼需求）
#   99  → 完全原图（4750² 时 PSD 会到 80MB+，因为 PSD 里要存一份 4750² 的显示栅格）
#
# 原图入册（**2026-10-28 用户定为默认口径**，需求90/328 首用后转正）：
#   默认 → 主商品 `01T_` 内嵌 = 素材**原始像素**（不封顶），小图入册也只裁不缩（不封顶）
#   `PSRUN_CAP=1` → 应急回退旧口径（主商品 2.5× 交付宽 / 小图 4× 槽位），只用于 PSD 体积受限的场合
#   代价：主图1 约 41MB、视频图1/2/长图 34–37MB、整套约 480MB（328 实测，用户已确认接受）
#   注：主图2–5 只有 JPG 交付、无 PSD → **不生成原图入册层**（用户 2026-10-28 明确）
_ORIG_ENV = str(os.environ.get("PSRUN_ORIG", "")).strip().lower() in ("1", "true", "yes", "on")
_CAP_ENV = str(os.environ.get("PSRUN_CAP", "")).strip().lower() in ("1", "true", "yes", "on")
ORIGINAL_PIXELS = _ORIG_ENV or not _CAP_ENV
HERO_MAX_SCALE = 99 if ORIGINAL_PIXELS else 2.5      # 99 ≈ 不封顶（源图小于 99×交付宽）
AUX_MAX_SCALE = None if ORIGINAL_PIXELS else 4.0     # None = 小图也不封顶

FIXED_AUX = ("棉花",)


# 2026-12-04 厅长：「M04 模板中只有 2 张小图素材是需要替换的，最上面的那一张棉花图片是固定的。」
# 键 = 母版基名（去 `_1比1/_3比4/_2比3`），值 = 层名/路径里能唯一命中的片段。
# 命中的槽位**不参与 aux 替换**（也不算槽位数，不会触发 E141/T16 的「缺槽位」警告）。
AUX_FIXED_SLOTS = {
    "M04": ("小图组件3",),          # 最上面那张棉花图（母版自带，固定不动）
}


def guess_roles(spec):
    roles = {"aux": []}
    for rec in spec["smart_objects"]:
        full = rec["path"]
        nm = full.split("/")[-1]
        if "原图参考" in nm or "仅供隐藏" in nm:
            continue
        # 2026-12-04（1000019 主图2 / S09）：`02_组件_…` 组是**模板自带的装饰组件**
        # （S09 的「红色温度仪表」底板 `面料与装饰底图_双击替换` + `白色火焰_独立图案`）。
        # 名字里带「面料/装饰/火焰」→ 会被下面的规则误判成小图槽或火焰件，
        # 结果底板被当小图替换/或因「没有小图素材」被隐藏、白火焰被当火焰件关掉 →
        # 成品右上角组件整块消失（只剩 +°C 文字）。整组跳过，原样保留。
        if re.search(r"(^|/)02_组件", full):
            continue
        # E118（2026-11-02 6323 事故）：火焰组件整组不参与角色分配。
        # 组里也有「绒毛圆窗_…_双击替换」这种 SO，末段不含「火焰」二字，
        # 一旦改用全路径匹配就会被误当成小图槽。
        if "sku火焰加绒" in full or "火焰" in full:
            if "火焰" in nm:
                roles["flame"] = rec
            continue
        if ("主商品" in nm or "商品主图" in nm or "主图像" in nm
                or "大图素材" in nm
                # 2026-12-13（171 M87）：主商品层叫「主图_大图_双击替换」，
                # 旧判据一条都不命中 → hero 缺失 → 底图整张不换，成品留母版示例裤。
                or "大图" in nm):
            # 2026-11-05（M70/M73 新母版族）：主商品 SO 改名成
            # `01_主图像与背景（嵌入智能对象）` —— 旧判据只认「主商品/商品主图」，
            # 它带「背景」二字 → 被错判成 background，hero 缺失（需求120 空跑过一次：
            # 主图1/视频图1/视频图2/长图 全部替换不到，成品会留母版示例裤）。
            roles["hero"] = rec
        elif "摄影背景" in nm or "背景" in nm:
            roles["background"] = rec
        elif "绒面" in nm or "绒毛" in nm:
            # 2026-12-21（1000279）：M81 的「绒毛面料圆窗_双击替换」在 `02_辅图与绒毛_独立固定窗口` 里，
            # 是**素材小图槽**（填主图3-小图.jpg）→ aux，否则被 pile 抢走、aux 空 → 成品留母版示例绒。
            # 2026-12-24 厅长：M78 的「绒毛-替换图片」小图框和其它小图框一样，也是换素材小图
            # （主图N-小图）→ 归 aux（不再当绒毛库 pile 槽；否则上传格不显示、主图2–5 走 pile 兜底）。
            if re.search(r"配色|小图|小框|细节|辅助图|面料|圆图|圆窗|辅图|替换图片", full):
                roles["aux"].append(rec)
            else:
                roles["pile"] = rec
        elif any(k in nm for k in FIXED_AUX):
            continue                            # 固定装饰卡（棉花卡）不替换
        elif re.search(r"配色|小图|小框|细节图|细节|圆形细节|辅助图|面料|圆图|穿搭侧面|特写", full):
            # 2026-12-13（171 M87）：小图槽叫「小框1_素材_双击替换」→ 加「小框」判据，
            # 否则 aux 为空、两个小框留白（成品里两个空黑框）。
            # 2026-10-22 需求40（E54）：新版母版的小图槽位命名不止「配色/小图」——
            # M10 叫「辅助图01_背面_图片_双击替换」、M12 叫「面料圆图_图片_双击替换」，
            # 旧正则一条都不命中 → aux 列表为空 → 替换被静默跳过，成品残留**母版旧商品**
            # （9913 主图1/视频图1/长图的小图成了黑色牛仔裤背面，与主商品完全不同）。
            # E118（2026-11-02 6323）：M58/M59 的小图叫 `02_配色与面料…/穿搭侧面01_图片_双击替换`，
            # 末段名字里**没有**任何关键词，只有父组带「配色」→ 改为匹配**完整路径**。
            roles["aux"].append(rec)
    roles["aux"].sort(key=lambda r: (r["bounds"][0], r["bounds"][1]))
    # 2026-12-23 厅长（M15 怎么有 3 个小图上传框）：M15 三个比例母版里 `小图组件1/小图素材1`
    # 位于右下火焰组（93_火焰加绒_4）覆盖区、不在任何可见小图边框内 —— 模板图实际只有 2 个小图框
    # （小图组件3=左、小图组件2=右）。该槽不参与 aux：否则上传格多 1 个、引擎还会把小图2 填进
    # 看不见的槽（右框错位）。只对 M15 生效，其它模板不动。
    try:
        _mb = os.path.splitext(os.path.basename(str(spec.get("master") or "")))[0]
        _mb = _mb.split("_")[0].strip().upper()
        if _mb == "M15":
            roles["aux"] = [r for r in roles["aux"]
                            if "小图组件1/小图素材1" not in str(r.get("path") or "")]
    except Exception:  # noqa: BLE001
        pass
    # 固定小图槽位（AUX_FIXED_SLOTS）：母版自带的固定图，**不参与替换**，也不算槽位数。
    try:
        _bn = os.path.splitext(os.path.basename(str(spec.get("master") or "")))[0]
        _bn = _bn.split("_")[0].strip().upper()
        _fx = AUX_FIXED_SLOTS.get(_bn) or ()
        if _fx:
            _keep = []
            for _r in roles["aux"]:
                _p = str(_r.get("path") or "")
                if any(k in _p for k in _fx):
                    print("   固定小图槽位：%s（母版自带，不替换）" % _p)
                    continue
                _keep.append(_r)
            roles["aux"] = _keep
    except Exception:  # noqa: BLE001
        pass
    # E217（2026-11-26 厅长）：M69 空模板专用 —— 主商品层**固定叫 `2`**。
    # 2026-11-13 母版加进了 4 组隐藏 sku火焰加绒（10 个 SO），11-24 重抽规格后它们也进了 spec，
    # 于是下面「唯一 SO」的兜底条件失效（11 ≠ 1）→ hero=None → 底图整张没换，
    # 成品留着母版自带模特（需求5 / 5005 事故）。这里先按层名锚定，不依赖 SO 个数。
    if "hero" not in roles:
        for _r in spec.get("smart_objects") or []:
            if str(_r.get("path") or "").split("/")[-1].strip() == "2":
                roles["hero"] = _r
                print("   空模板：主商品层锚定「2」（E217）")
                break
    # E85（2026-10-27）：空模板兜底（仅在真·唯一 SO 时生效，保留给其它空模板）
    if "hero" not in roles and "background" not in roles and not roles["aux"]:
        cands = [r for r in spec["smart_objects"]
                 if not any(k in r["path"] for k in ("原图参考", "仅供隐藏"))]
        if len(cands) == 1:
            roles["hero"] = cands[0]
    return roles


# ---------------------------------------------------------------- PS 操作

def corners_of(ps, key):
    r = ps.transform_xy(key, dx=0, dy=0)
    c = (r.get("smartAfter") or {}).get("corners")
    if not c:
        return None
    return (c["topLeft"], c["topRight"], c["bottomRight"], c["bottomLeft"])


def align(ps, key, box, iters=8, tol=0.8, log=False):
    """按内容四角对齐到 box（窗口/蒙版类 SO 也适用）"""
    tw, th = box[2] - box[0], box[3] - box[1]
    for i in range(iters):
        c = corners_of(ps, key)
        if c is None:
            return None
        tl, tr, br, bl = c
        w, h = tr[0] - tl[0], bl[1] - tl[1]
        px, py = tw / w * 100.0, th / h * 100.0
        if abs(px - 100) > 0.05 or abs(py - 100) > 0.05:
            ps.transform_xy(key, percent_x=px, percent_y=py)
        c2 = corners_of(ps, key)
        dx, dy = box[0] - c2[0][0], box[1] - c2[0][1]
        if abs(dx) < tol and abs(dy) < tol:
            break
        ps.transform_xy(key, dx=dx, dy=dy)
    return corners_of(ps, key)


def align_cover(ps, key, box, iters=4, tol=0.8):
    """等比 **cover** 对齐：内容按统一系数放大到盖满 box（允许溢出），再把内容中心对到 box 中心。
    与 align() 的区别：align() 会把内容两轴分别拉到 box（可能非等比）；cover 只等比放大 + 居中，
    溢出部分交给上层「固定显示窗口」的组蒙版裁剪。"""
    bw, bh = box[2] - box[0], box[3] - box[1]
    for _ in range(iters):
        c = corners_of(ps, key)
        if c is None:
            return None
        tl, tr, br, bl = c
        w, h = tr[0] - tl[0], bl[1] - tl[1]
        if w <= 0 or h <= 0:
            return None
        k = max(bw / w, bh / h) * 100.0
        if abs(k - 100) > 0.05:
            ps.transform_xy(key, percent_x=k, percent_y=k)
            c = corners_of(ps, key)
            if c is None:
                return None
            tl, tr, br, bl = c
        dx = (box[0] + bw / 2.0) - (tl[0] + tr[0]) / 2.0
        dy = (box[1] + bh / 2.0) - (tl[1] + bl[1]) / 2.0
        if abs(dx) < tol and abs(dy) < tol:
            break
        ps.transform_xy(key, dx=dx, dy=dy)
    return corners_of(ps, key)


def fit_original(ps, key, src, crop, box, cover=True):
    """**原图入册**：把原始素材整幅灌进智能对象（不缩放、不重采样），
    再在 PS 里用自由变换把「裁切框 crop（归一化）」等比铺满 box 并对齐中心。
    crop=None 时用整幅。返回 (corners, msg)。"""
    ps.replace_smart(key, src)
    c = corners_of(ps, key)
    if c is None:
        return None, "无四角"
    tl, tr, br, bl = c
    w, h = tr[0] - tl[0], bl[1] - tl[1]
    if w <= 0 or h <= 0:
        return None, "内容尺寸异常"
    rx0, ry0, rx1, ry1 = ((crop[0] * w, crop[1] * h, crop[2] * w, crop[3] * h)
                          if crop else (0.0, 0.0, w, h))
    rw, rh = rx1 - rx0, ry1 - ry0
    if rw <= 0 or rh <= 0:
        return None, "裁切框异常"
    bw, bh = box[2] - box[0], box[3] - box[1]
    k = (max(bw / rw, bh / rh) if cover else min(bw / rw, bh / rh))
    ps.transform_xy(key, percent_x=k * 100.0, percent_y=k * 100.0)
    c = corners_of(ps, key)
    if c is None:
        return None, "缩放后无四角"
    tl = c[0]
    rcx, rcy = (rx0 + rx1) / 2.0 * k, (ry0 + ry1) / 2.0 * k
    dx = (box[0] + bw / 2.0) - (tl[0] + rcx)
    dy = (box[1] + bh / 2.0) - (tl[1] + rcy)
    ps.transform_xy(key, dx=dx, dy=dy)
    return corners_of(ps, key), "原图 %s k=%.3f" % (os.path.basename(src), k)



JSX_HERO_ORIG = r"""
var doc = app.activeDocument;
function findL(root, nm){
  for (var i=0;i<root.layers.length;i++) if (root.layers[i].name == nm) return root.layers[i];
  for (var i=0;i<root.layerSets.length;i++){ var r=findL(root.layerSets[i],nm); if(r) return r; }
  return null;
}
var base = findL(doc, %(base)s);
if (!base) {
  // 2026-12-21（1000279 M77 主图2/视频图2）：前面的 replace_smart 把 SO 层改成了素材名
  // （`已选` → `hero_5000x5000`）→ 按原名找不到。退回找 `hero_*` 层（就是刚替换的主商品 SO）。
  var hitHero = null;
  (function scan(c){ for (var i=0;i<c.layers.length;i++){ var l=c.layers[i];
    if (l.typename=='LayerSet') scan(l);
    else if (!hitHero && String(l.name).indexOf('hero_')===0) hitHero = l; } })(doc);
  base = hitHero;
}
if (!base) { 'ERR:base not found'; } else {
  // 原图另开文档 → 背景层解锁 → 转智能对象 → 跨文档复用到本 PSD。
  // 不用 'Plc '（本机 PS 27 直接报错），也不用 duplicate 现有 SO（复制品与被复制层**共享内容**，
  // 换其中一个的内容会把两个都换掉 —— 实测 01_ 被原图覆盖、窄带兜底丢失）。
  var sdoc = app.open(new File(%(file)s));
  var lay = sdoc.activeLayer;
  try { lay.isBackgroundLayer = false; } catch (e) {}
  executeAction(stringIDToTypeID('newPlacedLayer'), undefined, DialogModes.NO);
  lay = sdoc.activeLayer;
  var dup = lay.duplicate(doc);
  sdoc.close(SaveOptions.DONOTSAVECHANGES);
  app.activeDocument = doc;
  dup.name = %(name)s;
  // 转智能对象时 PS 会把像素打包成内嵌 PSB（3000² 要 27MB）；再「替换内容」成同一个 JPEG，
  // 内嵌体就变回原始 JPEG 文件本身（约 7MB），PSD 体积直接降到三分之一。
  var dp = new ActionDescriptor();
  dp.putPath(charIDToTypeID('null'), new File(%(file)s));
  executeAction(stringIDToTypeID('placedLayerReplaceContents'), dp, DialogModes.NO);
  dup.move(base, ElementPlacement.PLACEBEFORE);     // 落在 01_ 正上方、文案/小图之下
  var b = dup.bounds;
  var w = b[2].as('px') - b[0].as('px'), h = b[3].as('px') - b[1].as('px');
  var k = 0;
  if (%(fit)s == 'contain') { k = Math.min(%(bw)s / w, %(bh)s / h); }
  else { k = Math.max(%(bw)s / w, %(bh)s / h); }
  if (Math.abs(k - 1) > 0.0005) dup.resize(k * 100, k * 100, AnchorPosition.MIDDLECENTER);
  var b2 = dup.bounds;
  var cx = (b2[0].as('px') + b2[2].as('px')) / 2, cy = (b2[1].as('px') + b2[3].as('px')) / 2;
  dup.translate(UnitValue(%(bcx)s - cx - %(dx)s, 'px'), UnitValue(%(bcy)s - cy - %(dy)s, 'px'));
  var b3 = dup.bounds;
  '内容 ' + Math.round(w) + 'x' + Math.round(h) + ' k=' + (Math.round(k*10000)/10000)
    + ' box=' + [Math.round(b3[0].as('px')), Math.round(b3[1].as('px')),
                 Math.round(b3[2].as('px')), Math.round(b3[3].as('px'))].join(',');
}
"""


def white_alpha_rgb(src, tag="wa"):
    """把 PNG/WebP 里**透明区（alpha<10）的 RGB 刷成纯白**，alpha 保留。

    2026-12-10 厅长（1000119 主图3/5）：素材本身是干净的羽绒服抠图，但 PNG 的
    透明区 RGB 藏有抠图残留（实测透明区 RGB 均值 219、标准差 74 = 灰色斜条图案）。
    PS 原图入册时会把它露出来，成品服装旁就多出一圈「背景柜子」。
    刷白后：透明区 = 纯白，入册后任何合成方式都不会露残影。

    返回预处理后的临时文件路径；素材没有有效 alpha 时原样返回。
    """
    try:
        import os as _os
        from PIL import Image as _PI
        import numpy as _np
        fp = str(src or "")
        if not fp.lower().endswith((".png", ".webp")):
            return fp
        im = _PI.open(fp)
        if im.mode not in ("RGBA", "LA"):
            return fp
        im = im.convert("RGBA")
        a = _np.array(im)
        m = a[..., 3] < 10
        if not m.any():
            return fp
        # 透明区 RGB 已经够白（均值 ≥250 且几乎无方差）→ 不用重写
        _rgb = a[m][:, :3]
        if float(_rgb.mean()) >= 250 and float(_rgb.std()) <= 3:
            return fp
        a[m] = [255, 255, 255, 0]
        _out = _os.path.join(_os.path.dirname(fp),
                             "_wa_%s.png" % _os.path.splitext(_os.path.basename(fp))[0])
        _PI.fromarray(a, "RGBA").save(_out)
        print("   透明区 RGB 刷白：%s → %s（透明区均值 %.0f、标准差 %.0f）"
              % (_os.path.basename(fp), _os.path.basename(_out),
                 float(_rgb.mean()), float(_rgb.std())))
        return _out
    except Exception:  # noqa: BLE001
        return str(src or "")


def hero_original(ps, base_name, src, box, dx=0.0, dy=0.0,
                  name="01T_主商品_原图（原始像素）", fit="cover"):
    """原图入册（主商品）：复制母版主商品层 → 换成原始素材 → 等比 cover/contain 到 box → 位移。"""
    code = JSX_HERO_ORIG % {
        "base": json.dumps(base_name, ensure_ascii=False),
        "name": json.dumps(name, ensure_ascii=False),
        "file": json.dumps(src.replace("\\", "/"), ensure_ascii=False),
        "fit": json.dumps(str(fit or "cover")),
        "bw": str(float(box[2] - box[0])), "bh": str(float(box[3] - box[1])),
        "bcx": str((box[0] + box[2]) / 2.0), "bcy": str((box[1] + box[3]) / 2.0),
        "dx": str(float(dx)), "dy": str(float(dy)),
    }
    return ps.run_jsx(code).get("result")


JSX_WHITE_BOTTOM = r"""
var doc = app.activeDocument;
var n = 0;
for (var i = 0; i < doc.artLayers.length; i++){
  if (doc.artLayers[i].name === "00B_纯白背景") { doc.artLayers[i].remove(); }
}
var L = doc.artLayers.add();
L.name = "00B_纯白背景";
var c = new SolidColor();
c.rgb.red = 255; c.rgb.green = 255; c.rgb.blue = 255;
doc.selection.selectAll();
doc.selection.fill(c);
doc.selection.deselect();
// 2026-12-21（1000279 M78/M77 全白）：`L.move(最底层, PLACEAFTER)` 在 M78/M77 报「内部错误」，
// 旧 try{}catch{} 吞掉 → 00B_纯白背景 留在最顶层，导出整张纯白。改用 PLACEATEND（PS 自己找底），
// 成功则 00B 落在底层之上、其余图层之下；两个都失败才返回 err（调用方打印）。
var _moved = 0;
try { L.move(doc, ElementPlacement.PLACEATEND); _moved = 1; } catch (e1) {
  try { L.move(doc.layers[doc.layers.length - 1], ElementPlacement.PLACEAFTER); _moved = 1; } catch (e2) {}
}
(_moved ? 'ok' : 'ERR:cant-move-bottom');
"""

JSX_CENTER_BOTTOM = r"""
var doc = app.activeDocument;
function findL(root, p){
  var parts = p.split('/');
  var cur = root;
  for (var i=0;i<parts.length;i++){
    var nm = parts[i];
    var found = null;
    for (var j=0;j<cur.layers.length;j++){ if (cur.layers[j].name == nm) { found = cur.layers[j]; break; } }
    if (!found) {
      var sets = cur.layerSets || [];
      for (var k=0;k<sets.length;k++){ if (sets[k].name == nm) { found = sets[k]; break; } }
    }
    if (!found) return null;
    cur = found;
  }
  return cur;
}
var L = findL(doc, %(layer)s);
if (!L) { 'ERR:layer ' + %(layer)s + ' not found'; } else {
  try { L.visible = true; } catch (e) {}
  try { L.allLocked = false; } catch (e) {}
  doc.activeLayer = L;
  var d = new ActionDescriptor();
  d.putPath(charIDToTypeID('null'), new File(%(file)s));
  executeAction(stringIDToTypeID('placedLayerReplaceContents'), d, DialogModes.NO);
  var lyr = doc.activeLayer;
  if (!lyr) lyr = L;
  // 2026-12-04（S18 上衣空模板实测）：**不能用 lyr.bounds 算比例** ——
  // 替换内容后 bounds 仍是旧内容的可见像素框（808×999，刷新也不变），
  // 按它 resize 会把 3000px 素材放大成 3 倍裁切。改读 smartObjectMore.transform
  // （智能对象内容框四角，替换后立即刷新，不受蒙版影响）。
  var pw = 0, ph = 0, cx = 0, cy = 0, got = false;
  try {
    var ref = new ActionReference();
    ref.putEnumerated(charIDToTypeID('Lyr '), charIDToTypeID('Ordn'), charIDToTypeID('Trgt'));
    var more = executeActionGet(ref).getObjectValue(stringIDToTypeID('smartObjectMore'));
    var lst = more.getList(stringIDToTypeID('transform'));
    var v = [];
    for (var ii = 0; ii < lst.count; ii++) { try { v.push(lst.getDouble(ii)); } catch (ee) { v.push(0); } }
    if (v.length >= 8) {
      pw = Math.abs(v[2] - v[0]); ph = Math.abs(v[7] - v[1]);
      cx = (v[0] + v[2]) / 2.0; cy = (v[1] + v[7]) / 2.0;
      got = (pw > 1 && ph > 1);
    }
  } catch (e0) { got = false; }
  if (!got) {
    var b0 = lyr.bounds;
    pw = b0[2].as('px') - b0[0].as('px'); ph = b0[3].as('px') - b0[1].as('px');
    cx = (b0[0].as('px') + b0[2].as('px')) / 2; cy = (b0[1].as('px') + b0[3].as('px')) / 2;
  }
  var k = 0;
  if (%(fit)s == 'contain') { k = Math.min(%(bw)s / pw, %(bh)s / ph); }
  else { k = Math.max(%(bw)s / pw, %(bh)s / ph); }
  if (Math.abs(k - 1) > 0.0005) lyr.resize(k * 100, k * 100, AnchorPosition.MIDDLECENTER);
  lyr.translate(UnitValue(%(bcx)s - cx, 'px'), UnitValue(%(bcy)s - cy, 'px'));
  '层「' + lyr.name + '」k=' + (Math.round(k*10000)/10000)
    + ' 原框=' + Math.round(pw) + 'x' + Math.round(ph)
    + ' 中心=' + Math.round(cx) + ',' + Math.round(cy)
    + ' target=' + Math.round(%(bw)s) + 'x' + Math.round(%(bh)s);
}
"""


def replace_center_bottom(ps, layer, src, box, fit="cover"):
    """E217（2026-11-26 厅长）：空模板（M69 裤子 / S18 上衣）—— **只替换底图层**。

    母版里那一层就是整张底图（占满画布），按「原图入册 + 等比 + 居中」换掉内容即可：
      · 不动其它任何层（不新建 01T、不碰小图/文案/火焰）；
      · `fit="cover"`：等比放大到盖满，多出来的边由画布裁掉（M69 口径）；
      · `fit="contain"`：等比缩到完整放进画布、不裁切（S18 主图1，T24「原图入册不裁切」）；
      · 同一段 JSX 里完成替换+变换，避免 PS 替换后把层名改成素材名导致找不到层。
    """
    code = JSX_CENTER_BOTTOM % {
        "layer": json.dumps(layer, ensure_ascii=False),
        "file": json.dumps(src.replace("\\", "/"), ensure_ascii=False),
        "fit": json.dumps(str(fit or "cover")),
        "bw": str(float(box[2] - box[0])), "bh": str(float(box[3] - box[1])),
        "bcx": str((box[0] + box[2]) / 2.0), "bcy": str((box[1] + box[3]) / 2.0),
    }
    return ps.run_jsx(code).get("result")


def read_text_layers(ps, spec, exclude_note=True):
    """读回全部文字层当前内容"""
    JSX = r"""
function esc(s){ return String(s).replace(/\|/g,'\\|').replace(/\n/g,'<LF>'); }
var out=[];
function walk(root,prefix){
  for (var i=0;i<root.layers.length;i++){
    var L=root.layers[i];
    if (String(L.kind)=='LayerKind.TEXT'){
      out.push(esc(prefix+L.name)+'|text='+esc(L.textItem.contents)
        +'||font='+esc(L.textItem.font)
        +'||size='+(Math.round(L.textItem.size.as('pt')*100)/100));
    }
  }
  for (var j=0;j<root.layerSets.length;j++){
    var S=root.layerSets[j];
    walk(S, prefix+S.name+'/');
  }
}
walk(app.activeDocument,'');
out.join('\n');
"""
    raw = ps.run_jsx(JSX)["result"]
    res = {}
    for ln in raw.split("\n"):
        if not ln.strip():
            continue
        f = [x.replace("\\|", "|").replace("<LF>", "\n") for x in re.split(r"(?<!\\)\|", ln)]
        d = {}
        for kv in f[1:]:
            if "=" in kv:
                k, v = kv.split("=", 1)
                d[k.strip().lstrip("|")] = v
        res[f[0]] = d
    return res


# ---------------------------------------------------------------- 文案（§4）

def _conform_title_lines(t, value):
    """2026-12-21 厅长（1000279 M78 主图1）：母版一个标题层内用换行排了大小两行
    （`直筒\\r竹节纹` = 2 字大 + 3 字小），文案不带换行时不能压成一行缩号 ——
    按母版每行字数把文案重新分行（加绒更保暖 → 加绒\\n更保暖），字号/位置沿用母版。"""
    orig = str(t.get("text") or "")
    val = value
    if not isinstance(val, str) or not val.strip():
        return value
    if "\n" in val or "\r" in val:
        return value
    olns = [ln for ln in re.split(r"[\r\n]+", orig) if ln.strip()]
    if len(olns) < 2:
        return value
    caps = [max(1, len(re.sub(r"\s+", "", ln))) for ln in olns]
    chars = re.sub(r"\s+", "", val)
    if not chars:
        return value
    parts, i = [], 0
    for ci, cap in enumerate(caps):
        if i >= len(chars):
            parts.append("")
            continue
        take = chars[i:i + cap] if ci < len(caps) - 1 else chars[i:]
        parts.append(take)
        i += len(take)
    parts = [x for x in parts if x]
    if len(parts) < 2:
        return value
    lead = re.match(r"^[ \t\u3000]*", orig)
    if lead and lead.group(0) and len(olns[0]) - len(olns[0].lstrip()) > 0:
        parts[0] = lead.group(0) + parts[0]
    return "\n".join(parts)


def plan_texts(spec, job):
    """产出 [{path, value, size_pt?, font?}]；漏指定则 raise"""
    # 母版自带的规范说明层不改：老母版叫「注释」，官方比例模板叫
    # 「98_多比例适配规范与字体参数（隐藏）/多比例适配说明_…」，还有「00_制作规范…注释_…」
    # E52（2026-10-22 需求41）：M13/M14 把**正文**英文层命名成「英文说明01/02（可编辑）」，
    # 原来笼统排除「说明」把它们一起跳过 → 成品保留母版英文（B1 漏改）。
    # 只排「使用说明 / 适配说明 / 注释 / 规范」这几类真正的说明层。
    # 2026-11-30 厅长（需求213/26608 主图1 无图）：**空壳文字层**不要求改文案。
    # M12 母版里有一层 `M12文案/M12-文案-连接符`，bounds 全 0（0×0）、文本就是一个空格，
    # 是装饰用的占位层。但 plan_texts 的「除注释层外全部文字都要改」硬校验会把它算进去，
    # 报 `M12文案/M12-文案-连接符 当前=" "` 直接 SystemExit → 主图1/视频图1/长图 全挂，
    # 成品目录里没有 主图1.jpg，列表缩略图就显示「无图」。
    # 判据收紧：宽高都 ≤1px **且** 文本去空白后为空 → 才算空壳，不会放过真正要改的层。
    def _empty_shell(t):
        b = t.get("bounds") or [0, 0, 0, 0]
        try:
            w = float(b[2]) - float(b[0])
            h = float(b[3]) - float(b[1])
        except (TypeError, ValueError, IndexError):
            return False
        return w <= 1 and h <= 1 and not str(t.get("text") or "").strip()

    texts = [t for t in spec["texts"]
             if not any(k in t["path"] for k in ("注释", "规范", "使用说明", "适配说明"))
             and not _empty_shell(t)]

    # ── 2026-11-24：用户手填的「小字」（需求级覆盖）────────────────────────────
    # 数据来自需求行的 small_texts，按**基础编号**取（同一单里 master 可能是
    # M66 / M66_3比4 / M66_2比3 三个值，按 master 直取只有 1:1 生效）。
    # 两种动作：① 改字 → 塞进 by_name 同款优先级（下面第 0 步之后再单独占位）；
    #          ② 隐藏 → 该层不进 texts（否则「全部文字都要改」硬校验会报错）+ 记进
    #             job["hide_layers"] 交给 run() 关图层；底衬层一并关，否则留空壳。
    _base = re.sub(r"_(?:3比4|2比3)$", "", str(job.get("master") or ""))
    _mst = str(job.get("master") or "")
    _allst = job.get("small_texts") or {}
    # 2026-12-04 厅长：文案/隐藏按母版族（M05）共用；**字色按具体图**（M05_3比4 / M05_2比3）
    # 单独存 —— 精确 key 的 color 覆盖 base，避免「改视频图1 的色连主图1 一起改」。
    _usr = {}
    for _k, _v in (_allst.get(_base) or {}).items():
        _usr[_k] = dict(_v) if isinstance(_v, dict) else {"v": _v}
    # 2026-12-22 厅长（1000308 字色不生效）：上衣主图1 前端把字色存在 `<base>_1比1`
    # （master 带比例），而 pipeline 主图1 的 master 就是 base（S02）→ 原来不满足
    # `_mst != _base`，永远读不到 1:1 的字色。这里补读；3比4/2比3 仍各按自己的键（按图隔离）。
    _ckey = _mst if (_mst and _mst != _base) else (_base + "_1比1" if _mst else "")
    if _ckey and _ckey != _base:
        for _k, _v in (_allst.get(_ckey) or {}).items():
            if isinstance(_v, dict) and _v.get("color"):
                _usr.setdefault(_k, {})["color"] = _v["color"]
    _usr_hide = []
    if _usr:
        _skip0 = list(job.get("skip_text_paths") or [])
        for _nm, _cfg in _usr.items():
            if not isinstance(_cfg, dict):
                _cfg = {"v": _cfg}
            if int(_cfg.get("vis", 1)) == 0:
                for _t in spec["texts"]:
                    if _nm in _t["path"]:
                        _skip0.append(_t["path"])
                        _usr_hide.append(_t["path"])
                _usr_hide += [b for b in (_cfg.get("hide_back") or []) if b]
        job["skip_text_paths"] = _skip0
        if _usr_hide:
            job["hide_layers"] = list(job.get("hide_layers") or []) + _usr_hide
            print("   ★ 小字隐藏 [%s] %s" % (job.get("master"), "、".join(
                x.split("/")[-1] for x in _usr_hide)))

    # 2026-10-28（用户指出 208 火焰「加绒 加厚」被擅自打开）：火焰组件组内的层**一律不碰** ——
    # 不下发 set_text（不改字/字体/字距），也不做 fit/居中，显隐完全保持母版。
    # 组路径由 suite 传（job["skip_text_paths"]，如 ["sku火焰加绒-1".."-4"]）。
    _skip = [s for s in (job.get("skip_text_paths") or []) if s]
    if _skip:
        texts = [t for t in texts if not any(s in t["path"] for s in _skip)]
    plan, taken = [], set()
    T = job.get("texts", {})

    # 0) by_name 显式指定优先
    # 2026-12-10（127 主图1「休闲老钱风」出成「休闲钱风」）：原来按 **子串** 匹配
    # （`k in path`），短键会抢长键 —— 「标题02」先吃到「标题02_工装裤（可编辑）」层，
    # 写进「钱风」并把层标成 taken，随后正确的「标题02_工装裤（可编辑）」键再也进不去。
    # 改：**长键优先**（`标题02_工装裤（可编辑）` 先占位），短键随后只匹配剩下的层。
    for k, v in sorted((T.get("by_name") or {}).items(), key=lambda kv: -len(kv[0])):
        for t in texts:
            if k not in t["path"] or t["path"] in taken:
                continue
            rec = {"path": t["path"]}
            if isinstance(v, dict):
                rec.update(v)
                rec.setdefault("value", v.get("text"))
            else:
                rec["value"] = v
            rec["value"] = _conform_title_lines(t, rec.get("value"))
            nfr = _free_extend_chars(job.get("master"), t["path"].split("/")[-1])
            if nfr:
                # fit_w = 母版字号 × N 字：<=N 字不触发缩号（点文字右延），>N 字等比缩到 N 字宽
                rec["fit_w"] = round(float(t.get("size") or 40) * nfr, 1)
                rec["fit_h"] = None
            lim = _fit_limits(t)
            for lk, lv in lim.items():
                rec.setdefault(lk, lv)
            # E163（2026-11-06 需求130）：飞书「主标题：加绒针织」整串替换「零束缚」3 字槽时，
            # 4 字点文字会向左延伸；竖版人物让位被 E161 夹住，标题左缘会被背包压住。
            # 竖版（3比4/2比3）一律收进**母版标题宽度**（等比缩字号、不折行、不裁字）；
            # 1比1 主图留 1.18 倍容差，保持主标题视觉不小于副标题。
            if "主标题" in str(k) and str(job.get("master") or "").endswith(("3比4", "2比3")):
                _tb = t.get("bounds") or [0, 0, 0, 0]
                if _tb[2] > _tb[0]:
                    rec["fit_w"] = round(float(_tb[2] - _tb[0]), 1)
            plan.append(rec)
            taken.add(t["path"])

    # 1) headline -> 未被显式占用的「标题NN」
    heads = [t for t in texts
             if re.search(r"标题\s*\d+", t["path"].split("/")[-1])
             and t["path"] not in taken]
    heads, _ordered = _order_heads(heads, _base)
    hl = T.get("headline", "")
    if heads:
        plan += _assign_headline(heads, hl, ordered=_ordered)

    # 2) english -> 名字含「英文」且未被显式占用
    eng = [t for t in texts
           if "英文" in t["path"].split("/")[-1] and t["path"] not in taken]
    eng.sort(key=lambda t: _eng_rank(t))
    vals = T.get("english", [])
    if eng:
        if len(vals) < len(eng):
            raise SystemExit(
                "英文槽位 %d 个，job 只给了 %d 条 —— 按 §4 必须生成足量英文，不得沿用母版旧串。\n  槽位：%s"
                % (len(eng), len(vals), [t["path"].split("/")[-1] for t in eng]))
        for i, t in enumerate(eng):
            rec = {"path": t["path"], "value": vals[i]}
            rec.update(_fit_limits(t))
            plan.append(rec)

    covered = set()
    for p in plan:
        if p.get("path"):                    # clone 项只有 clone_from，没有 path
            covered.add(p["path"])
    remaining = [t for t in texts if t["path"] not in covered]

    if remaining:
        raise SystemExit(
            "以下文字层未指定新文案（§4：除注释层外全部文字都要改）：\n  "
            + "\n  ".join("%s  当前=\"%s\""
                          % (t["path"], str(t.get("text", "")).replace("\n", "\\n"))
                          for t in remaining))
    # E60：胶囊类小底衬的配对（母版里完整包住该文字层的最小「胶囊」形状）
    for rec in plan:
        if rec.get("value") in (None, ""):
            continue
        bf = capsule_for(spec, rec["path"])
        if bf:
            rec.setdefault("box_fit", bf)

    # 1) 用户手填小字：**最后写赢**。放这里是因为 suite 的 eng_fill / bind_new_master 会把
    #    每一层都填进 by_name，第 0 步就把 taken 占满了 —— 只有在 plan 出齐之后改值才可靠。
    if _usr:
        for _nm, _cfg in _usr.items():
            if not isinstance(_cfg, dict):
                _cfg = {"v": _cfg}
            if int(_cfg.get("vis", 1)) == 0:
                continue                      # 已隐藏，不写文案
            _v = str(_cfg.get("v") or "")
            # 2026-12-03 厅长：人工指定字色（6 位 hex）。与文案**解耦** ——
            # 只改色不改字也要生效；前端按组写同一个 color，所以命中层天然是整组。
            _col = str(_cfg.get("color") or "").strip().lstrip("#").upper()
            if not re.fullmatch(r"[0-9A-F]{6}", _col or ""):
                _col = ""
            if _col:
                _chit = 0
                for rec in plan:
                    if _nm in str(rec.get("path") or ""):
                        rec["color"] = _col
                        _chit += 1
                print("   %s 小字改色 [%s] %s -> #%s（%d 层）"
                      % ("★" if _chit else "!", job.get("master"), _nm, _col, _chit))
            if not _v.strip():
                continue                      # 留空 = 不覆盖文案（但颜色已写）
            _hit = False
            for rec in plan:
                if _nm in str(rec.get("path") or ""):
                    rec["value"] = _v
                    _hit = True
            if not _hit:                      # suite 没给这层赋值 → 自己补一条
                for t in texts:
                    if _nm in t["path"] and t["path"] not in taken:
                        rec = {"path": t["path"], "value": _v}
                        if _col:
                            rec["color"] = _col
                        rec.update(_fit_limits(t))
                        plan.append(rec)
                        taken.add(t["path"])
                        _hit = True
            print("   %s 小字覆盖 [%s] %s -> %r"
                  % ("★" if _hit else "!", job.get("master"), _nm, _v if _hit else "未命中"))
    return plan


def _col_step(col):
    """同列相邻两层的 top 间距；单层时按字高 ×1.12 估"""
    if len(col) >= 2:
        return (col[-1]["bounds"][1] - col[0]["bounds"][1]) / float(len(col) - 1)
    b = col[0]["bounds"]
    return max(1.0, (b[3] - b[1]) * 1.12)


def _assign_vertical(cols, chars):
    """单字竖排母版（M12：标题01_美 / 02_式 / 03_复 / 04_古）

    母版是「每层一个字、两列竖排」，一个层塞多字会被 fit 压小字号（E22）。
    - 字数 ≤ 槽位数：列优先逐字填、字号与位置都不动，空槽隐藏（避免残留母版旧字）
    - 字数 > 槽位数：只把**最后一列**缩号，仍占该列原来那一格（`fit_h` 限高，
      不直接设字号 —— 组缩放模板里字号 setter 会被缩放系数带偏，E13）；
      前面的列字号、位置完全不动（用户 2026-10-20 明确要求）
    """
    cap = sum(len(c) for c in cols)
    if len(chars) <= cap:
        plan, idx = [], 0
        for col in cols:
            take = max(0, min(len(col), len(chars) - idx))
            for j in range(take):
                plan.append({"path": col[j]["path"], "value": chars[idx]})
                idx += 1
        filled = {p["path"] for p in plan}
        for col in cols:
            for t in col:
                if t["path"] not in filled:
                    plan.append({"path": t["path"], "value": None, "hide_if_empty": True})
        return plan

    # 超容量：前面的列照旧逐字填，最后一列吃掉剩下的字并缩号
    plan, idx = [], 0
    for col in cols[:-1]:
        for t in col:
            plan.append({"path": t["path"],
                         "value": chars[idx] if idx < len(chars) else None,
                         "hide_if_empty": True})
            idx += 1
    last = cols[-1]
    rest = chars[idx:]
    n_new = max(len(rest), 1)
    top = float(last[0]["bounds"][1])
    bot = float(last[-1]["bounds"][3])
    zone = bot - top
    step = zone / float(n_new)
    lim_h = round(step * 0.94, 1)          # 每字限高 = 一格高度，字不粘连也不出格
    x = round(sum(float(t["bounds"][0]) for t in last) / float(len(last)), 1)
    for j in range(n_new):
        y = round(top + step * j, 1)
        rec = {"value": rest[j], "fit_h": lim_h, "move_to_y": y, "keep_x": x}
        if j < len(last):
            rec["path"] = last[j]["path"]
        else:
            rec["clone_from"] = last[-1]["path"]
        plan.append(rec)
    return plan


# 厅长 2026-12-03：标题层编号 ≠ 阅读顺序（M16 层号 01休 02式 03美 04闲，实际读「美式休闲」）。
# 填字顺序一律走 `文案层序.json`：表里第 N 个层名吃第 N 个字。表里没有的母版才回落坐标序。
# 依据：00_文档/docs/模板文案-逐套清单.md
LAYER_ORDER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "文案层序.json")


def _layer_order(base):
    try:
        d = json.load(open(LAYER_ORDER_PATH, encoding="utf-8", errors="replace"))
    except Exception:  # noqa: BLE001
        return []
    v = d.get(base) or {}
    return list(v.get("order") or [])


def _norm_leaf(x):
    """层名归一：去「（可编辑）」后缀与空白，便于层序表与 spec 叶名对齐。"""
    return re.sub(r"\s+", "", re.sub(r"（可编辑）$", "", str(x or ""))).strip()


def _order_heads(heads, base):
    """按层序表排 heads；返回 (heads, 是否用表)。表缺项/层名不匹配 → 回落坐标序。"""
    order = _layer_order(base)
    if order:
        idx = {_norm_leaf(n): i for i, n in enumerate(order)}
        miss = [t["path"].split("/")[-1] for t in heads
                if _norm_leaf(t["path"].split("/")[-1]) not in idx]
        if not miss:
            return sorted(heads, key=lambda t: idx[_norm_leaf(t["path"].split("/")[-1])]), True
        print("   ! 层序表 %s 缺层 %s → 回落坐标序" % (base, miss))
    heads.sort(key=lambda t: t["bounds"][1])
    return heads, False


def _split_by_weight(sizes, n):
    """把 n 个字按 sizes 的比例分给各层，保证每层 ≥1、合计 == n。"""
    k, total = len(sizes), float(sum(sizes) or 1)
    raw = [s / total * n for s in sizes]
    take = [max(1, int(r)) for r in raw]
    # 先按小数部分补，再按最长层削，直到合计 == n
    while sum(take) < n:
        i = max(range(k), key=lambda j: (raw[j] - int(raw[j]), sizes[j]))
        take[i] += 1
    while sum(take) > n:
        i = max(range(k), key=lambda j: take[j] if take[j] > 1 else -1)
        if take[i] <= 1:
            break
        take[i] -= 1
    return take


def _assign_headline(heads, hl, ordered=False):
    """把字符串分配到标题层；层数不足时复制补足并自动均分/缩号

    ordered=True：heads 已按 `文案层序.json` 排好，逐层直填，不再按坐标分列
    （M72/M74 是「三行」版式，按列簇会串字）。
    """
    plan = []
    chars = [c for c in list(hl) if not c.isspace()]
    if not chars:
        return plan
    # 整层分块（2026-12-03）：母版层本身就是「整词」（M11 标题01_美式 / 02_工装裤）时，
    # 按每层原字数依次切文案，绝不按 1 字 1 层拆 —— 否则「美式工装裤」会被拆成「美工式工装」。
    # 字数与母版不等时按原字数比例分配（M11 换成 4 字「美式弯刀」→ 1/1/2）。
    sizes = [len(re.sub(r"\s+", "", str(t.get("text") or ""))) for t in heads]
    if heads and any(s > 1 for s in sizes) and len(chars) >= len(heads):
        take = _split_by_weight(sizes, len(chars))
        i = 0
        for t, s in zip(heads, take):
            plan.append({"path": t["path"], "value": "".join(chars[i:i + s]),
                         "size_pt": float(t.get("size", 100))})
            i += s
        return plan
    if ordered and len(chars) <= len(heads):
        for i, t in enumerate(heads):
            plan.append({"path": t["path"], "value": chars[i] if i < len(chars) else None,
                         "hide_if_empty": True,
                         "size_pt": float(t.get("size", 100))})
        return plan
    if ordered:
        print("   ! %s 文案 %d 字 > 标题层 %d 个 → 回落坐标序补层"
              % (heads[0]["path"].split("/")[-1][:3], len(chars), len(heads)))
    cols = _cluster_cols(heads)
    # 单字竖排母版（每层只 1 个字、且分两列以上）→ 列优先逐字填，绝不塞多字
    if len(cols) >= 2 and all(
            len(str(t.get("text") or "").strip()) <= 1 for t in heads):
        return _assign_vertical(cols, chars)
    if len(chars) <= len(heads):
        for i, t in enumerate(heads):
            plan.append({"path": t["path"], "value": chars[i] if i < len(chars) else None,
                         "hide_if_empty": True,
                         "size_pt": float(t.get("size", 100))})
        return plan

    cols = _cluster_cols(heads)
    last = cols[-1]
    extra = len(chars) - len(heads)
    if len(cols) >= 2:
        old_size = float(last[0].get("size", 100))
        size = round(old_size * len(last) / (len(last) + extra), 1)
        old_top, old_bot = last[0]["bounds"][1], last[-1]["bounds"][3]
        n_last = len(last) + extra
        step = size * 1.1
        total = size + step * (n_last - 1)
        y0 = old_top + (old_bot - old_top - total) / 2.0
        x0 = last[0]["bounds"][0]
        start = min(i for i, t in enumerate(heads) if any(t is x for x in last))
        plan = []
        for i, t in enumerate(heads):
            if any(t is x for x in last):
                continue
            plan.append({"path": t["path"], "value": chars[i],
                         "size_pt": float(t.get("size", 100))})
        for j in range(n_last):
            y = round(y0 + step * j, 1)
            if j < len(last):
                plan.append({"path": heads[start + j]["path"], "value": chars[start + j],
                             "size_pt": size, "move_to_y": y, "keep_x": x0})
            else:
                plan.append({"clone_from": last[-1]["path"], "value": chars[start + j],
                             "size_pt": size, "move_to_y": y, "keep_x": x0})
        return plan

    size = round(float(heads[0].get("size", 100)) * len(heads) / len(chars), 1)
    y0 = heads[0]["bounds"][1]
    step = (heads[-1]["bounds"][3] - y0) / len(heads)
    plan = []
    for i, t in enumerate(heads):
        plan.append({"path": t["path"], "value": chars[i], "size_pt": size,
                     "move_to_y": y0 + step * i, "keep_x": heads[0]["bounds"][0]})
    for k in range(len(chars) - len(heads)):
        plan.append({"clone_from": heads[-1]["path"], "value": chars[len(heads) + k],
                     "size_pt": size, "move_to_y": y0 + step * (len(heads) + k),
                     "keep_x": heads[0]["bounds"][0]})
    return plan


# 厅长 2026-11-05：单行标题**允许向右延伸**（点文字不会折行），
# 上限 N 字 —— 不超过 N 字保持母版字号（右延），超过 N 字等比缩到 N 字宽。
# 目前只有 M40 的「青花瓷」层属这类（用户原话：超过 3 个字可以向右延伸，超过 5 个字可以缩小字体）。
TITLE_FREE_EXTEND = {
    ("M40", "文案04"): 5,
}


def _base_master(m):
    """M40_3比4 / M40_2比3 → M40（比例模板与 1:1 共用同一套文案口径）"""
    return re.sub(r"_(?:1比1|3比4|2比3)$", "", str(m or "").strip())


def _free_extend_chars(master, layer_name):
    base = _base_master(master)
    layer_name = str(layer_name or "").split("/")[-1]   # 防呆：传整路径也能匹配
    for (m, k), n in TITLE_FREE_EXTEND.items():
        if m == base and (layer_name == k or layer_name.startswith(k)):
            return n
    return 0


def _fit_limits(t):
    """槽位容差（宽高双向）"""
    b = t["bounds"]
    w, h = b[2] - b[0], b[3] - b[1]
    vert = h > w * 1.6
    if vert:
        return {"fit_w": round(w * 1.18, 1), "fit_h": round(h * 1.10, 1)}
    return {"fit_w": round(w * 1.18, 1), "fit_h": round(h * 1.35, 1)}


def _eng_rank(t):
    nm = t["path"].split("/")[-1]
    m = re.search(r"英文\s*_?\s*(\d+)", nm)
    return (0, int(m.group(1))) if m else (1, 0)


def _cluster_cols(heads, tol=20):
    cols = []
    for t in sorted(heads, key=lambda x: (round(x["bounds"][0]), x["bounds"][1])):
        for c in cols:
            if abs(t["bounds"][0] - c[0]["bounds"][0]) < tol:
                c.append(t)
                break
        else:
            cols.append([t])
    for c in cols:
        c.sort(key=lambda t: t["bounds"][1])
    return cols


JSX_SET_TEXT = r"""
function CH(node, nm){
  var j;
  for (j=0;j<node.layers.length;j++) if (node.layers[j].name==nm) return node.layers[j];
  for (j=0;j<node.layerSets.length;j++) if (node.layerSets[j].name==nm) return node.layerSets[j];
  return null;
}
function RN(root, path){
  var parts = path.split('/'), node = root, i, found;
  for (i=0;i<parts.length;i++){
    found = CH(node, parts[i]);
    if (!found) break;
    node = found;
    if (i === parts.length-1) return node;
  }
  // 回退：母版里某些层名本身含 '/'（如「新舒适/新格调（可编辑）」M54），
  // 直接 split 会多切一层 → 这里从后往前把剩余段拼回一个层名再找
  for (var k=parts.length-1;k>=1;k--){
    var head = parts.slice(0,k), tail = parts.slice(k).join('/');
    var n2 = root, ok = true, i2;
    for (i2=0;i2<head.length;i2++){ n2 = CH(n2, head[i2]); if (!n2){ ok = false; break; } }
    if (ok && n2){ var leaf = CH(n2, tail); if (leaf) return leaf; }
  }
  return null;
}
function wh(L){ var b=L.bounds; return [b[2].as('px')-b[0].as('px'), b[3].as('px')-b[1].as('px')]; }
function amRuns(L){
  // 读该文字层现有 StyleRun：[from,to,pt]
  var out=[];
  try{
    app.activeDocument.activeLayer = L;
    var r=new ActionReference(); r.putEnumerated(charIDToTypeID("Lyr "),charIDToTypeID("Ordn"),charIDToTypeID("Trgt"));
    var desc0=executeActionGet(r);
    var d=desc0.getObjectValue(stringIDToTypeID("textKey"));
    var lst=d.getList(stringIDToTypeID("textStyleRange"));
    for(var i=0;i<lst.count;i++){
      var o=lst.getObjectValue(i);
      var st=o.getObjectValue(stringIDToTypeID("textStyle"));
      var siz=0;
      try{ siz=st.getUnitDoubleValue(stringIDToTypeID("size")); }catch(e0){ siz=st.getDouble(stringIDToTypeID("size")); }
      out.push([o.getInteger(stringIDToTypeID("from")), o.getInteger(stringIDToTypeID("to")), siz]);
    }
  }catch(e){}
  return out;
}
function amSetRangeSize(L, from, to, pt){
  app.activeDocument.activeLayer = L;
  var d=new ActionDescriptor(); var r=new ActionReference();
  r.putEnumerated(stringIDToTypeID("textLayer"),charIDToTypeID("Ordn"),charIDToTypeID("Trgt"));
  d.putReference(charIDToTypeID("null"),r);
  var d2=new ActionDescriptor();
  d2.putInteger(stringIDToTypeID("from"),from); d2.putInteger(stringIDToTypeID("to"),to);
  var st=new ActionDescriptor(); st.putUnitDouble(stringIDToTypeID("size"),charIDToTypeID("#Pnt"),pt);
  var ls=new ActionList(); ls.putObject(stringIDToTypeID("textStyle"),st);
  d2.putList(stringIDToTypeID("textStyle"),ls);
  d.putObject(stringIDToTypeID("to"),stringIDToTypeID("textStyle"),d2);
  executeAction(stringIDToTypeID("set"),d,DialogModes.NO);
}
var doc = app.activeDocument;
var L = RN(doc, %s);
if (!L) { 'ERR:not found' } else {
  doc.activeLayer = L;
  var origName = String(L.name);
  var origFont = String(L.textItem.font);
  var oldRaw = String(L.textItem.contents).replace(/\r\n/g,'\r').replace(/\n/g,'\r');
  var oldRuns = amRuns(L);
  var changed = %s;
  var newVal = %s;
  var sizeVal = %s;
  // 2026-12-21（1000279 M78 标题「加绒 / 更保暖」）：母版同一文字层里两行是两套字号
  // （大行 129.26pt / 小行 93.10pt）。Photoshop 改 contents 会把整层压成单一字号，
  // 再被 fit 缩号（「加绒」变小、位置也偏）。行数/每行字数与母版一致时：复制该文字层，
  // 拆成两个文字层分别放两行（各用母版该行字号；第二行底边对齐母版原标题底边），跳过 fit。
  var preset = null;
  if (changed && oldRuns.length >= 2 && oldRaw.indexOf('\r') >= 0) {
    var newRaw = String(newVal).replace(/\r\n/g,'\r').replace(/\n/g,'\r');
    var oldLns = oldRaw.split('\r'), newLns = newRaw.split('\r');
    var same = (oldLns.length >= 2 && oldLns.length === newLns.length);
    var oldOff = [], acc = 0, ii;
    for (ii=0;ii<oldLns.length;ii++){ oldOff.push(acc); acc += oldLns[ii].length + 1; }
    var szs = [], distinct = {};
    for (ii=0;ii<oldLns.length;ii++){
      var oo = oldOff[ii], hit = null, kk;
      for (kk=0;kk<oldRuns.length;kk++){ if (oo >= oldRuns[kk][0] && oo < oldRuns[kk][1]) { hit = oldRuns[kk][2]; break; } }
      if (hit === null) hit = oldRuns[oldRuns.length-1][2];
      szs.push(hit); distinct[Math.round(hit*100)] = 1;
      if (String(oldLns[ii]).replace(/\s/g,'').length !== String(newLns[ii]).replace(/\s/g,'').length) same = false;
    }
    var nd = 0; for (var kk2 in distinct) if (distinct.hasOwnProperty(kk2)) nd++;
    if (same && nd >= 2 && newLns.length === 2) {
      var oBot = L.bounds[3].as('px');
      // 这类层被自由变换过：DOM 设 161.06pt 实际落库 129.26pt（固定缩放系数）→ 先探一次系数
      var keepSz = L.textItem.size.as('pt'), fac = 1;
      try {
        L.textItem.size = new UnitValue(1000, 'pt');
        var gotSz = L.textItem.size.as('pt');
        L.textItem.size = new UnitValue(keepSz, 'pt');
        if (gotSz > 50) fac = gotSz / 1000.0;
      } catch(e9){}
      if (!(fac > 0.2 && fac < 5)) fac = 1;
      var L2 = L.duplicate();
      doc.activeLayer = L;
      L.textItem.contents = newLns[0];
      // 2026-12-21 厅长：大标题行要更粗 —— 原字体是思源黑体 Bold/Heavy/Black 时用本机装有的
      // SourceHanSansCN-Heavy（SourceHanSansSC-Bold 本机未装，改字后 PS 会退回细的 AdobeHeitiStd）
      if (/SourceHanSans/i.test(origFont) && /(Bold|Heavy|Black)/i.test(origFont)) {
        try { L.textItem.font = 'SourceHanSansCN-Heavy'; } catch(eFT){}
      }
      L.textItem.size = new UnitValue(szs[0] / fac, 'pt');
      try { L.name = origName; } catch(eN1){}
      doc.activeLayer = L2;
      L2.textItem.contents = newLns[1];
      L2.textItem.size = new UnitValue(szs[1] / fac, 'pt');
      // 第二行层用固定后缀命名，改色时 JSX_SET_COLOR 会连同它一起改
      try { L2.name = origName + '__line2'; } catch(eN2){}
      var dy2 = oBot - L2.bounds[3].as('px');
      if (Math.abs(dy2) > 0.4) L2.translate(0, dy2);
      preset = 1;
    }
  }
  if (preset === null) {
    if (changed) { L.textItem.contents = newVal.replace(/\r\n/g,'\r').replace(/\n/g,'\r'); }
    if (sizeVal !== null) { try { L.textItem.size = new UnitValue(%s,'pt'); } catch(e){} }
  }
  var f0 = String(L.textItem.font);
  if (f0.indexOf('JhengHei') >= 0) {
    try {
      if (f0.indexOf('Light')>=0) L.textItem.font='MicrosoftYaHeiLight';
      else if (f0.indexOf('Bold')>=0) L.textItem.font='MicrosoftYaHei-Bold';
      else L.textItem.font='MicrosoftYaHei';
    } catch(e2){}
  }
  var limW = %s, limH = %s, shrink = 0;
  if (preset === null) {
  if (limW !== null || limH !== null) {
    for (var pass = 0; pass < 4; pass++) {
      var d = wh(L);
      var kw = (limW !== null && d[0] > limW && d[0] > 0) ? limW / d[0] : 1;
      var kh = (limH !== null && d[1] > limH && d[1] > 0) ? limH / d[1] : 1;
      var k = Math.min(kw, kh);
      if (k > 0.99) break;
      var cur = L.textItem.size.as('pt');
      var ns = Math.floor(cur * k * 20) / 20;
      if (ns < 4) ns = 4;
      if (ns >= cur - 0.02) break;
      try { L.textItem.size = new UnitValue(ns, 'pt'); } catch(e3) { break; }
      shrink = 1;
    }
    var d3 = wh(L);
    var ow = (limW !== null && limW > 0) ? d3[0] / limW : 1;
    var oh = (limH !== null && limH > 0) ? d3[1] / limH : 1;
    var ov = Math.max(ow, oh);
    if (ov > 1.005) {
      var t0 = L.textItem.tracking;
      var nt = (t0 > 0) ? Math.round(t0 / ov) : Math.round(-(ov - 1) * 600);
      if (nt < -200) nt = -200;
      if (Math.abs(nt - t0) >= 1) {
        try { L.textItem.tracking = nt; shrink = 1; } catch(e4) {}
      }
    }
  }
  }
  var b = L.bounds;
  [f0, String(L.textItem.font), String(L.textItem.contents),
   Math.round(b[0].as('px')*10)/10, Math.round(b[1].as('px')*10)/10,
   Math.round(b[2].as('px')*10)/10, Math.round(b[3].as('px')*10)/10, shrink].join('||');
}
"""


def jsx_set_text(ps, path, text=None, size_pt=None, fit_w=None, fit_h=None):
    def jstr(s):
        return json.dumps(s, ensure_ascii=False) if s is not None else "null"
    code = JSX_SET_TEXT % (jstr(path),
                           "true" if text is not None else "false", jstr(text),
                           jstr(size_pt) if size_pt is not None else "null",
                           jstr(size_pt) if size_pt is not None else "null",
                           jstr(fit_w) if fit_w else "null",
                           jstr(fit_h) if fit_h else "null")
    r = ps.run_jsx(code)
    res = r.get("result")
    if not res or res.startswith("ERR"):
        raise RuntimeError("set_text failed %s: %s" % (path, res))
    p = res.split("||")
    return {"font_before": p[0], "font_after": p[1], "text": p[2],
            "bounds": [float(v) for v in p[3:7]], "shrunk": p[7] == "1"}


JSX_VISIBLE = r"""
function RN(root, path){
  var parts = path.split('/'), node = root, i, j, nm, found;
  for (i=0;i<parts.length;i++){
    nm = parts[i]; found = null;
    for (j=0;j<node.layers.length;j++) if (node.layers[j].name==nm){found=node.layers[j];break;}
    if (!found) for (j=0;j<node.layerSets.length;j++) if (node.layerSets[j].name==nm){found=node.layerSets[j];break;}
    if (!found) return null;
    node = found;
  }
  return node;
}
var L = RN(app.activeDocument, %s);
if (!L) { 'ERR:not found' } else { L.visible = %s; 'ok|' + L.visible; }
"""


def jsx_set_visible(ps, path, vis):
    r = ps.run_jsx(JSX_VISIBLE % (json.dumps(path, ensure_ascii=False),
                                  "true" if vis else "false"))
    return r.get("result")


JSX_SET_COLOR = r"""
function resolveNode(root, path){
  var parts = path.split('/');
  function find(node, i){
    if (i >= parts.length) return node;
    for (var k = parts.length; k > i; k--){
      var nm = parts.slice(i, k).join('/');
      if (nm === '') continue;
      var hit = null, j;
      for (j=0;j<node.layers.length;j++) if (node.layers[j].name==nm){hit=node.layers[j];break;}
      if (!hit) for (j=0;j<node.layerSets.length;j++) if (node.layerSets[j].name==nm){hit=node.layerSets[j];break;}
      if (hit){ var r = find(hit, k); if (r) return r; }
    }
    return null;
  }
  return find(root, 0);
}
var L = resolveNode(app.activeDocument, %s);
if (!L) { 'ERR:not found' } else {
  var c = new SolidColor();
  c.rgb.red = %d; c.rgb.green = %d; c.rgb.blue = %d;
  L.textItem.color = c;
  // 2026-12-21（1000279 M78 标题拆两行）：第二行兄弟层一起改色
  var _sib = String(L.name) + '__line2';
  (function scanN(node){
    for (var i=0;i<node.layers.length;i++){
      var x = node.layers[i];
      if (x.typename == 'LayerSet') { scanN(x); }
      else if (x.name === _sib) { try { x.textItem.color = c; } catch(eC){} }
    }
  })(app.activeDocument);
  'ok';
}
"""


def jsx_set_color(ps, path, hexcolor):
    h = hexcolor.lstrip('#')
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    code = JSX_SET_COLOR % (json.dumps(path, ensure_ascii=False), r, g, b)
    res = ps.run_jsx(code).get("result")
    if not res or res.startswith("ERR"):
        raise RuntimeError("set_color failed %s: %s" % (path, res))
    return res


JSX_SET_BLEND = r"""
function resolveNode(root, path){
  var parts = path.split('/');
  function find(node, i){
    if (i >= parts.length) return node;
    for (var k = parts.length; k > i; k--){
      var nm = parts.slice(i, k).join('/');
      if (nm === '') continue;
      var hit = null, j;
      for (j=0;j<node.layers.length;j++) if (node.layers[j].name==nm){hit=node.layers[j];break;}
      if (!hit) for (j=0;j<node.layerSets.length;j++) if (node.layerSets[j].name==nm){hit=node.layerSets[j];break;}
      if (hit){ var r = find(hit, k); if (r) return r; }
    }
    return null;
  }
  return find(root, 0);
}
var L = resolveNode(app.activeDocument, %s);
if (!L) { 'ERR:not found' } else {
  // 底衬是「近白」而不是纯白（236 左右）→ 先提亮拉对比把底衬推到纯白，再正片叠底，
  // 这样白衬与墙面完全贴合，只留黑色线条（2026-10-26 需求79 实测）
  try { L.adjustBrightnessContrast(20, 45); } catch (e) {}
  L.blendMode = BlendMode.%s;
  'ok';
}
"""


def jsx_set_blend(ps, path, mode="MULTIPLY"):
    """装饰/图标层的白色底衬：设正片叠底后白→透明、黑线保留（修「组件下面有白底」）"""
    return ps.run_jsx(JSX_SET_BLEND % (json.dumps(path, ensure_ascii=False), mode)).get("result")


def fit_into(ps, path, spec, master=None):
    """文字比母版宽 >4% 时按母版宽度 fit（防「超出胶囊/贴边被裁」）——只缩到放得下，不缩字号玩"""
    # 厅长 2026-11-05：自由延展标题（M40「青花瓷」）**不收窄**，否则右延会被压回母版 3 字宽
    if _free_extend_chars(master, str(path).split("/")[-1]):
        return None
    t = {x["path"]: x for x in spec.get("texts", [])}.get(path)
    if not t:
        return None
    tw = t["bounds"][2] - t["bounds"][0]
    r = _measure_row(ps, path)
    if not r or tw <= 0:
        return None
    cur = r["x2"] - r["x1"]
    # 2026-10-26：一律**不收窄、不缩字号**（用户要求字号照母版）；只在日志里提示超宽
    if cur <= tw * 1.02:
        return None
    if cur <= tw * 1.25:
        print("   ! 文字略宽 %-20s %.0f vs 母版 %.0f（未缩号）"
              % (path.split("/")[-1][:20], cur, tw))
        return None
    jsx_set_text(ps, path, None, None, round(tw, 1), None)
    print("   收窄 %-22s 宽 %.1f → 母版 %.1f" % (path.split("/")[-1][:22], cur, tw))
    return {"before": cur, "after": tw}


def label_center_pairs(spec):
    """E105（2026-10-29 用户规定）：**所有标签/小字文案必须相对其底衬（色块/胶囊/底条）水平居中**。

    母版里这类文字层常常是「左对齐塞进一条比文字宽的色块」——母版自己就偏左 6–10px，
    旧逻辑只把文字对到**母版 bbox 中心**，换字后 ink 宽度一变就露馅（2703 主图1、2721 视频图2
    被用户指出「标签没居中」）。这里按几何找「完整包住该文字层的横向条状色块」，居中到它的中心。

    约束（只收「条状底衬」，别把整块卡片/大面板也算进来）：
      · 底衬完整包住文字 bbox（左右各留 2px 容差、上下 3px）；
      · 底衬高度 ≤ 文字高 × 2.2（条状），面积比（底衬/文字）≤ 2.6；
      · 跳过标题、英文、火焰组、注释/说明层。
    """
    shapes = []
    for l in spec.get("layers") or []:
        if l.get("kind") not in ("SOLIDFILL", "SHAPE"):
            continue
        p = l.get("path") or ""
        if "火焰" in p:
            continue
        b = l.get("bounds") or [0, 0, 0, 0]
        if b[2] - b[0] < 10 or b[3] - b[1] < 6:
            continue
        shapes.append((p, b))
    out = []
    for t in spec.get("texts") or []:
        p = t.get("path") or ""
        nm = p.split("/")[-1]
        if any(k in p for k in ("注释", "使用说明", "sku火焰", "规范")):
            continue
        if not t.get("visible", True):
            continue
        if "标题" in nm or "英文" in nm:
            continue
        if not re.search(r"[\u4e00-\u9fa5]", t.get("text") or ""):
            continue
        tb = t.get("bounds") or [0, 0, 0, 0]
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        if tw <= 0 or th <= 0:
            continue
        best = None
        for sp, sb in shapes:
            if not (sb[0] <= tb[0] + 2 and sb[2] >= tb[2] - 2
                    and sb[1] - 3 <= tb[1] and sb[3] + 3 >= tb[3]):
                continue
            if (sb[3] - sb[1]) > th * 2.2:
                continue
            ratio = ((sb[2] - sb[0]) * (sb[3] - sb[1])) / float(tw * th)
            if ratio > 2.6:
                continue
            if best is None or ratio < best[0]:
                best = (ratio, sp, sb)
        if best:
            out.append({"text": p, "shape": best[1], "bounds": best[2]})
    return out


# ── E235/E184 M71 色卡（2026-12-03 厅长：只对 M71 母版 + 网页端需求生效）──────
# 规则出处：E184（三色卡：字号不变、3 字左延、底色=文字色）、
#           E186（M71 结构 + 判据）、E184.4（4 色扩展：压间距+新增底板+标题改「四色」）。
# 这些是 **M71 母版专属**，不许推广到别的母版（构图不同，硬套会压主体）。
_M71_PLATE_TEXT = [
    ("蓝色底板", "蓝色（可编辑）"),
    ("黑色底板", "黑色（可编辑）"),
    ("灰色底板", "灰色（可编辑）"),
]

# 色名 → RGB（长词优先；"灰"放最后，否则「深灰」会被「灰」先命中）
_COLOR_RGB = [
    ("深花灰", (100, 98, 95)), ("浅花灰", (172, 170, 167)), ("深麻灰", (95, 92, 88)),
    ("深灰", (85, 85, 85)), ("浅灰", (175, 173, 170)),
    ("藏青", (55, 60, 85)), ("深蓝", (55, 60, 85)), ("复古蓝", (110, 122, 138)),
    ("浅蓝", (160, 172, 185)), ("怀旧蓝", (100, 105, 112)), ("蓝", (110, 125, 150)),
    ("咖啡", (95, 65, 48)), ("棕", (95, 65, 48)),
    ("卡其", (175, 155, 118)), ("杏", (215, 195, 170)), ("米", (225, 220, 210)),
    ("绿", (95, 110, 80)), ("白", (232, 230, 226)),
    ("黑", (25, 25, 28)), ("灰", (125, 123, 120)),
]


def color_rgb(name):
    s = str(name or "")
    for k, v in _COLOR_RGB:
        if k in s:
            return v
    return (140, 130, 120)


# E184.4「改色踩坑（PS 27）」里的**可用**写法：
#   rasterize → selection.selectAll() → fill(c, NORMAL, 100, true)
# 注意第 4 参数 preserveTransparency=true，不能按 bbox 选区（会报「常规 Photoshop 错误」）。
JSX_M71_CHIPS = r"""
(function(){
  var CFG = %s;          // [{plate,text,rgb,name}]
  var NNEW = %d;         // 要新增几块（0/1/2）
  var SRC_P = %s;        // 复制源：灰色底板
  var SRC_T = %s;        // 复制源：灰色（可编辑）
  var HNEW = %s;         // 目标底板高（成品 px），0 = 不变
  var BASE_L = %s;       // 底板左缘基准
  var TOPS = %s;         // 每块目标 top（空数组 = 保持原位）
  var TW = %s;           // 目标宽（含左延）
  var SIZE = %s;         // 母版字号，写回防 PS 自动缩
  var TXT_H = %s;        // 文字层高（判放不放得下）
  try{
    var root = app.activeDocument;
    function RN(node, path){
      var parts = path.split('/'), cur = node, i, j, nm, found;
      for (i=0;i<parts.length;i++){
        nm = parts[i]; found = null;
        for (j=0;j<cur.layers.length;j++) if (cur.layers[j].name===nm){found=cur.layers[j];break;}
        if (!found) for (j=0;j<cur.layerSets.length;j++) if (cur.layerSets[j].name===nm){found=cur.layerSets[j];break;}
        if (!found) return null;
        cur = found;
      }
      return cur;
    }
    var log = [];
    // A. 复制出第 4/5 块（底板 + 文字），放进原组
    if (NNEW > 0){
      var sp = RN(root, SRC_P), st = RN(root, SRC_T);
      if (!sp || !st) return 'ERR:src-not-found';
      for (var i=0;i<NNEW;i++){
        var np = sp.duplicate(); np.name = '色卡' + (4+i) + '底板';
        var nt = st.duplicate(); nt.name = '色卡' + (4+i) + '色名';
        log.push('dup' + (4+i));
      }
    }
    // B. 底板：缩高 → 改色 → 左延 → 归位
    for (var k=0;k<CFG.length;k++){
      var c = CFG[k];
      var l = RN(root, c.plate);
      if (!l){ log.push('missP' + k); continue; }
      try { root.activeLayer = l; } catch(e){}
      if (l.kind === LayerKind.SOLIDFILL) l.rasterize(RasterizeType.ENTIRELAYER);
      if (HNEW > 0){
        var b0 = l.bounds, h0 = b0[3].as('px') - b0[1].as('px');
        if (Math.abs(h0 - HNEW) > 0.5) l.resize(100, HNEW/h0*100, AnchorPosition.TOPLEFT);
      }
      var col = new SolidColor();
      col.rgb.red = c.rgb[0]; col.rgb.green = c.rgb[1]; col.rgb.blue = c.rgb[2];
      root.selection.selectAll();
      root.selection.fill(col, ColorBlendMode.NORMAL, 100, true);
      root.selection.deselect();
      var b1 = l.bounds, w1 = b1[2].as('px') - b1[0].as('px');
      if (Math.abs(w1 - TW) > 1.5) l.resize(TW/w1*100, 100, AnchorPosition.MIDDLERIGHT);
      if (TOPS.length > k){
        var b2 = l.bounds;
        l.translate(BASE_L - b2[0].as('px'), TOPS[k] - b2[1].as('px'));
      }
    }
    // C. 文字：换字 → 字号 → 居中到对应底板（水平 + 垂直）
    for (var k2=0;k2<CFG.length;k2++){
      var c2 = CFG[k2];
      var t = RN(root, c2.text), p2 = RN(root, c2.plate);
      if (!t || !p2){ log.push('missT' + k2); continue; }
      try { t.textItem.contents = c2.name; } catch(e){ log.push('set' + k2); }
      try { t.textItem.size = UnitValue(SIZE, 'pt'); } catch(e){}
      try {
        var pb = p2.bounds, tb = t.bounds;
        var cx = (pb[0].as('px') + pb[2].as('px')) / 2.0;
        var cy = (pb[1].as('px') + pb[3].as('px')) / 2.0;
        var tcx = (tb[0].as('px') + tb[2].as('px')) / 2.0;
        var tcy = (tb[1].as('px') + tb[3].as('px')) / 2.0;
        t.translate(cx - tcx, cy - tcy);
      } catch(e2){}
    }
    return 'OK:' + CFG.length + (log.length ? ' [' + log.join(',') + ']' : '');
  }catch(e){ return 'ERR:' + e.message; }
})()
"""


def _fix_m71_chips(ps, job, spec):
    """M71 色卡：底色=文字色、N 字左延、字号写回；4 色以上扩块 + 压间距 + 缩底板高。

    规则：E184（左延/字号/底色）、E186（M71 结构）、E184.4（4 色扩展）、
         E235/E236（网页端顺序取色 + 短名）。**只对 M71 三比例生效**，别的母版没有这套结构。
    """
    if re.sub(r"_(?:1比1|3比4|2比3)$", "", str(job.get("master") or "")) != "M71":
        return
    bn = ((job.get("texts") or {}).get("by_name") or {})
    lpaths = {str(l.get("path") or "").split("/")[-1]: str(l.get("path") or "")
              for l in (spec.get("layers") or [])}
    names = [str(x).strip() for x in (job.get("m71_colors") or []) if str(x).strip()]
    if not names:
        names = [str(bn.get(t) or "").strip() for _, t in _M71_PLATE_TEXT]
        names = [x for x in names if x]
    if not names:
        return
    # E240：M71 最多扩到 5 色（6 色起文字就塞不下），超出部分 suite 已报警
    n_col = min(len(names), 5)
    plates = [lpaths.get(p) for p, _ in _M71_PLATE_TEXT]
    texts = [lpaths.get(t) for _, t in _M71_PLATE_TEXT]
    if not all(plates) or not all(texts):
        return
    p_grp = plates[0].rsplit("/", 1)[0]
    t_grp = texts[0].rsplit("/", 1)[0]
    cfg = []
    for i in range(n_col):
        nm = names[i]
        if i < 3:
            cfg.append({"plate": plates[i], "text": texts[i],
                        "rgb": list(color_rgb(nm)), "name": nm})
        else:
            cfg.append({"plate": "%s/色卡%d底板" % (p_grp, i + 1),
                        "text": "%s/色卡%d色名" % (t_grp, i + 1),
                        "rgb": list(color_rgb(nm)), "name": nm})
    # 母版基准几何（spec 就是成品交付尺度：1:1 1200 / 3:4 750×1000 / 2:3 800×1200）
    base_left, base_w, h0, top0 = 905.0, 173.0, 92.0, 488.0
    hy, txt_h, char_w, size = 856.0, 51.0, 55.0, 53.6
    for l in (spec.get("layers") or []):
        nm = str(l.get("path") or "").split("/")[-1]
        b = l.get("bounds") or [0, 0, 0, 0]
        if len(b) < 4:
            continue
        if nm == "蓝色底板":
            base_left, base_w, h0, top0 = b[0], (b[2] - b[0]), (b[3] - b[1]), b[1]
        elif nm == "细横线":
            hy = b[1]
    for t in (spec.get("texts") or []):
        if str(t.get("path") or "").split("/")[-1] == "蓝色（可编辑）":
            size = float(t.get("size") or 53.6)
            tb = t.get("bounds") or [0, 0, 0, 0]
            if len(tb) >= 4:
                txt_h = tb[3] - tb[1]
                char_w = (tb[2] - tb[0]) / 2.0     # 母版 2 字框宽 ÷ 2 = 一个字
            break
    chars = max(2, max(len(x) for x in names[:n_col]))
    target_w = base_w + max(0, chars - 2) * char_w
    h_new, tops = 0.0, []
    if n_col > 3:
        avail = hy - top0
        gap = 6.0
        h_new = (avail - (n_col - 1) * gap) / n_col
        if h_new < txt_h + 8:
            print("   ! E240 M71 色卡 %d 色放不下（每块只剩 %.1f，文字要 %.1f）→ 不扩，报缺口"
                  % (n_col, h_new, txt_h))
            return
        tops = [round(top0 + i * (h_new + gap), 1) for i in range(n_col)]
    res = ps.run_jsx(JSX_M71_CHIPS % (
        json.dumps(cfg, ensure_ascii=False), max(0, n_col - 3),
        json.dumps(plates[2], ensure_ascii=False), json.dumps(texts[2], ensure_ascii=False),
        ("%.2f" % h_new) if h_new else "0", "%.1f" % base_left,
        json.dumps([round(x, 1) for x in tops]), "%.1f" % target_w,
        "%.2f" % size, "%.1f" % txt_h)).get("result")
    print("   M71 色卡：%d 色（%s）改色+左延+字号%s → %s"
          % (n_col, "、".join(names[:n_col]),
             ("+缩高 %.0f" % h_new) if h_new else "", res))


def center_one(ps, path, spec):
    """把单层文字平移到**它自己母版 bbox 的水平中心**（M27/M50 等组件里文字不居中的根因）"""
    t = {x["path"]: x for x in spec.get("texts", [])}.get(path)
    if not t:
        return False
    cx = (t["bounds"][0] + t["bounds"][2]) / 2.0
    r = _measure_row(ps, path)
    if not r:
        return False
    dx = cx - (r["x1"] + r["x2"]) / 2.0
    if abs(dx) > 0.5:
        ps.transform_xy(path, dx=dx, dy=0)
        print("   居中 %-22s dx=%+6.1f（母版中心 %.1f）" % (path.split("/")[-1][:22], dx, cx))
    return True


JSX_BOX_FIT = r"""
function RN(root, path){
  var parts = path.split('/'), node = root, i, j, nm, found;
  for (i=0;i<parts.length;i++){
    nm = parts[i]; found = null;
    for (j=0;j<node.layers.length;j++) if (node.layers[j].name==nm){found=node.layers[j];break;}
    if (!found) for (j=0;j<node.layerSets.length;j++) if (node.layerSets[j].name==nm){found=node.layerSets[j];break;}
    if (!found) return null;
    node = found;
  }
  return node;
}
function wpx(b){ return b[2].as('px') - b[0].as('px'); }
var doc = app.activeDocument;
var T = RN(doc, %s), S = RN(doc, %s);
if (!T || !S) { 'ERR:not found' } else {
  var pad = %s;
  var tb = T.bounds, sb = S.bounds;
  var tw = wpx(tb), sw = wpx(sb), before = sw;
  /* 文字比组件长 → 组件按中心左右等比延长到文字总长（+两侧 pad） */
  if (tw > sw - 0.5){
    doc.activeLayer = S;
    var kk = (tw + pad * 2) / sw * 100;
    S.resize(kk, 100, AnchorPosition.MIDDLECENTER);
    sb = S.bounds; sw = wpx(sb);
  }
  /* 文字居中到组件（无论加长与否） */
  tb = T.bounds;
  var tcx = (tb[0].as('px') + tb[2].as('px')) / 2;
  var scx = (sb[0].as('px') + sb[2].as('px')) / 2;
  var dx = scx - tcx;
  if (Math.abs(dx) > 0.05){
    doc.activeLayer = T;
    T.translate(new UnitValue(dx, 'px'), new UnitValue(0, 'px'));
  }
  [Math.round(tw*10)/10, Math.round(before*10)/10, Math.round(sw*10)/10, Math.round(dx*10)/10].join(',');
}
"""


def capsule_for(spec, text_path):
    """E60（2026-10-22 用户规则）：红/蓝胶囊这类小底衬随文字自适应。

    在 `spec["layers"]` 里找 `kind=SOLIDFILL`、层名含「胶囊」、且**完整包住**该文字层
    （按母版 bbox 判定）的最小形状。命中即返回其层路径，供 `JSX_BOX_FIT` 用。
    """
    t = next((x for x in spec.get("texts") or [] if x["path"] == text_path), None)
    if not t or not t.get("bounds"):
        return None
    tb = t["bounds"]
    best = None
    for l in spec.get("layers") or []:
        if l.get("kind") != "SOLIDFILL":
            continue
        # E60 适用面：胶囊（M14/M15/M17）+ 色块底衬（M38 `色块02` 橙色圆角条）
        # 只按名字限定，避免把「卖点条 / 标签底 / 火焰内圈」这类另有规则的形状卷进来
        if not any(k in l.get("path", "").split("/")[-1] for k in ("胶囊", "色块")):
            continue
        b = l.get("bounds") or []
        if len(b) < 4:
            continue
        if (b[0] <= tb[0] + 1 and b[1] <= tb[1] + 1
                and b[2] >= tb[2] - 1 and b[3] >= tb[3] - 1):
            area = (b[2] - b[0]) * (b[3] - b[1])
            if best is None or area < best[0]:
                best = (area, l["path"])
    return best[1] if best else None


def box_fit_text(ps, text_path, shape_path, pad=0):
    """执行「组件随文字」：返回 {text_w, shape_before, shape_after, dx}"""
    r = ps.run_jsx(JSX_BOX_FIT % (json.dumps(text_path, ensure_ascii=False),
                                  json.dumps(shape_path, ensure_ascii=False),
                                  float(pad)))
    res = r.get("result")
    if not res or res.startswith("ERR"):
        raise RuntimeError("box_fit failed %s: %s" % (text_path, res))
    tw, s0, s1, dx = [float(v) for v in res.split(",")]
    return {"text_w": tw, "shape_before": s0, "shape_after": s1, "dx": dx}


FLIP_LUMA = 110.0        # 文案区背景平均亮度 ≤ 此值 → 判深色背景（110/255 ≈ RGB(110,110,110) 中深灰，E106）
DARK_TEXT_MAX = 100.0    # 文字原色亮度 ≤ 此值才算「黑/深灰字」，只有这类翻白（黄色高亮/白字不动）


def _bbox_after_zone(path, b, zones, group_bounds=None):
    """把 spec 的母版坐标 bbox 按 zone_scale_layers 的缩放/平移换算到**缩放后**的位置。

    2026-11-21（HK26819 长图 卖点文案白字压浅墙 → 看不见）：
    E106 原来拿**收窄前**的 bbox 取背景亮度，可 E165 在写完字后会把整组缩到 68%
    并上移几十像素 —— 文字实际落点可能从深色地板换到浅色墙面，颜色就判反了。

    percent_x/y 是 PS 的「绕**组**中心缩放」，所以基准中心必须取组 bounds 的中心，
    不能取单个文字层自己的中心（否则算不出上移量）。
    """
    for z in zones or []:
        gp = z.get("path") or ""
        if not gp or not (path == gp or path.startswith(gp + "/")):
            continue
        kx = float(z.get("percent_x", 100)) / 100.0
        ky = float(z.get("percent_y", 100)) / 100.0
        gb = (group_bounds or {}).get(gp) or b
        cx, cy = (gb[0] + gb[2]) / 2.0, (gb[1] + gb[3]) / 2.0
        dx, dy = float(z.get("dx") or 0), float(z.get("dy") or 0)
        return [cx + (b[0] - cx) * kx + dx, cy + (b[1] - cy) * ky + dy,
                cx + (b[2] - cx) * kx + dx, cy + (b[3] - cy) * ky + dy]
    return b


def auto_white_on_dark(comp, plan, spec, zones=None):
    """素材大图背景是深色时，把盖在深色上的**黑/深灰字**改成纯白（2026-10-29 用户规则 E106）。

    判据：① 文字原色亮度 Lt ≤ DARK_TEXT_MAX（只翻黑/深灰字，黄色高亮/白字不动）；
          ② 该组 bbox 在合成底图上的平均亮度 L ≤ FLIP_LUMA（110/255 ≈ RGB(110,110,110)）。
    zones：本次要下发的 zone_scale_layers。传了就按**缩放后**的文字落点取亮度，
    避免「判色时在地板上、真要写字时已被挪到墙上」这种前后不一致。
    只改颜色，不碰字号/位置/字体。

    2026-12-03 厅长：**按整组标题统一翻白**。一句标题常被拆成 3–5 个字层
    （如 `M44标题/M44-标题-01..05`），原来逐层判会出现「一个字白、其余仍黑」，
    整句看起来花。现在按**父组**（path 去掉最后一节）聚合，取组 union bbox 的平均亮度，
    组内所有黑/深灰字层一起翻白；黄色高亮/白字仍不动。根层（无父目录）自成一"组"。
    """
    import numpy as _np
    if comp is None:
        return plan
    by = {t.get("path"): t for t in (spec.get("texts") or [])}
    _gb = {s.get("path"): s.get("bounds") for s in (spec.get("sets") or [])
           if s.get("bounds")}
    W, H = comp.size
    cw0, ch0 = [float(v) for v in (spec.get("canvas") or [W, H])]
    sx, sy = float(W) / (cw0 or W), float(H) / (ch0 or H)

    # 1) 按父组聚合（组键 = path 去掉最后一节；根层用完整 path）
    groups = {}
    for item in plan:
        if item.get("color"):        # job 里显式指定过颜色（如保留品牌色）→ 不覆盖
            continue
        t = by.get(item.get("path"))
        b = (t or {}).get("bounds")
        if not b:
            continue
        path = item.get("path") or ""
        gkey = path.rsplit("/", 1)[0] if "/" in path else path
        groups.setdefault(gkey, []).append(
            (item, t, _bbox_after_zone(path, list(b), zones, _gb)))

    # 2) 逐组判：union bbox 平均亮度 ≤ 阈值 → 组内深色字全部翻白
    for gkey, rows in groups.items():
        ux0 = min(r[2][0] for r in rows)
        uy0 = min(r[2][1] for r in rows)
        ux1 = max(r[2][2] for r in rows)
        uy1 = max(r[2][3] for r in rows)
        x0, y0 = int(round(ux0 * sx)), int(round(uy0 * sy))
        x1, y1 = int(round(ux1 * sx)), int(round(uy1 * sy))
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(W, x1), min(H, y1)
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        L = float(_np.asarray(comp.crop((x0, y0, x1, y1)).convert("L")).astype(float).mean())
        if L > FLIP_LUMA:
            continue
        hit = []
        for item, t, _b in rows:
            tc = str(t.get("color") or "").lstrip("#")
            if len(tc) >= 6:
                try:
                    r_, g_, b_ = int(tc[0:2], 16), int(tc[2:4], 16), int(tc[4:6], 16)
                    if 0.299 * r_ + 0.587 * g_ + 0.114 * b_ > DARK_TEXT_MAX:
                        continue          # 亮色/黄色高亮字不动
                except ValueError:
                    pass
            hit.append(item)
        if not hit:
            continue
        for item in hit:
            item["color"] = "FFFFFF"
        print("   文案翻白「%s」%d 层 背景亮度 %.0f（阈值 %.0f，整组统一）"
              % (gkey[:14], len(hit), L, FLIP_LUMA))
    return plan


def apply_texts(ps, plan, font_fix=None, canvas=None):
    """写入文案；繁体字体自动替换；支持 clone/move/size（全部走 JSX 自寻址）"""
    applied = []
    for item in plan:
        if item.get("clone_from"):
            item["path"] = clone_layer(ps, item["clone_from"], item.get("name"))
        path = item["path"]
        if item.get("value") in (None, ""):
            # 2026-12-09 厅长：**文案留空 → 默认用模板文案**（不隐藏、不清空）。
            # 只有「标题层序表分出来、用不上的多余槽位」（hide_if_empty）才隐藏，
            # 否则会残留母版旧字（E232）。
            if item.get("hide_if_empty"):
                jsx_set_visible(ps, path, False)
                applied.append({"path": path, "hidden": True})
            else:
                # 2026-12-22：只改色不改字（small_texts 只有 color 没有 v）也要生效
                if item.get("color"):
                    try:
                        jsx_set_color(ps, path, item.get("color"))
                    except Exception:  # noqa: BLE001
                        pass
                applied.append({"path": path, "kept_template": True})
            continue
        info = jsx_set_text(ps, path, item["value"], item.get("size_pt"),
                            item.get("fit_w"), item.get("fit_h"))
        if item.get("color"):
            jsx_set_color(ps, path, item["color"])
        if item.get("move_to_y") is not None or item.get("keep_x") is not None:
            move_layer(ps, path, item.get("keep_x"), item.get("move_to_y"))
        rec = {"path": path, "value": info["text"], "size": item.get("size_pt")}
        if item.get("box_fit"):
            # E60：文字比组件长 → 组件延长到文字总长；否则只把文字居中到组件
            try:
                bf = box_fit_text(ps, path, item["box_fit"], item.get("box_pad", 0))
                rec["box_fit"] = bf
                print("   · 组件随文字 %-14s 文字 %5.1f / 组件 %5.1f → %5.1f（居中 %+.1f）"
                      % (path.split("/")[-1][:14], bf["text_w"], bf["shape_before"],
                         bf["shape_after"], bf["dx"]))
            except Exception as exc:  # noqa: BLE001
                print("   ! 组件随文字失败 %s：%s" % (path.split("/")[-1], exc))
        bb = info.get("bounds")
        if canvas and bb:                    # 文字跑出画布 = 右侧被切（E25）
            if bb[2] > canvas[0] + 1 or bb[0] < -1 or bb[3] > canvas[1] + 1 or bb[1] < -1:
                print("   ! 文字溢出画布：%-24s bbox=%s 画布=%s"
                      % (path.split("/")[-1], [round(v) for v in bb], list(canvas)))
        if info["font_before"] != info["font_after"]:
            rec["font_fixed"] = info["font_before"] + " -> " + info["font_after"]
        applied.append(rec)
    return applied


JSX_CLONE = r"""
function resolveNode(root, path){
  var parts = path.split('/');
  function find(node, i){
    if (i >= parts.length) return node;
    for (var k = parts.length; k > i; k--){
      var nm = parts.slice(i, k).join('/');
      if (nm === '') continue;
      var hit = null, j;
      for (j=0;j<node.layers.length;j++) if (node.layers[j].name==nm){hit=node.layers[j];break;}
      if (!hit) for (j=0;j<node.layerSets.length;j++) if (node.layerSets[j].name==nm){hit=node.layerSets[j];break;}
      if (hit){ var r = find(hit, k); if (r) return r; }
    }
    return null;
  }
  return find(root, 0);
}
var doc = app.activeDocument;
var L = resolveNode(doc, %s);
if (!L) { 'ERR:not found' } else {
  var n = L.duplicate(L.parent, ElementPlacement.INSIDE);
  n.name = %s;
  var b = n.bounds;
  [Math.round(b[0].as('px')*10)/10, Math.round(b[1].as('px')*10)/10].join(',');
}
"""


def clone_layer(ps, from_path, new_name=None):
    base = from_path.split("/")[-1]
    new_name = new_name or (re.sub(r"_\d+", "", base) + "__copy")
    r = ps.run_jsx(JSX_CLONE % (json.dumps(from_path, ensure_ascii=False),
                                json.dumps(new_name, ensure_ascii=False)))
    res = r.get("result")
    if not res or res.startswith("ERR"):
        raise RuntimeError("clone failed: %s -> %s" % (from_path, res))
    return "/".join(from_path.split("/")[:-1] + [new_name])


JSX_MEASURE = r"""
function resolveNode(root, path){
  var parts = path.split('/');
  function find(node, i){
    if (i >= parts.length) return node;
    for (var k = parts.length; k > i; k--){
      var nm = parts.slice(i, k).join('/');
      if (nm === '') continue;
      var hit = null, j;
      for (j=0;j<node.layers.length;j++) if (node.layers[j].name==nm){hit=node.layers[j];break;}
      if (!hit) for (j=0;j<node.layerSets.length;j++) if (node.layerSets[j].name==nm){hit=node.layerSets[j];break;}
      if (hit){ var r = find(hit, k); if (r) return r; }
    }
    return null;
  }
  return find(root, 0);
}
function f1(v){return Math.round(v*100)/100;}
var doc = app.activeDocument;
var L = resolveNode(doc, %s);
if (!L) { 'ERR:not found' } else {
  var b = L.bounds;
  [f1(b[0].as('px')), f1(b[2].as('px')),
   String(L.textItem.contents).length,
   f1(L.textItem.size.as('px')), f1(L.textItem.tracking)].join('|');
}
"""

JSX_SET_TRACK = r"""
function resolveNode(root, path){
  var parts = path.split('/');
  function find(node, i){
    if (i >= parts.length) return node;
    for (var k = parts.length; k > i; k--){
      var nm = parts.slice(i, k).join('/');
      if (nm === '') continue;
      var hit = null, j;
      for (j=0;j<node.layers.length;j++) if (node.layers[j].name==nm){hit=node.layers[j];break;}
      if (!hit) for (j=0;j<node.layerSets.length;j++) if (node.layerSets[j].name==nm){hit=node.layerSets[j];break;}
      if (hit){ var r = find(hit, k); if (r) return r; }
    }
    return null;
  }
  return find(root, 0);
}
var doc = app.activeDocument;
var L = resolveNode(doc, %s);
if (!L) { 'ERR:not found' } else { L.textItem.tracking = %s; 'ok'; }
"""


def _measure_row(ps, path):
    r = ps.run_jsx(JSX_MEASURE % json.dumps(path, ensure_ascii=False)).get("result")
    if not r or r.startswith("ERR"):
        return None
    a = r.split("|")
    return {"x1": float(a[0]), "x2": float(a[1]), "n": int(a[2]),
            "size": float(a[3]), "track": float(a[4])}


def align_center(ps, groups, cx=None):
    """把一组文字行的水平中心统一（E1：只平移，不改字距/字号）。

    cx: 目标中心（母版标题块中心）。**必须用母版固定中心**，不能用「当前各行中心均值」——
        换字后短行会掉中心，用均值会把整块标题带偏（需求36 实测左移 19px）。
    两行字数相同时，中心统一 == 左右边缘同时对齐。
    """
    for g in groups:
        rows = [(p, _measure_row(ps, p)) for p in g]
        rows = [(p, r) for p, r in rows if r]
        if len(rows) < 2:
            print("   align_center 跳过（行数不足）：%s" % g)
            continue
        if cx is None:
            cx = sum((r["x1"] + r["x2"]) / 2.0 for _, r in rows) / len(rows)
        for p, r in rows:
            dx = cx - (r["x1"] + r["x2"]) / 2.0
            if abs(dx) > 0.5:
                ps.transform_xy(p, dx=dx, dy=0)
            a = _measure_row(ps, p) or r
            print("   居中 %-22s dx=%+6.1f  [%.1f, %.1f] 宽 %.1f 字号 %.1f"
                  % (p.split("/")[-1][:22], dx, a["x1"], a["x2"], a["x2"] - a["x1"], a["size"]))
        if len(rows) == 2:
            a, b = [_measure_row(ps, p) for p, _ in rows]
            if a and b:
                print("   两行对齐校验 |左差|=%.1f |右差|=%.1f" %
                      (abs(a["x1"] - b["x1"]), abs(a["x2"] - b["x2"])))


def align_rows(ps, groups, rounds=3):
    """让同组文字行首尾对齐（§4，会改字距；同字数行请用 align_center）"""
    for g in groups:
        ref = _measure_row(ps, g[0])
        if not ref:
            continue
        W = ref["x2"] - ref["x1"]
        for tp in g[1:]:
            cur = _measure_row(ps, tp)
            if not cur:
                continue
            t0 = cur["track"]
            for _ in range(rounds):
                w = cur["x2"] - cur["x1"]
                if abs(W - w) < 1.0 or cur["n"] <= 0 or cur["size"] <= 0 or w <= 0:
                    break
                d = (W - w) * 1000.0 / (cur["n"] * cur["size"])
                ps.run_jsx(JSX_SET_TRACK % (json.dumps(tp, ensure_ascii=False),
                                            round(cur["track"] + d, 2)))
                cur2 = _measure_row(ps, tp)
                if not cur2:
                    break
                cur = cur2
            dx = ref["x1"] - cur["x1"]
            if abs(dx) > 0.5:
                ps.transform_xy(tp, dx=dx, dy=0)
                cur = _measure_row(ps, tp) or cur
            print("   行对齐 %-22s 宽 %.1f→%.1f (基准 %.1f) dx=%.1f track %.0f→%.0f"
                  % (tp.split("/")[-1][:20], cur["x2"] - cur["x1"], W, W, dx, t0, cur["track"]))



JSX_TRANSLATE = r"""
function resolveNode(root, path){
  var parts = path.split('/');
  function find(node, i){
    if (i >= parts.length) return node;
    for (var k = parts.length; k > i; k--){
      var nm = parts.slice(i, k).join('/');
      if (nm === '') continue;
      var hit = null, j;
      for (j=0;j<node.layers.length;j++) if (node.layers[j].name==nm){hit=node.layers[j];break;}
      if (!hit) for (j=0;j<node.layerSets.length;j++) if (node.layerSets[j].name==nm){hit=node.layerSets[j];break;}
      if (hit){ var r = find(hit, k); if (r) return r; }
    }
    return null;
  }
  return find(root, 0);
}
var L = resolveNode(app.activeDocument, %s);
if (!L) { 'ERR:not found' } else {
  L.translate(%s, %s);
  var a = L.bounds;
  [Math.round(a[0].as('px')), Math.round(a[1].as('px')),
   Math.round(a[2].as('px')), Math.round(a[3].as('px'))].join(',');
}
"""


def jsx_translate(ps, path, dx=0, dy=0):
    """相对平移某层（母版像素坐标，正 dy = 向下）"""
    r = ps.run_jsx(JSX_TRANSLATE % (json.dumps(path, ensure_ascii=False),
                                   str(float(dx)), str(float(dy))))
    return r.get("result")


JSX_MOVE = r"""
function resolveNode(root, path){
  var parts = path.split('/');
  function find(node, i){
    if (i >= parts.length) return node;
    for (var k = parts.length; k > i; k--){
      var nm = parts.slice(i, k).join('/');
      if (nm === '') continue;
      var hit = null, j;
      for (j=0;j<node.layers.length;j++) if (node.layers[j].name==nm){hit=node.layers[j];break;}
      if (!hit) for (j=0;j<node.layerSets.length;j++) if (node.layerSets[j].name==nm){hit=node.layerSets[j];break;}
      if (hit){ var r = find(hit, k); if (r) return r; }
    }
    return null;
  }
  return find(root, 0);
}
var doc = app.activeDocument;
var L = resolveNode(doc, %s);
if (!L) { 'ERR:not found' } else {
  var b = L.bounds;
  var bx = b[0].as('px'), by = b[1].as('px');
  var dx = (%s) - bx, dy = (%s) - by;
  L.translate(dx, dy);
  var a = L.bounds;
  [Math.round(a[0].as('px')*10)/10, Math.round(a[1].as('px')*10)/10,
   Math.round(a[2].as('px')*10)/10, Math.round(a[3].as('px')*10)/10].join(',');
}
"""


def move_layer(ps, path, x=None, y=None):
    if x is None or y is None:
        return None
    r = ps.run_jsx(JSX_MOVE % (json.dumps(path, ensure_ascii=False),
                               "null" if x is None else str(float(x)),
                               "null" if y is None else str(float(y))))
    res = r.get("result")
    if not res or res.startswith("ERR"):
        print("   ! move failed %s" % res)
        return None
    return [float(v) for v in res.split(",")]


# ---------------------------------------------------------------- 主流程

def load_spec(job, ps=None):
    """读母版规格；没有缓存就现场抽取一次并写入 specs/。"""
    import spec_gen  # noqa: E402

    name = job.get("master")
    psd = job.get("master_psd")
    if psd:
        psd = psd.replace("\\", "/")
        name = name or os.path.splitext(os.path.basename(psd))[0]
    else:
        psd = mp.resolve(name) or ("%s/%s.psd" % (MASTER_DIR, name))
    # 母版库 2026-10-26 起按图类分文件夹（主图1/M12_1比1.psd）；旧名 M12.psd 已不存在
    if psd and not os.path.exists(psd):
        for suf in ("_1比1", "_1x1"):
            alt = mp.resolve("%s%s" % (name, suf)) or ("%s/%s%s.psd" % (MASTER_DIR, name, suf))
            if os.path.exists(alt):
                psd = alt
                break
    sp = os.path.join(SPEC_DIR, "%s.json" % name)
    if os.path.exists(sp) and not job.get("refresh_spec"):
        with io.open(sp, encoding="utf-8", errors="replace") as fp:
            spec = json.load(fp)
        spec["_spec_src"] = "cache"
        # 缓存里的母版绝对路径可能因改名/迁移失效，用当前解析结果兜住
        if not spec.get("_master_psd") or not os.path.exists(spec["_master_psd"]):
            spec["_master_psd"] = psd
    else:
        own = ps is None
        if own:
            ps = spec_gen.ps_com.PSCom()
        try:
            spec = spec_gen.gen_spec(ps, psd, name)
        finally:
            if own:
                try:
                    ps.close(save=False)
                except Exception:
                    pass
        spec["_spec_src"] = "generated"
        print("== 规格缓存不存在，已现场抽取 -> specs/%s.json" % name)
    spec["_master_psd"] = psd
    return spec


def _wait_written(path, before_mtime=0, timeout=20.0):
    """等 PS 把文件真正落盘（PS 的 export 返回后磁盘写入可能还在进行）。

    判据：mtime 比 before 新，且连续两次轮询大小不变。超时返回 False。
    """
    import time as _t
    t0 = _t.time()
    last = -1
    stable = 0
    while _t.time() - t0 < timeout:
        try:
            st = os.stat(path)
            if st.st_mtime > before_mtime and st.st_size > 0:
                if st.st_size == last:
                    stable += 1
                    if stable >= 2:
                        return True
                else:
                    stable = 0
                    last = st.st_size
        except OSError:
            pass
        _t.sleep(0.3)
    return False


def _clean_bottom_strip(path, strip=16):
    """2026-12-11（S17）：清掉画布最底部那一排「文字残影竖条」。

    只替换素材的图里，底部英文层在 PS 里会多渲染一块被画布裁切的重复文字，
    特征：最后 strip 行**每行暗像素数几乎相同**（等宽暗条）。检测到才处理，
    用上一行整行覆盖；商品真实触底（纹理不均、方差大）不会误伤。
    """
    try:
        from PIL import Image
        import numpy as _np
        im = Image.open(path).convert("RGB")
        a = _np.asarray(im).copy()
        H = a.shape[0]
        if H <= strip * 2:
            return
        band = a[H - strip:H].astype(int)
        cnt = ((band.max(axis=2) < 128)).sum(axis=1)
        if cnt.mean() > 50 and cnt.std() < 5:
            # 不能用「上一行」覆盖 —— 上一行往往还是文字（会带入一行字）。
            # 往上找最近的**空白行**（暗像素 < 5），用它整行覆盖。
            src = None
            for y in range(H - strip - 1, max(-1, H - strip - 200), -1):
                if ((a[y].max(axis=1) < 128)).sum() < 5:
                    src = y
                    break
            if src is None:
                return
            a[H - strip:H] = a[src:src + 1]
            Image.fromarray(a).save(path, quality=98, subsampling=0)
            print("   底部 %dpx 文字残影已清除（等宽暗条 %.0f±%.0f，用第 %d 行）"
                  % (strip, float(cnt.mean()), float(cnt.std()), src))
    except Exception as _e:  # noqa: BLE001
        print("   ! 底部残影清理失败：%s" % _e)


def run(job, dry=False):
    name = job.get("master") or os.path.splitext(
        os.path.basename(job["master_psd"]))[0]
    spec = load_spec(job)
    print("== spec %s loaded(%s): canvas=%s so=%d texts=%d"
          % (name, spec["_spec_src"], spec["canvas"],
             len(spec["smart_objects"]), len(spec["texts"])))

    # 2026-12-11 厅长（1000122 主图1）：**只替换素材**模式 —— 不改文字、不隐藏、不加覆盖层。
    if job.get("photo_only"):
        plan = []
        print("== photo_only：只替换素材（文字/显隐/覆盖层全部保持母版）")
    else:
        plan = plan_texts(spec, job)
    print("== 文案计划 %d 条" % len(plan))
    for p in plan:
        tag = (p["path"].split("/")[-1] if p.get("path")
               else "[新层]<-" + p["clone_from"].split("/")[-1])
        print("     %-52s -> %r %s" % (tag, p.get("value"),
                                       ("size=%s" % p["size_pt"]) if p.get("size_pt") else ""))

    assets, roles = prep_assets(job, spec)
    outdir = os.path.join(WORK_DIR, name)
    os.makedirs(outdir, exist_ok=True)
    files = {}
    for k, im in assets.items():
        if k == "aux":
            paths = []
            for i, a in enumerate(im):
                # 原生像素裁切图：RGB 走 JPEG q=100（PNG 会几十 MB）；
                # 带 alpha 的（圆形小图）必须存 PNG，否则圆外会被填白变成方图（E157）
                if a.mode in ("RGBA", "LA"):
                    p = os.path.join(outdir, "aux%02d_%dx%d.png" % (i + 1, a.width, a.height))
                    a.save(p)
                else:
                    p = os.path.join(outdir, "aux%02d_%dx%d.jpg" % (i + 1, a.width, a.height))
                    a.save(p, quality=100, subsampling=0)
                paths.append(p)
            files["aux"] = paths
        else:
            p = os.path.join(outdir, "%s_%dx%d.png" % (k, im.width, im.height))
            im.save(p)
            files[k] = p
    tick("素材预处理 -> %s" % json.dumps(files, ensure_ascii=False))
    if dry:
        print("(dry) 停止，未操作 PS")
        return

    import ps_com  # noqa: E402
    ps = ps_com.PSCom()
    # 独占工作区
    for d in ps.list_documents():
        try:
            ps.activate_document(d["name"])
            ps.close(save=False)
        except Exception:
            pass
    master_path = spec["_master_psd"]
    _tmpdir = appconfig.path("paths.work_tmp", os.path.join(_TMP_ROOT, "_tmp"))
    os.makedirs(_tmpdir, exist_ok=True)
    tmp = os.path.join(_tmpdir, "%s__work.psd" % name)
    if os.path.exists(tmp):
        # 2026-10-26：批量出图（需求79 · 68 套）时同一轮删文件数超安全阈值被拦
        # → 不删旧件，改名另存（_tmp 里的工作副本本来就不参与交付）
        tmp = os.path.join(_tmpdir, "%s__work_%d.psd" % (name, int(time.time())))
    shutil.copy2(master_path, tmp)
    ps.open_file(tmp)
    docname = os.path.basename(tmp)
    ps.activate_document(docname)
    tick("清空工作区并打开 %s" % docname)

    # 2026-11-05（需求120 · M73_1比1，用户改模板时把主图 SO 栅格化了）：
    # 母版 `01_主图像与背景（嵌入智能对象）` 变成普通图层 → guess_roles 找不到 hero。
    # 兜底：prep_assets 已把该层当 hero 登记（`_hero_raster`），这里只把它隐藏，
    # 原始素材由后面的 hero_original() 以「新建智能对象」方式压在它上方（E109 原图入册不变）。
    if roles.get("_hero_raster"):
        for _p in (roles.get("_hero_raster_layers") or []):
            try:
                ps.set_visible(_p, False)
                print("   ! 母版主图 SO 已栅格化 → 隐藏原图层「%s」" % _p)
            except Exception as _e:  # noqa: BLE001
                print("   ! 隐藏原图层失败（%s）：%s" % (_p, _e))

    # 2026-12-10 厅长（1000119 主图3/5）：**直接替换素材 + 素材下面垫一张纯白背景**。
    # 母版主商品 SO 里带着示例商品（黑白格纹外套），只新建层盖上去 → SO 蒙版外的示例
    # 会从四周露出来（成品那圈「柜子/斜纹」）。这里在文档打开后立刻：
    #   ① 建一张整幅纯白图层放最底（盖住母版底色/示例残影）
    #   ② 隐藏原主商品 SO（示例商品不进合成）
    # 素材仍由后面的 hero_original() 以「新建 SO」方式压在它上方（E109 原图入册不变）。
    if job.get("composite") or job.get("plain_white_bg"):
        try:
            _hp0 = str((roles.get("hero") or {}).get("path") or "")
            if _hp0:
                ps.set_visible(_hp0, False)
                print("   原主商品 SO 已隐藏（示例商品不进合成）：%s" % _hp0)
        except Exception as _e0:      # noqa: BLE001
            print("   ! 隐藏原主商品 SO 失败：%s" % _e0)
        # 2026-12-10 厅长：母版 `00_白色背景` 这个 SO 里装的是**示例背景图**（灰斜纹/
        # 格纹），名字叫「白色背景」但不是纯白 → 直接把它替换成纯白图（用户方案的
        # 「素材下面加一张背景图」）。
        try:
            _bgkey = ""
            for _so in (spec.get("smart_objects") or []):
                _pp = str(_so.get("path") or "")
                if "白色背景" in _pp or _pp.startswith("00_"):
                    _bgkey = _pp
                    break
            if _bgkey:
                _wp = os.path.join(DERIVED, "white_bg_%s.png"
                                   % (job.get("canvas") or "x"))
                _wp = _wp.replace("\\", "/")
                if not os.path.exists(_wp):
                    _w, _h = (job.get("canvas") or (CW, CH))
                    _WI = __import__("PIL.Image", fromlist=["Image"]).new(
                        "RGB", (int(_w), int(_h)), (255, 255, 255))
                    os.makedirs(DERIVED, exist_ok=True)
                    _WI.save(_wp)
                ps.replace_smart(_bgkey, _wp)
                print("   背景 SO「%s」已替换为纯白 %s" % (_bgkey, os.path.basename(_wp)))
        except Exception as _e1:      # noqa: BLE001
            print("   ! 背景换纯白失败：%s" % _e1)
        try:
            _r = ps.run_jsx(JSX_WHITE_BOTTOM).get("result")
            print("   纯白背景层已垫底：%s" % (_r or "").strip()[:40])
        except Exception as _e1:      # noqa: BLE001
            print("   ! 垫白背景失败：%s" % _e1)

    # 替换 + 对齐
    scale = 1.0
    # 对齐坐标系 = 母版画布（整画布缩放发生在对齐之后，故不能用 job.canvas）
    CW, CH = spec["canvas"]
    full_box = [0.0, 0.0, float(CW), float(CH)]
    # 2026-12-07 厅长（方案 A）：空模板的「服装位」优先用模板自带的**主商品窗口**
    # （bounds 面积 < 95% 画布）→ cover 填满窗口，不再整幅 cover 后被窗口二次裁。
    _hero_box = list(full_box)
    try:
        for _l in (spec.get("layers") or []):
            if str(_l.get("kind")) != "SMARTOBJECT":
                continue
            _p = str(_l.get("path") or "")
            if not re.search(r"主商品|主图素材|上衣商品|主图商品", _p):
                continue
            if re.search(r"原始JPG|参考|背景", _p):
                continue
            _b = [float(v) for v in (_l.get("bounds") or [0, 0, 0, 0])]
            if (_b[2] - _b[0] > 8 and _b[3] - _b[1] > 8
                    and (_b[2] - _b[0]) * (_b[3] - _b[1]) < 0.95 * float(CW) * float(CH)):
                _hero_box = _b
                break
    except Exception:  # noqa: BLE001
        _hero_box = list(full_box)
    comp_mode = bool(job.get("composite"))

    # E217（2026-11-26 厅长）：M69 空模板 —— **只替换层 `2`**，然后按需开火焰，别的一律不动。
    # 不走通用 replace+align（那会把素材非等比拉到画布），也不加 01T（空模板没有位移需求）。
    center_only = bool(job.get("center_only"))
    if center_only and roles.get("hero"):
        _cs = (job.get("composite") or {}).get("src") or job.get("hero_src")
        _cm = "ERR 没有素材"
        # T24（上衣规则）：主图1（方形画布）**原图入册、不裁切** → contain；
        # 视频图1 / 长图（3:4 / 2:3）→ 按高铺满、左右居中、两侧自然裁 → cover。
        # 2026-12-07 厅长（B 方案）：改成按**素材比例 vs 画布比例**判 —— 差 >10% 说明硬 cover
        # 会切掉一大块（1000063 长图：1:1 设计图套 2:3 画幅，左右各切 17%，切到字），改 contain
        # 完整放进画布 + 同源补背景；比例接近的照旧 cover（不产生无谓留白）。
        _fit = "contain" if abs(float(CW) - float(CH)) < 0.5 else "cover"
        # 2026-12-04（S18 上衣空模板实测）：**不能直接替换母版那一层的智能对象** ——
        # S18 的主商品层带一张「商品轮廓蒙版」（psd_tools 可见 mask bbox 166,81,974,1080），
        # 替换后新素材被剪成旧毛衣的剪影（实测 3000px 素材只剩 808 宽的轮廓块）。
        # 上衣空模板改走「原图入册」：隐藏原层 → 新建智能对象置入原图 → 等比 contain/cover 到画布。
        # 2026-12-07 厅长：**B 方案（比例不匹配就 contain + 补背景）已撤回并禁止使用**，
        # 这里恢复原口径：方形画布 contain，其它（3:4 / 2:3）cover。
        _is_top = str(job.get("master") or "").upper().startswith("S")
        # 2026-12-07 厅长「主图1 为什么缩小了」：方形画布（1:1）的主图1 要用**整幅**，
        # 不能用主商品窗口（808×999）—— 窗口比画布小，contain 进去就缩了一圈。
        # 只有非方形画幅（3:4 / 2:3）才按窗口 cover。
        _box_use = list(full_box) if abs(float(CW) - float(CH)) < 0.5 else list(_hero_box)
        if _cs and os.path.exists(_cs):
            try:
                if _is_top:
                    # 2026-12-07 厅长（A 完善）：3:4 / 2:3 这类非方形画幅 ——
                    # 按窗口 cover 后，窗口外不能留模板白底，要用**素材同源背景**补齐。
                    # 做法：整幅生成「cover 到窗口 + 边缘色填充」的合成图，替换背景层，
                    # 主商品层隐藏（成品 = 一张整幅图，无白边、无二次裁）。
                    _bgp = None
                    for _l in (spec.get("layers") or []):
                        if (str(_l.get("kind")) == "SMARTOBJECT"
                                and re.search(r"背景", str(_l.get("path") or ""))):
                            _bgp = _l.get("path")
                            break
                    if _fit == "cover" and _bgp:
                        # 2026-12-07 厅长「还是被拉伸」：**不能再拿整幅画幅比例的图去替换** ——
                        # 智能对象内层是方形（soCanvas 1200×1200/1220×1220），塞 1200×1600 的图
                        # 会把内层撑成竖长、图层变换不变 → 显示时非等比拉伸（毛衣变瘦高）。
                        # 改成两层分工：
                        #   ① 背景层 ← 整幅**纯色**（上/下取素材边缘色；纯色拉伸不变形）
                        #   ② 主商品层 ← **窗口尺寸**的 cover 图（内层=窗口，显示 1:1，不拉伸）
                        import numpy as _np2
                        _wb = int(round(_hero_box[2] - _hero_box[0]))
                        _hb = int(round(_hero_box[3] - _hero_box[1]))
                        _heroimg = build_composite(
                            {"src": _cs, "fit": "flat", "box": [0, 0, _wb, _hb],
                             "flat_mode": "cover", "trim_white": False, "fill": "stretch"},
                            _wb, _hb)
                        _tmphero = os.path.join(os.path.dirname(tmp),
                                                "winhero_%s.png" % re.sub(r"[^\w]+", "_",
                                                                          str(job.get("master") or "x")))
                        _heroimg.save(_tmphero)
                        # 2026-12-07 厅长：补背景色取**大图素材原图**的边缘（平铺图原图边缘=白底），
                        # 不能取窗口 cover 图（边缘是衣服本体，会补成衣服色）。
                        with Image.open(_cs) as _si:
                            _small_src = _si.convert("RGB").resize((64, 64))
                        _aa = _np2.asarray(_small_src).astype(int)
                        _c_top = tuple(int(v) for v in _np2.median(_aa[:4].reshape(-1, 3), axis=0))
                        _c_bot = tuple(int(v) for v in _np2.median(_aa[-4:].reshape(-1, 3), axis=0))
                        _bgimg = Image.new("RGB", (int(CW), int(CH)), _c_top)
                        _h_bot = int(CH) - int(round(_hero_box[3]))
                        if _h_bot > 0:
                            _bgimg.paste(Image.new("RGB", (int(CW), _h_bot), _c_bot),
                                         (0, int(round(_hero_box[3]))))
                        _tmpbg = os.path.join(os.path.dirname(tmp),
                                              "winbg_%s.png" % re.sub(r"[^\w]+", "_",
                                                                      str(job.get("master") or "x")))
                        _bgimg.save(_tmpbg)
                        try:
                            ps.set_visible(roles["hero"]["path"], False)
                        except Exception:  # noqa: BLE001
                            pass
                        replace_center_bottom(ps, _bgp, _tmpbg, full_box, fit="cover")
                        _cm = hero_original(ps, str(roles["hero"]["path"]).split("/")[-1],
                                            _tmphero, _hero_box, fit="cover",
                                            name="空模板_主商品（窗口尺寸·不拉伸）")
                        print("   空模板 %s：背景纯色 + 主商品窗口尺寸 %dx%d cover（不拉伸）"
                              % (job.get("master") or "", _wb, _hb))
                    else:
                        try:
                            ps.set_visible(roles["hero"]["path"], False)
                        except Exception:  # noqa: BLE001
                            pass
                        _cm = hero_original(ps, str(roles["hero"]["path"]).split("/")[-1],
                                            _cs, _box_use, fit=_fit,
                                            name="空模板_主商品（原图入册）")
                else:
                    _cm = replace_center_bottom(ps, roles["hero"]["path"], _cs, _box_use, fit=_fit)
            except Exception as _e:  # noqa: BLE001
                _cm = "ERR %s" % _e
        print("   空模板 %s：%s → 等比 %s 居中（%s）← %s"
              % (job.get("master") or "", roles["hero"]["path"], _fit, _cm,
                 os.path.basename(str(_cs))))

        files.pop("hero", None)          # 通用替换循环不再处理 hero

    def cbox(rec):
        """composite 模式下的对齐框：内容框（四角）与内嵌画布同比例时用内容框，否则整画布"""
        usef, f = _use_frame(rec, CW, CH)
        return f if usef else full_box

    targets = []
    if "hero" in files:
        # composite 模式：对齐目标是 SO 的**实际变换四角**（母版窗口 835 只是蒙版裁剪，
        # 用它当对齐框会把正方形内容非等比拉成 835×1200 —— B8 变形事故根因）
        targets.append((roles["hero"], files["hero"],
                        cbox(roles["hero"]) if comp_mode else roles["hero"]["bounds"]))
    if "background" in files:
        targets.append((roles["background"], files["background"],
                        cbox(roles["background"]) if comp_mode else roles["background"]["bounds"]))
    if "pile" in files:
        targets.append((roles["pile"], files["pile"], roles["pile"]["bounds"]))
    for rec, f, box in targets:
        key = rec["path"]
        ps.replace_smart(key, f)
        # E85（2026-10-27 · M69 空模板实测）：replace 之后 PS **会把智能对象层改名成素材文件名**
        # （母版层 `2` → `hero_1000x1000`），按原名再找就报「未找到图层」。
        # 这里按「原名 → 素材名」依次试，谁能量到四角就用谁。
        c = None
        _err = ""
        # 2026-12-13（171 M87）：replace 后 PS 把层改名成素材名（`hero_1200x1200`），
        # 但实际层名可能带扩展名/后缀 → 先把文档里真实层名列出来，按「含素材名」兜底匹配。
        _names = []
        try:
            # 递归列出**所有层（含组内）的完整路径**：replace 后层可能被塞进组里，
            # 只列顶层 artLayers 会找不到（171 M87 实测）。
            _r = ps.run_jsx(
                "(function(){var o=[];function w(c,p){for(var i=0;i<c.layers.length;i++){"
                "var l=c.layers[i]; if(l.typename=='LayerSet'){w(l,p+l.name+'/');}"
                "else{o.push(p+l.name);}}} w(app.activeDocument,''); return o.join('|');})()")
            _names = [x for x in str((_r or {}).get("result") or "").split("|") if x]
        except Exception:  # noqa: BLE001
            _names = []
        _stem = os.path.splitext(os.path.basename(f))[0]
        _cands = [key, _stem, os.path.basename(f)]
        _cands += [n for n in _names if _stem and _stem in n and n not in _cands]
        # 2026-12-13（171 M87）：PS **不允许对隐藏层做 transform**（「发生了常规 Photoshop 错误」）。
        # 这层前面为「不进合成」被隐藏了 → 对齐前临时显示，对齐后按原意图隐藏。
        try:
            ps.set_visible(key, True)
        except Exception:  # noqa: BLE001
            pass
        _errs = []
        for _k in _cands:
            try:
                c = align(ps, _k, box)
                if c:
                    break
            except Exception as _e:  # noqa: BLE001
                c = None
                _errs.append("%s→%s" % (_k.split("/")[-1][:14], str(_e)[:50]))
                _err = "；".join(_errs)
        got = [round(v, 1) for v in (c[0] + c[2])] if c else None
        ok = bool(c) and all(abs(got[i] - box[i]) < 1.5 for i in range(4))
        kx = (box[2] - box[0]) / (box[3] - box[1])
        key_cv = (rec.get("soCanvas") or "").split("x")
        undist = "(非等比!)" if (len(key_cv) == 2 and
                                abs(int(key_cv[0]) / int(key_cv[1]) - kx) > 0.01) else ""
        if not ok:
            try:
                ps.set_visible(key, False)
            except Exception:  # noqa: BLE001
                pass
        if not ok and _names:
            print("      候选=%s | 匹配层=%s" % (
                _cands[:4],
                [n for n in _names if ("hero" in n.lower() or "大图" in n)][:8]))
        print("   %-34s box=%s got=%s %s %s%s"
              % (key.split("/")[-1][:34], box, got, "OK" if ok else "** FAIL **", undist,
                 ("  ← " + _err) if (not ok and _err) else ""))
    tick("智能对象替换+对齐 x%d" % len(targets))

    # ---- 小图槽：原图入册（原始像素 → PS 自由变换 cover 到槽位框；溢出由「固定显示窗口」组蒙版裁）----
    aux_jobs = job.get("aux") or []
    for i, rec in enumerate(roles.get("aux", [])):
        if i >= len(aux_jobs):
            break
        keys = files.get("aux") or []
        src = keys[i] if i < len(keys) else (aux_jobs[i] or {}).get("src")
        if not src or not os.path.exists(src):
            print("   ! aux%d 素材缺失：%s" % (i + 1, src))
            continue
        key = rec["path"]
        box = rec["bounds"]
        # 2026-11-05 需求124：小图窗口有「独立边框」（细白圆环）时，图片要内缩几像素，
        # 否则图片圆正好内切窗口、把边框盖死（成品看不到白环，与母版不一致）。
        # job.aux[i].inset = 像素（各边等量内缩）。
        _ins = float((aux_jobs[i] or {}).get("inset") or 0)
        if _ins > 0:
            box = [box[0] + _ins, box[1] + _ins, box[2] - _ins, box[3] - _ins]
        # E142：crop 只用于自由变换取景，源仍是整张原图（原图入册）
        c, msg = fit_original(ps, key, src, (aux_jobs[i] or {}).get("crop"), box, cover=True)
        ok = bool(c)
        print("   小图%d %-26s box=%s %s ← %s"
              % (i + 1, key.split("/")[-1][:26], [round(v, 1) for v in box],
                 "OK" if ok else "** FAIL **", msg))
    if aux_jobs:
        tick("小图原图入册 x%d" % min(len(aux_jobs), len(roles.get("aux", []))))

    # ---- 主商品：原图入册（原始素材灌成新智能对象，压在 01_ 之上、文案/小图之下）----
    # 视觉等价于旧的 PIL 合成，但 PSD 里保留原始像素，可随时再变换；
    # 位移后露出的那条窄带仍由下面的 01_（PIL 合成，含边缘补墙）兜住。
    hero_src = (job.get("composite") or {}).get("src")
    if (comp_mode and hero_src and os.path.exists(hero_src)
            and roles.get("hero") and not center_only):
        # 2026-11-05：母版主图 SO 被栅格化时 roles 里没有 hero（改由上面的 place_image 兜底），
        # 这里跳过「原图入册」二次置入，避免同一张照片叠两层。
        hkey = roles["hero"]["path"]
        hname = "01T_主商品_原图（原始像素）"
        # E208（2026-11-25 F645 主图1-5 A/B 失真，厅长指出）：这一段跑在**母版文档**里
        # （本函数里 CW/CH 已被重置为 spec["canvas"]，800×800 之类），
        # 文档最后才 resizeImage 到交付尺寸。所以 box 用母版画布（正确），
        # 但 **shift 是成品尺度**，必须 ÷ K 换算回母版尺度；
        # 不除会让位移被放大 K 倍 —— 800→1200 时 K=1.5，位移 248 实际变 372，
        # 裤子左缘从 164 掉到 40，A/B 看起来「不相等」，人物也被放大/裁头。
        # K=1 的图（视频图 / 长图 / M73）不受影响。
        hbox = [0.0, 0.0, float(CW), float(CH)]
        try:
            _K = max(1.0, float(job["canvas"][0]) / float(CW))
        except (TypeError, ValueError, ZeroDivisionError, KeyError):
            _K = 1.0
        dxm = float((job.get("composite") or {}).get("shift_x", 0) or 0) / _K
        dym = float((job.get("composite") or {}).get("shift_y", 0) or 0) / _K
        # E251（2026-12-04 补）：**平铺图**（fit=flat）同理 —— 服装位 contain + 同源补背景
        # 已经在 composite 里做完，01T 必须置入**这张合成图**；如果照旧置入原始素材，
        # 照片会按 cover 铺满画布，把「服装位」和底部文案一起顶掉（1000019 主图2/S09 实测：
        # 毛衣铺满整幅、压住品牌字）。
        # 2026-12-13 厅长（1000165 主图2/视频图2 商品消失）：`composite.fit="contain"`
        # （S17 直入口径）原来**不在**这个列表里 → 置入用的是 3500 原素材、而母版主商品 SO
        # 已被提前隐藏 → 商品整张不见（只剩火焰素材在右下角）。
        # 合成图（build_composite 已按画布算好 1200×1200）才是要置入的东西 → 纳入列表。
        _cmpj = job.get("composite") or {}
        _is_flat_fit = str(_cmpj.get("fit") or "") in (
            "flat", "hero_full", "cover_crop", "shift_extend", "pad_lr",
            "contain", "cover")  # 后四个：内容已画进合成图
        # 2026-12-18 厅长（232 视频图1）：3:4 衍生图 composite **没有 fit 键**（用默认
        # cover+位移+fill 补边）→ 上面列表不含 → 置入的是**原始素材**（1:1 居中+左移，
        # 右缘只到 709）→ 右侧 41px 露出 `00B_纯白背景`；合成图里 fill 补的灰边白做了。
        # 只要有位移且有合成图，就置入合成图（含边缘补背景）。
        if (not _is_flat_fit) and int(float(_cmpj.get("shift_x", 0) or 0)) != 0 \
                and files.get("composite"):
            _is_flat_fit = True
        if roles.get("_hero_raster") or _is_flat_fit or (
                str((job.get("composite") or {}).get("fit") or "") == "pad_lr"):
            # 栅格化/平铺兜底：composite 里**已经**做过位移+补边，这里直接整幅置入，
            # 位移必须归零（再叠一次 dx 会在右侧留一条白带）。
            hero_src = files.get("composite") or hero_src
            dxm = dym = 0.0
            hname = ("01T_主商品_合成（原图层已栅格化）" if roles.get("_hero_raster")
                     else ("01T_主商品_合成（满幅入册）"
                           if str((job.get("composite") or {}).get("fit") or "") == "hero_full"
                           else "01T_主商品_合成（平铺服装位）"))
        # 原图太大时按 HERO_MAX_SCALE×交付尺寸封顶（PSD 里要存一份显示栅格，像素越多体积越爆）
        try:
            _im = Image.open(hero_src)
            _cap = int(round(float(job["canvas"][0]) * HERO_MAX_SCALE))
            if _im.width > _cap:
                _p = os.path.join(outdir, "hero_orig_%d.jpg" % _cap)
                _k = _cap / float(_im.width)
                _im.convert("RGB").resize((_cap, int(round(_im.height * _k))), _lanczos()) \
                    .save(_p, quality=100, subsampling=0)
                print("   主商品原图 %dx%d → 封顶 %dx%d（%.1f×交付，PSD 体积控制）"
                      % (_im.width, _im.height, _cap, int(round(_im.height * _k)), HERO_MAX_SCALE))
                hero_src = _p
        except Exception as _e:  # noqa: BLE001
            print("   ! 原图封顶失败（按原样置入）：%s" % _e)
        # 2026-12-10 厅长（1000119 主图3/5「背景柜子」）：透明区 RGB 刷白，
        # 避免 PNG 抠图残留的灰图案被原图入册露出来
        hero_src = white_alpha_rgb(hero_src)
        # 同批：母版主商品 SO 的**示例图**（格纹外套/柜子背景）会从蒙版外露出来，
        # 新合成的层压在它上方也盖不住 → 先把原 SO 隐藏（S18 一直是这么做的）。
        if not job.get("center_only"):
            try:
                _hp = str((roles.get("hero") or {}).get("path") or "")
                if _hp:
                    ps.set_visible(_hp, False)
                    print("   母版主商品 SO 已隐藏（避免示例图残影）：%s" % _hp)
            except Exception as _e:  # noqa: BLE001
                print("   ! 隐藏主商品 SO 失败：%s" % _e)
        try:
            rr = hero_original(ps, hkey.split("/")[-1], hero_src, hbox, dx=dxm, dy=dym, name=hname)
        except Exception as e:  # noqa: BLE001
            rr = "ERR %s" % e
        print("   主商品原图 %-22s %s（内容=原始素材，位移 %+.0f/%+.0f 母版px）"
              % (hname[:22], rr, dxm, dym))
        tick("主商品原图入册")

    # 2026-12-13（171 M87）：主商品走了 `01T_主商品_合成`（全幅），会把**小图槽整个盖住**
        # → 成品里两个小框只剩边框。这里把已填的小图层提到 01T 之上。
        try:
            _jsx = r"""
(function(){
  var d = app.activeDocument, top = null;
  for (var i=0;i<d.layers.length;i++){ if (d.layers[i].name.indexOf("01T_") === 0) { top = d.layers[i]; break; } }
  if (!top) return "no01T";
  var moved = 0, keys = %s;
  for (var k=0;k<keys.length;k++){
    var nm = keys[k], hit = null;
    for (var j=0;j<d.layers.length;j++){ if (d.layers[j].name === nm) { hit = d.layers[j]; break; } }
    if (hit) { hit.move(top, ElementPlacement.PLACEBEFORE); moved++; }
  }
  return "moved=" + moved;
})();
"""
            _keys = [str((r.get("path") or "")).split("/")[-1] for r in roles.get("aux", [])]
            print("   小图置顶：%s" % ps.run_jsx(_jsx % json.dumps(_keys, ensure_ascii=False)))
        except Exception as _e:  # noqa: BLE001
            print("   ! 小图置顶失败：%s" % str(_e)[:60])

    # 隐藏指定层（如「是否加火焰组件=否」时隐藏火焰组）
    # 2026-12-13（171 M87）：母版改过层名后，旧计划里的路径可能已不存在 →
    # JSX 抛「没有这种元素」会**整步失败**（导出都没做）。这里改成**容错跳过**并记账。
    for pth in (job.get("hide_layers") or []):
        try:
            r = jsx_set_visible(ps, pth, False)
        except Exception as _e:  # noqa: BLE001
            r = "MISS(%s)" % str(_e)[:30]
        print("   隐藏层 %s -> %s" % (pth.split("/")[-1][:40], r))

    # 显示指定层（如「是否加火焰组件=是」时强制打开火焰组，防母版被改成隐藏）
    for pth in (job.get("show_layers") or []):
        try:
            r = jsx_set_visible(ps, pth, True)
        except Exception as _e:  # noqa: BLE001
            r = "MISS(%s)" % str(_e)[:30]
        print("   显示层 %s -> %s" % (pth.split("/")[-1][:40], r))

    # 组件整体平移（用户指定：如「右侧小图组件上移 N px」）
    for mv in (job.get("shift_layers") or []):
        r = jsx_translate(ps, mv["path"], mv.get("dx", 0), mv.get("dy", 0))
        print("   组件平移 %-30s dx=%+.1f dy=%+.1f -> %s"
              % (mv["path"].split("/")[-1][:30], mv.get("dx", 0), mv.get("dy", 0), r))
    if job.get("shift_layers"):
        tick("组件平移 x%d" % len(job["shift_layers"]))

    # 文案（含字体映射）
    # E81：背景深色 → 文案翻纯白（只对走 composite 的图，即主图族）
    _comp = (assets or {}).get("composite")
    if comp_mode and _comp is not None:
        plan = auto_white_on_dark(_comp, plan, spec,
                                  zones=job.get("zone_scale_layers"))
    # 2026-12-11（S17 photo_only）：只替换素材，除了写文案，后面的居中/正片叠底/夹回画布
    # 全部跳过 —— 任何一步动到底部英文层都会复现「竖条残影」。
    applied = [] if job.get("photo_only") else apply_texts(ps, plan, canvas=spec.get("canvas"))
    if any(a.get("font_fixed") for a in applied):
        print("   字体修正:", [a["font_fixed"] for a in applied if a.get("font_fixed")])
    tick("文案写入 %d 条" % len(applied))

    # 装饰/图标层的白色底衬 → 正片叠底（2026-10-26 用户：多个模板组件下面有白底）
    for pth in (job.get("multiply_layers") or []):
        try:
            _r = jsx_set_blend(ps, pth, "MULTIPLY")
        except Exception as exc:                      # noqa: BLE001
            print("   ! 正片叠底失败 %s：%s" % (pth.split("/")[-1][:24], exc))
            continue
        if str(_r).lower() != "ok":
            # E147：清单是按另一套母版算的 → 层名对不上，PS 侧什么也没做，白底会留在成品上。
            print("   ! 正片叠底未生效（层名对不上？）%s → %s" % (pth.split("/")[-1][:28], _r))
    if job.get("multiply_layers"):
        tick("装饰层正片叠底 x%d" % len(job["multiply_layers"]))

    # E235/E184：M71 色卡（改色 + 3 字左延 + 字号写回；仅 M71 + 网页端需求）
    _fix_m71_chips(ps, job, spec)

    # 每个文字层回到**自己母版 bbox 的水平中心**（M27 黄/黑底、M50 英文位置不居中的根因）
    if job.get("center_texts"):
        n_c = 0
        for a in applied:
            pth = a.get("path")
            if not pth or a.get("hidden"):
                continue
            if _free_extend_chars(job.get("master"), str(pth).split("/")[-1]):
                continue        # 自由延展标题：保持左缘不动、向右延伸，不做收窄/居中
            try:
                fit_into(ps, pth, spec, job.get("master"))   # 先收窄到母版宽度，再回中心
                if center_one(ps, pth, spec):
                    n_c += 1
            except Exception as exc:                  # noqa: BLE001
                print("   ! 居中失败 %s：%s" % (pth.split("/")[-1][:24], exc))
        tick("文字按母版中心对齐 x%d" % n_c)

    # 行对齐（§4）
    aw = (job.get("texts") or {}).get("align_width")
    if aw and len(aw) >= 2:
        paths = []
        for k in aw:
            hit = [p["path"] for p in plan if k in p["path"]]
            if hit:
                paths.append(hit[0])
        if len(paths) >= 2:
            align_rows(ps, [paths])
            tick("行对齐 x%d" % (len(paths) - 1))

    # 标题行水平中心统一（E1：字数 ≠ 母版字数时必须做；只平移不改字距）
    ac = (job.get("texts") or {}).get("align_center")
    if ac and len(ac) >= 2:
        paths = []
        for k in ac:
            hit = [p["path"] for p in plan if k in p["path"]]
            if hit:
                paths.append(hit[0])
        if len(paths) >= 2:
            # 目标中心取母版原始 bounds 的中心均值（换字后行宽会变，不能拿当前值算）
            tb = {t["path"]: t for t in spec.get("texts", [])}
            cs = [(tb[p]["bounds"][0] + tb[p]["bounds"][2]) / 2.0 for p in paths if p in tb]
            cx0 = (sum(cs) / len(cs)) if cs else None
            if cx0 is not None:
                print("   母版标题中心 cx=%.1f（%d 行）" % (cx0, len(cs)))
            else:
                print("   母版标题中心未知，回落当前行中心均值")
            align_center(ps, [paths], cx=cx0)
            tick("标题居中 x%d" % len(paths))

    # E105（2026-10-29 用户规定）：**所有标签 / 小字文案相对其底衬水平居中**。
    # 放在标题居中之后、画布缩放之前（此时坐标系还是母版尺寸，spec 的 bounds 直接可用）。
    n_lab = 0
    for pr in ([] if job.get("photo_only") else label_center_pairs(spec)):
        try:
            r = _measure_row(ps, pr["text"])
            if not r:
                continue
            sb = pr["bounds"]
            scx = (sb[0] + sb[2]) / 2.0
            tcx = (r["x1"] + r["x2"]) / 2.0
            dx = scx - tcx
            if abs(dx) > 0.5:
                ps.transform_xy(pr["text"], dx=dx, dy=0)
                print("   标签居中 %-20s dx=%+6.1f（底衬中心 %.1f）"
                      % (pr["text"].split("/")[-1][:20], dx, scx))
            n_lab += 1
        except Exception as exc:                       # noqa: BLE001
            print("   ! 标签居中失败 %s：%s" % (pr["text"].split("/")[-1][:20], exc))
    if n_lab:
        tick("标签相对居中 x%d" % n_lab)

    # E165（2026-11-06 用户二次指出「文字压住主体」）：位移被 E161 夹住后，
    # 人物右缘仍越过右侧文案区 → 把「文案 / 装饰 / 火焰」整组以文案右缘为锚等比收窄。
    # 必须放在所有 set_text / fit / 居中做完之后、画布缩放之前（此时仍是母版坐标系）。
    for sc in (job.get("zone_scale_layers") or []):
        px = sc.get("percent_x", sc.get("percent", 100))
        py = sc.get("percent_y", sc.get("percent", 100))
        r = ps.transform_xy(sc["path"], percent_x=px, percent_y=py,
                             dx=sc.get("dx", 0), dy=sc.get("dy", 0),
                             anchor=sc.get("anchor", "center"))
        print("   文字避让 %-30s x%s%%/y%s%% dx=%+.1f -> %s"
              % (sc["path"].split("/")[-1][:30], px, py, sc.get("dx", 0), r))
    if job.get("zone_scale_layers"):
        tick("右侧组件避让 x%d" % len(job["zone_scale_layers"]))

    # 2026-11-23：修复工单的 AI 参数（文字层移动/缩放）。
    # 与 zone_scale_layers 同一坐标系（母版像素、画布缩放之前），由工单诊断给出、服务端钳制过。
    for to in (job.get("text_ops") or []):
        tx = to.get("percent_x", 100)
        ty = to.get("percent_y", 100)
        r = ps.transform_xy(to["path"], percent_x=tx, percent_y=ty,
                            dx=to.get("dx", 0), dy=to.get("dy", 0),
                            anchor=to.get("anchor", "center"))
        print("   文字微调 %-26s x%s%%/y%s%% dx=%+.0f dy=%+.0f -> %s"
              % (to["path"].split("/")[-1][:26], tx, ty,
                 to.get("dx", 0), to.get("dy", 0), r))
    if job.get("text_ops"):
        tick("文字微调 x%d" % len(job["text_ops"]))

    # 2026-11-23（E170 纯平移把主图1 小图铺坏：只出一半、右半截空白）：
    # 这段重铺是为「组做了 scalePercent」准备的 —— 缩放后 PS 会按旧盒子重新栅格化 SO。
    # **纯平移（100%/100%）时组内 SO 本来就跟着组走，再重铺一次等于把内容按文档坐标又摆一遍，
    # 与已平移的组错开 → 小图被组蒙版裁掉一半。所以只有真发生缩放时才重铺。
    _zlayers = job.get("zone_scale_layers") or []
    _need_repour = any(
        abs(float(_z.get("percent_x", 100)) - 100) > 0.5
        or abs(float(_z.get("percent_y", 100)) - 100) > 0.5
        for _z in _zlayers)
    if _need_repour and job.get("aux"):
        _zb = {}
        for _z in _zlayers:
            _gb = next((s.get("bounds") for s in (spec.get("sets") or [])
                        if s.get("path") == _z.get("path")), None)
            if _gb:
                _zb[_z["path"]] = (_gb, float(_z.get("percent_x", 100)) / 100.0,
                                   float(_z.get("dx") or 0), float(_z.get("dy") or 0))
        _nfix = 0
        for _i, _rec in enumerate(roles.get("aux") or []):
            if _i >= len(aux_jobs) or _i >= len(files.get("aux") or []):
                break
            _z = next((v for k, v in _zb.items()
                       if str(_rec.get("path", "")).startswith(k + "/")), None)
            _b = _rec.get("bounds") or [0, 0, 0, 0]
            if not _z or _b[2] <= _b[0]:
                continue
            _gb, _k, _dx, _dy = _z
            _cx, _cy = (_gb[0] + _gb[2]) / 2.0, (_gb[1] + _gb[3]) / 2.0
            _nb = [(_b[0] - _cx) * _k + _cx + _dx, (_b[1] - _cy) * _k + _cy + _dy,
                   (_b[2] - _cx) * _k + _cx + _dx, (_b[3] - _cy) * _k + _cy + _dy]
            try:
                fit_original(ps, _rec["path"], files["aux"][_i],
                             (aux_jobs[_i] or {}).get("crop"), _nb, cover=True)
                _nfix += 1
            except Exception as exc:                 # noqa: BLE001
                print("   ! 小图重铺失败 %s：%s" % (_rec["path"].split("/")[-1][:16], exc))
        if _nfix:
            print("   小图按收窄后的窗口重铺 x%d" % _nfix)

    # 2026-11-21（HK26819 视频图2：英文小字右缘 761 > 画布 750，被切 11px）：
    # 所有文字在「居中/避让」全部做完后统一夹一次画布内。只处理轻微溢出（≤8% 画布宽），
    # 避免把版式问题掩盖成静默横移；大溢出只报警，交给人换素材/换模板。
    _clamped = 0
    for _t in ([] if job.get("photo_only") else (spec.get("texts") or [])):
        _p = _t.get("path") or ""
        if not _p:
            continue
        try:
            _r = _measure_row(ps, _p)
        except Exception:                       # noqa: BLE001
            continue
        if not _r:
            continue
        _W = float(spec["canvas"][0])
        _over_r = _r["x2"] - (_W - 2)
        _over_l = 2 - _r["x1"]
        if _over_r <= 0 and _over_l <= 0:
            continue
        _dx = -_over_r if _over_r > 0 else _over_l
        if abs(_dx) > _W * 0.08:
            print("   ! 文字出画布 %-18s 超出 %.0fpx（>8%%）→ 不自动移，请查版式/换模板"
                  % (_p.split("/")[-1][:18], abs(_dx)))
            continue
        try:
            ps.transform_xy(_p, dx=_dx)
            _clamped += 1
            print("   文字夹回画布 %-18s dx=%+.1f（原右缘 %.0f / 画布 %.0f）"
                  % (_p.split("/")[-1][:18], _dx, _r["x2"], _W))
        except Exception as exc:                # noqa: BLE001
            print("   ! 文字夹回失败 %s：%s" % (_p.split("/")[-1][:18], exc))
    if _clamped:
        tick("文字夹回画布 x%d" % _clamped)

    # 画布缩放
    if job.get("canvas") and list(job["canvas"]) != list(spec["canvas"]):
        tw, th = job["canvas"]
        ps.run_jsx("app.activeDocument.resizeImage(%d,%d,app.activeDocument.resolution,ResampleMethod.BICUBIC);'ok';" % (tw, th))
        tick("画布 %s -> %s" % (spec["canvas"], job["canvas"]))

    # E102（2026-10-29 需求96 · 2721 · M14）：hide_layers 是在**文案写入之前**执行的，
    # 但 PS 在后续 set_text / fit / 居中的过程中会把一部分隐藏层重新点亮
    # （实测：`03_色块边框与装饰/火焰_独立装饰`、`火焰文字01/02` 三项在导出时又变 visible=True，
    #  成品右下角留着火球 +「常规/加绒可选」徽章，而飞书「主图火焰组件」明明是「否」）。
    # → 导出前对 hide_layers 再压一遍，保证成品与飞书字段一致。
    if job.get("hide_layers"):
        _n_rh, _bad_rh = 0, []
        for pth in job["hide_layers"]:
            r = jsx_set_visible(ps, pth, False)
            if r == "ok|false":
                _n_rh += 1
            elif r:
                _bad_rh.append("%s->%s" % (pth.split("/")[-1][:20], r))
        print("   导出前再隐藏 x%d（E102）%s" % (_n_rh, ("  未压住：" + "；".join(_bad_rh)) if _bad_rh else ""))
        if _bad_rh:
            tick("导出前再隐藏（有 %d 层未压住）" % len(_bad_rh))
        else:
            tick("导出前再隐藏 x%d" % _n_rh)

    if os.environ.get("PSRUN_NO_PSD") != "1":
        ps.save_as(job["out_psd"])
    _m0 = os.path.getmtime(job["out_jpg"]) if os.path.exists(job["out_jpg"]) else 0
    ps.export(job["out_jpg"], fmt="jpg", quality=100)
    _wait_written(job["out_jpg"], _m0, timeout=20)
    if job.get("photo_only"):
        # S17「只替换素材」：清掉底部文字残影（等宽暗条），不影响商品触底的图
        for _o in (job.get("out_jpg"),):
            if _o and os.path.exists(_o):
                _clean_bottom_strip(_o)
    tick("导出 PSD + JPG")

    # 自检
    rep = verify(ps, spec, job, assets, plan)
    tick("自检")
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    return rep


def verify(ps, spec, job, assets, plan=None):
    rep = {"size": None, "texts_left_from_master": [], "master_kept": [], "all_texts": {}}
    from PIL import Image as _I
    if os.path.exists(job["out_jpg"]):
        im = _I.open(job["out_jpg"])
        rep["size"] = list(im.size)
        rep["size_ok"] = list(im.size) == list(job["canvas"])
        rep["jpg_bytes"] = os.path.getsize(job["out_jpg"])
    explicit = set()
    for p in (plan or []):
        if p.get("path") and p.get("value") is not None:
            explicit.add(p["path"].split("/")[-1])
    cur = read_text_layers(ps, spec)
    rep["all_texts"] = {k.split("/")[-1]: v.get("text") for k, v in cur.items()
                        if "注释" not in k}
    for t in spec["texts"]:
        if "注释" in t["path"]:
            continue
        key = t["path"].split("/")[-1]
        v = [x.get("text") for k, x in cur.items() if k.split("/")[-1] == key]
        if v and v[0] == t.get("text"):
            item = {"layer": key, "still": v[0]}
            if key in explicit:
                rep["master_kept"].append(item)
            else:
                rep["texts_left_from_master"].append(item)
    rep["text_replace_ok"] = len(rep["texts_left_from_master"]) == 0
    return rep


if __name__ == "__main__":
    _T0[0] = time.time()
    with io.open(sys.argv[1], encoding="utf-8", errors="replace") as fp:
        job = json.load(fp)
    run(job, dry="--dry" in sys.argv)
    print("== 总耗时 %.1fs" % (time.time() - _T0[0]))
# ── 已实现规则索引（2026-11-25 核对）──────────────────────────────────────
#   E6   隐藏组不得点亮 / 制作规范层不进成品  → 1064 行（00_制作规范 / 99_原图参考 置 visible=False）
#   E20  母版命名 / 官方比例模板            → 1063 行
#   E55  小图槽位「素材优先」                → 2277 行
#   E78  火焰组件开关（飞书字段直控）         → 2336 行
#   E149 M70/M73 母版：主商品 SO 叫「01_主图像与背景」 → 847 行

