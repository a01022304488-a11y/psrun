# -*- coding: utf-8 -*-
"""plain_psd.py —— 「单张素材图」也走原图入册（E109，2026-10-30 用户规定）

用户原话：「只要涉及到有素材图的都要原图入册，不走 PIL 等比缩放，
           800白底也可以新建一个 800*800 的 psd 文件，然后走原图入册。」

做法（与主图 01T_主商品_原图 同一套路，只是**新建空文档**而不套母版）：
  · 新建 W×H 文档（白底 / 透明底）；
  · 把素材**整张原图**作为智能对象放进新文档（内容=原始像素，不预缩），
    等比 **contain**（不裁切）缩放到画布内居中，命名 `01T_原图（原始像素）`；
  · 透明图：额外置入 `--alpha` 给的 800 抠图 PNG（派生层），原图层隐藏留档；
  · 存 PSD → 导出 JPG / PNG（交付尺寸）。

用法：
  PY_PS plain_psd.py <src.jpg> <out.psd> <out.jpg> <W> <H>
  PY_PS plain_psd.py <白底.jpg> <800透明.psd> <800透明.png> 800 800 --alpha <alpha800.png>
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ps-bridge", "src"))
sys.path.insert(0, r"D:/psrun/07_运行区/psrun")
import ps_com  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

JSX_NEW_DOC = r"""
app.documents.add(%(W)d, %(H)d, 72, %(docname)s, NewDocumentMode.RGB, DocumentFill.%(fill)s);
app.activeDocument.activeLayer.name = 'bg';
String(app.activeDocument.name);
"""

JSX_PLACE = r"""
// E276（2026-12-20 1000256 主图4）：按唯一文档名锁定本次新建的画布。
// 不能用 app.activeDocument —— 跑图期间 PS 活动窗口被切走时，会把别人的模板文档
// （实测 S06_3比4：750×1000）当成 plain 画布保存成 主图4.psd。
var doc = app.documents.getByName(%(docname)s);
app.activeDocument = doc;
if (Math.round(doc.width.as('px')) != %(W)d || Math.round(doc.height.as('px')) != %(H)d) {
  throw new Error('plain 画布串了：' + doc.name + ' ' + doc.width + 'x' + doc.height);
}
function findLayer(root, nm){
  for (var i=0;i<root.layers.length;i++) if (root.layers[i].name == nm) return root.layers[i];
  return null;
}
// 1) 原图 → 智能对象（内容=原始像素）
var sdoc = app.open(new File(%(file)s));
var lay = sdoc.activeLayer;
try { lay.isBackgroundLayer = false; } catch (e) {}
executeAction(stringIDToTypeID('newPlacedLayer'), undefined, DialogModes.NO);
lay = sdoc.activeLayer;
var dup = lay.duplicate(doc);
sdoc.close(SaveOptions.DONOTSAVECHANGES);
app.activeDocument = doc;
dup.name = '01T_原图（原始像素）';
// 内嵌体改回原 JPEG，PSD 体积可控（与主图入册同一条）
var dp = new ActionDescriptor();
dp.putPath(charIDToTypeID('null'), new File(%(file)s));
executeAction(stringIDToTypeID('placedLayerReplaceContents'), dp, DialogModes.NO);

function fitContain(L, W, H, mode){
  var b = L.bounds;
  var w = b[2].as('px') - b[0].as('px'), h = b[3].as('px') - b[1].as('px');
  // E193（2026-11-22 厅长）：主图2-5 直出要「上下对齐、左右居中、超出的自然裁切」→ mode='height'
  //   contain：整图塞进画布（比例不符就留白，2895 上下各 81px 白条）
  //   cover  ：两轴取 max（横图裁上下、竖图裁左右）
  //   height ：按高铺满（k=H/h），水平居中，左右溢出被画布裁掉
  //   stretch_w（2026-12-04 厅长「主图2、3、4 要铺满画框，可以向两边拉伸一些，上下居中，
  //     超出的可以裁出画幅」）：按高铺满 → 宽度不足时**横向拉伸到满画布**（非等比，允许轻微变形）
  //     → 宽度超出时居中裁掉两侧。上下永远贴边。
  /* E250（2026-12-04）：ExtendScript(ES3) 对「嵌套三元 + 换行」解析不可靠 ——
     实测 mode='cover' 却按 H/h 缩（k=0.2381），主图2/3/5 左右各留 200px 白。
     改成 if/else，别再写嵌套三元。 */
  var k;
  if (mode === 'cover') { k = Math.max(W/w, H/h); }
  else if (mode === 'height' || mode === 'stretch_w') { k = H/h; }
  else { k = Math.min(W/w, H/h); }
  if (Math.abs(k-1) > 0.0005) L.resize(k*100, k*100, AnchorPosition.MIDDLECENTER);
  if (mode === 'stretch_w'){
    var b0 = L.bounds;
    var w0 = b0[2].as('px') - b0[0].as('px');
    if (w0 < W - 0.5) L.resize((W / w0) * 100, 100, AnchorPosition.MIDDLECENTER);
  }
  var c = L.bounds;
  var cx = (c[0].as('px')+c[2].as('px'))/2, cy = (c[1].as('px')+c[3].as('px'))/2;
  L.translate(UnitValue(W/2-cx,'px'), UnitValue(H/2-cy,'px'));
  return [k, w, h];
}
var _f = fitContain(dup, %(W)d, %(H)d, '%(fitmode)s');
dup.visible = %(src_visible)s;
var info = 'ok|' + Math.round(dup.bounds[2].as('px')-dup.bounds[0].as('px'))
         + 'x' + Math.round(dup.bounds[3].as('px')-dup.bounds[1].as('px'))
         + '|mode=%(fitmode)s|k=' + _f[0].toFixed(4)
         + '|pre=' + Math.round(_f[1]) + 'x' + Math.round(_f[2]);
%(alpha_block)s
info;
"""

JSX_ALPHA = r"""
var adoc = app.open(new File(%(afile)s));
var alay = adoc.activeLayer;
try { alay.isBackgroundLayer = false; } catch (e) {}
executeAction(stringIDToTypeID('newPlacedLayer'), undefined, DialogModes.NO);
alay = adoc.activeLayer;
var aW = adoc.width.as('px'), aH = adoc.height.as('px');
var adup = alay.duplicate(doc);
adoc.close(SaveOptions.DONOTSAVECHANGES);
app.activeDocument = doc;
adup.name = '01_抠图_%(W)d（派生）';
/* 2026-12-09 厅长：alpha 已经是 contain 好的 W×H 派生图 → **1:1 摆放，不缩放不居中**。
   原来 fitContain 按 L.bounds 缩放，而**透明层的 bounds 只含不透明像素**，
   等于按商品 bbox 铺满画布 → 商品被放大一圈（1000104 实测 461×541 → 679×798）。
   只有尺寸对不上时才退回 contain。 */
if (Math.abs(aW - %(W)d) < 0.5 && Math.abs(aH - %(H)d) < 0.5) {
  info += '|alpha=1to1';
} else {
  fitContain(adup, %(W)d, %(H)d, 'contain');
  info += '|alpha=contain';
}
adup.move(dup, ElementPlacement.PLACEBEFORE);
"""


def main():
    if len(sys.argv) < 6:
        print(__doc__)
        return 2
    src, out_psd, out_img = sys.argv[1], sys.argv[2], sys.argv[3]
    W, H = int(sys.argv[4]), int(sys.argv[5])
    alpha = None
    if "--alpha" in sys.argv:
        alpha = sys.argv[sys.argv.index("--alpha") + 1]
    fitmode = ("cover" if "--cover" in sys.argv
               else "stretch_w" if "--stretch-w" in sys.argv
               else "height" if "--fit-h" in sys.argv else "contain")
    for p in (out_psd, out_img):
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)

    ps = ps_com.PSCom()
    import time as _time
    docname = "plain_%d_%d" % (os.getpid(), int(_time.time() * 1000) % 1000000)
    rn = ps.run_jsx(JSX_NEW_DOC % {"W": W, "H": H, "docname": json.dumps(docname),
                                   "fill": "TRANSPARENT" if alpha else "WHITE"})
    if str(rn.get("result") or "") != docname:
        print("ERR newdoc: %r" % (rn,))
        return 1
    code = JSX_PLACE % {
        "docname": json.dumps(docname),
        "file": json.dumps(src.replace("\\", "/"), ensure_ascii=False),
        "W": W, "H": H,
        "fitmode": fitmode,
        "src_visible": "false" if alpha else "true",
        "alpha_block": (JSX_ALPHA % {"afile": json.dumps(alpha.replace("\\", "/"), ensure_ascii=False), "W": W, "H": H}) if alpha else "",
    }
    r = ps.run_jsx(code).get("result")
    if not r or str(r).startswith("ERR"):
        print("ERR place:", r)
        return 1
    ps.save_as(out_psd, name=docname)
    if "--no-export" in sys.argv:
        ps.close(save=False, name=docname)
        print("OK %s  （只建 PSD，不导出：交付件由调用方直接落盘）" % os.path.basename(out_psd))
        print("   源 %s %.1fMB → PSD %.1fMB" % (os.path.basename(src), os.path.getsize(src) / 1e6,
                                                os.path.getsize(out_psd) / 1e6))
        return 0
    fmt = "png" if out_img.lower().endswith(".png") else "jpg"
    ps.export(out_img, fmt=fmt, quality=100, name=docname)
    ps.close(save=False, name=docname)
    # PS 存 PNG 有时落成 8bit 调色板（PIL 读出来是 P 模式）→ 归一成 RGBA，保住 alpha。
    # 只做色彩模式转换，不改尺寸、不重采样。
    try:
        from PIL import Image
        im = Image.open(out_img)
        if fmt == "png":
            im.convert("RGBA").save(out_img)
        else:
            im.convert("RGB").save(out_img, quality=100, subsampling=0)
    except Exception as exc:  # noqa: BLE001
        print("   ! 交付件后处理失败：%s" % exc)
    print("OK %s  %s  %dx%d  %s" % (os.path.basename(out_psd), os.path.basename(out_img), W, H, r))
    print("   源 %s %.1fMB → PSD %.1fMB" % (os.path.basename(src), os.path.getsize(src) / 1e6,
                                            os.path.getsize(out_psd) / 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
