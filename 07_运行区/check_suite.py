# -*- coding: utf-8 -*-
"""上架图整套自检（E 系列）—— 出图后必须全绿。

用法:
    python check_suite.py --dir "D:/psrun/07_运行区/输出/浅杜/1810" --size 1200 --jobs "1810_"

检查项:
  E1 主图1 标题两行左右边缘是否对齐（像素级量测）
  E2 job 配置里「已选」大图是否只出现在 主图1/视频图1/长图
  E3 主图 1–5 是否齐全
  E7 各图尺寸是否符合口径
  参考 视频图2 / 视频图3 与主图1 左半幅的相似度（>5 说明不是同一张）
"""
import argparse
import glob
import json
import os
import re
import sys
import time

from PIL import Image, ImageChops, ImageStat

sys.stdout.reconfigure(encoding="utf-8")

_HERE = os.path.dirname(os.path.abspath(__file__))
_PSRUN = os.path.join(_HERE, "psrun")
if _PSRUN not in sys.path:
    sys.path.insert(0, _PSRUN)
import appconfig  # noqa: E402

# 验收阈值统一走 07_运行区/config/psrun.json
GAP_E165 = int(appconfig.get("acceptance.e165_gap_px", 8))
GAP_E152 = int(appconfig.get("acceptance.e152_card_gap_px", 15))
GAP_E1_COL = int(appconfig.get("acceptance.e1_title_gap_px", 8))

OK, BAD = "✅", "❌"


def _plan_for(out_dir):
    """按输出目录反查计划（与 plan 里的 out 字段比对）。"""
    try:
        key = os.path.normcase(os.path.abspath(out_dir).replace("\\", "/"))
        for p in glob.glob(os.path.join(appconfig.path("paths.plans", ""), "*.json")):
            try:
                with open(p, encoding="utf-8") as fh:
                    d = json.load(fh)
            except Exception:  # noqa: BLE001
                continue
            o = os.path.normcase(os.path.abspath(str(d.get("out", ""))).replace("\\", "/"))
            if o and o == key:
                return d
    except Exception:  # noqa: BLE001
        pass
    return None


def _v3_tpl_for(out_dir):
    """从 plans/<款号>.json 反查本次用的视频图3 模板（M01/M02/M03）。
    2026-10-26 起视频图3 由飞书「视频图3模板」指定，三套模板卡片左缘不同。
    找不到对应计划就按 M03（= 原视频图3模板）判。"""
    d = _plan_for(out_dir)
    # 2026-11-23：主图3 选了模板 → 视频图3 是它的 3:4 衍生版，没有「右侧卡片」这个东西
    try:
        # 视频图3 变成「原图裁 3:4」时也没有卡片
        if d and any((st.get("kind") == "plain" and str(st.get("label")) == "视频图3.jpg")
                     for st in (d.get("steps") or [])):
            return ""
        # 主图3 选了模板 → 视频图3 是 3:4 衍生版，也没卡片
        if d and "3" in (d.get("video_follow") or {}):
            return ""
    except Exception:  # noqa: BLE001
        pass
    if d and d.get("v3tpl"):
        return str(d["v3tpl"])
    return "M03"


def _xform_edge(b, sc, idx):
    """按 zone_scale（绕自身中心缩放 + 平移）算某条边的最终坐标。idx: 0左 1上 2右 3下"""
    kx = float(sc.get("percent_x", 100)) / 100.0
    ky = float(sc.get("percent_y", 100)) / 100.0
    dx = float(sc.get("dx", 0) or 0)
    dy = float(sc.get("dy", 0) or 0)
    cx = (b[0] + b[2]) / 2.0
    cy = (b[1] + b[3]) / 2.0
    if idx in (0, 2):
        return cx + kx * (float(b[idx]) - cx) + dx
    return cy + ky * (float(b[idx]) - cy) + dy


def e168_frame_inset(out_dir):
    """E168：框与内嵌小图必须同步收窄（贴合边偏差 ≤ 容差）。

    2026-11-21 用户指出「视频图2 小图出血到框外」：E165 收窄只命中名字含「装饰」的组，
    与它同属一张卡片、但名字叫「配色/面料」的图片窗口没被收窄 → 框缩了、图没缩。
    这里独立重算计划 + 规格，不信任 pipeline 的日志：
      ① 凡 bounds 完全落在被收窄组内的顶层图层，必须同样出现在 zone_scale_layers；
      ② 母版里本来就贴合的边（左/右/上/下，差 ≤2px），收窄后必须仍然贴合（≤ 容差）。
    """
    tol = float(appconfig.get("acceptance.frame_inset_tol_px", 2))
    plan = _plan_for(out_dir)
    if not plan:
        return None, "找不到对应计划"
    specs_dir = appconfig.path("paths.specs", "")
    issues, checked = [], 0

    def short(p):
        return str(p).split("/")[-1][:18]

    for st in plan.get("steps") or []:
        job = st.get("job") or {}
        zs = job.get("zone_scale_layers") or []
        master = job.get("master")
        if not zs or not master:
            continue
        sp = os.path.join(specs_dir, "%s.json" % master)
        if not os.path.exists(sp):
            continue
        try:
            with open(sp, encoding="utf-8") as fh:
                spec = json.load(fh)
        except Exception:  # noqa: BLE001
            continue
        smap = {}
        for x in spec.get("sets") or []:
            b = x.get("bounds") or []
            if len(b) >= 4 and float(b[2]) > float(b[0]) and float(b[3]) > float(b[1]):
                smap[x.get("path") or ""] = [float(v) for v in b[:4]]
        canvas = spec.get("canvas") or [0, 0]
        c_area = max(1.0, float(canvas[0]) * float(canvas[1]))
        kmap = {x.get("path"): x for x in zs}
        for g in zs:
            gp = g.get("path") or ""
            gb = smap.get(gp)
            if not gb:
                continue
            # 整幅组（背景/底板）会"包含一切"，跳过，避免误报
            if (gb[2] - gb[0]) * (gb[3] - gb[1]) > 0.9 * c_area:
                continue
            for cp, cb in smap.items():
                if cp == gp or "/" in cp:
                    continue
                if any(k in cp for k in ("文案", "说明", "规范", "参考")):
                    continue
                if not (cb[0] >= gb[0] - 2 and cb[1] >= gb[1] - 2
                        and cb[2] <= gb[2] + 2 and cb[3] <= gb[3] + 2):
                    continue
                c = kmap.get(cp)
                if not c:
                    issues.append("%s 收窄了，内含的 %s 没跟着收窄" % (short(gp), short(cp)))
                    continue
                if abs(float(c.get("percent_x", 100)) - float(g.get("percent_x", 100))) > 0.3:
                    issues.append("%s 与 %s 收窄比例不一致" % (short(gp), short(cp)))
                    continue
                for side, idx in (("左", 0), ("右", 2), ("上", 1), ("下", 3)):
                    if abs(gb[idx] - cb[idx]) > 2:      # 母版本就不贴这条边
                        continue
                    checked += 1
                    dlt = abs(_xform_edge(gb, g, idx) - _xform_edge(cb, c, idx))
                    if dlt > tol:
                        issues.append("%s/%s 的%s边错开 %.0fpx" % (short(gp), short(cp), side, dlt))
    if issues:
        uniq = list(dict.fromkeys(issues))
        return False, "；".join(uniq[:4]) + ("…" if len(uniq) > 4 else "")
    if not checked:
        return None, "没有「框 + 内嵌图」同时收窄的步骤"
    return True, "%d 条贴合边最大偏差 ≤%.0fpx（框与小图同步收窄）" % (checked, tol)



def e170_video_follow(out_dir):
    """E170：视频图N 的母版必须是「主图N 母版 + _3比4」（用户 2026-11-23 新口径）。

    只看计划里的 pipeline 步骤：视频图N 的 master 应等于 <主图N master>_3比4。
    视频图4/5 是拼图（minimal），不在判据内。
    2026-11-25（E207）：视频图2 在「主图2 未选模板」时走自己的模板、不在 `video_follow` 里 → 自动跳过。
    """
    plan = _plan_for(out_dir)
    if not plan:
        return None, "找不到本次 plans/<款号>.json"
    follow = plan.get("video_follow") or {}
    if not follow:
        return None, "本次没有「视频图跟随」的位"
    steps = {(s.get("label") or ""): s for s in plan.get("steps") or []}
    bad, notes, checked = [], [], 0
    for i in sorted(follow, key=lambda x: int(x)):
        i = int(i)
        master = str(follow.get(str(i)) or "").strip()
        if not master:
            continue
        want = "%s_3比4" % master
        got = ""
        for lab, st in steps.items():
            if lab.startswith("视频图%d" % i) and st.get("kind") == "pipeline":
                got = str((st.get("job") or {}).get("master") or "")
                break
        if not got:
            bad.append("视频图%d 没有套版步骤" % i)
            continue
        checked += 1
        base = got.replace("_3比4", "").replace("_2比3", "")
        if base != master:
            bad.append("视频图%d 用 %s，应对应主图%d 的 %s" % (i, got, i, want))
        else:
            notes.append("视频图%d←%s" % (i, got))
    if not checked and not bad:
        return None, "没有可校验的跟随位"
    return (not bad), ("；".join(notes) + (" ｜ ❌ " + "；".join(bad) if bad else ""))



def _pants_right_in_band(src, W, H, shift, y0, y1, x_stop=None):
    """按**文案层自己的高度带**量**裤子**右缘，与出图时用同一个 `pants_edges`。

    2026-11-25 厅长：只量裤子、每次重新测量。旧版在这里另写了一套「深色像素」量法，
    深色文字/地板/背包带都会被算进去，于是同一张图出现「计划说 -17px、验收说 4px」。
    现在统一调用 `suite._pants_measure()`（背景色差 + 明暗/彩度双判据，排除上衣与背包）。
    量不准返回 None —— 调用方按「未测量」处理，不拿别的部位的数凑结论。
    """
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "psrun"))
        import suite  # noqa: E402
        m = suite._pants_measure(src, W, H, shift=shift,
                                 band=(max(0.0, y0 / float(H)), min(1.0, y1 / float(H))))
        if m and m.get("confident"):
            return float(m["right"])
    except Exception:  # noqa: BLE001
        pass
    return None


def e164_real_format(out_dir):
    """E164：交付件的**真实格式**必须等于扩展名（2026-11-06 需求93 手工导出事故）。

    只看文件头，不看扩展名：
      · .jpg/.jpeg → FF D8
      · .png       → 89 50 4E 47
      · .psd       → 38 42 50 53
    背景：有人把 PNG 直接改名成 .jpg 交付，平台侧判「图片损坏」。
    """
    magic = {".jpg": b"\xff\xd8", ".jpeg": b"\xff\xd8",
             ".png": b"\x89PNG", ".psd": b"8BPS"}
    bad, n = [], 0
    for fn in sorted(os.listdir(out_dir)):
        ext = os.path.splitext(fn)[1].lower()
        if ext not in magic:
            continue
        fp = os.path.join(out_dir, fn)
        if not os.path.isfile(fp):
            continue
        n += 1
        try:
            with open(fp, "rb") as fh:
                head = fh.read(4)
        except Exception:  # noqa: BLE001
            bad.append("%s 读不到" % fn)
            continue
        if not head.startswith(magic[ext]):
            bad.append("%s 实际头=%s" % (fn, head[:4].hex()))
    if not n:
        return None, "目录里没有图片"
    if bad:
        return False, "格式与扩展名不符：%s" % "；".join(bad[:5])
    return True, "%d 个文件真实格式与扩展名一致" % n


def e178_white_bg(out_dir):
    """E178：`800白底` 出图前先验四角 —— 素材里的「白底图」可能是实景图。

    判据：四角各取 12×12，RGB 亮度中位 ≥ 245。低于此值说明：
      · 源素材根本不是白底（灰墙/场景图），或
      · 被裁到主体、白边没了。
    两者都会让平台白底校验不过。
    """
    fp = os.path.join(out_dir, "800白底.jpg")
    if not os.path.exists(fp):
        return None, "没有 800白底.jpg"
    try:
        im = Image.open(fp).convert("RGB")
    except Exception as exc:  # noqa: BLE001
        return False, "读不到：%s" % str(exc)[:60]
    W, H = im.size
    vals = []
    for (x, y) in ((0, 0), (W - 12, 0), (0, H - 12), (W - 12, H - 12)):
        box = im.crop((max(0, x), max(0, y), min(W, x + 12), min(H, y + 12)))
        px = list(box.getdata())
        vals.append(sum(sum(q) / 3.0 for q in px) / max(1, len(px)))
    low = [round(v) for v in vals if v < 245]
    if low:
        return False, "四角亮度 %s，有角不足 245（素材不是白底/被裁到主体）" % \
            "/".join(str(round(v)) for v in vals)
    return True, "四角亮度 %s" % "/".join(str(round(v)) for v in vals)


def _flame_state(suite, job):
    """某个 job 的火焰开关状态：{火焰件末段名: 'on'/'off'/'keep'}。

    同族母版（`Mxx_1比1` / `Mxx_3比4`）层名一致，所以主图N 与视频图N 的状态可以直接对照（E207）。
    """
    master = str((job or {}).get("master") or "")
    if not master:
        return {}
    names = []
    try:
        for x in list(suite.flame_layers(master)) + list(suite.flame_v2_extra_layers(master)):
            n = str(x).split("/")[-1]
            if n and n not in names:
                names.append(n)
    except Exception:  # noqa: BLE001
        return {}
    hide = {str(x).split("/")[-1] for x in ((job or {}).get("hide_layers") or [])}
    show = {str(x).split("/")[-1] for x in ((job or {}).get("show_layers") or [])}
    out = {}
    for n in names:
        out[n] = "on" if n in show else ("off" if n in hide else "keep")
    return out


def e92_video2_flame(out_dir):
    """E92 + E207：视频图2 的火焰按**路线**判（2026-11-25 厅长改口径）。

    · 主图2 未选模板 → 视频图2 走自己的模板：火焰 4 套 + 独立件**全部关闭**（原 E92 判据不变）；
    · 主图2 选了模板 → 视频图2 = 主图2 的 3:4：火焰**与主图2 完全一致**（同字段、同族层名）。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    key = os.path.normcase(os.path.abspath(out_dir).replace("\\", "/"))
    plan = None
    for p in glob.glob(os.path.join(here, "psrun", "plans", "*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if os.path.normcase(os.path.abspath(str(d.get("out", ""))).replace("\\", "/")) == key:
            plan = d
            break
    if plan is None:
        return None, "找不到本次 plans/<款号>.json"
    steps = [st for st in (plan.get("steps") or [])
             if str(st.get("label") or "").startswith("视频图2")]
    if not steps:
        return None, "本单没有视频图2"
    try:
        sys.path.insert(0, os.path.join(here, "psrun"))
        import suite  # noqa: E402
    except Exception as exc:  # noqa: BLE001
        return None, "引擎不可导入：%s" % str(exc)[:50]

    follow = plan.get("video_follow") or {}
    if str(2) in follow:
        # 跟随路线：逐件与主图2 对照（开/关/母版原状 三态都要相同）
        m2 = [st for st in (plan.get("steps") or [])
              if str(st.get("label") or "").startswith("主图2")]
        if not m2:
            return False, "video_follow 有 2，但计划里没有主图2 步"
        a = _flame_state(suite, (m2[0].get("job") or {}))
        b = _flame_state(suite, (steps[0].get("job") or {}))
        if not a and not b:
            return True, "跟随主图2：两边母版都无火焰层"
        diff = [k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
        if diff:
            return False, "与主图2 不一致：%s" % "；".join(
                "%s（主图2=%s / 视频图2=%s）" % (k, a.get(k), b.get(k)) for k in diff[:4])
        return True, "跟随主图2 → 火焰与主图2 一致（%d 件：%s）" % (
            len(a), "、".join("%s=%s" % (k, v) for k, v in sorted(a.items())[:3]) or "无")

    # 自己模板路线：全部关闭
    bad = []
    for st in steps:
        j = st.get("job") or {}
        master = str(j.get("master") or "")
        want = set(suite.flame_layers(master)) if master else set()
        hide = set(j.get("hide_layers") or [])
        show = [x for x in (j.get("show_layers") or []) if "火焰" in str(x)]
        missing = sorted(want - hide)
        if missing:
            bad.append("%s 未隐藏：%s" % (master, "、".join(missing[:3])))
        if show:
            bad.append("%s 仍打开：%s" % (master, "、".join(show[:3])))
    if bad:
        return False, "；".join(bad)
    return True, "主图2 未选模板 → 视频图2 用自己的模板，火焰全部关闭（hide %d 件）" % len(
        set(steps[0].get("job", {}).get("hide_layers") or []))


def e207_video2_route(out_dir):
    """E207：视频图2 的路线必须与主图2 一致（2026-11-25 厅长）。

    · 主图2 **为空** → 视频图2 套**自己的模板** `视频图2模板`（默认 M11）的 3:4，不能用原图裁切糊过去；
    · 主图2 **不为空** → 视频图2 = 主图2 模板的 `_3比4` 版，素材用同一张。
    交付尺寸恒为 750×1000。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    key = os.path.normcase(os.path.abspath(out_dir).replace("\\", "/"))
    plan = None
    for p in glob.glob(os.path.join(here, "psrun", "plans", "*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if os.path.normcase(os.path.abspath(str(d.get("out", ""))).replace("\\", "/")) == key:
            plan = d
            break
    if plan is None:
        return None, "找不到本次 plans/<款号>.json"
    steps = [st for st in (plan.get("steps") or [])
             if str(st.get("label") or "").startswith("视频图2")]
    if not steps:
        return None, "本单没有视频图2"
    job = steps[0].get("job") or {}
    master = str(steps[0].get("master") or job.get("master") or "")
    tpl = str(steps[0].get("tpl") or "")
    follow = plan.get("video_follow") or {}
    _st = plan.get("slot_tpl") or plan.get("_slot_tpl") or {}
    slot_tpl = str(_st.get(2) or _st.get("2") or "").strip() or str(follow.get("2") or "").strip()
    v2tpl = str(plan.get("v2tpl") or "M11").strip()
    msg, ok = [], True
    if str(2) in follow:
        want = "%s_3比4" % slot_tpl
        if slot_tpl and want not in master:
            ok = False
        msg.append("主图2 有模板 %s → 跟随，master=%s" % (slot_tpl or "?", master or "?"))
        if "的 3:4" not in str(steps[0].get("label") or ""):
            ok = False
            msg.append("步标签不是「…的 3:4」")
    else:
        # 2026-12-20（1000256）：裤子视频图2 默认模板走 minimal `v2_pants_default`
        # （母版 = 视频图2默认模板.psd），minimal 步没有 job.master → 旧判据误报 E207。
        if tpl == "v2_pants_default":
            msg.append("主图2 未选模板 → 自己的默认模板 视频图2默认模板")
        else:
            if "%s_3比4" % v2tpl not in master:
                ok = False
            msg.append("主图2 未选模板 → 自己的模板 %s_3比4，master=%s" % (v2tpl, master or "?"))
        if "的 3:4" in str(steps[0].get("label") or ""):
            ok = False
            msg.append("步标签错走「跟随主图2」")
    jp = os.path.join(out_dir, "视频图2.jpg")
    try:
        from PIL import Image
        w, h = Image.open(jp).size
        msg.append("交付 %dx%d" % (w, h))
        if (w, h) != (750, 1000):
            ok = False
    except Exception as exc:  # noqa: BLE001
        ok = False
        msg.append("读不到 视频图2.jpg：%s" % str(exc)[:50])
    return ok, "；".join(msg)


def e188_sku_flame(out_dir, max_psd=12):
    """E188：SKU 第 5 套火焰 `sku火焰加绒-5` 默认可见 → 常规全关、加绒只留一套。

    直接读交付的 SKU PSD（`<色名>.psd` / `<色名>加绒.psd`）：
      · 常规（文件名不含「加绒」）→ `sku火焰加绒-*` 组**全部不可见**；
      · 加绒 → **恰好 1 组**可见（飞书 sku火焰组件 指定的那套）。
    背景：母版里 `-5` 是默认可见的，旧引擎只压 1..4，成品会多一团火焰 + 「加绒加厚」。
    """
    try:
        from psd_tools import PSDImage
    except Exception:  # noqa: BLE001
        return None, "psd_tools 不可用"
    skip = ("主图", "视频图", "长图", "吊牌", "800", "790", "_")
    psds = [f for f in sorted(os.listdir(out_dir))
            if f.lower().endswith(".psd") and not any(k in f for k in skip)]
    if not psds:
        return None, "没有 SKU PSD"
    bad, ok = [], 0
    for fn in psds[:max_psd]:
        try:
            d = PSDImage.open(os.path.join(out_dir, fn))
        except Exception as exc:  # noqa: BLE001
            bad.append("%s 打不开（%s）" % (fn, str(exc)[:30]))
            continue
        vis = []

        def walk(g):
            for l in g:
                nm = l.name or ""
                if nm.startswith("sku火焰加绒-"):
                    if l.visible:
                        vis.append(nm)
                elif l.is_group():
                    walk(l)
        walk(d)
        fleece = "加绒" in fn
        if fleece and len(vis) != 1:
            bad.append("%s 加绒应只有 1 套火焰，实际 %d：%s" % (fn, len(vis), "、".join(vis) or "无"))
        elif (not fleece) and vis:
            bad.append("%s 常规应全关，实际亮：%s" % (fn, "、".join(vis)))
        else:
            ok += 1
    if bad:
        return False, "；".join(bad[:4])
    return True, "%d 个 SKU 火焰显隐正确（常规全关 / 加绒单套）" % ok


def e272_psd_delivery(out_dir):
    """E272：成品目录里**每张交付图都必须有对应 PSD**（2026-12-08 厅长：所有 PSD 都要保存）。

    判据：`<图名>.jpg/.jpeg/.png` 存在时，必须存在 `<图名>.psd`，或以 `<图名>_` 开头的
    PSD（模板族命名，如 `主图1_S04_1比1.psd` / `视频图2_M12_3比4.psd`）。
    非递归（不含 `790/` 详情页）；下划线开头的临时文件不参与。

    背景：2026-12-07 排查过「psd 没保存」，而 check_suite 只有 E188/E208 会读 PSD，
    且 E188 在没有 PSD 时是**跳过**，所以漏存不会被拦 → 本判据做硬门禁。
    """
    try:
        names = sorted(os.listdir(out_dir))
    except OSError as exc:
        return None, "成品目录不可读：%s" % str(exc)[:40]
    imgs = [f for f in names
            if os.path.splitext(f)[1].lower() in (".jpg", ".jpeg", ".png")
            and not f.startswith("_")]
    if not imgs:
        return None, "没有交付图"
    stems = set()
    for f in names:
        if f.lower().endswith(".psd"):
            stems.add(os.path.splitext(f)[0].lower())
    miss = []
    for f in imgs:
        stem = os.path.splitext(f)[0].lower()
        if stem in stems:
            continue
        if any(s.startswith(stem + "_") for s in stems):
            continue
        miss.append(f)
    if miss:
        return False, "缺 PSD %d 张：%s" % (len(miss), "、".join(miss[:6]))
    return True, "%d 张交付图都有对应 PSD" % len(imgs)


def e208_hero_original_shift(out_dir, tol=3, max_psd=10):
    """E208：原图入册层 `01T` 的位移必须等于计划里的**成品**位移（2026-11-25 F645 事故）。

    事故：`pipeline.hero_original()` 跑在**母版文档**（800×800）里，文档最后才
    `resizeImage` 到交付尺寸（1200）。旧代码把成品尺度的 `shift_x`（248）直接传进去，
    位移被放大 K=1.5 倍 → 372，裤子左缘从 164 掉到 40，**主图1–5 的 A/B 全部失真**，
    而且人物被放大、左袖被裁；视频图/长图/ M73 的母版画布=交付尺寸（K=1）所以正常。
    —— 这正是厅长「主图1-5 AB 不相等、视频图和长图差不多相等」的根因。

    判据：PSD 里 `01T_主商品_原图（原始像素）` 的 `bbox.left == -shift`（±tol，成品尺度）。
    `01T_主商品_合成（原图层已栅格化）` 是 dx=0 的另一条路（位移已在合成图里），跳过。
    """
    try:
        from psd_tools import PSDImage
    except Exception:  # noqa: BLE001
        return None, "psd_tools 不可用"
    here = os.path.dirname(os.path.abspath(__file__))
    key = os.path.normcase(os.path.abspath(out_dir).replace("\\", "/"))
    plan = None
    for p in glob.glob(os.path.join(here, "psrun", "plans", "*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if os.path.normcase(os.path.abspath(str(d.get("out", ""))).replace("\\", "/")) == key:
            plan = d
            break
    if plan is None:
        return None, "找不到本次 plans/<款号>.json"
    bad, ok, checked = [], 0, 0
    for st in plan.get("steps") or []:
        if st.get("kind") != "pipeline":
            continue
        job = st.get("job") or {}
        psd_p = str(job.get("out_psd") or "")
        comp = job.get("composite") or {}
        if not psd_p or "shift_x" not in comp:
            continue
        psd_p = psd_p.replace("/", os.sep)
        if not os.path.exists(psd_p):
            continue
        shift = float(comp.get("shift_x") or 0)
        tag = str(st.get("label") or os.path.basename(psd_p)).split("（")[0]
        try:
            psd = PSDImage.open(psd_p)
        except Exception as exc:  # noqa: BLE001
            bad.append("%s PSD 打不开（%s）" % (tag, str(exc)[:30]))
            continue
        left = None
        bw = bh = None
        try:
            for layer in psd.descendants():
                if (layer.name or "").startswith("01T_主商品_原图"):
                    left = float(layer.bbox[0])
                    bw = float(layer.bbox[2] - layer.bbox[0])
                    bh = float(layer.bbox[3] - layer.bbox[1])
                    break
        finally:
            psd = None
        if left is None:
            continue                      # 栅格化兜底 / 无原图入册层
        checked += 1
        if checked > max_psd:
            break
        # 期望左缘 = bx − shift：素材 cover 到画布后原图可能比画布宽（如正方形素材进 750×1000，
        # bx = (1000−750)/2 = 125），此时 bbox.left 本来就是 −125−shift，不能直接比 −shift。
        _bx = 0.0
        _src0 = str(comp.get("src") or "")
        try:
            from PIL import Image as _Im0
            _sw0, _sh0 = _Im0.open(_src0).size
            _cw0, _ch0 = [float(v) for v in (job.get("canvas") or [0, 0])]
            _k0 = max(_cw0 / _sw0, _ch0 / _sh0)
            # cover 后原图比画布宽时，原图**左缘在画布外**（负值）= −(多出的宽度 / 2)
            _bx = -float((int(round(_sw0 * _k0)) - int(_cw0)) // 2)
        except Exception:  # noqa: BLE001
            _bx = 0.0
        _want = _bx - shift
        if abs(left - _want) > tol:
            bad.append("%s：01T 左缘 %.0f，期望 %.0f（bx %.0f − 计划 %.0f，差 %.0f）"
                       % (tag, left, _want, _bx, shift, left - _want))
            continue
        # E201.7：01T 外框尺寸 = 素材 cover 到画布的期望值；偏小说明内容被 re-fit/缩过
        # （人物会「变大」是反向症状：外框不变、内部内容被填满）。
        src = str(comp.get("src") or "")
        if src and os.path.exists(src) and bw and bh:
            try:
                from PIL import Image as _Im
                _sw, _sh = _Im.open(src).size
                _cw, _ch = [float(v) for v in (job.get("canvas") or [0, 0])]
                _k = max(_cw / _sw, _ch / _sh)
                _ew, _eh = _sw * _k, _sh * _k
                if abs(bw - _ew) > 3 or abs(bh - _eh) > 3:
                    bad.append("%s：01T 外框 %.0f×%.0f，按素材 cover 应 %.0f×%.0f"
                               "（内容被 re-fit/缩放，E201.7）" % (tag, bw, bh, _ew, _eh))
                    continue
            except Exception:  # noqa: BLE001
                pass
        ok += 1
    if not checked:
        return None, "本单没有「01T 原图入册」层（全是栅格化兜底？）"
    if bad:
        return False, "；".join(bad[:4])
    return True, "%d 张原图入册位移/外框与计划一致（±%dpx）" % (ok, tol)


def e209_ab_closure(out_dir):
    """E209：A/B 必须「算出来 + 记录 + 交付前可复核」（E169.5 / E201 落地）。

    `build_plan` 对每张套版图都写一条 `ab_check`（含没做的原因），这里逐张查：

      · `action=already` → 当前 |A−B| ≤ 4；
      · `action=moved`   → 居中后 A=B=half，`half ≥ 40`，且 `shift_out` 与计划的 shift 一致（无漂移）；
      · `action=skip`    → `reason` 必须写明（居中会破 ③/④、衍生图不能右移、视频图3 卡片模板）；
      · `action=error`   → 判红（裤子量不出还敢交付）。

    这条补的就是 E201 的核心教训：「位移算完没有复测」+「A=B 没做也不留原因」。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    key = os.path.normcase(os.path.abspath(out_dir).replace("\\", "/"))
    plan = None
    for p in glob.glob(os.path.join(here, "psrun", "plans", "*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if os.path.normcase(os.path.abspath(str(d.get("out", ""))).replace("\\", "/")) == key:
            plan = d
            break
    if plan is None:
        return None, "找不到本次 plans/<款号>.json"
    ab = plan.get("ab_check") or {}
    if not ab:
        return None, "计划里没有 ab_check（旧计划或没走 A=B 分支）"
    # label → 计划里的最终 shift
    shifts = {}
    for st in plan.get("steps") or []:
        if st.get("kind") != "pipeline":
            continue
        j = st.get("job") or {}
        shifts[str(st.get("label") or "")] = float((j.get("composite") or {}).get("shift_x") or 0)
    bad, n = [], {"already": 0, "moved": 0, "skip": 0, "error": 0}
    for label, m in ab.items():
        act = str((m or {}).get("action") or "")
        n[act] = n.get(act, 0) + 1
        if act == "error":
            bad.append("%s 量不出（%s）" % (label[:10], str((m or {}).get("reason") or "")[:30]))
            continue
        if act == "skip":
            if not str((m or {}).get("reason") or "").strip():
                bad.append("%s 跳过 A=B 但没写原因" % label[:10])
            continue
        if act == "already":
            if abs(float((m or {}).get("delta") or 0)) > 4:
                bad.append("%s 标「已居中」但 Δ=%.0f" % (label[:10], float(m.get("delta") or 0)))
            continue
        if act == "moved":
            half = float((m or {}).get("half") or 0)
            if half < 40:
                bad.append("%s 居中后只剩 %.0fpx（<40）" % (label[:10], half))
            got = shifts.get(label)
            if got is not None and abs(got - float(m.get("shift_out") or 0)) > 1:
                bad.append("%s shift_out=%.0f 但计划 shift=%.0f（漂移，居中被人覆盖）"
                           % (label[:10], float(m.get("shift_out") or 0), got))
            continue
        bad.append("%s action=%s 不可识别" % (label[:10], act or "空"))
    if bad:
        return False, "；".join(bad[:4])
    return True, "%d 张 A/B 已收口（moved %d / already %d / skip %d）" % (
        len(ab), n.get("moved", 0), n.get("already", 0), n.get("skip", 0))


def e199_no_dialog(out_dir):
    """E199：批量出图禁止弹模态框（2026-11-22 厅长「跑批量会受限」）。

    PS 操作全部经 `ps-bridge/src/ps_com.py`，它在每段 JSX 前注入
    `app.displayDialogs = DialogModes.NO`。这条注入一旦被删，批量会卡在对话框上
    （表现是「步骤跑一半不动了」）。所以做静态断言：注入必须在、引擎必须走这个桥。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    pc = os.path.join(here, "ps-bridge", "src", "ps_com.py")
    if not os.path.exists(pc):
        return None, "找不到 ps-bridge/src/ps_com.py"
    txt = open(pc, encoding="utf-8").read()
    if "displayDialogs" not in txt or "DialogModes.NO" not in txt:
        return False, "ps_com.py 缺少 displayDialogs=DialogModes.NO 注入（批量会弹框卡住）"
    bad = []
    for fn in ("pipeline.py", "minimal.py", "plain_psd.py"):
        p = os.path.join(here, "psrun", fn)
        if not os.path.exists(p):
            continue
        if "ps_com" not in open(p, encoding="utf-8").read():
            bad.append(fn)
    if bad:
        return False, "%s 没有走 ps_com 桥（弹模态框风险）" % "、".join(bad)
    return True, "ps_com 已统一关模态框，pipeline/minimal/plain 全部走桥"


def e193_plain_fit(out_dir):
    """E193：主图2-5 直出（plain）= 按高铺满 + 水平居中 + 左右自然裁切（2026-11-22 厅长）。

    两查：
      1. 静态：`suite.py` 有 `PSRUN_PLAIN_FIT`、`plain_psd.py` 支持 `--fit-h`；
      2. 成品：计划里 `kind=plain` 的主图N，成品**纯白行=0、纯白列=0**（2895 曾是上下各 81px）。
    没有 plain 主图时第 2 条跳过（只报静态）。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    st = os.path.join(here, "psrun", "suite.py")
    pp = os.path.join(here, "psrun", "plain_psd.py")
    if not (os.path.exists(st) and os.path.exists(pp)):
        return None, "找不到 suite.py / plain_psd.py"
    a = open(st, encoding="utf-8").read()
    b = open(pp, encoding="utf-8").read()
    miss = []
    if "PSRUN_PLAIN_FIT" not in a:
        miss.append("suite 没有 PSRUN_PLAIN_FIT 开关")
    if "--fit-h" not in b or "fitmode" not in b:
        miss.append("plain_psd 没有 --fit-h")
    if miss:
        return False, "；".join(miss)
    # 成品侧：只查 plan 里 kind=plain 的主图N
    key = os.path.normcase(os.path.abspath(out_dir).replace("\\", "/"))
    plan = None
    for p in glob.glob(os.path.join(here, "psrun", "plans", "*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if os.path.normcase(os.path.abspath(str(d.get("out", ""))).replace("\\", "/")) == key:
            plan = d
            break
    if plan is None:
        return True, "静态通过（找不到计划，跳过成品白边检查）"
    checked, bad = 0, []
    try:
        import numpy as np
        from PIL import Image
    except Exception:  # noqa: BLE001
        return True, "静态通过（PIL/numpy 不可用）"
    for stp in plan.get("steps") or []:
        if stp.get("kind") != "plain":
            continue
        lb = str(stp.get("label") or "")
        if not re.match(r"主图[2-5]", lb):
            continue
        jp = os.path.join(out_dir, lb + ".jpg")
        if not os.path.exists(jp):
            continue
        try:
            arr = np.asarray(Image.open(jp).convert("RGB"))
            white = arr.min(axis=2) >= 250
            if white.all(axis=1).any() or white.all(axis=0).any():
                bad.append("%s 有纯白行/列（上下留白，未按高铺满）" % lb)
            else:
                checked += 1
        except Exception:  # noqa: BLE001
            continue
    if bad:
        return False, "；".join(bad[:3])
    return True, "按高铺满已启用%s" % ("；%d 张直出主图纯白行/列=0" % checked if checked else "")


def e211_small_texts_applied(out_dir):
    """E211：需求级「小字」覆盖必须真的落到成品（2026-11-25 厅长 A2 方案）。

    `plan["small_texts"] = {母版base: {层名: {v, vis, hide_back}}}`（网页「小字」抽屉保存的）。
    逐条查：
      · `v` 非空 → 对应母版（含 _3比4/_2比3）的 PSD 里该层文本必须 == v；
      · `vis=0` → 该层必须不可见。
    找不到层 / 值不符 → 红（说明覆盖没下发或层名对不上）。
    """
    try:
        from psd_tools import PSDImage
    except Exception:  # noqa: BLE001
        return None, "psd_tools 不可用"
    here = os.path.dirname(os.path.abspath(__file__))
    key = os.path.normcase(os.path.abspath(out_dir).replace("\\", "/"))
    plan = None
    for p in glob.glob(os.path.join(here, "psrun", "plans", "*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if os.path.normcase(os.path.abspath(str(d.get("out", ""))).replace("\\", "/")) == key:
            plan = d
            break
    if plan is None:
        return None, "找不到本次 plans/<款号>.json"
    small = plan.get("small_texts") or {}
    if not small:
        return None, "本单没有手填小字"
    # 母版 base → PSD 路径（可能有 1比1 / 3比4 / 2比3 多份）
    psds = {}
    for st in plan.get("steps") or []:
        if st.get("kind") != "pipeline":
            continue
        j = st.get("job") or {}
        master = str(j.get("master") or "")
        base = re.sub(r"_(?:3比4|2比3)$", "", master)
        pth = str(j.get("out_psd") or "").replace("/", os.sep)
        if base and pth and os.path.exists(pth):
            psds.setdefault(base, []).append(pth)
    bad, ok, checked = [], 0, 0
    for base, layers in small.items():
        if not isinstance(layers, dict):
            continue
        for pth in psds.get(str(base), [])[:3]:
            try:
                psd = PSDImage.open(pth)
            except Exception:  # noqa: BLE001
                continue
            found = {}
            try:
                for layer in psd.descendants():
                    nm = layer.name or ""
                    txt = ""
                    try:
                        txt = str(layer.text or "")
                    except Exception:  # noqa: BLE001
                        txt = ""
                    if txt:
                        found[nm] = (txt, layer.visible)
            finally:
                psd = None
            for nm, cfg in layers.items():
                if not isinstance(cfg, dict):
                    cfg = {"v": cfg}
                want = str(cfg.get("v") or "")
                vis = int(cfg.get("vis", 1))
                hit = next((k for k in found if nm in k), None)
                if hit is None:
                    if want.strip():
                        bad.append("%s 里找不到层「%s」" % (os.path.basename(pth), nm))
                    continue
                checked += 1
                got, gvis = found[hit]
                if vis == 0:
                    if gvis:
                        bad.append("%s 层「%s」要求隐藏但仍可见" % (os.path.basename(pth), nm))
                    continue
                if want.strip() and got.strip() != want.strip():
                    bad.append("%s 层「%s」= %r，期望 %r"
                               % (os.path.basename(pth), nm, got.strip()[:16], want.strip()[:16]))
                else:
                    ok += 1
    if not checked and not bad:
        return None, "没有可核对的已出图 PSD（只保存未重出？）"
    if bad:
        return False, "；".join(bad[:4])
    return True, "%d 处小字覆盖已生效" % ok


def e216_measure_first(out_dir):
    """E216：**先测量，再计算** —— 整套 / 单张重出都必须在本轮重新量过（2026-11-25 厅长）。

    判据：
      1. 计划里有 `measure_at`（本轮测量时间）与 `measure`（逐张裤缘记录）；
      2. 每张「本轮重新出过」的图（成品 mtime ≥ measure_at）都必须有测量记录且 confident；
      3. 至少有一张成品是在测量之后生成的（证明这份计划真的驱动了出图）。
    旧计划（E216 之前生成的）没有这些字段 → 跳过，不误判红。
    """
    plan = _plan_for(out_dir)
    if not plan:
        return None, "找不到本次 plans/<款号>.json"
    mat = str(plan.get("measure_at") or "")
    ms = plan.get("measure") or {}
    if not mat and not ms:
        return None, "旧计划没有测量阶段（E216 之后生成才有）"
    try:
        _t = time.mktime(time.strptime(mat, "%Y-%m-%d %H:%M:%S"))
    except Exception:  # noqa: BLE001
        return False, "measure_at 缺失或格式不对：%r" % mat
    fresh, legacy, bad, _top216 = [], [], [], []
    for st in plan.get("steps") or []:
        job = st.get("job") or {}
        if not job.get("composite"):
            continue
        lb = str(st.get("label") or "").split("（")[0]
        if job.get("center_only") or str(job.get("master") or "").split("_")[0].strip().upper() == "M69":
            continue                      # E217：空模板不测主体
        # 2026-12-21 厅长（E285）：上衣 S 系模板不做裤缘量测 → 不进 E216（同批豁免）。
        if str(job.get("master") or "").split("_")[0].strip().upper().startswith("S"):
            _top216.append(lb)
            continue
        pth = str(job.get("out_jpg") or job.get("out_img") or "")
        if not pth or not os.path.exists(pth):
            continue
        if os.path.getmtime(pth) < _t - 2:
            legacy.append(lb)
            continue
        rec = ms.get(lb)
        if not rec:
            bad.append("%s 没有测量记录" % lb)
        elif not rec.get("confident"):
            bad.append("%s 量不准（%s）" % (lb, str(rec.get("reason"))[:28]))
        else:
            fresh.append(lb)
    if bad:
        return False, "；".join(bad[:3])
    if not fresh and not legacy and _top216:
        return None, "上衣 S 系模板不做裤缘量测（E285 豁免）：%s" % "、".join(_top216)
    if not fresh:
        return None, "本单没有在测量之后重新出的图（只跑了 --plan？）"
    return True, "先测量 %d 张（%s）→ 再计算位移；旧图 %d 张未参与" % (
        len(fresh), mat[11:19], len(legacy))


def e218_person_prior(out_dir):
    """E218：居中先验量测 + 不出画钳制（2026-11-26 厅长）。

    判据（本单有 composite 步骤才查）：
      1. 每张套版图都要有测量记录且 confident（允许 `via=person_roi`）；
      2. 人物粗框在位移后不得越出画布（左 ≥0、右 ≤W-1）；
      3. `shift_clamp` 记过的步，`composite.shift_x` 必须等于钳制后的值；
      4. `needs_review` 必须为空（量测不可信的图不许静默交付）。
    旧计划没有 measure 记录 → 跳过，不误判。
    """
    plan = _plan_for(out_dir)
    if not plan:
        return None, "找不到本次 plans/<款号>.json"
    steps = [st for st in (plan.get("steps") or [])
             if (st.get("job") or {}).get("composite")
             and not (st.get("job") or {}).get("center_only")
             and str((st.get("job") or {}).get("master") or "").split("_")[0].strip().upper() != "M69"]
    if not steps:
        return None, "本单没有套版步骤"
    # 2026-12-21 厅长（E285）：上衣 S 系模板不做裤缘量测 → 这些步不进 E218；
    # 若全是上衣步则整条跳过（人框/可信都是裤缘量测的产物）。
    _top218, _rest218 = set(), []
    for _st in steps:
        _mt = str((_st.get("job") or {}).get("master") or "").split("_")[0].strip().upper()
        if _mt.startswith("S"):
            _top218.add(str(_st.get("label") or "").split("（")[0])
        else:
            _rest218.append(_st)
    if not _rest218:
        return None, "上衣 S 系模板：不做裤缘量测（E285 豁免）"
    steps = _rest218
    if not plan.get("measure"):
        return None, "旧计划没有测量记录（E218 之后生成才有）"
    bad, ok, _trust_ok = [], 0, 0
    for st in steps:
        job = st.get("job") or {}
        lb = str(st.get("label") or "").split("（")[0]
        W, H = [int(v) for v in (job.get("canvas") or [0, 0])]
        rec = (plan.get("measure") or {}).get(lb) or {}
        if not rec:
            bad.append("%s 没有测量记录" % lb)
            continue
        if not rec.get("confident"):
            bad.append("%s 量测不可信（%s）" % (lb, str(rec.get("reason"))[:24]))
            continue
        shift = float((job.get("composite") or {}).get("shift_x") or 0)
        # 2026-12-02（厅长：按测量图重新计算）：`OUT_SHIFT_FIX` 钉死的图，边界一律
        # **在成品上重量**（pec，和 E165 / 测量图同一套），不再信素材侧的裤缘/人物粗框 ——
        # 视频图2 那两个量法偏差 90–110px（引擎裤缘 121 / 人框 86，照片里裤子 210 / 白衣 105），
        # 用它们判会直接把正确的 A=B 位移判成「出画」。
        if lb in (plan.get("shift_trusted") or {}):
            jpg = os.path.join(out_dir or "", lb + ".jpg")
            _l, _r = _pants_edges_pec(jpg)
            if _l is None:
                bad.append("%s 钉死后成品裤缘量不了" % lb)
                continue
            if _l < 0 or _r > W - 1:
                bad.append("%s 裤子出画（成品裤缘 %d..%d，画布 %d）" % (lb, _l, _r, W))
                continue
            _trust_ok += 1
            continue
        per = rec.get("person")
        _pl = _pr = None
        if isinstance(per, dict):
            _pl, _pr = per.get("left"), per.get("right")
        elif isinstance(per, (list, tuple)) and len(per) >= 2:
            _pl, _pr = per[0], per[1]
        if _pl is not None and _pr is not None:
            pl, pr = float(_pl) - shift, float(_pr) - shift
            if pl < -0.5 or pr > W - 0.5:
                bad.append("%s 人物出画（左 %.0f / 右 %.0f，画布 %d）" % (lb, pl, pr, W))
                continue
        cl = (plan.get("shift_clamp") or {}).get(str(st.get("label")))
        if isinstance(cl, dict) and abs(shift - float(cl.get("out") or shift)) > 1:
            bad.append("%s 钳制未落到 shift（计划 %.0f，钳制 %.0f）" % (lb, shift, cl.get("out")))
            continue
        ok += 1
    nr = [x for x in (plan.get("needs_review") or []) if str(x) not in _top218]
    if nr:
        bad.append("需人工复核：%s" % "、".join(map(str, nr[:3])))
    if bad:
        return False, "；".join(bad[:3])
    return True, ("%d 张：量测可信、人物未出画" % ok if not _trust_ok else
                  "%d 张：量测可信、人物未出画（其中 %d 张按成品实测裤缘判）" % (ok + _trust_ok, _trust_ok))


def e219_person_golden():
    """E218 配套：居中先验兜底基准（浅色裤/深木背景/冰箱干扰）。"""
    here = os.path.dirname(os.path.abspath(__file__))
    fp = os.path.join(here, "psrun", "tests", "person_golden.json")
    if not os.path.exists(fp):
        return None, "没有 person_golden.json"
    try:
        data = json.load(open(fp, encoding="utf-8"))
        cases = data.get("cases") or []
    except Exception as exc:  # noqa: BLE001
        return None, "基准表读不了：%s" % str(exc)[:40]
    try:
        import sys as _sys
        _sp = os.path.join(here, "psrun")
        if _sp not in _sys.path:
            _sys.path.insert(0, _sp)
        import suite as _suite
    except Exception as exc:  # noqa: BLE001
        return None, "引擎不可导入：%s" % str(exc)[:40]
    bad, ok, skip = [], 0, 0
    for c in cases:
        src = str(c.get("src") or "")
        if not src or not os.path.exists(src):
            skip += 1
            continue
        W, H = [int(v) for v in (c.get("canvas") or [1200, 1200])]
        m = _suite._pants_measure(src, W, H)
        if not m or m.get("left") is None or not m.get("confident"):
            bad.append("%s：量不出/低置信（%s）" % (c.get("name"), str((m or {}).get("reason"))[:30]))
            continue
        tol = float(c.get("tol") or 0.03) * W
        dl = float(m["left"]) - float(c.get("left") or 0)
        dr = float(m["right"]) - float(c.get("right") or 0)
        if abs(dl) > tol or abs(dr) > tol:
            bad.append("%s：量到 %.0f..%.0f，基准 %.0f..%.0f（左%+.0f 右%+.0f）"
                       % (c.get("name"), m["left"], m["right"], c.get("left"), c.get("right"), dl, dr))
        else:
            ok += 1
    if bad:
        return False, "；".join(bad[:3])
    if not ok:
        return None, "基准素材都不在本机（跳过 %d 条）" % skip
    return True, "%d 条居中先验量测与基准一致" % ok


def e220_sku_no_alpha(out_dir):
    """E220：透明底素材不是颜色（2026-11-26 需求6 · 领创/2702）。

    事故：平铺素材目录里的 `透明 (1).png`（`白底 (1).jpg` 抠好的透明版）名字不含
    「主图/白底/视频」→ 被 `scan()` 的兜底分支归进 SKU → 照 E38「每张出一张」
    多出一张底部写着「透明」的色卡（19 张而不是 18 张）；同时 `alpha` 变空
    → 800透明 反而去 rembg 重抠，违反 E10.6「有现成的就别再抠」。

    判据（计划侧 + 成品侧，任一红即红）：
      1. `plan.files.sku` 里不得有名字带「透明」的素材 / 已在 `alpha` 里的素材；
      2. `plan.files.alpha` 非空时，计划里不得再有 `800透明` 的 pil/cutout 抠图步骤；
      3. 成品目录根下不得出现 `透明.jpg` / `透明.psd`（`800透明.*` 照样允许）。
    旧计划没有 `files` 记录 → 跳过，不误判历史批次。
    """
    plan = _plan_for(out_dir)
    if not plan:
        return None, "找不到本次 plans/<款号>.json"
    files = plan.get("files") or {}
    if not files:
        return None, "旧计划没有素材归类记录（E220 之后生成才有）"
    bad = []
    alpha = [os.path.basename(str(x)) for x in (files.get("alpha") or [])]
    for name in (files.get("sku") or []):
        base = os.path.basename(str(name))
        if re.search(r"透明", base) or base in alpha:
            bad.append("SKU 里混入透明图 %s" % base)
    if alpha:
        for st in plan.get("steps") or []:
            if (str(st.get("label") or "").startswith("800透明")
                    and st.get("kind") in ("pil", "cutout")):
                bad.append("有现成透明图（%s）却仍在抠图" % alpha[0])
                break
    for n in ("透明.jpg", "透明.psd"):
        if os.path.exists(os.path.join(out_dir, n)):
            bad.append("成品多出一张「%s」（透明不是颜色）" % n)
    if bad:
        return False, "；".join(bad[:3])
    return True, "SKU 无透明图；%s" % (
        "现成透明图已复用（%s）" % alpha[0] if alpha else "本单没有现成透明图")


# E224：段标签（与 suite._FAB_SEC_PAT 同口径，但**不锚行首** —— 这里要数「一行里有几段」）
_FAB_TAG_RE = re.compile(
    r"(?:常规|加绒)\s*款?\s*(?:面料\s*)?(?:成\s*[分份]\s*)?[:：]"
    r"|(?:底布|里布|面布|里料|外层|内层)\s*[:：]")


def e224_fabric_sections(out_dir):
    """E224：0面料成分 必须「常规 / 加绒 / 底布」各占一行（2026-11-26 需求1/11）。

    事故：飞书「整体面料成分」写成
    `常规面料:41.4%…17.9%棉。加绒面料:37.9%…14%氨纶氨纶 底布:96%…`（一行到底），
    `normalize_fabric_sheet` 只认**行首**段标签 → 整串并成一段，卡片上读成
    「17.9%棉加绒面料：」「14%氨纶氨纶底布：」，成分归属全错（需求11 实测）。

    判据：
      1. 计划里的 fabric 文本，任一行不得出现 ≥2 个段标签（= 没分开）；
      2. 文本里不得残留句号「。」（分段符，应已换成换行）；
      3. 段标签数 ≤ 行数（每段一行）；
      4. 成品 790 宽、(高−95) 能被 50 整除且 ≥ 95+50×行数；
      5. `790/0面料成分.jpg` 副本必须存在（E84.7）。
    本单没有「整体面料成分」→ 跳过（这张图本来就不出，E84.1）。
    """
    plan = _plan_for(out_dir)
    if not plan:
        return None, "找不到本次 plans/<款号>.json"
    st = next((s for s in (plan.get("steps") or []) if s.get("kind") == "fabric"), None)
    if not st:
        return None, "本单「整体面料成分」为空，不出这张图"
    text = str(st.get("text") or "")
    lines = [x for x in text.splitlines() if x.strip()]
    if not lines:
        return False, "fabric 步骤的文本为空"
    bad = []
    for i, ln in enumerate(lines, 1):
        hits = _FAB_TAG_RE.findall(ln)
        if len(hits) >= 2:
            bad.append("第 %d 行含 %d 个段标签（没分段）：%s"
                       % (i, len(hits), ln[:36]))
    if "。" in text:
        bad.append("正文残留句号「。」（分段符没被换行取代）")
    tags = len(_FAB_TAG_RE.findall(text))
    if tags > len(lines):
        bad.append("段标签 %d 个但只有 %d 行（有段被并进上一行）" % (tags, len(lines)))
    jp = os.path.join(out_dir, "0面料成分.jpg")
    if not os.path.exists(jp):
        bad.append("成品 0面料成分.jpg 不存在")
    else:
        with Image.open(jp) as im:
            w, h = im.size
        if w != 790:
            bad.append("宽度 %d ≠ 790" % w)
        if (h - 95) % 50 or h < 95 + 50 * len(lines):
            bad.append("图高 %d 与 %d 行不符（应为 95+50×行数）" % (h, len(lines)))
        if not os.path.exists(os.path.join(out_dir, "790", "0面料成分.jpg")):
            bad.append("790/ 里缺副本（E84.7）")
    if bad:
        return False, "；".join(bad[:3])
    return True, "%d 段各占一行（%d×%d）" % (tags or len(lines), 790, h)


def e217_m69_bottom(out_dir):
    """E217：M69 空模板**只替换层 `2`** + 火焰按需开关（2026-11-26 厅长）。

    判据（本单有 M69 步骤才查）：
      1. 成品 PSD 里能找到那张铺满画布的底图智能对象
         （层名 `2`，替换后 PS 会把它改成素材名，如「主图1」）；
      2. 它的内嵌图**不等于**母版自带那张 —— 2026-11-24 重抽 spec 后 hero 识别失效，
         底图整张没换、成品留着模板模特（需求 5 / 5005 事故）；
      3. 不许出现 `01T_主商品_原图` —— 空模板只换层 2，不叠第二层。
    """
    plan = _plan_for(out_dir)
    if not plan:
        return None, "找不到本次 plans/<款号>.json"
    steps = [st for st in (plan.get("steps") or [])
             if str((st.get("job") or {}).get("master") or "").split("_")[0].strip().upper() == "M69"
             and (st.get("job") or {}).get("out_psd")]
    if not steps:
        return None, "本单没有 M69 空模板"
    try:
        import sys as _sys
        _here = os.path.dirname(os.path.abspath(__file__))
        if os.path.join(_here, "psrun") not in _sys.path:
            _sys.path.insert(0, os.path.join(_here, "psrun"))
        import hashlib
        import masterpath as _mp
        from psd_tools import PSDImage
    except Exception as exc:  # noqa: BLE001
        return None, "依赖不可用：%s" % str(exc)[:60]

    def _so_hash(layer):
        so = getattr(layer, "smart_object", None)
        data = getattr(so, "data", b"") or b""
        return hashlib.md5(data).hexdigest() if data else ""

    def _walk(g, pre=""):
        for l in g:
            nm = l.name or ""
            if l.is_group():
                for x in _walk(l, pre + nm + "/"):
                    yield x
            else:
                yield pre + nm, l

    bad, ok, checked = [], 0, 0
    for st in steps:
        job = st.get("job") or {}
        master = str(job.get("master") or "")
        tag = str(st.get("label") or "").split("（")[0]
        psd_path = str(job.get("out_psd") or "")
        if not psd_path or not os.path.exists(psd_path):
            continue
        try:
            outsd = PSDImage.open(psd_path)
        except Exception as exc:  # noqa: BLE001
            bad.append("%s 打不开 PSD（%s）" % (tag, str(exc)[:30]))
            continue
        hero, has_01t, hero_hash = None, False, ""
        try:
            W, H = outsd.size
            for pth, l in _walk(outsd):
                nm = pth.split("/")[-1]
                if nm.startswith("01T_主商品_原图"):
                    has_01t = True
                if l.kind != "smartobject":
                    continue
                if "sku火焰加绒" in pth or "火焰" in pth:
                    continue
                bb = [int(v) for v in l.bbox]
                if bb[0] <= 2 and bb[1] <= 2 and bb[2] >= W - 2 and bb[3] >= H - 2:
                    hero, hero_hash = l, _so_hash(l)
                    break
            if hero is None:
                bad.append("%s 找不到铺满画布的底图层（应替换层「2」）" % tag)
                continue
            if has_01t:
                bad.append("%s 多了 01T 层（空模板只许换层 2）" % tag)
                continue
        finally:
            outsd = None

        mpath = None
        try:
            mpath = _mp.resolve(master)
        except Exception:  # noqa: BLE001
            mpath = None
        if not mpath or not os.path.exists(mpath):
            bad.append("%s 找不到母版 %s，无法确认是否替换" % (tag, master))
            continue
        mh = ""
        try:
            msd = PSDImage.open(mpath)
            for pth, l in _walk(msd):
                if pth.split("/")[-1].strip() == "2":
                    mh = _so_hash(l)
                    break
            msd = None
        except Exception:  # noqa: BLE001
            mh = ""
        checked += 1
        if hero_hash and mh and hero_hash == mh:
            bad.append("%s 底图层仍是母版内嵌图（素材没替换）" % tag)
        else:
            ok += 1
    if bad:
        return False, "；".join(bad[:3])
    if not checked:
        return None, "本单 M69 步骤没有可读的成品 PSD"
    return True, "%d 张 M69 空模板：底图层已换成素材、无 01T 叠加" % ok


def e255_top_blank(out_dir):
    """E255：上衣空模板 S18 —— **原图入册**（不裁切、不套模板轮廓蒙版）＋ 白底（2026-12-04）。

    背景：S18 的主商品层是「智能对象 + 商品轮廓蒙版」（psd_tools 能看到 mask bbox 166,81,974,1080）。
    直接替换智能对象内容会被这张蒙版剪成旧毛衣的剪影（实测 3000px 素材只剩 808 宽的轮廓块），
    所以上衣空模板改走「隐藏原层 + 新建智能对象置入原图」。

    判据（本单有 S18 空模板步骤才查）：
      1. 成品 PSD 有**可见、覆盖 ≥85% 画布**的智能对象（原图入册层）；
      2. 主图1（方形画布）成品 JPG 四角纯白 ≥250（空模板背景是白的）；
      3. 主图1 内容框不触边（四边各留 ≥2px，T24「原图入册不裁切」）。
    """
    plan = _plan_for(out_dir)
    if not plan:
        return None, "找不到本次 plans/<款号>.json"
    steps = [st for st in (plan.get("steps") or [])
             if str((st.get("job") or {}).get("master") or "").split("_")[0].strip().upper() == "S18"
             and (st.get("job") or {}).get("center_only")
             and (st.get("job") or {}).get("out_psd")]
    if not steps:
        return None, "本单没有 S18 上衣空模板"
    try:
        from psd_tools import PSDImage
    except Exception as exc:  # noqa: BLE001
        return None, "依赖不可用：%s" % str(exc)[:60]

    def _walk(g, pre=""):
        for l in g:
            nm = l.name or ""
            if l.is_group():
                for x in _walk(l, pre + nm + "/"):
                    yield x
            else:
                yield pre + nm, l

    bad, ok = [], 0
    for st in steps:
        job = st.get("job") or {}
        tag = str(st.get("label") or "").split("（")[0]
        psd_path = str(job.get("out_psd") or "")
        if not psd_path or not os.path.exists(psd_path):
            continue
        W = H = 0
        cover_ok = False
        try:
            sd = PSDImage.open(psd_path)
            W, H = sd.size
            for pth, l in _walk(sd):
                if l.kind != "smartobject" or not l.visible:
                    continue
                if "sku火焰加绒" in pth or "火焰" in pth:
                    continue
                bb = [int(v) for v in l.bbox]
                if (bb[2] - bb[0]) >= W * 0.85 and (bb[3] - bb[1]) >= H * 0.85:
                    cover_ok = True
                    break
            sd = None
        except Exception as exc:  # noqa: BLE001
            bad.append("%s 打不开 PSD（%s）" % (tag, str(exc)[:30]))
            continue
        if not cover_ok:
            bad.append("%s 找不到可见、覆盖画布的原图入册层（S18 空模板）" % tag)
            continue
        # 主图1：四角纯白 + 内容不触边 —— **只对白底平铺素材**。
        # 2026-12-05（1000031）：实景/近景素材原图入册是整幅铺满，四角本来就是照片（不是白），
        # 拿「四角纯白」判它必红（实测 (73,74,76)）。这类只查「有覆盖画布的入册层」。
        _src = str((job.get("composite") or {}).get("src") or "")
        _flat = False
        try:
            import suite as _su
            _flat = bool(_src) and _su.is_flat_lay(_src)
        except Exception:                       # noqa: BLE001
            _flat = False
        if str(tag).startswith("主图1") and W and H and _flat:
            jpg = str(job.get("out_jpg") or "")
            if jpg and os.path.exists(jpg):
                try:
                    from PIL import Image
                    im = Image.open(jpg).convert("RGB")
                    corners = [im.getpixel(p) for p in
                               ((0, 0), (im.width - 1, 0), (0, im.height - 1),
                                (im.width - 1, im.height - 1))]
                    if min(min(c) for c in corners) < 250:
                        bad.append("%s 四角不是纯白（%s）" % (tag, corners))
                        continue
                    # 内容框不触边
                    g = im.convert("L").point(lambda v: 255 if v >= 245 else 0)
                    bb = g.point(lambda v: 255 - v).getbbox()
                    if bb and (bb[0] < 2 or bb[1] < 2 or
                               bb[2] > im.width - 2 or bb[3] > im.height - 2):
                        bad.append("%s 内容触边（bbox %s，原图入册不该裁切）" % (tag, list(bb)))
                        continue
                except Exception:  # noqa: BLE001
                    pass
        ok += 1
    if bad:
        return False, "；".join(bad[:3])
    if not ok:
        return None, "本单 S18 步骤没有可读的成品 PSD"
    return True, "%d 张 S18 空模板：原图入册、无模板剪影、白底干净" % ok


def e215_manual_shift(out_dir):
    """E215：修复工单的**人工位移**必须落账（2026-11-25 厅长）。

    工单里给「底图主体向左/右移 N px」，引擎在 `_apply_fix_ops` 里改写
    `composite.shift_x`，随后必须写回 `plans/*.json`，否则：
      · E208 拿 PSD 对计划 → 把人工位移当成「成品与计划不一致」误判红；
      · E209 看到 shift 漂移 → 判「被覆盖」。
    判据（本单有 `shift_override` 才查）：
      1. `shift_override[label].shift_out` == 该步 `composite.shift_x`（±1）；
      2. `shift_in − shift_out` == `dx_right`（方向/数值对得上，右正左负）；
      3. `ab_check[label]` 必须是 `skip` 且 `reason` 非空（写明人工覆盖）。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    key = os.path.normcase(os.path.abspath(out_dir).replace("\\", "/"))
    plan = None
    for p in glob.glob(os.path.join(here, "psrun", "plans", "*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if os.path.normcase(os.path.abspath(str(d.get("out", "")).replace("\\", "/"))) == key:
            plan = d
            break
    if plan is None:
        return None, "找不到本次 plans/<款号>.json"
    ov = plan.get("shift_override") or {}
    if not ov:
        return None, "本单没有人工位移"
    jobs = {}
    for st in plan.get("steps") or []:
        jobs[str(st.get("label") or "")] = st.get("job") or {}
    bad = []
    for lbl, rec in ov.items():
        job = jobs.get(lbl)
        if job is None:
            bad.append("%s：计划里没有这一步" % lbl)
            continue
        shift = float((job.get("composite") or {}).get("shift_x") or 0)
        so = float(rec.get("shift_out") or 0)
        si = float(rec.get("shift_in") or 0)
        dx = float(rec.get("dx_right") or 0)
        if abs(shift - so) > 1:
            bad.append("%s：shift_override %.0f ≠ composite %.0f（没写回计划）" % (lbl, so, shift))
        if abs((si - so) - dx) > 1.5:
            bad.append("%s：位移记录对不上（%+.0f → %+.0f，应差 %+.0f）" % (lbl, si, so, -dx))
        ab = (plan.get("ab_check") or {}).get(lbl) or {}
        if str(ab.get("action")) != "skip" or not str(ab.get("reason") or "").strip():
            bad.append("%s：ab_check 未记人工覆盖（E209 会判漂移）" % lbl)
    if bad:
        return False, "；".join(bad[:3])
    return True, "%d 张人工位移已落账（%s）" % (
        len(ov), "、".join("%s %+.0fpx" % (k, float(v.get("dx_right") or 0)) for k, v in list(ov.items())[:3]))


def e214_pants_golden(out_dir=None):
    """E214：裤缘基准回归 —— 防「把包/道具/影子当裤边」（2026-11-25 6205 视频图5 事故）。

    事故：黑色手提包挂在腰胯，包与裤腿只隔十几像素，被 3% 断口并进同一列组 →
    包左缘 118 当成裤左缘（真值 250），组件避让和 A=B 全部按错的裤宽算，
    结果「组件压住裤子」其实是量出来的假象。

    判据：`psrun/tests/pants_golden.json` 里每条素材（含包/卷边/影子的真实样张）
    现在量到的左右缘必须与基准一致（容差 = 画幅 3%）。素材不在了就跳过该条。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    gp = os.path.join(here, "psrun", "tests", "pants_golden.json")
    if not os.path.exists(gp):
        return None, "缺基准表 psrun/tests/pants_golden.json"
    try:
        data = json.load(open(gp, encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return False, "基准表读不了：%s" % str(exc)[:60]
    try:
        sys.path.insert(0, os.path.join(here, "psrun"))
        import pants_edges  # noqa: E402
    except Exception as exc:  # noqa: BLE001
        return None, "量测模块不可导入：%s" % str(exc)[:50]
    ok, bad, skip = 0, [], 0
    for c in data.get("cases") or []:
        src = str(c.get("src") or "")
        if not src or not os.path.exists(src):
            skip += 1
            continue
        W, H = (c.get("canvas") or [1200, 1200])[:2]
        tol = float(c.get("tol") or 0.03) * float(W)
        m = pants_edges.measure(src, int(W), int(H), shift=0)
        if not m or m.get("left") is None:
            bad.append("%s：量不出（%s）" % (c.get("name"), (m or {}).get("reason", "")[:30]))
            continue
        dl = float(m["left"]) - float(c.get("left") or 0)
        dr = float(m["right"]) - float(c.get("right") or 0)
        if abs(dl) > tol or abs(dr) > tol:
            bad.append("%s：量到 %.0f..%.0f，基准 %.0f..%.0f（左%+.0f 右%+.0f）"
                       % (c.get("name"), m["left"], m["right"],
                          c.get("left"), c.get("right"), dl, dr))
        elif not m.get("confident"):
            bad.append("%s：%s" % (c.get("name"), (m.get("reason") or "低置信")[:40]))
        else:
            ok += 1
    if bad:
        return False, "；".join(bad[:3])
    if not ok:
        return None, "基准素材都不在本机（跳过 %d 条）" % skip
    return True, "%d 条裤缘与基准一致（含包/卷边/分腿样张）" % ok


def e206_measure_policy(out_dir, strict=True):
    """E206：量测纪律的可执行闸 —— **只量裤子 / 每次重算 / 手不算**（2026-11-25 厅长）。

    查三件事，任何一条不满足就判红（`--allow-fallback-measure` 可放宽第三条）：

      1. **每次重算**（E177：重跑不许沿用上轮的手工返修值，组件间隙必须重量）：
         计划里每张套版图都要有本次的裤子量测留痕
         （`07_运行区/_日志/量测/<款号>/<图名>.jpg`），且 mtime 不早于计划文件。
         缺留痕 = 这次没量（或量测代码没跑到），不许当合格。
      2. **只量裤子**：几何代码里不得再出现 `ps_bbox.measure()` / `m["person"]`
         （那是 PS「选择主体」= 整人含上衣/手臂/**背包**，F645 主图1 把裤右缘 581 量成 951）。
         只允许 `person_ratio`（判坐姿）与 `warm`（预热）两处非几何用途。
      3. **量不准不许硬凑**：计划 warning 里出现「裤子量测不可信、已按旧法兜底」的图，
         必须进「需人工复核」；strict=True 时直接判红。

    返回 (ok, msg) 或 (None, 原因)。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    key = os.path.normcase(os.path.abspath(out_dir).replace("\\", "/"))
    plan, plan_path = None, None
    for p in glob.glob(os.path.join(here, "psrun", "plans", "*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        o = os.path.normcase(os.path.abspath(str(d.get("out", ""))).replace("\\", "/"))
        if o and o == key:
            plan, plan_path = d, p
            break
    if plan is None:
        return None, "找不到本次 plans/<款号>.json"

    # 2026-12-21 厅长（E285）：上衣 S 系模板（pipeline 套版步 master 全是 S*）不做裤缘量测 →
    # 整条 E206（留痕/可信/兜底）豁免跳过（卫衣素材量「裤缘」必然量不出，只会假红）。
    _psteps = [st for st in (plan.get("steps") or []) if st.get("kind") == "pipeline"
               and (st.get("job") or {}).get("composite")]
    _pms = [str(((st.get("job") or {}).get("master") or "")).split("_")[0].strip().upper()
            for st in _psteps]
    if _pms and all(x.startswith("S") for x in _pms):
        return None, "上衣 S 系模板（%s）：不做裤缘量测（E285 豁免）" % "/".join(sorted(set(_pms)))

    bad, notes = [], []

    # ① 每次重算：留痕齐全且不早于计划
    style = str(plan.get("style") or "")
    dbg_dir = os.path.join(here, "_日志", "量测", style)
    try:
        plan_mt = os.path.getmtime(plan_path)
    except Exception:  # noqa: BLE001
        plan_mt = 0
    labels = []
    for st in plan.get("steps") or []:
        if st.get("kind") != "pipeline":
            continue
        j = st.get("job") or {}
        if not (j.get("composite") or {}).get("src"):
            continue
        # E217：M69 空模板只换底图，不做主体识别 → 不参与量测留痕检查
        if j.get("center_only") or str(j.get("master") or "").split("_")[0].strip().upper() == "M69":
            continue
        labels.append(str(st.get("label") or "").split("（")[0])
    missing, stale = [], []
    for lb in labels:
        fp = os.path.join(dbg_dir, "%s.jpg" % lb)
        if not os.path.exists(fp):
            missing.append(lb)
        elif plan_mt and os.path.getmtime(fp) < plan_mt - 300:
            stale.append(lb)
    if missing:
        bad.append("缺量测留痕：%s" % "、".join(missing[:4]))
    if stale:
        bad.append("留痕是旧的（早于本次计划）：%s" % "、".join(stale[:4]))
    if not missing and not stale:
        notes.append("留痕 %d/%d" % (len(labels), len(labels)))

    # ② 只量裤子：几何不得再碰 ps_bbox（用 AST 看真实调用，注释/文档里提到不算）
    try:
        import ast as _ast
        src = open(os.path.join(here, "psrun", "suite.py"), encoding="utf-8").read()
        tree = _ast.parse(src)
        hits = set()
        for node in _ast.walk(tree):
            if (isinstance(node, _ast.Attribute)
                    and isinstance(node.value, _ast.Name)
                    and node.value.id == "ps_bbox"):
                hits.add(node.attr)
        banned = sorted(h for h in hits if h not in ("person_ratio", "warm"))
        if banned:
            bad.append("几何仍调用 ps_bbox.%s（应只量裤子）" % "、".join(banned))
        else:
            notes.append("几何无 ps_bbox 依赖")
    except Exception as exc:  # noqa: BLE001
        bad.append("读不到 suite.py：%s" % str(exc)[:40])

    # ③ 量不准不许硬凑
    fb = []
    for w in plan.get("warnings") or []:
        ws = str(w)
        if "裤子量测不可信" in ws:
            fb.append(ws.split("：", 1)[-1].strip())
    if fb:
        if strict:
            bad.append("量测不可信、已按旧法兜底（需人工复核或换素材）：%s" % "；".join(fb)[:160])
        else:
            notes.append("⚠ 需人工复核：%s" % "；".join(fb)[:120])

    if bad:
        return False, "；".join(bad)
    return True, "；".join(notes) or "合规"


def _ink_boxes_from_psd(psd_path, W, H):
    """从成品 PSD 取「文字层 + 组件层」的**真实墨迹左缘**（2026-12-01 厅长口径）。

    · **文字层和组件层都要量**（小图窗口 / 四宫格 / 图标 / 色卡 全算）；
    · **火焰不量**（E169.7：`火焰 / 火球 / 绒毛圆窗 / 材质图案` 一律排除）；
    · 底图（覆盖全画布 / 名字含 01_主图像 / 背景 / 模特主图 / 01T_）不算组件；
    · 用 `topil()` 的 alpha 求**墨迹**边界，不用 `layer.bbox`（bbox 含透明留白，
      会比实际笔画宽 10–15px，E167）。

    返回 [(left, top, bottom, 名称, right)]，坐标已换算到 W×H 画布。
    2026-12-02：补 `right` —— 「组件在左」的图要算「裤左缘 − 组件**右**缘」，
    原来拿 `_psd_layer_rects`（**故意含火焰**，为了让抹除更干净）的最右端当组件右缘，
    结果量到左下角火球的 476（主图4 实测），线直接落在人物身上。两个用途不能混用。
    """
    FLAME = ("火焰", "火球", "绒毛圆窗", "材质图案", "加绒可选", "常规")
    # 2026-12-20（1000250 M86 新版）：母版像素底图改叫「模特与服装原图」+ 两个「修补」补丁层
    # → 旧表不排除，被当组件墨迹（左缘量到 77/8/0）→ E165 假红「文字压主体」。
    BG = ("01_主图像", "背景", "模特主图", "模特与服装", "修补", "01T_", "补边底", "ZZ_")
    SKIP = ("注释", "规范", "使用说明", "适配说明", "原图对照")
    try:
        from psd_tools import PSDImage
    except Exception:                       # noqa: BLE001
        return []
    if not psd_path or not os.path.exists(psd_path):
        return []
    try:
        psd = PSDImage.open(psd_path)
    except Exception:                       # noqa: BLE001
        return []
    pw, ph = psd.size
    sx = W / float(pw or W)
    sy = H / float(ph or H)
    out = []

    def walk(node, vis=True, in_flame=False):
        for l in node:
            v = vis and l.visible
            if not v:
                continue
            nm = l.name or ""
            # 2026-12-01：火焰组里的子层名字是**哈希**（`50a58d8b…`、`椭圆 2`、`黑色对色`），
            # 按名字排除根本不命中 → 火焰被当成「组件」，组件左缘量到左下角火焰的 630。
            # 判据改成**沿父链传播**：只要祖组名命中火焰，整组都不算组件。
            _in_flame = in_flame or any(k in nm for k in FLAME)
            if l.is_group():
                walk(l, v, _in_flame)
                continue
            if _in_flame:
                continue
            if any(k in nm for k in BG) or any(k in nm for k in SKIP):
                continue
            try:
                b = l.bbox
            except Exception:               # noqa: BLE001
                continue
            if not b or b[2] - b[0] <= 0 or b[3] - b[1] <= 0:
                continue
            # 覆盖整张画布 = 底图，不是组件
            if (b[2] - b[0]) > 0.95 * pw and (b[3] - b[1]) > 0.95 * ph:
                continue
            try:
                img = l.topil()
            except Exception:               # noqa: BLE001
                img = None
            if img is None:
                continue
            try:
                import numpy as np
                a = np.asarray(img.convert("RGBA"))[:, :, 3]
                cols = np.where((a > 24).sum(axis=0) > 0)[0]
                rows = np.where((a > 24).sum(axis=1) > 0)[0]
                if not len(cols) or not len(rows):
                    continue
                ix0 = int(l.offset[0] + cols.min())
                ix1 = int(l.offset[0] + cols.max())
                iy0 = int(l.offset[1] + rows.min())
                iy1 = int(l.offset[1] + rows.max())
            except Exception:               # noqa: BLE001
                ix0, iy0, iy1, ix1 = int(b[0]), int(b[1]), int(b[3]), int(b[2])
            out.append((ix0 * sx, iy0 * sy, iy1 * sy, nm, ix1 * sx))

    try:
        walk(psd)
    except Exception:                       # noqa: BLE001
        return out
    return out


def _psd_layer_rects(psd_path, W, H):
    """成品 PSD 里**所有可见的、非火焰/非底图**层的 bbox（画布坐标），用于抹除后再量裤缘。"""
    FLAME = ("火焰", "火球", "绒毛圆窗", "材质图案", "加绒可选", "常规")
    BG = ("01_主图像", "背景", "模特主图", "01T_", "补边底", "ZZ_")
    SKIP = ("注释", "规范", "使用说明", "适配说明", "原图对照")
    try:
        from psd_tools import PSDImage
    except Exception:                       # noqa: BLE001
        return []
    if not psd_path or not os.path.exists(psd_path):
        return []
    try:
        psd = PSDImage.open(psd_path)
    except Exception:                       # noqa: BLE001
        return []
    pw, ph = psd.size
    sx, sy = W / float(pw or W), H / float(ph or H)
    out = []

    def walk(node, vis=True):
        # 注意：这里**不排除火焰** —— 本函数只用于「抹掉后量裤缘」，
        # 火焰盖在裤子上，必须一起抹掉才不会打断裤腿列的连续性。
        # （「组件左缘」的排除火焰在 `_ink_boxes_from_psd` 里做，两个用途分开。）
        for l in node:
            v = vis and l.visible
            if not v:
                continue
            nm = l.name or ""
            if l.is_group():
                walk(l, v)
                continue
            if any(k in nm for k in BG) or any(k in nm for k in SKIP):
                continue
            try:
                b = l.bbox
            except Exception:               # noqa: BLE001
                continue
            if not b or b[2] - b[0] <= 0:
                continue
            if (b[2] - b[0]) > 0.95 * pw and (b[3] - b[1]) > 0.95 * ph:
                continue
            out.append((b[0] * sx, b[1] * sy, b[2] * sx, b[3] * sy))

    try:
        walk(psd)
    except Exception:                       # noqa: BLE001
        pass
    return out


def _pants_edges_pec(jpg_path, rects=()):
    """用**验收同一套** `_pants_edge_check` 量裤子左右缘（抹掉组件矩形后）。

    2026-12-01：引擎 `pants_edges` 与验收 `pec` 两套量法差 55–90px（视频图3：
    引擎 386 / 验收 478），A=B 用一套、E165 用另一套，必然互相打架。E165 这边
    **统一走 pec**，与 `_ab_check.py` 完全同源。
    """
    try:
        sys.path.insert(0, "C:/tmp/psrun")
        import _pants_edge_check as pec
        from PIL import Image
    except Exception:                       # noqa: BLE001
        return None, None
    if not jpg_path or not os.path.exists(jpg_path):
        return None, None
    try:
        im = Image.open(jpg_path).convert("RGB")
        W, H = im.size
        m, _kind = pec.pants_mask(im)
        for (x0, y0, x1, y1) in rects:
            m[max(0, int(y0)):min(H, int(y1) + 1), max(0, int(x0)):min(W, int(x1) + 1)] = False
        col, _hh = pec.col_profile(m, H)
        seg = pec.left_seg(col, W)
        if seg is None or not len(seg):
            return None, None
        return int(seg.min()), int(seg.max())
    except Exception:                       # noqa: BLE001
        return None, None


def e165_text_zone(out_dir):
    """E165：右侧文案区左缘必须退到人物（含手臂/背包）右缘之外。

    2026-11-06 用户两次指出「文字压住主体」：位移被 E161 安全边夹住后，
    计划仍会把成品判成可交付。这里**独立重算**计划+规格的几何（不信任 job 里的标记），
    任何一步若间隙 <8px 就判整套验收失败，防止静默交付压字图。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        sys.path.insert(0, os.path.join(here, "psrun"))
        import suite
    except Exception as exc:  # noqa: BLE001
        return None, "引擎不可导入：%s" % exc
    key = os.path.normcase(os.path.abspath(out_dir).replace("\\", "/"))
    plan = None
    for p in glob.glob(os.path.join(here, "psrun", "plans", "*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        o = os.path.normcase(os.path.abspath(str(d.get("out", ""))).replace("\\", "/"))
        if o and o == key:
            plan = d
            break
    if plan is None:
        return None, "找不到本次 plans/<款号>.json"
    bad, notes = [], []
    # 2026-12-01 厅长：「坐姿的不用测量」—— 坐姿/近景素材不做位移，也就不参与
    # 「组件 vs 裤缘」的间隙判定（`suite.NO_SHIFT_IMAGES` 登记，见 E229）。
    _sit_names = set()
    try:
        _sit_names = suite.NO_SHIFT_IMAGES.get(str(plan.get("style"))) or set()
    except Exception:                       # noqa: BLE001
        _sit_names = set()
    _sit_seen = []
    _top_seen = []
    for st in plan.get("steps") or []:
        if st.get("kind") != "pipeline":
            continue
        # 2026-12-21 厅长（E285）：上衣 S 系模板（S01–S07/17 等）不做裤缘量测 ——
        # E165「人物右缘 vs 右侧文案左缘」是裤子版式判据，上衣（卫衣）版式/量测都不适用，豁免跳过。
        _mt165 = str((st.get("job") or {}).get("master") or "").split("_")[0].strip().upper()
        if _mt165.startswith("S"):
            _top_seen.append((st.get("label") or "").split("（")[0])
            continue
        if (st.get("label") or "").split("（")[0] in _sit_names:
            _sit_seen.append((st.get("label") or "").split("（")[0])
            continue
        j = st.get("job") or {}
        comp = j.get("composite") or {}
        src = comp.get("src")
        if not src or comp.get("fit") in ("contain", "shrink", "cover_win"):
            continue
        # 2026-12-04（S18 空模板 / 1000019）：空模板与平铺图**没有人物**，
        # 拿裤子量测去算「人物右缘 vs 文案左缘」只会得到假间隙（实测 -644 / -350），
        # 不能因此把整套判红。这两类跳过 E165（与 suite 计划阶段的 flat/center_only 分支一致）。
        if j.get("center_only") or comp.get("fit") == "flat":
            continue
        try:
            if suite.is_flat_lay(src):
                continue
        except Exception:  # noqa: BLE001
            pass
        W, H = (j.get("canvas") or [1200, 1200])[:2]
        master = str(j.get("master") or "")
        sp = os.path.join(here, "psrun", "specs", "%s.json" % master)
        if not os.path.exists(sp):
            continue
        try:
            spec = json.load(open(sp, encoding="utf-8"))
            # 2026-11-20 修（需求173–177 主图1 全判压字）：spec 里的 bounds 是
            # **母版画布坐标**（M37 是 800×800），而 job 的 canvas 可能是 1200×1200。
            # 之前直接拿 800 坐标的文案左缘（498）去比 1200 坐标的人物右缘（651），
            # 差 1.5 倍 → 主图1 报出 -79 ~ -636px 的**假间隙**，五条需求全被误拦。
            # 这里统一换算到 job 画布坐标后再比。
            _sc = spec.get("canvas") or [W, H]
            _sx = W / float(_sc[0] or W)
            _sy = H / float(_sc[1] or H)
            L = R = None
            _ytop = _ybot = None
            _layers = []
            _comp_names = []
            _ink_r = None
            for t in spec.get("texts") or []:
                pth = t.get("path") or ""
                if not t.get("visible", True) or any(
                        k in pth for k in ("注释", "规范", "使用说明", "适配说明",
                                           "火焰", "加绒可选", "常规")):
                    continue
                b = t.get("bounds") or []
                if len(b) < 4:
                    continue
                _l, _r = b[0] * _sx, b[2] * _sx
                L = _l if L is None else min(L, _l)
                R = _r if R is None else max(R, _r)
                _t, _b = b[1] * _sy, b[3] * _sy
                _ytop = _t if _ytop is None else min(_ytop, _t)
                _ybot = _b if _ybot is None else max(_ybot, _b)
                _layers.append((_l, _t, _b))
            # 2026-12-01 厅长：「文字层和组件层都要量，火焰组件不量」——
            # 旧口径只看 spec 里的文字层，小图窗口 / 四宫格 / 图标压在裤腿上完全查不出来
            # （视频图1/2/3 实测都压了，E165 却给绿）。这里补成品 PSD 的组件墨迹左缘。
            try:
                _inkb = _ink_boxes_from_psd(j.get("out_psd"), W, H)
                if os.environ.get("PSRUN_E165_DEBUG"):
                    print("   [dbg] %s 组件墨迹 %d 层，最小 left=%.0f"
                          % ((st.get("label") or "")[:10], len(_inkb),
                             min([x[0] for x in _inkb]) if _inkb else -1))
                for (_cl, _ct, _cb, _cn, _cr) in _inkb:
                    _layers.append((_cl, _ct, _cb))
                    L = _cl if L is None else min(L, _cl)
                    R = _cl if R is None else max(R, _cl)
                    _ink_r = _cr if _ink_r is None else max(_ink_r, _cr)
                    _comp_names.append(_cn)
            except Exception as _e:         # noqa: BLE001
                print("   [dbg] 组件墨迹量测失败：%s" % str(_e)[:80])
            if L is None or R is None or R <= L:
                continue
            # 2026-11-22（需求220 主图1/视频图1/视频图2/长图 全压裤子）：
            # ① `_person_right_for_text` 内部 `lim = 文案左缘 - 10` 封顶 —— 人物一旦伸进
            #    文案区，它最多只能量到「文案左缘-1」→ 永远报 ~10px 间隙，压字图静默通过。
            # ② 这张图 PS 主体没缓存，缩略法把整幅（含木墙）当成人物，edge_ratio≈0.99，
            #    位移被判成「已到边、不用移」→ shift=0。
            # 现在：优先用 PS 主体（pants 右缘 + 位移）；拿不到 PS 主体且缩略法判「满幅」
            # 就当成**量测不可信**直接判不通过（宁可拦住让人看，也不再静默交付压字图）。
            _shift = comp.get("shift_x") or 0
            pr = None
            _m = None
            _pl = None
            _src_tag = ""
            _tag0 = (st.get("label") or "").split("（")[0]
            _pec_l, _pec_r = _pants_edges_pec(
                os.path.join(out_dir, _tag0 + ".jpg"),
                _psd_layer_rects(j.get("out_psd"), W, H))
            if _pec_r is not None:
                pr, _pl, _src_tag = float(_pec_r), float(_pec_l), "验收pec(抹组件)"
            else:
                _pm = None
                try:
                    _pm = suite._pants_measure(src, W, H, shift=_shift)
                except Exception:  # noqa: BLE001
                    _pm = None
                if _pm and _pm.get("confident"):
                    pr = float(_pm["right"])
                    _pl = float(_pm["left"])
                    _src_tag = "裤子"
            try:
                if pr is None:
                    import ps_bbox
                    _m = ps_bbox.measure(src, W, H)
            except Exception:  # noqa: BLE001
                _m = None
            try:
                if pr is None:
                    import ps_bbox
                    _m = ps_bbox.measure(src, W, H)
            except Exception:  # noqa: BLE001
                _m = None
            if pr is None and _m:
                # shift 的语义：正数 = 照片往左移（placement 里是 paste(-x0 - shift)），
                # 所以边缘要**减** shift，别写反（第一版写成 +shift，220 被算成 998 直接误判）
                pr = float(_m["pants"][1]) - float(_shift)
                _pl = float(_m["pants"][0]) - float(_shift)
                _src_tag = "PS裤腿(缓存)"
            elif pr is None:
                try:
                    _mp = suite._measure_px(src, W, H)
                except Exception:  # noqa: BLE001
                    _mp = None
                if _mp and float(_mp[2]) < 0.9:
                    pr = float(_mp[1]) - float(_shift)
                    _src_tag = "缩略法"
            if pr is None:
                bad.append("%s 主体量测不可信（PS 主体未缓存，缩略法把整幅当人物）→ 重跑以预热后复查"
                           % (st.get("label") or "").split("（")[0])
                continue
            z = j.get("zone_scale_layers") or []
            k = float(z[0].get("percent_x", 100)) / 100.0 if z else 1.0
            L_after = R - k * (R - L)
            # 2026-11-22（221 视频图2）：收窄到 68% 后文案被推到人物**左侧**，
            # 原来的 L_after - pr 会算成 -568 的假重叠。文案在左时改用「人物左缘 - 文案右缘」。
            # 文案在左还是右：看文案块相对人物中心的位置（不能用 `R < pl` ——
            # 模特贴左边缘时 pl≈0，左文案会被误判成右文案，量出 -800 的假重叠）
            pl = _pl if _pl is not None else suite._person_left_for_text(
                src, W, H, comp.get("shift_x") or 0, master)
            # 2026-11-25：**按文案层自己的高度带**重量裤子右缘（旧口径用全画面最宽处：
            # 臀部/背包把右缘推到 541~608，而标题那一段裤腿只到 411~451 → 四张假红，
            # 也正是它把 68% 缩版逼出来的）。量不到就退回旧值，不让判据因此松动。
            # 逐层量：每个文案层只跟自己那段高度内的裤缘比（整块并集会把下方卖点带进来的
            # 裤腿算到标题头上）。取间隙最小的那一层作为本图结论。
            _pr_band = _L_band = None
            _band_gap = None
            try:
                for (_li, _lt, _lb) in (_layers or []):
                    _pi = _pants_right_in_band(src, W, H, comp.get("shift_x") or 0,
                                               _lt, _lb, _li)
                    if _pi is None:
                        # 窄带（标题那一行）量不出裤子时**退回全画幅裤缘**，
                        # 不能直接跳过 —— 跳过就等于这一行不判，组件/字形压腿会被漏掉。
                        _pi = pr
                    if _pi is None:
                        continue
                    _g = _li - _pi
                    if _band_gap is None or _g < _band_gap:
                        _band_gap, _pr_band, _L_band = _g, _pi, _li
            except Exception:  # noqa: BLE001
                _band_gap = None
            _pr_use = _pr_band if _pr_band is not None else pr
            _L_use = _L_band if _L_band is not None else L_after
            if _src_tag.startswith("验收pec"):
                # 2026-12-01：裤缘走 pec 全列（与 `_ab_check` 同源），逐带量法不再叠加 ——
                # 两套量法叠在一起时宽/窄互相抵消，才会出现「判据绿、图上压住」。
                # 侧别必须分开算：组件在右看「组件左缘 − 裤右缘」，
                # 组件在左看「人左缘 − 组件右缘」，混用会报 −1081 这种假红（主图4/视频图4）。
                _tl2, _ = suite.v2_bounds_left(master, W)
                if _tl2 is not None and _tl2 < 0.40 * W and _pl is not None:
                    # 「组件在左」：间隙 = 人/裤左缘 − **组件墨迹最右缘**（不是 ink 左缘的最大值）
                    _bound_r = _ink_r if _ink_r is not None else R
                    _pr_use, _L_use = _pl, _bound_r
                    gap = float(_pl) - _bound_r
                else:
                    _pr_use, _L_use, gap = pr, L_after, L_after - pr
            elif pl is not None and (R + L) / 2.0 <= (pl + pr) / 2.0:
                gap = pl - R
            elif _band_gap is not None:
                gap = _band_gap
            else:
                gap = L_after - _pr_use
            tag = (st.get("label") or "").split("（")[0]
            notes.append("%s 间隙%.0f" % (tag, gap))
            if gap < GAP_E165:
                bad.append("%s 人物右缘%.0f/文案左缘%.0f/间隙%.0fpx(<%d)%s"
                           % (tag, _pr_use, _L_use, gap, GAP_E165,
                              "（裤子·按文案高度带逐层重测）" if _band_gap is not None
                              else "（来源：%s）" % (_src_tag or "未测量")))
        except Exception as exc:  # noqa: BLE001
            return None, "几何重算失败：%s" % exc
    if _sit_seen:
        notes.append("坐姿素材不测量（E229）：%s" % "、".join(_sit_seen))
    if _top_seen:
        notes.append("上衣 S 系模板不做裤缘量测（E285 豁免）：%s" % "、".join(_top_seen))
    if not notes:
        return None, "计划里没有可校验的套版步"
    return (not bad), ("；".join(notes) + (" ｜ ❌ " + "；".join(bad) if bad else ""))


def title_rows(path):
    """返回标题两行的 (left, right)，用于 E1 对齐校验"""
    im = Image.open(path).convert("L")
    W, H = im.size
    x0, x1 = int(W * 0.66), int(W * 0.99)   # 左侧是照片窗口，避开模特手脚
    y0, y1 = int(H * 0.08), int(H * 0.50)
    px = im.load()
    rows = []
    for y in range(y0, y1):
        n = sum(1 for x in range(x0, x1) if px[x, y] < 110)
        rows.append(n)
    # 连续段
    segs, s = [], None
    for i, n in enumerate(rows):
        if n > 4 and s is None:
            s = i
        elif n <= 4 and s is not None:
            if i - s > 20:
                segs.append((s + y0, i + y0))
            s = None
    if s is not None:
        segs.append((s + y0, y1))
    out = []
    for a, b in segs[:2]:
        # 列投影后按间隙切簇，取最宽的一簇 = 文字块本体
        # （模板标题右侧还有一对引号装饰，直接取 min/max 会把它算进来，需求36 实测右差 64px）
        cols = [x for x in range(x0, x1)
                if sum(1 for y in range(a, b) if px[x, y] < 110) >= 2]
        if not cols:
            continue
        clusters, cur = [], [cols[0]]
        for x in cols[1:]:
            if x - cur[-1] > 25:
                clusters.append(cur)
                cur = [x]
            else:
                cur.append(x)
        clusters.append(cur)
        best = max(clusters, key=lambda c: c[-1] - c[0])
        # 等宽簇要一起算：2 字标题若两字间隙 >25px 会被切成两个单字簇，
        # 只取「最宽一簇」就把整行量成 1 个字（9917 M18「弯刀」实测宽 131 中心 982）。
        # 装饰引号/小标记宽度远小于字宽，仍被 0.5 阈值排除。
        bw = best[-1] - best[0]
        keep = [c for c in clusters if (c[-1] - c[0]) >= 0.5 * bw]
        lo = min(c[0] for c in keep)
        hi = max(c[-1] for c in keep)
        out.append((lo, hi, a, b))
    return out


def master_center_delta(out_dir):
    """成品主图1 对应母版：取 y 最靠上的两个「中文可见层」，返回两行中心差（按成品画布缩放）。

    用途（E99，2026-10-28 需求94·M51）：E1「字数不同 → 比中心」在「大标题 + 小副标」式母版上
    是伪判据 —— M51 是 文案01「舒适纯棉」55pt + 文案02「阔腿显瘦」37.5pt，两行**本身左对齐**
    （母版左缘差 2px），中心天然差 32.5 母版px（成品 48.8px）。判据应比「母版原样」，
    不比「理想居中」。返回 None 表示取不到母版/不足两层 → 仍按原判据。
    """
    try:
        mk = _master_of(out_dir)
        if not mk:
            return None
        sp = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "psrun", "specs", mk + ".json")
        spec = json.load(open(sp, encoding="utf-8"))
        jp = os.path.join(out_dir, "主图1.jpg")
        if not os.path.exists(jp):
            return None
        k = Image.open(jp).size[0] / float((spec.get("canvas") or [0, 0])[0] or 1)
        # E221（2026-11-26 需求10/M73）：必须与 E1 主逻辑用**同一套标题层判定**
        # （中文字面 + 字号 ≥40）。少了字号过滤会把画布上方的小字层当成「标题行」，
        # M73 两行标题左缘本差 77 被算成 3 → E1 误判成「母版左对齐」，
        # 成品一旦把副标题写长（「针织弯刀」）就报左差 48，硬闸误红。
        c = [t for t in (spec.get("texts") or [])
             if t.get("visible") and re.search(r"[\u4e00-\u9fa5]", t.get("text") or "")
             and "说明" not in t["path"]
             and float(t.get("size") or 0) >= 40]
        c.sort(key=lambda t: t["bounds"][1])
        if len(c) < 2:
            return None
        ctr = [(t["bounds"][0] + t["bounds"][2]) / 2.0 * k for t in c[:2]]
        return abs(ctr[0] - ctr[1])
    except Exception:  # noqa: BLE001
        return None


def _master_of(out_dir):
    """成品目录对应的母版名。PSD 已被清理（keep_psd=False）时退回 plan json。

    2026-11-24（197）：出图后删了 PSD，`master_*_delta` 全部返回 None →
    E1 只能按「理想居中」判，M23 这种左对齐错落版式必挂。
    """
    psd = glob.glob(os.path.join(out_dir, "主图1_*_1比1.psd"))
    if psd:
        m = re.match(r"主图1_(.+)_1比1\.psd$", os.path.basename(psd[0]))
        if m:
            return m.group(1)
    style = os.path.basename(str(out_dir).rstrip("/\\"))
    pj = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "psrun", "plans", style + ".json")
    if os.path.exists(pj):
        try:
            return json.load(open(pj, encoding="utf-8")).get("master")
        except Exception:  # noqa: BLE001
            return None
    return None


def master_left_delta(out_dir):
    """母版两行标题**左缘**本身差多少（按成品画布缩放）。

    2026-11-24（197 / M23）：母版是左对齐错落版式（左缘齐、字号不同）。
    「字数不同比中心」会随文案字数变化误报：母版本差 29px，成品换字后变 61px → 判失败。
    母版左缘齐时，成品也只该看左缘。
    """
    try:
        mk = _master_of(out_dir)
        if not mk:
            return None
        sp = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "psrun", "specs", mk + ".json")
        spec = json.load(open(sp, encoding="utf-8"))
        jp = os.path.join(out_dir, "主图1.jpg")
        if not os.path.exists(jp):
            return None
        k = Image.open(jp).size[0] / float((spec.get("canvas") or [0, 0])[0] or 1)
        # E221（2026-11-26 需求10/M73）：必须与 E1 主逻辑用**同一套标题层判定**
        # （中文字面 + 字号 ≥40）。少了字号过滤会把画布上方的小字层当成「标题行」，
        # M73 两行标题左缘本差 77 被算成 3 → E1 误判成「母版左对齐」，
        # 成品一旦把副标题写长（「针织弯刀」）就报左差 48，硬闸误红。
        c = [t for t in (spec.get("texts") or [])
             if t.get("visible") and re.search(r"[\u4e00-\u9fa5]", t.get("text") or "")
             and "说明" not in t["path"]
             and float(t.get("size") or 0) >= 40]
        c.sort(key=lambda t: t["bounds"][1])
        if len(c) < 2:
            return None
        return abs((c[0]["bounds"][0] - c[1]["bounds"][0]) * k)
    except Exception:  # noqa: BLE001
        return None


def master_right_delta(out_dir):
    """E114（2026-10-31 需求107·M14）：母版两行标题**右缘**本身错落多少（按成品画布缩放）。

    M14_1比1 的 标题01 [485..696] / 标题02 [487..684] → 右缘本差 12 母版px（= 18 成品px）。
    成品照抄母版版式时右差必然不是 0，E1「右差 ≤ 4% 字宽」会误报。母版差多少就允许多少。
    返回 None 表示取不到母版/不足两层 → 仍按原判据。
    """
    try:
        mk = _master_of(out_dir)
        if not mk:
            return None
        sp = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "psrun", "specs", mk + ".json")
        spec = json.load(open(sp, encoding="utf-8"))
        jp = os.path.join(out_dir, "主图1.jpg")
        if not os.path.exists(jp):
            return None
        k = Image.open(jp).size[0] / float((spec.get("canvas") or [0, 0])[0] or 1)
        # E221（2026-11-26 需求10/M73）：必须与 E1 主逻辑用**同一套标题层判定**
        # （中文字面 + 字号 ≥40）。少了字号过滤会把画布上方的小字层当成「标题行」，
        # M73 两行标题左缘本差 77 被算成 3 → E1 误判成「母版左对齐」，
        # 成品一旦把副标题写长（「针织弯刀」）就报左差 48，硬闸误红。
        c = [t for t in (spec.get("texts") or [])
             if t.get("visible") and re.search(r"[\u4e00-\u9fa5]", t.get("text") or "")
             and "说明" not in t["path"]
             and float(t.get("size") or 0) >= 40]
        c.sort(key=lambda t: t["bounds"][1])
        if len(c) < 2:
            return None
        return abs(c[0]["bounds"][2] - c[1]["bounds"][2]) * k
    except Exception:  # noqa: BLE001
        return None


def e226_roi_golden():
    """E226：肤色系裤子（卡其/米色/驼色）的 ROI 精量基准（2026-12-02 174/170 事故）。

    事故：`measure_in_roi` 里「剔除手」是**无条件**执行的，而手（hue 0.05–0.09）与
    卡其/米色裤（hue 0.08–0.09）色相几乎重合 → 整条裤子被当手减掉 → `found` 为空 →
    返回 None → 上层判「量不到裤子」→ 位移 0 → 组件压住裤子。
    另：裤色取样原来固定在「ROI 正中 62%–85% 高」，分腿站姿时正中是**地板**。

    判据：`psrun/tests/pants_roi_golden.json` 每条素材，用「人物粗框 ±4%」当 ROI，
    `measure_in_roi` 量到的左右缘必须与基准一致（容差见每条 tol），
    且 `pants_rgb` 的色相与 `expect_skin_toned` 相符（防止把背景当裤色又或者反过来）。
    素材不在本机就跳过该条。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    gp = os.path.join(here, "psrun", "tests", "pants_roi_golden.json")
    if not os.path.exists(gp):
        return None, "缺基准表 psrun/tests/pants_roi_golden.json"
    try:
        data = json.load(open(gp, encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return False, "基准表读不了：%s" % str(exc)[:60]
    try:
        sys.path.insert(0, os.path.join(here, "psrun"))
        import pants_edges  # noqa: E402
    except Exception as exc:  # noqa: BLE001
        return None, "量测模块不可导入：%s" % str(exc)[:50]
    ok, bad, skip = 0, [], 0
    for c in data.get("cases") or []:
        src = str(c.get("src") or "")
        if not src or not os.path.exists(src):
            skip += 1
            continue
        W, H = (c.get("canvas") or [1200, 1200])[:2]
        W, H = int(W), int(H)
        sp = pants_edges.person_span(src, W, H)
        if not sp or not sp.get("confident"):
            bad.append("%s：人物粗框不可信" % c.get("name"))
            continue
        pad = 0.04 * W
        roi = ((float(sp["left"]) - pad) / W, (float(sp["right"]) + pad) / W)
        m = pants_edges.measure_in_roi(src, W, H, roi, shift=0)
        if not m or m.get("left") is None:
            bad.append("%s：ROI 量不出（%s）"
                       % (c.get("name"), ((m or {}).get("reason") or "None")[:34]))
            continue
        if not m.get("confident"):
            bad.append("%s：%s" % (c.get("name"), (m.get("reason") or "低置信")[:40]))
            continue
        tol = float(c.get("tol") or 0.015) * W
        dl = float(m["left"]) - float(c.get("left") or 0)
        dr = float(m["right"]) - float(c.get("right") or 0)
        if abs(dl) > tol or abs(dr) > tol:
            bad.append("%s：量到 %.0f..%.0f，基准 %.0f..%.0f（左%+.0f 右%+.0f）"
                       % (c.get("name"), m["left"], m["right"],
                          c.get("left"), c.get("right"), dl, dr))
            continue
        if "expect_skin_toned" in c:
            _h = pants_edges._hue_of_rgb(m.get("pants_rgb") or [])
            _got = pants_edges._is_skin_hue(_h)
            if bool(_got) != bool(c.get("expect_skin_toned")):
                bad.append("%s：裤色判定肤色系=%s，基准=%s（pants_rgb=%s）"
                           % (c.get("name"), _got, c.get("expect_skin_toned"),
                              m.get("pants_rgb")))
                continue
        ok += 1
    if bad:
        return False, "；".join(bad[:3])
    if not ok:
        return None, "基准素材都不在本机（跳过 %d 条）" % skip
    return True, "%d 条 ROI 精量与基准一致（含卡其/米色 + 深色对照组）" % ok


def check(args):
    d = args.dir
    rep, fail = [], 0

    def add(name, ok, msg):
        nonlocal fail
        if not ok:
            fail += 1
        rep.append((OK if ok else BAD, name, msg))

    sizes = {"主图": (args.size, args.size), "0吊牌": (460, 460), "800白底": (800, 800),
             "800透明": (800, 800)}
    # E253（2026-12-04）：主图2-5 用 SS01–SS09 拼图模板时画布是 **1000×1000**（不是 1200），
    # 从计划里认出这些位，别按主图标准尺寸判红。
    _ss_slots = set()
    try:
        _pl253 = _plan_for(d) or {}
        for _st253 in _pl253.get("steps") or []:
            _m253 = re.match(r"主图(\d)（SS\d+", str(_st253.get("label") or ""))
            if _m253:
                _ss_slots.add(int(_m253.group(1)))
    except Exception:  # noqa: BLE001
        pass
    for n in range(1, 6):
        p = os.path.join(d, "主图%d.jpg" % n)
        if not os.path.exists(p):
            add("E3 主图%d" % n, False, "缺失")
            continue
        im = Image.open(p)
        _ok7 = im.size == (args.size, args.size) or (n in _ss_slots and im.size == (1000, 1000))
        add("E7 主图%d" % n, _ok7, "%s（应 %d×%d%s）"
            % ("×".join(map(str, im.size)), args.size, args.size,
               "；SS 拼图为 1000×1000" if n in _ss_slots else ""))

    for n, sz in (("0吊牌", (460, 460)), ("800白底", (800, 800))):
        p = os.path.join(d, n + ".jpg")
        if not os.path.exists(p):
            add("E7 %s" % n, False, "缺失")
        else:
            im = Image.open(p)
            add("E7 %s" % n, im.size == sz, "×".join(map(str, im.size)))

    p = os.path.join(d, "800透明.png")
    if os.path.exists(p):
        im = Image.open(p)
        add("E7 800透明", im.size == (800, 800) and im.mode == "RGBA", "%s %s" % (im.size, im.mode))

    for n in range(1, 6):
        p = os.path.join(d, "视频图%d.jpg" % n)
        if not os.path.exists(p):
            add("E7 视频图%d" % n, False, "缺失")
        else:
            im = Image.open(p)
            # 视频图4 的 1 色模板画布是 747×1000（2026-10-29 新增），其余一律 750×1000
            ok = im.size == (750, 1000) or (n == 4 and im.size == (747, 1000))
            add("E7 视频图%d" % n, ok, "×".join(map(str, im.size)))

    p = os.path.join(d, "长图.jpg")
    if os.path.exists(p):
        im = Image.open(p)
        add("E7 长图", im.size == (800, 1200), "×".join(map(str, im.size)))

    # E1 标题对齐
    p = os.path.join(d, "主图1.jpg")
    if os.path.exists(p):
        # 上衣（主图1_S0x_*.psd）：标题在左侧、右侧整幅是模特照片，E1 的「右侧 66%–99% 扫深色行」
        # 会把模特衣服当成标题行（832 实测报 46px 错位）。上衣标题版式 S01–S07 各不相同，
        # 行对齐判据不适用 → 跳过，字号由 `_top_en_check.py` 逐层核对（E135）。
        _isf = None
        for _f in os.listdir(d):
            if _f.startswith("主图1_S0") and _f.endswith("_1比1.psd"):
                _isf = _f
                break
        if _isf:
            print("⏭️  E1 标题左右对齐           跳过：上衣模板 %s（标题版式各异，改看 _top_en_check 字号闸）"
                  % _isf.split("_")[1])
            rows = []
        else:
            rows = title_rows(p)
        _stagger_skip = False
        # 母版两行标题本身错落（上层左移 >6 母版px，如 M32 软糯/羊毛）→「左右对齐」判据不适用，
        # 成品必须照样错落，强行对齐反而是错。与 M02「四字错落」同处理：跳过。
        if len(rows) >= 2:
            try:
                import glob as _g
                import json as _j
                _psd = _g.glob(os.path.join(d, "主图1_*_1比1.psd"))
                if _psd:
                    _mm = re.match(r"主图1_(.+)_1比1\.psd$", os.path.basename(_psd[0]))
                    _m = _mm.group(1) if _mm else ""
                    _base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "psrun", "specs")
                    _sp = os.path.join(_base, _m + ".json")
                    if not os.path.exists(_sp):
                        # 上衣：spec 一律 T_ 前缀，且存在**项目**目录（ps/specs），不在运行时 specs
                        _tdir = appconfig.path("paths.specs", _base)
                        for _cand in ("T_%s_1比1.json" % _m, "T_%s.json" % _m):
                            for _dd in (_base, _tdir):
                                _try = os.path.join(_dd, _cand)
                                if os.path.exists(_try):
                                    _sp = _try
                                    break
                            if os.path.exists(_sp):
                                break
                    _spec = _j.load(open(_sp, encoding="utf-8"))
                    _c = [t for t in _spec["texts"]
                          if re.search(r"[\u4e00-\u9fa5]", t.get("text") or "")
                          and float(t.get("size") or 0) >= 40 and "说明" not in t["path"]]
                    _c.sort(key=lambda t: t["bounds"][1])
                    if len(_c) >= 2 and abs(_c[0]["bounds"][0] - _c[1]["bounds"][0]) > 6:
                        print("⏭️  E1 标题左右对齐           跳过：母版本身就是错落排布（%s 两行左缘差 %.0fpx），无对齐判据"
                              % (_m, abs(_c[0]["bounds"][0] - _c[1]["bounds"][0])))
                        rows = []
                        _stagger_skip = True
            except Exception:  # noqa: BLE001
                pass
        if len(rows) >= 2:
            (l1, r1, t1, b1), (l2, r2, t2, b2) = rows[0], rows[1]
            # E58（2026-10-22 需求44 误报）：E1 的行分簇会把 2 字标题量成 1 个字 →
            # 这里先判「竖排两列」与「母版本身错落」，两种情况都不套行对齐判据。
            # 竖排两列母版（M12 一类：每层一个字、两列并排）：两行的 x 区间完全不重叠，
            # 「左右边缘对齐」判据不适用；改为校验两列不粘连（E22）
            if r1 < l2 - 2 or r2 < l1 - 2:
                gap = (l2 - r1) if r1 < l2 else (l1 - r2)
                add("E1 标题左右对齐", gap >= GAP_E1_COL,
                    "竖排两列（错落版式，无行对齐判据）列间距 %dpx ｜ 列1 [%d,%d] 列2 [%d,%d]"
                    % (gap, l1, r1, l2, r2))
                rows = []
            if rows:
                dl, dr = abs(l1 - l2), abs(r1 - r2)
                w1, w2 = r1 - l1, r2 - l2
                wmax = max(w1, w2)
                if abs(w1 - w2) <= max(6, 0.06 * wmax):
                    # 同字数：左右边缘都要齐（右侧允许 4% 字宽差 —— 「厚」比「绒」天然宽几像素）
                    dtol = max(3, 0.04 * wmax)
                    _mdr = master_right_delta(d)
                    _note = ""
                    if _mdr is not None and _mdr > dtol:
                        dtol = _mdr + 2
                        _note = "（母版右缘本差 %.0fpx，按母版放行 E114）" % _mdr
                    add("E1 标题左右对齐", dl <= 3 and dr <= dtol,
                        "同字数 左差 %d / 右差 %d（右容差 %.1f＝字形宽差）｜ 行1 [%d,%d] 行2 [%d,%d]%s"
                        % (dl, dr, dtol, l1, r1, l2, r2, _note))
                else:
                    # 字数不同（如 2 字对 3 字）：边缘天然不等，比中心
                    # 2026-11-24（197 / M23）：母版左缘齐（左对齐错落版式）时，中心差随文案
                    # 字数天然变化（29→61px），按中心判会误报 → 直接比左缘。
                    _ml = master_left_delta(d)
                    if _ml is not None and _ml > 20:
                        # 母版两行左缘本差很大 = 错落版式（M23 43.5px），没有「对齐」判据
                        print("⏭️  E1 标题左右对齐           跳过：母版错落排布（两行左缘本差 %.0fpx），无对齐判据"
                              % _ml)
                    elif _ml is not None and _ml <= 3:
                        add("E1 标题左右对齐", dl <= 3,
                            "母版左对齐（左缘本差 %.0fpx）→ 比左缘 差 %d（容差 3）｜ 行1 [%d,%d] 行2 [%d,%d]"
                            % (_ml, dl, l1, r1, l2, r2))
                    else:
                        c1, c2 = (l1 + r1) / 2.0, (l2 + r2) / 2.0
                        hmax = max(b1 - t1, b2 - t2)
                        tol = max(6, 0.25 * hmax)      # CJK 字面左留白可差 ~1/4 字宽
                        # E99（2026-10-28 需求94·M51）：母版本身「大标题 + 小副标」左对齐时
                        # 两行中心天然差很多；成品与母版一致就放行，不按理想居中判。
                        _md = master_center_delta(d)
                        if _md is not None and abs(abs(c1 - c2) - _md) <= 3:
                            print("⏭️  E1 标题左右对齐           跳过：成品与母版一致（母版两行中心本差 %.1fpx / 成品 %.1fpx，版式为左对齐）"
                                  % (_md, abs(c1 - c2)))
                        else:
                            add("E1 标题左右对齐", abs(c1 - c2) <= tol,
                                "字数不同比中心 差 %.1fpx（容差 %.1f）｜ 行1 宽%d 中心%.1f / 行2 宽%d 中心%.1f"
                                % (abs(c1 - c2), tol, w1, c1, w2, c2))
        else:
            # M02 这类母版是「四字错落排布」（加/绒/加/厚 各自独立定位），没有"两行"可比，
            # 判据不适用 → 跳过而非判失败（否则每次都会被误报）
            if not _stagger_skip:
                print("⏭️  E1 标题左右对齐           跳过：识别到 %d 行（该母版为错落排布，无两行对齐判据）"
                      % len(rows))

    # E15.2 视频图3：右侧卡片不得压住裤腿（间隙 ≥15px）
    # 卡片/标题左缘与纵向覆盖范围随模板不同（2026-10-26 起视频图3 有 M01/M02/M03 三套，
    # 由飞书「视频图3模板」指定）。模板从 plans/<款号>.json 的 v3tpl 读，读不到按 M03。
    v3p = os.path.join(d, "视频图3.jpg")      # 注意别用 p：后面 E2 参考项还要用主图1 的 p
    # 2026-11-22：上衣系列 S01/S02 模板没有右侧卡片（照片进中间固定窗口），这条判据不适用
    _v3_tpl = _v3_tpl_for(d)
    if os.path.exists(v3p) and not str(_v3_tpl):
        print("⏭️  E15.2 视频图3 卡片间隙      跳过：视频图3 跟随主图3 模板（3:4 衍生，无卡片）")
    elif os.path.exists(v3p) and str(_v3_tpl).upper() not in ("M01", "M02", "M03", "S01", "S02"):
        # 2026-12-03 厅长：视频图3 也能自选任意模板 → 走它的 3:4，没有卡片，判据不适用
        print("⏭️  E15.2 视频图3 卡片间隙      跳过：视频图3 用自选模板 %s 的 3:4（无卡片）" % _v3_tpl)
    elif os.path.exists(v3p) and str(_v3_tpl).upper().startswith("S"):
        print("⏭️  E15.2 视频图3 卡片间隙      跳过：上衣模板 %s 没有右侧卡片" % _v3_tpl)
    elif os.path.exists(v3p):
        try:
            import numpy as np
            # (左缘, 扫描起始y, 扫描结束y)
            #   M03 = 原视频图3模板：外框 468..720 / 230..650 → 只扫到 651，避免底部深色地面误判
            #   M01 新模板：白色腿型卡片 481..685 / 444..757，标题底板 570..677
            #   M02 新模板：主标题 443..706 / 252..315，卖点胶囊 465..708 / 515..738
            CARD_GEOM = {"M03": (468, 240, 651), "M01": (481, 245, 757), "M02": (443, 252, 738)}
            CARD_LEFT, Y0, Y1 = CARD_GEOM.get(_v3_tpl_for(d), CARD_GEOM["M03"])
            a = np.asarray(Image.open(v3p).convert("RGB")).astype(int)
            lum = a.mean(2)
            # 2026-10-27 需求92（2035）：素材是**深色背景**（墙 L≈79），旧判据「L<150 = 人物」
            # 把整面墙都算成人物 → 恒量到 467（卡片边框前最后 1 列）、间隙永远 1px 的**误报**。
            # 改为先取「卡片左侧 10 列的列中位」当墙面基准：
            #   墙亮（≥150）→ 沿用「比墙暗 150」；墙暗（<150）→ 用「与墙差 >25」。
            # 扫描范围也收紧到 CARD_LEFT-4（避开卡片自己的左边框与抗锯齿）。
            band = lum[Y0:Y1, :CARD_LEFT - 3]
            colmed = np.median(band, 0)
            # 墙面基准取**亮的那一档**（90 分位），不取「最后 10 列中位」：
            # 109/1291 那次裤子一直铺到卡片边上，最后 10 列本身就是裤子（L≈50），
            # 用它当墙基准 → 判据整个反过来，把裤子当成背景、量出「右缘 198 / 间隙 245 ✅」，
            # 成品上裤腿明明压在标题上却判通过。柱状统计里墙总是最亮的主体，90 分位稳。
            wall_med = float(np.percentile(colmed, 90))
            dcol = np.abs(np.diff(colmed))
            if wall_med < 150:
                idx = np.where(np.abs(colmed - wall_med) > 25)[0]
            else:
                idx = np.where(colmed < 150)[0]
            right = int(idx.max()) if len(idx) else 0
            if right == 0:
                print("⏭️  E15.2 视频图3 卡片间隙      跳过：量不出人物边缘")
            else:
                gap = CARD_LEFT - right
                # E124（2026-11-03 需求116·26606）：户外场景「上天空亮、下路面暗」垂直亮度差大，
                # wall_med 取 90 分位拿到最亮的天空 → 走「<150 全判人物」，把底部深色路面当成裤腿，
                # 量出「右缘 477 / 间隙 4px」误报（目检成品人物根本没压卡片）。
                # 只在旧判据判「间隙 <15」时才做复核：右侧 60px 内无 >8 的列间突变 = 右侧是
                # 平滑渐变背景、无主体贴边 → 放行；有突变 = 人物真贴边，维持失败。
                mx = int(dcol[-60:].max() if len(dcol) >= 60 else dcol.max())
                if gap < GAP_E152 and mx <= 8:
                    print("✅ E15.2 视频图3 卡片间隙          旧判间隙 %dpx，右侧为渐变背景无主体贴边（E124）"
                          % gap)
                else:
                    add("E15.2 视频图3 卡片间隙", gap >= GAP_E152,
                        "卡片左缘 %d(模板 %s) / 人物右缘 %d / 间隙 %dpx（要求 ≥%d）"
                        % (CARD_LEFT, _v3_tpl_for(d), right, gap, GAP_E152))
        except Exception as exc:  # noqa: BLE001
            print("⏭️  E15.2 视频图3 卡片间隙      跳过：%s" % exc)

    # E170（2026-11-23）：主图N 选了模板 → 视频图N 必须用同一个模板的 3:4 衍生版
    _ok170, _msg170 = e170_video_follow(d)
    if _ok170 is None:
        print("⏭️  E170 视频图跟随主图        跳过：%s" % _msg170)
    else:
        add("E170 视频图跟随主图", _ok170, _msg170)

    # E165 文字不压主体（独立几何重算，防止位移被夹取后静默交付压字图）
    _ok165, _msg165 = e165_text_zone(d)
    if _ok165 is None:
        print("⏭️  E165 文字不压主体       跳过：%s" % _msg165)
    else:
        add("E165 文字不压主体", _ok165, _msg165)

    # E164 真实格式 = 扩展名
    _ok164, _msg164 = e164_real_format(d)
    if _ok164 is None:
        print("⏭️  E164 真实格式              跳过：%s" % _msg164)
    else:
        add("E164 交付件真实格式", _ok164, _msg164)

    # E178 白底图四角必须白
    _ok178, _msg178 = e178_white_bg(d)
    if _ok178 is None:
        print("⏭️  E178 白底四角              跳过：%s" % _msg178)
    else:
        add("E178 800白底四角为白", _ok178, _msg178)

    # E92 + E207 视频图2 火焰（按路线：自己模板=全关 / 跟随主图2=与主图2 一致）
    _ok92, _msg92 = e92_video2_flame(d)
    if _ok92 is None:
        print("⏭️  E92 视频图2 火焰           跳过：%s" % _msg92)
    else:
        add("E92 视频图2 火焰（按路线）", _ok92, _msg92)

    # E207 视频图2 路线（主图2 空→自己的模板 / 主图2 有模板→跟随主图2 的 3:4）
    _ok207, _msg207 = e207_video2_route(d)
    if _ok207 is None:
        print("⏭️  E207 视频图2 路线          跳过：%s" % _msg207)
    else:
        add("E207 视频图2 路线", _ok207, _msg207)

    # E208 原图入册层 01T 的位移必须等于计划位移（800→1200 时曾被多乘 K=1.5）
    _ok208, _msg208 = e208_hero_original_shift(d)
    if _ok208 is None:
        print("⏭️  E208 原图入册位移         跳过：%s" % _msg208)
    else:
        add("E208 原图入册位移/外框", _ok208, _msg208)

    # E209 A/B 收口（每张都算过/记录过；skip 必须有原因；shift 不许漂移）
    _ok209, _msg209 = e209_ab_closure(d)
    if _ok209 is None:
        print("⏭️  E209 A/B 收口              跳过：%s" % _msg209)
    else:
        add("E209 A/B 收口", _ok209, _msg209)

    # E199 批量禁止弹模态框（静态断言 ps_com 的 displayDialogs 注入）
    _ok199, _msg199 = e199_no_dialog(d)
    if _ok199 is None:
        print("⏭️  E199 批量无模态框          跳过：%s" % _msg199)
    else:
        add("E199 批量无模态框", _ok199, _msg199)

    # E193 主图2-5 直出按高铺满（静态 + 纯白行/列=0）
    _ok193, _msg193 = e193_plain_fit(d)
    if _ok193 is None:
        print("⏭️  E193 直出按高铺满          跳过：%s" % _msg193)
    else:
        add("E193 直出按高铺满", _ok193, _msg193)

    # E211 需求级「小字」覆盖必须落到成品（A2 方案）
    _ok211, _msg211 = e211_small_texts_applied(d)
    if _ok211 is None:
        print("⏭️  E211 小字覆盖生效          跳过：%s" % _msg211)
    else:
        add("E211 小字覆盖生效", _ok211, _msg211)

    # E188 SKU 火焰显隐
    _ok188, _msg188 = e188_sku_flame(d)
    if _ok188 is None:
        print("⏭️  E188 SKU 火焰显隐          跳过：%s" % _msg188)
    else:
        add("E188 SKU 火焰显隐", _ok188, _msg188)

    # E272 每张交付图都要有 PSD（2026-12-08 厅长：所有 PSD 都要保存）
    _ok272, _msg272 = e272_psd_delivery(d)
    if _ok272 is None:
        print("⏭️  E272 交付 PSD 齐全          跳过：%s" % _msg272)
    else:
        add("E272 交付 PSD 齐全", _ok272, _msg272)

    # E220 透明底素材不是颜色（2026-11-26 需求6：SKU 多了张「透明」色卡）
    _ok220, _msg220 = e220_sku_no_alpha(d)
    if _ok220 is None:
        print("⏭️  E220 透明图不入 SKU        跳过：%s" % _msg220)
    else:
        add("E220 透明图不入 SKU", _ok220, _msg220)

    # E224 面料成分分段（2026-11-26 需求1/11：常规与加绒粘成一行）
    _ok224, _msg224 = e224_fabric_sections(d)
    if _ok224 is None:
        print("⏭️  E224 面料成分分段          跳过：%s" % _msg224)
    else:
        add("E224 面料成分分段", _ok224, _msg224)

    # E206 量测纪律（只量裤子 / 每次重算 / 手不算）
    _ok206, _msg206 = e206_measure_policy(
        d, strict=not getattr(args, "allow_fallback_measure", False))
    if _ok206 is None:
        print("⏭️  E206 量测纪律           跳过：%s" % _msg206)
    else:
        add("E206 量测纪律（只量裤子·每次重算）", _ok206, _msg206)

    # E214 裤缘基准回归（含手提包/卷边/影子样张，防「把包边当裤边」）
    _ok214, _msg214 = e214_pants_golden(d)
    if _ok214 is None:
        print("⏭️  E214 裤缘基准             跳过：%s" % _msg214)
    else:
        add("E214 裤缘基准（防包边当裤边）", _ok214, _msg214)

    # E216 先测量再计算（整套 / 单张重出都要本轮重量）
    _ok216, _msg216 = e216_measure_first(d)
    if _ok216 is None:
        print("⏭️  E216 先测量再计算           跳过：%s" % _msg216)
    else:
        add("E216 先测量再计算", _ok216, _msg216)

    # E218 居中先验量测 + 不出画钳制（2026-11-26）
    _ok218, _msg218 = e218_person_prior(d)
    if _ok218 is None:
        print("⏭️  E218 居中先验/不出画        跳过：%s" % _msg218)
    else:
        add("E218 居中先验·不出画", _ok218, _msg218)
    _ok219, _msg219 = e219_person_golden()
    if _ok219 is None:
        print("⏭️  E219 居中先验基准          跳过：%s" % _msg219)
    else:
        add("E219 居中先验基准", _ok219, _msg219)

    # E226 肤色系裤子（卡其/米色）的 ROI 精量基准（2026-12-02 174/170 事故）
    _ok226, _msg226 = e226_roi_golden()
    if _ok226 is None:
        print("⏭️  E226 肤色系裤子精量        跳过：%s" % _msg226)
    else:
        add("E226 肤色系裤子精量（别把手当裤子）", _ok226, _msg226)

    # E217 M69 空模板：只替换层「2」+ 火焰按需（2026-11-26 厅长）
    _ok217, _msg217 = e217_m69_bottom(d)
    if _ok217 is None:
        print("⏭️  E217 M69 空模板底图         跳过：%s" % _msg217)
    else:
        add("E217 M69 空模板只换层2", _ok217, _msg217)

    # E255 上衣空模板 S18：原图入册（2026-12-04 厅长「上衣空模板是 S18」）
    _ok255, _msg255 = e255_top_blank(d)
    if _ok255 is None:
        print("⏭️  E255 上衣空模板 S18          跳过：%s" % _msg255)
    else:
        add("E255 上衣空模板 S18 原图入册", _ok255, _msg255)

    # E215 人工位移落账（工单里人工填的「主体左右移 N px」必须写回计划）
    _ok215, _msg215 = e215_manual_shift(d)
    if _ok215 is None:
        print("⏭️  E215 人工位移落账           跳过：%s" % _msg215)
    else:
        add("E215 人工位移落账", _ok215, _msg215)

    # E168 框与小图对齐（防止「只缩框、不缩图」导致小图出血）
    _ok168, _msg168 = e168_frame_inset(d)
    if _ok168 is None:
        print("⏭️  E168 框与小图对齐           跳过：%s" % _msg168)
    else:
        add("E168 框与小图对齐", _ok168, _msg168)

    # 先读计划里的「视频图跟随」：视频图4 跟随主图4 时，与主图4 共用同一张素材是 E203 的规定动作
    _FOLLOW = {}
    try:
        for _f in glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        "psrun", "plans", "*.json")):
            _d = json.load(open(_f, encoding="utf-8"))
            if os.path.basename(str(_d.get("out") or "")).rstrip("/\\") == os.path.basename(d.rstrip("/\\")):
                _FOLLOW = _d.get("video_follow") or {}
                break
    except Exception:  # noqa: BLE001
        _FOLLOW = {}

    # E2 素材分配：同一张素材不得同时用于「套大图的图」和「视频图2/3」
    if args.jobs:
        pat = os.path.join(os.path.dirname(os.path.abspath(__file__)), "psrun", "jobs",
                           args.jobs + "*.json")
        BIG = ("主图1", "视频图1", "长图")
        use = {}
        for f in sorted(glob.glob(pat)):
            j = json.load(open(f, encoding="utf-8"))
            sp = (j.get("composite") or {}).get("src", "")
            src = os.path.abspath(sp).lower() if sp else ""
            out = os.path.basename(j.get("out_jpg", ""))
            if src:
                use.setdefault(src, []).append(out)
        bad = []
        for src, outs in use.items():
            outs = list(dict.fromkeys(outs))          # 同一产出可能被多个 job 文件记录
            if len(outs) < 2:
                continue
            # E2 的本意只有一条：**「已选」只能用在一张图上**（主图1 / 视频图1 / 长图 三个比例）。
            # 没沾到「已选」的组合不属于 E2 管，直接跳过，否则会把后来定的口径自己判红：
            #   · 主图4 + 视频图4：E203（2026-11-25）明确要求"素材就是主图4 那张"
            #   · 主图2/3 + 视频图2/3：2026-11-23 起视频图N 跟随主图N，同一张素材是规定动作
            if not any(any(k in o for k in BIG) for o in outs):
                continue
            extra = [o for o in outs if not any(k in o for k in BIG)]
            if extra:
                bad.append("%s 同时用于 %s" % (os.path.basename(src), "、".join(outs)))
        detail = ("越界：" + "；".join(bad)) if bad else (
            "；".join("%s→%s" % (os.path.basename(k), "+".join(v)) for k, v in use.items() if len(v) > 1) or "各图素材互不重复")
        add("E2 大图不复用于视频图2/3", not bad, detail)

    # E203（2026-11-25 厅长）：主图4 选了模板 → 视频图4 = 主图4 的 3:4 版，**单张**，
    # 素材必须就是 主图素材/主图4.jpg（不许用 SKU 素材、不许做多格拼图）。
    # 主图4 没选模板 → 视频图4 仍走多格拼图（E32），本项跳过。
    for _slot, _code in ((4, "E203"), (5, "E204")):
        if str(_slot) not in _FOLLOW:
            continue
        _vjob = None
        for _f in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                "psrun", "jobs", "*视频图%d*.json" % _slot))):
            _vjob = json.load(open(_f, encoding="utf-8"))
            break
        _mjob = None
        for _f in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                "psrun", "jobs", "*主图%d*.json" % _slot))):
            _mjob = json.load(open(_f, encoding="utf-8"))
            break
        _vsrc = os.path.basename(str(((_vjob or {}).get("composite") or {}).get("src") or "")).lower()
        _msrc = os.path.basename(str(((_mjob or {}).get("composite") or {}).get("src") or "")).lower()
        _fp = os.path.join(d, "视频图%d.jpg" % _slot)
        _msg = []
        _ok = True
        # 1) 素材必须是主图N 那张（两者 src 同名）
        if not _vsrc:
            _ok = False
            _msg.append("找不到视频图%d 的 job（composite.src 为空）" % _slot)
        else:
            if _vsrc != _msrc:
                _ok = False
            _msg.append("视频图%d 素材=%s / 主图%d 素材=%s" % (_slot, _vsrc, _slot, _msrc))
        _vpath = str(((_vjob or {}).get("composite") or {}).get("src") or "")
        if "SKU素材" in _vpath or "SKU图素材" in _vpath:
            _ok = False
            _msg.append("用了 SKU 素材")
        if _slot == 5 and "视频图5 (" in _vpath:
            _ok = False
            _msg.append("用了视频图5 四格细节素材")
        # 2) 尺寸必须是 750×1000，且是单张（不是拼图）
        if not os.path.exists(_fp):
            _ok = False
            _msg.append("缺 视频图%d.jpg" % _slot)
        else:
            _im = Image.open(_fp)
            if tuple(_im.size) != (750, 1000):
                _ok = False
                _msg.append("尺寸 %dx%d ≠ 750x1000" % _im.size)
        _name = ("E203 视频图4=主图4 的 3:4（同素材单张）" if _slot == 4
                 else "E204 视频图5=主图5 的 3:4（同素材单张）")
        add(_name, _ok, "；".join(_msg) or "同素材、单张")

    # 参考：视频图2/3 与主图1 的整图相似度（不能只比左半幅 —— 版式都把人物放左侧，
    # 左半幅常常只拍到墙和裤腿边缘，会误报"复用同一张大图"）
    if os.path.exists(p):
        base = Image.open(p).convert("RGB").resize((300, 400), Image.LANCZOS)
        for n in ("视频图2", "视频图3"):
            q = os.path.join(d, n + ".jpg")
            if not os.path.exists(q):
                continue
            o = Image.open(q).convert("RGB").resize((300, 400), Image.LANCZOS)
            diff = sum(ImageStat.Stat(ImageChops.difference(base, o)).mean) / 3.0
            add("参考 %s 与主图1 差异" % n, diff > 5.0,
                "%.1f（≤5 疑似复用同一张大图）" % diff)

    print("=" * 78)
    for flag, name, msg in rep:
        print("%s %-24s %s" % (flag, name, msg))
    print("=" * 78)
    print("结论：%s（%d 项不通过）" % ("全部通过，可交付" if fail == 0 else "有项目未通过，禁止交付", fail))
    return fail


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--size", type=int, default=1200)
    ap.add_argument("--jobs", default="")
    ap.add_argument("--allow-fallback-measure", action="store_true",
                    help="E206：允许「裤子量测不可信→旧法兜底」的图通过（默认判红，需人工复核）")
    sys.exit(1 if check(ap.parse_args()) else 0)
