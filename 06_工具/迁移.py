# -*- coding: utf-8 -*-
"""06_工具/迁移.py —— 两台机器之间增量迁移（U 盘 / 网盘都行）

为什么不能直接整目录覆盖：两边都可能改过同一批文件（本机改了 api/web-ui，
对方改了 suite.py），覆盖会互相抹掉。所以分四步：

  ① 本机：   python 06_工具/迁移.py manifest
             生成 _迁移/本机清单.json（代码+资产 SHA256 快照）→ 拷到 U 盘

  ② 对方机： python 06_工具/迁移.py export E:\\_迁移 --base <清单.json>
             按清单只拷「新增 / 变了」的东西，代码全拷、资产只拷差异

  ③ 本机：   python 06_工具/迁移.py diff E:\\_迁移
             只读比对，输出差异表 + 冲突文件清单（不写任何文件）

  ④ 本机：   python 06_工具/迁移.py apply E:\\_迁移 --yes
             先备份到 _迁移/_backup_<时间>/ 再覆盖，最后自动检测残留旧路径

子命令：
  manifest [--no-assets]        生成本机清单
  export   <目标目录> [--base 清单.json] [--no-assets]
  diff     <来源目录>
  apply    <来源目录> [--yes]
"""
import hashlib
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---- 只迁移这些（相对项目根，正斜杠）----
CODE_DIRS = [
    ".workbuddy/skills",          # 项目级技能（随项目走）
    "00_文档",
    "06_工具",
    "07_运行区/api",
    "07_运行区/web-ui/src",
    "07_运行区/ps-bridge",
    "07_运行区/psrun/plans",
    "07_运行区/psrun/specs",
]
CODE_FILES = [
    ".gitignore", ".gitattributes",
    "07_运行区/web-ui/package.json", "07_运行区/web-ui/vite.config.js",
    "07_运行区/web-ui/index.html", "07_运行区/web-ui/smoke.mjs",
]
# 07_运行区 根下的散脚本与批处理（按扩展名收，不递归）
CODE_ROOT_GLOB = ("07_运行区", (".py", ".bat"))

ASSET_DIRS = ["02_母版库", "03_模板源"]

# 用户级技能：在 ~/.workbuddy/skills，不在项目内，要单独搬
USER_SKILLS = os.path.join(os.path.expanduser("~"), ".workbuddy", "skills")

# ---- 永远不迁移 ----
SKIP_DIR_NAMES = {
    "node_modules", "dist", "dist-dev", "__pycache__", ".git", ".venv", "venv",
    "_poc", "_bundle", "_pack", "_tmp", "derived", "bbox_cache", "crop", "mat",
    "输出", "out", "_backup", "99_软删除",
}
SKIP_EXT = {".pyc", ".pyo", ".log", ".tmp", ".bak"}
SKIP_NAME_PREFIX = ("~$", "._")


def norm(p):
    return p.replace("\\", "/")


def rel(p):
    return norm(os.path.relpath(p, ROOT))


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(chunk), b""):
            h.update(c)
    return h.hexdigest()


def walk(base):
    """遍历 base，跳过 SKIP_DIR_NAMES，产出绝对路径。"""
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames
                       if d not in SKIP_DIR_NAMES and not d.startswith("_backup")]
        for f in filenames:
            if f.startswith(SKIP_NAME_PREFIX):
                continue
            if os.path.splitext(f)[1].lower() in SKIP_EXT:
                continue
            yield os.path.join(dirpath, f)


def collect_code():
    """白名单内的代码文件，返回 {相对路径: 绝对路径}。"""
    out = {}
    for d in CODE_DIRS:
        p = os.path.join(ROOT, d)
        if not os.path.isdir(p):
            continue
        if d == "06_工具":
            for f in walk(p):
                out[rel(f)] = f
            continue
        for f in walk(p):
            out[rel(f)] = f
    for f in CODE_FILES:
        p = os.path.join(ROOT, f)
        if os.path.isfile(p):
            out[rel(p)] = p
    base, exts = CODE_ROOT_GLOB
    p = os.path.join(ROOT, base)
    if os.path.isdir(p):
        for f in os.listdir(p):
            fp = os.path.join(p, f)
            if os.path.isfile(fp) and os.path.splitext(f)[1].lower() in exts:
                out[rel(fp)] = fp
    return out


def collect_assets(hashes=True):
    out = {}
    for d in ASSET_DIRS:
        p = os.path.join(ROOT, d)
        if not os.path.isdir(p):
            continue
        for f in walk(p):
            r = rel(f)
            st = os.stat(f)
            item = {"size": st.st_size, "mtime": int(st.st_mtime)}
            if hashes:
                item["sha256"] = sha256(f)
            out[r] = item
    return out


def collect_user_skills():
    """~/.workbuddy/skills 下的技能，按 <技能名>/<相对路径> 收集。"""
    out = {}
    if not os.path.isdir(USER_SKILLS):
        return out
    for name in os.listdir(USER_SKILLS):
        d = os.path.join(USER_SKILLS, name)
        if not os.path.isdir(d):
            continue
        for f in walk(d):
            out[norm(os.path.join(name, os.path.relpath(f, d)))] = f
    return out


def snapshot(assets=True):
    files = collect_code()
    return {
        "root": ROOT,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "host": os.environ.get("COMPUTERNAME", "?"),
        "code": {r: {"size": os.path.getsize(p), "sha256": sha256(p)} for r, p in files.items()},
        "assets": collect_assets() if assets else {},
        "user_skills": {r: {"size": os.path.getsize(p), "sha256": sha256(p)}
                        for r, p in collect_user_skills().items()},
    }


# ------------------------------------------------------------------ manifest
def cmd_manifest(args):
    assets = "--no-assets" not in args
    print("扫描本机…（资产做 SHA256，2.8G 约 1–2 分钟）" if assets else "扫描本机…")
    snap = snapshot(assets)
    out_dir = os.path.join(ROOT, "_迁移")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "本机清单.json")
    json.dump(snap, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("代码   %5d 个" % len(snap["code"]))
    print("资产   %5d 个" % len(snap["assets"]))
    print("技能   %5d 个文件（用户级 ~/.workbuddy/skills）" % len(snap["user_skills"]))
    print("已写入 %s（%.1f KB）" % (path, os.path.getsize(path) / 1024))
    print("\n下一步：把这个文件拷到 U 盘，在另一台机器跑：")
    print("  python 06_工具/迁移.py export <U盘目录> --base <这个文件>")


# ------------------------------------------------------------------ export
def cmd_export(args):
    if not args:
        sys.exit("用法：export <目标目录> [--base 清单.json] [--no-assets]")
    dest = os.path.abspath(args[0])
    base_path = None
    do_assets = "--no-assets" not in args
    if "--base" in args:
        base_path = args[args.index("--base") + 1]

    base = {}
    if base_path and os.path.isfile(base_path):
        base = json.load(open(base_path, encoding="utf-8"))
        print("基准清单：%s（%s 于 %s）" % (os.path.basename(base_path),
                                          base.get("host", "?"), base.get("time", "?")))
    elif base_path:
        sys.exit("找不到基准清单：%s" % base_path)

    code_dst = os.path.join(dest, "code")
    n_code = 0
    for r, src in collect_code().items():
        dst = os.path.join(code_dst, r.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        n_code += 1
    print("代码   已拷 %d 个 → %s" % (n_code, code_dst))

    n_new = n_chg = 0
    changed_assets = []
    if do_assets:
        base_assets = base.get("assets", {})
        for r, src in ((rel(f), f) for d in ASSET_DIRS if os.path.isdir(os.path.join(ROOT, d))
                       for f in walk(os.path.join(ROOT, d))):
            st = os.stat(src)
            old = base_assets.get(r)
            if old and old.get("size") == st.st_size and old.get("sha256") == sha256(src):
                continue
            changed_assets.append(r)
            dst = os.path.join(dest, "assets", r.replace("/", os.sep))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            if old:
                n_chg += 1
            else:
                n_new += 1
        print("资产   变化 %d 个（新增 %d / 修改 %d）→ %s" % (n_new + n_chg, n_new, n_chg,
                                                          os.path.join(dest, "assets")))
        if not base_path:
            print("       ⚠ 未给 --base，已全量拷贝（会很大）")

    n_us = 0
    for r, src in collect_user_skills().items():
        dst = os.path.join(dest, "user_skills", r.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        n_us += 1
    print("技能   已拷 %d 个文件（用户级）→ %s" % (n_us, os.path.join(dest, "user_skills")))

    snap = snapshot(assets=False)
    snap["changed_assets"] = changed_assets
    json.dump(snap, open(os.path.join(dest, "来源清单.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("\n已写入 %s\\来源清单.json" % dest)
    print("下一步：U 盘拿回本机，跑 diff 先看差异")


# ------------------------------------------------------------------ diff
def cmd_diff(args):
    if not args:
        sys.exit("用法：diff <来源目录>")
    src_dir = os.path.abspath(args[0])
    man = os.path.join(src_dir, "来源清单.json")
    if not os.path.isfile(man):
        sys.exit("找不到 来源清单.json（%s）—— 先在对方机器跑 export" % src_dir)
    other = json.load(open(man, encoding="utf-8"))
    mine = snapshot(assets=False)

    code_dst = os.path.join(src_dir, "code")
    rows = []
    for r, info in sorted(other.get("code", {}).items()):
        src_file = os.path.join(code_dst, r.replace("/", os.sep))
        my = mine["code"].get(r)
        if not os.path.isfile(src_file):
            continue
        if not my:
            kind = "新增"
        elif my["sha256"] != info["sha256"]:
            kind = "冲突"
        else:
            kind = "相同"
        if kind != "相同":
            rows.append((kind, r, info, my))

    only_mine = [r for r in mine["code"] if r not in other.get("code", {})]

    print("=" * 78)
    print("来源：%s（%s 于 %s）" % (other.get("host", "?"), other.get("host", "?"), other.get("time", "?")))
    print("=" * 78)
    print("%-6s %-62s %s" % ("类型", "文件", "来源大小"))
    print("-" * 78)
    for kind, r, info, my in rows:
        print("%-6s %-62s %8d%s" % (kind, r, info["size"],
                                    "   ← 本机也有且不同" if kind == "冲突" else ""))
    print("-" * 78)
    print("新增 %d ｜ 冲突 %d ｜ 仅本机有 %d" % (
        sum(1 for x in rows if x[0] == "新增"),
        sum(1 for x in rows if x[0] == "冲突"),
        len(only_mine)))
    if only_mine[:8]:
        print("仅本机有（对方没有，apply 不会动它们）：")
        for r in only_mine[:8]:
            print("   ", r)

    us_rows = []
    for r, info in sorted((other.get("user_skills") or {}).items()):
        my = mine.get("user_skills", {}).get(r)
        if not my:
            us_rows.append(("新增", r))
        elif my["sha256"] != info["sha256"]:
            us_rows.append(("冲突", r))
    if us_rows:
        print("\n用户级技能差异 %d 个：" % len(us_rows))
        for k, r in us_rows[:15]:
            print("   %s  %s" % (k, r))

    ca = other.get("changed_assets") or []
    if ca:
        print("\n资产变化 %d 个：" % len(ca))
        for r in ca[:15]:
            print("   ", r)
        if len(ca) > 15:
            print("    … 另 %d 个" % (len(ca) - 15))

    report = os.path.join(ROOT, "_迁移", "差异报告.md")
    os.makedirs(os.path.dirname(report), exist_ok=True)
    with open(report, "w", encoding="utf-8") as f:
        f.write("# 迁移差异报告\n\n来源：%s（%s）\n\n" % (other.get("host"), other.get("time")))
        f.write("| 类型 | 文件 | 来源大小 |\n|---|---|---|\n")
        for kind, r, info, _ in rows:
            f.write("| %s | `%s` | %d |\n" % (kind, r, info["size"]))
        f.write("\n仅本机有 %d 个\n\n用户级技能差异：\n" % len(only_mine))
        for k, r in us_rows:
            f.write("- [%s] `%s`\n" % (k, r))
        f.write("\n资产变化 %d 个：\n" % len(ca))
        for r in ca:
            f.write("- `%s`\n" % r)
    print("\n报告已写入 %s" % report)
    if any(x[0] == "冲突" for x in rows):
        print("\n⚠ 有冲突文件（两边都改过）——apply 会用来源版本覆盖本机，"
              "覆盖前会自动备份。建议先逐个人工确认。")


# ------------------------------------------------------------------ apply
def cmd_apply(args):
    if not args:
        sys.exit("用法：apply <来源目录> [--yes]")
    src_dir = os.path.abspath(args[0])
    yes = "--yes" in args
    man = os.path.join(src_dir, "来源清单.json")
    if not os.path.isfile(man):
        sys.exit("找不到 来源清单.json")
    other = json.load(open(man, encoding="utf-8"))

    code_dst = os.path.join(src_dir, "code")
    mine = {r: i["sha256"] for r, i in snapshot(assets=False)["code"].items()}
    todo = []
    for r, info in other.get("code", {}).items():
        src_file = os.path.join(code_dst, r.replace("/", os.sep))
        if not os.path.isfile(src_file):
            continue
        if mine.get(r) != info["sha256"]:      # 只写有差异的：新增或冲突
            todo.append(r)
    assets = [r for r in (other.get("changed_assets") or [])
              if os.path.isfile(os.path.join(src_dir, "assets", r.replace("/", os.sep)))]
    mine_us = {r: i["sha256"] for r, i in collect_user_skills().items()}
    us_todo = []
    for r, info in (other.get("user_skills") or {}).items():
        src_file = os.path.join(src_dir, "user_skills", r.replace("/", os.sep))
        if os.path.isfile(src_file) and mine_us.get(r) != info["sha256"]:
            us_todo.append(r)

    if not yes:
        print("有差异的代码 %d 个（新增+冲突）、资产 %d 个、用户级技能 %d 个"
              % (len(todo), len(assets), len(us_todo)))
        for r in todo[:20]:
            print("   ", r)
        if len(todo) > 20:
            print("    … 另 %d 个" % (len(todo) - 20))
        print("\n被覆盖的文件会先备份到 _迁移/_backup_<时间>/")
        print("确认后加 --yes 重跑")
        return

    stamp = time.strftime("%Y%m%d_%H%M%S")
    bak = os.path.join(ROOT, "_迁移", "_backup_" + stamp)
    n_bak = n_new = 0
    for r in todo:
        src_file = os.path.join(code_dst, r.replace("/", os.sep))
        dst = os.path.join(ROOT, r.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.isfile(dst):
            b = os.path.join(bak, r.replace("/", os.sep))
            os.makedirs(os.path.dirname(b), exist_ok=True)
            shutil.copy2(dst, b)
            n_bak += 1
        else:
            n_new += 1
        shutil.copy2(src_file, dst)
    for r in assets:
        src_file = os.path.join(src_dir, "assets", r.replace("/", os.sep))
        dst = os.path.join(ROOT, r.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.isfile(dst):
            b = os.path.join(bak, r.replace("/", os.sep))
            os.makedirs(os.path.dirname(b), exist_ok=True)
            shutil.copy2(dst, b)
            n_bak += 1
        else:
            n_new += 1
        shutil.copy2(src_file, dst)
    for r in us_todo:
        src_file = os.path.join(src_dir, "user_skills", r.replace("/", os.sep))
        dst = os.path.join(USER_SKILLS, r.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.isfile(dst):
            b = os.path.join(bak, "user_skills", r.replace("/", os.sep))
            os.makedirs(os.path.dirname(b), exist_ok=True)
            shutil.copy2(dst, b)
            n_bak += 1
        else:
            n_new += 1
        shutil.copy2(src_file, dst)
    if us_todo:
        print("用户级技能写入 %d 个文件 → %s" % (len(us_todo), USER_SKILLS))

    print("已写入：覆盖 %d / 新增 %d" % (n_bak, n_new))
    if n_bak:
        print("备份在 %s" % bak)
    check_paths()


OLD_PATH_KEYS = ("C:/ceshi", "C:\\ceshi", "C:/tmp/psrun", "C:\\tmp\\psrun",
                 "ps-suite-mcp\\src", "ps-suite-mcp/src",
                 "C:/Users/Administrator", "C:\\Users\\Administrator")


def check_paths():
    """迁进来的代码如果还是旧机路径口径，会直接用错目录。这里直接查出来。

    只看 07_运行区（真正执行的代码）；06_工具 里的 build_deploy.py / 本脚本
    本来就带着旧路径当字符串用，不算问题。
    """
    print("\n检查残留旧路径…")
    bad = []
    for r, p in collect_code().items():
        if not r.endswith(".py") or not r.startswith("07_运行区/"):
            continue
        if r.endswith("迁移.py"):
            continue
        try:
            txt = open(p, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        hit = [k for k in OLD_PATH_KEYS if k in txt]
        if hit:
            bad.append((r, hit[:2]))
    if not bad:
        print("  ✅ 干净，没有旧机路径")
        return
    print("  ⚠ %d 个脚本还写着旧机路径：" % len(bad))
    for r, hit in bad[:12]:
        print("     %-52s %s" % (r, ", ".join(hit)))
    print("\n  处理：python 07_运行区/_fix_backslash.py   （本机自带的路径修复脚本）")


# ------------------------------------------------------------------
def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    cmd, args = sys.argv[1], sys.argv[2:]
    fn = {"manifest": cmd_manifest, "export": cmd_export,
          "diff": cmd_diff, "apply": cmd_apply}.get(cmd)
    if not fn:
        print(__doc__)
        return 1
    fn(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
