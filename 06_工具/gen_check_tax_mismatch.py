# -*- coding: utf-8 -*-
"""按 4% 价目表定价、但按 8% 税点核算时的实际投产"""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

RET = 0.45
DED = 0.105
FIX = 7.9

def D(P, H, tax):
    ag = (1 - RET) * P * (1 - tax - DED) - (1 - RET) * H - FIX
    return P / ag if ag > 0 else float('inf')

def F_for(H, tax, d):
    return ((1 - RET) * H + FIX) / ((1 - RET) * (1 - tax - DED) - 1 / d)

def p9(x):
    for p in [39 + 10 * i for i in range(0, 60)]:
        if p >= x:
            return p

BANDS = [(0, 10, 39), (11, 17, 49), (18, 23, 59), (24, 29, 69), (30, 36, 79),
         (37, 42, 89), (43, 49, 99), (50, 55, 109), (56, 61, 119), (62, 68, 129),
         (69, 74, 139), (75, 81, 149), (82, 87, 159), (88, 93, 169), (94, 100, 179),
         (101, 106, 189), (107, 113, 199), (114, 119, 209), (120, 126, 219),
         (127, 132, 229), (133, 138, 239), (139, 145, 249), (146, 151, 259),
         (152, 158, 269), (159, 164, 279), (165, 170, 289), (171, 177, 299),
         (178, 183, 309), (184, 190, 319), (191, 196, 329)]

NAVY = PatternFill('solid', fgColor='1B3A6B')
BAND = PatternFill('solid', fgColor='DCE9F7')
WARN = PatternFill('solid', fgColor='FFF2CC')
WHITE = PatternFill('solid', fgColor='FFFFFF')
BD = Border(*[Side('thin', color='9DB9D9')] * 4)
CEN = Alignment(horizontal='center', vertical='center')

wb = Workbook()
ws = wb.active
ws.title = '实际投产'
ws.merge_cells('A1:G1')
ws['A1'] = '照 4% 价目表定价 · 实际按 8% 税点 → 真实投产平衡点'
ws['A1'].fill = NAVY
ws['A1'].font = Font(name='微软雅黑', size=13, bold=True, color='FFFFFF')
ws['A1'].alignment = CEN
ws.row_dimensions[1].height = 32

heads = ['成本价\n下限', '成本价\n上限', '照表定价', '实际投产平衡点\n(成本上限)',
         '实际投产平衡点\n(成本下限)', '实际毛利率', '8%口径应定价\n(差多少)']
for j, h in enumerate(heads, 1):
    c = ws.cell(row=2, column=j, value=h)
    c.fill = NAVY
    c.font = Font(name='微软雅黑', size=11, bold=True, color='FFFFFF')
    c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    c.border = BD
ws.row_dimensions[2].height = 44

for i, (lo, hi, p) in enumerate(BANDS):
    r = 3 + i
    need = p9(F_for(hi, 0.08, 8.5))
    d_hi = D(p, hi, 0.08)
    d_lo = D(p, lo, 0.08) if lo else None
    vals = ['≤10' if lo == 0 else lo, hi, p, round(d_hi, 2),
            round(d_lo, 2) if d_lo else '—', f'{100/d_hi:.1f}%',
            f'{need}（+{need-p}）']
    for j, v in enumerate(vals, 1):
        c = ws.cell(row=r, column=j, value=v)
        c.border = BD
        c.alignment = CEN
        c.fill = BAND if i % 2 == 0 else WHITE
        c.font = Font(name='微软雅黑', size=11, bold=(j == 3),
                      color='C00000' if j == 3 else '000000')
    ws.cell(row=r, column=4).fill = WARN
    ws.row_dimensions[r].height = 20

for col, w in zip('ABCDEFG', [11, 11, 11, 17, 17, 11, 16]):
    ws.column_dimensions[col].width = w
ws.freeze_panes = 'A3'

n = 3 + len(BANDS) + 1
ws.cell(row=n, column=1, value='结论：照 4% 表定价、按 8% 交税，投产平衡点落在 9.55-10.45，毛利率 9.6%-10.5%。').font = Font(bold=True, size=10, color='C00000')
ws.cell(row=n + 1, column=1, value='保本 ROAS 10.2 ⇒ 广告费最多占下单金额 9.8%；按 8% 正确定价（D 8.45）时是 11.8%，少 2 个点。').font = Font(size=10)
ws.cell(row=n + 2, column=1, value='想让投产回到 8.5，每一档要加价 10-20 元（最后一列）。').font = Font(size=10)

out = r'D:\psrun\00_文档\唐狮-按4%定价但8%税点-实际投产.xlsx'
wb.save(out)
print('saved', out)
