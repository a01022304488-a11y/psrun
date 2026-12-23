# -*- coding: utf-8 -*-
"""top_matrix.py —— 上衣「模板 × 款号」对照批跑（2026-11-05 用户需求 125-128）

做什么
    对指定需求（款号）× 指定主图1模板，各出一整套图，全部落在**一个对照文件夹**：
        <root>/<模板名>_<款号>/         例：S03_3015 / 空模板_3015
    每套 = top_suite 的完整 16 步（主图1–5、视频图1–5、长图、SKU 常规+加绒、吊牌、
    800白底、800透明）；详情页（790）**不搬**（E122：搬的是素材目录，会把素材里的 790 rename 走）。

口径
    · 入口只走 top_suite.build/run_step（T01：上衣不许走 suite.py）
    · 模板由参数强制覆盖飞书「主图1模板」，blank = 空模板
    · E120 批量纪律：单套遇错不停，记问题继续下一套；跑完写 _问题汇总.md
    · 每 5 套或 PS 内存 >5GB 重启 PS（进程级内存累积，关文档无效）

用法
    PY="C:/yingdaoRPA/ShadowBot/shadowbot-6.3.39/python/python.exe"
    $PY top_matrix.py --dry                       # 只看任务表
    $PY top_matrix.py                             # 全跑（断点续跑，已完成的套跳过）
    $PY top_matrix.py --style 832 --tpls S01      # 单套试跑
    $PY top_matrix.py --resume off                # 强制重出
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import traceback

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import suite  # noqa: E402
import top_suite  # noqa: E402  （它会把 ps-suite-mcp/src 加进 sys.path）
import ps_com  # noqa: E402

PS_EXE = (os.environ.get("PSRUN_PS_EXE")
          or r"C:\Photoshop\PS\Adobe Photoshop 2026\Photoshop.exe")
PS_RESTART_EVERY = int(os.environ.get("PSRUN_PS_RESTART_EVERY", "5"))
PS_MEM_LIMIT = float(os.environ.get("PSRUN_PS_MEM_LIMIT", "5.0"))

DEFAULT_ROOT = "D:/psrun/07_运行区/_归档/模板对照"   # 2026-11-21：输出区只留档口，对照图移出
DEFAULT_NUMS = "125,126,127,128"
DEFAULT_TPLS = "S01,S02,S03,S04,S05,S06,S07,blank"

# 尺寸口径（与 top_defaults.json 一致）
SIZE_OF = {
    "主图1": "side", "主图2": "side", "主图3": "side", "主图4": "side", "主图5": "side",
    "视频图1": (750, 1000), "视频图2": (750, 1000), "视频图3": (750, 1000),
    "视频图4": (750, 1000), "视频图5": (750, 1000),
    "长图": (800, 1200), "800白底": (800, 800),
}


def log(path, msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    try:
        with open(path, "a", encoding="utf-8", errors="replace") as fh:
            fh.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass


def job_name(tpl, style):
    return "%s_%s" % (tpl or "空模板", style)


def ps_mem_gb():
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Photoshop.exe", "/FO", "CSV", "/NH"],
                           capture_output=True, timeout=20)
        txt = (r.stdout or b"").decode("gbk", "ignore")
        for ln in txt.splitlines():
            if "Photoshop" not in ln:
                continue
            parts = [p.strip('" ') for p in ln.split('","')]
            kb = parts[-1].strip('" ').replace(",", "").replace(" K", "").strip()
            return int(kb) / 1024.0 / 1024.0
    except Exception:  # noqa: BLE001
        pass
    return 0.0


def ps_restart(logp):
    log(logp, "重启 PS（当前 %.1f GB）…" % ps_mem_gb())
    try:
        subprocess.run(["taskkill", "/F", "/IM", "Photoshop.exe"], capture_output=True, timeout=30)
    except Exception as exc:  # noqa: BLE001
        log(logp, "  关闭失败：%s" % str(exc)[:100])
    time.sleep(4)
    if not os.path.isfile(PS_EXE):
        log(logp, "  找不到 %s" % PS_EXE)
        return None
    try:
        subprocess.Popen([PS_EXE], close_fds=True)
    except Exception as exc:  # noqa: BLE001
        log(logp, "  启动失败：%s" % str(exc)[:120])
        return None
    t0 = time.time()
    while time.time() - t0 < 240:
        time.sleep(3)
        try:
            ps = ps_com.PSCom()
            ps.list_documents()
            log(logp, "  PS 就绪 %.0fs，内存 %.1f GB" % (time.time() - t0, ps_mem_gb()))
            return ps
        except Exception:  # noqa: BLE001
            continue
    log(logp, "  240s 内 COM 未连上")
    return None


def img_size(p):
    from PIL import Image
    with Image.open(p) as im:
        return im.size


def check_out(out, plan):
    """核对交付件齐不齐、尺寸对不对（返回 (missing, bad_size, files)）"""
    missing, bad = [], []
    expect = []
    for lab in ("主图1", "主图2", "主图3", "主图4", "主图5",
                "视频图1", "视频图2", "视频图3", "视频图4", "视频图5", "长图", "800白底"):
        expect.append((lab + ".jpg", SIZE_OF[lab]))
    expect.append(("800透明.png", (800, 800)))
    expect.append(("0吊牌.jpg", (460, 460)))
    for s in plan["steps"]:
        if s["kind"] == "minimal" and s.get("tpl") == "sku_flame4":
            for it in s["items"]:
                expect.append((it["file"], (800, 800)))
    tpl_name = plan["tpl1"] or top_suite.DEF["categories"]["主图1"]["default"]
    expect.append(("主图1_%s_1比1.psd" % tpl_name, None))

    files = 0
    for name, size in expect:
        p = os.path.join(out, name)
        if not os.path.exists(p):
            missing.append(name)
            continue
        files += 1
        if size is None:
            continue
        want = (plan["side"], plan["side"]) if size == "side" else size
        try:
            got = img_size(p)
            if tuple(got) != tuple(want):
                bad.append("%s %dx%d ≠ %dx%d" % (name, got[0], got[1], want[0], want[1]))
        except Exception as exc:  # noqa: BLE001
            bad.append("%s 打不开 %r" % (name, exc))
    return missing, bad, files


def run_one(ps, num, style, tpl, root, logp, v3tpl=None):
    name = job_name(tpl, style)
    out = os.path.join(root, name).replace("\\", "/")
    os.makedirs(out, exist_ok=True)
    rec = {"name": name, "num": str(num), "style": style, "tpl": tpl or "blank",
           "v3tpl": v3tpl, "out": out, "ok": False, "steps": [], "issues": [], "warnings": []}
    try:
        plan = top_suite.build(num, out=out, tpl=tpl or "blank", v3tpl=v3tpl)
    except Exception as exc:  # noqa: BLE001
        rec["issues"].append("build 失败：%r" % exc)
        return rec
    rec["warnings"] += plan.get("warnings") or []
    if plan.get("missing"):
        rec["issues"].append("缺料：%s" % "；".join(plan["missing"]))
        log(logp, "  ✗ 缺料：%s" % "；".join(plan["missing"]))
        return rec

    for s in plan["steps"]:
        t0 = time.time()
        try:
            ok, msg = top_suite.run_step(ps, s, plan)
        except Exception as exc:  # noqa: BLE001  E120 遇错不停
            ok, msg = False, repr(exc)[:300]
        rec["steps"].append({"label": s["label"], "ok": bool(ok),
                             "sec": round(time.time() - t0, 1), "msg": msg})
        if not ok:
            rec["issues"].append("%s：%s" % (s["label"], msg))
            log(logp, "  ✗ %-22s %s" % (s["label"], msg))
        else:
            title = re.sub(r"\s+", " ", s["label"])
            log(logp, "  ✓ %-22s %5.1fs" % (title, time.time() - t0))

    missing, bad, files = check_out(out, plan)
    if missing:
        rec["issues"].append("缺文件：%s" % "、".join(missing))
    if bad:
        rec["issues"].append("尺寸不符：%s" % "、".join(bad))
    rec["files"] = files
    rec["ok"] = (not rec["issues"])
    rec["qc"] = {"missing": missing, "bad_size": bad, "files": files}
    return rec


def write_summary(root, results):
    ok = [r for r in results if r.get("ok")]
    bad = [r for r in results if not r.get("ok")]
    L = ["# 上衣「模板 × 款号」对照批跑 · 问题汇总", "",
         "生成时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"),
         "对照目录：`%s`" % root, "",
         "| 套 | 需求 | 款号 | 模板 | 状态 | 文件数 | 问题 |", "|---|---|---|---|---|---|---|"]
    for r in sorted(results, key=lambda x: (x["style"], x["tpl"])):
        L.append("| %s | %s | %s | %s | %s | %s | %s |"
                 % (r["name"], r["num"], r["style"], r["tpl"],
                    "✅" if r.get("ok") else "❌", r.get("files", "-"),
                    "<br>".join(r.get("issues") or []) or "-"))
    L += ["", "## 统计", "",
          "- 共 %d 套，成功 %d，失败 %d" % (len(results), len(ok), len(bad))]
    warns = [(r["name"], w) for r in results for w in (r.get("warnings") or [])]
    if warns:
        L += ["", "## 警告（不影响交付，但需知情）", ""]
        for n, w in warns:
            L.append("- `%s`：%s" % (n, w))
    p = os.path.join(root, "_问题汇总.md")
    with open(p, "w", encoding="utf-8", errors="replace") as fh:
        fh.write("\n".join(L) + "\n")
    return p, len(ok), len(bad)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nums", default=DEFAULT_NUMS)
    ap.add_argument("--tpls", default=DEFAULT_TPLS)
    ap.add_argument("--style", default="", help="只跑某款号")
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--resume", default="on", choices=["on", "off"])
    ap.add_argument("--v3tpls", default="",
                    help="视频图3 模板按模板顺序**交替**使用，例 S01,S02（空=用飞书字段）")
    a = ap.parse_args()

    root = a.root.replace("\\", "/").rstrip("/")
    os.makedirs(root, exist_ok=True)
    logp = os.path.join(root, "_run.log")
    status_p = os.path.join(root, "_status.json")
    status = {}
    if os.path.exists(status_p):
        try:
            status = json.load(open(status_p, encoding="utf-8", errors="replace"))
        except Exception:  # noqa: BLE001
            status = {}

    tasks = []
    for num in [x.strip() for x in a.nums.split(",") if x.strip()]:
        row = suite.read_feishu(num)
        if not row:
            print("飞书无需求 %s" % num)
            continue
        style = suite.txt(row.get("款号")).strip()
        if a.style and style != a.style:
            continue
        for t in [x.strip() for x in a.tpls.split(",") if x.strip()]:
            tpl = top_suite.norm_tpl(t)
            v3 = a.v3tpls.split(",")[len(tasks) % len(a.v3tpls.split(","))] \
                if a.v3tpls else None
            tasks.append((num, style, tpl, v3))

    print("对照目录：%s" % root)
    print("任务 %d 套：%s" % (len(tasks), "，".join(
        job_name(t, s) + ("[v3=%s]" % v if v else "") for _, s, t, v in tasks)))
    if a.dry:
        return 0

    results, ps, runs = [], None, 0
    for num, style, tpl, v3tpl in tasks:
        name = job_name(tpl, style)
        if a.resume == "on" and status.get(name, {}).get("ok"):
            print("跳过（已完成）：%s" % name)
            results.append(status[name])
            continue
        log(logp, "▶ %s（需求 %s）" % (name, num))
        if ps is None:
            try:
                ps = ps_com.PSCom()
                ps.list_documents()
            except Exception as exc:  # noqa: BLE001
                log(logp, "连 PS 失败：%r → 重启" % (exc,))
                ps = ps_restart(logp)
                if ps is None:
                    results.append({"name": name, "num": num, "style": style, "tpl": tpl or "blank",
                                    "out": os.path.join(root, name), "ok": False,
                                    "issues": ["PS 不可用"], "warnings": [], "files": 0})
                    continue
        t0 = time.time()
        try:
            rec = run_one(ps, num, style, tpl, root, logp, v3tpl=v3tpl)
        except Exception as exc:  # noqa: BLE001
            rec = {"name": name, "num": num, "style": style, "tpl": tpl or "blank",
                   "out": os.path.join(root, name), "ok": False,
                   "issues": ["异常：%r" % exc + "\n" + traceback.format_exc()[-500:]],
                   "warnings": [], "files": 0}
        rec["sec"] = round(time.time() - t0, 1)
        log(logp, "%s %s  %d 文件  %.1f 分钟%s"
            % ("✔" if rec.get("ok") else "✘", name, rec.get("files", 0),
               rec["sec"] / 60.0, "" if rec.get("ok") else "  " + "；".join(rec.get("issues") or [])))
        results.append(rec)
        status[name] = rec
        tmp = status_p + ".tmp"
        with open(tmp, "w", encoding="utf-8", errors="replace") as fh:
            json.dump(status, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, status_p)

        runs += 1
        if (PS_RESTART_EVERY and runs >= PS_RESTART_EVERY) or (PS_MEM_LIMIT and ps_mem_gb() >= PS_MEM_LIMIT):
            ps = ps_restart(logp)
            runs = 0

    p, nok, nbad = write_summary(root, list(status.values()) or results)
    log(logp, "完成 %d 套：成功 %d / 失败 %d → %s" % (len(results), nok, nbad, p))
    return 0


if __name__ == "__main__":
    sys.exit(main())
