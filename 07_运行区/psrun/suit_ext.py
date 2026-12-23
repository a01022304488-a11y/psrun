# -*- coding: utf-8 -*-
"""套装扩展出图（2026-12-13）：视频图2/3/5、视频图4、SKU（单品/两件套）。

统一做法：
  1. PIL 侧准备图片（合成 / 裁切 / 缩放到目标框）
  2. PS 侧只做「替换智能对象 + 摆正 bounds + 改文字 + 开/关组」——一个通用 ops 执行器
"""
import json
import os
import re
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(RUN, "ps-bridge", "src"))

# 2026-12-13：套装模板统一从 G: 母版库读（E: 老目录兜底）
TPL_SUIT = r"G:\3.PS模板\AI模板\psd母版\套装模板"
TPL_SUIT_ALTS = [r"E:\ceshi\套装模板"]
TPL_SKU_SINGLE = r"G:\3.PS模板\AI模板\psd母版\SKU模板\SKU图加绒模板-四种.psd"
TPL_SKU_PAIR = r"G:\3.PS模板\SKU组合\两件装SKU.psd"
TPL_TAG = r"G:\3.PS模板\AI模板\psd母版\吊牌模板\吊牌模板.psd"

# 2026-12-13 厅长：SKU（单件/套装）统一用**同一个**模板，加绒默认开**第 5 套**火焰
SKU_FLAME_GROUP = "04 保暖卖点｜火焰与绒毛可独立替换"
SKU_FLAME_GROUPS = ["sku火焰加绒-1", "sku火焰加绒-2", "sku火焰加绒-3",
                    "sku火焰加绒-4", "sku火焰加绒-5"]
SKU_FLAME_WANT = "sku火焰加绒-5"
SKU_PHOTO_BOX = [0, -107, 800, 693]


# ── PIL 合成 ────────────────────────────────────────────────────────────
def compose_pair(top, bot, box, bg=(255, 255, 255), gap=None):
    """把两件按 6:4 摆进 box（x,y,w,h），高度按宽高比推，整组缩放不超出，垂直居中。

    返回 (canvas_image, meta)。box 为画布坐标；bg=None 时输出 RGBA 透明底。
    """
    bx, by, bw, bh = box
    if gap is None:
        gap = max(24, int(round(bw * 0.06)))
    top = top.convert("RGBA")
    bot = bot.convert("RGBA")
    avail = bw - gap
    top_w = int(round(avail * 0.6))
    bot_w = avail - top_w
    top_h = int(round(top_w * top.height / float(top.width)))
    bot_h = int(round(bot_w * bot.height / float(bot.width)))
    k = min(1.0, bh / float(max(top_h, bot_h)))
    if k < 1.0:
        top_w = int(round(top_w * k)); top_h = int(round(top_h * k))
        bot_w = int(round(bot_w * k)); bot_h = int(round(bot_h * k))
        gap = int(round(gap * k))
    total_w = top_w + gap + bot_w
    x0 = bx + (bw - total_w) // 2
    ty = by + (bh - top_h) // 2
    byy = by + (bh - bot_h) // 2
    canvas = Image.new("RGBA" if bg is None else "RGB",
                       (bw, bh), (0, 0, 0, 0) if bg is None else bg)
    for piece, (x, y, w, h) in ((top, (x0, ty, top_w, top_h)),
                                (bot, (x0 + top_w + gap, byy, bot_w, bot_h))):
        im = piece.resize((w, h), Image.LANCZOS)
        if canvas.mode == "RGB":
            canvas.paste(im, (x, y), im)
        else:
            canvas.alpha_composite(im, (x, y))
    return canvas, dict(top=(x0, ty, top_w, top_h),
                        bot=(x0 + top_w + gap, byy, bot_w, bot_h), gap=gap, scale=k)


def fit_image(im, box, mode="cover"):
    """把图按 cover/contain 缩到 box 并居中，返回 box 大小的图（超出部分裁掉）。"""
    bx, by, bw, bh = box
    im = im.convert("RGBA")
    sx, sy = bw / float(im.width), bh / float(im.height)
    k = max(sx, sy) if mode == "cover" else min(sx, sy)
    im = im.resize((max(1, int(round(im.width * k))), max(1, int(round(im.height * k)))),
                   Image.LANCZOS)
    canvas = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    canvas.alpha_composite(im, ((bw - im.width) // 2, (bh - im.height) // 2))
    return canvas


def save_flat(im, path, bg=(255, 255, 255)):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if str(path).lower().endswith((".jpg", ".jpeg")):
        base = Image.new("RGB", im.size, bg)
        base.paste(im, (0, 0), im if im.mode == "RGBA" else None)
        base.save(path, "JPEG", quality=95, subsampling=0)
    else:
        im.save(path, "PNG")


def _prep(src, box, tmp, mode="cover"):
    """把素材预裁成「正好 box 大小」，再让 PS 用 contain 放 —— 这样不会被窗口裁歪、也不溢出。"""
    im = fit_image(Image.open(src), (0, 0, box[2], box[3]), mode)
    save_flat(im, tmp)
    return tmp


# ── PS ops 执行器 ───────────────────────────────────────────────────────
_JS_HEAD = r"""
app.preferences.rulerUnits = Units.PIXELS;
// 2026-12-13：**不许**先把 PS 里所有已打开文档关掉 —— 人正在改的模板会被无存关掉。
// 只处理本脚本要用的模板；若它已在 PS 里打开且未保存，先替人存盘再继续。
var tplPath = %(tpl)s;
// 只处理「同名模板」这一份文档：有未保存修改先替你保存，再关掉重开（强制读盘，不吃旧缓存）
for (var i = app.documents.length - 1; i >= 0; i--) {
  var d0 = app.documents[i];
  try {
    if (d0.fullName && d0.fullName.fsName === tplPath) {
      if (d0.saved === false) { d0.save(); out.push('模板有未保存修改 → 已保存：' + tplPath); }
      d0.close(SaveOptions.DONOTSAVECHANGES);
    }
  } catch (e0) {}
}
try { app.purge(PurgeTarget.ALLCACHES); } catch (e1) {}
var doc = app.open(new File(tplPath));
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
function allNamed(d, nm) {
  var st = [], res = [];
  for (var i = 0; i < d.layers.length; i++) st.push(d.layers[i]);
  while (st.length) {
    var L = st.shift();
    if (L.name === nm) res.push(L);
    if (L.typename === 'LayerSet') for (var j = 0; j < L.layers.length; j++) st.push(L.layers[j]);
  }
  return res;
}
function setVis(nm, vis, all) {
  var list = all ? allNamed(doc, nm) : [findIn(doc, nm)];
  var n = 0;
  for (var i = 0; i < list.length; i++) { if (list[i]) { list[i].visible = vis; n++; } }
  if (!n) out.push('未见图层 ' + nm);
}
function setTextIdx(nm, idx, txt, sz) {
  var list = allNamed(doc, nm);
  if (!list.length) { out.push('未见文字 ' + nm); return; }
  var L = list[Math.min(idx, list.length - 1)];
  if (L.kind !== LayerKind.TEXT) { out.push('非文字层 ' + nm); return; }
  L.textItem.contents = txt;
  if (sz > 0) L.textItem.size = new UnitValue(sz, 'pt');
}
function setTextByPos(prefix, texts, tag) {
  // 2026-12-18 厅长（视频图4-2色）：色名层有**同名两份**（上排/下排 白花灰），按名字+idx 不可靠。
  // 这里按**视觉位置**排序：先分排（y 中心 /160 取整）、行内从左到右，再依次写。
  var arr = [];
  (function w(g) {
    for (var i = 0; i < g.layers.length; i++) {
      var L = g.layers[i];
      if (L.typename === 'LayerSet') w(L);
      else if (L.kind === LayerKind.TEXT && L.name.indexOf(prefix) === 0) arr.push(L);
    }
  })(doc);
  arr.sort(function (a, b) {
    var ba = a.bounds, bb = b.bounds;
    var ya = (ba[1].as('px') + ba[3].as('px')) / 2;
    var yb = (bb[1].as('px') + bb[3].as('px')) / 2;
    var ra = Math.floor(ya / 160), rb = Math.floor(yb / 160);
    if (ra !== rb) return ra - rb;
    return ba[0].as('px') - bb[0].as('px');
  });
  for (var i = 0; i < texts.length && i < arr.length; i++) {
    if (texts[i] !== '' && texts[i] !== null) arr[i].textItem.contents = String(texts[i]);
  }
  out.push(tag + ' x' + arr.length + ' -> ' + texts.join('/'));
}

function placeInGroup(groupName, nth, png, bx, by, bw, bh, mode, tag) {
  var G = findIn(doc, groupName);
  if (!G) { out.push('未找到组 ' + groupName); return; }
  var cands = [];
  for (var i = 0; i < G.layers.length; i++) {
    var L = G.layers[i];
    if (L.typename === 'ArtLayer' && L.kind === LayerKind.SMARTOBJECT) cands.push(L);
  }
  var L = cands[Math.min(nth, cands.length - 1)];
  if (!L) { out.push(groupName + ' 里没有智能对象'); return; }
  doc.activeLayer = L;
  var d = new ActionDescriptor();
  d.putPath(charIDToTypeID('null'), new File(png));
  executeAction(stringIDToTypeID('placedLayerReplaceContents'), d, DialogModes.NO);
  var b = L.bounds;
  var cw = b[2].as('px') - b[0].as('px'), ch = b[3].as('px') - b[1].as('px');
  var sc = (mode === 'cover') ? Math.max(bw / cw, bh / ch) : Math.min(bw / cw, bh / ch);
  L.resize(sc * 100, sc * 100, AnchorPosition.MIDDLECENTER);
  b = L.bounds;
  var nw = b[2].as('px') - b[0].as('px'), nh = b[3].as('px') - b[1].as('px');
  var nx = bx + (bw - nw) / 2, ny = by + (bh - nh) / 2;
  L.translate(nx - b[0].as('px'), ny - b[1].as('px'));
  out.push(tag + ' -> ' + Math.round(nw) + 'x' + Math.round(nh) +
           ' @' + Math.round(nx) + ',' + Math.round(ny));
}
function placeContent(layerName, png, bx, by, bw, bh, mode, tag) {
  var L = findIn(doc, layerName);
  if (!L) { out.push(tag + ' 未找到 ' + layerName); return; }
  doc.activeLayer = L;
  var d = new ActionDescriptor();
  d.putPath(charIDToTypeID('null'), new File(png));
  executeAction(stringIDToTypeID('placedLayerReplaceContents'), d, DialogModes.NO);
  var b = L.bounds;
  var cw = b[2].as('px') - b[0].as('px'), ch = b[3].as('px') - b[1].as('px');
  var sc = (mode === 'cover') ? Math.max(bw / cw, bh / ch) : Math.min(bw / cw, bh / ch);
  L.resize(sc * 100, sc * 100, AnchorPosition.MIDDLECENTER);
  b = L.bounds;
  var nw = b[2].as('px') - b[0].as('px'), nh = b[3].as('px') - b[1].as('px');
  var nx = bx + (bw - nw) / 2, ny = by + (bh - nh) / 2;
  L.translate(nx - b[0].as('px'), ny - b[1].as('px'));
  out.push(tag + ' -> ' + Math.round(nw) + 'x' + Math.round(nh) +
           ' @' + Math.round(nx) + ',' + Math.round(ny));
}
"""

_JS_TAIL = r"""
doc.saveAs(new File(%(psd)s), new PhotoshopSaveOptions(), true, Extension.LOWERCASE);
if (%(jpg)s !== '') {
  var o = new JPEGSaveOptions(); o.quality = 12;
  doc.saveAs(new File(%(jpg)s), o, true, Extension.LOWERCASE);
}
doc.close(SaveOptions.DONOTSAVECHANGES);
out.join(String.fromCharCode(10));
"""


def ps_apply(tpl, ops, out_psd, out_jpg=""):
    """打开模板 → 按 ops 依次操作 → 存 PSD/JPG。

    ops 每项：
      {"kind":"place", "layer":名, "png":路径, "box":[x,y,w,h], "mode":"cover|contain", "tag":名}
      {"kind":"vis",   "layer":名, "visible":true/false, "all":true}
      {"kind":"text",  "layer":名, "text":..., "idx":0}
    """
    from ps_com import PSCom  # noqa: E402
    from PIL import Image as _Im
    lines = []
    for op in ops:
        k = op.get("kind")
        if k == "place":
            png = os.path.abspath(op["png"]).replace("\\", "/")
            sz = _Im.open(png).size
            bx, by, bw, bh = op["box"]
            # 内容先按目标框比例缩放，PS 只做「等比铺满/装入」
            lines.append("placeContent(%s, %s, %d, %d, %d, %d, '%s', %s);" % (
                json.dumps(op["layer"], ensure_ascii=False), json.dumps(png),
                bx, by, bw, bh, op.get("mode", "contain"),
                json.dumps(op.get("tag") or op["layer"], ensure_ascii=False)))
            lines.append("// src %dx%d" % sz)
        elif k == "place_group":
            png = os.path.abspath(op["png"]).replace("\\", "/")
            bx, by, bw, bh = op["box"]
            lines.append("placeInGroup(%s, %d, %s, %d, %d, %d, %d, '%s', %s);" % (
                json.dumps(op["group"], ensure_ascii=False), int(op.get("nth", 0)),
                json.dumps(png), bx, by, bw, bh, op.get("mode", "contain"),
                json.dumps(op.get("tag") or op["group"], ensure_ascii=False)))
        elif k == "texts_pos":
            lines.append("setTextByPos(%s, %s, %s);" % (
                json.dumps(op.get("prefix", "色名"), ensure_ascii=False),
                json.dumps([str(x) for x in (op.get("texts") or [])], ensure_ascii=False),
                json.dumps(op.get("tag") or "色名", ensure_ascii=False)))
        elif k == "vis":
            lines.append("setVis(%s, %s, %s);" % (
                json.dumps(op["layer"], ensure_ascii=False),
                "true" if op.get("visible", True) else "false",
                "true" if op.get("all") else "false"))
        elif k == "text":
            lines.append("setTextIdx(%s, %d, %s, %s);" % (
                json.dumps(op["layer"], ensure_ascii=False), int(op.get("idx", 0)),
                json.dumps(str(op["text"]), ensure_ascii=False),
                ("%g" % float(op["size"])) if op.get("size") else "0"))
    code = (_JS_HEAD % {"tpl": json.dumps(os.path.abspath(tpl).replace("\\", "/"))}
            + "\n".join(lines)
            + _JS_TAIL % {"psd": json.dumps(os.path.abspath(out_psd).replace("\\", "/")),
                          "jpg": json.dumps(os.path.abspath(out_jpg).replace("\\", "/")
                                            if out_jpg else "")})
    ps = PSCom()
    ps.connect()
    r = ps._do_js(code)
    for op in ops:
        t = op.get("_tmp")
        if t and os.path.exists(t):
            try:
                os.remove(t)
            except OSError:
                pass
    return r


# ── 具体业务：视频图 ────────────────────────────────────────────────────
def _tpl(sub, name):
    """按 子目录/文件名 找套装模板（G: 优先，E: 兜底）。"""
    for root in [TPL_SUIT] + TPL_SUIT_ALTS:
        p = os.path.join(root, sub, name)
        if os.path.exists(p):
            return p
    return os.path.join(TPL_SUIT, sub, name)


def build_video2(top, bot, out_psd, out_jpg, colors="", bg=(220, 219, 217), master=None):
    """视频图2：整幅「主图像」换成 6:4 套装合成图（背景沿用模板米灰）。"""
    tpl = _tpl("视频图2", "%s.psd" % (master or "T01"))
    tmp = os.path.join(os.path.dirname(out_psd), "_tmp_v2.png")
    canvas, meta = compose_pair(Image.open(top), Image.open(bot),
                                (24, 30, 702, 820), bg=bg)
    full = Image.new("RGB", (750, 1000), bg)
    full.paste(canvas, (24, 30))
    save_flat(full, tmp)
    ops = [{"kind": "place", "layer": "01_主图像与背景（嵌入智能对象）",
            "png": tmp, "box": [0, 0, 750, 1000], "mode": "contain", "tag": "主图像"}]
    r = ps_apply(tpl, ops, out_psd, out_jpg)
    os.remove(tmp)
    return r


def build_video3(top, bot, out_psd, out_jpg, master=None):
    """视频图3：深底模板，只把「正面模特图片」窗口换成套装合成图（白底 contain）。"""
    tpl = _tpl("视频图3", "%s.psd" % (master or "T01"))
    tmp = os.path.join(os.path.dirname(out_psd), "_tmp_v3.png")
    canvas, meta = compose_pair(Image.open(top), Image.open(bot),
                                (0, 0, 598, 659), bg=(238, 238, 238))
    save_flat(canvas, tmp)
    ops = [{"kind": "place", "layer": "正面模特图片_图片_双击替换",
            "png": tmp, "box": [75, 146, 598, 659], "mode": "contain", "tag": "窗口"}]
    r = ps_apply(tpl, ops, out_psd, out_jpg)
    os.remove(tmp)
    return r


def build_video5(details, out_psd, out_jpg, master=None):
    """视频图5：4 个细节窗口 ← 细节图（cover）。details = [领口, 袖口, 口袋, 后领] 路径。"""
    tpl = _tpl("视频图5", "%s.psd" % (master or "视频图5"))
    boxes = {"领口_图片_双击替换": [21, 190, 347, 370],
             "袖口_图片_双击替换": [382, 189, 348, 371],
             "口袋_图片_双击替换": [16, 574, 347, 369],
             "后领_图片_双击替换": [381, 574, 347, 369]}
    ops = []
    for i, ((layer, box), src) in enumerate(zip(boxes.items(), details)):
        if not src:
            continue
        tmp = os.path.join(os.path.dirname(out_psd), "_tmp_v5_%d.png" % i)
        ops.append({"kind": "place", "layer": layer, "png": _prep(src, box, tmp),
                    "box": box, "mode": "contain", "tag": layer.split("_")[0]})
        ops[-1]["_tmp"] = tmp
    return ps_apply(tpl, ops, out_psd, out_jpg)


def _v4_layout(tpl):
    """读视频图4模板：上排（卫衣）/ 下排（裤子）的智能对象槽位（按 x 从左到右）。"""
    from psd_tools import PSDImage
    psd = PSDImage.open(tpl)
    W, H = psd.size
    ups, downs = [], []
    for l in psd.descendants():
        if l.is_group() or l.kind != 'smartobject' or '替换' not in (l.name or ''):
            continue
        x0, y0, x1, y1 = [int(v) for v in l.bbox]
        if x1 - x0 <= 0 or y1 - y0 <= 0:
            continue
        item = (l.name, [x0, y0, x1 - x0, y1 - y0])
        (ups if (y0 + y1) / 2.0 < H * 0.55 else downs).append(item)
    ups.sort(key=lambda t: t[1][0])
    downs.sort(key=lambda t: t[1][0])
    return ups, downs


def build_video4(tops, bots, names_top, names_bot, out_psd, out_jpg, master=None):
    """视频图4：上排 = 上衣、下排 = 裤子（2 色模板 2+2、3 色模板 3+3），色名按位置写。

    2026-12-18 厅长：2 色用 `视频图4-2色.psd`（上排 2 件上衣、下排 2 条裤子）；
    槽位 / 色名层均从模板 PSD 读，不再硬编码层名与 box（3 色模板也走同一套）。
    """
    tpl = _tpl("视频图4", "%s.psd" % (master or "24_HK26693_视频图4"))
    ups, downs = _v4_layout(tpl)
    ops = []
    for i, (nm, box) in enumerate(ups):
        if i >= len(tops):
            break
        tmp = os.path.join(os.path.dirname(out_psd), "_tmp_v4_t%d.png" % i)
        ops.append({"kind": "place", "layer": nm, "png": _prep(tops[i], box, tmp),
                    "box": box, "mode": "contain", "tag": nm.split("_")[0], "_tmp": tmp})
    for i, (nm, box) in enumerate(downs):
        if i >= len(bots):
            break
        tmp = os.path.join(os.path.dirname(out_psd), "_tmp_v4_b%d.png" % i)
        ops.append({"kind": "place", "layer": nm, "png": _prep(bots[i], box, tmp),
                    "box": box, "mode": "contain", "tag": nm.split("_")[0], "_tmp": tmp})
    names = list(names_top)[:len(ups)] + list(names_bot)[:len(downs)]
    ops.append({"kind": "texts_pos", "prefix": "色名", "texts": names, "tag": "色名"})
    return ps_apply(tpl, ops, out_psd, out_jpg)


# ── 具体业务：SKU ───────────────────────────────────────────────────────
def _sku_flame_ops(fleece):
    """常规 → 5 套全关；加绒 → 只开第 5 套（上层组可见性由母版层序保证）。"""
    ops = []
    for g in SKU_FLAME_GROUPS:
        ops.append({"kind": "vis", "layer": g, "visible": bool(fleece) and g == SKU_FLAME_WANT})
    return ops


def build_sku_single(piece, label, fleece, out_psd, out_jpg, fleece_img=None):
    """单件 SKU（和上衣/裤子线一模一样）：同一个 SKU 模板 + cover 铺满照片框 + 火焰第 5 套。

    · 照片：box [0,-107,800,693]，cover（整幅铺满、裁掉多余）
    · 文案：颜色名称 = `浅灰色上衣`；数量保持母版「1件」
    · 加绒：只开 `sku火焰加绒-5`，常规全关
    """
    tmp = os.path.join(os.path.dirname(out_psd), "_tmp_sku1.png")
    ops = [
        # 照片层可见区只有 0..586（[0,-107,800,693] 上面 107 被画布裁掉）→ 整件 contain 进 800×586，
        # 和参考成品一样：领口/下摆完整、左右留白，不裁不放大。
        {"kind": "place", "layer": "商品原大图_3189×3189_双击替换完整原图",
         "png": _prep(piece, (0, 0, 800, 626), tmp, "contain"),
         "box": [0, 12, 800, 626], "mode": "contain", "tag": "商品"},
        {"kind": "text", "layer": "颜色名称｜可编辑", "text": label},
    ] + _sku_flame_ops(fleece)
    return ps_apply(TPL_SKU_SINGLE, ops, out_psd, out_jpg)


def build_sku_combo(top, bot, label, out_psd, out_jpg, fleece=False, fleece_img=None):
    """套装 SKU：**按套装主图的制作方法**做商品图，再套 SKU 模板。

    2026-12-13 厅长：套装 SKU 的两件要按套装主图那样摆——6:4、主图边距
    （左 48 / 右 73 / 间隙 45、垂直中心 374/384）、纯白底；再把这张 800×800
    按 contain 放进 SKU 模板的商品位（不被裁、四周留白），文案「2件 / X上衣+Y裤子」。
    """
    import suit_layout as SL
    tmp = os.path.join(os.path.dirname(out_psd), "_tmp_comb.png")
    ti, bi = Image.open(top).convert("RGBA"), Image.open(bot).convert("RGBA")
    lay = SL.layout_boxes("主图1", ti.size, bi.size)
    # 2026-12-13 厅长：SKU 图要更居中 —— 两件按主图 6:4/边距算好，再把整组摆到照片区正中
    H = 626
    tb, bb = lay["top"], lay["bot"]
    gx0, gx1 = tb[0], bb[0] + bb[2]
    gy0 = min(tb[1], bb[1]); gy1 = max(tb[1] + tb[3], bb[1] + bb[3])
    dx = (800 - (gx1 - gx0)) // 2 - gx0
    dy = (H - (gy1 - gy0)) // 2 - gy0
    canvas = Image.new("RGB", (800, H), (255, 255, 255))
    for piece, box in ((ti, tb), (bi, bb)):
        x, y, w, h = box
        im = piece.resize((w, h), Image.LANCZOS)
        canvas.paste(im, (max(0, x + dx), max(0, y + dy)), im)
    save_flat(canvas, tmp)
    size = 58 if len(label) <= 6 else max(24, int(470 / max(1, len(label))))
    ops = [
        {"kind": "place", "layer": "商品原大图_3189×3189_双击替换完整原图",
         "png": tmp, "box": [0, 12, 800, 626], "mode": "cover", "tag": "商品"},
        {"kind": "text", "layer": "数量｜1件｜可编辑", "text": "2件"},
        {"kind": "text", "layer": "颜色名称｜可编辑", "text": label, "size": size},
    ] + _sku_flame_ops(fleece)
    return ps_apply(TPL_SKU_SINGLE, ops, out_psd, out_jpg)


# ── 吊牌（2026-12-13 厅长：套装要出 2 张，1吊牌 / 2吊牌）────────────────
TAG_LAYERS = {
    # 按**层名**（findIn 只认 name，不认路径）
    "style": "款号_可编辑_3507",
    "product": "品名：休闲裤",
    "model": "L码",
    "color": "颜色：黑色",
    "std": "执行标准：FZ/T 81006-2022",
    "safety": "安全技术类别：GB 18401-2010 B类",
    "grade": "质量等级：合格品",
    "inspector": "质检员：03",
    "fabric": "面料成份_可编辑",
}
TAG_HIDE = ["品名：牛仔裤"]
TAG_MODEL_DEFAULT = "L码(170/76A)"
TAG_GRADE = "合格品"
TAG_INSPECTOR = "03"


def _clean_fabric(txt):
    """面料成份：一行一句，去掉「常规面料:」这类前缀，保留「里料：」分段（E148）。"""
    s = str(txt or "").replace("\r", "\n")
    lines = []
    for ln in s.split("\n"):
        ln = ln.strip()
        if not ln:
            continue
        ln = re.sub(r"^(常规|加绒)\s*款?\s*(面料\s*)?(成\s*[分份]\s*)?[:：]\s*", "", ln)
        ln = re.sub(r"^(面料\s*)?(成\s*[分份]\s*)?[:：]\s*", "", ln)
        if ln:
            lines.append(ln)
    return "\n".join(lines)


def build_tag(style, product, color, fabric, out_jpg, out_psd="",
              std="FZ/T 81006-2022", safety="B类", model=None):
    """出 1 张吊牌（模板 460×460，正面参数 + 背面棋格同在一张）。"""
    import re as _re  # noqa: F401  (供 _clean_fabric 用)
    ops = [
        {"kind": "vis", "layer": "品名：牛仔裤", "visible": False},
        {"kind": "text", "layer": TAG_LAYERS["style"], "text": "款号：%s" % (style or "")},
        {"kind": "text", "layer": TAG_LAYERS["product"], "text": "品名：%s" % (product or "")},
        {"kind": "text", "layer": TAG_LAYERS["model"], "text": "型号：%s" % (model or TAG_MODEL_DEFAULT)},
        {"kind": "text", "layer": TAG_LAYERS["color"], "text": "颜色：%s" % (color or "")},
        {"kind": "text", "layer": TAG_LAYERS["std"], "text": "执行标准：%s" % std},
        {"kind": "text", "layer": TAG_LAYERS["safety"], "text": "安全技术类别：GB 18401-2010 %s" % safety},
        {"kind": "text", "layer": TAG_LAYERS["grade"], "text": "质量等级：%s" % TAG_GRADE},
        {"kind": "text", "layer": TAG_LAYERS["inspector"], "text": "质检员：%s" % TAG_INSPECTOR},
    ]
    fb = _clean_fabric(fabric)
    if fb:
        # 白卡宽度有限：一行排不下会顶到边 → 按 13 格折行（% 与英文按半宽 0.55 算）。
        # 2026-12-17 厅长（选 A）：**段标签词保护** ——「里层成份：」「里料：」「底层：」这类
        # 标签不许被 13 格硬拆（1000207 实测「里层成 | 份：」）。到标签前强制换行，
        # 标签+紧随其后的空格不拆；行宽上限仍 13 格（=红框宽 ~166px）。
        import re as _re
        _lbl_pat = _re.compile(r"(?:里层成份|里层成分|里料|底层|底布|面层成份|面层成分|面料|"
                               r"外层|内层|加绒款?成份|常规款?成份)\s*[:：]")
        _cuts = {m.start() for m in _lbl_pat.finditer(fb) if m.start() > 0}
        lines, cur, wsum = [], "", 0.0
        for _i, ch in enumerate(fb):
            cw = 0.55 if ord(ch) < 128 else 1.0
            if _i in _cuts and cur.strip():        # 段标签前强制换行（不拆词）
                lines.append(cur.rstrip())
                cur, wsum = "", 0.0
            if wsum + cw > 13 and cur:
                lines.append(cur)
                cur, wsum = "", 0.0
            cur += ch
            wsum += cw
        if cur:
            lines.append(cur)
        ops.append({"kind": "text", "layer": TAG_LAYERS["fabric"],
                    "text": "面料成份：%s" % "\r".join(lines)})
    return ps_apply(TPL_TAG, ops, out_psd or os.path.join(
        os.path.dirname(out_jpg), "_tmp_tag.psd"), out_jpg)
