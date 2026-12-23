# -*- coding: utf-8 -*-
"""打包「生图流水线」到内网可部署目录（2026-10-28）

产出：C:/Users/Administrator/WorkBuddy/主图制作/deploy/psrun_deploy/
    install.ps1 / config.json / check_env.py / tools/ / README-部署说明.md
    payload/tmp/…        → 安装到 C:\\tmp（check_suite.py derive3.py … + psrun/）
    payload/ps-bridge/   → 安装到 C:\\tmp\\ps-bridge（ps_com.py bridge.jsx …）
    payload/fonts/       → 思源黑体 Heavy
    payload/ps-settings/ → PS 2026 首选项（可选导入）
    third_party/         → Python 3.13 安装包 + 离线 wheels
    masters/             → 母版库（可用 --no-masters 跳过）

用法：
    python build_deploy.py [--no-masters] [--no-ps-settings]
"""
import argparse
import hashlib
import os
import shutil
import sys

sys.stdout.reconfigure(encoding="utf-8")

SRC_TMP = r"C:/tmp"
SRC_PSRUN = r"C:/tmp/psrun"
SRC_BRIDGE = r"C:/Users/Administrator/WorkBuddy/2026-10-16-13-28-36/ps-suite-mcp/src"
SRC_MASTERS = r"C:/ceshi/psd/psd母版"
SRC_FONT = r"C:/tmp/_font/SubsetOTF/CN/SourceHanSansCN-Heavy.otf"
SRC_PS_SETTINGS = r"C:/Users/Administrator/AppData/Roaming/Adobe/Adobe Photoshop 2026/Adobe Photoshop 2026 Settings"
OUT = r"C:/Users/Administrator/WorkBuddy/主图制作/deploy/psrun_deploy"

# psrun 里真正要带走的东西（其余是 12G 的临时/中间产物）
PSRUN_KEEP_DIRS = ["specs", "plans", "derived", "bbox_cache"]
PSRUN_SKIP = {"__pycache__", "_tmp", "mat", "crop", "out", "_try", "_try62", "_flame_src",
              "_peek", "_peek47", "jobs", "src", "test_tag", "_board"}


def log(msg):
    print("[build] " + msg)


def copy_file(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)


def copy_tree(src, dst, skip=()):
    n = 0
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in skip and d != "__pycache__"]
        rel = os.path.relpath(root, src)
        target = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(target, exist_ok=True)
        for f in files:
            try:
                shutil.copy2(os.path.join(root, f), os.path.join(target, f))
                n += 1
            except Exception as exc:  # noqa: BLE001
                log("  ! 跳过 %s（%s）" % (f, exc))
    return n


def dir_size(p):
    total = 0
    for root, _d, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-masters", action="store_true", help="不复制母版库（2.8G）")
    ap.add_argument("--no-ps-settings", action="store_true", help="不打包 PS 首选项")
    a = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    log("目标目录 %s" % OUT)

    # 1) C:/tmp 下流水线会直接调用的脚本（check_suite.py / derive3.py / mkdir_out.py …）
    tmp_dst = os.path.join(OUT, "payload", "tmp")
    os.makedirs(tmp_dst, exist_ok=True)
    n = 0
    for f in sorted(os.listdir(SRC_TMP)):
        if f.endswith(".py") and os.path.isfile(os.path.join(SRC_TMP, f)):
            copy_file(os.path.join(SRC_TMP, f), os.path.join(tmp_dst, f))
            n += 1
    log("payload/tmp：%d 个脚本" % n)

    # 2) psrun：*.py + specs/plans/derived/bbox_cache
    prun_dst = os.path.join(tmp_dst, "psrun")
    os.makedirs(prun_dst, exist_ok=True)
    n = 0
    for f in sorted(os.listdir(SRC_PSRUN)):
        p = os.path.join(SRC_PSRUN, f)
        if os.path.isfile(p) and f.endswith(".py"):
            copy_file(p, os.path.join(prun_dst, f))
            n += 1
    log("payload/tmp/psrun：%d 个脚本" % n)
    for d in PSRUN_KEEP_DIRS:
        src = os.path.join(SRC_PSRUN, d)
        if os.path.isdir(src):
            cnt = copy_tree(src, os.path.join(prun_dst, d), skip=PSRUN_SKIP)
            log("  + %-12s %5d 个文件  %.0f MB" % (d, cnt, dir_size(src) / 1e6))

    # 3) PS 桥接库
    br_dst = os.path.join(OUT, "payload", "ps-bridge", "src")
    os.makedirs(br_dst, exist_ok=True)
    for f in ("bridge.jsx", "ps_com.py", "ps_dialogs.py", "server.py"):
        p = os.path.join(SRC_BRIDGE, f)
        if os.path.exists(p):
            copy_file(p, os.path.join(br_dst, f))
    log("payload/ps-bridge：%d 个文件" % len(os.listdir(br_dst)))

    # 4) 字体
    if os.path.exists(SRC_FONT):
        copy_file(SRC_FONT, os.path.join(OUT, "payload", "fonts", os.path.basename(SRC_FONT)))
        log("payload/fonts：%s (%.0f MB)" % (os.path.basename(SRC_FONT),
                                             os.path.getsize(SRC_FONT) / 1e6))
    else:
        log("! 缺字体源文件 %s（可从 payload 手动补）" % SRC_FONT)

    # 5) PS 首选项
    if not a.no_ps_settings and os.path.isdir(SRC_PS_SETTINGS):
        cnt = copy_tree(SRC_PS_SETTINGS, os.path.join(OUT, "payload", "ps-settings"))
        log("payload/ps-settings：%d 个文件  %.0f MB" % (cnt, dir_size(SRC_PS_SETTINGS) / 1e6))

    # 6) 母版库
    if not a.no_masters:
        log("复制母版库（2.8G，约 2-4 分钟）…")
        cnt = copy_tree(SRC_MASTERS, os.path.join(OUT, "masters"))
        log("masters：%d 个文件  %.0f MB" % (cnt, dir_size(os.path.join(OUT, "masters")) / 1e6))

    # 6.5) 自检脚本放进 psrun（install.ps1 会调用它）
    src_chk = os.path.join(OUT, "check_env.py")
    if os.path.exists(src_chk):
        copy_file(src_chk, os.path.join(prun_dst, "check_env.py"))
        log("payload/tmp/psrun/check_env.py")

    # 7) 清单
    log("生成 MANIFEST.txt …")
    lines = []
    total = 0
    for root, _d, files in os.walk(OUT):
        for f in files:
            if f == "MANIFEST.txt":
                continue
            p = os.path.join(root, f)
            rel = os.path.relpath(p, OUT).replace("\\", "/")
            sz = os.path.getsize(p)
            total += sz
            lines.append("%12d  %s" % (sz, rel))
    with open(os.path.join(OUT, "MANIFEST.txt"), "w", encoding="utf-8") as fh:
        fh.write("打包时间：%s\n文件数：%d\n总大小：%.2f GB\n\n" %
                 (__import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M"),
                  len(lines), total / 1e9))
        fh.write("\n".join(sorted(lines, key=lambda x: x.split("  ", 1)[1])))
    log("完成：%d 个文件，合计 %.2f GB" % (len(lines), total / 1e9))


if __name__ == "__main__":
    main()
