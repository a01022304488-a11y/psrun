# -*- coding: utf-8 -*-
"""ps_measure.py v2 —— PS「选择主体」+ 裤腿段 10 条细分取分位

为什么这样做：
- 主体选择是 AI 语义分割，墙上人影/地面反光不会进选区（阈值法的根本缺陷）
- 只用选区 bbox 会被「贴边的残留/投影」带偏几十 px，所以把裤腿段（人物高度 55%–95%）
  切成 10 条，每条与人物选区求交后取该条左右缘，最后取 10% / 90% 分位

输出：画布坐标 PERSON(x0,y0,x1,y1) / PANTS(x0,x1) / 每条明细 SPANS
"""
import json
import os
import shutil
import sys

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ps-bridge", "src")
sys.path.insert(0, SRC)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import ps_com  # noqa: E402

JSX = r"""
var out = [];
try {
  var doc = app.activeDocument;
  var W = doc.width.as('px');
  try { app.runMenuItem(stringIDToTypeID("autoCutout")); }
  catch (e1) {
    try { executeAction(stringIDToTypeID("autoCutout"), undefined, DialogModes.NO); }
    catch (e2) { out.push("ERR:" + e1.message + " | " + e2.message); }
  }
  if (!out.length) {
    var b = doc.selection.bounds;
    var x0 = b[0].as('px'), y0 = b[1].as('px'), x1 = b[2].as('px'), y1 = b[3].as('px');
    out.push("PERSON " + [x0, y0, x1, y1].join(','));
    var ch = doc.channels.add();
    doc.selection.store(ch);
    for (var i = 0; i < 10; i++) {
      var ya = y0 + (y1 - y0) * (0.55 + 0.04 * i);
      var yb = ya + (y1 - y0) * 0.04;
      try {
        doc.selection.select([[0, ya], [W, ya], [W, yb], [0, yb]], SelectionType.REPLACE);
        doc.selection.load(ch, SelectionType.INTERSECT);
        var bb = doc.selection.bounds;
        if (bb) out.push("SPAN " + [bb[0].as('px'), bb[2].as('px')].join(','));
      } catch (e3) {}
    }
    doc.selection.deselect();
    ch.remove();
  }
} catch (e) { out.push("ERR:" + e.message); }
out.join("\n");
"""

CASES = [
    ("9909", "主图1", "主图素材/主图1.jpg", 1200, 1200),
    ("9909", "视频图2", "视频图素材/视频图2.jpg", 750, 1000),
    ("9909", "视频图3", "视频图素材/视频图3.jpg", 750, 1000),
    ("9911", "主图1", "主图素材/主图1.jpg", 1200, 1200),
    ("9911", "视频图2", "视频图素材/视频图2.jpg", 750, 1000),
    ("9911", "视频图3", "视频图素材/视频图3.jpg", 750, 1000),
    ("9914", "主图1", "主图素材/主图1.jpg", 1200, 1200),
    ("9914", "视频图2", "视频图素材/视频图2.jpg", 750, 1000),
    ("9914", "视频图3", "视频图素材/视频图3.jpg", 750, 1000),
]
ROOT = "D:/psrun/07_运行区/zhutu/套图"
TMP = "D:/psrun/07_运行区/psrun/_tmp"
OUTDIR = "D:/psrun/07_运行区/psrun/_tmp/bbox_check"
os.makedirs(TMP, exist_ok=True)
os.makedirs(OUTDIR, exist_ok=True)


def to_canvas(box, SW, SH, W, H):
    s = max(W / float(SW), H / float(SH))
    ws, hs = SW * s, SH * s
    bx, by = (W - ws) / 2.0, (H - hs) / 2.0
    return (box[0] / SW * ws + bx, box[1] / SH * hs + by,
            box[2] / SW * ws + bx, box[3] / SH * hs + by)


def pct(vals, q):
    if not vals:
        return None
    v = sorted(vals)
    k = (len(v) - 1) * q / 100.0
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def main():
    ps = ps_com.PSCom()
    for d in ps.list_documents():
        try:
            ps.activate_document(d["name"])
            ps.close(save=False)
        except Exception:
            pass
    from PIL import Image, ImageDraw, ImageOps
    rows = []
    for style, tag, rel, W, H in CASES:
        p = os.path.join(ROOT, style, rel)
        im = ImageOps.exif_transpose(Image.open(p))
        SW, SH = im.size
        dst = os.path.join(TMP, "m_" + os.path.basename(p))
        shutil.copy2(p, dst)
        ps.open_file(dst)
        ps.activate_document(os.path.basename(dst))
        res = ps.run_jsx(JSX)
        txt = res.get("result", "") if isinstance(res, dict) else str(res)
        try:
            ps.close(save=False)
        except Exception:
            pass
        person, spans = None, []
        for line in str(txt).split("\n"):
            q = line.strip().split(" ")
            if len(q) != 2:
                continue
            v = [float(x) for x in q[1].split(",")]
            if q[0] == "PERSON":
                person = v
            elif q[0] == "SPAN" and len(v) == 2:
                spans.append(v)
        if not person or not spans:
            print("%s %-6s 失败 %s" % (style, tag, txt.replace("\n", " ; ")[:120]))
            continue
        pc = to_canvas(person, SW, SH, W, H)
        s = max(W / float(SW), H / float(SH))
        ws = SW * s
        bx = (W - ws) / 2.0
        f = lambda c: c / SW * ws + bx
        xs0 = sorted(x[0] for x in spans)
        xs1 = sorted(x[1] for x in spans)
        def robust_min(v, span):
            med = v[len(v) // 2]
            keep = [x for x in v if x >= med - 0.10 * span]
            return min(keep) if keep else v[0]
        def robust_max(v, span):
            med = v[len(v) // 2]
            keep = [x for x in v if x <= med + 0.10 * span]
            return max(keep) if keep else v[-1]
        lx = f(robust_min(xs0, SW))
        rx = f(robust_max(xs1, SW))
        print("%s %-6s 人物 %.0f–%.0f | 裤腿 %.0f–%.0f 宽%.0f（%d 条）"
              % (style, tag, pc[0], pc[2], lx, rx, rx - lx, len(spans)))
        rows.append(dict(style=style, tag=tag, person=[pc[0], pc[2]], pants=[lx, rx],
                         spans=len(spans)))
        big = im.convert("RGB").resize((int(SW * s + 0.5), int(SH * s + 0.5)), Image.LANCZOS)
        canvas = Image.new("RGB", (W, H), (255, 255, 255))
        canvas.paste(big, (int((W - big.size[0]) / 2), int((H - big.size[1]) / 2)))
        d = ImageDraw.Draw(canvas)
        wd = max(2, W // 320)
        for x in (pc[0], pc[2]):
            d.line([(x, 0), (x, H)], fill=(230, 0, 0), width=wd)
        for x in (lx, rx):
            d.line([(x, 0), (x, H)], fill=(0, 190, 0), width=wd)
        canvas.resize((int(W * 0.45), int(H * 0.45)), Image.LANCZOS).save(
            os.path.join(OUTDIR, "%s_%s.jpg" % (style, tag)), quality=92)
    with open(os.path.join(OUTDIR, "ps_bbox.json"), "w", encoding="utf-8", errors="replace") as fh:
        json.dump(rows, fh, ensure_ascii=False, indent=1)
    print("done")


if __name__ == "__main__":
    main()
