# -*- coding: utf-8 -*-
"""对随机 15 张「主图1 / 已选大图」跑 PS「选择主体」量人物与裤腿 bbox

输出：原图像素 bbox + 左/右缘占图宽百分比 + 画线对照图
看图规则：红线 = 整人（含袖子/手）；绿线 = 裤腿左右缘（人物高度 55%–95% 段最宽处）
"""
import json
import os
import random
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

ROOT = "D:/psrun/07_运行区/zhutu/套图"
TMP = "D:/psrun/07_运行区/psrun/_tmp"
OUTDIR = "D:/psrun/07_运行区/psrun/_tmp/bbox_check15"
os.makedirs(TMP, exist_ok=True)
os.makedirs(OUTDIR, exist_ok=True)


def candidates():
    out = []
    for dirpath, _, files in os.walk(ROOT):
        for f in files:
            if not f.lower().endswith((".jpg", ".jpeg")):
                continue
            stem = os.path.splitext(f)[0].replace(" ", "")
            if "小图" in stem:
                continue
            if stem.startswith("主图1") or stem.startswith("主图(1)") or stem.startswith("已选"):
                out.append(os.path.join(dirpath, f))
    return sorted(out)


def main():
    cand = candidates()
    print("候选 %d 张" % len(cand))
    random.seed(20261022)
    pick = random.sample(cand, min(15, len(cand)))
    print("随机抽 %d 张（seed=20261022）" % len(pick))
    ps = ps_com.PSCom()
    for d in ps.list_documents():
        try:
            ps.activate_document(d["name"])
            ps.close(save=False)
        except Exception:
            pass
    from PIL import Image, ImageDraw, ImageOps
    rows = []
    for i, p in enumerate(pick, 1):
        im = ImageOps.exif_transpose(Image.open(p))
        SW, SH = im.size
        dst = os.path.join(TMP, "m_%02d_%s" % (i, os.path.basename(p)))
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
        rel = os.path.relpath(p, ROOT).replace("\\", "/")
        if not person or not spans:
            print("%2d %-34s 失败 %s" % (i, rel, txt.replace("\n", " ")[:80]))
            continue
        xs0 = sorted(x[0] for x in spans)
        xs1 = sorted(x[1] for x in spans)
        med0, med1 = xs0[len(xs0) // 2], xs1[len(xs1) // 2]
        lx = min([x for x in xs0 if x >= med0 - 0.10 * SW] or xs0)
        rx = max([x for x in xs1 if x <= med1 + 0.10 * SW] or xs1)
        print("%2d %-34s 图%dx%d | 人 %.0f–%.0f (%.0f%%) | 裤腿 %.0f–%.0f (宽 %.0f%%)"
              % (i, rel, SW, SH, person[0], person[2], 100 * (person[2] - person[0]) / SW,
                 lx, rx, 100 * (rx - lx) / SW))
        rows.append(dict(no=i, file=rel, size=[SW, SH],
                         person=[person[0], person[1], person[2], person[3]],
                         pants=[lx, rx],
                         person_pct=[round(100 * person[0] / SW, 1), round(100 * person[2] / SW, 1)],
                         pants_pct=[round(100 * lx / SW, 1), round(100 * rx / SW, 1)]))
        # 对照图（保持原比例，宽 520）
        sw = 520
        sh = int(SH * sw / float(SW))
        small = im.convert("RGB").resize((sw, sh), Image.LANCZOS)
        d = ImageDraw.Draw(small)
        k = sw / float(SW)
        for x, c, wd in ((person[0], (230, 0, 0), 2), (person[2], (230, 0, 0), 2),
                         (lx, (0, 185, 0), 2), (rx, (0, 185, 0), 2)):
            d.line([(int(x * k), 0), (int(x * k), sh)], fill=c, width=wd)
        small.save(os.path.join(OUTDIR, "%02d_%s.jpg" % (i, os.path.basename(p).rsplit(".", 1)[0]
                                                         .replace(" ", ""))), quality=90)
    with open(os.path.join(OUTDIR, "bbox15.json"), "w", encoding="utf-8", errors="replace") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    print("done ->", OUTDIR)


if __name__ == "__main__":
    main()
