# -*- coding: utf-8 -*-
"""唐狮定价表 · 整数版（成本取整、价格取整、税点4%/8% 两套）"""
import math
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

RET = 0.45
BRAND, PLAT = 0.055, 0.05           # 品牌抽佣 + 平台服务费
DED = BRAND + PLAT                  # 10.5%
SHIP, INS, TAG, MISC, WH = 2.4, 2.5, 1.0, 0.5, 1.5
FIX = SHIP + INS + TAG + MISC + WH  # 7.9
LO, HI = 7.0, 8.5
MID = 7.75

def B(P, tax, d):
    """售价 P、税率 tax 时，投产平衡点 = d 的成本"""
    return ((1 - RET) * P * (1 - tax - DED) - FIX - P / d) / (1 - RET)

def D(P, H, tax):
    ag = (1 - RET) * P * (1 - tax - DED) - (1 - RET) * H - FIX
    return P / ag if ag > 0 else float('inf')

def price_for(H, tax, d):
    return ((1 - RET) * H + FIX) / ((1 - RET) * (1 - tax - DED) - 1 / d)

def build(tax, start=8, end=180):
    """返回 [(成本下限, 成本上限, 整数价)]，每档 D 恒在 7.0-8.5"""
    rows, lo = [], start
    while lo <= end:
        pmax = None
        for p in range(20, 800):
            if math.ceil(B(p, tax, LO)) <= lo:
                pmax = p
            else:
                break
        if pmax is None:
            lo += 1
            continue
        hi = math.floor(B(pmax, tax, HI))
        pmin = None
        for p in range(20, 800):
            if math.floor(B(p, tax, HI)) >= hi:
                pmin = p
                break
        mid_H = (lo + hi) / 2
        p = round(price_for(mid_H, tax, MID))
        p = min(max(p, pmin), pmax)
        while p > pmin and D(p, hi, tax) > HI:
            p -= 1
        while p < pmax and D(p, lo, tax) < LO:
            p += 1
        rows.append((lo, hi, p))
        lo = hi + 1
    return rows

def build_nine(tax, start=8, end=180):
    """备选：价格必须 9 结尾（等价于 10 元步长）"""
    rows, lo, prev = [], start, None
    for p in [39 + 10 * i for i in range(0, 40)]:
        hi = math.floor(B(p, tax, HI))
        if hi < lo:
            continue
        rows.append((lo, hi, p))
        lo = hi + 1
        if lo > end:
            break
    return rows

TABLES = {0.08: build(0.08), 0.04: build(0.04)}
ALT = {0.08: build_nine(0.08), 0.04: build_nine(0.04)}

# 抽佣敏感性
def ded_sens(h=50):
    f1 = price_for(h, 0.08, MID)
    f2 = ((1 - RET) * h + FIX) / ((1 - RET) * (1 - 0.08 - DED + 0.01) - 1 / MID)
    return f1, f2

wb = Workbook()
TH = PatternFill('solid', fgColor='1F3864')
SUB = PatternFill('solid', fgColor='BDD7EE')
KEY = PatternFill('solid', fgColor='FFF2CC')
FT = Font(color='FFFFFF', bold=True, size=11)
BD = Border(*[Side('thin', color='BFBFBF')] * 4)
CEN = Alignment(horizontal='center', vertical='center')
STRIPE = PatternFill('solid', fgColor='F2F7FB')
GREY = Font(size=9, color='808080', italic=True)

def hdr(ws, row, cols):
    for j, h in enumerate(cols, 1):
        c = ws.cell(row=row, column=j, value=h)
        c.fill = TH; c.font = FT; c.alignment = CEN; c.border = BD

def params(ws, tax):
    ws['A3'] = '测算参数'
    ws['A3'].font = Font(bold=True, size=11); ws['A3'].fill = SUB
    items = [('退货率', RET), ('品牌抽佣', BRAND), ('平台服务费', PLAT), ('扣点合计', DED),
             ('税点', tax), ('运费', SHIP), ('运费险', INS), ('吊牌', TAG),
             ('杂费', MISC), ('仓储', WH), ('固定费用合计', FIX)]
    for i, (k, v) in enumerate(items):
        r, c = 4 + i // 6, 1 + (i % 6) * 2
        ws.cell(row=r, column=c, value=k).font = Font(size=9, color='595959')
        ws.cell(row=r, column=c + 1, value=v)

def sheet_price(ws, tax, rows, title):
    ws['A1'] = title
    ws['A1'].font = Font(bold=True, size=14)
    params(ws, tax)
    cols = ['成本价\n下限', '成本价\n上限', '建议活动价\n(整数)',
            '实际投产平衡点\n(成本上限)', '实际投产平衡点\n(成本下限)',
            '实际毛利率', '距 8.5 余量']
    hr = 7
    hdr(ws, hr, cols)
    for i, (lo, hi, p) in enumerate(rows):
        r = hr + 1 + i
        ws.cell(row=r, column=1, value=lo)
        ws.cell(row=r, column=2, value=hi)
        ws.cell(row=r, column=3, value=p)
        ws.cell(row=r, column=4, value=round(D(p, hi, tax), 2))
        ws.cell(row=r, column=5, value=round(D(p, lo, tax), 2))
        ws.cell(row=r, column=6, value=f"{100/D(p,hi,tax):.1f}%~{100/D(p,lo,tax):.1f}%")
        ws.cell(row=r, column=7, value=round(HI - D(p, hi, tax), 2))
        for c in range(1, 8):
            cell = ws.cell(row=r, column=c)
            cell.border = BD; cell.alignment = CEN
            if i % 2 == 0:
                cell.fill = STRIPE
        ws.cell(row=r, column=3).font = Font(bold=True, size=12, color='C00000')
    for col, w in zip('ABCDEFG', [10, 10, 13, 16, 16, 14, 12]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A8'
    last = hr + len(rows) + 1
    ws.cell(row=last, column=1, value='成本低于 8 的款直接按首行价；成本高于 180 的用公式 1.664×成本+23.9 现算后向上取整。').font = GREY

ws8 = wb.active
ws8.title = '税点8%定价表'
sheet_price(ws8, 0.08, TABLES[0.08], '唐狮 · 定价表（税点 8%｜成本整数、价格整数、投产平衡点锁定 7.0-8.5）')

ws4 = wb.create_sheet('税点4%定价表')
sheet_price(ws4, 0.04, TABLES[0.04], '唐狮 · 定价表（税点 4%｜成本整数、价格整数、投产平衡点锁定 7.0-8.5）')

# ===== 取整说明 =====
ws5 = wb.create_sheet('取整规则')
ws5['A1'] = '取整方向怎么定：两边都往"D 变小"的方向取'
ws5['A1'].font = Font(bold=True, size=14)
body = [
    ('结论', '成本档上限 → 向下取整（floor）；建议价 → 向上取整（ceil）'),
    ('', ''),
    ('为什么成本向下取整', '成本 16.4 若归到 17，档内会出现 17 这个成本，D 会顶到 8.6~8.7，亏钱。归到 16（即"成本 ≤16 用这一档价"），最坏情况也只到 8.5。'),
    ('为什么价格向上取整', '价格少 1 元，D 就大 0.15 左右。108 元 D=8.42，107 元就 8.57，直接破线。多 1 元只是少卖几单，少 1 元是实亏。'),
    ('代价', '整表 D 集中在 7.1-8.4（偏高半区），毛利率 11.9%-14.1%，不会掉到 7 以下太多。这是"宁可贵、不亏"的代价，可接受。'),
    ('反过来会怎样', '两个都向下取：低段每档 D 会在 8.6-9.0，等于 11% 的款在亏；这不是定价问题，是取整方向错了。'),
    ('', ''),
    ('为什么档宽越来越宽', '固定费用 7.9 在低价段占比大（49 元就占 16%），成本每动 1 元，D 波动 0.4；到 200 元价位，成本动 1 元只波动 0.1。所以低段必须切 2-3 元一档，高段可以 12-14 元一档。'),
    ('', ''),
    ('定价公式', '售价 = [成本×(1-退货率) + 固定费用] ÷ [(1-退货率)×(1-税点-扣点) − 1÷目标D]'),
    ('D=7.75 · 税点8%', '售价 = 1.723 × 成本 + 24.75'),
    ('D=8.5 上沿 · 税点8%', '售价 ≥ 1.664 × 成本 + 23.90   ← 低于这条线，投产平衡点破 8.5'),
    ('D=7.0 下沿 · 税点8%', '售价 ≤ 1.801 × 成本 + 25.87   ← 高于这条线，投产平衡点低于 7'),
    ('D=7.75 · 税点4%', '售价 = 1.612 × 成本 + 23.15'),
    ('D=8.5 上沿 · 税点4%', '售价 ≥ 1.558 × 成本 + 22.37'),
    ('D=7.0 下沿 · 税点4%', '售价 ≤ 1.684 × 成本 + 24.18'),
    ('', ''),
    ('抽佣 5.5% 拆出来的意义', '品牌抽佣是可谈项。每降 1 个点，同成本售价可降 1.6%-1.8%（成本50的款约便宜 2 元），或同价下 D 降 0.2、毛利加 0.4 个点。平台服务费 5% 基本刚性。'),
    ('', ''),
    ('两套税点差多少', '4% 比 8% 同成本便宜 3%-5%（成本20差1-2元，成本150差8-10元）。按哪个开票就用哪套，不要混用。'),
    ('', ''),
    ('想凑"好看价"怎么办', '只能往上凑（106→110 使 D 从 8.3 降到 7.9，安全）；往下凑 3 元以上就会破 8.5。'),
]
r = 3
for a, b in body:
    ws5.cell(row=r, column=1, value=a).font = Font(bold=True, size=10)
    c = ws5.cell(row=r, column=2, value=b); c.font = Font(size=10)
    c.alignment = Alignment(wrap_text=True, vertical='center')
    r += 1
ws5.column_dimensions['A'].width = 24
ws5.column_dimensions['B'].width = 105

# ===== 9结尾备选 =====
ws6 = wb.create_sheet('备选-9结尾')
ws6['A1'] = '备选方案：价格必须 9 结尾（等价 10 元步长）——做不到 7-8.5'
ws6['A1'].font = Font(bold=True, size=14)
ws6['A2'] = '整数 + 9 结尾 = 价格只能 39/49/59…，步长固定 10 元。10 元步长对应成本 5.8 元一档，而低价段 D 窗口只有 2-3 元宽，所以低段必然错位：要么 49（D 9.3 亏）要么 59（D 6.0 偏赚）。'
ws6['A2'].font = Font(size=9, color='C00000')
ws6.merge_cells('A2:G2')
hdr(ws6, 4, ['成本价\n下限', '成本价\n上限', '建议活动价', '投产平衡点\n(成本上限)', '投产平衡点\n(成本下限)', '毛利区间', '说明'])
r = 5
for i, (lo, hi, p) in enumerate(ALT[0.08]):
    ws6.cell(row=r, column=1, value=lo)
    ws6.cell(row=r, column=2, value=hi)
    ws6.cell(row=r, column=3, value=p)
    ws6.cell(row=r, column=4, value=round(D(p, hi, 0.08), 2))
    ws6.cell(row=r, column=5, value=round(D(p, lo, 0.08), 2))
    ws6.cell(row=r, column=6, value=f"{100/D(p,hi,0.08):.1f}%~{100/D(p,lo,0.08):.1f}%")
    ws6.cell(row=r, column=7, value='达上限' if D(p, hi, 0.08) <= 8.5 else '破线')
    for c in range(1, 8):
        cell = ws6.cell(row=r, column=c)
        cell.border = BD; cell.alignment = CEN
        if i % 2 == 0:
            cell.fill = STRIPE
    r += 1
for col, w in zip('ABCDEFG', [10, 10, 12, 16, 16, 14, 10]):
    ws6.column_dimensions[col].width = w

# ===== 与旧表对照 =====
ws7 = wb.create_sheet('新旧对照')
ws7['A1'] = '新旧价对照（成本价按整数、税点8%口径）'
ws7['A1'].font = Font(bold=True, size=14)
hdr(ws7, 3, ['成本价', '原活动价', '原投产平衡点', '新活动价', '新投产平衡点', '需涨价', '涨幅'])
old = [(16, 49), (22, 59), (29, 69), (36, 79), (43, 89), (50, 99), (57, 109),
       (63, 119), (69, 129), (75, 139), (81, 149), (87, 159), (93, 169),
       (99, 179), (105, 189), (111, 199), (117, 209), (128, 219), (139, 229), (150, 239)]

def newp(h):
    for lo, hi, p in TABLES[0.08]:
        if h <= hi:
            return p
    return TABLES[0.08][-1][2]

for i, (h, p) in enumerate(old):
    r = 4 + i
    np_ = newp(h)
    ws7.cell(row=r, column=1, value=h)
    ws7.cell(row=r, column=2, value=p)
    ws7.cell(row=r, column=3, value=round(D(p, h, 0.08), 2))
    ws7.cell(row=r, column=4, value=np_)
    ws7.cell(row=r, column=5, value=round(D(np_, h, 0.08), 2))
    ws7.cell(row=r, column=6, value=np_ - p)
    ws7.cell(row=r, column=7, value=f"{(np_/p-1)*100:.0f}%")
    for c in range(1, 8):
        cell = ws7.cell(row=r, column=c)
        cell.border = BD; cell.alignment = CEN
    ws7.cell(row=r, column=3).fill = KEY
    ws7.cell(row=r, column=4).font = Font(bold=True, color='C00000')
for col, w in zip('ABCDEFG', [9, 11, 14, 11, 14, 9, 9]):
    ws7.column_dimensions[col].width = w

out = r'D:\psrun\00_文档\唐狮-定价表-整数版-双税点.xlsx'
wb.save(out)
print('saved', out)
for tax, rows in TABLES.items():
    print(f'\n--- tax {tax}, {len(rows)} rows')
    for lo, hi, p in rows:
        print(f'{lo:>4}-{hi:<4} P={p:<4} D={D(p,lo,tax):5.2f}~{D(p,hi,tax):5.2f}  毛利{100/D(p,hi,tax):.1f}%~{100/D(p,lo,tax):.1f}%')
print('\n9结尾备选', len(ALT[0.08]), 'rows')
f1, f2 = ded_sens()
print('抽佣敏感: 10.5%%价 %.1f -> 9.5%%价 %.1f (%.1f%%)' % (f1, f2, (f2/f1-1)*100))
