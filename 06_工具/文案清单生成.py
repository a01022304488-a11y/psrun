# -*- coding: utf-8 -*-
"""按母版 spec 生成「标题文案」清单，供厅长按顺序校对。

输出：psrun/00_文档/docs/模板文案-逐套清单.md

分栏口径
  big   大字层 = 层名含「标题」 或 字号 ≥40  → 标题/主文案
  small 小字层 = 其余中文
  badge 加绒徽章 = 含 加绒/常规/保暖/抗寒/可选/℃/厚款供选，或层名带「火焰」
  en    英文层 = 层名含 英文/拼音，或字母多于汉字

顺序
  vis  视觉序 = 按 y 分簇成行、行内按 x，行自上而下（推荐）
  num  层号序 = 层名末尾 -NN 升序
  每字给「层号」，正文附 ASCII 版式图，厅长只需报数字顺序。
"""
import json, os, re

SPEC = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '07_运行区', 'psrun', 'specs')
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '00_文档', 'docs', '模板文案-逐套清单.md')
ORDER_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '07_运行区', 'psrun', '文案层序.json')

CJK = re.compile(r'[\u4e00-\u9fff]')
EN = re.compile(r'[A-Za-z]')
BADGE_KW = ('加绒', '常规', '保暖', '抗寒', '可选', '厚款供选', '℃')
PUNCT = re.compile(r'^[^\w\u4e00-\u9fff]+$')
COLOR = re.compile(r'^(藏青|酒红|卡其|燕麦|深灰|浅灰|米白|黑|白|蓝|黑|灰|米|咖|杏|粉|绿|红|驼|棕|紫|黄)色$')
EN_KW = ('英文', '拼音', 'English')


def is_en(s):
    s = s or ''
    return len(EN.findall(s)) > len(CJK.findall(s))


def classify(leaf, text, size, th=40):
    if any(k in leaf for k in EN_KW) or is_en(text):
        return 'en'
    if any(k in text for k in BADGE_KW) or '火焰' in leaf or COLOR.match(text):
        return 'badge'
    if '标题' in leaf or size >= th:
        return 'big'
    return 'small'


def num_of(leaf):
    m = re.search(r'[-_](\d{1,2})$', leaf)
    return int(m.group(1)) if m else 0


def load(master):
    d = json.load(open(os.path.join(SPEC, master + '.json'), encoding='utf-8'))
    items = []
    for l in d['layers']:
        if l.get('kind') != 'TEXT' or not l.get('visible'):
            continue
        leaf = l['path'].split('/')[-1]
        text = re.sub(r'\s+', ' ', (l.get('text') or '')).strip()
        if not text or PUNCT.match(text):
            continue
        x1, y1, x2, y2 = [float(v) for v in l['bounds']]
        size = float(l.get('size') or 0)
        items.append(dict(leaf=leaf, text=text, size=size, x=x1, y=y1, y2=y2,
                          h=max(1.0, y2 - y1), kind=None, num=num_of(leaf)))
    # 大字阈值取本母版最大中文字号的 50%（不低于 22），避免绝对 pt 误判
    cn = [i['size'] for i in items if CJK.search(i['text'])]
    th = max(22.0, 0.5 * max(cn)) if cn else 40.0
    for i in items:
        i['kind'] = classify(i['leaf'], i['text'], i['size'], th)
    return d, items


def rows_of(its):
    """按 y 聚成行，返回 [[item,...], ...]，行自上而下。"""
    out, row = [], []
    for it in sorted(its, key=lambda i: (i['y'], i['x'])):
        if row and it['y'] > row[0]['y'] + 0.55 * max(row[0]['h'], 1):
            out.append(sorted(row, key=lambda i: i['x']))
            row = [it]
        else:
            row.append(it)
    if row:
        out.append(sorted(row, key=lambda i: i['x']))
    return out


def merge(row):
    """同一行内 x 相邻且字号相近的字层合并成词。返回 [(词, 首字层号)]。"""
    words, cur = [], []
    for it in sorted(row, key=lambda i: i['x']):
        if cur:
            p = cur[-1]
            gap = it['x'] - p['x']
            same_size = abs(it['size'] - p['size']) <= 0.25 * max(it['size'], 1)
            if gap <= 1.35 * max(it['size'], 1) and same_size:
                cur.append(it); continue
            words.append(cur); cur = [it]
        else:
            cur = [it]
    if cur:
        words.append(cur)
    return [(''.join(i['text'] for i in w), w[0]['num']) for w in words]


def vis_order(its):
    return [i for r in rows_of(its) for i in r]


def row_text(its, W):
    """按视觉行输出：同行内 x 间隔 >10% 画布宽 → 断成不同列段，用 ／ 分隔。"""
    out = []
    for r in rows_of(its):
        words = merge(r)
        nums = ','.join(str(n or '-') for _, n in words)
        out.append(f'y≈{r[0]["y"]:.0f}：{" ／ ".join(w for w, _ in words)}　（层号 {nums}）')
    return out


SUSPECT = {
    'M11': '✅ 已定：标题=美式工装裤（旧硬编码指向不存在的层，已修）',
    'M14': '✅ 已定：21pt「专柜品质 柔软亲肤」按副标题，不改',
    'M15': '✅ 已定：同上',
    'M24': '✅ 已定：老钱风羊毛裤（旧硬编码层名失效，已修）',
    'M38': '✅ 已定：只换「美式潮牌」，37pt「显瘦显高」为卖点',
    'M40': '✅ 已定：标题=青花瓷，其余保持原文',
    'M41': '✅ 已定：标题=博澳绒加厚阔腿裤（3 字 + 加厚 2 + 阔腿裤 3）',
    'M51': '✅ 已定：标题=舒适纯棉，38pt「阔腿显瘦」按卖点',
    'M52': '✅ 已定：标题=直筒裤松弛老钱风（3 + 2 + 3）',
    'M57': '✅ 已定：两层都算标题（35pt / 34pt）',
    'M69': '✅ 已定：空模板，不加任何字',
    'M71': '✅ 已定：标题=三色可选，色名/加绒不动',
    'M76': '✅ 已定：标题=舒适百搭，面料/卖点不动',
    'M77': '✅ 已定：纯徽章模板，无标题',
}


def main():
    names = sorted([f[:-5] for f in os.listdir(SPEC) if re.fullmatch(r'M\d+\.json', f)],
                   key=lambda s: int(re.search(r'\d+', s).group()))
    blocks, flags, OVERVIEW = [], [], []
    try:
        ORDER_MAP = {k: v for k, v in json.load(open(ORDER_JSON, encoding='utf-8')).items()
                     if not str(k).startswith('_')}
    except Exception:  # noqa: BLE001
        ORDER_MAP = {}
    for m in names:
        d, items = load(m)
        W, H = d['canvas']
        big_all = [i for i in items if i['kind'] == 'big']
        mx = max((i['size'] for i in big_all), default=0)
        big = [i for i in big_all if i['size'] >= 0.6 * mx] if mx else []
        sub = [i for i in big_all if i not in big]
        small = [i for i in items if i['kind'] == 'small']
        badge = [i for i in items if i['kind'] == 'badge']
        en = [i for i in items if i['kind'] == 'en']
        vo = vis_order(big)
        s_vis = ''.join(w for r in rows_of(big) for w, _ in merge(r))
        if ORDER_MAP.get(m, {}).get('copy'):      # 厅长已定序的母版，以表为准
            s_vis = ORDER_MAP[m]['copy']
        s_num = ''.join(i['text'] for i in sorted(big, key=lambda i: (i['num'] or 999, i['x'])))
        diff = s_vis != s_num
        if diff:
            flags.append((m, s_num, s_vis, len(big)))
        per = ' / '.join(''.join(w for w, _ in merge(r)) for r in rows_of(big)) if big else ''
        if ORDER_MAP.get(m, {}).get('copy'):
            per = ORDER_MAP[m]['copy']      # 已定序：整串即标题，行结构见备注
        note = SUSPECT.get(m, '')
        if sub:
            sub_s = '；'.join(f'{i["text"]}({i["size"]:.0f}pt)' for i in sorted(sub, key=lambda i: -i['size']))
            note = (note + '；' if note else '') + '副/次：' + sub_s
        OVERVIEW.append((m, s_vis, per, note))

        L = [f'### {m}　{W}×{H}' + ('　⚠️ 层号序与视觉序不同' if diff else ''),
             f'- 视觉序（建议）：**{s_vis or "（无大字层）"}**',
             ]
        if diff:
            L.append(f'- 层号序：**{s_num}**')
        if len(big) >= 2:
            L.append('- 版式（按行，／=同一行的两列）：')
            for line in row_text(big, W):
                L.append(f'  - {line}')
            L.append('')
            L.append('| 层号 | 字 | 层名 | 字号 | x,y |')
            L.append('| --- | --- | --- | --- | --- |')
            for it in sorted(big, key=lambda i: (i['num'] or 999, i['x'])):
                L.append(f'| {it["num"] or "-"} | {it["text"]} | {it["leaf"]} | {it["size"]:.0f} | {it["x"]:.0f},{it["y"]:.0f} |')
            L.append('')
        elif len(big) == 1:
            it = big[0]
            L.append(f'- 单层：**{it["text"]}**（{it["size"]:.0f}pt，层名 {it["leaf"]}）')
            L.append('')
        if sub:
            subw = [''.join(i['text'] for i in r) for r in rows_of(sub)]
            L.append('- 副/次大字：' + '；'.join(subw))
        if small:
            seen = []
            for r in rows_of(small):
                for w, _ in merge(r):
                    if w not in seen:
                        seen.append(w)
            L.append('- 小字：' + '；'.join(seen))
        if badge:
            L.append('- 加绒徽章：' + '；'.join(f'{i["text"]}({i["size"]:.0f})' for i in sorted(badge, key=lambda i: -i['size'])))
        if en:
            L.append('- 英文：' + '；'.join(i['text'][:30] for i in en))
        L.append('')
        blocks.append('\n'.join(L))

    overview = ['## 速览：我理解的文案顺序（85 套）\n',
                '| 母版 | 文案（按阅读顺序） | 分行 | 备注 |',
                '| --- | --- | --- | --- |']
    for m, s_vis, per, note in OVERVIEW:
        overview.append(f'| **{m}** | {s_vis or "—"} | {per or "—"} | {note} |')
    overview.append('')

    # 已重排层号（pipeline 实际读取的表）
    renum = ['## 已重排层号（填字按此顺序，`文案层序.json`）\n',
             '| 母版 | 旧层号 | 新层号（= 阅读顺序） | 文案 |',
             '| --- | --- | --- | --- |']
    try:
        od = json.load(open(ORDER_JSON, encoding='utf-8'))
        for m, v in od.items():
            if m.startswith('_'):
                continue
            renum.append(f"| **{m}** | {v.get('old','')} | {v['new']} | {v['copy']} |")
    except Exception:
        renum.append('| — | — | — | 未找到 文案层序.json |')
    renum.append('')
    renum.append('> 未列出的母版：层名编号本来就等于阅读顺序，按坐标序填即可。\n')

    head = ['# 模板文案 · 逐套清单（按顺序校对用）\n',
            '> 数据源：`07_运行区/psrun/specs/Mxx.json`（PS 实读）。只列**可见**文字层。',
            '> 2比3、3比4 与 1比1 同族同序（文字层数量与层名一致），只列 1比1。\n',
            '## 用法\n',
            '1. 「文案」列 = 我按 上→下 / 同行左→右 读出来的标题，**默认按它**。',
            '2. 「分行」列 = 实际版式换行；`/` 分隔行。',
            '3. 只有备注带 ⚠️ 的几套需要你定；其余可跳过。',
            '4. 填字顺序已按本表落到 `文案层序.json`（见下一节），代码按它取字，不看层名编号。\n',
            f'## 层号序 ≠ 视觉序（{len(flags)} 套，说明母版层名编号不是阅读顺序）\n',
            '| 母版 | 层号序 | 视觉序 |', '| --- | --- | --- |']
    for m, a, b, n in flags:
        head.append(f'| **{m}** | {a} | {b} |')
    head.append('')

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, 'w', encoding='utf-8').write('\n'.join(head + renum + overview + ['## 逐套明细\n'] + blocks))
    print('母版', len(names), '| 不一致', len(flags), [f[0] for f in flags])
    print('写出', os.path.abspath(OUT))


if __name__ == '__main__':
    main()
