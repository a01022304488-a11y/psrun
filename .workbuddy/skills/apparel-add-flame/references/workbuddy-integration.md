# WorkBuddy 本机集成说明（火焰组件）

本技能从 Codex 迁移后接进本工作区的实际操作通道。**开工先读这份，再看 SKILL.md 正文。**

## 1. 环境（2026-10-24 实测）

| 项 | 值 |
|---|---|
| Python | `C:\Users\Administrator\.workbuddy\binaries\python\envs\default\Scripts\python.exe` |
| Pillow | 12.3.0（`place_flame.py` 只用标准库，不需要 Pillow） |
| PS 通道 | `C:\Users\Administrator\WorkBuddy\2026-10-16-13-28-36\ps-suite-mcp\src` |
| 运行目录 | `C:\tmp\psrun\`（已存在） |

## 2. 资源路径（2026-10-24 逐个验证存在）

| 用途 | 路径 | 状态 |
|---|---|---|
| 原始火焰 PSD | `C:\ceshi\psd\psd组件`（组件1–8 源文件 + 同名预览 JPG） | ✅ |
| 绒毛图库 | `C:\ceshi\psd\绒毛图片\各种绒毛集合` | ✅ |
| 有火焰参考图（40 张） | `C:\Users\Administrator\Desktop\1\有火焰` | ✅ |
| 无火焰参考图（38 张） | `C:\Users\Administrator\Desktop\1\无火焰` | ✅ |

组件选择已实测：组件4 = 橙色火圈、组件7 = 窄高火圈（优先）；组件1 横向火焰、2 蓝色水环、3 符号造型、5/6 含球体、8 冰火图形 —— **不得无理由贴进裤装主图**。

## 3. 为什么必须在 `C:\tmp\psrun\` 跑

Security Center 新规：`主图制作\ps\**` 与 `C:\ceshi\psd\**` 对 **bash / python / PowerShell 完全拒读写**（host 的 Read/Write/Edit 不受影响）。

1. 用 host Read/Write 把脚本搬到 `C:\tmp\psrun\`
2. 在 `C:\tmp\psrun\` 里跑
3. 结果用 host Read 读回

绒毛图要进 PIL 时，PS 代拷：`C:\tmp\pile_copy.py`。

## 4. PS 调用方式

```python
import sys
SRC = r"C:\Users\Administrator\WorkBuddy\2026-10-16-13-28-36\ps-suite-mcp\src"
sys.path.insert(0, SRC)
import ps_com
ps = ps_com.PSCom()
ps.activate_document(r"C:\ceshi\输出\<款号>\主图1.psd")
print(ps.run_jsx(JSX)["result"])
```

命令行探针（在 `C:\tmp\psrun\` 下）：

```
python pscall.py info          # 文档信息
python pscall.py tree 8        # 图层树
python pscall.py call <cmd> '{}'
```

photoshop MCP（`mcp__photoshop__ps_layer_tree` / `ps_smart_info` / `ps_export` 等）只用于看图、导 PNG 验收。

**SO 变换四角必须走 Action Manager**（DOM `bounds` 受蒙版/透明区影响，会算错，防 B8）：

```jsx
var r = new ActionReference();
r.putEnumerated(stringIDToTypeID("Lyr "), charIDToTypeID("Ordn"), charIDToTypeID("Trgt"));
var sm = executeActionGet(r).getObjectValue(stringIDToTypeID("smartObjectMore"));
var tr = sm.getList(stringIDToTypeID("transform"));   // 8 个数 = 完整四角
```

## 5. 本工作区口径（三条，与原技能默认值不同）

1. **模板自带火焰槽位**：M03/M04/M14 等新版母版的「火焰文字01/02 = 常规/加绒可选」是模板固定标识（`master_kept`），套版直接产出 → **不需要本技能**。本技能只用于母版无火焰、或给已有成品补火焰。
2. **SKU 加绒相反**：`<颜色>加绒.jpg` 素材**图内自带火焰** → 必须隐藏模板火焰/绒毛组件（E21/E38）。**与本技能互为反向，别混用。**
3. **三种比例分别重算**：主图1（1:1）/ 视频图1（3:4，750×1000）/ 长图（2:3，800×1200）位置不共用一套坐标。

## 6. 输出与回写

- 目录：`C:\ceshi\输出\<款号>\`
- 该目录属 `C:\ceshi\**`，**动笔前先问用户是否放行本次写入**；未放行落在 WorkBuddy 区
- 交付后**立刻**回写飞书：上传成品图 → 状态 `fldaK9YoEQ` → 成品位置 `fldMzuVn2v` → 独立读回
- 字段清单：`docs/上架图-飞书字段清单.md`

## 7. 相关文档索引

| 文件 | 用途 |
|---|---|
| `rules/上架图-出图纪律与自检清单.md` | E21/E38 加绒与火焰规则、三道闸 |
| `rules/上架图作业手册.md` | 整套上架图构成、命名、尺寸 |
| `rules/主图制作-完整作业手册.md` | Part B 错误案例库 B1–B9（含 B8 变形） |
| `docs/模板规格索引.md` | 母版规格（含火焰文字层） |
| `docs/上架图-飞书字段清单.md` | 飞书字段 id |
| `.workbuddy/skills/apparel-aspect-ratio-adapt/` | 姊妹技能：1:1 → 2:3/3:4 比例适配 |

## 8. 与原技能的差异清单

1. 新增第 0 节：PS 通道 + 沙盒（`C:\tmp\psrun\`）+ 写入边界 + 工作方式
2. 新增 §1.5 本地口径：模板自带火焰槽位 / SKU 加绒反向规则 / 绒毛按文件名 / 三比例分别重算
3. 资源路径已逐个实测存在，写进第 2 节
4. 新增第 4 节错误库：B8、单轴拉伸、双重放大、火焰重影、黑底残留、随机贴图
5. 交付加飞书回写闭环
6. 去掉 Codex 专有 `agents/openai.yaml`（WorkBuddy 用 Skill 工具调用）
