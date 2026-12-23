# -*- coding: utf-8 -*-
"""环境自检（内网部署后跑一次）

    python check_env.py           # 基础检查
    python check_env.py --ps      # 额外连 Photoshop 验证 COM 通道

退出码 0 = 全绿；1 = 有 ❌。
"""
import argparse
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

OK, BAD, WARN = "✅", "❌", "⚠️ "
bad = 0


def line(flag, label, detail=""):
    global bad
    if flag == BAD:
        bad += 1
    print("  %-3s %-28s %s" % (flag, label, detail))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ps", action="store_true", help="连 Photoshop 验证")
    a = ap.parse_args()

    root = os.environ.get("PSRUN_ROOT") or r"D:\psrun\07_运行区\psrun"
    data = os.environ.get("PSRUN_DATA") or r"D:\psrun\07_运行区"
    tmp = os.path.dirname(root.rstrip("\\/"))
    # 母版库位置以 config 为准（paths.masters），配置缺失时才回落到旧路径
    masters = os.path.join(data, "psd", "psd母版")
    try:
        if root not in sys.path:
            sys.path.insert(0, root)
        import appconfig  # noqa: E402
        masters = appconfig.path("paths.masters", masters) or masters
    except Exception:  # noqa: BLE001
        pass
    # 2026-12-02 厅长：模板库搬到 E:\ceshi，旧的 C:\ceshi\zhutu 联接已不存在 →
    # 素材根改成「真实输入盘」（可用 PSRUN_INPUT 覆盖），不再查 zhutu/套图 那个历史目录。
    inputs = os.environ.get("PSRUN_INPUT") or r"G:\3.PS模板\AI模板\输入"

    print("\n—— 1. Python ——")
    v = sys.version_info
    line(OK if v[:2] >= (3, 13) else WARN, "解释器", "%d.%d.%d  %s" % (v[0], v[1], v[2], sys.executable))

    print("\n—— 2. 依赖包 ——")
    for mod, need in (("PIL", "12.3.0"), ("numpy", "2.5.4"), ("psd_tools", "1.24.0")):
        try:
            m = __import__(mod)
            ver = getattr(m, "__version__", "?")
            line(OK, mod, ver)
        except Exception as exc:  # noqa: BLE001
            line(BAD, mod, "导入失败：%s" % exc)
    try:
        import win32com.client  # noqa: F401
        line(OK, "pywin32", "win32com 可用")
    except Exception as exc:  # noqa: BLE001
        line(BAD, "pywin32", "导入失败：%s（试跑 Scripts\\pywin32_postinstall.py -install）" % exc)

    print("\n—— 3. 目录 ——")
    for label, p in (("程序目录", root), ("脚本 check_suite.py", os.path.join(tmp, "check_suite.py")),
                     ("脚本 finalize.py", os.path.join(root, "finalize.py")),
                     ("母版库", masters), ("素材根", inputs),
                     ("输出目录", os.path.join(data, "输出"))):
        line(OK if os.path.exists(p) else BAD, label, p)

    print("\n—— 4. 关键脚本 ——")
    for f in ("suite.py", "pipeline.py", "minimal.py", "finalize.py", "masterpath.py",
              "check_suite.py"):
        p = os.path.join(root, f) if f != "check_suite.py" else os.path.join(tmp, f)
        line(OK if os.path.exists(p) else BAD, f, p)

    print("\n—— 5. 母版库内容 ——")
    if os.path.isdir(masters):
        total = 0
        for sub in sorted(os.listdir(masters)):
            d = os.path.join(masters, sub)
            if not os.path.isdir(d):
                continue
            n = len([x for x in os.listdir(d) if x.lower().endswith(".psd")])
            total += n
            line(OK if n else BAD, sub, "%d 个 PSD" % n)
        line(OK if total > 100 else WARN, "PSD 合计", str(total))
    else:
        line(BAD, "母版库", "不存在")

    print("\n—— 6. 规格缓存 ——")
    for d, label in ((os.path.join(root, "specs"), "specs（母版规格）"),
                     (os.path.join(root, "derived"), "derived（衍生模板）"),
                     (os.path.join(root, "plans"), "plans（计划缓存）")):
        n = 0
        if os.path.isdir(d):
            for base, _x, files in os.walk(d):
                n += len([f for f in files if not f.startswith(".")])
        line(OK if n else WARN, label, "%d 个文件" % n)

    print("\n—— 7. 字体 ——")
    f1 = r"C:\Windows\Fonts\SourceHanSansCN-Heavy.otf"
    line(OK if os.path.exists(f1) else BAD, "SourceHanSansCN-Heavy", f1)
    line(OK if os.path.exists(r"C:\Windows\Fonts\msyhbd.ttc") else WARN, "Microsoft YaHei Bold",
         r"C:\Windows\Fonts\msyhbd.ttc")
    line(OK if os.path.exists(r"C:\Windows\Fonts\simsun.ttc") else WARN, "SimSun（面料成分图用）",
         r"C:\Windows\Fonts\simsun.ttc")

    if a.ps:
        print("\n—— 8. Photoshop ——")
        try:
            sys.path.insert(0, os.path.join(os.path.dirname(root), "ps-bridge", "src"))
            from ps_com import PSCom
            ps = PSCom()
            ps.connect()
            info = ps.run_jsx("'v=' + app.version + ' path=' + app.path").get("result")
            line(OK, "PS COM 通道", info)
        except Exception as exc:  # noqa: BLE001
            line(BAD, "PS COM 通道", "%s（先手动打开 Photoshop 再试）" % exc)

    print("\n结论：%s\n" % ("全部通过 ✅" if bad == 0 else "有 %d 项不通过 ❌" % bad))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
