# 生图流水线 · 内网部署包（2026-10-28）

本目录是「把现在这台机器上跑得通的整套出图流水线搬到另一台电脑」的完整安装包。
目标机断网也能装、也能跑（飞书数据改为本地文件提供，见第 6 节）。

---

## 1. 包里有什么

```
psrun_deploy/
├─ install.ps1                 ← 一键安装（管理员 PowerShell 跑这个）
├─ config.json                 ← 安装参数（路径/版本，可改）
├─ check_env.py                ← 装完自检（会自动装进 psrun）
├─ MANIFEST.txt                ← 文件清单
├─ README-部署说明.md          ← 本文件
├─ tools/rewrite_paths.py      ← 安装时把脚本里的绝对路径改成新机器的
├─ payload/
│  ├─ tmp/                     → 安装到 C:\tmp
│  │   ├─ check_suite.py derive3.py mkdir_out.py regen_specs.py …（流水线调用的散脚本）
│  │   └─ psrun/               → 主程序 + specs(母版规格) + plans + derived(衍生模板) + bbox_cache
│  ├─ ps-bridge/               → Photoshop 桥接（ps_com.py / bridge.jsx / ps_dialogs.py / server.py）
│  ├─ fonts/                   → SourceHanSansCN-Heavy.otf（火焰文字/标题用的思源黑体）
│  └─ ps-settings/             → Photoshop 2026 首选项与预设（可选导入）
├─ third_party/
│  ├─ python-3.13.14-amd64.exe → Python 安装包（静默安装，离线）
│  └─ wheels/                  → 离线依赖（版本与生产机严格一致）
└─ masters/                    → 母版库 psd母版（2.8G，主图1/SKU模板/吊牌模板/视频图3-5）
```

依赖版本（**别升级**，脚本是按这些版本调过的）：

| 包 | 版本 |
|---|---|
| Python | 3.13.14（64 位） |
| Pillow | 12.3.0 |
| numpy | 2.5.4 |
| psd-tools | 1.24.0 |
| pywin32 | 312 |
| attrs | 26.1.0 |

> 部署机**只装一个 Python**（现生产机上是两个环境：一个跑 PIL/psd_tools、一个跑 pywin32）。
> `install.ps1` 会把脚本里两处 `python.exe` 路径都改写成同一个 `C:\Python313\python.exe`。
> Python 安装包取自官方同文件（华为镜像下载，29,225,624 字节，`MZ` 头正常）。

---

## 2. 目标机前置条件

| 项 | 要求 |
|---|---|
| 系统 | Windows 10 / 11 **64 位** |
| 权限 | 管理员（装 Python、装字体、写注册表） |
| 磁盘 | C 盘 ≥ **8 GB**（母版库 2.8G + Python + 出图中间产物） |
| Photoshop | **需要单独安装，版本要与现在一致：Adobe Photoshop 2026（27.0）**。Adobe 的安装包受许可限制、体积数 GB，**不能打进本包**，请用你们自己的 CC 客户端/离线安装包装好并登录激活 |
| 网络 | 安装全程**不需要联网** |

---

## 3. 安装（三步）

1. 把整个 `psrun_deploy` 目录拷到目标机（U 盘/共享盘都行，**路径不要带空格和中文**，建议 `D:\psrun_deploy`）。
2. 开始菜单搜 **PowerShell → 右键「以管理员身份运行」**，然后：

   ```powershell
   cd D:\psrun_deploy
   Set-ExecutionPolicy -Scope Process Bypass -Force
   .\install.ps1
   ```

   脚本会依次做：检查环境 → 静默装 Python 3.13 → 离线装依赖（并注册 pywin32 COM）→ 复制程序与母版 →
   改写脚本里的绝对路径 → 装思源黑体 → 导入 PS 首选项 → 自检。

3. 看到 `安装完成 ✅` 即可。想先看会做什么、不动手：加 `-WhatIfOnly`：

   ```powershell
   .\install.ps1 -WhatIfOnly
   ```

可用参数：`-SkipPython`（已装 Python）、`-SkipFonts`、`-SkipPsSettings`、`-ConfigFile <路径>`。

---

## 4. 装完的目录约定（和现生产机一致）

| 用途 | 路径 |
|---|---|
| 程序 | `C:\tmp\psrun\`（suite.py / pipeline.py / minimal.py / finalize.py / specs / plans / derived） |
| 散脚本 | `C:\tmp\`（check_suite.py / derive3.py / mkdir_out.py …） |
| PS 桥接 | `C:\tmp\ps-bridge\src\` |
| 母版库 | `C:\ceshi\psd\psd母版\`（主图1 / SKU模板 / 吊牌模板 / 视频图3 / 视频图4 / 视频图5） |
| 源素材 | `C:\ceshi\zhutu\套图\<款号>\`（SKU图素材 / 主图素材 / 视频图素材） |
| 成品 | `C:\ceshi\输出\<款号>\` |

> 想装到别的盘：改 `config.json` 里的 `tmpRoot / installRoot / dataRoot / psBridge / pythonHome` 再跑 `install.ps1`，
> 脚本会按新旧路径改写 `*.py`（脚本里的绝对路径）、`specs/*.json` 与 `plans/*.json`（母版/素材/输出路径），
> 覆盖 `C:/ceshi`、`C:/tmp/psrun`、两个 `python.exe`、`ps-bridge` 这几类前缀；正斜杠与反斜杠两种写法都会换。

---

## 5. 首次验证

```powershell
# 基础自检（Python/依赖/目录/母版/字体）
C:\Python313\python.exe C:\tmp\psrun\check_env.py

# 再验 Photoshop 通道（先把 PS 打开）
C:\Python313\python.exe C:\tmp\psrun\check_env.py --ps
```

期望结尾是 `结论：全部通过 ✅`。

> **重要**：思源黑体装完最好**重启一次系统**再开 PS；否则 PS 会拿 Adobe 黑体顶替，
> 火焰组件里那几行字（`SourceHanSansCN-Heavy`）字形会变。自检第 7 项会查这个字体。

---

## 6. 飞书数据：内网怎么办（务必看）

流水线原本从飞书多维表读需求（`需求编号 / 款号 / 模板 / 颜色 / 文案 / 火焰 / 素材路径 / 成品位置`）。
内网连不上飞书，所以加了**离线行数据**：

1. 在**能连飞书的机器**上导出：

   ```powershell
   C:\Python313\python.exe C:\tmp\psrun\export_rows.py
   # ✓ 已导出 91 条需求 → C:\tmp\psrun\feishu_rows.jsonl
   ```

2. 把 `feishu_rows.jsonl` 拷到内网机器的 `C:\tmp\psrun\` 下。

3. 内网机器上设置环境变量后正常跑：

   ```powershell
   $env:PSRUN_OFFLINE = "1"
   C:\Python313\python.exe C:\tmp\psrun\suite.py 89 --plan
   C:\Python313\python.exe C:\tmp\psrun\suite.py 89 --run
   ```

   - 没有 `PSRUN_OFFLINE` 时，行为与原来完全一样（走 lark-cli 连飞书）。
   - 也可以 `$env:PSRUN_ROWS = "D:\rows.jsonl"` 指定别的文件。
   - 需求变更后重新导一次 jsonl 即可。

**交付（finalize）在离线模式下不连飞书**：会把张数与文件清单写到成品目录的 `_交付清单.json`，
需要回传飞书时再拿这个清单在联网机器上补传。

界面上的「需求编号」只是个编号；一行数据里 `成品位置` 指向哪，图就出到哪。

---

## 7. Photoshop 相关

| 项 | 说明 |
|---|---|
| 版本 | 必须 **2026 (27.0)**。PS 主版本不同，`ps_com.py` 的 COM 通道与首选项路径都会对不上 |
| 首选项 | `payload/ps-settings` 是本机 `%APPDATA%\Adobe\Adobe Photoshop 2026\Adobe Photoshop 2026 Settings` 的副本（含 Preferences/预设），安装时若 PS 未运行会自动导入，原首选项会被重命名备份 |
| 字体 | 必装 `SourceHanSansCN-Heavy.otf`（脚本会自动装）；`Microsoft YaHei` / `SimSun` 系统自带 |
| 依赖动作 | 无。流水线全部通过 JSX + COM 直接驱动，不依赖任何录制动作或第三方插件 |
| 桥接 | `C:\tmp\ps-bridge\src\{ps_com.py, bridge.jsx}`，脚本用 `sys.path.insert` 引入，不需要装 MCP |

> **PS 本体为什么不在包里**：Adobe 安装包受许可限制不可随包分发，且体积数 GB。
> 请用你们自己的 Adobe 账号/离线包安装 **Photoshop 2026**，装完打开一次、登录激活，再跑 `check_env.py --ps`。

---

## 8. 挪素材（不在本包内）

`C:\ceshi\zhutu\套图\<款号>\` 是**每单的业务素材**（SKU图素材 / 主图素材 / 视频图素材），不属于程序，
请按需拷贝。目录内文件名必须符合 `rules/套图素材命名规范.md`（颜色名即文件名，如 `黑色.jpg`）；
不合规时用镜像脚本先镜像到 `src\<款号>\` 再用 `--src` 指过去。

---

## 9. 常见问题

| 现象 | 处理 |
|---|---|
| `install.ps1` 报「无法加载，因为在此系统上禁止运行脚本」 | `Set-ExecutionPolicy -Scope Process Bypass -Force` |
| pip 阶段报找不到匹配的 wheel | Python 版本不对（必须 3.13 64 位）。删掉 `C:\Python313` 重装 |
| `check_env.py` 报 pywin32 导入失败 | 跑 `C:\Python313\Scripts\pywin32_postinstall.py -install`（管理员） |
| PS 通道连不上 | 先手动打开 Photoshop；确认没有弹窗/未登录 |
| 出图报「set_text failed … not found」 | 母版换过但 specs 缓存旧 → `python C:\tmp\regen_specs.py` 重抽规格 |
| 火焰组文字字形变了 | 思源黑体没装或没重启 → 装字体后重启系统，重新出那几张 |
| 出图很慢 | 正常：一套 18 张约 2–4 分钟，PS 同时不要开别的文档 |

---

## 10. 装完的验收清单（建议照着勾）

- [ ] `check_env.py` 全绿
- [ ] `check_env.py --ps` 能打印 PS 版本
- [ ] `C:\Windows\Fonts\SourceHanSansCN-Heavy.otf` 存在
- [ ] `C:\ceshi\psd\psd母版\主图1\` 有 M01…M69 的 3 个比例
- [ ] 拷一个款号的素材到 `C:\ceshi\zhutu\套图\<款号>\`，`suite.py <需求编号> --plan` 不报缺料
- [ ] `suite.py <需求编号> --run` 出一套，`check_suite.py --dir C:\ceshi\输出\<款号> --size 1200 --jobs "<款号>_"` 全绿
