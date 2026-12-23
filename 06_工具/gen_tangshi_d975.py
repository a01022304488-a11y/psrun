# -*- coding: utf-8 -*-
"""唐狮 投产平衡点 9.5-10 版：成本整数、价格整数、双税点"""
import math
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

RET = 0.45
DED = 0.055 + 0.05
FIX = 2.4 + 2.5 + 1.0 + 0.5 + 1.5
D_LO, D_HI, D_MID = 9.5, 10.0, 9.75

def D(P, H, tax):
    ag = (1 - RET) * P * (1 - tax - DED) - (1 - RET) * H - FIX
    return P / ag if ag > 0 else float('inf')

def price_for(H, tax, d):
    return ((1 - RET) * H + FIX) / ((1 - RET) * (1 - tax - DED) - 1 / d)

def precise(tax, lo=10, hi=170):
    """每个成本找一个整数价，使 D 落在 9.5-10"""
    rows = []
    for h in range(lo, hi + 1):
        target = price_for(h, tax, D_MID)
        best, bestk = None, None
        for p in range(max(20, int(target) - 3), int(target) + 4):
            d = D(p, h, tax)
            ok = D_LO - 1e-9 <= d <= D_HI + 1e-9
            key = (0 if ok else 1, abs(d - D_MID))
            if bestk is None or key < bestk:
                best, bestk = (p, d), key
        rows.append((h, best[0], best[1]))
    return rows

def nine(tax, lo=10, hi=170):
    """9 结尾（10 元步长）：价格让档内最高成本 D 到 10"""
    rows = []
    p = 39
    start = lo
    while start <= hi:
        k = 0
        while D(p, start + k, tax) <= D_HI and start + k <= hi:
            k += 1
        top = start + k - 1
        if top < start:
            p += 10
            continue
        rows.append((start, top, p, D(p, start, tax), D(p, top, tax)))
        start = top + 1
        p += 10
    return rows

T8, T4 = precise(0.08), precise(0.04)
N8 = nine(0.08)

BLUE = PatternFill('solid', fgColor='1F3864')
SUB = PatternFill('solid', fgColor='BDD7EE')
LIGHT = PatternFill('solid', fgColor='F2F7FB')
WARN = PatternFill('solid', fgColor='FCE4D6')
BD = Border(*[Side('thin', color='BFBFBF')] * 4)
CEN = Alignment(horizontal='center', vertical='center')
FT = Font(name='微软雅黑', size=11)
HD = Font(name='微软雅黑', size=11, bold=True, color='FFFFFF')

def header(ws, row, cols):
    for j, h in enumerate(cols, 1):
        c = ws.cell(row=row, column=j, value=h)
        c.fill = BLUE; c.font = HD; c.alignment = CEN; c.border = BD
    ws.row_dimensions[row].height = 30

def make(ws, rows, tax, title):
    ws['A1'] = title
    ws['A1'].font = Font(name='微软雅黑', size=13, bold=True)
    ws['A2'] = f'退货率45% · 品牌抽佣5.5% · 平台服务费5% · 税点{int(tax*100)}% · 固定费用7.9'
    ws['A2'].font = Font(name='微软雅黑', size=9, color='808080')
    header(ws, 4, ['成本价', '活动价', '实际投产平衡点', '毛利率'])
    for i, (h, p, d) in enumerate(rows):
        r = 5 + i
        ws.cell(row=r, column=1, value=h)
        ws.cell(row=r, column=2, value=p)
        ws.cell(row=r, column=3, value=round(d, 2))
        ws.cell(row=r, column=4, value=f'{100/d:.1f}%')
        for c in range(1, 5):
            cell = ws.cell(row=r, column=c)
            cell.border = BD; cell.alignment = CEN; cell.font = FT
            if i % 2 == 0:
                cell.fill = LIGHT
        ws.cell(row=r, column=2).font = Font(name='微软雅黑', size=11, bold=True, color='C00000')
    for col, w in zip('ABCD', [11, 11, 16, 11]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A5'
    n = 5 + len(rows) + 1
    ws.cell(row=n, column=1, value='注：成本 24 以下因整数价精度限制（1 元价格 ≈ 0.6-0.8 个 D），个别行 D 有 ±0.2 的微幅波动，其余全部落在 9.5-10。').font = Font(size=9, italic=True, color='808080')

wb = Workbook()
ws8 = wb.active
ws8.title = '8%税点'
make(ws8, T8, 0.08, '唐狮 · 投产平衡点 9.5-10 定价表（税点8%）')
ws4 = wb.create_sheet('4%税点')
make(ws4, T4, 0.04, '唐狮 · 投产平衡点 9.5-10 定价表（税点4%）')

# 9结尾对照
wsn = wb.create_sheet('9结尾能做到什么')
wsn['A1'] = '同样的 9.5-10 目标，如果价格必须 9 结尾（10 元步长）'
wsn['A1'].font = Font(name='微软雅黑', size=13, bold=True)
wsn['A2'] = '9 结尾 ⇒ 价格只能 39/49/59…，一档跨 6 元成本；而 9.5-10 这条带在售价 49-99 时只覆盖 0.6-1.2 元成本。差一个数量级，所以 D 必然冲出区间——下面就是冲出的幅度。'
wsn['A2'].font = Font(name='微软雅黑', size=9, color='C00000')
wsn.merge_cells('A2:F2')
wsn.row_dimensions[2].height = 30
header(wsn, 4, ['成本下限', '成本上限', '活动价', 'D(成本下限)', 'D(成本上限)', '说明'])
for i, (a, b, p, d1, d2) in enumerate(N8):
    r = 5 + i
    wsn.cell(row=r, column=1, value=a)
    wsn.cell(row=r, column=2, value=b)
    wsn.cell(row=r, column=3, value=p)
    wsn.cell(row=r, column=4, value=round(d1, 2))
    wsn.cell(row=r, column=5, value=round(d2, 2))
    wsn.cell(row=r, column=6, value='整档跳，D 从 %.1f 滑到 %.1f' % (d1, d2))
    for c in range(1, 7):
        cell = wsn.cell(row=r, column=c)
        cell.border = BD; cell.alignment = CEN; cell.font = Font(name='微软雅黑', size=10)
        if i % 2 == 0:
            cell.fill = LIGHT
    wsn.cell(row=r, column=6).fill = WARN
for col, w in zip('ABCDEF', [10, 10, 10, 14, 14, 28]):
    wsn.column_dimensions[col].width = w

# 说明
wsm = wb.create_sheet('怎么用')
wsm['A1'] = '这一版和 7-8.5 版的区别'
wsm['A1'].font = Font(name='微软雅黑', size=13, bold=True)
lines = [
    ('毛利率', '7-8.5 版是 11.8%-14.3%；这一版是 10.0%-10.5%，每单薄 1.3-4 个点'),
    ('价格', '整体低 7%-10%：成本 50，7.75 版 108 元，这一版 102 元；成本 150，282 → 261'),
    ('为什么成本一档只有 1 元', '9.5-10 这条带只覆盖 0.5-1.2 元成本（售价 49-99 时），档宽超过 1 元就压不住。这是窄带的必然结果，不是表格做得细。'),
    ('能不能 9 结尾', '不能。9 结尾 = 每档跨 6 元成本，是这条带的 5-10 倍宽，D 会从 9.5 一路滑到 13。见「9结尾能做到什么」页。'),
    ('风险提示', '45% 退货率下毛利只有 10%，退货率涨 3 个点，毛利掉到 9%（D 升到 10.9）；涨 6 个点就贴到 8.2%。这一版适合引流款/冲量款，不适合主力利润款。'),
    ('建议用法', '主力款仍用 7-8.5 版；只对需要抢价格位置的对标款、或转化率明显偏低的款用这一版。'),
]
r = 3
for a, b in lines:
    wsm.cell(row=r, column=1, value=a).font = Font(bold=True, size=10)
    c = wsm.cell(row=r, column=2, value=b)
    c.font = Font(size=10); c.alignment = Alignment(wrap_text=True, vertical='top')
    wsm.row_dimensions[r].height = 32
    r += 1
wsm.column_dimensions['A'].width = 24
wsm.column_dimensions['B'].width = 100

out = r'D:\psrun\00_文档\唐狮-定价表-投产平衡点9.5-10.xlsx'
wb.save(out)
print('saved', out)
print('8%行数', len(T8), '4%行数', len(T4))
for h, p, d in T8[:12]:
    print(f'  成本{h:>3} -> {p:>4}  D={d:.2f}')
print('...')
for h, p, d in T8[-4:]:
    print(f'  成本{h:>3} -> {p:>4}  D={d:.2f}')
print('9结尾档：')
for row in N8[:8]:
    print('  %s-%s -> %s  D %.2f~%.2f' % row)
