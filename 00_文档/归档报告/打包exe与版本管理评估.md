# 打包单 exe 可行性评估 + 版本管理建议

日期：2026-10-28 ｜ 对象：`D:\psrun`（PSD 批量出图流水线）

---

## 一、结论先说

| 问法 | 答案 |
|---|---|
| 能不能打成**单个 exe 双击即用** | **不能**（3 个层面的硬约束，见第二节） |
| 能不能做到**免装 Python 环境** | **能，已验证**（25 分钟内做出 PoC，29 MB 单文件，空 PATH 可跑，且成功连上 PS 27.4） |
| 能不能做到**免装 Photoshop** | **不能**（Adobe 许可 + 数 GB 体积，任何方案都绕不开） |
| 推荐形态 | **exe 启动器 + 同目录资产包**（半个免安装），或 onedir 便携文件夹 |

一句话：**能免掉 Python，免不掉 Photoshop 和 2.8 GB 母版。**

---

## 二、为什么「单文件全内嵌」不可行

### 1. Photoshop 必须是外部依赖（硬限制）

- 代码全部通过 COM（`Photoshop.Application`）驱动 PS，本地没有任何替代渲染器；
- 今天实测：PS **必须由 COM 以 `/Automation` 拉起**，普通双击启动的 PS 不注册自动化对象 → 报 `0x80080005`；
- PS 安装包受 Adobe 许可限制，不能随包分发，体积数 GB；
- 版本敏感：本机 PS **27.4** 可用，但脚本按 27.x 的 JSX/动作写死（`'Plc '`、`Mk Chnl` 等坑与版本绑定）。

→ 目标机无论如何都要预装 Photoshop 2026 并激活。

### 2. 资产体量放不进 exe

| 资产 | 体积 | 是否需要可写 |
|---|---|---|
| 母版库 217 个 PSD | 2.8 GB | 否（只读） |
| 衍生模板 `derived` | 229 MB | 是（可重建） |
| 规格缓存 `specs` | 3.7 MB | 是（重抽） |
| 火焰组件/绒毛素材 | 16 MB | 否 |
| 思源黑体 | 8.7 MB | 需装系统 |

onefile 会把内容解压到 `%TEMP%\_MEIxxxx`，若内嵌 3 GB：**每次启动解压 3 GB**（实测 29 MB 解压已 1.3 s，3 GB 约 60–90 s 且吃满磁盘）。不可接受。

### 3. 代码结构不适合直接冻结（需要改造）

| 阻塞点 | 实测数量 | 后果 |
|---|---|---|
| `subprocess` 调 `python.exe` 跑子脚本 | **20 处**（`PY_PS`/`PY_PIL` 4 个主入口） | 冻结后 `sys.executable` 就是 exe，`[PY_PS, minimal.py]` 直接失效 |
| 写死 `D:/psrun/07_运行区/...` | **130 个 py 文件** | 换机/换目录即崩 |
| `sys.path.insert(...)` 绝对路径 | **86 处** | 冻结后应用 `sys._MEIPASS` / 相对导入 |
| 依赖 `__file__` 定位兄弟脚本 | 多处 | onefile 下 `__file__` 在临时目录 |

---

## 三、我刚做的 PoC（可复现，在 `06_工具\_poc`）

```bash
python -m venv venv && venv/Scripts/pip install pyinstaller pillow numpy psd-tools pywin32
PyInstaller --onefile app.py
dist/poc_onefile.exe
```

| 指标 | onefile | onedir |
|---|---|---|
| 产物体积 | **29 MB**（单文件） | **67 MB**（文件夹） |
| 首次启动 | 3.7 s（含解压） | ~0.4 s |
| 二次启动 | 2.4 s | ~0.4 s |
| 内部运行 | 0.7–1.2 s | 同 |
| 清空 PATH（模拟无 Python） | **正常运行** | 正常运行 |
| PIL / numpy / psd_tools / pywin32 | 全部导入成功 | 同 |
| `GetActiveObject("Photoshop.Application")` | **成功，PS 27.4.0** | 同 |
| VC 运行时 | 已内嵌 `VCRUNTIME140/140_1` | 同 |
| Python 运行时 | 已内嵌 `python313.dll` | 同 |

**结论：打包链路本身没有技术障碍，"免 Python"这一半已经成立。**

---

## 四、推荐方案对比

| 方案 | 形态 | 体积 | 启动 | 优点 | 缺点 |
|---|---|---|---|---|---|
| **A. onefile + 外置 data**（推荐） | `出图工具.exe` + `data\` | 30 MB + 3 GB | 2–4 s | 单文件好分发，资产可增量更新 | 首次要拷 3 GB 资产 |
| **B. onedir 便携包** | 文件夹，双击 exe | 67 MB + 3 GB | <1 s | 启动最快、杀软误报最少、调试方便 | 不是"单文件" |
| C. onefile 全内嵌 | 一个 exe | 3 GB+ | 60–90 s | 字面意义上的单文件 | 不实用 |
| D. 现状（Python + install.ps1） | 安装包 | 3.3 GB | — | 已跑通、含环境自愈 | 需管理员、需装 Python |

建议：**A 或 B**。C 只在"必须一个文件"的硬需求下考虑，且要接受启动 1 分钟。

---

## 五、若做方案 A，关键步骤

1. **入口重构**（改动最大，20 处）
   `[PY_PS, MINIMAL, ...]` → `[sys.executable, "--entry", "minimal", ...]`；
   exe 顶部按 `argv[1]` 分发到 `suite / minimal / pipeline / derive3 / pil_ops / check_suite`。
   同时加 `multiprocessing.freeze_support()`。
2. **路径层收口**
   现有 `suite.PATH_MAP` + 新 `paths.py`（`C:\tmp\psrun` 那套雏形可直接用）：
   - 只读资源 → `exe目录\data\`
   - 可写（`_tmp`/`plans`/`bbox_cache`/`输出`）→ `%LOCALAPPDATA%\PSRun\` 或用户指定
3. **资产外置 + 完整性校验**
   `data\manifest.sha256`，启动时抽样校验（母版被误改会导致位移算错，属高发故障）。
4. **冻结配置**
   spec 里补 hidden imports：`win32com.client`、`pythoncom`、`pywintypes`、`win32timezone`；
   `collect_data_files('psd_tools')`、`collect_data_files('compression')`；
   排除 `scipy/matplotlib` 等未用重包（envs/default 里装着 scipy 1.18、fastapi，误收会胖 40 MB）。
5. **首次运行引导**
   检查项与 `check_env.py` 一致：PS 版本、字体、母版数量、可写目录；缺项弹窗给中文指引。
6. **发布工程化**
   代码签名（否则 SmartScreen/杀软拦）、版本号写进 exe 资源、`--version` 自检。

工作量粗估：**入口与路径重构 1.5–2 人日，冻结与发布 0.5 人日，回归测试 1 人日**。

---

## 六、兼容性风险清单

| 维度 | 风险 | 说明 / 实测 |
|---|---|---|
| **CPU 架构** | 只能 **x64** | 实测：`numpy` **无 win_arm64 wheel**（pillow/psd-tools/pywin32 有）；ARM64 Windows 只能跑 x64 仿真，且 PS 本身是 x64 → 不必做 ARM64 版 |
| 操作系统 | Win10 1809+ / Win11 x64 | VC 运行时已内嵌，无需装 redist；无需 .NET |
| **Photoshop** | 必须预装 **2026 (27.x)** 并激活 | 今天实测 27.4 可用；ProgID 随大版本变（`.180` = 2024、`.200` = 2026），装 2024 会连不上 |
| **启动方式** | PS 必须由 COM 拉起 | 用户先手动开 PS → `0x80080005`；exe 需在启动时先检测并提示"请先完全退出 PS" |
| 权限/完整性级别 | 跨级别 COM 不通 | 提权进程连非提权 PS 会失败；exe 与 PS 必须同级别 |
| **杀毒/SmartScreen** | onefile 高发误报 | 解压到 `%TEMP%` 是典型特征；需代码签名 + 首次运行时加白 |
| 字体 | 缺思源黑体 → 字形变化 | 装字体需管理员；exe 只能检测并提示，不能静默装 |
| 路径 | 中文/空格/长路径 | exe 放中文目录历史上有坑；`\\?\` 长路径需显式开启 |
| 飞书 | 需 node + lark-cli | 外置；离线模式（`PSRUN_OFFLINE=1`）可规避 |
| 依赖版本 | psd-tools 1.26 vs 生产 1.24 | 打包须锁版本，否则解析 PSD 结构差异会导致错层 |
| 多用户 | `%LOCALAPPDATA%` 各自独立 | 缓存/输出互不可见；共用母版需放公共只读目录 |

---

## 七、版本管理：需要，而且现在就该做

### 现状

- `D:\psrun` **没有 `.git`**（已确认）
- 已存在 **3 份代码副本**：`04_旧世代_psrun`、`01_部署包\payload\tmp\psrun`、`07_运行区\psrun`
- 今天的真实事故就是"缺版本管理"的直接后果：
  - 首轮路径改写漏了 136 个文件（`pipeline.py`/`minimal.py` 的 `SRC`），表现是全步骤 `No module named ps_com`；
  - `_pathmap.json` 被自己扫进去自我覆盖，导致第二轮改写静默 0 命中；
  - 两份副本里 `suite.py` 差 100 行（离线逻辑只在部署包里）——靠人肉比对才发现。

### 为什么协同开发"必须要"

1. **同一文件多人改**：`suite.py` 单文件 180 KB / 4.7 千行，两个人同时改必然互相覆盖。
2. **规则即代码**：项目有 E1–E89 的判据体系，改动必须可追溯到"哪条 E、谁改的、为什么"。
3. **模板/规格会变**：母版一改，`specs` 必须重抽；没有版本号就无法判断"这份 spec 对应哪版母版"。
4. **回滚需求真实存在**：今天已经回滚过一次（`M10_1比1` 还原、`_bak_20261026` 备份），目前靠手工复制文件。

### 建议方案

```
D:\psrun\                     ← git 仓库根
├─ .gitignore                 排除 99_软删除/01_部署包/02_母版库/03_模板源/
│                             05_工作数据/07_运行区/{输出,_tmp,derived}/__pycache__
├─ .gitattributes             *.psd filter=lfs diff=lfs merge=lfs -text
├─ 00_文档\  06_工具\          入库（30 MB 级）
├─ 07_运行区\{psrun,ps-bridge} 入库（代码 + specs(3.7M) + plans(1.5M)）
└─ assets\                    母版/组件 → Git LFS 或独立资产仓库
```

| 决策项 | 建议 | 理由 |
|---|---|---|
| 代码入库 | 是 | 纯文本，diff 有意义，冲突可解 |
| `specs/`、`plans/` 入库 | **是** | 各仅几 MB，决定出图结果，入库才能复现历史成品 |
| `derived/` 入库 | 否 | 229 MB，可由 `derive3.py` 重建 |
| PSD 母版 | Git LFS（2.8 GB）或 NAS + `manifest.sha256` | 二进制无 diff，LFS 有配额成本；若只有 1–2 人，外置+哈希更划算 |
| 输出成品 | 否 | 交付物，走网盘/飞书 |
| 分支模型 | `main`（可交付）+ `feat/<需求号>`；合并前跑 `check_suite` | 需求制驱动，与"需求编号"天然对应 |
| 提交规范 | `feat(需求89): …` / `fix(E48): …`，正文引用 E 编号 | 与现有 E 判据体系对齐，可检索 |
| 标签 | `v2026.10.28` 每次交付打 tag | 对应某次飞书交付批次 |
| 冲突治理前置 | **先把 `suite.py` 拆模块**（feishu / build_plan / steps / verify / paths） | 180 KB 单文件是冲突根源，拆完再谈多人协作 |

> 单人 + AI 场景同样值得上：今天半天内已经出现"三份副本、两次静默失败"，git 能把这些成本直接消掉。

---

## 八、附：PoC 产物

`D:\psrun\06_工具\_poc\`（可删，约 160 MB）
- `dist\poc_onefile.exe` 29 MB ／ `dist\poc_onedir\` 67 MB
- `venv\` 打包用虚拟环境
- `build_*.log` 构建日志
