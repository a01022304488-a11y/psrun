# -*- coding: utf-8 -*-
"""细节窗口模板套版（E275）。

## 业务口径（2026-12-14 厅长）

主图5 / 视频图5 可以套「细节图模板」（如 SS10）—— 模板里有 4 个
`*_固定显示窗口` 组，每个组里一个 `*_图片_双击替换` 智能对象。
素材命名 `主图5 (1).jpg … (N)` / `视频图5 (1).jpg … (N)`。

**窗口映射按序号固定**（2026-12-14 厅长裁定，不做内容识别）：

    素材 (1) → 领口      素材 (2) → 袖口
    素材 (3) → 口袋      素材 (4) → 后领

窗口顺序按**画面位置**排：先上后下、先左后右。SS10 排出来正好是
领口(左上) → 袖口(右上) → 口袋(左下) → 后领(右下)。

## 套版方式

替换智能对象内容 → 按**窗口高度**等比缩放（cover）→ 水平居中到窗口，
左右超出部分由窗口组的蒙版裁掉。不拉伸、不留白边。

## 为什么不做内容识别

拉链（金属拉链头高光）、罗纹（横向条纹）、口袋（口袋轮廓）、裤腰（纽扣+松紧）
四类用图像特征区分误判率很高，尤其罗纹和针织纹理。按序号固定最确定。
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(RUN, "ps-bridge", "src"))

WIN_GROUP_KEY = "固定显示窗口"
IMG_LAYER_KEY = "_图片_双击替换"
# 「配色0N_固定显示窗口」是 SS 颜色拼图（SS04 这类）的窗口，不是细节窗口 —— 必须排除。
# 实测：SS04 有 4 个「配色0N_固定显示窗口」，SS10 有 4 个「领口/袖口/口袋/后领_固定显示窗口」。
COLOR_WINDOW_KEY = "配色"


def _js(code):
    from ps_com import PSCom
    ps = PSCom()
    ps.connect()
    return ps._do_js(code)


def detect_windows(psd_path):
    """列出模板里的细节窗口（按画面位置排序）。

    返回 [{"group": 组名, "layer": 图片层名, "box": [x, y, w, h]}]。
    没有窗口返回 []。
    """
    code = r'''
while (app.documents.length > 0) app.documents[0].close(SaveOptions.DONOTSAVECHANGES);
app.preferences.rulerUnits = Units.PIXELS;
var doc = app.open(new File('%(psd)s'));
var out = [];
function walk(ls) {
  for (var i = 0; i < ls.length; i++) {
    var L = ls[i];
    if (L.typename === 'LayerSet') {
      if (L.name.indexOf('%(key)s') >= 0) {
        for (var j = 0; j < L.layers.length; j++) {
          var c = L.layers[j];
          if (c.name.indexOf('%(img)s') >= 0) {
            var b = L.bounds;
            out.push(L.name + '|' + c.name + '|' +
                     b[0].as('px') + ',' + b[1].as('px') + ',' +
                     (b[2].as('px') - b[0].as('px')) + ',' + (b[3].as('px') - b[1].as('px')));
          }
        }
      }
      walk(L.layers);
    }
  }
}
walk(doc.layers);
doc.close(SaveOptions.DONOTSAVECHANGES);
out.join(String.fromCharCode(10));
''' % {"psd": os.path.abspath(psd_path).replace("\\", "/"),
       "key": WIN_GROUP_KEY, "img": IMG_LAYER_KEY, "color": COLOR_WINDOW_KEY}
    raw = _js(code) or ""
    wins = []
    for ln in str(raw).splitlines():
        parts = ln.strip().split("|")
        if len(parts) != 3:
            continue
        try:
            box = [int(float(v)) for v in parts[2].split(",")]
        except Exception:  # noqa: BLE001
            continue
        wins.append({"group": parts[0], "layer": parts[1], "box": box})
    # 先上后下、先左后右（行内 60px 视作同一排）
    wins.sort(key=lambda w: (w["box"][1] // 60, w["box"][0]))
    return wins


def build(psd_path, photos, out_psd, out_jpg=None, log=None):
    """把 photos（按序号 1..N）套进模板的细节窗口，导出 PSD + JPG。

    photos 数量少于窗口数时，多出来的窗口保持模板原样（不动）。
    """
    wins = detect_windows(psd_path)
    if not wins:
        raise RuntimeError("模板里没有「%s」组：%s" % (WIN_GROUP_KEY, psd_path))
    if not photos:
        raise RuntimeError("没有素材可套")
    pairs = list(zip(wins, photos[:len(wins)]))
    _say = log or (lambda s: None)
    _say("[detail] %s 窗口 %d 个，素材 %d 张"
         % (os.path.basename(psd_path), len(wins), len(photos)))
    for i, (w, p) in enumerate(pairs):
        _say("   (%d) %s ← %s" % (i + 1, w["layer"], os.path.basename(p)))

    jp = os.path.abspath(out_jpg).replace("\\", "/") if out_jpg else ""
    code = r'''
while (app.documents.length > 0) app.documents[0].close(SaveOptions.DONOTSAVECHANGES);
app.preferences.rulerUnits = Units.PIXELS;
var doc = app.open(new File('%(psd)s'));
var out = [];
var PAIRS = %(pairs)s;

function findLayer(d, nm) {
  var st = [];
  for (var i = 0; i < d.layers.length; i++) st.push(d.layers[i]);
  while (st.length) {
    var L = st.shift();
    if (L.name === nm) return L;
    if (L.typename === 'LayerSet') for (var j = 0; j < L.layers.length; j++) st.push(L.layers[j]);
  }
  return null;
}

for (var k = 0; k < PAIRS.length; k++) {
  var lname = PAIRS[k][0], png = PAIRS[k][1];
  var wx0 = PAIRS[k][2], wy0 = PAIRS[k][3], ww = PAIRS[k][4], wh = PAIRS[k][5];
  var L = findLayer(doc, lname);
  if (!L) { out.push('未找到 ' + lname); continue; }
  doc.activeLayer = L;
  var d = new ActionDescriptor();
  d.putPath(charIDToTypeID('null'), new File(png));
  executeAction(stringIDToTypeID('placedLayerReplaceContents'), d, DialogModes.NO);
  // 替换后 bounds 被重置 → 按窗口高 cover，水平居中（左右超出由窗口蒙版裁）
  var b = L.bounds;
  var ch = b[3].as('px') - b[1].as('px');
  if (ch <= 0) { out.push('跳过（空） ' + lname); continue; }
  var s = wh / ch;
  L.resize(s * 100, s * 100, AnchorPosition.MIDDLECENTER);
  b = L.bounds;
  var nw = b[2].as('px') - b[0].as('px');
  var nh = b[3].as('px') - b[1].as('px');
  L.translate(wx0 - (nw - ww) / 2 - b[0].as('px'), wy0 - (nh - wh) / 2 - b[1].as('px'));
  b = L.bounds;
  out.push(lname + '  窗口 ' + ww + 'x' + wh + '  图 ' +
           (b[2].as('px') - b[0].as('px')) + 'x' + (b[3].as('px') - b[1].as('px')));
}

doc.saveAs(new File('%(out)s'), new PhotoshopSaveOptions(), true, Extension.LOWERCASE);
if ('%(jpg)s' !== '') {
  var o = new JPEGSaveOptions(); o.quality = 12;
  doc.saveAs(new File('%(jpg)s'), o, true, Extension.LOWERCASE);
}
doc.close(SaveOptions.DONOTSAVECHANGES);
out.join(String.fromCharCode(10));
''' % {
        "psd": os.path.abspath(psd_path).replace("\\", "/"),
        "out": os.path.abspath(out_psd).replace("\\", "/"), "jpg": jp,
        "pairs": "[" + ",".join(
            '["%s","%s",%d,%d,%d,%d]' % (w["layer"],
                                        os.path.abspath(p).replace("\\", "/"), *w["box"])
            for w, p in pairs) + "]",
    }
    return _js(code)


def list_detail_photos(src_dir, label="主图5", exts=("jpg", "jpeg", "png")):
    """按序号取 `<label> (N).jpg` 这类素材（自然序）。"""
    if not src_dir or not os.path.isdir(src_dir):
        return []
    pat = re.compile(r"^%s\s*[（(]\s*(\d+)\s*[)）]\.(%s)$"
                     % (re.escape(label), "|".join(exts)), re.I)
    hits = []
    for f in os.listdir(src_dir):
        m = pat.match(f)
        if m:
            hits.append((int(m.group(1)), os.path.join(src_dir, f)))
    hits.sort(key=lambda x: x[0])
    return [p for _, p in hits]


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="细节窗口模板套版")
    ap.add_argument("--tpl", required=True, help="模板 PSD")
    ap.add_argument("--src", required=True, help="素材目录")
    ap.add_argument("--label", default="主图5", help="素材前缀，如 主图5 / 视频图5")
    ap.add_argument("--out", required=True)
    ap.add_argument("--jpg", default="")
    ap.add_argument("--check", action="store_true", help="只列窗口，不出图")
    a = ap.parse_args()
    if a.check:
        for w in detect_windows(a.tpl):
            print("%-28s %-28s %s" % (w["group"], w["layer"], w["box"]))
        print("素材：", [os.path.basename(x) for x in list_detail_photos(a.src, a.label)])
        sys.exit(0)
    ph = list_detail_photos(a.src, a.label)
    print(build(a.tpl, ph, a.out, a.jpg or None, log=print))
