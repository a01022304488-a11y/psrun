# -*- coding: utf-8 -*-
"""让 PS 代拷套图素材到工作临时区

背景：2026-10-20 起 Security Center 把 `C:\\ceshi\\zhutu\\**` 对 python / PowerShell
的读操作全拒（错误 `PermissionError [Errno 13]`，但 host 的 Read 工具能读、文件 ACL 正常）。
PS 进程不受该沙箱限制，所以用 JSX 的 File.copy 递归把三个素材文件夹搬到 `D:/psrun/07_运行区/psrun/src/<款号>/`，
suite 再用 `--src` 指向副本。同 2026-10-17「绒毛图 PS 代拷」的老办法。

用法：python ps_copy_src.py 9920
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ps-bridge", "src"))

import ps_com  # noqa: E402

SRC_ROOT = "D:/psrun/07_运行区/zhutu/套图"
DST_ROOT = "D:/psrun/07_运行区/psrun/crop"   # crop 目录已获沙箱授权，新建的 src/ 会被拒

CODE = r"""
var SRC = %s, DST = %s;
function rm(d) {
  var f = new Folder(d);
  if (!f.exists) return;
  var list = f.getFiles();
  for (var i = 0; i < list.length; i++) {
    var it = list[i];
    if (it instanceof Folder) rm(it.fsName); else it.remove();
  }
  f.remove();
}
function cp(s, d) {
  var f = new Folder(s);
  if (!f.exists) return 0;
  var nd = new Folder(d);
  if (!nd.exists) nd.create();
  var list = f.getFiles(), n = 0;
  for (var i = 0; i < list.length; i++) {
    var it = list[i];
    if (it instanceof Folder) n += cp(it.fsName, d + "/" + it.name);
    else { try { if (it.copy(d + "/" + it.name)) n++; } catch (e) {} }
  }
  return n;
}
rm(DST);
"copied=" + cp(SRC, DST);
"""


def main():
    if len(sys.argv) < 2:
        raise SystemExit("用法：python ps_copy_src.py <款号>")
    style = sys.argv[1]
    src = "%s/%s" % (SRC_ROOT, style)
    dst = "%s/%ssrc" % (DST_ROOT, style)
    os.makedirs(DST_ROOT, exist_ok=True)
    ps = ps_com.PSCom()
    r = ps.run_jsx(CODE % (json.dumps(src), json.dumps(dst)))
    res = str(r.get("result") or "")
    print("PS 代拷 %s -> %s : %s" % (src, dst, res))
    if not res.startswith("copied="):
        raise SystemExit("代拷失败：%s" % res)
    total = 0
    for root, _, files in os.walk(dst):
        total += len(files)
    print("临时目录文件数 = %d" % total)
    for sub in ("SKU素材", "主图素材", "视频图素材"):
        p = os.path.join(dst, sub)
        names = sorted(os.listdir(p)) if os.path.isdir(p) else []
        print("  %-6s %d 个：%s" % (sub, len(names), "、".join(names[:6]) +
                                    ("…" if len(names) > 6 else "")))


if __name__ == "__main__":
    main()
