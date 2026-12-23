# -*- coding: utf-8 -*-
"""套装双件 6:4 布局（E273）。

## 业务口径（2026-12-12 厅长）

一套衣服 = 上衣 + 裤子两件素材，套到同一张主图里：
- 上衣占 **6 成宽度**，裤子占 **4 成宽度**（宽度按「可用宽度」分，不是按画布宽）
- 两件之间留固定间隙，**互不遮挡**
- 高度由各自素材的宽高比推出来（contain，不裁切、不拉伸）
- 垂直各自在服装区居中

## 布局公式

    可用宽 = 画布宽 − 左边距 − 右边距 − 间隙
    上衣宽 = 可用宽 × 0.6          裤子宽 = 可用宽 × 0.4
    上衣高 = 上衣宽 ÷ 上衣素材宽高比  裤子高 = 裤子宽 ÷ 裤子素材宽高比
    上衣 x = 左边距                  裤子 x = 左边距 + 上衣宽 + 间隙
    上衣 y = 上衣区中心 y − 上衣高/2   裤子 y = 裤子区中心 y − 裤子高/2

边距 / 间隙 / 垂直中心三个参数是**从模板量出来的**（见 TEMPLATES），
不是拍脑袋的常数——换模板就要重新量。

## 为什么裤子高度不跟模板一致

裤子素材宽高比比模板裤子区宽（实测 0.448 vs 0.406），按 4 成宽度定尺寸后
高度自然比模板矮。按高度 contain 会把宽度撑破 4 成，违反口径，所以**宽度优先**。

## 用法

    python suit_layout.py --check                      # 只算布局，不出图
    python suit_layout.py --top a.png --bot b.png --tpl 主图1
"""
import argparse
import os
import subprocess
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))         # 07_运行区/psrun
RUN = os.path.dirname(HERE)                               # 07_运行区
# 2026-12-13 厅长：套装模板统一从 `G:\3.PS模板\AI模板\psd母版\套装模板` 读（只读，不复制）。
# 目录结构：主图/<母版>_1比1|2比3|3比4.psd；视频图2/3/4/5 各自子目录。
TPL_DIR = os.environ.get("PSRUN_SUIT_TPL") or r"G:\3.PS模板\AI模板\psd母版\套装模板"
TPL_DIR_FALLBACKS = [r"E:\ceshi\套装模板", os.path.join(RUN, "templates", "suit")]

TOP_RATIO = 0.6        # 上衣占 6 成宽度
BOT_RATIO = 0.4        # 裤子占 4 成宽度

# 模板参数（画布 / 左右边距 / 间隙 / 上衣区中心 y / 裤子区中心 y）
# 这几个数是从 HK26693 三张模板里量出来的，见文件头说明
TEMPLATES = {
    "主图1": dict(file="主图/T01_1比1.psd", w=800, h=800,
                  pad_l=48, pad_r=73, gap=45, top_cy=374, bot_cy=384,
                  top_layer="卫衣_双击替换", bot_layer="裤子_双击替换"),
    "视频图1": dict(file="主图/T01_3比4.psd", w=750, h=1000,
                    pad_l=8, pad_r=33, gap=43, top_cy=500, bot_cy=515,
                    top_layer="卫衣_双击替换", bot_layer="裤子_双击替换"),
    "长图": dict(file="主图/T01_2比3.psd", w=800, h=1200,
                 pad_l=20, pad_r=37, gap=45, top_cy=634, bot_cy=636,
                 top_layer="卫衣_双击替换", bot_layer="裤子_双击替换"),
}


# 2026-12-13 厅长：**白底图 / 透明图重新制作**——制作方法和主图一样：
#   先抠成透明 → 按 6:4 摆进模板位 → 白底用纯白背景、透明图留透明通道。
# 这两张不是 PSD 模板（没有设计层），直接按「主图1」的服装区几何在 800×800 画布上合成。
# 画布尺寸跟主图 800白底 / 800透明 同一口径（suite.py：800×800，contain 不裁切）。
FLAT = {
    "白底": dict(w=800, h=800, pad_l=48, pad_r=73, gap=45, top_cy=374, bot_cy=384,
                 bg="white", ext=".jpg"),
    "透明": dict(w=800, h=800, pad_l=48, pad_r=73, gap=45, top_cy=374, bot_cy=384,
                 bg="none", ext=".png"),
}
TEMPLATE_NAMES = list(TEMPLATES) + list(FLAT)

# 模板族 → 三比例文件名（套装模板库：主图/T01_1比1.psd、T01_3比4.psd、T01_2比3.psd）
RATIO_SUFFIX = {"主图1": "1比1", "视频图1": "3比4", "长图": "2比3"}


def tpl_file(master, tpl):
    """按「套装模板」里的母版名（如 T01）解析 PSD 路径；master 空则用默认。"""
    if not master:
        return TEMPLATES[tpl]["file"]
    return "主图/%s_%s.psd" % (master, RATIO_SUFFIX.get(tpl, "1比1"))


def _cfg(tpl):
    c = TEMPLATES.get(tpl) or FLAT.get(tpl)
    if not c:
        raise KeyError("未知模板：%s" % tpl)
    return c


def available_width(tpl):
    c = _cfg(tpl)
    return c["w"] - c["pad_l"] - c["pad_r"] - c["gap"]


def layout_boxes(tpl, top_size, bot_size):
    """算两件服装的框。top_size / bot_size = (w, h) 素材像素尺寸。

    返回 dict: {top: [x, y, w, h], bot: [x, y, w, h], avail, gap}
    """
    c = _cfg(tpl)
    avail = available_width(tpl)
    top_w = int(round(avail * TOP_RATIO))
    bot_w = avail - top_w

    top_ratio = float(top_size[0]) / float(top_size[1])
    bot_ratio = float(bot_size[0]) / float(bot_size[1])
    top_h = int(round(top_w / top_ratio))
    bot_h = int(round(bot_w / bot_ratio))

    tx = c["pad_l"]
    ty = int(round(c["top_cy"] - top_h / 2.0))
    bx = c["pad_l"] + top_w + c["gap"]
    by = int(round(c["bot_cy"] - bot_h / 2.0))

    return {
        "top": [tx, ty, top_w, top_h],
        "bot": [bx, by, bot_w, bot_h],
        "avail": avail,
        "gap": bx - (tx + top_w),
    }


REMBG_PY = os.environ.get("PSRUN_REMBG_PY") or os.path.join(
    RUN, "rembg_env", "Scripts", "python.exe")


def _cutout_env(src, dst, model="u2net"):
    """主 venv 没装 rembg 时，用 `rembg_env` 的 rembg CLI 抠图（与 suite.py 同一套环境）。

    2026-12-13：套装素材是 4480/5000 的平铺白底图，主 venv 跑不了 rembg 时原来的阈值抠图
    会把浅灰/白色的边缘啃掉一圈，所以这里补一条「独立环境抠图」的路。
    """
    if not os.path.exists(REMBG_PY):
        return False
    # rembg 2.x 的 console script 要 rembg[cpu,cli] 装 click，本机没装 → 直接 python -c
    cmd = [REMBG_PY, "-c",
           "import sys;from rembg import new_session,remove;from PIL import Image;"
           "remove(Image.open(sys.argv[1]),session=new_session(sys.argv[3])).save(sys.argv[2])",
           src, dst, model]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=900)
        ok = r.returncode == 0 and os.path.exists(dst)
        if not ok:
            print("[suit] rembg_env 抠图失败：%s" % (r.stderr or b"")[-200:])
        return ok
    except Exception as exc:  # noqa: BLE001
        print("[suit] rembg_env 调用异常：%s" % exc)
        return False


def _cutout(src, model="u2net", full=True):
    """rembg 抠图。跑在 rembg_env 里；失败返回 None（调用方回落 PIL 阈值）。"""
    try:
        from rembg import new_session, remove
    except Exception:  # noqa: BLE001
        return None
    sess = new_session(model)
    im = Image.open(src).convert("RGB")
    out = remove(im, session=sess)
    a = np.asarray(out)
    ys, xs = np.where(a[..., 3] > 128)
    if len(ys) == 0:
        return None
    return out.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))


def prepare_piece(src, dst, model="u2net"):
    """素材准备：抠透明底 + 裁到内容边界。返回 (dst, (w, h))。

    rembg 不可用时退回「与白底差异」阈值法（E109 的老口径），并打日志。
    """
    cut = _cutout(src, model=model)
    if cut is None and _cutout_env(src, dst, model=model):
        # rembg_env 已把透明图写到 dst（未裁边）→ 读回来裁到内容边界
        im = Image.open(dst).convert("RGBA")
        a = np.asarray(im)
        ys, xs = np.where(a[..., 3] > 128)
        if len(ys) == 0:
            raise RuntimeError("抠图失败：rembg_env 输出全透明？%s" % src)
        cut = im.crop((int(xs.min()), int(ys.min()),
                       int(xs.max()) + 1, int(ys.max()) + 1))
        cut.save(dst)
        return dst, (cut.width, cut.height)
    if cut is None:
        im = Image.open(src).convert("RGB")
        a = np.asarray(im).astype(int)
        diff = np.abs(a - 255).max(axis=2)
        m = diff > 18
        ys, xs = np.where(m)
        if len(ys) == 0:
            raise RuntimeError("抠图失败：素材全白？%s" % src)
        cut = im.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)).convert("RGBA")
        rgba = np.asarray(cut).copy()
        rgba[..., 3] = np.where(m[ys.min():ys.max() + 1, xs.min():xs.max() + 1], 255, 0)
        cut = Image.fromarray(rgba, "RGBA")
        print("[suit] rembg 不可用，退回阈值抠图：%s" % os.path.basename(src))
    cut.save(dst)
    return dst, (cut.width, cut.height)


def build(tpl, top_png, bot_png, out_psd, out_jpg=None, name=None, master=None):
    """把已抠好的两件素材套进模板，导出 PSD + JPG。

    做法：打开模板 → 替换两个智能对象内容 → 按 layout_boxes 把 bounds 摆正 → 导出。
    替换内容后 PS 会重置图层变换，所以必须事后重设 bounds（DOM resize + translate）。
    """
    sys.path.insert(0, os.path.join(RUN, "ps-bridge", "src"))
    from ps_com import PSCom  # noqa: E402

    def js(code):
        ps = PSCom()
        ps.connect()
        return ps._do_js(code)

    c = dict(TEMPLATES[tpl])
    if master:
        c["file"] = tpl_file(master, tpl)
    tpl_path = os.path.join(TPL_DIR, c["file"]).replace("\\", "/")
    if not os.path.exists(tpl_path):
        for root in TPL_DIR_FALLBACKS:
            alt = os.path.join(root, c["file"]).replace("\\", "/")
            if os.path.exists(alt):
                tpl_path = alt
                break
            alt2 = os.path.join(root, os.path.basename(c["file"])).replace("\\", "/")
            if os.path.exists(alt2):
                tpl_path = alt2
                break
        else:
            raise RuntimeError("模板不存在：%s" % tpl_path)

    ti = Image.open(top_png)
    bi = Image.open(bot_png)
    lay = layout_boxes(tpl, (ti.width, ti.height), (bi.width, bi.height))
    print("[suit] %s  可用宽 %d  %s %dx%d at (%d,%d)  %s %dx%d at (%d,%d)  间隙 %d"
          % (tpl, lay["avail"], "上衣", lay["top"][2], lay["top"][3], lay["top"][0], lay["top"][1],
             "裤子", lay["bot"][2], lay["bot"][3], lay["bot"][0], lay["bot"][1], lay["gap"]))

    tp = os.path.abspath(tpl_path).replace("\\", "/")
    op = os.path.abspath(out_psd).replace("\\", "/")
    jp = os.path.abspath(out_jpg).replace("\\", "/") if out_jpg else ""

    code = r'''
while (app.documents.length > 0) app.documents[0].close(SaveOptions.DONOTSAVECHANGES);
app.preferences.rulerUnits = Units.PIXELS;
var doc = app.open(new File('%(tpl)s'));
var out = [];

function findIn(d, nm) {
  var st = [];
  for (var i = 0; i < d.layers.length; i++) st.push(d.layers[i]);
  while (st.length) {
    var L = st.shift();
    if (L.name === nm) return L;
    if (L.typename === 'LayerSet') for (var j = 0; j < L.layers.length; j++) st.push(L.layers[j]);
  }
  return null;
}

// 替换内容 + 摆正 bounds
function place(layerName, png, bx, by, bw, bh, tag) {
  var L = findIn(doc, layerName);
  if (!L) { out.push(tag + ' 未找到图层 ' + layerName); return; }
  doc.activeLayer = L;
  var d = new ActionDescriptor();
  d.putPath(charIDToTypeID('null'), new File(png));
  executeAction(stringIDToTypeID('placedLayerReplaceContents'), d, DialogModes.NO);
  var b = L.bounds;
  var cw = b[2].as('px') - b[0].as('px'), ch = b[3].as('px') - b[1].as('px');
  L.resize(bw / cw * 100, bh / ch * 100, AnchorPosition.MIDDLECENTER);
  b = L.bounds;
  L.translate(bx - b[0].as('px'), by - b[1].as('px'));
  b = L.bounds;
  out.push(tag + ' -> (' + b[0].as('px') + ',' + b[1].as('px') + ')-(' +
           b[2].as('px') + ',' + b[3].as('px') + ')');
}

place(%(tl)s, '%(tp)s', %(tx)d, %(ty)d, %(tw)d, %(th)d, '上衣');
place(%(bl)s, '%(bp)s', %(bx)d, %(by)d, %(bw)d, %(bh)d, '裤子');

doc.saveAs(new File('%(op)s'), new PhotoshopSaveOptions(), true, Extension.LOWERCASE);
if ('%(jp)s' !== '') {
  var o = new JPEGSaveOptions(); o.quality = 12;
  doc.saveAs(new File('%(jp)s'), o, true, Extension.LOWERCASE);
}
doc.close(SaveOptions.DONOTSAVECHANGES);
out.join(String.fromCharCode(10));
''' % {
        "tpl": tp, "tp": os.path.abspath(top_png).replace("\\", "/"),
        "tl": '"%s"' % c["top_layer"],
        "tx": lay["top"][0], "ty": lay["top"][1], "tw": lay["top"][2], "th": lay["top"][3],
        "bl": '"%s"' % c["bot_layer"],
        "bp": os.path.abspath(bot_png).replace("\\", "/"),
        "bx": lay["bot"][0], "by": lay["bot"][1], "bw": lay["bot"][2], "bh": lay["bot"][3],
        "op": op, "jp": jp,
    }
    return js(code)


def _fit_canvas(lay, c, margin=4):
    """整组等比缩到画布内（含 margin），保持 6:4 与相对位置；不溢出就原样返回。

    「上衣/裤子 6:4 宽度」是口径，但**全身模特素材**（宽高比 ~0.45）按 6 成宽度算出的高度
    会超出画布（800 高分不出 848 高的上衣）。主图模板里是靠设计区容纳，白底/透明没有设计区，
    所以这里必须等比缩，不能裁（裁了就不完整）。
    """
    W, H = c["w"], c["h"]
    bs = [lay["top"], lay["bot"]]
    gx0 = min(b[0] for b in bs); gx1 = max(b[0] + b[2] for b in bs)
    gy0 = min(b[1] for b in bs); gy1 = max(b[1] + b[3] for b in bs)
    gw, gh = gx1 - gx0, gy1 - gy0
    if gw <= 0 or gh <= 0:
        return lay, 1.0
    k = min(1.0, (W - 2 * margin) / float(gw), (H - 2 * margin) / float(gh))
    if k >= 1.0:
        return lay, 1.0
    offx = margin + ((W - 2 * margin) - gw * k) / 2.0
    offy = margin + ((H - 2 * margin) - gh * k) / 2.0
    out = dict(lay)
    for key in ("top", "bot"):
        x, y, w, h = lay[key]
        out[key] = [int(round(offx + (x - gx0) * k)), int(round(offy + (y - gy0) * k)),
                    max(1, int(round(w * k))), max(1, int(round(h * k)))]
    return out, k


def build_flat(tpl, top_png, bot_png, out_path):
    """白底 / 透明：抠好的两件 → 6:4 摆进 800×800 → 纯白底(JPG) / 透明底(PNG)。

    2026-12-13 厅长：制作方法和主图一样——**先抠透明再放**，白底用纯白背景；
    透明图直接留 alpha，不垫白。
    """
    c = FLAT[tpl]
    ti = Image.open(top_png).convert("RGBA")
    bi = Image.open(bot_png).convert("RGBA")
    lay = layout_boxes(tpl, ti.size, bi.size)
    lay, k = _fit_canvas(lay, c)
    print("[suit] %s %dx%d 上衣 %dx%d at (%d,%d) 裤子 %dx%d at (%d,%d) 缩放 %.3f"
          % (tpl, c["w"], c["h"], lay["top"][2], lay["top"][3], lay["top"][0], lay["top"][1],
             lay["bot"][2], lay["bot"][3], lay["bot"][0], lay["bot"][1], k))

    if c["bg"] == "white":
        canvas = Image.new("RGB", (c["w"], c["h"]), (255, 255, 255))
    else:
        canvas = Image.new("RGBA", (c["w"], c["h"]), (0, 0, 0, 0))
    for piece, box in ((ti, lay["top"]), (bi, lay["bot"])):
        im = piece.resize((box[2], box[3]), Image.LANCZOS)
        if canvas.mode == "RGB":
            canvas.paste(im, (box[0], box[1]), im)          # 按 alpha 合成到纯白
        else:
            canvas.alpha_composite(im, (box[0], box[1]))
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    if c["bg"] == "white":
        canvas.save(out_path, "JPEG", quality=95, subsampling=0)
    else:
        canvas.save(out_path, "PNG")
    return ("%s -> %s（%d×%d，缩放 %.3f）"
            % (tpl, os.path.basename(out_path), c["w"], c["h"], k))


def main():
    ap = argparse.ArgumentParser(description="套装双件 6:4 布局")
    ap.add_argument("--top", help="上衣素材")
    ap.add_argument("--bot", help="裤子素材")
    ap.add_argument("--tpl", default="主图1", choices=TEMPLATE_NAMES)
    ap.add_argument("--out", default="", help="输出 PSD 路径")
    ap.add_argument("--jpg", default="", help="输出 JPG 路径")
    ap.add_argument("--check", action="store_true", help="只算布局不出图")
    a = ap.parse_args()

    if a.check:
        for t in TEMPLATE_NAMES:
            lay = layout_boxes(t, (1720, 3841), (1720, 3841))
            print("%-8s 可用宽 %3d  上衣 %dx%d  裤子 %dx%d  间隙 %d"
                  % (t, lay["avail"], lay["top"][2], lay["top"][3],
                     lay["bot"][2], lay["bot"][3], lay["gap"]))
        return 0

    if not (a.top and a.bot):
        ap.print_help()
        return 2
    if not a.out:
        a.out = os.path.splitext(a.top)[0] + "_套装_" + a.tpl + ".psd"
    if a.tpl in FLAT:
        print(build_flat(a.tpl, a.top, a.bot, a.out))
    else:
        print(build(a.tpl, a.top, a.bot, a.out, a.jpg or None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
