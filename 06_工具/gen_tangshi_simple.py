# -*- coding: utf-8 -*-
"""唐狮 活动价表（纯两列版，4%/8% 两套税点）"""
import math
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

RET = 0.45
DED = 0.055 + 0.05
FIX = 2.4 + 2.5 + 1.0 + 0.5 + 1.5
HI = 8.5

def B(P, tax, d):
    return ((1 - RET) * P * (1 - tax - DED) - FIX - P / d) / (1 - RET)

def build(tax, end=195):
    rows, lo = [], 0
    for p in [39 + 10 * i for i in range(0, 45)]:
        hi = math.floor(B(p, tax, HI))
        if hi < lo:
            continue
        rows.append((lo, hi, p))
        lo = hi + 1
        if lo > end:
            break
    return rows

T8, T4 = build(0.08), build(0.04)

BLUE = PatternFill('solid', fgColor='00AEEF')
LIGHT = PatternFill('solid', fgColor='E8F6FD')
WHITE = PatternFill('solid', fgColor='FFFFFF')
BD = Border(*[Side('thin', color='404040')] * 4)
CEN = Alignment(horizontal='center', vertical='center')
FT = Font(name='微软雅黑', size=11)
FTB = Font(name='微软雅黑', size=12, bold=True, color='FFFFFF')

def label(lo, hi):
    return f"<{hi+1}" if lo == 0 else f"{lo}-{hi}"

def make_sheet(ws, rows, tax):
    ws.merge_cells('A1:B1')
    c = ws['A1']; c.value = f'唐狮（税点{int(tax*100)}%）'
    c.fill = BLUE; c.font = Font(name='微软雅黑', size=16, bold=True, color='FFFFFF')
    c.alignment = CEN
    for j, h in enumerate(['成本价', '活动价'], 1):
        cell = ws.cell(row=2, column=j, value=h)
        cell.fill = BLUE; cell.font = FTB; cell.alignment = CEN; cell.border = BD
    for i, (lo, hi, p) in enumerate(rows):
        r = 3 + i
        a = ws.cell(row=r, column=1, value=label(lo, hi))
        b = ws.cell(row=r, column=2, value=p)
        for cell in (a, b):
            cell.border = BD; cell.alignment = CEN
            cell.font = Font(name='微软雅黑', size=11, bold=(cell.column == 2))
            cell.fill = LIGHT if i % 2 == 0 else WHITE
        ws.row_dimensions[r].height = 22
    ws.row_dimensions[1].height = 30
    ws.row_dimensions[2].height = 24
    ws.column_dimensions['A'].width = 16
    ws.column_dimensions['B'].width = 16

wb = Workbook()
ws8 = wb.active
ws8.title = '税点8%'
make_sheet(ws8, T8, 0.08)
ws4 = wb.create_sheet('税点4%')
make_sheet(ws4, T4, 0.04)

# 并排打印页
wsp = wb.create_sheet('并排对照')
for col, (rows, tax) in zip(['A', 'D'], [(T8, 0.08), (T4, 0.04)]):
    c1 = f'{col}1'; c2 = chr(ord(col) + 1) + '1'
    wsp.merge_cells(f'{c1}:{c2}')
    c = wsp[c1]; c.value = f'税点{int(tax*100)}%'
    c.fill = BLUE; c.font = Font(name='微软雅黑', size=14, bold=True, color='FFFFFF'); c.alignment = CEN
    for j, h in enumerate(['成本价', '活动价'], 1):
        cell = wsp.cell(row=2, column=(1 if col == 'A' else 4) + j - 1, value=h)
        cell.fill = BLUE; cell.font = Font(name='微软雅黑', size=11, bold=True, color='FFFFFF')
        cell.alignment = CEN; cell.border = BD
    for i, (lo, hi, p) in enumerate(rows):
        r = 3 + i
        base = 1 if col == 'A' else 4
        a = wsp.cell(row=r, column=base, value=label(lo, hi))
        b = wsp.cell(row=r, column=base + 1, value=p)
        for cell in (a, b):
            cell.border = BD; cell.alignment = CEN
            cell.font = Font(name='微软雅黑', size=10, bold=(cell.column == base + 1))
            cell.fill = LIGHT if i % 2 == 0 else WHITE
        wsp.row_dimensions[r].height = 20
for col, w in zip('ABCDE', [14, 12, 3, 14, 12]):
    wsp.column_dimensions[col].width = w
wsp.row_dimensions[1].height = 26

out = r'D:\psrun\00_文档\唐狮-活动价表-两列版.xlsx'
wb.save(out)
print('saved', out)
for name, t in (('8%', T8), ('4%', T4)):
    print(f'\n{name}  {len(t)} 行')
    for lo, hi, p in t:
        print(f'{label(lo,hi):>10}  {p}')
