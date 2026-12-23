# -*- coding: utf-8 -*-
"""套装整套出图（网页端「出整套」用）。

2026-12-13 厅长口径（定稿）：
  · 主图1–5：上衣/裤子各按「主图N」素材配对（序号一致），套 T01 主图模板（800×800）
  · 视频图1：同主图1 素材（3:4）；视频图2/3：用两端「视频图2」「视频图3」素材；
    视频图4：上衣 3 色 + 裤子 3 色（上3下3）；视频图5：4 张细节
  · 长图：主图1 素材（2:3）；800白底 / 800透明：两端「白底」素材（有「透明」素材优先）
  · SKU：单件（颜色+上衣 / 颜色+裤子，1件）；套装（颜色上衣+颜色裤子，2件，按主图 6:4 摆法）；
    加绒 = 第 5 套火焰（sku_flame=否 时不出）
  · 输出：`G:\\3.PS模板\\AI模板\\输出\\套装套版\\<上衣档口>+<裤子档口>\\<上衣款号>+<裤子款号>\\`

用法：  python suit_pipeline.py --need 套装S0001 --run
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(RUN, "api"))          # db.py 在 api/
sys.path.insert(0, os.path.join(RUN, "ps-bridge", "src"))

import appconfig  # noqa: E402
import db  # noqa: E402
import suit_ext as SX  # noqa: E402
import suit_layout as SL  # noqa: E402

OUT_ROOT = appconfig.path("paths.output", os.path.join(RUN, "输出"))
SUIT_ROOT = os.path.join(OUT_ROOT, "套装套版")
CUT_DIR = os.path.join(RUN, "data", "suit_cut")
INPUT_ROOT = appconfig.path("paths.input", r"G:\3.PS模板\AI模板\输入")

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp")


def log(*a):
    print(*a, flush=True)


# ── 素材解析 ─────────────────────────────────────────────────────────────
def _src_dir(store, style, src=""):
    s = (src or "").strip().replace("\\", "/")
    if s and os.path.isdir(s):
        return s
    p = os.path.join(INPUT_ROOT, store or "", style or "")
    return p.replace("\\", "/")


def _files(d):
    try:
        return [os.path.join(d, f) for f in sorted(os.listdir(d))
                if f.lower().endswith(IMG_EXT)]
    except OSError:
        return []


def _by_stem(d, *pats, want_order=None):
    """按文件名匹配（不含扩展名）。pats 为正则；want_order 里的候选优先。"""
    out = []
    for f in _files(d):
        stem = os.path.splitext(os.path.basename(f))[0]
        for p in pats:
            if re.search(p, stem):
                out.append(f)
                break
    if want_order:
        out.sort(key=lambda x: next((i for i, k in enumerate(want_order)
                                     if k in os.path.basename(x)), 99))
    return out


def _main_n(d, n):
    """主图N：`主图N` / `主图 (N)` 都认。"""
    pats = (r"^主图\s*%d$" % n, r"^主图\s*[\(（]%d[\)）]$" % n)
    for f in _files(d):
        stem = os.path.splitext(os.path.basename(f))[0].strip()
        for p in pats:
            if re.fullmatch(p, stem):
                return f
    return ""


def _first(d, *pats):
    got = _by_stem(d, *pats)
    return got[0] if got else ""


def _color_file(d, color):
    if not color:
        return ""
    want = color.strip()
    for f in _files(d):
        if os.path.splitext(os.path.basename(f))[0].strip() == want:
            return f
    return ""


def pick_main(d, idx, color):
    """第 idx 张主图素材：先按「主图N」，再按颜色名，再退回主图1。"""
    return _main_n(d, idx) or _color_file(d, color) or _main_n(d, 1)


# ── 抠图（缓存）─────────────────────────────────────────────────────────
def piece(path, tag, model="birefnet-general"):
    if not path or not os.path.exists(path):
        raise RuntimeError("缺素材：%s" % (path or tag))
    os.makedirs(CUT_DIR, exist_ok=True)
    # 2026-12-14：缓存 key 必须带**完整源路径**指纹 —— 只按文件名会让不同档口/款号的
    # 同名素材（主图 (4).jpg）互相串用，出图变成别款的图。
    stem = re.sub(r"[^\w\-]+", "_", os.path.splitext(os.path.basename(path))[0])[:40]
    sig = hashlib.md5(os.path.abspath(path).lower().encode("utf-8")).hexdigest()[:8]
    dst = os.path.join(CUT_DIR, "%s_%s_%s.png" % (tag, stem, sig))
    if os.path.exists(dst) and os.path.getmtime(dst) >= os.path.getmtime(path):
        return dst
    log("   抠图 %s ← %s" % (os.path.basename(dst), os.path.basename(path)))
    SL.prepare_piece(path, dst, model=model)
    return dst


# ── 主流程 ───────────────────────────────────────────────────────────────
def out_dir(req):
    a = "%s+%s" % (req.get("top_store") or "上衣档口", req.get("bot_store") or "裤子档口")
    b = "%s+%s" % (req.get("top_style") or "上衣款号", req.get("bot_style") or "裤子款号")
    return os.path.join(SUIT_ROOT, a, b)


def build_all(need, keep_psd=True, only=""):
    req = db.get_suit(need)
    if not req:
        raise RuntimeError("套装需求不存在：%s" % need)
    td = _src_dir(req.get("top_store"), req.get("top_style"), req.get("top_src"))
    bd = _src_dir(req.get("bot_store"), req.get("bot_style"), req.get("bot_src"))
    log("上衣素材：%s" % td)
    log("裤子素材：%s" % bd)
    if not os.path.isdir(td):
        raise RuntimeError("上衣素材目录不存在：%s" % td)
    if not os.path.isdir(bd):
        raise RuntimeError("裤子素材目录不存在：%s" % bd)

    off = os.path.join(out_dir(req))
    psdd = os.path.join(off, "psd")
    sku, skua = os.path.join(off, "SKU"), os.path.join(off, "SKU_加绒")
    for d in (off, psdd, sku, skua):
        os.makedirs(d, exist_ok=True)

    def _cols(v):
        if isinstance(v, str):
            try:
                v = json.loads(v or "[]")
            except Exception:  # noqa: BLE001
                v = []
        return [str(c).strip() for c in (v or []) if str(c).strip()]
    tcols, bcols = _cols(req.get("top_colors")), _cols(req.get("bot_colors"))
    if not tcols:
        tcols = ["上衣色1"]
    if not bcols:
        bcols = ["裤子色1"]
    sku_var = str(req.get("sku_flame") or "5").strip()
    fleece_on = not (sku_var.startswith("否") or sku_var == "0")
    log("颜色：上衣 %s ｜ 裤子 %s（加绒：%s）"
        % ("、".join(tcols), "、".join(bcols), "开" if fleece_on else "关"))

    def tpiece(i):
        c = tcols[min(i, len(tcols) - 1)]
        return piece(pick_main(td, i + 1, c), "T%d" % (i + 1))

    def bpiece(i):
        c = bcols[min(i, len(bcols) - 1)]
        return piece(pick_main(bd, i + 1, c), "B%d" % (i + 1))

    # 2026-12-18 厅长（套装S0004 SKU 裤子错图）：主图 1–5 按「主图 (N)」顺序取没错，
    # 但 **SKU 图是按颜色名出的** —— 用 tpiece/bpiece 会拿到「主图 (1)/(2)」而不是
    # `黑色.jpg / 浅花灰色.jpg` → 黑色 SKU 配成了浅花灰的图。
    # SKU（单品 / 组合）一律**颜色名文件优先**，没有再退回主图N。
    def _sku_src(d, i, color):
        return _color_file(d, color) or pick_main(d, i + 1, color)

    def tsku(i):
        c = tcols[min(i, len(tcols) - 1)]
        return piece(_sku_src(td, i, c), "T%d" % (i + 1))

    def bsku(i):
        c = bcols[min(i, len(bcols) - 1)]
        return piece(_sku_src(bd, i, c), "B%d" % (i + 1))

    # 主图固定 5 张（2026-12-14 厅长）：颜色只有 3 个也要出主图4/5 —— 优先用素材里的「主图4/5」，
    # 没有才退回按颜色取（再退回主图1）。
    NP = 5
    # 注意：这里要传**原始序号** i —— tpiece 内部才做颜色夹取；传 min(i, …) 会让
    # 主图3/4/5 全部退化成同一张（2026-12-14 踩过）。
    pairs = [(tpiece(i), bpiece(i)) for i in range(NP)]

    # 2026-12-13：模板按套装需求里选的来（套装模板库里的母版名）
    # 主图默认 **T02 空模板**（无文案版式）；视频图2/3 默认 T01，视频图4/5 各一个固定模板
    MAIN_TPL_DEFAULT = "T02"
    V23_TPL_DEFAULT = "T01"

    def _m(i):
        return str(req.get("m%d_tpl" % i) or MAIN_TPL_DEFAULT).strip() or MAIN_TPL_DEFAULT

    t0 = time.time()
    made = []

    if str(only or "").strip() == "视频图4":
        # 2026-12-18 厅长：只重出视频图4（不覆盖其它图）
        def _v4_piece2(d, cols, i, tag):
            c = cols[min(i, len(cols) - 1)]
            return piece(_color_file(d, c) or pick_main(d, i + 1, c), tag)

        if max(len(tcols), len(bcols)) <= 2:
            t4 = [_v4_piece2(td, tcols, i, "T%d" % (i + 1)) for i in range(2)]
            b4 = [_v4_piece2(bd, bcols, i, "B%d" % (i + 1)) for i in range(2)]
            tn4 = [tcols[min(i, len(tcols) - 1)] for i in range(2)]
            bn4 = [bcols[min(i, len(bcols) - 1)] for i in range(2)]
            _v4m = "视频图4-2色"
        else:
            t4 = [_v4_piece2(td, tcols, i, "T%d" % (i + 1)) for i in range(3)]
            b4 = [_v4_piece2(bd, bcols, i, "B%d" % (i + 1)) for i in range(3)]
            tn4 = [tcols[min(i, len(tcols) - 1)] for i in range(3)]
            bn4 = [bcols[min(i, len(bcols) - 1)] for i in range(3)]
            _v4m = str(req.get("v4tpl") or "").strip() or None
        SX.build_video4(t4, b4, tn4, bn4,
                        os.path.join(psdd, "视频图4.psd"), os.path.join(off, "视频图4.jpg"),
                        master=_v4m)
        log("完成：1 张（视频图4-2色），用时 %.0fs → %s" % (time.time() - t0, off))
        return {"outdir": off.replace("\\", "/"), "count": 1, "files": ["视频图4.jpg"]}

    # 主图1–5
    for i, (tp, bp) in enumerate(pairs, 1):
        log("主图%d" % i)
        SL.build("主图1", tp, bp, os.path.join(psdd, "主图%d.psd" % i),
                 os.path.join(off, "主图%d.jpg" % i), master=_m(i))
        made.append("主图%d.jpg" % i)

    # 视频图1 / 长图（主图1 素材）
    tp1, bp1 = pairs[0]
    SL.build("视频图1", tp1, bp1, os.path.join(psdd, "视频图1.psd"), os.path.join(off, "视频图1.jpg"),
             master=_m(1))
    SL.build("长图", tp1, bp1, os.path.join(psdd, "长图.psd"), os.path.join(off, "长图.jpg"),
             master=_m(1))
    made += ["视频图1.jpg", "长图.jpg"]

    # 800白底 / 800透明（两端的白底素材；有「透明」素材优先）
    wt = _first(td, r"^白底", r"白底") or pairs[0][0]
    wb = _first(bd, r"^白底", r"白底") or pairs[0][1]
    wt_a = _first(td, r"透明") or wt
    wb_a = _first(bd, r"透明") or wb
    wtp = piece(wt_a, "WHITE_T") if not str(wt_a).lower().endswith(".png") else wt_a
    wbp = piece(wb_a, "WHITE_B") if not str(wb_a).lower().endswith(".png") else wb_a
    SL.build_flat("白底", wtp, wbp, os.path.join(off, "800白底.jpg"))
    SL.build_flat("透明", wtp, wbp, os.path.join(off, "800透明.png"))
    made += ["800白底.jpg", "800透明.png"]

    # 视频图2 / 3（用两端各自的视频图2/3 素材）
    for n in ("2", "3"):
        ft = _first(td, r"^视频图\s*%s$" % n) or pairs[0][0]
        fb = _first(bd, r"^视频图\s*%s$" % n) or pairs[0][1]
        tp, bp = piece(ft, "V%s_T" % n), piece(fb, "V%s_B" % n)
        fn = getattr(SX, "build_video%s" % n)
        mst = str(req.get("v%stpl" % n) or V23_TPL_DEFAULT).strip() or V23_TPL_DEFAULT
        fn(tp, bp, os.path.join(psdd, "视频图%s.psd" % n),
           os.path.join(off, "视频图%s.jpg" % n), master=mst)
        made.append("视频图%s.jpg" % n)

    # 视频图4：2026-12-18 厅长 —— 颜色 ≤2 → `视频图4-2色.psd`（上排 2 件上衣、下排 2 条裤子）；
    # 否则仍 3 色模板。上排 = 上衣（**2 个颜色就放两遍上衣**，只有 1 色时同一件放两遍）；
    # 下排 = 裤子颜色。图按**颜色名素材**取（黑→黑色.jpg，色名与图一致）、色名同步写。
    def _v4_piece(d, cols, i, tag):
        c = cols[min(i, len(cols) - 1)]
        return piece(_color_file(d, c) or pick_main(d, i + 1, c), tag)

    if max(len(tcols), len(bcols)) <= 2:
        t4 = [_v4_piece(td, tcols, i, "T%d" % (i + 1)) for i in range(2)]
        b4 = [_v4_piece(bd, bcols, i, "B%d" % (i + 1)) for i in range(2)]
        tn4 = [tcols[min(i, len(tcols) - 1)] for i in range(2)]
        bn4 = [bcols[min(i, len(bcols) - 1)] for i in range(2)]
        _v4m = "视频图4-2色"
    else:
        t4 = [_v4_piece(td, tcols, 0, "T1"), _v4_piece(td, tcols, 1, "T2"),
              _v4_piece(td, tcols, 2, "T3")]
        b4 = [_v4_piece(bd, bcols, 0, "B1"), _v4_piece(bd, bcols, 1, "B2"),
              _v4_piece(bd, bcols, 2, "B3")]
        tn4 = [tcols[min(i, len(tcols) - 1)] for i in range(3)]
        bn4 = [bcols[min(i, len(bcols) - 1)] for i in range(3)]
        _v4m = str(req.get("v4tpl") or "").strip() or None
    SX.build_video4(t4, b4, tn4, bn4,
                    os.path.join(psdd, "视频图4.psd"), os.path.join(off, "视频图4.jpg"),
                    master=_v4m)
    made.append("视频图4.jpg")

    # 视频图5：4 张细节（上衣 2 + 裤子 2）
    det_t = _by_stem(td, r"^视频图5", want_order=["(1)", "（1）", "(2)", "（2）"])
    det_b = _by_stem(bd, r"^视频图5", want_order=["(1)", "（1）", "(2)", "（2）"])
    details = (det_t[:2] + det_b[:2])
    while len(details) < 4:
        details.append(details[-1] if details else pairs[0][0])
    SX.build_video5(details[:4], os.path.join(psdd, "视频图5.psd"), os.path.join(off, "视频图5.jpg"),
                    master=(str(req.get("v5tpl") or "").strip() or None))
    made.append("视频图5.jpg")

    # 吊牌 2 张（1吊牌 = 裤子、2吊牌 = 上衣，沿用上架目录既有编号）
    def _fab(tag, body):
        v = str(tag or "").strip() or str(body or "").strip()
        return v.split("\n")[0] if v else ""

    SX.build_tag(req.get("bot_style") or "", req.get("bot_product_name") or "裤子",
                 bcols[0], _fab(req.get("bot_fabric_tag"), req.get("bot_fabric_body")),
                 os.path.join(off, "1吊牌.jpg"), os.path.join(psdd, "1吊牌.psd"))
    SX.build_tag(req.get("top_style") or "", req.get("top_product_name") or "上衣",
                 tcols[0], _fab(req.get("top_fabric_tag"), req.get("top_fabric_body")),
                 os.path.join(off, "2吊牌.jpg"), os.path.join(psdd, "2吊牌.psd"))
    made += ["1吊牌.jpg", "2吊牌.jpg"]

    # SKU 单品
    for i, c in enumerate(tcols):
        p = tsku(i)
        for fleece, folder, suffix in ((False, sku, ""), (True, skua, "加绒")):
            if fleece and not fleece_on:
                continue
            nm = "%s上衣%s" % (c, suffix)
            SX.build_sku_single(p, c + "上衣", fleece, os.path.join(psdd, "SKU_" + nm + ".psd"),
                                os.path.join(folder, nm + ".jpg"))
            made.append(("SKU/" if not fleece else "SKU_加绒/") + nm + ".jpg")
    for i, c in enumerate(bcols):
        p = bsku(i)
        for fleece, folder, suffix in ((False, sku, ""), (True, skua, "加绒")):
            if fleece and not fleece_on:
                continue
            nm = "%s裤子%s" % (c, suffix)
            SX.build_sku_single(p, c + "裤子", fleece, os.path.join(psdd, "SKU_" + nm + ".psd"),
                                os.path.join(folder, nm + ".jpg"))
            made.append(("SKU/" if not fleece else "SKU_加绒/") + nm + ".jpg")

    # SKU 套装（全矩阵）
    for ti, tc in enumerate(tcols):
        for bi, bc in enumerate(bcols):
            label = "%s上衣+%s裤子" % (tc, bc)
            tp, bp = tsku(ti), bsku(bi)
            for fleece, folder, suffix in ((False, sku, ""), (True, skua, "加绒")):
                if fleece and not fleece_on:
                    continue
                nm = label + suffix
                SX.build_sku_combo(tp, bp, label, os.path.join(psdd, "SKU_" + nm + ".psd"),
                                   os.path.join(folder, nm + ".jpg"), fleece=fleece)
                made.append(("SKU/" if not fleece else "SKU_加绒/") + nm + ".jpg")

    log("完成：%d 张，用时 %.0fs → %s" % (len(made), time.time() - t0, off))
    return {"outdir": off.replace("\\", "/"), "count": len(made), "files": made}


def main():
    ap = argparse.ArgumentParser(description="套装整套出图")
    ap.add_argument("--need", required=True)
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--no-psd", action="store_true")
    ap.add_argument("--only", default="", help="只出某张：视频图4")
    a = ap.parse_args()
    try:
        r = build_all(a.need, keep_psd=not a.no_psd, only=a.only)
        print("OUTDIR=%s" % r["outdir"])
        print("COUNT=%d" % r["count"])
        return 0
    except Exception as exc:  # noqa: BLE001
        print("失败：%s" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
