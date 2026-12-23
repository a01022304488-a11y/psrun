# psrun — 服装上架图自动出图引擎

读飞书需求行 → 套 PSD 母版 → 出 19 张上架图（主图 / 视频图 / 长图 / SKU / 吊牌）→ 自动验收（E 判据）→ 回写结果。

> 项目功能总览（简历版）见 [`00_文档/项目简历-功能描述.md`](00_文档/项目简历-功能描述.md)。

---

## 一、环境要求（硬门槛，缺一项跑不起来）

| 项 | 要求 | 说明 |
|---|---|---|
| 操作系统 | Windows 10 / 11（64 位） | 依赖 Photoshop COM，macOS 不支持 |
| Photoshop | 2025（27.x） | 必须是完整安装版，能启动 COM。**运行前 PS 要先关闭**，由脚本自己拉起 |
| Python | **3.13+** | `check_env.py` 会卡版本 |
| 磁盘 | D 盘 ≥ 100 GB 可用 | 默认路径 `D:/psrun`；换盘改 `config/psrun.json` 的 paths |
| 字体 | `SourceHanSansCN-Heavy.otf` | 装进 `C:\Windows\Fonts\`，缺了标题必出问题 |
| 字体（可选） | `msyhbd.ttc`、`simsun.ttc` | 面料成分图用，Windows 自带 |
| Node.js | 20+（只在改前端时需要） | 出图本身不需要 Node |

---

## 二、从零跑起来（8 步）

### 1. 克隆到 D 盘

```bat
git clone git@gitee.com:heihuzi_alex/automatic-ps-image-generation.git D:\psrun
cd /d D:\psrun
```

> 路径默认必须 `D:\psrun`（引擎配置里写的就是它）。要换位置就改 `07_运行区\config\psrun.json` 里 `paths` 全部字段。

### 2. 建虚拟环境并装依赖

```bat
cd /d D:\psrun\07_运行区
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -U pip
.venv\Scripts\python.exe -m pip install -r D:\psrun\requirements.txt
```

`跑图.bat` 会自动优先使用 `07_运行区\.venv`，不用手动激活。

### 3. 拿母版库（11 GB，不在仓库里）

母版是 PSD，体积太大只走共享盘。向管理员要 `masters_<日期>\` 整个目录，放到：

```
D:\psrun\02_母版库\masters\
  ├─ 主图1\      M01_1比1.psd  M01_3比4.psd  M01_2比3.psd …
  ├─ SKU模板\  ├─ 视频图3\  ├─ 视频图4\  ├─ 视频图5\  └─ 吊牌模板\
```

再建**两条**目录联接（**普通用户权限即可，不需要管理员**）：

```bat
:: 引擎读母版走这条（config 里的 paths.masters）
mklink /J "D:\psrun\07_运行区\masters" "D:\psrun\02_母版库\masters"

:: 自检和部分脚本读这条，路径不同但是同一份母版，两条都要建
mklink /J "D:\psrun\07_运行区\psd\psd母版" "D:\psrun\02_母版库\masters"
```

> 两条缺一条，`跑图.bat check` 就会在「母版库」那一项报 ❌。

套图素材目录同理（按需）：

```bat
mklink /J "D:\psrun\07_运行区\zhutu" "\\<共享盘>\zhutu"
```

校验母版没被改坏：

```bat
python D:\psrun\06_工具\asset_manifest.py verify
```

### 4. 复制并填写本机配置

```bat
copy D:\psrun\07_运行区\config\psrun.example.json D:\psrun\07_运行区\config\psrun.json
```

打开 `psrun.json`，**必填 4 项 + 必须确认 1 项**（其余保持默认）：

| 字段 | 填什么 |
|---|---|
| `feishu.base_token` | 需求清单所在飞书多维表格的 app_token（`QG4...` 开头），找业务方要 |
| `feishu.table_id` | 需求清单的 table_id（`tbl...` 开头） |
| `feishu.node` | 本机 `node.exe` 绝对路径，`where node` 查 |
| `feishu.cli` | `@larksuite/cli` 的 `run.js` 绝对路径，即 `...\node_modules\@larksuite\cli\scripts\run.js` |
| `paths.output` | **成品输出根目录，必须按你自己的盘改**，见下 |

> `psrun.json` 已在 `.gitignore`，**不要提交**。

#### 输出路径（最容易忘，务必改）

```json
"paths": {
  "output": "D:/psrun/07_运行区/输出"
}
```

- 这是**每单成品图片落地的根目录**，一单几百 MB，按 `<档口>/<款号>/` 自动建子目录（不会因目录不存在报错，引擎自己创建）。
- 默认写在 D 盘。**D 盘空间不够、或者你想直接落到共享盘 / 别的盘，就改成你的路径**：
  - 别的本地盘：`"E:/出图输出"`
  - 网络驱动器（先映射盘符再用，别直接写 `\\server\share`，PS 存盘走 UNC 不稳）：`"Z:/出图输出"`
- 改完**重启后台服务**才生效（命令行跑单每次读最新配置，不用重启）。
- 也可以用环境变量临时覆盖，优先级高于配置：`set PSRUN_OUT_ROOT=E:\出图输出`
- 后台页面「配置 → 路径 → 成品输出根」也能改，效果一样。

### 5. 配飞书通道（二选一）

**A. 在线（推荐）** —— 上一步 4 个字段填全，直接跑。

**B. 离线** —— 没有飞书权限时，向同事要一份 `feishu_rows.jsonl`，放到
`D:\psrun\07_运行区\psrun\feishu_rows.jsonl`，跑图前设：

```bat
set PSRUN_OFFLINE=1
```

### 6. （可选）前端

只在要用后台页面时需要：

```bat
cd /d D:\psrun\07_运行区\web-ui
npm ci
npm run build     :: 产物进 dist\，由后台服务托管
```

开发时用 `npm run dev`（vite 热更新），接口代理见 `vite.config.js`。

### 7. 自检 —— **必须全绿再跑单**

```bat
cd /d D:\psrun\07_运行区
跑图.bat check
跑图.bat check --ps        :: 额外验 Photoshop COM 通道（先手动打开 PS）
```

输出 `结论：全部通过 ✅` 才继续。有 ❌ 按提示补：缺依赖回第 2 步、缺母版回第 3 步、缺字体回第一节。

### 8. 跑第一单

```bat
跑图.bat 132 --plan        :: 只打工序表，不碰 PS，先看它要干什么
跑图.bat 132 --run         :: 真出图
```

产物：`D:\psrun\07_运行区\输出\<档口>\<款号>\`

后台页面（重跑 / 审核 / 改小字时用）：

```bat
D:\psrun\07_运行区\启动服务.bat
```

浏览器开 http://127.0.0.1:8765

---

## 三、目录对照

| 路径 | 内容 | 进 git |
|---|---|---|
| `D:/psrun/07_运行区/psrun/` | 出图引擎核心（`suite.py` `pipeline.py` `minimal.py` `ps_bbox.py` `masterpath.py` `spec_gen.py`） | ✅ |
| `D:/psrun/07_运行区/psrun/specs/` | 母版规格：比例 / 位移 / 标题结构，出图正误取决于它 | ✅ |
| `D:/psrun/07_运行区/api/` | FastAPI 后台（需求 / 任务 / 审核 / 配置） | ✅ |
| `D:/psrun/07_运行区/web-ui/` | React + Antd 前端 | ✅ 源码 |
| `D:/psrun/07_运行区/check_suite.py` | 验收判据 E 编号体系，团队唯一标准 | ✅ |
| `D:/psrun/00_文档/` | PRD / 作业手册 / 出图纪律 / 复盘 | ✅ |
| `D:/psrun/02_母版库/` | PSD 母版 11 GB | ❌ 共享盘 |
| `D:/psrun/03_模板源/` | 模板源 PSD 2.9 GB | ❌ 共享盘 |
| `paths.output`（默认 `D:/psrun/07_运行区/输出/`） | 成品，每单几百 MB，**路径按机器改** | ❌ |
| `D:/psrun/07_运行区/config/psrun.json` | 本机配置（含飞书 token） | ❌ 只提 `psrun.example.json` |
| `D:/psrun/90_归档/` | 历史快照 / 回传包 | ❌ 只有 `RESTORE.md` |

---

## 四、四条踩过坑的硬约束（别改）

1. **绝不许强杀 Photoshop**。`taskkill /F /IM Photoshop.exe` 会留下约 16 GB scratch 临时文件在 C 盘，连杀几次就把盘塞满。退出必须走 `ps.app.DisplayDialogs = 3` + `ps.app.Quit()`（`ps_bbox.py` 已实现）。
2. **位移量测必须来自 PS 主体**（`ps_bbox.measure`）。它返回 `None` = 缓存缺失 = 位移静默变 0 → 文字必压衣服。复杂背景 + 全幅人像尤其要先 warm 再出。
3. **文案区必须留白**。主图1 / 视频图1–3 / 长图 的文字不许压主体，间隙 ≥15px，且**不能落在 10±2px**——那是旧封顶盲区造成的假通过，`check_suite.py` 单独盯这一项。
4. **常规厚度不加火球**。主图火焰组件留空 = 关闭全部火焰组。母版出厂默认那组是可见的，别信"原样"。

---

## 五、常见问题

| 现象 | 原因 / 处理 |
|---|---|
| `check` 报 psd_tools 导入失败 | 依赖没装，或 bat 用错了 Python。确认 `07_运行区\.venv` 存在且装全 `requirements.txt` |
| 卡在「主体选择预热」，PS 空转 | PS 27.4 的选择主体不可用。`config/psrun.json` 设 `render.skip_warm = true`，位移改走缩略法（精度降，主图1 需人工复核） |
| 读飞书失败 | 4 个 feishu 字段没填全，或机器没网。先 `set PSRUN_OFFLINE=1` 走本地 jsonl |
| 母版库显示 0 个 PSD | junction 没建，或层级不对（应是 `masters\主图1\*.psd`） |
| 标题字体变成默认字体 | `SourceHanSansCN-Heavy.otf` 没装进 `C:\Windows\Fonts\` |
| 后台页面 404 | 没跑 `npm run build`，`dist\` 缺失 |
| 出图成功但找不到文件 | `paths.output` 还是默认的 D 盘路径，去那里找；或改成你自己的盘后忘了重启后台服务 |
| 出图到一半报磁盘满 | 输出根没改，D 盘被成品塞满。改 `paths.output` 到空间大的盘，或清 `07_运行区\输出` |

---

## 六、协作

- **新人接入**：发 `D:/psrun/00_文档/新人接入清单.md` 给他，里面有可直接转发的说明
- 提交什么 / 不提交什么 / 分支与提交信息规范 → `D:/psrun/00_文档/仓库提交规范.md`
- 版本管理与远端选型 → `D:/psrun/00_文档/版本管理方案.md`
- 出图纪律与 E 判据清单 → `D:/psrun/00_文档/rules/上架图-出图纪律与自检清单.md`

```bat
git switch -c feat/req140-video3
git commit -m "fix(E165): 文字压主体改为通用几何避让"
```

---

## 七、硬编码路径必须配置化（多环境 / 多人开发硬规则）

> 起因：测试环境、每个人机器的路径都不同。任何写死的盘符 / 目录 / 解释器都会让「同一份代码在 A 机跑通、在 B 机静默指错」。
> 本节是**提交前必查项**，不是建议。2026-12-08 全量扫描：43 个文件 / 245 行命中。

### 1. 硬规则（5 条）

1. **禁止字面量绝对路径**：代码里不许出现 `C:/Users/<人>`、`D:/psrun`、`E:/ceshi`、`G:/3.PS模板`、`C:/tmp`、`主图制作` 这类机器专属路径。一律走 `appconfig.path("paths.xxx", 默认值)` / `appconfig.get(...)`，或环境变量 `PSRUN_*`。
2. **默认值不许带机器假设**：`appconfig.DEFAULTS` 里不许写死某台机的盘符。能在运行时按 `run_dir` 推导的就推导；推导不出来的**必须 fail fast**（启动直接报错），不许静默 fallback 到一个不存在的目录。
3. **新增配置项三处同步**：`psrun/appconfig.py` 的 `DEFAULTS` + `SCHEMA`（后台「配置」页可改）+ `07_运行区/config/psrun.example.json`。改 `paths.*` 后**必须重启服务**（常量在 import 时求值）。
4. **测试 / 基准数据也要可移植**：`psrun/tests/*.json` 里的素材绝对路径改成相对 `paths.input_root`，或改用仓库内 fixtures；缺素材时明确 skip，不许假绿。
5. **文档里的路径用占位符**：README / 手册写 `<项目根>`、`<共享盘>`，不要写死某台机的路径，避免新人照抄。

### 2. 现状清单（必须改的按 A / B / C 分级）

**A 类 —— 运行时会指错，必须改**

| 文件 | 行 | 现状 | 应改成 |
|---|---|---|---|
| `psrun/minimal.py` | 538–814（17 处） | `"file": "E:/ceshi/上衣模板/…"`（视频图4 色数 + 主图1 SS01–SS09） | 新增 `paths.masters_top_extra`，或改成 `masters_top` 下的相对路径 |
| `psrun/top_suite.py` | 29 / 31 / 40 / 1287 | `sys.path.insert(ps-suite-mcp/src)`、`PROJ=…/主图制作`、`REMBG_PY=C:/tmp/rembg_env`、`G:/…输入/` | `paths.ps_bridge` / 新增 `paths.proj` / `paths.rembg_py`（或 `PSRUN_REMBG_PY`）/ 新增 `paths.input_root` |
| `psrun/suite.py` | 2379 / 9979 | `sys.path.insert(0,'D:/psrun/07_运行区/psrun')`、`DERIVE3="D:/psrun/…/derive3.py"` | `appconfig.HERE` / `appconfig.RUN` |
| `psrun/suite.py` | 7295–7303 | 旧机 → 本机 路径本地化映射表（`E:/ceshi`、`C:/ceshi`、`C:/tmp/psrun`、`G:/…输出`） | 抽成配置项 `paths.legacy_map`，确认无引用后删 |
| `api/server.py` | 4019（原 4003/4017） | `MASTERS_G = r"G:/3.PS模板/AI模板/psd母版"` —— 模板库预览页根目录，`_mroot()` 优先用它；`root_source` 原来返回 `G/D` | **2026-12-09 已改**：`MASTERS_G = appconfig.path("paths.masters_source", 默认 G:)`，`root_source` 改 `source/engine`（此前配置页「母版源库（G 盘）」改了不生效） |
| `check_suite.py` | 1677 | `sys.path.insert(0, "C:/tmp/psrun")` | `appconfig.HERE` |
| `psrun/check_env.py` | 31 | `root = os.environ.get("PSRUN_ROOT") or r"D:\psrun\07_运行区\psrun"`（自检因此常年报 11 项不通过） | `appconfig.RUN + "/psrun"` |
| `psrun/fixed_suite.py` | 18 / 27 | `RUN`、`MASTER_DIR` | `appconfig.RUN` / `paths.masters` |
| `psrun/ps_copy_src.py` | 20 / 21 | `SRC_ROOT`、`DST_ROOT` | `paths.input_root` / `paths.crop` |
| `psrun/ps_measure.py`、`ps_measure15.py`、`measure_bbox.py` | 65–67 / 51–53 / 25–26 | `ROOT` / `TMP` / `OUTDIR` 全是 `D:/psrun/…` | `paths.input_root` / `paths.work_tmp` |
| `psrun/export_rows.py`、`finalize.py` | 23,28 / 18 | `CWD="D:/psrun"`、`--out` 默认值 | `paths.row_cache` / `appconfig.ROOT` |
| `psrun/organize.py`、`cmp_cutout.py`、`plain_psd.py` | 18,22 / 22 / 23 | `sys.path.insert("D:/psrun/…")`、`BOARD` | `appconfig.HERE` / `paths.work_tmp` |
| `psrun/fabric_sheet.py`、`sku_flame4.py`、`copybank.py` | 239,249 / 18 / 14 | 临时图路径、`TPL`、`LIB` | `paths.work_tmp` / `paths.masters` / 新增配置项 |
| `06_工具/build_deploy.py` | 24–30 | 7 个旧机绝对路径（`C:/tmp`、`C:/ceshi`、旧 WorkBuddy 目录） | 已废弃：删除或整体重写 |
| `.workbuddy/skills/apparel-add-flame/references/resources.json` | 3–21 | 9 处旧机路径（含 `C:/Users/Administrator/Desktop/1`） | 改读配置，或随技能一起废弃 |

**B 类 —— 默认值带机器假设，漏配会静默指错**

- `psrun/appconfig.py` 的 `DEFAULTS`（24 项）仍是 `D:/psrun` 时代（`masters`、`output`、`tmp_root`、`fur`、`row_cache`…）。测试环境只改部分键时，其余会静默指向 `D:/psrun/...`。
- `07_运行区/config/psrun.example.json` 需与 `DEFAULTS` 同步更新。

**C 类 —— 不影响运行，但要标注 / 收敛**

- `api/handbook.json`（24 处）、`api/gen_handbook_md.py`：文档数据。
- `psrun/tests/pants_golden.json`、`person_golden.json`、`pants_roi_golden.json`：素材用 `G:/…输入/…` 绝对路径，换环境直接失效。
- `psrun/input_contract.py`（139 / 414 示例）、`web-ui/src/pages/{Requirements,NewRequirement}.tsx`（placeholder）、`masterpath.py` / `suite.py` 文档字符串。

### 3. 提交前自检（新增硬编码即拦）

```bash
# Git Bash / WSL，在项目根执行；正常应无输出
grep -rInE "C:/Users/|D:/psrun|E:/ceshi|G:/3\.PS模板|C:/tmp|主图制作|psrun_work" \
  07_运行区/psrun 07_运行区/api 07_运行区/check_suite.py 06_工具 \
  --include=*.py --include=*.jsx --include=*.ts --include=*.tsx --include=*.bat \
  | grep -v appconfig | grep -vE ":[0-9]+:\s*#"
```

（Windows 无 grep 时，用 `06_工具` 下的扫描脚本，规则同上；也可以把这条规则接进 `check_env.py` 做硬门禁。）

### 4. 验收标准

- **新环境只改 `config/psrun.json` 就能跑通**：`check_env.py` 全绿 → 启动服务 → 出一张图过三道闸（`suite --plan` 缺料为空、`check_suite.py` 全绿、`_en_check.py` 字号对齐）。
- 硬编码扫描**无新增命中**；确需写死的必须在行尾注释说明原因，并登记进本节 C 类白名单。
