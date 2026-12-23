# -*- coding: utf-8 -*-
"""asset_manifest.py —— 资产版本清单（替代 Git LFS 的轻量方案）

思路：母版/组件这类二进制资产不进 git，改用「版本号 + SHA256 清单」管理。
     代码仓库只提交这份 JSON，于是任何一次提交都能反查"当时用的是哪版母版"。

用法：
    python asset_manifest.py build      # 生成/更新清单
    python asset_manifest.py verify     # 校验当前资产与清单是否一致（部署/自检用）

清单落在 00_文档/资产版本.json
"""
import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MANIFEST = os.path.join(ROOT, "00_文档", "资产版本.json")

# 需要纳管的资产根（相对仓库根）
ASSET_ROOTS = {
    "masters": "02_母版库/masters",
    "components": "03_模板源/1/1/psd/psd组件",
    "pile": "03_模板源/1/1/psd/绒毛图片",
}
EXTS = (".psd", ".jpg", ".png", ".otf", ".ttf")


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for buf in iter(lambda: fh.read(chunk), b""):
            h.update(buf)
    return h.hexdigest()


def walk(root):
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ("__pycache__",)]
        for f in sorted(files):
            if f.lower().endswith(EXTS) and not f.startswith("."):
                yield os.path.join(base, f)


def build():
    out = {"version": time.strftime("%Y%m%d"), "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
           "note": "资产不进 git；本清单入库，用于反查某次提交对应的母版版本", "roots": {}}
    total = 0
    for name, rel in ASSET_ROOTS.items():
        root = os.path.join(ROOT, rel.replace("/", os.sep))
        if not os.path.isdir(root):
            print("跳过（不存在）：%s" % rel)
            continue
        items = {}
        for p in walk(root):
            key = os.path.relpath(p, root).replace("\\", "/")
            items[key] = {"size": os.path.getsize(p), "sha256": sha256(p)}
            total += 1
        out["roots"][name] = {"path": rel, "count": len(items), "files": items}
        print("%-12s %3d 个文件" % (name, len(items)))
    os.makedirs(os.path.dirname(MANIFEST), exist_ok=True)
    with open(MANIFEST, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print("\n清单已写入 %s（版本 %s，共 %d 个文件）" % (MANIFEST, out["version"], total))


def verify():
    if not os.path.exists(MANIFEST):
        print("✗ 清单不存在，先跑 build")
        return 1
    man = json.load(open(MANIFEST, encoding="utf-8"))
    bad = miss = 0
    for name, info in man["roots"].items():
        root = os.path.join(ROOT, info["path"].replace("/", os.sep))
        for key, rec in info["files"].items():
            p = os.path.join(root, key.replace("/", os.sep))
            if not os.path.exists(p):
                print("✗ 缺失 %s" % key)
                miss += 1
            elif os.path.getsize(p) != rec["size"]:
                print("✗ 大小变化 %s" % key)
                bad += 1
    print("\n版本 %s ｜ 缺失 %d ｜ 变更 %d ｜ %s"
          % (man["version"], miss, bad, "一致 ✅" if not (miss or bad) else "不一致 ❌"))
    return 0 if not (miss or bad) else 1


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    sys.exit(build() or 0) if cmd == "build" else sys.exit(verify())
