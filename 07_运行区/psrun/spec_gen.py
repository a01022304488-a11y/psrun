# -*- coding: utf-8 -*-
"""母版规格一次性抽取 -> JSON 缓存（psrun 副本）"""
import io
import json
import os
import re
import sys

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ps-bridge", "src")
sys.path.insert(0, SRC)
import ps_com  # noqa: E402

import masterpath as mp  # noqa: E402

MASTER_DIR = mp.ROOT          # 2026-10-26 新结构：按图类分文件夹
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "specs")

JSX = r"""
function px(u){ return UnitValue(u,'px').as('px'); }
function r2(v){ return Math.round(v*100)/100; }
function esc(s){ return String(s).replace(/\|/g,'\\|').replace(/\r\n/g,'<LF>').replace(/\r/g,'<LF>').replace(/\n/g,'<LF>'); }
function bnds(b){ return [r2(px(b[0])),r2(px(b[1])),r2(px(b[2])),r2(px(b[3]))].join(','); }

var OUT = [];
function emit(s){ OUT.push(s); }

function smartInfo(L){
  var d = app.activeDocument;
  d.activeLayer = L;
  var res = {};
  try {
    var ref = new ActionReference();
    ref.putEnumerated(charIDToTypeID('Lyr '), charIDToTypeID('Ordn'), charIDToTypeID('Trgt'));
    var desc = executeActionGet(ref);
    var sm = desc.getObjectValue(stringIDToTypeID('smartObjectMore'));
    var tr = sm.getList(stringIDToTypeID('transform'));
    var pts = [];
    for (var k=0;k<tr.count;k++){ pts.push(r2(tr.getDouble(k))); }
    res.corners = pts.join(',');
  } catch(e) { res.cornersErr = String(e); }
  try {
    app.runMenuItem(stringIDToTypeID('placedLayerEditContents'));
    var sub = app.activeDocument;
    res.soCanvas = Math.round(px(sub.width)) + 'x' + Math.round(px(sub.height));
    sub.close(SaveOptions.DONOTSAVECHANGES);
  } catch(e2) { res.soErr = String(e2); }
  return res;
}

function walk(root, prefix){
  var i, j;
  for (i=0;i<root.layers.length;i++){
    var L = root.layers[i];
    var kind = String(L.kind).replace('LayerKind.','');
    var line = 'L|' + esc(prefix + L.name) + '|' + kind + '|' + (L.visible?'1':'0') + '|' + bnds(L.bounds);
    if (kind == 'TEXT') {
      var ti = L.textItem;
      line += '|text=' + esc(ti.contents)
            + '||font=' + esc(ti.font)
            + '||size=' + r2(px(ti.size))
            + '||track=' + ti.tracking
            + '||just=' + String(ti.justification)
            + '||color=' + String(ti.color.rgb.hexValue)
            + '||fauxB=' + ti.fauxBold + '||fauxI=' + ti.fauxItalic
            + '||hs=' + ti.horizontalScale + '||vs=' + ti.verticalScale;
    } else if (kind == 'SMARTOBJECT') {
      var si = smartInfo(L);
      if (si.soCanvas) line += '|soCanvas=' + si.soCanvas;
      if (si.soErr) line += '||soErr=' + esc(si.soErr);
      if (si.corners) line += '||corners=' + si.corners;
      if (si.cornersErr) line += '||cornersErr=' + esc(si.cornersErr);
    }
    emit(line);
  }
  for (j=0;j<root.layerSets.length;j++){
    var S = root.layerSets[j];
    emit('S|' + esc(prefix + S.name) + '|SET|' + (S.visible?'1':'0') + '|' + bnds(S.bounds));
    walk(S, prefix + S.name + '/');
  }
}

var doc = app.activeDocument;
emit('D|' + Math.round(px(doc.width)) + 'x' + Math.round(px(doc.height)) + '|' + doc.resolution + '|' + esc(doc.name));
walk(doc, '');
OUT.join('\n');
"""


def split_fields(s):
    return re.split(r"(?<!\\)\|", s)


def parse(lines):
    spec = {"canvas": None, "ppi": None, "layers": [], "sets": [], "texts": [], "smart_objects": []}
    for ln in lines:
        if not ln.strip():
            continue
        f = split_fields(ln)
        f = [x.replace("\\|", "|").replace("<LF>", "\n") for x in f]
        tag = f[0]
        if tag == "D":
            w, h = f[1].split("x")
            spec["canvas"] = [int(w), int(h)]
            spec["ppi"] = float(f[2])
            spec["doc_name"] = f[3]
        elif tag in ("L", "S"):
            rec = {"path": f[1], "kind": f[2], "visible": f[3] == "1",
                   "bounds": [float(v) for v in f[4].split(",")]}
            extra = {}
            for kv in f[5:]:
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    extra[k.strip()] = v
            extra = {k: v.lstrip("|") for k, v in extra.items()}
            if extra:
                rec.update(extra)
            if tag == "L":
                spec["layers"].append(rec)
                if rec["kind"] == "TEXT":
                    spec["texts"].append(rec)
                elif rec["kind"] == "SMARTOBJECT":
                    spec["smart_objects"].append(rec)
            else:
                spec["sets"].append(rec)
    return spec


def gen_spec(ps, psd_path, name=None, verbose=False):
    os.makedirs(OUT_DIR, exist_ok=True)
    psd_path = psd_path.replace("\\", "/")
    ps.open_file(psd_path)
    ps.activate_document(psd_path.rsplit("/", 1)[-1])
    raw = ps.run_jsx(JSX)["result"]
    spec = parse(raw.split("\n"))
    spec["master"] = psd_path
    out = os.path.join(OUT_DIR, "%s.json" % name)
    with io.open(out, "w", encoding="utf-8", errors="replace") as fp:
        json.dump(spec, fp, ensure_ascii=False, indent=1)
    if verbose:
        print("[%s] canvas=%s texts=%d smartobjects=%d -> %s"
              % (name, spec["canvas"], len(spec["texts"]),
                 len(spec["smart_objects"]), out))
    return spec
