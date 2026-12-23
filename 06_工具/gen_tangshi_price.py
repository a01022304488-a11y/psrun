# -*- coding: utf-8 -*-
"""唐狮定价表重算：按目标实际投产平衡点 7.0-8.5 反推 9 结尾价格"""
import math
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

RET = 0.45
DED = 0.105
SHIP, INS, TAG, MISC, WH = 2.4, 2.5, 1.0, 0.5, 1.5
FIX = SHIP + INS + TAG + MISC + WH          # 7.9
TAX_A, TAX_B = 0.08, 0.04
LO, HI = 7.0, 8.5

def D(F, H, tax):
    ag = (1 - RET) * F * (1 - tax - DED) - (1 - RET) * H - FIX
    return F / ag if ag > 0 else float('inf')

def H_at(F, tax, d):
    return ((1 - RET) * F * (1 - tax - DED) - FIX - F / d) / (1 - RET)

LADDER = [39.9, 42.9, 46.9, 50.9, 54.9, 59.9, 64.9, 69.9, 75.9, 81.9, 88.9, 95.9,
          103.9, 112.9, 121.9, 131.9, 142.9, 154.9, 167.9, 181.9, 196.9, 212.9,
          230.9, 249.9, 270.9, 292.9, 316.9]

# 档位边界：相邻两档 D=8.5 / D=7.0 交叉点取中点，按 0.1 元取整
cross_lo = [H_at(p, TAX_A, LO) for p in LADDER]
cross_hi = [H_at(p, TAX_A, HI) for p in LADDER]
bounds = [0.0] + [round((cross_hi[i] + cross_lo[i + 1]) / 2, 1) for i in range(len(LADDER) - 1)]

rows = []
for i, p8 in enumerate(LADDER):
    lo = bounds[i]
    hi = round(bounds[i + 1] - 0.1, 1) if i < len(LADDER) - 1 else round(cross_hi[i], 1)
    while D(p8, hi, TAX_A) > HI and hi - 0.1 > lo:      # 上边界向防亏侧收紧
        hi = round(hi - 0.1, 1)
    rows.append(dict(lo=lo, hi=hi, p8=p8,
                     d8h=D(p8, hi, TAX_A), d8l=None if lo == 0 else D(p8, lo, TAX_A),
                     d4h=D(p8, hi, TAX_B), d4l=None if lo == 0 else D(p8, lo, TAX_B)))

old = [(16, 49), (22, 59), (29, 69), (36, 79), (43, 89), (50, 99), (57, 109),
       (63, 119), (69, 129), (75, 139), (81, 149), (87, 159), (93, 169),
       (99, 179), (105, 189), (111, 199), (117, 209), (128, 219), (139, 229), (150, 239)]

def new_price_for(h):
    for r in rows:
        if h <= r['hi'] + 0.001:
            return r['p8']
    return rows[-1]['p8']

def new_d_for(h):
    for r in rows:
        if h <= r['hi'] + 0.001:
            return D(r['p8'], h, TAX_A)
    return D(rows[-1]['p8'], h, TAX_A)

wb = Workbook()
TH = PatternFill('solid', fgColor='1F3864')
SUB = PatternFill('solid', fgColor='BDD7EE')
WARN = PatternFill('solid', fgColor='FFF2CC')
FT = Font(color='FFFFFF', bold=True, size=11)
BD = Border(*[Side('thin', color='BFBFBF')] * 4)
CEN = Alignment(horizontal='center', vertical='center')
STRIPE = PatternFill('solid', fgColor='F2F7FB')

def style_header(ws, row, ncol):
    for c in range(1, ncol + 1):
        cell = ws.cell(row=row, column=c)
        cell.fill = TH; cell.font = FT; cell.alignment = CEN; cell.border = BD

# ===== Sheet1 =====
ws = wb.active
ws.title = '新定价表'
ws['A1'] = '唐狮 · 建议定价表（实际投产平衡点锁定 7.0-8.5，价格尾数统一 9）'
ws['A1'].font = Font(bold=True, size=14)
ws['A3'] = '测算参数'
ws['A3'].font = Font(bold=True, size=11); ws['A3'].fill = SUB
paras = [('退货率', RET), ('平台扣点', DED), ('运费', SHIP), ('运费险', INS),
         ('吊牌', TAG), ('杂费', MISC), ('仓储', WH), ('固定费用合计', FIX)]
for i, (k, v) in enumerate(paras):
    ws.cell(row=4 + i // 4, column=1 + (i % 4) * 2, value=k).font = Font(size=9, color='595959')
    ws.cell(row=4 + i // 4, column=2 + (i % 4) * 2, value=v)

hdr = ['成本价\n下限', '成本价\n上限', '建议活动价',
       '实际投产平衡点\n(按成本上限)', '实际投产平衡点\n(按成本下限)',
       '实际毛利率', '税点4%时\n投产平衡点(上限)', '税点4%时\n投产平衡点(下限)']
hr = 7
for j, h in enumerate(hdr, 1):
    ws.cell(row=hr, column=j, value=h)
style_header(ws, hr, len(hdr))

for i, r in enumerate(rows):
    row = hr + 1 + i
    ws.cell(row=row, column=1, value=r['lo'])
    ws.cell(row=row, column=2, value='160+' if r['hi'] >= 170 else round(r['hi'], 1))
    ws.cell(row=row, column=3, value=r['p8'])
    ws.cell(row=row, column=4, value=round(r['d8h'], 1))
    ws.cell(row=row, column=5, value=round(r['d8l'], 1) if r['d8l'] else '—')
    if r['d8l']:
        ws.cell(row=row, column=6, value=f"{100/r['d8h']:.1f}%~{100/r['d8l']:.1f}%")
    else:
        ws.cell(row=row, column=6, value=f"{100/r['d8h']:.1f}%")
    ws.cell(row=row, column=7, value=round(r['d4h'], 1))
    ws.cell(row=row, column=8, value=round(r['d4l'], 1) if r['d4l'] else '—')
    for c in range(1, 9):
        cell = ws.cell(row=row, column=c)
        cell.border = BD; cell.alignment = CEN
        if i % 2 == 0:
            cell.fill = STRIPE
    ws.cell(row=row, column=3).font = Font(bold=True, color='C00000')

for col, w in zip('ABCDEFGH', [9, 9, 12, 16, 16, 14, 15, 15]):
    ws.column_dimensions[col].width = w
ws.freeze_panes = 'A8'
r_end = hr + len(rows)
ws.cell(row=r_end + 2, column=1, value='注1：成本档边界按 0.1 元取整，边缘档位的投产平衡点有 ±0.1 误差，上边界一律向"防亏"侧取整。').font = Font(size=9, italic=True, color='7F7F7F')
ws.cell(row=r_end + 3, column=1, value='注2：成本落在两档之间（如 9.4~9.5）时取高一档价格。').font = Font(size=9, italic=True, color='7F7F7F')
ws.cell(row=r_end + 4, column=1, value='注3：税点4%时同价投产平衡点会低 1.3~1.6（毛利更高，属安全侧），无需再降价。').font = Font(size=9, italic=True, color='7F7F7F')

# ===== Sheet2 =====
ws2 = wb.create_sheet('原定价诊断')
ws2['A1'] = '原定价表诊断：实际投产平衡点 9.1→14.3 一路走高，毛利只剩 7%-11%'
ws2['A1'].font = Font(bold=True, size=14)
h2 = ['成本价', '原活动价', '原实际投产\n平衡点(8%)', '原实际投产\n平衡点(4%)',
      '原毛利率(8%)', '超标\n(vs 8.5)', '建议活动价', '调价后\n投产平衡点', '需涨价']
for j, h in enumerate(h2, 1):
    ws2.cell(row=3, column=j, value=h)
style_header(ws2, 3, len(h2))
for i, (h, p) in enumerate(old):
    row = 4 + i
    d8, d4 = D(p, h, TAX_A), D(p, h, TAX_B)
    np_ = new_price_for(h)
    ws2.cell(row=row, column=1, value=h)
    ws2.cell(row=row, column=2, value=p)
    ws2.cell(row=row, column=3, value=round(d8, 1))
    ws2.cell(row=row, column=4, value=round(d4, 1))
    ws2.cell(row=row, column=5, value=f"{100/d8:.1f}%")
    ws2.cell(row=row, column=6, value=f"+{d8-8.5:.1f}")
    ws2.cell(row=row, column=7, value=np_)
    ws2.cell(row=row, column=8, value=round(new_d_for(h), 1))
    ws2.cell(row=row, column=9, value=round(np_ - p, 1))
    for c in range(1, 10):
        cell = ws2.cell(row=row, column=c)
        cell.border = BD; cell.alignment = CEN
    ws2.cell(row=row, column=3).fill = WARN
    ws2.cell(row=row, column=7).font = Font(bold=True, color='C00000')
for col, w in zip('ABCDEFGHI', [9, 11, 15, 15, 12, 11, 12, 14, 10]):
    ws2.column_dimensions[col].width = w

# ===== Sheet3 =====
ws3 = wb.create_sheet('定价公式')
ws3['A1'] = '定价公式（换品牌 / 换退货率，直接改参数套用）'
ws3['A1'].font = Font(bold=True, size=14)
lines = [
    ('实际毛利（每成交单）', '售价×(1-退货率)×(1-税点-扣点) − 成本×(1-退货率) − 固定费用'),
    ('实际投产平衡点 D', 'D = 售价 ÷ 实际毛利 ＝ 保本 ROAS，D 越小越赚钱'),
    ('反解定价（核心公式）', '售价 = [成本×(1-退货率) + 固定费用] ÷ [(1-退货率)×(1-税点-扣点) − 1÷目标D]'),
    ('', ''),
    ('本表参数：退货45%、扣点10.5%、固定费用7.9（运费2.4+运费险2.5+吊牌1+杂费0.5+仓储1.5）', ''),
    ('目标 D=7.75 · 税点8%', '售价 = 1.723 × 成本 + 24.75'),
    ('目标 D=7.75 · 税点4%', '售价 = 1.612 × 成本 + 23.15'),
    ('D=8.5 上沿（税点8%）', '售价 = 1.664 × 成本 + 23.90   ← 低于此价，投产平衡点破 8.5，开始亏'),
    ('D=7.0 下沿（税点8%）', '售价 = 1.801 × 成本 + 25.87   ← 高于此价，投产平衡点低于 7，价格偏高'),
    ('', ''),
    ('速算', '每 1 元成本 → 价格涨 1.72 元；成本 20 → 59，成本 50 → 109，成本 100 → 197'),
    ('档宽规则', '价格按约 1.083 倍比例上台阶，档宽 ≈ 价格×8.3%：低段 2-3 元、中段 5-6 元、高段 12-14 元'),
    ('原表为何不合理', '价格步长固定 10 元、成本步长 6-7 元：价格增速 1.55 倍 < 成本增速要求 1.72 倍，成本越高投产平衡点越差（9.3→14.3）'),
]
r = 3
for a, b in lines:
    ws3.cell(row=r, column=1, value=a).font = Font(bold=True)
    ws3.cell(row=r, column=2, value=b).font = Font(size=10)
    r += 1
ws3.column_dimensions['A'].width = 36
ws3.column_dimensions['B'].width = 120

out = r'D:\psrun\00_文档\唐狮-定价表-实测投产平衡点7-8.5.xlsx'
wb.save(out)
print('saved', out, 'rows', len(rows))
bad = []
for r in rows:
    if r['d8h'] > 8.55 or (r['d8l'] and r['d8l'] < 6.95):
        bad.append(r)
    print(f"{r['lo']:>6}-{r['hi']:<7} P={r['p8']:<6} D8={round(r['d8l'],2) if r['d8l'] else '-':>5}~{round(r['d8h'],2):<5} D4={round(r['d4l'],2) if r['d4l'] else '-':>5}~{round(r['d4h'],2)}")
print('超标', len(bad))
