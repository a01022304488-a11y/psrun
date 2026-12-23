# -*- coding: utf-8 -*-
"""add_flame.py —— 成品图加火球（2026-12-10 厅长）

场景：上传的**已经是成品图**（带文案/版式/SKU 色卡），只要在右下角加一套火焰组件。
不同模板的火焰位置/样式不同 → 选模板定位置。

做法：
  1. 复制母版 PSD 到临时文件并打开；
  2. **隐藏全部层**，只显示 `suite.flame_kv_multi(master, N)` 给出的那套火焰组
     （组内子层保持母版原状；其它套 + 组外独立火焰件全部隐藏）；
  3. 把成品图放到**最底层**，等比 cover/contain 铺满**母版画布**；
  4. 存 PSD + 导 JPG。

用法：
  python add_flame.py <成品图> <母版编号> <火焰套数> <out_jpg> <out_psd> [cover|contain]
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import masterpath as mp  # noqa: E402
import suite  # noqa: E402

JSX = r"""
var doc = app.activeDocument;
var W = doc.width.as('px'), H = doc.height.as('px');
var SHOW = %(show)s;
var IMG = %(img)s;
var OUT_PSD = %(out_psd)s;
var OUT_JPG = %(out_jpg)s;
var FIT = %(fit)s;

function walk(layers, prefix, fn) {
  for (var i = 0; i < layers.length; i++) {
    var L = layers[i];
    var p = prefix ? (prefix + '/' + L.name) : L.name;
    fn(L, p);
    if (L.typename === 'LayerSet') { walk(L.layers, p, fn); }
  }
}

// 1) 全部隐藏
walk(doc.layers, '', function (L, p) { L.visible = false; });

// 2) 只显示 Python 算好的清单（火焰组 + 组内「层自身可见」的层）
var MAP = {};
for (var j = 0; j < SHOW.length; j++) { MAP[SHOW[j]] = true; }
walk(doc.layers, '', function (L, p) { if (MAP[p]) { L.visible = true; } });

// 3) 成品图置底 + 铺满母版画布
var src = app.open(new File(IMG));
src.selection.selectAll();
src.selection.copy();
src.close(SaveOptions.DONOTSAVECHANGES);
doc.paste();
var lyr = doc.activeLayer;
// PS 的 layers 集合 index 0 = 最上层；PLACEATBEGINNING 会把成品图放到**最顶**（实测盖住火焰），
// 要置底必须用 PLACEATEND。
lyr.move(doc, ElementPlacement.PLACEATEND);
var b = lyr.bounds;
var w = b[2].as('px') - b[0].as('px'), h = b[3].as('px') - b[1].as('px');
var k = (FIT === 'contain') ? Math.min(W / w, H / h) : Math.max(W / w, H / h);
lyr.resize(k * 100, k * 100, AnchorPosition.MIDDLECENTER);
var b2 = lyr.bounds;
var cx = (b2[0].as('px') + b2[2].as('px')) / 2.0;
var cy = (b2[1].as('px') + b2[3].as('px')) / 2.0;
lyr.translate(UnitValue(W / 2.0 - cx, 'px'), UnitValue(H / 2.0 - cy, 'px'));

// 4) 存 PSD + 导 JPG
doc.saveAs(new File(OUT_PSD), new PhotoshopSaveOptions(), true, Extension.LOWERCASE);
var o = new JPEGSaveOptions();
o.quality = 10;   // PS 的 JPEG quality 是 0–12（不是 0–100），写 95 会报「指定值大于最大允许值」
doc.saveAs(new File(OUT_JPG), o, true, Extension.LOWERCASE);
'ok|' + Math.round(W) + 'x' + Math.round(H) + '|k=' + (Math.round(k * 10000) / 10000);
"""


def main():
    if len(sys.argv) < 6:
        print(__doc__)
        return 2
    img, master, flame, out_jpg, out_psd = sys.argv[1:6]
    fit = sys.argv[6] if len(sys.argv) > 6 else "cover"
    if not os.path.isfile(img):
        print("成品图不存在：%s" % img)
        return 2
    _sku = str(master).strip().upper() in ("SKU", "SKU模板", "SKU图加绒模板")
    if _sku:
        # 2026-12-10 厅长：SKU 模板（SKU图加绒模板-四种.psd）也能加火球 ——
        # 它不在母版编号体系里，火焰组在 `04 保暖卖点｜火焰与绒毛可独立替换` 下（5 套）。
        psd = (suite.minimal.TPL.get("sku_flame4") or {}).get("file") or ""
        _grp = "04 保暖卖点｜火焰与绒毛可独立替换"
        _sel = ""
        try:
            from psd_tools import PSDImage
            _n = int(flame)
            for _l in PSDImage.open(psd):
                if str(getattr(_l, "name", "") or "") == _grp and _l.is_group():
                    _names = [str(getattr(c, "name", "") or "") for c in _l]
                    _sel = next((x for x in _names if suite.flame_num(x) == _n), "")
                    break
        except Exception:                          # noqa: BLE001
            _sel = ""
        show = [_grp + "/" + _sel] if _sel else []
        note = "SKU 模板 %s（第 %s 套）" % (_grp, flame)
    else:
        psd = mp.resolve(master)
        kv, note = suite.flame_kv_multi(master, flame)
        show = list(kv.get("show_layers") or [])
    if not psd or not os.path.isfile(psd):
        print("母版不存在：%s" % master)
        return 2
    if not show:
        print("该母版没有第 %s 套火焰（%s）" % (flame, note))
        return 3
    print("火焰：%s" % note)

    # 母版里火焰组默认是隐藏的，PS DOM 读组内子层的 visible 会返回**继承后的 false**
    # （实测 ORIG 全 false → 火焰不显示）。所以用 psd_tools 读**层自身**的可见性，
    # 算出「这次要显示的层」清单，JSX 里直接按清单置 true。
    from psd_tools import PSDImage
    _psd = PSDImage.open(psd)
    _vis = {}

    def _walk(node, path=""):
        for _l in node:
            _nm = str(getattr(_l, "name", "") or "")
            _full = (path + "/" + _nm) if path else _nm
            _vis[_full] = bool(getattr(_l, "visible", True))
            if _l.is_group():
                _walk(_l, _full)
    _walk(_psd)

    # 组本身必须显示（母版里火焰组默认隐藏，组隐藏时子层再 visible 也不出现）；
    # 组内层按「层自身可见性」取。
    show_paths = list(show)
    for _s in show:
        _parts = [x for x in _s.split("/") if x]
        for _i in range(1, len(_parts)):
            _anc = "/".join(_parts[:_i])
            if _anc in _vis and _anc not in show_paths:
                show_paths.append(_anc)            # 祖先组必须一起打开
    for _p, _v in _vis.items():
        for _s in show:
            if _p.startswith(_s + "/"):
                if _v:
                    show_paths.append(_p)
                break
    if not show_paths:
        print("火焰组 %s 里没有可见层" % show)
        return 3
    print("要显示的层 %d 个" % len(show_paths))

    tmp = tempfile.mkdtemp(prefix="addflame_")
    work = os.path.join(tmp, os.path.basename(psd))
    shutil.copy2(psd, work)

    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "ps-bridge", "src"))
    import ps_com  # noqa: E402
    ps = ps_com.PSCom()
    ps.connect()
    ps.open_file(work)
    code = JSX % {
        "show": json.dumps(show_paths, ensure_ascii=False),
        "img": json.dumps(img.replace("\\", "/"), ensure_ascii=False),
        "out_psd": json.dumps(out_psd.replace("\\", "/"), ensure_ascii=False),
        "out_jpg": json.dumps(out_jpg.replace("\\", "/"), ensure_ascii=False),
        "fit": json.dumps(fit),
    }
    try:
        res = ps.run_jsx(code)
    except Exception as exc:  # noqa: BLE001
        print("PS 执行失败：%s" % str(exc)[:300])
        return 1
    finally:
        try:
            ps.close(False)
        except Exception:  # noqa: BLE001
            pass
    print("结果：%s" % res)
    ok = os.path.isfile(out_jpg)
    print("JPG %s" % ("已出：%s" % out_jpg if ok else "未生成"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
