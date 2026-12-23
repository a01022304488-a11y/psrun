# -*- coding: utf-8 -*-
"""固定版式套版（fixed layout）

只做四件事：换主商品、换小图、填文字、切火焰。
除主商品按测量结果位移外，任何图层的位置都不许变；出图后校验坐标。

与 suite.py 的关系：suite 是「自适应版式」（量测 + A/B 对中 + 钳制 + 缺料兜底），
本脚本是「固定版式」——母版位置即最终位置，素材必须自己适配。

用法：
  python fixed_suite.py --hero <图> --aux1 <图> --aux2 <图> \
      --title "纯棉舒适" --copy "不挑身材显高显瘦" --flame 2 \
      --out <输出目录> [--master M01] [--save-psd]
"""
import sys, os, json, argparse, time
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RUN = r"C:/Users/Administrator/WorkBuddy/2026-11-24-14-53-10/psrun/07_运行区"
sys.path.insert(0, os.path.join(RUN, "ps-bridge", "src"))
sys.path.insert(0, os.path.join(RUN, "psrun"))

from PIL import Image, ImageOps
from ps_com import PSCom
import pipeline as _pl

SPEC_DIR = os.path.join(RUN, "psrun", "specs")
MASTER_DIR = r"E:/ceshi/psd/psd母版/主图1"

# 母版名 → 文件 / 交付宽度 / 火焰组前缀
MASTERS = {
    "M01": {"file": "M01_1比1.psd", "deliver": 1200, "flame": "9%d_火焰加绒_%d"},
    "M01_3比4": {"file": "M01_3比4.psd", "deliver": 750, "flame": "9%d_火焰加绒_%d"},
    "M01_2比3": {"file": "M01_2比3.psd", "deliver": 800, "flame": "9%d_火焰加绒_%d"},
}

TITLE_SLOTS = 4
COPY_SLOTS = 8


def load_spec(master):
    with open(os.path.join(SPEC_DIR, master + ".json"), encoding="utf-8", errors="replace") as fh:
        return json.load(fh)


def find_layer(spec, name):
    for t in spec.get("layers") or []:
        if t["path"].split("/")[-1] == name or t["path"] == name:
            return t
    return None


def box_of(spec, name):
    t = find_layer(spec, name)
    if not t:
        raise KeyError("spec 里找不到图层：%s" % name)
    return [float(v) for v in t["bounds"]]


def so_canvas(spec, name):
    """智能对象内嵌画布尺寸（母版尺度）。"""
    for r in spec.get("smart_objects") or []:
        if r["path"].split("/")[-1] == name or r["path"] == name:
            s = str(r.get("soCanvas") or "")
            if "x" in s:
                w, h = s.split("x")
                return int(w), int(h)
            b = r.get("bounds") or [0, 0, 0, 0]
            return int(round(b[2] - b[0])), int(round(b[3] - b[1]))
    raise KeyError("spec 里找不到智能对象：%s" % name)


def cover_crop(src, tw, th, anchor_x=None):
    """等比 cover 裁到 tw×th；anchor_x=0..1 指定横向锚点（None=几何中心）。"""
    im = ImageOps.exif_transpose(Image.open(src))
    im = im.convert("RGB") if im.mode not in ("RGB", "RGBA") else im
    sw, sh = im.size
    k = max(tw / float(sw), th / float(sh))
    nw, nh = int(round(sw * k)), int(round(sh * k))
    im = im.resize((nw, nh), Image.LANCZOS)
    ax = 0.5 if anchor_x is None else max(0.0, min(1.0, anchor_x))
    x0 = int(round((nw - tw) * ax))
    y0 = int(round((nh - th) / 2.0))
    return im.crop((x0, y0, x0 + tw, y0 + th))


def save_tmp(im, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if im.mode == "RGBA":
        im.save(path, "PNG")
        return path
    im.save(path, "JPEG", quality=98, subsampling=0)
    return path



def _median_smooth_col(col, win=5):
    """对 1px 宽的取样列沿纵向做中值平滑，压掉楼梯/柜体的硬边。"""
    import numpy as np
    a = np.asarray(col.convert("RGB"))
    h = a.shape[0]
    pad = win // 2
    padded = np.pad(a, ((pad, pad), (0, 0), (0, 0)), mode="edge")
    stack = np.stack([padded[i:i + h] for i in range(win)], axis=0)
    return Image.fromarray(np.median(stack, axis=0).astype("uint8"))


def shift_with_pad(im, dx, W, H):
    """位移 + 缺口补边（2026-11-27 厅长口径：酒店背景用最右一列横向拉伸）。

    补边前先对取样列做纵向中值平滑（5px 窗），压掉楼梯/柜体硬边，
    拉伸后的横向条纹会淡很多；口径不变。
    """
    a = int(round(abs(dx)))
    if a < 1:
        return im
    a = min(a, W // 3)
    if dx < 0:
        core = im.crop((a, 0, W, H))
        strip = _median_smooth_col(core.crop((core.width - 1, 0, core.width, H)))
        strip = strip.resize((a, H), Image.BILINEAR)
        out = Image.new(im.mode, (W, H))
        out.paste(core, (0, 0))
        out.paste(strip, (W - a, 0))
    else:
        core = im.crop((0, 0, W - a, H))
        strip = _median_smooth_col(core.crop((0, 0, 1, H)))
        strip = strip.resize((a, H), Image.BILINEAR)
        out = Image.new(im.mode, (W, H))
        out.paste(strip, (0, 0))
        out.paste(core, (a, 0))
    return out


def fill_slots(ps, prefix, count, text, connector=None):
    """按字数从 01 往后填，超出截断，剩余隐藏。"""
    chars = [c for c in str(text or "") if not c.isspace()]
    done = []
    for i in range(count):
        name = "%s-%02d" % (prefix, i + 1)
        ps.set_visible(name, True)
        if i < len(chars):
            ps.set_text(name, text=chars[i])
            done.append(chars[i])
        else:
            ps.set_visible(name, False)
    return "".join(done)


def set_flame(ps, n, pattern):
    """n=0 全关；n=1..4 只开第 n 套。"""
    for i in range(1, 5):
        ps.set_visible(pattern % (i - 1, i), bool(n) and i == int(n))


POS_JSX = """(function(){
var d=app.activeDocument,o=[];
function w(g,pre){for(var i=0;i<g.layers.length;i++){var l=g.layers[i];
var p=pre?pre+'/'+l.name:l.name;
if(l.typename==='LayerSet'){w(l,p);}
else if(l.kind===LayerKind.TEXT){try{var t=l.textItem;
o.push(p+'@'+t.position[0].as('px')+','+t.position[1].as('px'));}catch(e){o.push(p+'@');}}}}
w(d,'');return o.join('|');})()"""


def text_positions(ps):
    """所有文字层的排版原点（不受换字影响，这才是「位置」的真身）。"""
    raw = ps.run_jsx(POS_JSX)["result"]
    out = {}
    for part in raw.split("|"):
        if "@" not in part:
            continue
        nm, bb = part.rsplit("@", 1)
        if bb:
            out[nm] = [float(v) for v in bb.split(",")]
    return out


def diff_positions(before, after, tol=1.0):
    bad = []
    for nm, (x, y) in before.items():
        if nm not in after:
            bad.append((nm, "missing"))
            continue
        nx, ny = after[nm]
        if abs(nx - x) > tol or abs(ny - y) > tol:
            bad.append((nm, "(%.1f,%.1f) -> (%.1f,%.1f)" % (x, y, nx, ny)))
    return bad


def assert_geometry(ps, spec, allow=("M01大图素材",)):
    """除主商品外，任何层（含子层）的 bounds 变化超过 2px 就报错。

    2026-11-27：原来跳过带 "/" 的路径，导致标题/文案/连接符/小图素材全都没被校验。
    改用完整路径做 key。
    """
    bad = []
    raw = ps.run_jsx(
        "(function(){var d=app.activeDocument,o=[];"
        "function w(g,pre){for(var i=0;i<g.layers.length;i++){var l=g.layers[i];"
        "var p=pre?pre+'/'+l.name:l.name;"
        "if(l.typename==='LayerSet'){w(l,p);}"
        "else{try{var b=l.bounds;o.push(p+'@'+b[0].as('px')+','+b[1].as('px')+','+b[2].as('px')+','+b[3].as('px'));}"
        "catch(e){o.push(p+'@');}}}}"
        "w(d,'');return o.join('|');})()")["result"]
    cur = {}
    for part in raw.split("|"):
        if "@" not in part:
            continue
        nm, bb = part.rsplit("@", 1)
        if bb:
            cur[nm] = [float(v) for v in bb.split(",")]
    for t in spec.get("layers") or []:
        path = t["path"]
        nm = path.split("/")[-1]
        if nm in allow:
            continue
        if str(t.get("kind")) in ("None", "undefined", "SET", ""):
            continue          # 图层组不参与坐标校验（组的 bounds 随子层变化）
        if path not in cur or not cur[path]:
            bad.append((path, "missing"))
            continue
        old = [float(v) for v in t["bounds"]]
        new = cur[path]
        # 文字层换字后宽度会变（「纯」106px、「莫」98px），只校验左上锚点。
        # 其它层（素材/边框）四个边都必须不动。
        if str(t.get("kind")) == "TEXT":
            continue          # 文字换字后墨迹边界会变，位置改由 position 校验
        if max(abs(old[i] - new[i]) for i in range(4)) > 2.0:
            bad.append((path, "%s -> %s" % ([round(v) for v in old], [round(v) for v in new])))
    return bad


def component_left(spec, K, skip=("M01大图素材",)):
    """所有可见组件的最左缘（交付尺度）。组件在右时 A/B 的基准。"""
    best = None
    cw = float(spec["canvas"][0])
    for t in spec.get("layers") or []:
        nm = t["path"].split("/")[-1]
        if nm in skip:
            continue
        if str(t.get("kind")) in ("None", "undefined", "SET", ""):
            continue
        b = t["bounds"]
        if b[0] <= 0 or b[2] >= cw:      # 满幅/贴边的层不算组件
            continue
        x = float(b[0]) * K
        if best is None or x < best[0]:
            best = (x, nm)
    return best or (0.0, "")


def auto_shift(hero, spec, K, safe=80, gap=40):
    """量人物粗框 → E169.5 四级位移 + A=B 居中。

    ① 不出画（永不破例）
    ② 组件不挡人物（0 重叠）
    ③ 安全边 主图1 = 80px
    ④ 人物↔最近组件 ≥ 40px
    ③④ 都满足 → 求 A=B：组件在右时 A=人物左缘，B=组件左缘-人物右缘，目标中心 = 组件左缘/2
    """
    try:
        import pants_edges
    except Exception as e:  # noqa: BLE001
        return 0.0, "pants_edges 不可用：%s" % e
    W = int(round(spec["canvas"][0] * K))
    H = int(round(spec["canvas"][1] * K))

    sp = pants_edges.person_span(hero, W, H)
    if not sp or not sp.get("confident"):
        m = pants_edges.measure(hero, W, H)
        if not m or not m.get("confident"):
            return 0.0, "量测不可信"
        L0, R0 = float(m["left"]), float(m["right"])
        src_note = "裤缘"
    else:
        L0, R0 = float(sp["left"]), float(sp["right"])
        src_note = "人物框"

    cL, cname = component_left(spec, K)
    if cL <= 0:
        return 0.0, "量不到组件左缘"

    # ② 不挡：人物右缘退到组件左缘 - gap
    s = 0.0
    if R0 > cL - gap:
        s = (cL - gap) - R0
    # ③ 安全边
    if L0 + s < safe:
        s = safe - L0
    # ① 不出画
    if L0 + s < 1:
        s = 1 - L0
    if R0 + s > W - 1:
        s = (W - 1) - R0

    L, R = L0 + s, R0 + s
    A, B = L, cL - R
    action = "edge"

    # ③④ 都绿 → A=B 居中
    if A >= safe - 0.5 and B >= gap - 0.5:
        target = cL / 2.0
        s2 = s + (target - (L + R) / 2.0)
        L2, R2 = L0 + s2, R0 + s2
        if L2 >= safe - 0.5 and (cL - R2) >= gap - 0.5 and R2 <= W - 1:
            s, L, R = s2, L2, R2
            A, B = L, cL - R
            action = "centered"

    gap_left = max(0.0, (R + gap) - cL)
    note = ("%s %.0f~%.0f 组件 %.0f(%s) A=%.0f B=%.0f dx=%+.0f %s%s" % (
        src_note, L0, R0, cL, cname, A, B, s,
        "A=B" if action == "centered" else ("缺口%.0f" % gap_left if gap_left > 0 else "贴边"),
        "" if not gap_left else ""))
    return s, note


def make(master, hero, aux1, aux2, title, copy, flame, out_dir,
         shift_x=None, save_psd=False):
    cfg = MASTERS[master]
    spec = load_spec(master)
    K = cfg["deliver"] / float(spec["canvas"][0])
    ps = PSCom(); ps.connect()
    for d in ps.list_documents():
        ps.activate_document(d["name"]); ps.close(save=False)
    ps.open_file(os.path.join(MASTER_DIR, cfg["file"]).replace("\\", "/"))

    pos_before = text_positions(ps)

    tmp = os.path.join(out_dir, "_src")
    os.makedirs(tmp, exist_ok=True)

    # ---- 1. 主商品：先算位移，再按「多取景」生成素材，最后平移 ----
    if shift_x is None:
        shift_x, shift_note = auto_shift(hero, spec, K)
    else:
        shift_note = "手动指定 %+.0f" % shift_x

    # 2026-11-27 第五版：入册走老代码 pipeline.hero_original()，位移仍在 PIL 里做。
    # 老代码只做 cover + 平移，素材没有横向富余时会露白（26616 实测右侧空 139px）。
    # 按 15.5 的「纯墙用 stretch 补边」，把位移和补边提前在素材上做掉，再以 dx=0 入册。
    box = box_of(spec, "M01大图素材")
    hw, hh = so_canvas(spec, "M01大图素材")
    tw, th = int(round(hw * K)), int(round(hh * K))
    him = cover_crop(hero, tw, th)
    if shift_x:
        him = shift_with_pad(him, float(shift_x), tw, th)
    hp = save_tmp(him, os.path.join(tmp, "hero.jpg"))
    try:
        res = _pl.hero_original(ps, "M01大图素材", hp, box, dx=0.0, dy=0.0)
        print("   主商品入册:", res)
    except Exception as e:  # noqa: BLE001
        print("   ! 主商品入册失败：", e)
        raise

    # ---- 2. 小图：固定框，只换内容 ----
    for i, src in enumerate([aux1, aux2], start=1):
        nm = "小图素材%d" % i
        w, h = so_canvas(spec, nm)
        p = save_tmp(cover_crop(src, int(round(w * K)), int(round(h * K))),
                     os.path.join(tmp, "aux%d.jpg" % i))
        key = "小图组件/小图组件%d/%s" % (i, nm)
        ps.replace_smart(key, p)
        ps.fit_to_box(key, box=box_of(spec, nm), mode="cover", align="center")

    # ---- 3. 文字：标题/文案逐字填，超出截断，剩余隐藏；英文不动 ----
    t_used = fill_slots(ps, "M01-标题", TITLE_SLOTS, title)
    c_used = fill_slots(ps, "M01-文案", COPY_SLOTS, copy)
    # 连接符只在「两段文案」时保留；单段（≤4 字）隐藏，避免出现「显高显瘦&」
    ps.set_visible("M01-文案-连接符", len(c_used) > 4)

    # ---- 4. 火焰 ----
    set_flame(ps, flame, cfg["flame"])

    # ---- 5. 坐标校验 ----
    bad = assert_geometry(ps, spec) + diff_positions(pos_before, text_positions(ps))

    # ---- 6. 交付 ----
    out_jpg = os.path.join(out_dir, "%s.jpg" % master)
    out_psd = os.path.join(out_dir, "%s.psd" % master) if save_psd else None
    if cfg["deliver"] != int(spec["canvas"][0]):
        ps.run_jsx("(function(){app.activeDocument.resizeImage(UnitValue(%d,'px'),"
                   "UnitValue(%d,'px'),72,ResampleMethod.BICUBICSMOOTHER);return 1;})()"
                   % (cfg["deliver"], int(round(cfg["deliver"] * spec["canvas"][1] / float(spec["canvas"][0])))))
    ps.export(out_jpg, fmt="jpg", quality=95)
    if save_psd:
        ps.save_as(out_psd)
    ps.close(save=False)

    return {
        "jpg": out_jpg, "psd": out_psd,
        "title": t_used, "copy": c_used, "flame": flame,
        "shift_x": shift_x, "shift_note": shift_note, "geometry_bad": bad,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hero", required=True)
    ap.add_argument("--aux1", required=True)
    ap.add_argument("--aux2", required=True)
    ap.add_argument("--title", default="")
    ap.add_argument("--copy", default="")
    ap.add_argument("--flame", type=int, default=0)
    ap.add_argument("--master", default="M01", choices=sorted(MASTERS))
    ap.add_argument("--shift", type=float, default=None,
                    help="成品尺度位移 px（正=右移）；缺省自动量裤子计算")
    ap.add_argument("--out", required=True)
    ap.add_argument("--save-psd", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    t0 = time.time()
    r = make(a.master, a.hero, a.aux1, a.aux2, a.title, a.copy, a.flame,
             a.out, a.shift, a.save_psd)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    print("用时 %.1fs" % (time.time() - t0))
    if r["geometry_bad"]:
        print("!! 坐标校验未通过：")
        for nm, why in r["geometry_bad"]:
            print("   ", nm, why)
        sys.exit(2)


if __name__ == "__main__":
    main()
