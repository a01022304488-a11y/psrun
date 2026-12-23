# -*- coding: utf-8 -*-
"""finalize.py <需求编号> —— E8 交付收尾：上传附件 → 状态已输出 → 成品位置 → 读回确认

用法:
  python finalize.py 40            # 只传 JPG
  python finalize.py 40 --with-psd # 连 PSD 一起传（体积大，慢）
"""
import json
import os
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from suite import (read_feishu, txt, NODE, LARK_RUN, BASE_TOKEN, TABLE_ID,  # noqa: E402
                   out_folder_for, plan_out_abs, clean_src_path, OUT_ROOT)

CWD = "D:/psrun"
F_STATUS, F_IMG, F_LOC = "fldaK9YoEQ", "fldemLaAHT", "fldMzuVn2v"


def lark(args, timeout=600):
    return subprocess.run([NODE, LARK_RUN] + args, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", cwd=CWD, timeout=timeout)


def main():
    num = sys.argv[1]
    with_psd = "--with-psd" in sys.argv
    fresh = "--fresh" in sys.argv          # 重做场景：先清空旧附件再传，避免新旧混存
    # 2026-11-02（需求82-84）：飞书「档口名」空但素材路径在 <档口>/ 下（出久）→
    # 允许用 --out 指定成品目录，与 `suite.py --run --out` 同一路径，避免 finalize 回写错目录。
    out_arg = (sys.argv[sys.argv.index("--out") + 1]
               if "--out" in sys.argv and len(sys.argv) > sys.argv.index("--out") + 1 else "")
    row = read_feishu(num)
    rid = row.get("record_id")
    style = txt(row.get("款号")).strip()
    # 2026-10-28 用户规定（E95）：成品目录 = `<输出根>/<档口名><款号>`，与 suite.build_plan 同口径
    # 输出根 = suite.OUT_ROOT（D:/psrun/07_运行区/输出，可用 PSRUN_OUT_ROOT 覆盖）
    out = (out_arg.replace("\\", "/") if out_arg else
           (plan_out_abs(num) or
            ("%s/%s" % (OUT_ROOT, out_folder_for(
               txt(row.get("档口名")).strip(), style,
               clean_src_path(txt(row.get("素材路径")).strip()), need=num)))))
    print("需求 %s ｜ 款号 %s ｜ record %s ｜ 输出 %s" % (num, style, rid, out))

    exts = (".jpg", ".jpeg", ".png") + ((".psd",) if with_psd else ())
    files = sorted(f for f in os.listdir(out) if f.lower().endswith(exts))
    if not files:
        print("✗ 输出目录为空，停"); return 1

    # 2026-10-28 内网部署：离线模式不连飞书，只落交付清单
    if os.environ.get("PSRUN_OFFLINE") or os.environ.get("PSRUN_ROWS"):
        man = {"需求编号": num, "款号": style, "record_id": rid,
               "输出目录": out, "张数": len(files), "文件": files}
        p = os.path.join(out, "_交付清单.json")
        with open(p, "w", encoding="utf-8", errors="replace") as fh:
            json.dump(man, fh, ensure_ascii=False, indent=1)
        print("离线模式：跳过飞书上传，交付清单已写 %s（%d 张）" % (p, len(files)))
        return 0

    # 飞书 CLI 只允许上传工作区/临时目录内的文件 → 先镜像一份再传
    up = os.path.join(CWD, "upload", style).replace("\\", "/")
    os.makedirs(up, exist_ok=True)
    import shutil
    for f in files:
        shutil.copy2(os.path.join(out, f), os.path.join(up, f))
    print("待上传 %d 个文件（已镜像到 %s）" % (len(files), up))

    if fresh:
        r0 = lark(["base", "+record-batch-update", "--base-token", BASE_TOKEN,
                   "--table-id", TABLE_ID, "--json",
                   json.dumps({"update_records": {rid: {"成品图片": []}}},
                              ensure_ascii=False)])
        print("清空旧附件 rc=%s" % r0.returncode)
        if r0.returncode != 0:
            print("err:", (r0.stderr or r0.stdout or "")[:400])

    args = ["base", "+record-upload-attachment", "--base-token", BASE_TOKEN,
            "--table-id", TABLE_ID, "--record-id", rid, "--field-id", F_IMG]
    for f in files:
        args += ["--file", os.path.join(up, f).replace("\\", "/")]
    r = lark(args)
    print("上传 rc=%s" % r.returncode)
    if r.returncode != 0:
        print("err:", (r.stderr or r.stdout or "")[:600])
        return 1
    try:
        info = json.loads(r.stdout)
        n = len(info.get("data", {}).get("attachments") or info.get("attachments") or [])
        print("  已写入附件 %d 个" % n)
    except Exception:
        print("  ", (r.stdout or "")[:200])

    payload = json.dumps({"update_records": {rid: {
        "状态": ["已输出"], "成品位置": out.replace("/", "\\"),
    }}}, ensure_ascii=False)
    r = lark(["base", "+record-batch-update", "--base-token", BASE_TOKEN,
              "--table-id", TABLE_ID, "--json", payload])
    print("状态/位置 rc=%s" % r.returncode)
    if r.returncode != 0:
        print("err:", (r.stderr or r.stdout or "")[:600])
    return 0


if __name__ == "__main__":
    sys.exit(main())
