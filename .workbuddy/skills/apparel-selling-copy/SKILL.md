---
name: apparel-selling-copy
description: 服装主图/套图的短文案选词助手：按飞书已登记的成分比例、针织或梭织、加绒与品名，从内置原创词库挑主标题、卖点标签、副文案候选，并检查已有文案是否违反成分与性能限制。用于主图/视频图/SKU 文案选词与自检；不负责出图、不写飞书、不替代项目制图规则。
---

# 服装主图文案（项目级）

## 0. 优先级（硬规则，先看这一节）

1. **本项目 `rules/` 的规则 > 本技能 > `references/copy-library.json` 词库。**
   - 冲突时一律按 `rules/` 走：`上架图-出图纪律与自检清单.md`（E104 字数与分隔符、E105 居中、E106 深色翻白、E107 SKU 加绒张数、E108 禁用词）、
     `PS作图规则-主图补充.md`、`PS制作规则-官方版第6版.md`。
2. **字数与结构不由文案决定**：母版那一层有几个字，就生成几个字；母版固定分隔符（` - ` `&` `·` 双空格 `/`）一个字符不动（E104）。
   词库只提供**候选词**，凑不上字数就换词，不许改母版结构、不许缩字号。
3. **本技能不做出图动作**：不改 PSD、不写飞书、不改 `suite.py` 的出图逻辑；只产出文字与检查结论。
4. **事实优先**：词库条目是「候选表达」，不是本品事实。事实不支持就不选，宁可用中性词，不编造成分、克重、弹力、抗皱、产地、销量。

## 1. 先取事实（来自飞书 / 素材，不猜）

| 事实 | 来源 |
|---|---|
| 成分比例 | 飞书「吊牌面料成分」（`100%棉`、`72%棉 28%聚酯纤维` 这类） |
| 织法 针织/梭织 | 面料串或飞书「品名」里的「针织/梭织」字样 |
| 加绒 | 飞书 `sku火焰组件` 1–4（SKU 加绒）、颜色列里的 `X加绒`（E107） |
| 品名/品类 | 飞书「品名」（裤装/上衣） |
| 版型/细节/工艺 | 素材图可确认的可见结构，或用户明确说明 |

图片只能支持**可见结构**，不能凭外观判断成分、弹力、抗皱、耐磨。

## 2. 选词规则（与 `references/rules.json` 一致）

- **纯棉**：只有棉 **=100%** 才可写「纯棉 / 全棉 / 100%棉」；混纺只能写「含棉 / 棉质混纺」（E43 + 本技能同口径）。
- **高棉**：棉 **> 50%**（**恰好 50% 不算**）且**非针织** → 禁用「垂顺 / 垂感 / 抗皱 / 免烫」及同义表达。
- **莱赛尔 > 50%** 或 **针织面料** → 上述三词允许进入候选。
- **针织优先于高棉**：棉 60% + 针织 → 三词仍可用，但**「耐磨」永久禁用**。
- 「允许」只解除用词限制：性能表达仍需事实支持（抗皱 ≠ 免烫，弹力 ≠ 高弹）。
- 同义词、空格、英文写法都不能绕过禁用词。

## 3. 与出图流程的对接（我改代码时的用法）

- 桥接模块：`C:/tmp/psrun/copybank.py`
  - `facts(fabric, pname, fleece)` → 已确认特征集合
  - `pick(n, facts, ban)` → 同字数候选（已剔除 E108 禁用词）
  - `fit_material(word, n, fabric)` → 材质词按槽位字数取库内等长写法（`纯棉` → `纯棉面料`）
- `suite.seg_fill` / `exact_cjk*` 先按 E108 过滤禁用词，再用词库补候选；**词库没合适词就回落到原词池**，不改变既有行为。
- 生成结果仍写进 job 的 `texts`，照常走 E104 字数校验、E105 居中、E106 深色翻白。

## 4. 命令行（词库浏览 / 筛选 / 检查）

```bash
PY="C:/Users/Administrator/.workbuddy/binaries/python/envs/default/Scripts/python.exe"
SK="C:/Users/Administrator/WorkBuddy/主图制作/.workbuddy/skills/apparel-selling-copy"

$PY $SK/scripts/copy_library.py catalog --features
$PY $SK/scripts/copy_library.py catalog --category 版型 --limit 30
$PY $SK/scripts/copy_library.py select --product product.json --limit 30 --explain
$PY $SK/scripts/copy_library.py check --product product.json --text 自然垂感 --text 宽松直筒
$PY $SK/scripts/copy_library.py validate
```

`catalog` 只是浏览；`select` 才按资料筛；`check` 逐条给 `eligible / blocked / needs_input / needs_evidence / review_required`。
`select` / `check` 不修改文件；只有用户要求扩库时才改 `copy-library.json`，改完跑 `validate`。

## 5. 词库

- 可读版本：`docs/文案库-服装主图-20261030.md`（180 条、9 分类）
- 机器版本（唯一真源）：`references/copy-library.json`
- 分类：材质 / 垂感抗皱 / 触感 / 弹力 / 厚薄保暖 / 版型 / 细节工艺 / 风格 / 场景

## 6. 输出约定

- 默认 3 组候选，每组：主标题（4–10 字）+ 2–3 条不重复卖点（2–8 字）+ 可选副文案（8–16 字），并标推荐组。
- **本项目的实际字数以母版层原文为准**（E104），上面区间只是缺省参考。
- 附一行依据（取自哪个事实、哪条规则），不默认输出长篇分析。
- 引用词库条目时给编号（如 `C019 自然垂感`），与用户原文区分开，不冒充飞书原文。
