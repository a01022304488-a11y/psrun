# -*- coding: utf-8 -*-
"""organize.py —— 把「顶层图池」整理成 E10 三文件夹（只新建+复制，不动原件）

用法:
  python organize.py <需求编号> [--dry]

流程: 读飞书 → 递归收集素材 → 分类(已选/白底平铺/横版特写/模特图)
      → 色分组(文件名优先, 色卡兜底) → IoU 挑同姿势组 → 写三文件夹 → 出接触表
"""
import os
import shutil
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, "D:/psrun/07_运行区/psrun")
import suite  # noqa: E402  复用 read_feishu/color_key/is_white_bg/natural_key

SUBS = ("SKU素材", "主图素材", "视频图素材")
BOARD = "D:/psrun/07_运行区/psrun/_board"

# —— 无文件名素材的色卡兜底（RGB 中位色，按各款主色系标定）——
COLOR_CARD = [
    ("黑", (25, 25, 28)), ("咖啡", (95, 65, 48)), ("棕", (95, 65, 48)),
    ("卡其", (175, 155, 118)), ("杏", (215, 195, 170)), ("米", (225, 220, 210)),
    ("深花灰", (100, 98, 95)), ("浅花灰", (172, 170, 167)), ("深麻灰", (95, 92, 88)),
    ("深灰", (85, 85, 85)), ("浅灰", (175, 173, 170)), ("灰", (125, 123, 120)),
    ("藏青", (55, 60, 85)), ("深蓝", (55, 60, 85)), ("怀旧蓝", (100, 105, 112)),
    ("复古蓝", (110, 122, 138)), ("浅蓝", (160, 172, 185)), ("蓝", (110, 125, 150)),
    ("绿", (95, 110, 80)), ("白", (232, 230, 226)),
]


def card_color(name):
    s = suite.color_key(name)
    for k, v in COLOR_CARD:
        if k in s:
            return v
    return (140, 130, 120)


# ---------------------------------------------------------------- 收集
def collect(src):
    out = []
    for root, dirs, files in os.walk(src):
        rel = "" if root == src else os.path.relpath(root, src).replace("\\", "/")
        top = rel.split("/")[0] if rel else ""
        if top in SUBS:
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if d not in SUBS]
        for f in files:
            if f.lower().endswith(suite.IMG_EXT):
                out.append(os.path.join(root, f))
    return sorted(out, key=lambda p: suite.natural_key(os.path.basename(p)))


# ---------------------------------------------------------------- 量测
def garment_rgb(path):
    """裤区中位色：取画面中部竖条非背景像素的 RGB 中位数"""
    try:
        im = Image.open(path).convert("RGB")
        im.thumbnail((300, 380), Image.LANCZOS)
        a = np.asarray(im).astype(int)
        H, W, _ = a.shape
        box = a[int(H * .40):int(H * .84), int(W * .34):int(W * .66)]
        lum = box.mean(2)
        bg = np.median(lum)
        fg = np.abs(lum - bg) > 18          # 浅色裤比背景亮、深色裤比背景暗，都要算前景
        if fg.sum() < 200:
            return None
        return np.median(box[fg], axis=0)
    except Exception:
        return None


def white_ratio(path):
    """整幅纯白像素占比（平铺图 >0.5，白墙前拍的模特图 0.0–0.6 但会被色目录规则拦掉）"""
    try:
        im = Image.open(path).convert("RGB")
        im.thumbnail((200, 200), Image.LANCZOS)
        a = np.asarray(im).astype(int)
        return float((a > 245).all(2).mean())
    except Exception:
        return 0.0


def pants_mask(path, sz=100):
    """裤形剪影（归一 100²），供 IoU 姿势比对"""
    try:
        im = Image.open(path).convert("L")
        im.thumbnail((320, 400), Image.LANCZOS)
        a = np.asarray(im).astype(int)
        H, W = a.shape
        y0 = int(H * .38)
        band = a[y0:, :]
        bg = np.median(band)
        fg = np.abs(band - bg) > 18
        ys, xs = np.where(fg)
        if len(ys) < 800:
            return None
        m = fg[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        mi = np.asarray(Image.fromarray((m * 255).astype(np.uint8))
                        .resize((sz, sz), Image.BILINEAR)) > 127
        return mi
    except Exception:
        return None


def iou(a, b):
    if a is None or b is None:
        return 0.0
    u = (a | b).sum()
    return float((a & b).sum()) / max(1, u)


# ---------------------------------------------------------------- 主流程
def main():
    num = sys.argv[1]
    dry = "--dry" in sys.argv
    rec = suite.read_feishu(num)
    style = suite.txt(rec.get("款号")).strip()
    colors = [c.strip() for c in suite.txt(rec.get("颜色")).split("\n") if c.strip()]
    src = suite.txt(rec.get("素材路径")).strip().replace("\\", "/")
    keys = [suite.color_key(c) for c in colors]
    print("需求 %s ｜ 款号 %s ｜ 颜色 %s" % (num, style, "/".join(colors)))

    files = collect(src)
    print("收集素材 %d 张（含子目录，已排除三文件夹）" % len(files))

    # ---- 分类 ----
    hero, whites, flats, models = None, [], [], []
    for p in files:
        name = os.path.basename(p)
        if "已选" in suite.norm(name):
            hero = p
            continue
        im = Image.open(p)
        w, h = im.size
        im.close()
        if h and w / h > 1.2:        # 横版 = 平铺特写（先判，避免被当成白底图）
            flats.append(p)
            continue
        # 9914 这类按色分子目录的：目录里的都是模特图（白墙前拍的，四角也白）
        parts = os.path.relpath(p, src).replace("\\", "/").split("/")[:-1]
        if any(suite.color_key(q) in keys for q in parts):
            models.append(p)
        elif white_ratio(p) > 0.5:   # 俯拍平铺：整幅一半以上是纯白
            whites.append(p)
        else:
            models.append(p)
    print("已选=%s ｜ 白底平铺 %d ｜ 横版特写 %d ｜ 模特图 %d"
          % ("有" if hero else "无", len(whites), len(flats), len(models)))
    if hero is None:
        raise SystemExit("✗ 没找到「已选」，停")

    # 同名 jpg 已收时丢掉 png 副本：9920 的「卡其色 (1).png」是白底平铺的透明版，
    # RGBA 会让 white_ratio 判不出来从而混进模特图，再被自动分色塞进错误色组
    stems = {os.path.splitext(os.path.basename(p))[0]
             for p in files if p.lower().endswith(".jpg")}
    drop = [p for p in models
            if p.lower().endswith(".png") and os.path.splitext(os.path.basename(p))[0] in stems]
    if drop:
        models = [p for p in models if p not in drop]
        print("  · 忽略 png 副本 %d 张：%s" % (len(drop), [os.path.basename(p) for p in drop]))

    # ---- 色分组 ----
    def file_color_key(p):
        rel = os.path.relpath(p, src).replace("\\", "/")
        parts = rel.split("/")[:-1] + [os.path.splitext(os.path.basename(p))[0]]
        for k in keys:
            for q in parts:
                if suite.color_key(q) == k:
                    return k
        return None

    groups = {k: [] for k in keys}
    unknown = []
    for p in models:
        k = file_color_key(p)
        (groups[k] if k else unknown).append(p)

    # ---- 人工核对分色表（自动分色不可靠时用）----
    # 9920 的 26 张无名图：裤区取样全落在灰墙/灰地（R≈G≈B、亮度 142→171 连续无簇），
    # 色距与亮度分段都会在「咖啡 L159 / 卡其 L164」边界串色。可靠判据是搭配的上装颜色：
    #   棕卫衣 = 黑裤组 / 灰卫衣 = 咖啡裤组 / 白卫衣 = 卡其裤组
    # （2026-10-20 人工核对接触表 D:/psrun/07_运行区/psrun/_peek47/board47.jpg 确认）
    MANUAL = {
        "9920": {
            "黑色": ["82303014", "82303017", "82302978", "82303018", "82303033",
                     "82302982", "82303011", "82303005", "82303001"],
            "咖啡色": ["82303385", "82303354", "82303395", "82303388", "82303378",
                       "82303377", "82303349", "82303366", "82303389"],
            "卡其色": ["82303096", "82303125", "82303128", "82303119",
                       "82303116", "82303145", "82303129", "82303091"],
        },
    }
    HERO_MANUAL = {"9920": "卡其色"}     # 已选.jpg 是白卫衣卡其裤，不是黑

    if style in MANUAL:
        mp = {}
        for c, nums in MANUAL[style].items():
            for n in nums:
                mp[n] = c
        groups = {k: [] for k in keys}
        miss = []
        for p in models:
            stem = os.path.splitext(os.path.basename(p))[0].split("_")[0]   # 82303014_1 → 82303014
            c = mp.get(stem)
            k = next((q for q in keys if suite.color_key(q) == suite.color_key(c)), None) if c else None
            (groups[k] if k else miss).append(p)
        unknown = miss
        print("  ✓ 人工分色表：%s" % " / ".join("%s %d张" % (c, len(groups[k]))
              for k, c in zip(keys, colors))
              + ("（漏 %d 张走自动：%s）" % (len(miss), [os.path.basename(p) for p in miss]) if miss else ""))

    # 基准色: 有名文件实测中位 + 色卡兜底
    base = {}
    for k, c in zip(keys, colors):
        rgb = [garment_rgb(p) for p in groups[k]]
        rgb = [r for r in rgb if r is not None]
        base[k] = np.median(rgb, axis=0) if rgb else np.array(card_color(c), float)

    hero_rgb = garment_rgb(hero)
    # 主色判定用「与组内最相似单图」的距离，不用组中位（黑/藏青中位太接近，会误判）
    dist = {}
    for k in keys:
        ds = [float(np.linalg.norm(hero_rgb - garment_rgb(p)))
              for p in groups[k] if garment_rgb(p) is not None]
        dist[k] = min(ds) if ds else 1e9
    hero_color = min(dist, key=dist.get)
    if style in HERO_MANUAL:            # 已选主色以人工核对为准，避免灰墙取样误判
        k = next((q for q in keys if suite.color_key(q) == suite.color_key(HERO_MANUAL[style])), None)
        if k:
            hero_color = k
    print("已选主色判定 → %s（距离 %s）" % (hero_color, {k: round(v) for k, v in dist.items()}))

    for p in unknown:
        r = garment_rgb(p)
        if r is None:
            groups[keys[0]].append(p)
            continue
        d = {k: float(np.linalg.norm(r - base[k])) for k in keys}
        # 黑色优先短路：很暗且基准不是黑时避免被卡其吃掉
        best = min(d, key=d.get)
        lum = float(np.mean(r))
        if lum < 60 and "黑" not in best:
            dark = [k for k in keys if "黑" in k]
            if dark:
                best = dark[0]
        groups[best].append(p)

    # 整体兜底：素材完全没有颜色标注（9920 的 26 张无名图）→ 按亮度分段。
    # 实测这类图裤区取样会落在灰墙/灰地上（R≈G≈B、亮度连续无簇），色距分色不可靠。
    if models and len(unknown) > 0.8 * len(models):
        kc = dict(zip(keys, colors))
        order = sorted(keys, key=lambda k: float(np.mean(card_color(kc[k]))))
        def lum(p):
            r = garment_rgb(p)
            return float(np.mean(np.array([128.0] * 3) if r is None else r))
        ranked = sorted(models, key=lum)
        seg = max(1, len(ranked) // len(order))
        groups = {k: [] for k in keys}
        for i, k in enumerate(order):
            groups[k] = ranked[i * seg:(i + 1) * seg] if i < len(order) - 1 else ranked[i * seg:]
        print("  ⚠ 素材无颜色标注 → 按亮度 %d 分段：%s"
              % (len(order), " → ".join("%s(%.0f)" % (kc[k], lum(groups[k][0])) for k in order)))

    # 空组兜底：从最挤的组里按色卡距离回收（9920 这类完全未分色的素材）
    for k, c in zip(keys, colors):
        if groups[k]:
            continue
        donor = max(keys, key=lambda q: len(groups[q]))
        if len(groups[donor]) < 2:
            continue
        tgt = np.array(card_color(c), float)

        def _d(p, t=tgt):
            r = garment_rgb(p)
            return float(np.linalg.norm((t if r is None else r) - t))

        ranked = sorted(groups[donor], key=_d)
        take = max(1, len(ranked) // len(keys))
        groups[k] = ranked[:take]
        groups[donor] = [p for p in groups[donor] if p not in groups[k]]
        print("  ⚠ %s 组空 → 从最挤组回收 %d 张" % (c, take))

    for k, c in zip(keys, colors):
        print("  %-6s ← %d 张  %s" % (c, len(groups[k]),
                                      "，".join(os.path.basename(x) for x in groups[k][:4]) + ("…" if len(groups[k]) > 4 else "")))

    # ---- 姿势对齐 ----
    # IoU 在「浅色裤 + 浅背景」或「黑裤 + 黑地板」下会失准（实测杏色组整组 0.48，
    # 但组内两两 0.89 —— 是量测失效不是姿势不同）。改用拍摄序号对齐：
    # 同一批次同序号 ≈ 同机位同姿势；历史人工口径就是「每色第 4 张」（需求39 站立组）。
    ref = pants_mask(hero)
    for k in keys:
        scored = []
        for p in groups[k]:
            scored.append((iou(ref, pants_mask(p)), suite.natural_key(os.path.basename(p)), p))
        groups[k] = [p for _, _, p in sorted(scored, key=lambda t: t[1])]   # 按拍摄序号
        if scored:
            print("  %-6s 与已选 IoU: %s" % (k, " ".join("%.2f" % s for s, _, _ in scored[:6])))
    IDX_SKU, IDX_MAIN, IDX_V2 = 3, 2, 5   # 第4张→SKU/视频4，第3张→主图2-5，第6/7张→视频2/3

    # ---- 分配 ----
    sku, mains, vids = {}, {}, {}
    mains["主图1"] = hero
    def at(k, i):
        g = groups.get(k) or []
        return g[min(i, len(g) - 1)] if g else None

    n = 2
    for k in keys:
        if not groups[k]:
            continue
        sku[k] = at(k, IDX_SKU)          # SKU / 视频图4：每色同一拍摄序号
        if n <= 5:                       # 主图2..5：同色相邻另一张，避免与 SKU 撞图
            mains["主图%d" % n] = at(k, IDX_MAIN)
            n += 1
    while n <= 5:                        # 不足 4 色补主推色相邻另一张
        mains["主图%d" % n] = at(hero_color, IDX_MAIN + (n - 2))
        n += 1
    if whites:
        mains["白底"] = max(whites, key=lambda p: os.path.getsize(p))

    used = {hero} | set(mains.values()) | set(sku.values())
    others = [k for k in keys if k != hero_color] or keys
    # 视频2/3：不得复用已选，也不与 SKU / 主图2-5 撞图 → 取更靠后的拍摄序号
    c2 = [at(k, IDX_V2) for k in others + keys]
    spare = [p for p in models if p not in used] or models or [hero]
    vids["视频图2"] = next((p for p in c2 if p and p not in used), spare[-1])
    used.add(vids["视频图2"])
    c3 = [at(k, IDX_V2 + 1) for k in (others[1:] + others + keys)]   # 与视频2 换一色
    vids["视频图3"] = next((p for p in c3 if p and p not in used),
                          next((p for p in spare if p != vids["视频图2"]), spare[0]))

    # 视频图4：2026-10-21 用户明确「视频图4 素材就是 SKU 素材」→ 不再复制一份
    # 视频图素材/视频图4-N.jpg（重复件会被当成残留、且诱发色名串格），suite 直接读 SKU素材

    # 视频5: 与主图1 同色的平铺/白底源，裁 4 窗
    hc = suite.color_key(hero_color)
    detail_src = []
    for p in whites + flats:
        nm = suite.color_key(os.path.basename(p))
        r = garment_rgb(p)
        ok = (nm and hc in nm) or (r is not None and np.linalg.norm(r - base[hero_color]) < 55)
        if ok:
            detail_src.append(p)
    vids["_detail_src"] = detail_src[:2]
    print("细节源（视频图5）：%s" % [os.path.basename(x) for x in detail_src[:2]])

    # ---- 写出 ----
    jobs = []
    for k, c in zip(keys, colors):
        if sku.get(k):
            jobs.append((sku[k], "SKU素材", "%s.jpg" % c))
    for name in ("主图1", "主图2", "主图3", "主图4", "主图5", "白底"):
        if mains.get(name):
            jobs.append((mains[name], "主图素材", "%s.jpg" % name))
    jobs.append((vids["视频图2"], "视频图素材", "视频图2.jpg"))
    jobs.append((vids["视频图3"], "视频图素材", "视频图3.jpg"))
    # 视频图4：2026-10-21 用户规定命名 = 「视频图4 + 颜色名」（视频图4黑色.jpg），
    # 与 SKU 同图但单独落一份到视频图素材夹；不写颜色时 suite 会自动回退 SKU素材
    for k, c in zip(keys, colors):
        if sku.get(k):
            jobs.append((sku[k], "视频图素材", "视频图4%s.jpg" % c))

    print("\n—— 分配表 ——")
    for p, sub, dst in jobs:
        print("  %-6s %-14s ← %s" % (sub, dst, os.path.relpath(p, src).replace("\\", "/")))
    if dry:
        print("\n[dry] 不写文件")
        return

    for p, sub, dst in jobs:
        d = os.path.join(src, sub)
        os.makedirs(d, exist_ok=True)
        shutil.copy2(p, os.path.join(d, dst))

    # 视频5 预裁 4 窗（3:4）
    d5 = os.path.join(src, "视频图素材")
    os.makedirs(d5, exist_ok=True)
    srcs = vids["_detail_src"] or ([mains["主图1"]])
    per = -(-4 // len(srcs))
    idx = 1
    for sp in srcs:
        im = Image.open(sp).convert("RGB")
        W, H = im.size
        h = int(H * .92)
        w = int(h * .75)
        if w > W:
            w = W
            h = int(w / .75)
        for j in range(per):
            if idx > 4:
                break
            x0 = int((W - w) * (j / max(1, per - 1))) if per > 1 else (W - w) // 2
            im.crop((x0, (H - h) // 2, x0 + w, (H - h) // 2 + h)) \
              .save(os.path.join(d5, "视频图5-%d.jpg" % idx), quality=95)
            idx += 1

    # ---- 接触表 ----
    os.makedirs(BOARD, exist_ok=True)
    cells = [("主图1", mains.get("主图1"))] + \
            [("SKU-" + c, sku.get(k)) for k, c in zip(keys, colors)] + \
            [("视2", vids["视频图2"]), ("视3", vids["视频图3"]),
             ("白底", mains.get("白底"))] + \
            [("细节源%d" % (i + 1), p) for i, p in enumerate(vids["_detail_src"])]
    cell, cols = 230, 6
    rows = -(-len(cells) // cols)
    board = Image.new("RGB", (cols * cell, rows * (cell + 20)), "white")
    dr = ImageDraw.Draw(board)
    for i, (lab, p) in enumerate(cells):
        x, y = (i % cols) * cell, (i // cols) * (cell + 20)
        dr.text((x + 4, y + 2), lab, fill="black")
        if p and os.path.exists(p):
            im = Image.open(p).convert("RGB")
            im.thumbnail((cell - 6, cell - 16))
            board.paste(im, (x + 3, y + 18))
    bp = os.path.join(BOARD, "%s.jpg" % style)
    board.save(bp, quality=88)
    print("\n✓ 三文件夹已写入 %s" % src)
    print("✓ 接触表 %s" % bp)


if __name__ == "__main__":
    main()
