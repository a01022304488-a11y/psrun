# -*- coding: utf-8 -*-
"""唐狮 活动价表：9 结尾、档内最高成本投产平衡点压到 9.5-10"""
import math
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

RET = 0.45
DED = 0.055 + 0.05
FIX = 2.4 + 2.5 + 1.0 + 0.5 + 1.5
TARGET = 10.0

def B(P, tax, d):
    return ((1 - RET) * P * (1 - tax - DED) - FIX - P / d) / (1 - RET)

def D(P, H, tax):
    ag = (1 - RET) * P * (1 - tax - DED) - (1 - RET) * H - FIX
    return P / ag if ag > 0 else float('inf')

def build(tax, end=175):
    rows, lo = [], 0
    for p in [39 + 10 * i for i in range(0, 45)]:
        top = math.floor(B(p, tax, TARGET) + 1e-6)
        if top < lo:
            continue
        rows.append((lo, top, p))
        lo = top + 1
        if lo > end:
            break
    return rows

T8, T4 = build(0.08), build(0.04)

NAVY = PatternFill('solid', fgColor='1B3A6B')
BAND = PatternFill('solid', fgColor='DCE9F7')
WHITE = PatternFill('solid', fgColor='FFFFFF')
BD = Border(*[Side('thin', color='9DB9D9')] * 4)
CEN = Alignment(horizontal='center', vertical='center')
HF = Font(name='微软雅黑', size=13, bold=True, color='FFFFFF')

def make(ws, rows, tax, title):
    ws.merge_cells('A1:E1')
    ws['A1'] = title
    ws['A1'].fill = NAVY; ws['A1'].font = Font(name='微软雅黑', size=14, bold=True, color='FFFFFF')
    ws['A1'].alignment = CEN
    ws.row_dimensions[1].height = 34

    heads = ['成本价 下限', '成本价 上限', '建议活动价\n（9结尾）',
             '投产平衡点\n（成本上限）', '投产平衡点\n（成本下限）']
    for j, h in enumerate(heads, 1):
        c = ws.cell(row=2, column=j, value=h)
        c.fill = NAVY; c.font = HF; c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        c.border = BD
    ws.row_dimensions[2].height = 44

    for i, (lo, hi, p) in enumerate(rows):
        r = 3 + i
        d_hi = D(p, hi, tax)
        d_lo = D(p, lo, tax) if lo > 0 else None
        vals = ['≤10' if lo == 0 else lo, hi, p, round(d_hi, 2),
                round(d_lo, 2) if d_lo else '—']
        for j, v in enumerate(vals, 1):
            c = ws.cell(row=r, column=j, value=v)
            c.border = BD; c.alignment = CEN
            c.fill = BAND if i % 2 == 0 else WHITE
            c.font = Font(name='微软雅黑', size=11, bold=(j == 3),
                          color='C00000' if j == 3 else '000000')
        ws.row_dimensions[r].height = 20

    for col, w in zip('ABCDE', [12, 12, 15, 15, 15]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A3'
    n = 3 + len(rows) + 1
    ws.cell(row=n, column=1, value='注：个别档位「成本上限」列的 D 会落在 9.1-9.5（低价段整数价精度不够），其余在 9.5-10。成本超过 175 用 价=1.59×成本+23 现算。').font = Font(size=9, italic=True, color='808080')

wb = Workbook()
ws8 = wb.active
ws8.title = '税点8%'
make(ws8, T8, 0.08, '唐狮（税点8%）· 活动价表 · 投产平衡点 9.5-10')
ws4 = wb.create_sheet('税点4%')
make(ws4, T4, 0.04, '唐狮（税点4%）· 活动价表 · 投产平衡点 9.5-10')

out = r'D:\psrun\00_文档\唐狮-活动价表-9结尾-D上限10.xlsx'
wb.save(out)
print('saved', out)
for name, t, tax in (('8%', T8, 0.08), ('4%', T4, 0.04)):
    print(f'\n{name}  {len(t)} 档')
    for lo, hi, p in t:
        print(f'  {lo:>4}-{hi:<4} {p:>4}   D {D(p,hi,tax):5.2f} / {D(p,lo,tax) if lo else 0:5.2f}')
