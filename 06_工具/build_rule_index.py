# -*- coding: utf-8 -*-
"""生成「规则总索引」：00_文档/规则总索引-按编号.md + 规则总索引.html

用法：
    ..\\07_运行区\\.venv\\Scripts\\python.exe 06_工具\\build_rule_index.py

数据来源：
  · 规则本体：00_文档/rules/*.md 的二级/三级标题（E/G/T/W/B 五套编号）
  · E 系列落地状态：后台 /api/rules/doc（与「规则库」页同源，四档 + 已作废）

四档口径（与 api/server.py 一致，不要简化成「已落地/仅文档」两档）：
  full  闭环        代码里有该编号 + check_suite 有同名验收
  code  只有代码    代码里有该编号，check_suite 没有（工序类规则本该如此）
  check 只有验收    check_suite 有，代码里没留编号注释
  doc   仅文档      两边都没有，靠目检
  dead  已作废      标题/正文前 80 字出现「作废 / 已废弃 / 不再适用」
"""
import json
import os
import re
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DOC = os.path.join(os.path.dirname(HERE), "00_文档")
RULES = os.path.join(DOC, "rules")
API = "http://127.0.0.1:8765/api/rules/doc"

STAGE = {
    "full": ("闭环", "full"),
    "code": ("只有代码", "code"),
    "check": ("只有验收", "check"),
    "doc": ("仅文档", "doc"),
    "dead": ("已作废", "dead"),
    # 2026-11-26：不再把「无法自动判定」的规则挂在「仅文档」上，
    # 由 psrun/rule_registry.py 给明确归属（人工确认 / 并入他条）
    "manual": ("人工确认", "manual"),
    "merged": ("已并入", "merged"),
}

SERIES = [
    ("E", "通用纪律 / 裤子老线", "上架图-出图纪律与自检清单.md", "#1f6f5c"),
    ("G", "新模板裤子线", "新模板裤子-规则.md", "#2f6f9f"),
    ("T", "上衣线", "上衣-规则.md", "#8a5a2b"),
    # 2026-12-04 合并：W00–W08 已并入 上衣-规则.md §三，不再是独立文件
    ("W", "上衣白底图", "上衣-规则.md", "#7a4a7a"),
    ("B", "单张主图错误案例库", "主图制作-完整作业手册.md", "#8a3a3a"),
]


def clean(t):
    t = t.strip()
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"~~(.+?)~~", r"\1", t)
    t = re.sub(r"`(.+?)`", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip(" -—·")
    return t


def parse(fn, prefix):
    p = os.path.join(RULES, fn)
    out, seen = [], set()
    if not os.path.exists(p):
        return out
    for line in open(p, encoding="utf-8"):
        m = re.match(r"^(#{2,4})\s+(%s\d+(?:\.\d+)?[a-z]?)\s*(.*)$" % prefix, line)
        if not m:
            continue
        code, title = m.group(2), clean(m.group(3))
        if code in seen:
            continue
        seen.add(code)
        out.append({
            "code": code,
            "title": title.replace("|", "／"),
            "sub": "." in code,
            "dead": bool(re.search(r"作废|废弃|已停用", title)),
        })
    return out


def sortkey(c):
    m = re.match(r"([A-Z])(\d+)(?:\.(\d+))?(.*)", c)
    return (m.group(1), int(m.group(2)), int(m.group(3) or 0), m.group(4) or "")


def load_status():
    try:
        with urllib.request.urlopen(API, timeout=20) as fh:
            d = json.load(fh)
        return {it["code"]: it for it in (d.get("items") or [])}, d.get("stages") or {}
    except Exception as exc:  # noqa: BLE001
        print("· 服务未响应（%s），改为进程内调用 rules_doc()" % type(exc).__name__)
    # 2026-12-04：服务没起时不再直接放弃（那样会把所有 E 判成「仅文档」写进索引）
    try:
        import sys
        api = os.path.join(os.path.dirname(HERE), "07_运行区")
        for x in (api, os.path.join(api, "api")):
            if x not in sys.path:
                sys.path.insert(0, x)
        import server  # noqa: E402
        d = server.rules_doc()
        return {it["code"]: it for it in (d.get("items") or [])}, d.get("stages") or {}
    except Exception as exc:  # noqa: BLE001
        print("! 进程内调用也失败（%s）；E 状态将不可信，索引未写入前请先起服务"
              % type(exc).__name__)
        return {}, {}


def build():
    status, stages = load_status()
    groups = []
    for pre, desc, fn, color in SERIES:
        rows = []
        for it in sorted(parse(fn, pre), key=lambda x: sortkey(x["code"])):
            if pre == "E":
                st = status.get(it["code"]) or {}
                label, key = STAGE.get(st.get("stage") or "doc", ("仅文档", "doc"))
            else:
                label, key = ("已作废", "dead") if it["dead"] else ("—", "none")
            rows.append(dict(it, status=label, k=key))
        groups.append({"key": pre, "desc": desc, "file": fn, "color": color, "rows": rows})
    return groups, stages


# ── Markdown ────────────────────────────────────────────────────────────────
def write_md(groups, stages):
    L = []
    L.append("# 规则总索引 · 按编号\n")
    L.append("> 由 `06_工具/build_rule_index.py` 从 `rules/` 自动生成。规则本体在各文件里，"
             "本页只做索引与状态汇总，不是第二份规则。\n")
    L.append("## 0. 编号体系\n")
    L.append("| 系列 | 含义 | 文件 | 条数 |")
    L.append("|---|---|---|---|")
    for g in groups:
        L.append("| **%s** | %s | `%s` | %d |" % (g["key"], g["desc"], g["file"], len(g["rows"])))
    L.append("")
    L.append("E / G / T / W 是硬判据；B 是案例库，不单独判红。")
    L.append("")
    if stages:
        L.append("### E 系列落地情况（后台「规则库」页同源，%d 条）\n" % sum(stages.values()))
        L.append("| 档 | 含义 | 条数 |")
        L.append("|---|---|---|")
        for k, name, note in [
            ("full", "闭环", "代码里有该编号 + `check_suite` 有同名验收"),
            ("code", "只有代码", "代码里有该编号，`check_suite` 没有（工序类规则本该如此）"),
            ("check", "只有验收", "`check_suite` 有，代码里没留编号注释"),
            ("manual", "人工确认", "天生无法自动判定（目检/审美/一次性记录）→ 已登记「看什么」，验收时逐条确认"),
            ("merged", "已并入", "该条的验收已并入另一个 E 编号，不重复造闸"),
            ("doc", "仅文档", "两边都没有、也没有人工确认登记（应为 0）"),
            ("dead", "已作废", "标题或正文前 80 字写了作废，或登记表标 dead"),
        ]:
            L.append("| %s | %s | %d |" % (name, note, stages.get(k, 0)))
        L.append("")
    for g in groups:
        L.append("\n---\n")
        L.append("## %s 系列 · %s（%d 条）\n" % (g["key"], g["desc"], len(g["rows"])))
        L.append("| 编号 | 规则 | 状态 |")
        L.append("|---|---|---|")
        for r in g["rows"]:
            ind = "　" if r["sub"] else ""
            L.append("| %s`%s` | %s%s | %s |" % (ind, r["code"], ind, r["title"], r["status"]))
    p = os.path.join(DOC, "规则总索引-按编号.md")
    open(p, "w", encoding="utf-8").write("\n".join(L) + "\n")
    return p


# ── HTML ────────────────────────────────────────────────────────────────────
TPL = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>规则总索引 · psrun</title>
<style>
:root{--bg:#f6f7f6;--panel:#fff;--line:#e3e6e4;--line2:#eef0ee;--text:#1d2320;
--muted:#5d6763;--faint:#8b9691;--accent:#1f6f5c;--accent-soft:#e8f2ee}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);
font:14px/1.55 -apple-system,"Segoe UI","Microsoft YaHei",system-ui,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:26px 22px 60px}
h1{font-size:20px;margin:0 0 4px;letter-spacing:.2px}
.sub{color:var(--muted);font-size:12.5px;margin-bottom:16px}
.sub code{background:#ecefed;padding:1px 5px;border-radius:4px;font-size:12px}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin-bottom:14px}
.legend b{font-weight:600}
.sys{display:grid;grid-template-columns:repeat(6,1fr);gap:9px;margin-bottom:16px}
@media(max-width:1000px){.sys{grid-template-columns:repeat(3,1fr)}}
.syscard{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:10px 12px;
cursor:pointer;transition:.15s;border-top:3px solid var(--c,#ccc)}
.syscard:hover{border-color:#cfd5d2;transform:translateY(-1px)}
.syscard.on{box-shadow:0 0 0 2px var(--accent-soft) inset;border-color:var(--c)}
.syscard .k{font-size:17px;font-weight:700;color:var(--c)}
.syscard .d{font-size:11.5px;color:var(--muted);margin-top:1px}
.syscard .n{font-size:11px;color:var(--faint);margin-top:5px}
.bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
input[type=search]{flex:1;min-width:220px;padding:8px 11px;border:1px solid var(--line);
border-radius:8px;background:var(--panel);font:inherit;outline:none}
input[type=search]:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}
.seg{display:flex;background:var(--panel);border:1px solid var(--line);border-radius:8px;overflow:hidden}
.seg button{border:0;background:none;padding:7px 10px;font:inherit;font-size:12.5px;
color:var(--muted);cursor:pointer}
.seg button+button{border-left:1px solid var(--line2)}
.seg button.on{background:var(--accent);color:#fff}
.count{color:var(--faint);font-size:12px;margin-bottom:8px}
table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);
border-radius:10px;overflow:hidden}
th{background:#f2f4f2;text-align:left;font-size:12px;color:var(--muted);font-weight:600;
padding:8px 12px;border-bottom:1px solid var(--line)}
td{padding:6px 12px;border-bottom:1px solid var(--line2);vertical-align:top;font-size:13px}
tr:last-child td{border-bottom:0}
tbody tr:hover{background:#fafbf9}
td.c{white-space:nowrap;width:92px;font-weight:600;color:var(--accent)}
td.c.sub{color:var(--muted);font-weight:500;padding-left:26px}
td.s{white-space:nowrap;width:96px;text-align:right;font-size:12px}
.pill{display:inline-block;padding:1px 7px;border-radius:20px;font-size:11.5px;line-height:1.7}
.pill.full{background:#e2f2ea;color:#146b4f}
.pill.code{background:#e6eef8;color:#245f96}
.pill.check{background:#fbf1dc;color:#8a6414}
.pill.doc{background:#f1f3f2;color:#6b7671}
.pill.manual{background:#f3ecf8;color:#6b3fa0}
.pill.merged{background:#e9f0ee;color:#41695e}
.pill.dead{background:#fbeeee;color:#a33;text-decoration:line-through}
tr.dead td.t{color:var(--faint);text-decoration:line-through}
.empty{padding:40px;text-align:center;color:var(--faint);background:var(--panel);
border:1px solid var(--line);border-radius:10px}
.note{margin-top:16px;font-size:12px;color:var(--faint);line-height:1.7}
</style>
</head>
<body>
<div class="wrap">
  <h1>规则总索引 · 按编号</h1>
  <div class="sub">来源 <code>psrun/00_文档/rules/</code>，由 <code>06_工具/build_rule_index.py</code> 生成。规则本体在各文件里，本页只做索引与状态汇总。</div>

  <div class="legend">
    <span><b>闭环</b> 代码 + 验收</span>
    <span><b>只有代码</b> 引擎里有、无出图后验收</span>
    <span><b>只有验收</b> check_suite 有、代码无编号</span>
    <span><b>仅文档</b> 两边都没有</span>
    <span><b>已作废</b></span>
  </div>

  <div class="sys" id="sys"></div>

  <div class="bar">
    <input type="search" id="q" placeholder="搜索编号或关键词，如 背景、位移、SKU、E165、G24">
    <div class="seg" id="seg">
      <button data-k="" class="on">全部</button>
      <button data-k="full">闭环</button>
      <button data-k="code">只有代码</button>
      <button data-k="check">只有验收</button>
      <button data-k="doc">仅文档</button>
      <button data-k="dead">已作废</button>
    </div>
  </div>

  <div class="count" id="count"></div>
  <div id="list"></div>

  <div class="note">
    E 系列状态来自后台 <code>/api/rules/doc</code>（与「规则库」页同源）；G / T / W / B 没有代码引用检测，只按标题里的「作废」标记。<br>
    「仅文档」不等于无效——它是等人工目检的判据；「只有代码」多见于投料前工序规范（如 E10），本来就不该有出图后验收。
  </div>
</div>

<script>
const DATA = __DATA__;
const STAGES = __STAGES__;
let active = 'ALL', st = '';
const $ = s => document.querySelector(s);

function renderSys(){
  const total = DATA.reduce((a,g)=>a+g.rows.length,0);
  $('#sys').innerHTML = DATA.map(g=>`<div class="syscard ${active===g.key?'on':''}" data-key="${g.key}" style="--c:${g.color}">
      <div class="k">${g.key}</div><div class="d">${g.desc}</div>
      <div class="n">${g.rows.length} 条</div></div>`).join('')
    + `<div class="syscard ${active==='ALL'?'on':''}" data-key="ALL" style="--c:#444">
      <div class="k">全部</div><div class="d">五套编号合看</div><div class="n">${total} 条</div></div>`;
  $('#sys').querySelectorAll('.syscard').forEach(el=>{
    el.onclick=()=>{active=el.dataset.key;renderSys();renderList();};
  });
}
function renderList(){
  const q=$('#q').value.trim().toLowerCase();
  const groups = active==='ALL'?DATA:DATA.filter(g=>g.key===active);
  let html='',shown=0;
  for(const g of groups){
    const rows=g.rows.filter(r=>{
      if(st&&r.k!==st)return false;
      if(!q)return true;
      return (r.code+' '+r.title).toLowerCase().includes(q);
    });
    shown+=rows.length;
    if(!rows.length)continue;
    html+=`<table style="margin-bottom:14px"><thead><tr>
      <th style="width:92px">编号</th><th>规则</th><th style="width:96px;text-align:right">状态</th>
      </tr></thead><tbody>`+rows.map(r=>`<tr class="${r.k==='dead'?'dead':''}">
      <td class="c ${r.sub?'sub':''}">${r.code}</td><td class="t">${r.title||'（无标题）'}</td>
      <td class="s">${r.status==='—'?'':`<span class="pill ${r.k}">${r.status}</span>`}</td>
      </tr>`).join('')+'</tbody></table>';
  }
  $('#list').innerHTML = shown?html:'<div class="empty">没有匹配的规则</div>';
  $('#count').textContent = `显示 ${shown} 条`+(q?`（搜索「${$('#q').value}」）`:'')+(st?`（状态：${$('#seg button.on').textContent}）`:'');
}
$('#q').oninput=renderList;
$('#seg').querySelectorAll('button').forEach(b=>{
  b.onclick=()=>{
    $('#seg').querySelectorAll('button').forEach(x=>x.classList.remove('on'));
    b.classList.add('on');st=b.dataset.k;renderList();
  };
});
renderSys();renderList();
</script>
</body>
</html>
"""


def write_html(groups, stages):
    data = json.dumps(groups, ensure_ascii=False)
    html = TPL.replace("__DATA__", data).replace("__STAGES__", json.dumps(stages, ensure_ascii=False))
    p = os.path.join(DOC, "规则总索引.html")
    open(p, "w", encoding="utf-8").write(html)
    return p


if __name__ == "__main__":
    g, s = build()
    print("Markdown:", write_md(g, s))
    print("HTML    :", write_html(g, s))
    print("条数    :", {x["key"]: len(x["rows"]) for x in g})
    print("E 分档  :", s)
