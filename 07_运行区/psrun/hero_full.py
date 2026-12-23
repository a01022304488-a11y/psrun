# -*- coding: utf-8 -*-
"""满幅入册（hero_full）：素材等比 contain 到满幅、**不裁左右**、不左右位移。

2026-12-07 厅长定稿，适用于 1:1 / 2:3 / 3:4 全部画幅、上衣模板 S01–S16：

  1. 素材等比放大/缩小到**满幅**（contain，不裁任何一边）
  2. 看底部文字/组件是否压住**服装** → 压住就整体上移
  3. 上/下露出的空位**逐列拉边**补（取原图最外圈一行像素向下/向上延伸成条纹；
     左右同理）—— 用背景色、不用服装边缘色，见 E274
  4. 左右不补（那里本来就是模板自己的背景）

服装底边识别（避免按素材底算导致上移过多）：
  · 颜色阈值优先 45（只留与背景差异大的主体），云纹/浅阴影被排除；
    浅色服装差不够大时回落到 14
  · scipy 连通域找**最大块**（= 服装主体）
  · 块内再按「行宽占比 > 25%」过滤，窄的装饰行不算

实测 1000091：主图4 上移 136 → 57px、主图5 136 → 97px，标题不再被裁、文字不压服装。
"""
from __future__ import annotations

from PIL import Image


def _lanczos():
    try:
        return Image.Resampling.LANCZOS
    except AttributeError:          # 老 Pillow
        return Image.LANCZOS


def garment_bottom_ratio(im, tol_hi=45, tol_lo=14, row_wide=0.25):
    """服装主体底边占素材高的比例（0–1）。识别失败返回 None。"""
    try:
        import numpy as np
        from scipy import ndimage
    except Exception:               # noqa: BLE001
        return None
    try:
        a = np.asarray(im.convert("RGB")).astype(int)
        H, W, _ = a.shape
        k = max(4, min(H, W) // 20)
        cn = [a[:k, :k], a[:k, -k:], a[-k:, :k], a[-k:, -k:]]
        bg = np.median(np.concatenate([c.reshape(-1, 3) for c in cn]), axis=0)
        # 2026-12-08 厅长：「把上衣的底部测量出来」—— 只判「与背景差异大」不够，
        # 场景图里挂的衣服/木柜也会被算进去 → 服装底被测得偏上 → 上移过多。
        # 加**饱和度**条件：服装（尤其红/蓝/黑面料）饱和度明显高于木质背景。
        _mx = np.maximum(a.max(axis=2), 1)
        _sat = (a.max(axis=2) - a.min(axis=2)) / _mx
        # 饱和度阈值 0.5：红/蓝/绿面料 sat≈0.7-0.9，木地板/米色背景 sat≈0.3-0.4
        m = (np.abs(a - bg).max(axis=2) > tol_hi) & (_sat > 0.5)
        if m.sum() < 0.03 * H * W:                     # 浅色/低饱和服装 → 回落
            m = np.abs(a - bg).max(axis=2) > tol_lo
        if not m.any():
            return None
        # 2026-12-08 厅长：「主图3 就算不上移，上衣也压不住文字」——
        # 最大连通块会把「服装 + 地板/背景」连成一体，底边被拉到素材底 → 误判需要上移。
        # 改成：直接按**行**看「与背景差异大且饱和度高」的像素占比，
        # 只有占比够宽（服装很宽）的行才算服装，取最后一行。
        # 2026-12-08 厅长：「主图3 就算不上移，上衣也压不住文字」——
        # 光靠「与四角背景差异大 + 高饱和」会把**木地板**也算进服装（sat≈0.55）。
        # 改成：先在高饱和像素里找**主色**（= 服装面料色），只认接近主色的像素。
        try:
            _fg = a[m]
            if len(_fg) > 500:
                _q = (_fg // 32) * 32
                _cs, _ct = np.unique(_q.reshape(-1, 3), axis=0, return_counts=True)
                _mc = _cs[int(np.argmax(_ct))]
                m2 = (np.abs(a - _mc).max(axis=2) < 64) & (_sat > 0.5)
                if m2.sum() > 0.03 * H * W:
                    m = m2
        except Exception:               # noqa: BLE001
            pass
        # 只看**中间 60% 宽度**：角落里的礼物盒/道具会被误算进服装
        _cx0, _cx1 = int(W * 0.20), int(W * 0.80)
        row = m[:, _cx0:_cx1].mean(axis=1)
        gr = np.where(row > row_wide)[0]
        if len(gr):
            return float(gr.max() + 1) / float(H)
        # 兜底：整块非背景的底
        ys = np.where(m.any(axis=1))[0]
        return float(ys.max() + 1) / float(H) if len(ys) else None
    except Exception:               # noqa: BLE001
        return None


def trim_white(im, tol=14):
    """白底素材：按**服装边缘**（最大连通块 bbox）裁，不是按素材边缘。

    2026-12-08 厅长：「要根据服装的边缘裁，不能根据素材的边缘裁」——
    素材里的装饰/阴影会把内容 bbox 撑大，按内容裁服装还是偏小。
    四角不是近白（模特/场景图）→ 原样返回，不裁。
    """
    try:
        import numpy as np
        a = np.asarray(im.convert("RGB")).astype(int)
        H, W, _ = a.shape
        k = max(4, min(H, W) // 20)
        cn = [a[:k, :k], a[:k, -k:], a[-k:, :k], a[-k:, -k:]]
        for c in cn:
            # np.median 不带 axis 会返回标量，.min() 抛 AttributeError → 被 except 吞掉
            # → 永远「不裁」。必须按 axis=0 求每个通道的中位数。
            if float(np.median(c.reshape(-1, 3), axis=0).min()) < 235:
                return im                                        # 四角不是白 → 不是白底图
        m = np.abs(a - 255).max(axis=2) > tol
        if not m.any():
            return im
        # 2026-12-08 厅长：**要根据服装的边缘裁，不能根据素材的边缘裁**。
        # 素材里的装饰/阴影/小图会把内容 bbox 撑大 → 裁完服装还是偏小。
        # 用连通域取最大块（= 服装主体）的 bbox。
        try:
            from scipy import ndimage
            lab, n = ndimage.label(m)
            if n > 0:
                sz = ndimage.sum(m, lab, range(1, n + 1))
                big = 1 + int(np.argmax(sz))
                ys = np.where((lab == big).any(axis=1))[0]
                xs = np.where((lab == big).any(axis=0))[0]
            else:
                ys = np.where(m.any(axis=1))[0]
                xs = np.where(m.any(axis=0))[0]
        except Exception:               # noqa: BLE001
            ys = np.where(m.any(axis=1))[0]
            xs = np.where(m.any(axis=0))[0]
        pad = 2
        y0, y1 = max(0, int(ys.min()) - pad), min(H, int(ys.max()) + 1 + pad)
        x0, x1 = max(0, int(xs.min()) - pad), min(W, int(xs.max()) + 1 + pad)
        if (y1 - y0) < H * 0.2 or (x1 - x0) < W * 0.2:        # 裁得太狠 → 不裁
            return im
        return im.convert("RGB").crop((x0, y0, x1, y1))
    except Exception:               # noqa: BLE001
        return im


def edge_colors(im):
    """素材顶边 / 底边中位色（补背景用）。"""
    import numpy as np
    a = np.asarray(im.convert("RGB").resize((max(8, im.width // 8),
                                             max(8, im.height // 8)))).astype(int)
    top = tuple(int(v) for v in np.median(a[:2].reshape(-1, 3), axis=0))
    bot = tuple(int(v) for v in np.median(a[-2:].reshape(-1, 3), axis=0))
    return top, bot


def avoid_region(W, H, boxes, pad=12):
    """按「文字 + 组件」的 bounds 算素材可用区（避开所有会压到服装的元素）。

    2026-12-08 厅长：文字**和组件**都要避让（E165 / E169），不能只看底部。
    规则：每个元素按它主要落在哪个半区，把对应那条边收进来 ——
      左侧元素 → 可用区左边界右移；右侧 → 右边界左移；
      顶部 → 上边界下移；底部 → 下边界上移。
    """
    x0, y0, x1, y1 = 0.0, 0.0, float(W), float(H)
    for b in (boxes or []):
        try:
            bx0, by0, bx1, by1 = [float(v) for v in b[:4]]
        except Exception:               # noqa: BLE001
            continue
        if bx1 - bx0 <= 1 or by1 - by0 <= 1:
            continue
        cx, cy = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
        # 每个元素**只收一条边**：按中心点离四条边谁最近决定。
        # （原来上下左右各判一次，左侧那列图标会同时把 y0 和 y1 收成负数 →
        #   触发「可用区太小」保护 → 整幅不避让，1000099 实测。）
        d_l, d_r, d_t, d_b = cx, W - cx, cy, H - cy
        m = min(d_l, d_r, d_t, d_b)
        if m == d_l:
            x0 = max(x0, bx1 + pad)
        elif m == d_r:
            x1 = min(x1, bx0 - pad)
        elif m == d_t:
            y0 = max(y0, by1 + pad)
        else:
            y1 = min(y1, by0 - pad)
    # 可用区太小（被挤掉 40% 以上）就不收，避免素材缩成一丁点
    if (x1 - x0) < W * 0.4 or (y1 - y0) < H * 0.4:
        return [0.0, 0.0, float(W), float(H)]
    return [x0, y0, x1, y1]


def _edge_color(im, side):
    import numpy as np
    a = np.asarray(im.convert("RGB").resize((max(8, im.width // 8),
                                             max(8, im.height // 8)))).astype(int)
    col = {"left": a[:, :2], "right": a[:, -2:]}[side]
    return tuple(int(v) for v in np.median(col.reshape(-1, 3), axis=0))


def hero_full_img(src, W, H, text_top=None, gap=20, outside=(255, 255, 255), boxes=None,
                  trim=True, mode="contain", plain_bg=False, edge="stretch"):
    """生成满幅入册的合成图。

    src      : 素材路径或 PIL.Image
    W, H     : 目标画布（交付尺寸）
    text_top : 底部文字/组件顶边 y（交付坐标）；None = 不做避让
    gap      : 服装底与文字顶的最小间隙（spec 文字框比可见像素小约 20px，默认 40）
    outside  : 左右/窗口外填的模板背景色

    返回 (PIL.Image, shift_px)；shift_px > 0 表示上移了多少像素。
    """
    # 2026-12-10 厅长（1000119 主图3/5）：RGBA 素材的**透明区 RGB 可能是抠图残留**
    #（实测透明区均值 219、标准差 74 = 灰色斜条图案），直接 convert("RGB") 会把它
    # 当成实色画进合成图 → 服装旁多出「柜子」。先把透明区刷成纯白再转 RGB。
    _raw = Image.open(src) if isinstance(src, str) else src
    if _raw.mode in ("RGBA", "LA", "P"):
        try:
            import numpy as _np
            _rgba = _raw.convert("RGBA")
            _arr = _np.array(_rgba)
            _m = _arr[..., 3] < 10
            if _m.any():
                _rgb = _arr[_m][:, :3]
                if float(_rgb.mean()) < 250 or float(_rgb.std()) > 3:
                    _arr[_m] = [255, 255, 255, 0]
                    print("   透明区 RGB 刷白（透明区均值 %.0f、标准差 %.0f）"
                          % (float(_rgb.mean()), float(_rgb.std())))
                _rgba = Image.fromarray(_arr, "RGBA")
            im = _rgba.convert("RGB")
        except Exception:          # noqa: BLE001
            im = _raw.convert("RGB")
    else:
        im = _raw.convert("RGB")
    _im0 = im
    if trim:                                             # 白底先裁到服装边缘
        im = trim_white(im)
    if im.size != _im0.size:
        print("   裁白边 %dx%d → %dx%d（只裁到上衣边缘）"
              % (_im0.size[0], _im0.size[1], im.size[0], im.size[1]))
    SW, SH = im.size
    # 文字 + 组件都要避让：先把可用区收出来（boxes 已是交付坐标）
    rx0, ry0, rx1, ry1 = avoid_region(W, H, boxes)
    rw, rh = max(1.0, rx1 - rx0), max(1.0, ry1 - ry0)
    if mode == "width":
        # 2026-12-08 厅长（S17 视频图/长图）：素材和模板**左右边框对齐**（按宽铺满）、
        # **上下居中**，上下缺口按素材边缘像素颜色补。不裁左右、不缩成一小块。
        sc = rw / float(SW)
        nw, nh = int(round(rw)), int(round(SH * sc))
        small = im.resize((nw, nh), _lanczos())
        px = int(round(rx0))
        py = int(round((H - nh) / 2.0))          # 相对**画布**上下居中（不是可用区）
    else:
        sc = min(rw / float(SW), rh / float(SH))
        nw, nh = int(round(SW * sc)), int(round(SH * sc))
        small = im.resize((nw, nh), _lanczos())
        px = int(round(rx0 + (rw - nw) / 2.0))
        py = int(round(ry0 + (rh - nh) / 2.0))

    shift = 0
    if text_top and mode != "width":
        cb = garment_bottom_ratio(im)
        bottom = py + (cb * nh if cb is not None else nh)
        over = bottom - (float(text_top) - float(gap))
        if over > 0:
            shift = int(round(over))
            py -= shift
    # 四周缺口统一补素材边缘色（左右因为避让组件也会露出空位）
    _lr = (px > 0) or (px + nw < W)

    # 2026-12-10 厅长：透明素材（主图3/5 这类）**不用补背景**，缺口直接填纯白
    #（原来按素材顶/底/左边色补，透明区转 RGB 后是黑，会把白底补成黑块）
    if plain_bg:
        canvas = Image.new("RGB", (W, H), tuple(int(v) for v in outside))
        canvas.paste(small, (px, py))
        return canvas, shift

    # 2026-12-10 厅长（上衣补背景口径）：
    #   **必须用素材最外圈的像素颜色**（= 背景色），禁止用「服装边缘」的颜色；
    #   做法是**逐列拉边**：取原图第 1 行 / 最后一行的像素，按列向下/向上延伸成条纹；
    #   左右同理（取第 1 列 / 最后一列，按行向左右延伸）。
    #   注意取色一律用 `_im0`（**trim 之前的原图**）—— trim 过再取边就取到服装边缘了。
    if edge == "stretch":
        try:
            import numpy as np
            _src = np.asarray(_im0.convert("RGB"))
            _SH0, _SW0 = _src.shape[:2]
            _np_arr = np
            # 背景参考色 = 原图四角中位色（避开服装）。边缘像素里**不像背景**的列/行
            # （服装贴到画布边、被裁掉白边的情况）不许拉成条 —— 用最近的「背景列/行」顶替，
            # 这样既只用**素材最外圈**像素，又不会把衣服颜色补成背景（E274）。
            _k = max(4, min(_SH0, _SW0) // 40)
            _corners = [ _src[:_k, :_k], _src[:_k, -_k:], _src[-_k:, :_k], _src[-_k:, -_k:] ]
            _bg = np.median(np.concatenate([c.reshape(-1, 3) for c in _corners]), axis=0)

            def _bg_only(vec, tol=50):
                """把一行/一列里不像背景的像素，用最近的背景像素顶替（仍是边缘像素）。"""
                bad = np.abs(vec.astype(int) - _bg).max(axis=1) > tol
                if bad.mean() <= 0.25:                 # 背景占多数 → 正常拉边
                    if not bad.any():
                        return vec
                    good = np.where(~bad)[0]
                    if len(good) == 1:                 # 只有一列/一行是背景 → 整条用它
                        return np.tile(vec[good[0]], (len(vec), 1))
                    idxs = np.arange(len(vec))
                    pos = np.clip(np.searchsorted(good, idxs), 1, len(good) - 1)
                    left, right = good[pos - 1], good[pos]
                    pick = np.where(np.abs(idxs - left) <= np.abs(right - idxs), left, right)
                    return vec[pick]
                # 背景不足 1/4（衣服贴边且没白边）→ 整条用背景色，避免拉出衣服色
                return np.tile(_bg.astype(vec.dtype), (len(vec), 1))

            canvas = Image.new("RGB", (W, H), tuple(int(v) for v in outside))
            canvas.paste(small, (px, py))
            # 列索引：把原图宽度按比例映射到贴图宽度 nw
            _xs = (np.arange(nw) * (float(_SW0) / max(1, nw))).astype(int)
            _xs = np.clip(_xs, 0, _SW0 - 1)
            _top = _bg_only(_src[0])[_xs][None, :, :]           # (1, nw, 3)
            _bot = _bg_only(_src[_SH0 - 1])[_xs][None, :, :]
            if py > 0:
                canvas.paste(Image.fromarray(
                    np.repeat(_top, py, axis=0), "RGB"), (px, 0))
            if py + nh < H:
                canvas.paste(Image.fromarray(
                    np.repeat(_bot, H - (py + nh), axis=0), "RGB"), (px, py + nh))
            # 行索引：原图高度 → 贴图高度 nh
            _ys = (np.arange(nh) * (float(_SH0) / max(1, nh))).astype(int)
            _ys = np.clip(_ys, 0, _SH0 - 1)
            _left = _bg_only(_src[:, 0])[_ys][:, None, :]       # (nh, 1, 3)
            _right = _bg_only(_src[:, _SW0 - 1])[_ys][:, None, :]
            if px > 0:
                canvas.paste(Image.fromarray(
                    np.repeat(_left, px, axis=1), "RGB"), (0, py))
            if px + nw < W:
                canvas.paste(Image.fromarray(
                    np.repeat(_right, W - (px + nw), axis=1), "RGB"), (px + nw, py))
            return canvas, shift
        except Exception as _e:  # noqa: BLE001
            print("   ! 拉边补背景失败（回落纯色）：%s" % _e)

    c_top, c_bot = edge_colors(im)
    canvas = Image.new("RGB", (W, H), tuple(int(v) for v in outside))
    canvas.paste(small, (px, py))
    if py > 0:                                       # 顶部空位 → 补素材顶边色
        canvas.paste(Image.new("RGB", (nw, py), c_top), (px, 0))
    if py + nh < H:                                  # 底部空位 → 补素材底边色
        canvas.paste(Image.new("RGB", (nw, H - (py + nh)), c_bot), (px, py + nh))
    if px > 0:                                       # 左侧让位给组件 → 补素材左边色
        _cl = _edge_color(im, "left")
        canvas.paste(Image.new("RGB", (px, nh), _cl), (0, py))
    if px + nw < W:                                  # 右侧让位 → 补素材右边色
        _cr = _edge_color(im, "right")
        canvas.paste(Image.new("RGB", (W - (px + nw), nh), _cr), (px + nw, py))
    return canvas, shift


def hero_full_note(shift, text_top, gap=40):
    if not text_top:
        return "满幅 contain（无底部文字信息，直接出图）"
    if shift > 0:
        return ("满幅 contain：底部文字顶 %.0f 压到服装 → 整体上移 %dpx，上下补素材边缘色"
                % (float(text_top), shift))
    return "满幅 contain：底部文字顶 %.0f 未压到服装，直接出图" % float(text_top)
