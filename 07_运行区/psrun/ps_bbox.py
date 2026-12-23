# -*- coding: utf-8 -*-
"""ps_bbox.py —— 用 Photoshop「选择主体」AI 分割量人物 / 裤腿边界（2026-10-22 起为唯一识别方案）

为什么换：
  旧的「160 缩略 + 背景差分阈值」在「灰墙 + 灰裤 + 墙上人影 + 水洗褶皱」上会被骗得很惨
  （9909 主图1 量成 223–640，真实 356–792，左右各偏 130px），换阈值参数也治不好。
  Adobe 的主体选择是语义分割，墙上人影/地面反光不会进选区。

接口（给 suite.py 用）：
  measure(src, W, H)        -> dict(left=, right=, person=(lx,rx), src_w=, src_h=) | None
                              坐标已换算到 W×H 画布（cover 铺满后）
  warm(list_of_(src, W, H)) -> 批量预热缓存（一个 PS 会话跑完，不反复启停）
  get_pants(src, W, H)      -> (left_px, right_px) | None   ← suite 主要用这个

缓存：D:/psrun/07_运行区/psrun/bbox_cache/<md5>.json（键含 mtime，素材一改自动失效）
回退：PS 不可用/测量失败返回 None，调用方自行退回旧缩略法（不许崩）
"""
import hashlib
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
import appconfig  # noqa: E402

CACHE_DIR = appconfig.path("paths.bbox_cache", os.path.join(HERE, "bbox_cache"))
TMP_DIR = os.path.join(HERE, "_tmp")
PS_QUIT_WAIT = int(appconfig.get("render.ps_quit_wait_sec", 5))
PS_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ps-bridge", "src")
# suite 主程序跑在「带 PIL、没有 pywin32」的解释器里 → PS 量测交给这个解释器做子进程
PS_PY = r"C:\Users\Aaron\.workbuddy\binaries\python\envs\default\Scripts\python.exe"

JSX = r"""
var out = [];
try {
  // 2026-11-20：修「选择主体」找不到主体时卡死（PS 27.4）。
  // 根因（实测定位）：原代码 runMenuItem(autoCutout) 在 27.4 已失效
  //   （抛「菜单项目当前不可用」），fallback 用的
  //   executeAction(autoCutout, **undefined**, DialogModes.NO) 在找不到主体时
  //   弹原生模态框「找不到要选择的主体…」，DialogModes.NO / try-catch 都拦不住
  //   → COM 永久阻塞、CPU 空转、须人工点确定。
  // 修法：改用 executeAction(autoCutout, **new ActionDescriptor()**, NO)。
  //   实测：有主体图 13s 正常出选区；无主体纯色图 5s 静默返回空选区，均不弹框。
  //   undefined → ActionDescriptor 是关键差异。
  try { app.displayDialogs = DialogModes.NO; } catch (e0) {}
  try { executeAction(stringIDToTypeID("autoCutout"), new ActionDescriptor(), DialogModes.NO); }
  catch (e1) { out.push("ERR:" + e1.message); }
  if (!out.length) {
    // 选择主体会重建文档，旧 doc 引用随后失效 → 重新取一次。
    doc = app.activeDocument;
    var b = null;
    try { b = doc.selection.bounds; } catch (eb) { b = null; }
    if (!b) { out.push("NO_SUBJECT"); }   // 空选区：调用方退回缩略法
    if (b) {
    var x0 = b[0].as('px'), y0 = b[1].as('px'), x1 = b[2].as('px'), y1 = b[3].as('px');
    out.push("PERSON " + [x0, y0, x1, y1].join(','));
    var ch = doc.channels.add();
    doc.selection.store(ch);
    for (var i = 0; i < 8; i++) {
      var ya = y0 + (y1 - y0) * (0.40 + 0.0275 * i);
      var yb = ya + (y1 - y0) * 0.030;
      try {
        doc.selection.select([[0, ya], [W, ya], [W, yb], [0, yb]], SelectionType.REPLACE);
        doc.selection.load(ch, SelectionType.INTERSECT);
        var bb = doc.selection.bounds;
        if (bb) out.push("SPANM " + [bb[0].as('px'), bb[2].as('px')].join(','));
      } catch (e3) {}
    }
    for (var j = 0; j < 6; j++) {
      var ya2 = y0 + (y1 - y0) * (0.55 + 0.065 * j);
      var yb2 = ya2 + (y1 - y0) * 0.065;
      try {
        doc.selection.select([[0, ya2], [W, ya2], [W, yb2], [0, yb2]], SelectionType.REPLACE);
        doc.selection.load(ch, SelectionType.INTERSECT);
        var bb2 = doc.selection.bounds;
        if (bb2) out.push("SPANL " + [bb2[0].as('px'), bb2[2].as('px')].join(','));
      } catch (e4) {}
    }
    doc.selection.deselect();
    ch.remove();
    }   // if (b)
  }
} catch (e) { out.push("ERR:" + e.message); }
out.join("\n");
"""


def _key(src, W=None, H=None):
    """缓存键 = 路径 + mtime（不含目标画布：同一张图量一次，可换算到任意比例）"""
    try:
        mt = int(os.path.getmtime(src))
    except Exception:  # noqa: BLE001
        mt = 0
    raw = "%s|%d" % (os.path.abspath(src).lower(), mt)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


def _cache_path(key):
    os.makedirs(CACHE_DIR, exist_ok=True)
    return os.path.join(CACHE_DIR, "%s.json" % key)


def _load_cache(key):
    p = _cache_path(key)
    if os.path.exists(p):
        try:
            return json.load(open(p, encoding="utf-8", errors="replace"))
        except Exception:  # noqa: BLE001
            return None
    return None


def _save_cache(key, data):
    try:
        json.dump(data, open(_cache_path(key), "w", encoding="utf-8", errors="replace"), ensure_ascii=False)
    except Exception:  # noqa: BLE001
        pass


def _to_canvas(box, SW, SH, W, H):
    s = max(W / float(SW), H / float(SH))
    ws, hs = SW * s, SH * s
    bx, by = (W - ws) / 2.0, (H - hs) / 2.0
    return (box[0] / SW * ws + bx, box[1] / SH * hs + by,
            box[2] / SW * ws + bx, box[3] / SH * hs + by)


def _parse(txt):
    """返回 (person, mid_spans, low_spans)

    mid = 身高 40%–62%（中段身体/裤腿，E35 的避让口径）
    low = 身高 55%–95%（下摆最宽处，仅供对比，宽腿裤会明显更宽）
    """
    person, mid, low = None, [], []
    for line in str(txt).split("\n"):
        q = line.strip().split(" ")
        if len(q) != 2:
            continue
        try:
            v = [float(x) for x in q[1].split(",")]
        except Exception:  # noqa: BLE001
            continue
        if q[0] == "PERSON" and len(v) == 4:
            person = v
        elif q[0] == "SPANM" and len(v) == 2:
            mid.append(v)
        elif q[0] == "SPANL" and len(v) == 2:
            low.append(v)
    return person, mid, low


def _person_fallback_mid(person):
    """PS 27.4 偶发只给 PERSON、不给 SPANM（selection.load INTERSECT 失效）。

    此时用整人 bbox 的左右缘作裤腿兜底（中段比下摆窄，略收 6% 更接近真实裤腿）。
    宁可略宽让文字多让一点，也不要退回纯缩略法（误差 100px+）。
    """
    if not person or len(person) != 4:
        return []
    x0, x1 = float(person[0]), float(person[2])
    if x1 <= x0:
        return []
    pad = (x1 - x0) * 0.06
    return [[x0 + pad, x1 - pad]]


def _robust(spans):
    xs0 = sorted(s[0] for s in spans)
    xs1 = sorted(s[1] for s in spans)
    med0, med1 = xs0[len(xs0) // 2], xs1[len(xs1) // 2]
    span0 = max(xs0[-1] - xs0[0], 1.0)
    span1 = max(xs1[-1] - xs1[0], 1.0)
    lx = min([x for x in xs0 if x >= med0 - 0.10 * span0] or xs0)
    rx = max([x for x in xs1 if x <= med1 + 0.10 * span1] or xs1)
    return lx, rx


def _ps():
    if PS_SRC not in sys.path:
        sys.path.insert(0, PS_SRC)
    import ps_com  # noqa: E402
    return ps_com.PSCom()


def warm(items, verbose=True):
    """items = [(src, W, H)]；一次性把没缓存的量完（一个 PS 会话）"""
    todo, seen = [], set()
    for src, W, H in items:
        if not src or not os.path.exists(src):
            continue
        k = _key(src)
        if k in seen or _load_cache(k):
            continue
        seen.add(k)
        todo.append((src, W, H, k))
    if not todo:
        return 0
    try:
        ps = _ps()                     # 当前解释器能直连 COM 就直接跑（快）
    except Exception:                  # noqa: BLE001
        return _run_worker(todo, verbose)
    for d in ps.list_documents():
        try:
            ps.activate_document(d["name"])
            ps.close(save=False)
        except Exception:  # noqa: BLE001
            pass
    os.makedirs(TMP_DIR, exist_ok=True)
    ok = 0
    for idx, (src, W, H, k) in enumerate(todo):
        try:
            # PS 27.4：连续调用 autoCutout 会从第 2 张起报「命令参数无效」。
            # 实测只有 **退出 PS 进程再重连** 才能重置该状态（重建 PSCom / 关文档都不够）。
            # 每张重启代价约 4s + 重识图，但比卡死 15 分钟或退回缩略法（误差 100px+）划算。
            if idx:
                try:
                    ps.app.DisplayDialogs = 3   # psDisplayNoDialogs：Quit 时不弹「保存更改」
                except Exception:  # noqa: BLE001
                    pass
                try:
                    ps.app.Quit()
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(PS_QUIT_WAIT)          # 等 PS 进程真正退出（实测 3s 不够会卡重连）
                ps = _ps()
            dst = os.path.join(TMP_DIR, "bb_%s%s" % (k, os.path.splitext(src)[1].lower() or ".jpg"))
            shutil.copy2(src, dst)
            ps.open_file(dst)
            ps.activate_document(os.path.basename(dst))
            res = ps.run_jsx(JSX)
            txt = res.get("result", "") if isinstance(res, dict) else str(res)
            try:
                ps.close(save=False)
            except Exception:  # noqa: BLE001
                pass
            person, mid, low = _parse(txt)
            mid_src = "AI中段"
            if person and not mid:
                mid = _person_fallback_mid(person)   # PS 27.4 只给 PERSON 时的兜底
                mid_src = "整人兜底"
            if not person or not mid:
                if verbose:
                    print("   ! 主体选择失败：%s（%s）" % (os.path.basename(src), str(txt)[:60]))
                continue
            lx, rx = _robust(mid)
            lx2, rx2 = _robust(low) if low else (lx, rx)
            _save_cache(k, {"person": person, "pants": [lx, rx],
                            "lower": [lx2, rx2], "src": os.path.abspath(src)})
            ok += 1
            if verbose:
                print("   主体选择 %-28s 裤腿 %.0f–%.0f [%s]" % (os.path.basename(src), lx, rx, mid_src))
        except Exception as e:  # noqa: BLE001
            if verbose:
                print("   ! 主体选择异常：%s（%s）" % (os.path.basename(src), e))
    return ok


def _run_worker(todo, verbose=True):
    """当前解释器没有 win32com 时，把量测甩给带 pywin32 的 PS 解释器（子进程）"""
    import subprocess
    os.makedirs(TMP_DIR, exist_ok=True)
    req = os.path.join(TMP_DIR, "_warm_req_%d.json" % os.getpid())
    json.dump([{"src": t[0]} for t in todo], open(req, "w", encoding="utf-8", errors="replace"),
              ensure_ascii=False)
    try:
        r = subprocess.run([PS_PY, os.path.abspath(__file__), "--worker", req],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    except Exception as e:  # noqa: BLE001
        if verbose:
            print("   ! 主体选择子进程启动失败：%s" % e)
        return 0
    out = (r.stdout or "")
    if verbose:
        for line in out.strip().splitlines():
            print("   " + line)
    if r.returncode != 0:
        if verbose:
            print("   ! 主体选择子进程异常：%s" % (r.stderr or "")[-300:])
        return 0
    return out.count("OK ")


def _worker(req_path):
    """子进程入口：按请求逐张量，写缓存，标准输出 OK/FAIL"""
    reqs = json.load(open(req_path, encoding="utf-8", errors="replace"))
    try:
        from PIL import Image  # noqa: F401
        ps = _ps()
    except Exception as e:  # noqa: BLE001
        print("FAIL 初始化：%s" % e)
        return 1
    for d in ps.list_documents():
        try:
            ps.activate_document(d["name"])
            ps.close(save=False)
        except Exception:  # noqa: BLE001
            pass
    os.makedirs(TMP_DIR, exist_ok=True)
    for idx, item in enumerate(reqs):
        src = item["src"]
        try:
            # 同 warm()：PS 27.4 连续 autoCutout 会污染会话，每张之间重启 PS
            if idx:
                try:
                    ps.app.DisplayDialogs = 3   # psDisplayNoDialogs：Quit 时不弹「保存更改」
                except Exception:  # noqa: BLE001
                    pass
                try:
                    ps.app.Quit()
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(PS_QUIT_WAIT)          # 等 PS 进程真正退出（实测 3s 不够会卡重连）
                ps = _ps()
            k = _key(src)
            dst = os.path.join(TMP_DIR, "bb_%s%s" % (k, os.path.splitext(src)[1].lower() or ".jpg"))
            shutil.copy2(src, dst)
            ps.open_file(dst)
            ps.activate_document(os.path.basename(dst))
            res = ps.run_jsx(JSX)
            txt = res.get("result", "") if isinstance(res, dict) else str(res)
            try:
                ps.close(save=False)
            except Exception:  # noqa: BLE001
                pass
            person, mid, low = _parse(txt)
            if person and not mid:
                mid = _person_fallback_mid(person)   # PS 27.4 只给 PERSON 时的兜底
            if not person or not mid:
                print("FAIL %s %s" % (os.path.basename(src), str(txt)[:50]))
                continue
            lx, rx = _robust(mid)
            lx2, rx2 = _robust(low) if low else (lx, rx)
            _save_cache(k, {"person": person, "pants": [lx, rx],
                            "lower": [lx2, rx2], "src": os.path.abspath(src)})
            print("OK %-28s 裤腿 %.0f–%.0f" % (os.path.basename(src), lx, rx))
        except Exception as e:  # noqa: BLE001
            print("FAIL %s %s" % (os.path.basename(src), e))
    return 0


def measure(src, W, H):
    """返回 dict(left, right, person) —— 画布坐标；无缓存且不连 PS 时返回 None"""
    if not src or not os.path.exists(src):
        return None
    k = _key(src)
    d = _load_cache(k)
    if not d:
        return None
    SW, SH = None, None
    try:
        from PIL import Image, ImageOps
        im = ImageOps.exif_transpose(Image.open(src))
        SW, SH = im.size
    except Exception:  # noqa: BLE001
        return None
    p = _to_canvas(d["person"], SW, SH, W, H)
    kc = _to_canvas([d["pants"][0], 0, d["pants"][1], 0], SW, SH, W, H)
    return {"left": kc[0], "right": kc[2], "person": (p[0], p[2]),
            "pants": (kc[0], kc[2]), "src_size": (SW, SH)}


def get_pants(src, W, H):
    m = measure(src, W, H)
    return (m["pants"][0], m["pants"][1]) if m else None


def person_ratio(src):
    """人物框宽/高（原始像素）—— 坐姿/近景判定用。

    2026-11-21（HK26819）：坐着的模特横向占满画幅，母版右侧文案区根本没有位置。
    实测缓存库：站立全身 0.37–0.65，坐姿/近景 0.94–0.98，阈值 0.8 可干净分开。
    无缓存（没跑过主体选择）返回 None —— 调用方按「未知」处理，不误伤。
    """
    if not src or not os.path.exists(src):
        return None
    d = _load_cache(_key(src))
    b = (d or {}).get("person") or []
    if len(b) < 4:
        return None
    w, h = float(b[2]) - float(b[0]), float(b[3]) - float(b[1])
    if w <= 0 or h <= 0:
        return None
    return w / h


def pants_center_ratio(src):
    """裤腿（绿线）中心的横向归一化位置 0–1 —— 小图裁切时用它代替「图片几何中心」。

    2026-11-21（浅杜/1810 视频图1 第一张小图把左腿裁掉、右侧留一大片背景）：
    素材里模特偏左时，按几何中心裁竖条会把人物裁偏。有主体缓存就按裤腿中心裁。
    无缓存返回 None（调用方退回中心裁）。
    """
    if not src or not os.path.exists(src):
        return None
    d = _load_cache(_key(src))
    p = (d or {}).get("pants") or []
    if len(p) < 2:
        return None
    try:
        from PIL import Image, ImageOps
        sw = ImageOps.exif_transpose(Image.open(src)).size[0]
    except Exception:  # noqa: BLE001
        return None
    if sw <= 0:
        return None
    c = (float(p[0]) + float(p[1])) / 2.0
    return max(0.0, min(1.0, c / float(sw)))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) > 2 and sys.argv[1] == "--worker":
        sys.exit(_worker(sys.argv[2]))
    pairs = []
    for a in sys.argv[1:]:
        parts = a.split(":")
        pairs.append((parts[0], int(parts[1]) if len(parts) > 1 else 750,
                      int(parts[2]) if len(parts) > 2 else 1000))
    n = warm(pairs)
    for src, W, H in pairs:
        m = measure(src, W, H)
        print("%s  W=%d H=%d  ->  %s" % (os.path.basename(src), W, H,
                                         ("裤腿 %.0f–%.0f / 人 %.0f–%.0f" %
                                          (m["left"], m["right"], m["person"][0], m["person"][1]))
                                         if m else "无"))
    print("本次新量 %d 张" % n)
