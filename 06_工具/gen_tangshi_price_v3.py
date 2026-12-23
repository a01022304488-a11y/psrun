# -*- coding: utf-8 -*-
"""唐狮定价表 · 9结尾整数版（成本整数档 / 活动价 9 结尾 / 税点 4%+8%）"""
import math
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

RET = 0.45
BRAND, PLAT = 0.055, 0.05
DED = BRAND + PLAT
SHIP, INS, TAG, MISC, WH = 2.4, 2.5, 1.0, 0.5, 1.5
FIX = SHIP + INS + TAG + MISC + WH
LO, HI = 7.0, 8.5

def B(P, tax, d):
    return ((1 - RET) * P * (1 - tax - DED) - FIX - P / d) / (1 - RET)

def D(P, H, tax):
    ag = (1 - RET) * P * (1 - tax - DED) - (1 - RET) * H - FIX
    return P / ag if ag > 0 else float('inf')

def build(tax, start=0, end=185):
    """价格必须 9 结尾：39/49/59…（10 元步长），档位连续不空档"""
    rows, lo = [], start
    for p in [39 + 10 * i for i in range(0, 40)]:
        hi = math.floor(B(p, tax, HI))
        if hi < lo:
            continue
        rows.append((lo, hi, p))
        lo = hi + 1
        if lo > end:
            break
    return rows

T8, T4 = build(0.08), build(0.04)

wb = Workbook()
TH = PatternFill('solid', fgColor='1F3864')
SUB = PatternFill('solid', fgColor='BDD7EE')
KEY = PatternFill('solid', fgColor='FFF2CC')
BADF = PatternFill('solid', fgColor='FCE4D6')
OKF = PatternFill('solid', fgColor='E2EFDA')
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

def sheet(ws, tax, rows, title):
    ws['A1'] = title
    ws['A1'].font = Font(bold=True, size=14)
    params(ws, tax)
    cols = ['成本价\n下限', '成本价\n上限', '建议活动价\n(9结尾)', '实际投产平衡点\n(成本上限)',
            '实际投产平衡点\n(成本下限)', '实际毛利率', '是否落在\n7.0-8.5']
    hr = 7
    hdr(ws, hr, cols)
    for i, (lo, hi, p) in enumerate(rows):
        r = hr + 1 + i
        d_hi, d_lo = D(p, hi, tax), D(p, lo, tax) if lo > 0 else None
        ws.cell(row=r, column=1, value='≤9' if lo == 0 else lo)
        ws.cell(row=r, column=2, value=hi)
        ws.cell(row=r, column=3, value=p)
        ws.cell(row=r, column=4, value=round(d_hi, 2))
        ws.cell(row=r, column=5, value=round(d_lo, 2) if d_lo else '—')
        ws.cell(row=r, column=6, value=f"{100/d_hi:.1f}%~{100/d_lo:.1f}%" if d_lo else f"{100/d_hi:.1f}%")
        ok = (d_lo is None or d_lo >= LO) and d_hi <= HI
        ws.cell(row=r, column=7, value='达标' if ok else ('偏低(偏赚)' if d_hi <= HI else '破线'))
        for c in range(1, 8):
            cell = ws.cell(row=r, column=c)
            cell.border = BD; cell.alignment = CEN
            if i % 2 == 0:
                cell.fill = STRIPE
        ws.cell(row=r, column=3).font = Font(bold=True, size=12, color='C00000')
        ws.cell(row=r, column=7).fill = OKF if ok else BADF
    for col, w in zip('ABCDEFG', [10, 10, 13, 16, 16, 14, 13]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A8'
    ws.cell(row=hr + len(rows) + 2, column=1,
            value='「偏低(偏赚)」= D 低于 7，毛利比目标更厚（不是亏），原因是 9 结尾锁死 10 元步长，低客单的 D 窗口只有 2-3 元宽，价格只能整档跳。全部档位 D 上限 ≤8.5，不存在亏钱档。'
            ).font = GREY

ws8 = wb.active
ws8.title = '税点8%-9结尾'
sheet(ws8, 0.08, T8, '唐狮 · 定价表（税点8% ｜ 成本整数档、活动价 9 结尾、D 上限锁 8.5）')

ws4 = wb.create_sheet('税点4%-9结尾')
sheet(ws4, 0.04, T4, '唐狮 · 定价表（税点4% ｜ 成本整数档、活动价 9 结尾、D 上限锁 8.5）')

# ===== 为什么低段 D 会低于 7 =====
ws = wb.create_sheet('为什么低段偏低')
ws['A1'] = '为什么 9 结尾做不到全表 7-8.5'
ws['A1'].font = Font(bold=True, size=14)
ws['A2'] = '活动价 9 结尾 = 只能 39 / 49 / 59 / 69…，价格步长被锁死 10 元。10 元价格只能对应约 5.8 元成本（1.72 倍关系），但低价段"从 D=7 到 D=8.5"这段窗口只覆盖 2-3 元成本，价格跳一格就跨过整个窗口。'
ws['A2'].font = Font(size=10)
ws.merge_cells('A2:F2')
ws.row_dimensions[2].height = 34
hdr(ws, 4, ['活动价', 'D=7.0 时的成本', 'D=8.5 时的成本', '窗口宽度', '这一档实际覆盖的成本', '结论'])
r = 5
for p in [39, 49, 59, 79, 99, 119, 139, 159, 199, 249, 299]:
    a, b = B(p, 0.08, LO), B(p, 0.08, HI)
    ws.cell(row=r, column=1, value=p)
    ws.cell(row=r, column=2, value=round(a, 1))
    ws.cell(row=r, column=3, value=round(b, 1))
    ws.cell(row=r, column=4, value=round(b - a, 1))
    ws.cell(row=r, column=5, value='6 元（被步长决定）')
    ws.cell(row=r, column=6, value='窗口装不下 6 元 → 低段必然偏离' if b - a < 6 else '窗口装得下 → 可严格达标')
    for c in range(1, 7):
        cell = ws.cell(row=r, column=c)
        cell.border = BD; cell.alignment = CEN
    ws.cell(row=r, column=4).fill = BADF if b - a < 6 else OKF
    r += 1
for col, w in zip('ABCDEF', [10, 17, 17, 11, 22, 30]):
    ws.column_dimensions[col].width = w
ws.cell(row=r + 1, column=1, value='拐点在成本 47 左右：成本 ≥47 的款，D 完整落在 7.0-8.45；成本 <47 的款，D 会降到 5.7-7.0（偏赚）。').font = Font(size=10, bold=True, color='C00000')
ws.cell(row=r + 2, column=1, value='若低客单也必须卡 7-8.5，只能放开 9 结尾（见「严格版对照」页，价格是普通整数 43/51/61）。').font = Font(size=10)

# ===== 严格版对照（非 9 结尾） =====
ws2 = wb.create_sheet('严格版对照')
ws2['A1'] = '对照：如果允许非 9 结尾的整数价，全表可以严格落在 7.0-8.5'
ws2['A1'].font = Font(bold=True, size=14)
def build_strict(tax, start=8, end=180):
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
        pmin = next(p for p in range(20, 800) if math.floor(B(p, tax, HI)) >= hi)
        p = round(((1 - RET) * ((lo + hi) / 2) + FIX) / ((1 - RET) * (1 - tax - DED) - 1 / 7.75))
        p = min(max(p, pmin), pmax)
        while p > pmin and D(p, hi, tax) > HI:
            p -= 1
        while p < pmax and D(p, lo, tax) < LO:
            p += 1
        rows.append((lo, hi, p))
        lo = hi + 1
    return rows

S8 = build_strict(0.08)
hdr(ws2, 3, ['成本价下限', '成本价上限', '活动价(普通整数)', '平衡点@上限', '平衡点@下限'])
r = 4
for lo, hi, p in S8:
    ws2.cell(row=r, column=1, value=lo)
    ws2.cell(row=r, column=2, value=hi)
    ws2.cell(row=r, column=3, value=p)
    ws2.cell(row=r, column=4, value=round(D(p, hi, 0.08), 2))
    ws2.cell(row=r, column=5, value=round(D(p, lo, 0.08), 2))
    for c in range(1, 6):
        cell = ws2.cell(row=r, column=c)
        cell.border = BD; cell.alignment = CEN
    ws2.cell(row=r, column=3).font = Font(bold=True, color='C00000')
    r += 1
for col, w in zip('ABCDE', [11, 11, 15, 13, 13]):
    ws2.column_dimensions[col].width = w

# ===== 新旧对照 =====
ws3 = wb.create_sheet('新旧对照')
ws3['A1'] = '原价 → 新价（税点8%）'
ws3['A1'].font = Font(bold=True, size=14)
hdr(ws3, 3, ['成本价', '原活动价', '原平衡点', '新活动价', '新平衡点', '需涨价', '涨幅'])
old = [(16, 49), (22, 59), (29, 69), (36, 79), (43, 89), (50, 99), (57, 109),
       (63, 119), (69, 129), (75, 139), (81, 149), (87, 159), (93, 169),
       (99, 179), (105, 189), (111, 199), (117, 209), (128, 219), (139, 229), (150, 239)]

def np8(h):
    for lo, hi, p in T8:
        if h <= hi:
            return p
    return T8[-1][2]

for i, (h, p) in enumerate(old):
    r = 4 + i
    v = np8(h)
    ws3.cell(row=r, column=1, value=h)
    ws3.cell(row=r, column=2, value=p)
    ws3.cell(row=r, column=3, value=round(D(p, h, 0.08), 2))
    ws3.cell(row=r, column=4, value=v)
    ws3.cell(row=r, column=5, value=round(D(v, h, 0.08), 2))
    ws3.cell(row=r, column=6, value=v - p)
    ws3.cell(row=r, column=7, value=f"{(v/p-1)*100:.0f}%")
    for c in range(1, 8):
        cell = ws3.cell(row=r, column=c)
        cell.border = BD; cell.alignment = CEN
    ws3.cell(row=r, column=3).fill = KEY
    ws3.cell(row=r, column=4).font = Font(bold=True, color='C00000')
for col, w in zip('ABCDEFG', [9, 11, 12, 11, 12, 9, 9]):
    ws3.column_dimensions[col].width = w

out = r'D:\psrun\00_文档\唐狮-定价表-9结尾-双税点.xlsx'
wb.save(out)
print('saved', out)
for name, t in (('8%', T8), ('4%', T4)):
    print(f'\n--- {name}  {len(t)} 档')
    for lo, hi, p in t:
        print(f'{lo:>4}-{hi:<4} P={p:<4} D={D(p,lo,0.08 if name=="8%" else 0.04):5.2f}~{D(p,hi,0.08 if name=="8%" else 0.04):5.2f}')
