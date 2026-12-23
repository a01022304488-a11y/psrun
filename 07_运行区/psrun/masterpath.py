# -*- coding: utf-8 -*-
"""母版库路径解析（2026-10-26 新结构）

母版库从「根目录平铺」改成「按图类分文件夹」：
    D:/psrun/07_运行区/masters/
      ├── 主图1/     M01_1比1.psd  M01_3比4.psd  M01_2比3.psd …  （68 母版 × 3 比例）
      ├── SKU模板/   SKU图常规模板.psd  SKU图加绒模板.psd
      ├── 吊牌模板/  吊牌模板.psd
      ├── 视频图3/   视频图3模板.psd（另有 M01.psd / M02.psd 按母版分的版本）
      ├── 视频图4/   视频图4（2色/3色/4色）模板.psd
      └── 视频图5/   视频图5模板.psd

对外只用一个函数 resolve(name)：给旧式「文件名」或「模板名（可带 _34/_23 旧后缀）」，
返回新结构下的绝对路径（正斜杠）；找不到返回 None。

调用方：suite.py / pipeline.py / minimal.py / spec_gen.py
"""
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import appconfig  # noqa: E402

# 母版库根：统一配置读（D:/psrun/07_运行区/config/psrun.json → paths.masters）
ROOT = appconfig.path("paths.masters", "D:/psrun/07_运行区/masters")
# 2026-12-03 厅长：上衣模板库在 G 盘独立目录（S01–S16），不在裤子母版库里。
TOP_ROOT = appconfig.path("paths.masters_top", "G:/3.PS模板/AI模板/psd母版/上衣模板")

# 旧比例后缀 → 中文比例
LEGACY_RATIO = {"34": "3比4", "23": "2比3", "1x1": "1比1", "11": "1比1", "1:1": "1比1"}

RATIOS = ("1比1", "2比3", "3比4")

# 文件名前缀 → 所属文件夹（按顺序匹配，先具体后一般）
FOLDER_RULES = (
    ("吊牌", "吊牌模板"),
    ("SKU图", "SKU模板"),
    ("SKU", "SKU模板"),
    ("视频图3", "视频图3"),
    ("视频图4", "视频图4"),
    ("视频图5", "视频图5"),
)


def folders():
    """母版库现有子文件夹（动态取，用户新增图类无需改代码）。"""
    try:
        return [d for d in sorted(os.listdir(ROOT)) if os.path.isdir(os.path.join(ROOT, d))]
    except OSError:
        return []


def _norm(name):
    """归一化：去路径、补 .psd、旧比例后缀转中文。"""
    n = str(name).replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not n.lower().endswith(".psd"):
        n += ".psd"
    stem, ext = n[:-4], n[-4:]
    # M12_34 → M12_3比4 ；M08_23 → M08_2比3
    if "_" in stem:
        head, _, tail = stem.rpartition("_")
        if tail in LEGACY_RATIO:
            stem = "%s_%s" % (head, LEGACY_RATIO[tail])
    return stem + ext


def guess_folder(filename):
    """按文件名猜所属文件夹；比例母版（Mxx_比例 / Sxx_比例）固定归「主图1」。

    2026-11-22：上衣母版用 S01 这种前缀，原来只认 M 打头 → S01_1比1 归不到主图1。
    """
    stem = filename[:-4]
    for r in RATIOS:
        if stem.endswith("_" + r) and re.match(r"^[A-Za-z]{1,2}\d+$", stem[:-(len(r) + 1)]):
            return "主图1"
    for kw, folder in FOLDER_RULES:
        if stem.startswith(kw):
            return folder
    return None


def _exists_loose(path):
    """精确匹配失败时，按「去空格后同名」再找一次。

    2026-10-27：用户新增 M69 时文件名带尾空格（`M69_1比1 .psd`），精确 os.path.exists
    找不到 → resolve 返回 None，主图1 直接取不到母版。母版库只读，不能改名，所以在解析层容错。
    """
    if os.path.exists(path):
        return path
    d, fn = os.path.split(path)
    if not os.path.isdir(d):
        return None
    key = fn.replace(" ", "")
    for f in os.listdir(d):
        if f.replace(" ", "") == key:
            return os.path.join(d, f)
    return None


_RATIO_FIX_CACHE = {}


def _psd_size(path):
    """只读 PSD 文件头拿画布尺寸（不解析图层，快）。"""
    try:
        import struct
        with open(path, "rb") as fh:
            head = fh.read(14)
            if head[:4] != b"8BPS":
                return None
            h, w = struct.unpack(">II", fh.read(8))
        return (int(w), int(h))
    except Exception:                      # noqa: BLE001
        return None


def _fix_ratio(path):
    """S01–S07 的 `_2比3` / `_3比4` 在两套上衣模板库里**内容对调**（2026-12-07 全量核出）。

    · masters_top（top_suite 用）是对的：`_2比3`=800x1200、`_3比4`=750x1000
    · E:/ceshi 与 G:/psd母版（suite / pipeline 用）反了：`_2比3`=750x1000、`_3比4`=800x1200

    素材库只读、不能改文件名 → 这里按**画布比例**核对，不符就换成同目录的另一个比例文件。
    只影响 S01–S07 的这两个比例；S09+ / SS / M 系列不动。
    """
    if not path:
        return path
    m = re.match(r"^(.*[\\/])(S0[1-7])_(2比3|3比4)\.psd$", path, re.I)
    if not m:
        return path
    if path in _RATIO_FIX_CACHE:
        return _RATIO_FIX_CACHE[path]
    d, stem, ratio = m.group(1), m.group(2), m.group(3)
    want = (2, 3) if ratio == "2比3" else (3, 4)
    sz = _psd_size(path)
    fixed = path
    if sz and sz[0] * want[1] != sz[1] * want[0]:          # 画布比例与文件名不符
        other = "%s%s_%s.psd" % (d, stem, "3比4" if ratio == "2比3" else "2比3")
        osz = _psd_size(other)
        if osz and osz[0] * want[1] == osz[1] * want[0]:
            fixed = other.replace("\\", "/")
    _RATIO_FIX_CACHE[path] = fixed
    return fixed


def resolve(name):
    """模板名/文件名 → 新结构下的绝对路径；不存在返回 None。

    支持三种写法：
      M12 / M12_1比1 / M12_34（旧后缀）           → 主图1/M12_1比1.psd
      视频图3/M01.psd（显式带子文件夹）              → 视频图3/M01.psd（按文件夹优先）
      吊牌模板.psd / 视频图4（3色）模板.psd          → 按文件名关键词归类的文件夹
    """
    # 2026-12-14 厅长（M86 按款换字）：**工作区副本优先** ——
    # `07_运行区/templates/m86/` 里放了把「主标题」pixel 层改成 4 个文字层的副本，
    # 同名比例命中就直接用副本（母版库 G: 一个字节不动）。
    try:
        _stem0 = re.sub(r"\.psd$", "", str(name).split("/")[-1])
        _local0 = os.path.join(os.path.dirname(_HERE), "templates", "m86", _stem0 + ".psd")
        if os.path.exists(_local0):
            return _local0.replace("\\", "/")
        if "_" not in _stem0 and re.match(r"^[A-Za-z]{1,2}\d+$", _stem0):
            _local1 = os.path.join(os.path.dirname(_HERE), "templates", "m86",
                                   _stem0 + "_1比1.psd")
            if os.path.exists(_local1):
                return _local1.replace("\\", "/")
    except Exception:                        # noqa: BLE001
        pass

    raw = str(name).replace("\\", "/")
    sub = raw.rsplit("/", 1)[0] if "/" in raw else ""
    if sub and not sub[1:2] == ":":                    # 显式子文件夹（非绝对路径）
        p = "%s/%s/%s" % (ROOT, sub, _norm(raw))
        hit = _exists_loose(p)
        if hit:
            return _fix_ratio(hit.replace("\\", "/"))
    fn = _norm(name)
    names = [fn]
    # 只给母版编号（M32）时按 1:1 补齐（母版库里 1比1 才是主图1 的默认比例）
    stem = fn[:-4]
    # 2026-11-22：S01 这类上衣母版同样处理（原来只认 M 打头，S01 会命中 视频图2/S01.psd）
    if "_" not in stem and re.match(r"^[A-Za-z]{1,2}\d+$", stem):
        # 2026-10-26（需求79 实测）：必须先试 _1比1 —— 否则 resolve("M01") 会命中
        # 视频图3/M01.psd（同名文件），主图1 拿到 750×1000 的视频图3 母版，替换层全找不到
        names = ["%s_1比1.psd" % stem, fn]
    for fn in names:
        cands = []
        folder = guess_folder(fn)
        if folder:
            cands.append("%s/%s/%s" % (ROOT, folder, fn))
        cands.append("%s/%s" % (ROOT, fn))             # 兼容仍在根目录的旧文件
        for c in cands:
            hit = _exists_loose(c)
            if hit:
                return _fix_ratio(hit.replace("\\", "/"))
        # 兜底：所有子文件夹里按文件名找一遍（用户新增图类/移动位置时不至于报错）
        for d in folders():
            p = "%s/%s/%s" % (ROOT, d, fn)
            hit = _exists_loose(p)
            if hit:
                return _fix_ratio(hit.replace("\\", "/"))
        # 2026-12-03：上衣模板库（G 盘独立根）—— S01_1比1 / 视频图3/S01 这类
        if os.path.isdir(TOP_ROOT) and str(fn).upper().startswith("S"):
            for _sub in ("主图1", "视频图2", "视频图3", "视频图4", "视频图5"):
                hit = _exists_loose("%s/%s/%s" % (TOP_ROOT, _sub, fn))
                if hit:
                    return _fix_ratio(hit.replace("\\", "/"))
        # 2026-11-22：二层结构（上衣模板/主图1/S01_1比1.psd 这种系列分组）再走一遍
        for d in folders():
            base = os.path.join(ROOT, d)
            try:
                subs = [x for x in sorted(os.listdir(base))
                        if os.path.isdir(os.path.join(base, x))]
            except OSError:
                continue
            for sd in subs:
                hit = _exists_loose("%s/%s/%s/%s" % (ROOT, d, sd, fn))
                if hit:
                    return _fix_ratio(hit.replace("\\", "/"))
    return None


def require(name):
    p = resolve(name)
    if not p:
        raise IOError("母版不存在：%s（母版库 %s）" % (_norm(name), ROOT))
    return p


# 固定模板的标准名（供脚本拼路径时用，不再手写目录）
TAG = "吊牌模板.psd"
SKU = "SKU图常规模板.psd"
SKU_FLEECE = "SKU图加绒模板.psd"
V3 = "视频图3模板.psd"
V4_2 = "视频图4（2色）模板.psd"
V4_3 = "视频图4（3色）模板.psd"
V4_4 = "视频图4（4色）模板.psd"
V5 = "视频图5模板.psd"


def selftest():
    fixed = [TAG, SKU, SKU_FLEECE, V3, V4_2, V4_3, V4_4, V5]
    ok = bad = 0
    print("母版库：%s" % ROOT)
    print("子文件夹：%s" % "、".join(folders()))
    print("\n[固定模板]")
    for f in fixed:
        p = resolve(f)
        print("  %-24s -> %s" % (f, p or "❌ 找不到"))
        ok, bad = (ok + 1, bad) if p else (ok, bad + 1)
    print("\n[比例母版抽样]")
    for m in ("M01", "M12", "M62", "M68"):
        for r in RATIOS:
            p = resolve("%s_%s" % (m, r))
            print("  %-12s -> %s" % ("%s_%s" % (m, r), p or "❌ 找不到"))
            ok, bad = (ok + 1, bad) if p else (ok, bad + 1)
    print("\n[旧后缀兼容] M12_34 / M08_23")
    for legacy in ("M12_34", "M08_23"):
        p = resolve(legacy)
        print("  %-8s -> %s" % (legacy, p or "❌ 找不到"))
        ok, bad = (ok + 1, bad) if p else (ok, bad + 1)
    print("\n通过 %d / 失败 %d" % (ok, bad))
    return bad == 0


if __name__ == "__main__":
    raise SystemExit(0 if selftest() else 1)
