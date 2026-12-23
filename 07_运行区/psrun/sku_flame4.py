# -*- coding: utf-8 -*-
"""sku_flame4.py —— 「SKU图加绒模板-四种」按火焰组出图（只出 JPG，不产 PSD）

模板：D:/psrun/07_运行区/masters/SKU模板/SKU图加绒模板-四种.psd
组  ：04 保暖卖点｜火焰与绒毛可独立替换 / sku火焰加绒-1 ~ -4（名字里全角/半角可能有差异，按数字匹配）
用法：
    python sku_flame4.py --dry                       # 只列组名（不导出）
    python sku_flame4.py --out <输出目录> [--name 前缀]
每次只点亮 1 个火焰组，其余 3 个关掉 → 各导 1 张 800×800 JPG（quality 12），命名 <前缀>_火焰N.jpg
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ps-bridge", "src"))
from ps_com import PSCom  # noqa: E402

TPL = r"D:/psrun/07_运行区/masters/SKU模板/SKU图加绒模板-四种.psd"

JSX_LIB = r"""
function normName(s) { return s.replace(/[^0-9A-Za-z\u4e00-\u9fa5]/g, ""); }

// 收集 host 下所有「sku火焰加绒」组，按尾数排序（无数字视作 1）
function collectFlame(host) {
    var found = [];
    function walk(g) {
        for (var i = 0; i < g.layers.length; i++) {
            var l = g.layers[i];
            if (l.typename === "LayerSet") {
                var n = normName(l.name);
                var base = "sku火焰加绒";
                if (n.indexOf(base) === 0) {
                    var tail = n.substring(base.length);
                    var num = tail.length ? parseInt(tail, 10) : 1;
                    if (isNaN(num)) num = 1;
                    found.push({layer: l, num: num, name: l.name});
                } else {
                    walk(l);
                }
            }
        }
    }
    walk(host);
    found.sort(function (a, b) { return a.num - b.num; });
    return found;
}

function findHost(doc) {
    for (var i = 0; i < doc.layers.length; i++) {
        var l = doc.layers[i];
        if (l.typename === "LayerSet" && l.name.indexOf("保暖卖点") >= 0) return l;
    }
    return null;
}
"""

JSX_DRY = JSX_LIB + r"""
var doc = app.open(new File("%(tpl)s"));
var host = findHost(doc);
var out = [];
if (!host) { out.push("没找到「保暖卖点」组"); }
else {
    var f = collectFlame(host);
    out.push("父组: " + host.name + "｜火焰组 " + f.length + " 个");
    for (var i = 0; i < f.length; i++) {
        out.push("  #" + f[i].num + "  [" + f[i].name + "]  当前" + (f[i].layer.visible ? "显示" : "隐藏"));
    }
}
doc.close(SaveOptions.DONOTSAVECHANGES);
out.join("\n");
"""

JSX_RUN = JSX_LIB + r"""
var tpl = new File("%(tpl)s");
var outDir = new Folder("%(out)s");
if (!outDir.exists) outDir.create();
var prefix = "%(prefix)s";
var log = [];
for (var k = 0; k < %(total)d; k++) {
    var doc = app.open(tpl);
    var host = findHost(doc);
    if (!host) { doc.close(SaveOptions.DONOTSAVECHANGES); throw new Error("找不到「保暖卖点」组"); }
    var f = collectFlame(host);
    if (f.length < %(total)d) { doc.close(SaveOptions.DONOTSAVECHANGES); throw new Error("火焰组数量不足: " + f.length); }
    for (var j = 0; j < f.length; j++) { f[j].layer.visible = (j === k); }
    host.visible = true;
    var outFile = new File(outDir.fsName + "/" + prefix + "_火焰" + f[k].num + ".jpg");
    var opts = new JPEGSaveOptions();
    opts.quality = 12;
    opts.embedColorProfile = true;
    opts.formatOptions = FormatOptions.STANDARDBASELINE;
    doc.saveAs(outFile, opts, true, Extension.LOWERCASE);
    log.push("火焰" + f[k].num + "（" + f[k].name + "）→ " + outFile.name
             + "  " + doc.width.as("px") + "x" + doc.height.as("px"));
    doc.close(SaveOptions.DONOTSAVECHANGES);
}
log.join("\n");
"""


def main():
    dry = "--dry" in sys.argv
    out_dir = None
    if "--out" in sys.argv:
        out_dir = sys.argv[sys.argv.index("--out") + 1].replace("\\", "/")
    prefix = "SKU加绒"
    if "--name" in sys.argv:
        prefix = sys.argv[sys.argv.index("--name") + 1]

    ps = PSCom()
    ps.connect()
    if dry:
        print(ps.run_jsx(JSX_DRY % {"tpl": TPL})["result"])
        return 0
    if not out_dir:
        print("缺 --out 输出目录")
        return 1
    code = JSX_RUN % {"tpl": TPL, "out": out_dir, "prefix": prefix, "total": 4}
    print(ps.run_jsx(code)["result"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
