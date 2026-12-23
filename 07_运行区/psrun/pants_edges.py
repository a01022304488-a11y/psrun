# -*- coding: utf-8 -*-
"""pants_edges.py —— 只量裤子：左右缘（画布像素），**每次现场重算、不缓存**。

规则：E206（2026-11-25 厅长「每一次作图都需要重新测量并计算，只测量裤子」）。

为什么单独成模块（2026-11-25 厅长）：
  「每一次作图都需要重新测量并计算，并且只测量裤子。」
  旧代码有两条量法混用：
    · `ps_bbox`（Photoshop 选择主体）= **整人** bbox，含上衣、手臂、**背包**；
      而且是按「文件 mtime」缓存的，同一张素材重出不重量。
    · `_content_edges` = 按纵向带 + 背景色差，能切掉上衣，但影子/地板会被算进来。
  结果：A=B 居中、组件避让、E165 三处都拿「整人（含背包）」当裤子，
  F645 主图1 量出右缘 951（真实 581），人被推过头又被禁止拉回，A=97 / B=154。

本模块的口径（与规则 E165 / E169.5 的「裤子」一致）：
  1. 背景色 = 上边缘 + 左右边缘中位色；
  2. **裤子像素** = 与背景有明显差异，且
       - 明显比背景暗（V < 背景 V × 0.45）→ 深色/黑/深蓝裤；或
       - 明显有彩度（S > max(0.18, 背景 S + 0.12)）→ 牛仔蓝/卡其/彩色裤；
     这条同时排掉**墙上的灰色影子**（S≈背景、V≈背景×0.55~0.7）；
  3. 只取**纵向带** 42%–88%（切掉上衣/头肩与鞋/地板）；
  4. 逐列统计裤子像素占带高比例 ≥ 20% 才算「裤腿列」，再取最大连续列组，
     排除背景噪点、道具的孤立列；
  4a. **裤脚锚**（2026-11-25 6205 视频图5：黑色手提包被当成裤左缘，包左 118 / 真裤左 250）：
     包、手臂、道具都**到不了裤脚**，只有裤腿贯穿到带底 → 列必须在带底 28% 里覆盖率 ≥ 55%；
  4b. **裤色锚**：以裤脚区那些列的主色为基准，逐列比中位色，差 > 0.26 的整列剔掉
     （黑皮包 vs 卡其裤差 ≈0.5；同色包靠 4a 拦）。两锚都过不了就退回旧口径并标低置信；
  5. 置信度：裤宽必须在画幅 20%–62% 之间、左右都不贴画布边、列数 ≥ 5。
     （2026-12-02 厅长：下限由 6% 提到 **20%** —— 185/6630 曾被量成 12% 却标可信，
      结果位移与避让全按半条腿算，组件压住裤子。宁可判不可信、不位移。）
     不达标返回 confident=False，由调用方决定「退回旧量法」还是「跳过判定」——
     **绝不悄悄拿一个含背包的数去用**。

接口：
  measure(src, W, H, shift=0, band=None, debug=None)
    band  = (y0, y1) 归一化 (0–1)，默认 (0.42, 0.88)；E165 按每个文案层的高度带传。
    shift = 已应用的左移量（正=人物左移），返回值已扣掉。
    debug = 图片输出路径；给就把「量到哪」画成 jpg，便于每次出图后可审计。
  返回 dict(left, right, confident, reason, width_ratio, band, src_size) 或 None
"""
import os

import numpy as np

MAX_SIDE = 900
BAND_DEFAULT = (0.42, 0.88)
# 2026-12-02 厅长：裤宽下限 20%（占画布宽）。低于它一律判「只量到一条腿 / 被 ROI 裁断」，
# 不参与位移与 A=B —— 宁可不位移，也不许拿半条腿去算（185/6630 事故：量成 12% 仍标可信）。
# 上限保持 62%：超过基本是把背景/墙面当裤子了。
MIN_WIDTH_RATIO = 0.20
MAX_WIDTH_RATIO = 0.62
CONTENT_TOL = 0.22          # 与背景的最大通道差（0–1）
DARK_RATIO = 0.45           # V < 背景V × 0.45 视为「明显更暗」
SAT_MIN = 0.18
SAT_ADD = 0.12
    # 2026-12-02 居中先验：裤子像素与「画面中部种子色」的最大通道差
CENTER_TOL = 0.20
# 居中先验开关。2026-12-02 实测本款（灰麻裤）开启后裤宽从 440 砍到 221 ——
# 裤脚外扩/褶皱明暗超出种子色容差，反而把半条裤子排掉。默认关，换款时按需打开并目检。
CENTER_PRIOR = False
COL_COVER = 0.20            # 单列裤子像素占带高比例
MIN_COLS = 5
BOTTOM_TOL = 0.12           # 单列裤像素最低点，距整裤最低点不得超过带高的 12%
COLOR_TOL = 0.26            # 列主色与裤脚区主色的最大通道差（黑包 vs 卡其裤 ≈ 0.5）
LEG_GAP = 0.10              # 裤脚处两腿之间的空当（脚踝分开），跨过它才能取到整条裤宽

# ── E226（2026-12-02 厅长）肤色排除的适用范围 ──────────────────────────────
# 「剔除手」这条只在**裤子本身不是肤色系**时才做：
#   手（0.05–0.09）与卡其/米色/驼色裤（0.08–0.09）色相几乎重合，
#   无条件剔除会把整条裤子当手减掉 → 裤像素清零 → 判「量不到裤子」→ 位移归零 → 组件压裤子。
# 实测：174/1810 卡其裤 RGB(0.63,0.56,0.50) hue 0.083；170/25911 米色裤 hue 0.09。
# 所以判据是「先看裤色自己的色相」，裤子本身就是肤色系就**不做**肤色排除，
# 交给「最低点锚 + 列覆盖率」两道几何闸去挡手（手到不了脚踝、只占很短一段）。
# 两个量测入口（measure / measure_in_roi）必须用同一套常量与函数，不许各写一份。
SKIN_HUE_LO = 0.005
SKIN_HUE_HI = 0.125


def _is_skin_hue(h):
    """色相是否落在肤色段（手/手臂）。"""
    try:
        return SKIN_HUE_LO <= float(h) <= SKIN_HUE_HI
    except (TypeError, ValueError):
        return False


def _hue_of_rgb(c):
    """单色 RGB(0–1) → 归一化色相 0–1；失败返回 None。"""
    try:
        r, g, b = float(c[0]), float(c[1]), float(c[2])
    except (TypeError, ValueError, IndexError):
        return None
    mx = max(r, g, b)
    mn = min(r, g, b)
    d = mx - mn
    if d <= 1e-6:
        return None
    if mx == r:
        h = ((g - b) / d) % 6
    elif mx == g:
        h = ((b - r) / d) + 2
    else:
        h = ((r - g) / d) + 4
    return h / 6.0

MERGE_GAP = 0.22            # 底部锚相邻簇空当 ≤ 画幅 22% 就并成一条（分腿站姿，415 事故）
SPAN_RATIO_MIN = 0.50       # 最终裤宽 / 带内最大单行跨度，低于此判「只量到一条腿」


def _norm_band(band):
    y0, y1 = band or BAND_DEFAULT
    y0 = min(max(float(y0), 0.0), 0.98)
    y1 = min(max(float(y1), y0 + 0.02), 1.0)
    return y0, y1


def measure(src, W, H, shift=0, band=None, debug=None):
    try:
        from PIL import Image, ImageOps
        import numpy as np
    except Exception:  # noqa: BLE001
        return None
    if not src or not os.path.exists(src):
        return None
    try:
        im0 = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    except Exception:  # noqa: BLE001
        return None
    SW, SH = im0.size
    if not SW or not SH:
        return None
    im = im0.copy()
    if max(im.size) > MAX_SIDE:
        im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    a = np.asarray(im).astype(np.float32) / 255.0
    h, w = a.shape[:2]
    v = a.max(2)
    mn = a.min(2)
    s = np.where(v > 1e-6, (v - mn) / np.maximum(v, 1e-6), 0.0)

    # 背景：上边缘 + 左右边缘（不含下边缘，避开地板）
    edge = np.concatenate([a[0], a[:, 0], a[:, -1]])
    bg = np.median(edge, axis=0)
    bgv = float(bg.max())
    bgs = float((bg.max() - bg.min()) / bg.max()) if bg.max() > 1e-6 else 0.0

    content = np.abs(a - bg).max(2) > CONTENT_TOL
    pants = content & ((v < bgv * DARK_RATIO) | (s > max(SAT_MIN, bgs + SAT_ADD)))

    # 2026-12-02（厅长：「不要测量到影子上呀」）——墙面**硬边投影**抑制。
    # 实测本款：墙 209 / 影子 141 / 麻灰裤 150，亮度和彩度都几乎一样，
    # 只靠亮度/彩度永远分不开；能分开的是**纹理**（麻灰裤有横向颗粒，投影是平滑的）。
    # 只剔「中性 + 中间调（0.45–1.10）+ 无纹理」三种同时成立的像素：
    #   · 麻灰裤 → 有纹理，保留；
    #   · 黑色上衣/深色道具 → ratio < 0.45，保留；
    #   · 白墙上的投影 → 三条全中，剔掉。
    try:
        _gg = np.zeros((h, w), dtype=np.float32)
        _gg[:, 1:-1] = np.abs(a[:, 2:] - a[:, :-2]).max(2)
        _cs = np.cumsum(np.pad(_gg, ((0, 0), (1, 0))), axis=1)
        _kk = max(3, int(w * 0.008))
        _tx = (_cs[:, _kk:] - _cs[:, :-_kk]) / float(_kk)
        if _tx.shape[1] < w:
            _tx = np.pad(_tx, ((0, 0), (0, w - _tx.shape[1])), mode="edge")
        _lum = a.mean(2) / max(float(bg.mean()), 1e-6)
        _chroma = a.max(2) - a.min(2)
        _cbg = float(bg.max() - bg.min())
        _shadow = ((_lum > 0.45) & (_lum < 1.10) & (_tx < 0.006)
                   & (np.abs(_chroma - _cbg * _lum) < 0.05))
        if _shadow.any():
            pants &= ~_shadow
    except Exception:                           # noqa: BLE001
        pass

    # ── 居中先验（2026-12-02 厅长：「人物和裤子主体一般是在居中位置的，
    #    先根据居中位置再确定裤子的主体再测量」）────────────────────────────
    # 原判据只看「与背景的色差」，画面左右两侧的墙影、地面、道具都可能满足，
    # 于是裤左缘一路量到画面边缘（主图1 曾量到 135、视频图2/3 量到 0）。
    # 现在先用**画面中部**（x 38–62%、y 50–88%，那是大腿到脚踝）取裤子主色，
    # 只保留与该主色接近的像素，两侧杂物自然被排掉。
    # 注意：只对**素材原图**用（此时人物居中）；成品图已位移，由 `_pants_edge_check` 另算。
    try:
        _sy0, _sy1 = int(h * 0.50), int(h * 0.88)
        _sx0, _sx1 = int(w * 0.38), int(w * 0.62)
        _seedm = pants[_sy0:_sy1, _sx0:_sx1] if CENTER_PRIOR else None
        if _seedm is not None and _seedm.size and _seedm.mean() > 0.02:
            _med = np.median(a[_sy0:_sy1, _sx0:_sx1][_seedm], axis=0)
            _near = np.abs(a - _med).max(2) < CENTER_TOL
            _cand = pants & _near
            # 收紧后必须同时满足三条，否则判「种子色不代表整条裤子」，不收紧：
            #   ① 有裤像素的列宽不少于原来的 80%（砍掉一半就是砍了半条裤子）；
            #   ② 总像素不少于原来的 65%；
            #   ③ 种子区自身还有 60% 的量。
            # 只卡 ②③ 不够：主图1 实测仍然把裤脚外扩整块砍掉（316–756 → 403–624）。
            _ow = int(pants.any(axis=0).sum())
            _nw = int(_cand.any(axis=0).sum())
            _keep = (_ow > 0 and _nw >= 0.80 * _ow
                     and _cand.sum() >= 0.65 * pants.sum())
            if _keep and _cand[_sy0:_sy1, _sx0:_sx1].mean() >= max(0.6 * _seedm.mean(), 0.01):
                pants = _cand
    except Exception:  # noqa: BLE001
        pass

    # 排除「皮肤」（手/手臂）：肤色 hue 0.01–0.12、V 较高，会被彩度判据当成裤子。
    # F645 视频图3 实测：裤右缘 426（canvas），加进手之后变成 462 → 误报压字 17px。
    # 但**卡其/米色裤子本身就在这个色相区间**：先看裤色主色相，若裤子自己就是肤色系则不排除。
    try:
        mx = v
        mnc = a.min(2)
        delta = np.maximum(mx - mnc, 1e-6)
        hue = np.zeros_like(mx)
        m_r = (mx == a[..., 0])
        hue[m_r] = ((a[..., 1] - a[..., 2]) / delta)[m_r] % 6
        m_g = (mx == a[..., 1]) & (mx != a[..., 0])
        hue[m_g] = ((a[..., 2] - a[..., 0]) / delta + 2)[m_g]
        m_b = (mx == a[..., 2]) & (mx != a[..., 0]) & (mx != a[..., 1])
        hue[m_b] = ((a[..., 0] - a[..., 1]) / delta + 4)[m_b]
        hue = hue / 6.0
        seed_y0, seed_y1 = int(h * 0.55), int(h * 0.80)
        seed_px = pants[seed_y0:seed_y1]
        if seed_px.any():
            hh = hue[seed_y0:seed_y1][seed_px]
            med_h = float(np.median(hh))
            # E226：裤子自己就是肤色系（卡其/米色/驼色）→ 不剔除，否则整条裤子被减掉
            if not _is_skin_hue(med_h):
                skin = ((hue > SKIN_HUE_LO) & (hue < SKIN_HUE_HI)
                        & (s > 0.12) & (s < 0.75) & (v > 0.30))
                pants &= ~skin
    except Exception:  # noqa: BLE001
        pass

    def _clusters(idx_arr, gap):
        if not len(idx_arr):
            return []
        groups, cur = [], [idx_arr[0]]
        for x in idx_arr[1:]:
            if x - cur[-1] <= gap:
                cur.append(x)
            else:
                groups.append(cur)
                cur = [x]
        groups.append(cur)
        return [np.asarray(g, dtype=int) for g in groups]

    def _largest_group(idx_arr, width):
        """只留最大连续列组（允许 3% 画幅断口），排掉孤立噪点/道具列。"""
        gs = _clusters(idx_arr, max(2, int(width * 0.03)))
        return max(gs, key=len) if gs else idx_arr

    # ① 全局裤列：固定用 42%–88% 带算「纵向覆盖」，**手/手表/背包只占很短一段，会被排掉**。
    py0, py1 = int(round(h * BAND_DEFAULT[0])), int(round(h * BAND_DEFAULT[1]))
    band_h_all = float(max(1, py1 - py0))
    prow = pants[py0:py1]
    prof = prow.sum(0) / band_h_all

    # ①a 裤脚基准（2026-11-25 6205 视频图5 事故）：手提包挂在腰胯，**永远到不了裤脚**。
    # 先算每列裤像素的**最低点**，只认可达「整裤最低点 − BOTTOM_TOL」的列。
    # 用「最低点」而不是「带底覆盖率」：卷边/浅色裤脚会被颜色判据剔掉，
    # 覆盖率会把真实裤腿误判掉（6205 主图3 因此少了 64px）；最低点只比相对高度，不吃这个亏。
    found = prow.any(0)
    if found.any():
        _top = np.argmax(prow, axis=0)
        _bot = band_h_all - 1 - np.argmax(prow[::-1], axis=0)
        _bot = np.where(found, _bot, -1.0)
        _bot_max = float(_bot.max())
    else:
        _bot = np.full(w, -1.0)
        _bot_max = -1.0
    cols_low = np.where(_bot >= (_bot_max - band_h_all * BOTTOM_TOL))[0]
    # 两腿在裤脚处是分开的 → 用 LEG_GAP 跨过脚踝空当，取**跨度最宽**那簇（不是列数最多）。
    _hg = _clusters(cols_low, max(3, int(w * LEG_GAP)))
    if _hg:
        # 2026-11-26（415 主图5 事故）：分腿站姿时两腿空当可能大过 LEG_GAP，
        # 只取「最宽一簇」会把整条裤子切成一条腿（右腿 137 只比左腿 129 宽 8px 就赢了）。
        # 改成**并集跨度**：相邻簇空当 ≤ MERGE_GAP 就合并，再取最宽的那条。
        _mg = max(3, int(w * MERGE_GAP))
        _merged = [np.asarray(_hg[0], dtype=int)]
        for _g in _hg[1:]:
            _g = np.asarray(_g, dtype=int)
            if int(_g.min()) - int(_merged[-1].max()) <= _mg:
                _merged[-1] = np.concatenate([_merged[-1], _g])
            else:
                _merged.append(_g)
        cols_hem = max(_merged, key=lambda g: int(g.max() - g.min()))
    else:
        cols_hem = np.asarray([], dtype=int)
    anchor_ok = len(cols_hem) >= MIN_COLS
    hem = _bot / band_h_all                       # 兼容旧字段：带内相对高度

    # ①b 裤色锚：包与裤同为深色时 ①a 也可能被 3% 断口并进来；
    # 用裤腿列的主色当基准，逐列比中位色，差太多的整列剔掉（黑皮包 vs 卡其裤）。
    keep = np.where(prof >= COL_COVER)[0]
    core = None
    dropped_color = 0
    if anchor_ok and len(keep):
        try:
            sub = pants[py0:py1][:, cols_hem]
            core = np.median(a[py0:py1][:, cols_hem][sub], axis=0)
        except Exception:                       # noqa: BLE001
            core = None
    if core is not None:
        ok = []
        for x in keep:
            m = pants[py0:py1, x]
            if int(m.sum()) < 3:
                continue
            cm = np.median(a[py0:py1, x][m], axis=0)
            if float(np.abs(cm - core).max()) <= COLOR_TOL:
                ok.append(int(x))
            else:
                dropped_color += 1
        keep = np.asarray(ok, dtype=int)

    # ①c 最终裤列 = 候选列 ∩ 裤脚锚跨度（允许 2% 溢出）。两锚不可用就退回旧口径，
    # 别把裤子量没了；量不到宁可低置信，让调用方走兜底。
    if anchor_ok:
        pad = max(2, int(w * 0.02))
        lo, hi = int(cols_hem.min()) - pad, int(cols_hem.max()) + pad
        cand = np.asarray([x for x in keep if lo <= x <= hi], dtype=int)
        if len(cand) >= MIN_COLS:
            cols_p = cand                     # 两腿之间的空当不影响 min/max
        else:
            cols_p = _largest_group(keep, w)
    else:
        cols_p = _largest_group(keep, w)

    # ①d 全局都量不准（近景 / 背景花色 / 把上衣当成裤子）→ 任何高度带都不许报「可信」。
    # 否则逐层量会拿格子衬衫的一段当裤子（26616 主图2 实测：整图不可信、标题带却报可信）。
    _g_ok = False
    if len(cols_p) >= MIN_COLS:
        _gl = float(cols_p.min()) / w
        _gr = float(cols_p.max() + 1) / w
        _g_ok = (0.002 < _gl) and (_gr < 0.998) and (0.06 <= _gr - _gl <= 0.62)
    if not _g_ok:
        cols_p = np.asarray([], dtype=int)

    # ② 请求带：只在「全局裤列」里挑，且该列在本带内也要有裤像素
    y0n, y1n = _norm_band(band)
    ry0, ry1 = int(round(h * y0n)), int(round(h * y1n))
    band_h = max(1, ry1 - ry0)
    if len(cols_p) and (ry0, ry1) != (py0, py1):
        inner = pants[ry0:ry1][:, cols_p].sum(0)
        need = max(1, int(round(band_h * COL_COVER)))
        cols = cols_p[inner >= need]
        if not len(cols):
            cols = np.asarray([], dtype=int)
    else:
        cols = cols_p

    res = {"band": (y0n, y1n), "src_size": (SW, SH), "confident": False,
           "reason": "", "width_ratio": 0.0, "left": None, "right": None,
           # 两锚的诊断留痕（E214 用）：裤脚锚范围 + 被裤色锚剔掉的列数
           "anchor_left": None, "anchor_right": None, "anchor_ok": bool(anchor_ok),
           "dropped_color_cols": int(dropped_color)}
    if len(cols) < MIN_COLS:
        res["reason"] = "带内找不到裤腿列（可能整幅是近景/背景花色）"
        cols = None
    else:
        L = float(cols.min()) / w
        R = float(cols.max() + 1) / w
        res["width_ratio"] = round(R - L, 4)
        res["left"] = L
        res["right"] = R
        # 比例校验（2026-11-26，415 主图5 事故）：只量到一条腿时，最终裤宽会明显小于
        # 「带内某一行里裤像素覆盖的跨度」。拿单行跨度最大值当参照，低于 50% 判不可信 ——
        # 宁可低置信让上层告警，也不许拿半条腿去算 A=B（会把人物推出画幅）。
        try:
            # 取**行跨度的中位数**（不是最大值）：带底那条地面暗线会横跨整幅，
            # 用最大值会把 F645 这类正常图全判成「只量到一条腿」。
            _spans = []
            for _y in range(0, int(band_h_all), 3):
                _xs = np.where(prow[int(_y)])[0]
                if len(_xs) >= 2:
                    _sp = int(_xs.max() - _xs.min() + 1)
                    if _sp >= w * 0.03:
                        _spans.append(_sp)
            _rs = int(np.median(_spans)) if _spans else 0
            res["row_span"] = _rs
            if _rs and (R - L) * w < _rs * SPAN_RATIO_MIN:
                res["reason"] = ("只量到一条腿/局部（裤宽 %.0f，行跨度中位 %.0f）"
                                 % ((R - L) * w, _rs))
        except Exception:                       # noqa: BLE001
            pass
        if L <= 0.002 or R >= 0.998:
            res["reason"] = "裤缘贴画布边（背景没分干净）"
        elif not (MIN_WIDTH_RATIO <= R - L <= MAX_WIDTH_RATIO):
            res["reason"] = ("裤宽占画幅 %.0f%%，超出 %d%%–%d%% 的可信区间"
                             % ((R - L) * 100, MIN_WIDTH_RATIO * 100, MAX_WIDTH_RATIO * 100))
        elif res.get("reason"):
            pass                                # 比例校验已判「只量到一条腿」
        else:
            res["confident"] = True

    # 换算到画布坐标：cover 缩放 + 居中裁切 − 位移
    k = max(float(W) / SW, float(H) / SH)
    ws, hs = SW * k, SH * k
    bx, by = (W - ws) / 2.0, (H - hs) / 2.0
    if res["left"] is not None:
        res["left"] = res["left"] * ws + bx - float(shift or 0)
        res["right"] = res["right"] * ws + bx - float(shift or 0)
    if len(cols_hem):
        res["anchor_left"] = float(cols_hem.min()) / w * ws + bx - float(shift or 0)
        res["anchor_right"] = float(cols_hem.max() + 1) / w * ws + bx - float(shift or 0)

    if debug:
        render(src, W, H, res, shift=shift, band=band, path=debug)
    return res


def _row_bg(row, w):
    """该行的背景色 = 外侧 25%（左 0–25% / 右 75–100%）的**众数色**。

    酒店背景从上到下会变（墙 / 木饰面 / 地面 / 深色柜体），逐行估才不会把整片木墙
    当成裤子；用众数而不是中位，是为了让边上一个冰箱/酒柜只占少数、不影响背景。
    """
    idx = np.r_[0:max(2, int(w * 0.25)), int(w * 0.75):w]
    px = row[idx]
    q = np.clip((px * 12).astype(int), 0, 11)
    key = q[:, 0] * 144 + q[:, 1] * 12 + q[:, 2]
    vals, cnt = np.unique(key, return_counts=True)
    m = key == vals[cnt.argmax()]
    return px[m].mean(0)


def person_span(src, W, H, band=None):
    """E218：用「人物居中」先验量**下半身粗框**（画布坐标，未扣位移）。

    做法：逐行取外侧 25% 的众数色当背景 → 从中心 ±8% 两个种子向两侧扩 →
    逐行得到 [L,R] → 取中位数。两腿分开时两个种子各自扩，天然跨过腿间空当。

    注意：**粗框只当 ROI / 不出画钳制用，不当最终裤缘** —— 它会带上手臂/衣摆
    （F645 主图1 实测 348..815，真裤子 403..752）。
    """
    try:
        from PIL import Image, ImageOps
        im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
        im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
        a = np.asarray(im).astype(np.float32) / 255.0
        h, w = a.shape[:2]
        y0n, y1n = _norm_band(band or (0.42, 0.90))
        y0, y1 = int(round(h * y0n)), int(round(h * y1n))
        runs = []
        objs = []          # 排影子后的「物体」边界（更紧，只用于收紧人物框）
        for y in range(y0, y1, 2):
            row = a[y]
            bg = _row_bg(row, w)
            ok = np.abs(row - bg).max(1) > 0.16
            # 2026-12-02（厅长：不要量到影子）：影子 = 背景乘一个 0.45–1.10 的系数、
            # 色度基本不变。白墙上的投影会被 ok 判成「内容」，把人物框往左拉 90–110px，
            # 位移被这个假框卡死（视频图2 粗框 86 / 真衣物 182）。
            _lum = row.mean(1)
            _lbg = max(float(bg.mean()), 1e-6)
            _ratio = _lum / _lbg
            _chroma = row.max(1) - row.min(1)
            _cbg = float(bg.max() - bg.min())
            obj = ok & ((_ratio > 1.10) | (_ratio < 0.45)
                        | (np.abs(_chroma - _cbg * _ratio) > 0.06))

            def _seed(x0):
                for d in range(0, max(2, int(w * 0.04))):
                    for x in (x0 - d, x0 + d):
                        if 0 <= x < w and ok[x]:
                            return x
                return None

            got = []
            for off in (-0.08, 0.08):
                sd = _seed(int(w * (0.5 + off)))
                if sd is None:
                    continue
                l = sd
                while l > 0 and (ok[l - 1] or (l > 2 and ok[l - 3:l].any())):
                    l -= 1
                r = sd
                while r < w - 1 and (ok[r + 1] or (r < w - 4 and ok[r + 1:r + 4].any())):
                    r += 1
                got.append((l, r))
            if not got:
                continue
            L = min(g[0] for g in got)
            R = max(g[1] for g in got)
            if 0.10 * w <= (R - L) <= 0.68 * w:
                runs.append((L, R))
                _ix = np.where(obj[L:R + 1])[0]
                if len(_ix) >= max(4, int(0.25 * (R - L))):
                    objs.append((L + int(_ix[0]), L + int(_ix[-1])))
        if len(runs) < 8:
            return {"left": None, "right": None, "confident": False, "rows": len(runs),
                    "reason": "居中先验量不到人物（可能人物不居中/近景）"}
        L = int(np.median([x[0] for x in runs]))
        R = int(np.median([x[1] for x in runs]))
        # 排影子框（可能为空：人物本身中性、与墙同色度时会被误当影子）
        L2 = R2 = None
        if len(objs) >= max(8, len(runs) // 2):
            _L2 = int(np.median([x[0] for x in objs]))
            _R2 = int(np.median([x[1] for x in objs]))
            if 0.10 * w <= (_R2 - _L2) <= 0.72 * w:
                L2, R2 = _L2, _R2
        k = max(float(W) / w, float(H) / h)
        ws = w * k
        bx = (W - ws) / 2.0
        lo, hi = L / w, (R + 1) / w
        res = {"left": lo * ws + bx, "right": hi * ws + bx,
               "confident": True, "rows": len(runs), "reason": "",
               "width_ratio": round(hi - lo, 4), "src_size": (w, h)}
        if L2 is not None:
            res["left_obj"] = (L2 / w) * ws + bx
            res["right_obj"] = ((R2 + 1) / w) * ws + bx
        if lo <= 0.002 or hi >= 0.998:
            res["confident"] = False
            res["reason"] = "粗框贴画布边（人物未完整居中）"
        elif not (0.08 <= hi - lo <= 0.80):
            res["confident"] = False
            res["reason"] = "粗框宽度 %.0f%% 越界" % ((hi - lo) * 100)
        return res
    except Exception as exc:                    # noqa: BLE001
        return {"left": None, "right": None, "confident": False, "rows": 0,
                "reason": "居中先验不可用：%s" % str(exc)[:40]}


def measure_in_roi(src, W, H, roi, band=None, shift=0, debug=None):
    """E218：在「人物粗框」ROI 内按**裤色**精量（默认量测失败/可疑时才用）。

    roi = (lo, hi) 归一化区间（0–1，素材缩略坐标）。
      · 裤色从 ROI 中央下半身学（不假设「比背景暗/更有彩度」）；
      · 只在 ROI 内取列 → 冰箱/橱柜/楼梯进不来；
      · 最低点锚 + 两腿跨接照旧。
    """
    try:
        from PIL import Image, ImageOps
        im0 = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
        SW, SH = im0.size
        im = im0.copy()
        im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
        a = np.asarray(im).astype(np.float32) / 255.0
        h, w = a.shape[:2]
        lo, hi = int(max(0, min(roi[0], roi[1])) * w), int(min(1, max(roi[0], roi[1])) * w)
        if hi - lo < 5:
            return None
        cx = (lo + hi) // 2
        cw = max(3, int(w * 0.06))
        # 2026-12-02（174/1810 主图1 事故）：原来取「ROI 正中、62%–85% 高」那一小块的中位色当裤色。
        # 分腿站姿（工装束脚裤）时正中就是**两腿之间的地板**，学到的不是裤色：
        # 实测取样 RGB(0.31,0.22,0.15) = 木地板，真裤色 (0.65,0.58,0.50) → 后面全部误判，
        # 量出「裤宽 4%」→ 判不可信 → 退回人物框 → 位移/A=B 全错。
        # 改为「ROI 内主色聚类」：排除与边缘背景同色 / 过暗 / 过艳的簇，取像素最多的那一簇当裤色。
        _reg = a[int(h * 0.35):int(h * 0.92), lo:hi]
        if _reg.size == 0:
            return None
        _q = np.round(_reg * 16) / 16
        _cols, _cnt = np.unique(_q.reshape(-1, 3), axis=0, return_counts=True)
        _edge = np.concatenate([a[0], a[:, 0], a[:, -1]])
        _bg = np.median(_edge, axis=0)
        c = None
        for _i in np.argsort(-_cnt)[:24]:
            _c = _cols[_i]
            if float(np.abs(_c - _bg).max()) < 0.12:
                continue                      # 与背景同色 → 不是裤子
            _v = float(_c.max())
            _mn = float(_c.min())
            _s = (_v - _mn) / _v if _v > 1e-6 else 0.0
            if _v < 0.30 or _v > 0.92 or _s > 0.65:
                continue                      # 过暗的墙 / 过艳的木门 / 纯白高光
            c = _c
            break
        if c is None:
            c = np.median(_reg.reshape(-1, 3), axis=0)
        pants = np.abs(a - c).max(2) < 0.16
        # 肤色排除
        v = a.max(2); mn = a.min(2)
        s = np.where(v > 1e-6, (v - mn) / np.maximum(v, 1e-6), 0.0)
        delta = np.maximum(v - mn, 1e-6); hue = np.zeros_like(v)
        m_r = (v == a[..., 0]); hue[m_r] = ((a[..., 1] - a[..., 2]) / delta)[m_r] % 6
        m_g = (v == a[..., 1]) & (v != a[..., 0]); hue[m_g] = ((a[..., 2] - a[..., 0]) / delta + 2)[m_g]
        m_b = (v == a[..., 2]) & (v != a[..., 0]) & (v != a[..., 1]); hue[m_b] = ((a[..., 0] - a[..., 1]) / delta + 4)[m_b]
        hue /= 6.0
        # 2026-12-02（174/1810 主图1 卡其束脚裤）：肤色排除原来**无条件**执行 ——
        # 卡其/米色/驼色裤的色相本身就落在 0.005–0.125（肤色的同一段），
        # 于是整条裤子被当成「手」剔掉，`found.any()` 为空 → 直接 return None →
        # 上层判「量不到裤子」退回人物框。与 `measure()` 里已有的做法保持一致：
        # **先看裤色自己的色相，裤子本身就是肤色系时不做肤色排除**（E226）。
        _is_skin_toned = _is_skin_hue(_hue_of_rgb(c))
        if not _is_skin_toned:
            pants &= ~((hue > SKIN_HUE_LO) & (hue < SKIN_HUE_HI)
                       & (s > 0.12) & (s < 0.75) & (v > 0.30))

        y0n, y1n = _norm_band(band or (0.42, 0.90))
        py0, py1 = int(round(h * y0n)), int(round(h * y1n))
        prow = pants[py0:py1]
        prof = prow.sum(0) / float(max(1, py1 - py0))
        found = prow.any(0)
        if not found.any():
            return None
        bot = (py1 - py0) - 1 - np.argmax(prow[::-1], axis=0)
        bot = np.where(found, bot, -1.0)
        cols = np.where((prof >= 0.35) & (bot >= bot.max() - (py1 - py0) * BOTTOM_TOL))[0]
        cols = cols[(cols >= lo) & (cols <= hi)]
        if len(cols) < MIN_COLS:
            return None
        groups, cur = [], [cols[0]]
        for x in cols[1:]:
            if x - cur[-1] <= max(3, int(w * LEG_GAP)):
                cur.append(x)
            else:
                groups.append(cur)
                cur = [x]
        groups.append(cur)
        g = max(groups, key=len)
        L, R = g[0] / w, (g[-1] + 1) / w
        k = max(float(W) / SW, float(H) / SH)
        ws, hs = SW * k, SH * k
        bx = (W - ws) / 2.0
        res = {"band": (y0n, y1n), "src_size": (SW, SH), "confident": False,
               "reason": "", "width_ratio": round(R - L, 4),
               "left": L * ws + bx - float(shift or 0),
               "right": R * ws + bx - float(shift or 0),
               "anchor_left": None, "anchor_right": None, "anchor_ok": True,
               "dropped_color_cols": 0, "roi": (round(lo / w, 4), round(hi / w, 4)),
               "pants_rgb": [round(float(x), 3) for x in c], "via": "person_roi"}
        if not (MIN_WIDTH_RATIO <= R - L <= MAX_WIDTH_RATIO):
            res["reason"] = ("ROI 内裤宽 %.0f%%，超出 %d%%–%d%%"
                             % ((R - L) * 100, MIN_WIDTH_RATIO * 100, MAX_WIDTH_RATIO * 100))
        elif L <= 0.002 or R >= 0.998:
            res["reason"] = "ROI 内裤缘贴画布边"
        else:
            res["confident"] = True
        if debug:
            render(src, W, H, res, shift=shift, band=band, path=debug)
        return res
    except Exception as exc:                    # noqa: BLE001
        print("   ! ROI 精量不可用：%s" % str(exc)[:60])
        return None


def render(src, W, H, res, shift=0, band=None, path=None):
    """按**已经量好的结果**画标注图（不重新分析像素）。

    2026-11-25：一轮作图只量一次（E216 先测量），留痕不能再靠「再量一遍」，
    所以把绘制拆出来 —— 只打开图片缩略一次，红线位置用 memo 里的结果换算。
    """
    if not path or not res or res.get("left") is None:
        return
    try:
        from PIL import Image, ImageOps, ImageDraw
        im0 = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
        SW, SH = im0.size
        k = max(float(W) / SW, float(H) / SH)
        ws = SW * k
        bx = (W - ws) / 2.0
        y0n, y1n = _norm_band(band)
        c = im0.copy()
        c.thumbnail((640, 640))
        d = ImageDraw.Draw(c)
        cw, ch = c.size
        d.rectangle([0, ch * y0n, cw, ch * y1n], outline=(0, 120, 255))
        lx = (float(res["left"]) + float(shift or 0) - bx) / ws * cw
        rx = (float(res["right"]) + float(shift or 0) - bx) / ws * cw
        d.line([(lx, 0), (lx, ch)], fill=(255, 40, 40), width=3)
        d.line([(rx, 0), (rx, ch)], fill=(0, 190, 80), width=3)
        d.rectangle([0, 0, cw, 26], fill=(0, 0, 0))
        d.text((6, 7), "pants %.0f..%.0f  %s" % (res["left"], res["right"],
                                                "OK" if res.get("confident") else str(res.get("reason"))[:34]),
               fill=(255, 255, 255))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        c.save(path, quality=88)
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        r = measure(p, 1200, 1200, debug=os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "_tmp", "pe_%s.jpg" % os.path.basename(p).split(".")[0]))
        print(p)
        print("  ", r)
