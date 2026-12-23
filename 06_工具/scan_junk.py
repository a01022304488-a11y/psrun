# -*- coding: utf-8 -*-
"""scan_junk.py —— 只读扫描 D:\\psrun，列出可删除候选（不执行删除）"""
import hashlib
import json
import os
import sys
from collections import defaultdict

ROOT = r"D:\psrun"
SKIP_TREES = {os.path.join(ROOT, "99_软删除")}   # 归档区单独汇总

JUNK_NAMES = {"thumbs.db", "desktop.ini", ".ds_store", "ehthumbs.db"}
JUNK_DIRS = {"__pycache__", ".pytest_cache", ".ipynb_checkpoints", ".mypy_cache", ".ruff_cache"}


def size_of(p):
    try:
        if os.path.isfile(p):
            return os.path.getsize(p)
    except OSError:
        pass
    return 0


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return "%.0f %s" % (n, u) if u in ("B", "KB") else "%.2f %s" % (n, u)
        n /= 1024.0


def main():
    junk, pyc, empty_dirs, logs = [], [], [], []
    by_size = defaultdict(list)

    # 99_软删除 汇总
    soft_total = soft_files = 0
    soft_detail = {}
    soft_root = os.path.join(ROOT, "99_软删除")
    if os.path.isdir(soft_root):
        for d in sorted(os.listdir(soft_root)):
            p = os.path.join(soft_root, d)
            if not os.path.isdir(p):
                continue
            s = n = 0
            for b, ds, fs in os.walk(p):
                for f in fs:
                    fp = os.path.join(b, f)
                    s += size_of(fp)
                    n += 1
            soft_detail[d] = (n, s)
            soft_total += s
            soft_files += n

    for base, dirs, files in os.walk(ROOT):
        if any(base.startswith(s) for s in SKIP_TREES):
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        if not dirs and not files:
            empty_dirs.append(base)
        for d in list(dirs):
            if d in JUNK_DIRS:
                p = os.path.join(base, d)
                s = n = 0
                for b, _ds, fs in os.walk(p):
                    for f in fs:
                        s += size_of(os.path.join(b, f))
                        n += 1
                pyc.append((p, n, s))
                dirs.remove(d)
        for f in files:
            p = os.path.join(base, f)
            low = f.lower()
            s = size_of(p)
            if low in JUNK_NAMES:
                junk.append((p, s, "系统/浏览器残留"))
            elif low.endswith((".pyc", ".pyo")):
                junk.append((p, s, "Python 字节码"))
            elif low.endswith((".tmp", ".temp", ".~tmp")):
                junk.append((p, s, "临时文件"))
            elif low.startswith("~$") or low.endswith(".crdownload"):
                junk.append((p, s, "Office/下载临时"))
            elif low.endswith(".log"):
                logs.append((p, s))
            if s > 0:
                by_size[s].append(p)

    # 同大小候选 → md5 确认重复
    dups = []
    for s, paths in by_size.items():
        if len(paths) < 2 or s < 100 * 1024:
            continue
        h = defaultdict(list)
        for p in paths:
            try:
                with open(p, "rb") as fh:
                    h[hashlib.md5(fh.read()).hexdigest()].append(p)
            except OSError:
                pass
        for digest, ps in h.items():
            if len(ps) > 1:
                dups.append((ps, s))

    print("<<<JUNK>>>")
    for p, s, why in sorted(junk, key=lambda x: -x[1]):
        print("%s\t%s\t%s" % (p, human(s), why))
    print("<<<PYCACHE>>>")
    for p, n, s in sorted(pyc, key=lambda x: -x[2]):
        print("%s\t%d 文件\t%s" % (p, n, human(s)))
    print("<<<LOGS>>>")
    for p, s in sorted(logs, key=lambda x: -x[1]):
        print("%s\t%s" % (p, human(s)))
    print("<<<EMPTY>>>")
    for p in empty_dirs:
        print(p)
    print("<<<DUPS>>>")
    for ps, s in sorted(dups, key=lambda x: -x[1]):
        print("%s\t%s" % (human(s), " | ".join(ps)))
    print("<<<SOFT>>>")
    for d, (n, s) in sorted(soft_detail.items(), key=lambda x: -x[1][1]):
        print("%s/%s\t%d 文件\t%s" % (soft_root, d, n, human(s)))
    print("TOTAL_SOFT\t%d\t%s" % (soft_files, human(soft_total)))


if __name__ == "__main__":
    main()
