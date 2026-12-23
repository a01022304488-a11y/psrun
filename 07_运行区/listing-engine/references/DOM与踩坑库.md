# DOM 定位与踩坑库｜抖店发品页实测（2026-11-11 ~ 11-17）

全部来自真实操作，遇到同类现象可直接按「修法」处理，不要重新摸索。脚本片段用 `ego-browser nodejs < script.mjs` 执行，依赖宿主全局 `taskSpace` / `p.evaluate` / `p.setInputFiles`。

## 1. SKU 虚拟表格

- 根 `.styles_customVirtualTable__nLhAS`；滚动容器 `.ecom-g-table-tbody-virtual-holder`；内层 `.ecom-g-table-tbody-virtual-holder-inner`；行是 `tr`。
- **列序有两代，先认清再写脚本**：
  - 旧版（v1/v2，11 列）：`颜色分类 | 尺码大小 | SKU图 | 价格 | 现货库存 | 可售库存 | 预留库存 | SKUID | 商家编码 | 条形码 | SKU状态`
  - 旧版改版（v3，8 列，2026-11-13 起）：`颜色分类(0) | 尺码大小(1) | 价格(2) | 现货库存(3) | SKUID(4) | 商家编码(5) | 预览图(6) | SKU状态(7)`；`td.attr-column-field_sku_pic` 已不存在，SKUID 用 `td.attr-column-field_sku_id`（草稿态值为 `-`）
  - 所以**去重键不要用 SKUID**（草稿态全是 `-`），改用商家编码或「颜色+尺码」
- 常用选择器：`td.attr-column-field_price input` / `td.attr-column-field_stock_info input` / `td.attr-column-field_code input`。
- **颜色/尺码合并行是独立绝对定位 `tr`**（`style="top:Npx;position:absolute;pointer-events:none"`，只有第 1 个 td 有文字）。数据行每次滚动都重新布局、`top` 全变 0，**DOM 顺序才是真实顺序**，禁止按 offsetTop 排序。
- 基准行 `base = floor(scrollTop / rowH)`，行高约 61~73px，按实际 `getBoundingClientRect().height` 取。
- `scrollHeight` 刚加载时是估值（2481 vs 真实 2628 = 36×73）。**先滚到底一次**让全表布局完，否则误判「少了一个 SKU」。
- 颜色在 marks 行里，数据行文本读不到颜色 → 用 `marks.top <= k*rowH + rowH/2` 反推第 k 行所属组。
- **滚动步长 ≤ clientH×0.3**（0.55 会漏末尾 2 行），并显式补一个 `max = scrollHeight - clientHeight` 终点，末尾用 `scrollTop = 999999`。
- 所有写值/读值都按 **SKUID 去重收集**再判定，禁止只看当前窗口。

```js
// 滚动窗口读全表（Node 侧循环调用，单轮 evaluate 必须 <15s）
const r = await p.evaluate(async (stop) => {
  const nap = (ms) => new Promise((r) => setTimeout(r, ms));
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
  const h = document.querySelector(".ecom-g-table-tbody-virtual-holder");
  h.scrollTop = stop;
  if (stop >= h.scrollHeight - h.clientHeight - 2) h.scrollTop = 999999;
  await nap(600);
  const inner = h.querySelector(".ecom-g-table-tbody-virtual-holder-inner");
  const trs = [...inner.querySelectorAll(":scope > tr")];
  const data = trs.filter((x) => !/position:\s*absolute/.test(x.getAttribute("style") || ""));
  const marks = trs.filter((x) => /position:\s*absolute/.test(x.getAttribute("style") || ""))
    .map((x) => ({
      top: Number(((x.getAttribute("style") || "").match(/top:\s*(-?[\d.]+)px/) || [])[1]),
      text: norm(x.children[0] ? x.children[0].innerText : ""),
    })).filter((m) => m.text && !Number.isNaN(m.top)).sort((a, b) => a.top - b.top);
  const rows = data.map((tr) => ({
    sid: norm(tr.children[7] ? tr.children[7].innerText : ""),
    price: tr.querySelector("td.attr-column-field_price input")?.value ?? null,
    stock: tr.querySelector("td.attr-column-field_stock_info input")?.value ?? null,
    code: tr.querySelector("td.attr-column-field_code input")?.value ?? null,
    pic: tr.querySelectorAll("td.attr-column-field_sku_pic img").length,
  }));
  return { marks, rows };
}, stop);
```

## 2. React 输入必须用原生 setter

`el.value = x` 不触发 React 状态更新。写空再写新值，并派发 input/change/blur。

```js
const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
const set = async (el, v) => {
  if (!el) return;
  el.focus();
  setter.call(el, ""); el.dispatchEvent(new Event("input", { bubbles: true }));
  await new Promise((r) => setTimeout(r, 40));
  setter.call(el, String(v)); el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
  el.dispatchEvent(new FocusEvent("blur", { bubbles: true }));
  el.blur();
  await new Promise((r) => setTimeout(r, 130));
};
```

- 尺码表 min 值会被重渲染吞掉 → 每格间隔 ≥130ms，写完复读。
- 尺码列带备注时显示 `M（160-168cm/90-120斤）`，用 `t.match(/^(2XL|3XL|4XL|5XL|XL|M|L)/)` 提取尺码，别用全等正则。

## 3. 颜色规格重建（加绒色被吞的唯一修法）

### 3.1 先判断：哪些颜色需要手动创建（2026-12-14 厅长口径）

抖店 AI 会自动识别一部分颜色分类（如「黑色/白色/杏色」这类标准色），**识别出来的不用动**；识别不出来的（如「黑色加绒」「深麻灰色加绒」这类带后缀的自定义色）必须手动创建。

判据：打开「价格库存 → 商品规格 → 颜色分类」，看已存在的 chip 列表 —— 与 manifest 的颜色值逐个比对，**缺哪个建哪个**，一个不落。

**顺序要求：所有颜色全部创建完，再传 SKU 规格图**（否则 `#skuValue-颜色分类` 行数不足，规格图会传错行）。

### 3.2 手动创建 6 步（厅长 2026-12-14 钦定，按此顺序，一步不能少）

| 步 | 动作 | 定位/判据 |
|---|---|---|
| 1 | 点「请选择/输入颜色分类」输入框 | `#skuValue-颜色分类` 里 forCreate 行的 `input.ecom-g-cascader-input`，选**空的那个**（新建行），不要点到已有 chip 上 |
| 2 | 点弹层左下「**无合适选项？创建类型**」 | 面板底部左侧文字链接（不是右侧选项区） |
| 3 | 在出现的输入框里填色名 | `input[placeholder="请输入规格值"]`（只可见一个），填完回读 `value` 必须是全名 |
| 4 | 点输入框右侧**绿色对号** | 绿勾是左数第一个图标，右边是红叉；点绿勾后色名变成候选 chip |
| 5 | 点底部蓝色「**确定 (N)**」 | N = 待创建数量，通常 1；文本匹配 `确定 (\d+)` |
| 6 | 回读验证 | `#skuValue-颜色分类` 的 chip 数 +1，且文本与目标色**逐字一致** |

**定位方式：全 DOM，不点坐标**（2026-12-14 厅长要求）。浮层随滚动/视口漂移，坐标点击会点空；DOM 事件在节点上直接触发，不受视口限制。

| 目标 | DOM 选择器 / 判据 |
|---|---|
| 空输入框 | `#skuValue-颜色分类` 的 forCreate 行 → `input.ecom-g-cascader-input` → `focus()` + `click()` |
| 创建类型 | 浮层内 `a,span,button,div` 文本匹配 `/无合适选项[？?]\s*创建类型/` |
| 规格值框 | `input[placeholder="请输入规格值"]`，取 `getClientRects().length` 的那个 |
| 绿勾 | `use[href="#icon-gouxuan"]` → 宿主 `span` → `mousedown`+`mouseup`+`click` |
| 确定 | `button` 文本 `/^确定\(\d+\)$/` 且 `!disabled`（点 BUTTON，不是外层 DIV/SPAN） |

注意：`#icon-shanchu` 才是删除图标（`sp-icon-parcel` 是图片图标，点了没反应）。

**2026-12-14 新版页面实测（照此写，缺一条就卡住）**：

| 步 | 关键点 | 错法后果 |
|---|---|---|
| 1 | `#skuValue-颜色分类` → forCreate 行 → `input.ecom-g-cascader-input`，`focus()`+`click()` | 点到已有 chip → 色名拼接 |
| 2 | 「创建类型」是 **`<A>` 标签**，必须 `cands.find(e=>e.tagName==="A").click()` | 取到嵌套 DIV/SPAN → 点了没反应（弹层不变） |
| 3 | 弹层底部出现 `input[placeholder="请输入规格值"]`（class `styles_skuNameInput`）→ **mouse.click 聚焦 + keyboard.type** | 用 setter 写值 → React 不认，点绿勾后无事发生 |
| 4 | 绿勾 = `use[href="#icon-gouxuan"]` 的宿主 span，**按 y 取最靠下那个**，mouse.click | 取错位置 → 点到别处 |
| 5 | 点「确定 (N)」按钮（填完值并点绿勾后 N=1 且 enabled） | 只点确定不点绿勾 → 不创建 |
| 6 | 回读 chip 列表 +1 且逐字一致 | — |

补充：弹层里「白色系/灰色系/黑色系…」是色系分组，点它们只会筛子色，**不会创建**；「创建类型」只在输入框为空、且弹层刚打开（或输入后提示「暂无相似选项」）时出现，一旦点过就消失，需要 Escape 重开弹层。

**旧踩坑（仍然有效）**：只按 Enter、或只点「确定」不点绿勾，弹层会关但颜色没建（2026-11-18 卡 3 小时）；面板一离开脚本就关闭，**开面板→创建→提交必须同一个脚本内跑完**。

**串值坑（2026-12-01 实测）**：若第 3 步的输入框里残留上一个颜色的文字，会把两个色名拼成一个（出现过「巴黎灰色黑色」）。修法：第 1 步必须点**空输入框**；第 3 步写完立刻回读，不一致就用 setter 覆盖后再继续。

```js
// 1. 展开 #skuValue-颜色分类 的级联 → 点「无合适选项？创建类型」
// 2. 出现 input[placeholder="请输入规格值"]（class styles_skuNameInput）
const el = [...document.querySelectorAll('input[placeholder="请输入规格值"]')]
  .find((i) => i.offsetParent !== null && i.getBoundingClientRect().width > 50);
// 用 §2 的 set() 写入色名（如 "黑色加绒"），回读 el.value 确认
// 3. 点输入框右侧的绿色对号（第一个 span[class*='sp-icon']，约 right+15px，第二个是红叉）
//    先把待创建项落成候选 chip
const box = el.getBoundingClientRect();
const icons = [...document.querySelectorAll("span[class*='sp-icon']")]
  .filter((s) => { const q = s.getBoundingClientRect(); const cy = q.y + q.height / 2; const cx = q.x + q.width / 2;
    return Math.abs(cy - (box.y + box.height / 2)) < 14 && cx > box.right - 6 && cx < box.right + 46; })
  .sort((a, b) => a.getBoundingClientRect().x - b.getBoundingClientRect().x);
icons[0] && icons[0].click();            // 绿勾＝从左数第一个
// 4. 再点底部「确定 (N)」提交；不点这步规格不会变、SKU 表不重建
const b = [...document.querySelectorAll("button")]
  .find((x) => /^确定\s*\(\s*\d+\s*\)$/.test((x.innerText || "").trim()) || (/确定|确认/.test((x.innerText || "").trim()) && (x.innerText || "").trim().length < 8));
if (b) b.click();
```

- 面板元素**坐标会漂**，不要硬编码；每次用文本/相对位置现取，且**开面板→创建类型→输入→绿勾→确定必须同一个脚本内跑完**（面板一离开脚本就关）。
- 仅**编辑页**改已有规格值时例外：那里点绿勾即自动提交，**没有「确定」按钮**。
- 提交后读 `#skuValue-颜色分类` 文本与 SKU 表行数确认：颜色数增加、行数 = 色数 × 码数。

## 4. 图片上传

- **一次全传**：`p.setInputFiles("loc=css:input[type=file] >> nth=N", files.map(f => f.replace(/\\/g, "/")))`。主图 5 张、详情 20+ 张均可一次传，顺序 = 传入数组顺序。
- **动态定位 file input**（索引每套不同）：向上遍历 8 层父节点，取第一个长度 <100 的 innerText 作上下文，按 `商品正面图` / `上传白底图` / `.mp4` / `吊牌` 匹配。
- **颜色规格图（v3 最省事法，2026-11-18 H820 实测）**：`#skuValue-颜色分类` 容器内每个颜色值后面各有一个隐藏 `input[type=file]`，按颜色值顺序逐个 `setInputFiles` 即可，**不必走「批量上传规格图」抽屉**（那个抽屉不会自动匹配规格，仍报「请上传规格图」）。旧版还可以先开「添加规格图」开关，再给 `div[class*='imgUpload']`（如 `div.style_imgUpload__XG5rw`）内的 input 赋临时 id 逐个传。
- 旧版 v1/v2 的 `td.attr-column-field_sku_pic`（每 SKU 一张）在 v3 版式**已不存在**，按它去传会 0 命中；v3 的预览图列 class 为 `styles_previewColumn__B5E0`，且不必填。
- 批量上传规格图不会自动匹配规格，仍报「请上传规格图」；平台另有可能报「不支持部分上传」→ 说明有行没传，补齐即可。
- **`setInputFiles` 之后 input 会被 React 重建**：临时 id / 自定义属性全部失效，每轮都要重新定位重新赋 id，不能复用上一轮的 `#id`。
- 连续多套后可能出现 `CDP request timed out: Page.setInterceptFileChoose` → 页面状态退化，先「保存草稿」再 reload。

## 5. 弹窗会拦截整页点击

- 「保存成功」确认弹窗（`ecom-g-modal-wrap` / `ecom-g-modal-root`，按钮「我知道了」）**盖住整页**，未关闭时所有点击静默失效。这是历史上「点了没反应」「填错组」的根因之一。每次保存后先关弹窗。
- 类目选择弹窗 `.ecom-g-modal-root` 必须点「确认」才关闭，否则拦截「确认信息，继续生成」。
- 抽屉/弹层关不掉时（`text="取消"` 常匹配不到），**直接 `p.reload()`** 最干净：弹层消失、勾选清空、零提交。
- 颜色筛选下拉 `.sp-select-all-tag` 用 `mousedown` 可展开，但弹出层被定位到视口外（x≈-9566）；`el.click()` 点选项不生效，筛选从未真正应用（scrollH 不变）。**这条路不可用，不要反复试**。

## 6. evaluate 超时与 late side effects

- **`page.evaluate(fn, ...args)` 只接受一个 arg**（2026-11-18 实测）：写成 `p.evaluate(fn, a1, a2, a3)` 时只有第一个生效，后几个在页面里是 `undefined`，直接写进输入框就会把字段刷成空 —— 属于最难发现的一类错误。多值一律打包成对象：`p.evaluate(fn, { rows, notes, idx })`。
- `page.evaluate` 有 **15 秒硬上限**。上传 20+ 张详情图后主线程忙，紧接的 evaluate 会超时，但**操作其实已经执行**；超时后若按失败重试，会造成重复写入。
- 修法：① 把标题等文本填写挪到上传之前；② 上传后等 8~20 秒；③ 给 evaluate 包一层「超时 → 等 5 秒 → 单次重试」，重试前先读页面状态而不是盲目重跑；④ 长扫描拆成 Node 侧多轮小 evaluate，每轮一个滚动窗口。
- 长循环放进单个 evaluate 必然 `PageEvaluationTimeoutError`，且会 late side effects 继续改页面 → 之后必须重新全量核对。

```js
const ev = async (fn, arg) => {
  const call = () => (arg === undefined ? p.evaluate(fn) : p.evaluate(fn, arg));
  try { return await call(); }
  catch (e) {
    await p.waitForTimeout(5000);
    try { return await call(); } catch (e2) { console.log("EV_FAIL", String(e2.message || e2).slice(0, 80)); return undefined; }
  }
};
```

## 7. 发布判定与列表复核

- 点 `发布商品` 后用 **最多 7 次 × 3 秒轮询**读页面，匹配 `商品提交成功|发布成功|线上商品数据已更新`。固定等 6.5 秒会误判失败（实测第 3 套其实已成功）。
- 发布成功页读质量分：`/质量分\s*(\d+)\s*分/`；同时检查 `商品缺少规格图`、`部分SKU售罄`、红色 `.ecom-g-form-item-explain-error`。
- 编辑已上架商品后列表可能仍显示**旧版本**并带「新版本状态」标签，变更需审核 1-2 工作日生效；如实说明，不要当成没改成功。
- 商品列表 `/ffa/g/list` 行文本含 `货号：xxx`、价格区间、总库存、质量分、状态和 ID，用于发布后核对。
- 下架：列表行「下架」→ 弹窗「确认下架商品？」→「仍要下架」→ toast「下架成功」。

## 8. 已排除的绕路（别再试）

| 想法 | 结论 |
|---|---|
| 商品列表勾选 →「批量修改」改 SKU 价/库存 | 抽屉「选择设置项」是单选，只有 6 项：商品限购 / 运费模板 / 订单库存计数 / 发货模式 / 退货策略 / 尺码信息，**无价格无库存** |
| 行内「更多」改价 | 只有 切组合商品 / 删除 / 限购查询 / 编辑记录 |
| 官方 Excel/CSV 上传填 SKU 价 | 入口存在但自造 CSV 未被 AI 识别，页面无模板下载 |
| SKU 表格多行粘贴 / 表头批量设置 | 表头只有「批量传图」，价格列无批量设置，虚拟表不支持粘贴 |
| 颜色筛选把表压成 6 行再填 | 筛选不生效（弹出层在视口外，选项点不中） |
| 靠「发布相似品」跳过填写 | 同系列可继承价格/库存结构，是省时的正确方向；但**仍需按本 skill 逐字段核对**，不能直接发布 |

## 9. 其它环境限制

- 窗口最小化时 `page.screenshot` 报 `Cannot capture a screenshot while the window is minimized`；只能靠 evaluate 读 DOM。
- `goto` 之后 ref 会 stale，当轮重新取 snapshot 或改用 `loc=css:` / `text=` 定位。
- 同一 TaskSpace 一次只允许一方控制；硬停止时立即停手、不自行 `takeOverTaskSpace`。
- 新建独立空间：`taskSpace("name-YYYYMMDD-HHMM", { profileId: "Profile 1" })`；Profile 1 = 雅派店，Profile 6 = 实利男装工厂店，勿混。
- **`process.env.X` 在 ego-browser 脚本里拿不到**，参数一律走同目录 json 文件（如 `only.json`）。
- **`console.log` 的输出走 stderr**，重定向必须 `> out.txt 2>&1`，只写 stdout 会得到空文件。
- 空间名重复会报 `A task space named "xxx" already exists and belongs ...`（不是 not found）；换名字或复用原空间。
- **`profileId` 只在新建空间时生效**：对已存在的空间名再传 profileId 会报 `taskSpace profileId only applies when creating a new task space; "xxx" already exists`。要换 Profile 必须换空间名。
- **隔离口径（用户 2026-11-18 明确）**：**不需要为并行而换 Profile**。同一 Profile 下开多个不同名 TaskSpace 即可真正并行、互不影响（实测串行 91.6s → 并行 48.0s，约 1.9 倍）。**TaskSpace 名是全局唯一键**，并行时必须取不同名字。
- **多空间并行已验证可行**：3 个独立 TaskSpace + 3 个独立 node 进程同时操作同一店铺不同商品，互不踢出。但**同一商品绝不能两个进程同时编辑**（库存会累加翻倍）。

## 10. 新版发品页（AI 引导式）与旧版差异｜2026-11-16~17 实测

`/ffa/g/create` 现在默认进 **AI 引导页**，不是完整表单：

```
上传主图 → 「下一步」→ 自动识别类目（**直接用系统分配的，不点「手动选择类目」**）
→ 「确认信息，继续生成」→ 等约 15s → 进入完整编辑页
```

- 刚进入时 `body.innerText` 可能只有 200~300 字符，说明还没渲染完，**不要据此判断页面异常**，等 12~15s 再读。
- 类目弹窗必须点「确认」关闭，否则拦截后续所有点击。
- **AI 生成的颜色不可信**：实测 6 色素材只识别出 2 色，加绒色一律被合并吞掉 → 必须按 manifest 逐色重建。
- 颜色重建的「无合适选项？创建类型」链接**可能渲染在视口外**（实测 `y = -2289`）：`mouse.click` 落空、`el.click()` 也不弹输入框。此时先 `scrollIntoView({block:"center"})` 再重新取坐标；仍失败则改用**旧版页面**（编辑页底部/右上「返回旧版」），旧版控件行为与 §3 一致。
- 生成后的表单结构、SKU 表、规格区与旧版一致，本文 §1~§8 全部适用。

## 11. 类目属性区实测清单（男装 > 休闲裤，2026-11-17）

按 label 顺序实际存在：

```
品牌 / 货号 / 裤长 / 腰型 / 适用季节 / 裤型 / 流行元素 / 裤门襟 / 弹力
/ 上市时间 / 服饰工艺 / 厚度 / 组合件数 / 里料材质 / 里料材质成分含量
/ 内里材质 / 辅料材质 / 风格
材质成分（进度 2/2）
  * 水洗标/吊牌图   ← 必填，文案「上传图片可智能识别并预填材质信息」
  * 面料材质        ← 必填，形如「棉 85% 聚酯纤维 15%」
款式外观（1/1）风格
```

页面最底部「其他信息」折叠区：`赠品资质 0/20`、`报关单 0/20`、`质检报告 0/20`、`老字号认证证书 0/20`。

**该页不存在以下字段**（全页文本 0 命中，不要去找）：`执行标准`、`安全技术类别`、`安全等级`、`GB/T`、`GB 18401`、`产地`、`克重`。
执行标准与安全类别是印在**吊牌/水洗标**上的，靠 `*水洗标/吊牌图` 上传让平台 OCR，不单独成字段。

## 12. 库存与价格控件的正确选择器｜2026-11-14 事故

- `td.attr-column-field_stock_info` 内有 **3 个 input**：`+1` 步长、`-1` 步长、真正的库存框。
  正确选择器：`td.attr-column-field_stock_info input[placeholder='请输入库存']`（兜底 `[...td.querySelectorAll('input')].pop()`）。
  取第一个会把「步长」写成 10000，库存框留空 → 全店库存 0、列表显示「已售罄」。
- **平台库存是累加不是覆盖**：同一商品写两次会翻倍（实测 350000 → 710000）。改量必须先「可售库存清零」。
- 价格框同样有多个 input，用 `td.attr-column-field_price input` 时先确认不是步长框；发布报「价格最小应为 0.01」说明某行价格为空。

## 13. 新版发品页（2026-11-18 实测，0578 雅派店全流程）｜高优先级

### 13.1 主图视频：`setInputFiles` 直传**无效**

- 现象：`p.setInputFiles('input[accept=".mp4"]', [mp4])` 返回成功、日志 `UP mp4 OK`，但页面 `<video>` 数为 0，待完善仍报「商品缺少主图视频或主图视频质量不合格」，质量分卡 87。
- 正解（唯一可靠路径）：

```js
const pos = await p.evaluate(() => {
  const c = document.querySelector(".styles_container__ZjYiw");   // 「视频上传按钮（新）」容器
  const l = c && c.querySelector("label");
  l.scrollIntoView({ block: "center" });
  const q = l.getBoundingClientRect();
  return { x: Math.round(q.x + q.width / 2), y: Math.round(q.y + q.height / 2) };
});
const chP = p.waitForFileChooser();
await p.mouse.click(pos.x, pos.y);
const ch = await chP;
await ch.setFiles([mp4]);
```

- 成功判据（三条同时成立）：① 待完善项 `共 N 项待完善` 归零；② 质量分 87 → **91**；③ 槽位变成 `.styles_upload-item___jqdz` 内含 `[class*='item-success']`，封面 URL 落在 `p3-tt-video-play-sign.byteimg.com`。
- 视频规格实测合规值：mp4 / H.264 High 3.1 / 750×1000（3:4）/ **13s** / 2.9MB / 含音轨。平台要求：mp4、≤100MB、1:1 或 3:4 或 9:16、≥720P。

### 13.2 「发布商品」「填写检查」点了没反应 = 表单校验被拦，提示不在可视区

- 现象：`btn.click()` 与 `mouse.click` 均无反应，URL 不跳、无 toast、无 modal，但同栏「保存草稿」正常。
- 根因：前端校验失败时**静默 return**，错误文案渲染在别的页签（本次在「尺码表」）。
- 诊断顺序：
  1. `document.querySelectorAll("[class*='explain-error']")` 取文本；
  2. body 全文匹配 `/错误|填写有误|需要大于|必填/`；
  3. 逐个页签切过去，找红色文字（`color` 的 r>190,g<110,b<110）。
- 本次抓到的两条：`- 尺码信息区间值中最大值需要大于最小值`、`尺码表填写有误，请调整后再发布`。

### 13.3 尺码表三条硬规则

1. **区间值 max 必须 > min**。`68/68`、`102/102` 这种相等值会被判错 → 发布静默失败。只把 max 扩一点（`68/70`）即可；min 会被平台 clamp 回原值，不用纠结。
2. **禁止单值/区间混用**（须知第 2 条原话「统一填写单值或区间值」）。5 个部位里只要有 1 个还是单值就报「尺码表填写有误」。
3. **给某列开区间值只能点 `input[type=checkbox]`**，点 `label` 坐标无效：

```js
const th = Array.from(document.querySelectorAll("th"))[5];  // 裤长列
th.querySelector("input[type=checkbox]").click();             // 勾上后每行该列变 2 个 input
```

- 列序：`0 尺码名 | 1 身高 | 2 体重 | 3 腰围 | 4 臀围 | 5 裤长 | 6 操作`；区间列每格 2 个 input，单值列 1 个。
- **尺码名的值在 `input.value` 里，`innerText` 为空** —— 用 innerText 判断尺码行会一直 0 行。

### 13.4 preflight.mjs 旧选择器在本页全部失效（须用工作区 `pf2_*.mjs`）

| 旧写法 | 实际 | 后果 |
|---|---|---|
| `tr.children[7]` 当 SKUID | 第 8 列是「SKU状态」（文案恒为`已上架`） | 48 行去重成 1 行 |
| `td.attr-column-field_sku_pic img` | 该列已不存在（预览图 class `styles_previewColumn__B5E0`） | 恒判「每行缺 SKU 图」 |
| `tr.children[0].innerText` 判尺码 | 尺码名是 input，innerText 空 | 尺码表恒 0 行 |
| 单向滚动 stops | 首帧未重排 + 回扫缺失 | 漏读首屏 3 行（45/48 假阴性） |

- 正确：SKUID 用 `td.attr-column-field_sku_id`；尺码表读前先点「尺码表」页签；虚拟表滚动要**双向扫描**（正向 stops + 反向 stops）且每档等 900ms。
- 参考实现：`C:/Users/Administrator/WorkBuddy/抖店后台/.workbuddy/pf2_0578.mjs`（16 项判据）。

### 13.5 3:4 主图只能自动裁剪，手动补图会被静默拒绝

- 平台把 1:1 主图自动裁出 3 张填进 3:4 区（共 5 槽），剩 2 个「+ 上传辅助图」空槽。
- 对这 2 个空槽 `setInputFiles`（`input[accept="image/*"]`，祖先文本=`上传辅助图`）与 `waitForFileChooser` + `mouse.click` **都不生效**：无报错、无变化、空槽数不减。
- 左侧助手文案已写明：「点击『从1:1主图智能裁剪』，无需手动上传图片」。
- 平台不阻断（91 分/0 待完善仍可发布）。要补满 5 张只能在发布后进编辑页用「从1:1主图智能裁剪」。

### 13.6 其它

- **保存草稿后 URL 变成 `/ffa/g/create?`，product_id 丢失**，刷新即失联。后续编辑一律走「商品管理 → 编辑」并记录商品 ID。
- 「保存成功，请前往商品管理-右侧"草稿箱"中查看编辑」提示条会**常驻 DOM**（不可见但占位），在它存在时点底部按钮可能落空，先确保它消失。
- 提交成功页文案：「商品提交成功，需审核通过后生效，审核周期为 1-2 个工作日」。列表里主图视频状态会单独显示「主图视频审核中」，可售状态仍是「售卖中」。

## 14. 旧版发品页（「返回旧版」后）｜2026-11-18 用户口径 + 实测

用户钦定：**每次打开发品页都要点右上角「返回旧版」**，全流程在旧版完成。旧版是单页全渲染，左侧锚点导航，类目/材质/安全等级/尺码表大量 AI 预填。

> 完整的 15 步流程与逐阶段判据见 `SKILL.md §2`；本节只记控件与雷区。

### 14.1 入口

- 按钮：`div.styles-module_lightButton__vvQte`，位置约 (1120, 92)，文案「返回旧版」。
- 点了之后 URL 仍为 `/ffa/g/create`，但 DOM 完全换一套：材料 → 类目 → 图文 → 价格库存，四段锚点纵向排列。
- 旧版 file input 编号固定：`i0~i4` 主图（5 张）、`i5` 商品详情（multiple，上限 50）、`i6` 建议补充「图片/表格」。`i6` 就是吊牌图、尺码图、面料成分图的入口。

### 14.2 加绒色创建：**必须点绿色对号，再点「确定」**（用户 2026-11-18 明确纠正）

旧版「无合适选项？创建类型」的行内输入框，**只填字按 Enter 不会生效**，弹层也不会自己提交。正确顺序：

1. 颜色系里点「无合适选项？创建类型」→ 出现行内 `input`（placeholder 类 `请输入规格值`）。
2. 原生 setter 写入色名（如 `黑色加绒`），`input.value` 回读确认。
3. **点输入框右侧的绿色对号（确认 / ✓）**，把待创建项落到候选 chip 区。
4. **再点底部「确定 (N)」** 提交。
5. 回读 `#skuValue-颜色分类` 文本 + SKU 表行数，确认颜色数与行数都涨了。

> 红叉是取消。只点「确定」不点绿勾 = 弹层关掉但颜色没建，是 11/18 卡住 3 小时的根因。
> 每个「颜色加绒」都要单独走一遍这四步；常规色用预设勾选后点「确定」即可。

### 14.3 旧版其它已知差异

- 尺码 AI 会自动识别出 6 个（含 XS）。若 SKU 只要 M–4XL，须先删 XS。尺码表操作列只有上移/下移/删除，**「添加行」入口没找到**。
- 商详图会从上次记录自动继承（0578 实测继承 28/50），**先看清已继承几张再补传**，否则重复。
- 材质从吊牌自动识别；安全等级自动落 B 类，但要人工复核。
- 标题框有「AI 推荐」与热搜词可借鉴；`input[placeholder="请输入2-60个字符（1-30个汉字）"]`。
- SKU 列序：`颜色|尺码|价格￥|现货库存|SKUID|商家编码|预览图|状态`。
- 商品详情一次传 28 张会卡死：分批 7 张、批间隔 ≥3.5s；累计超 21 张后 `setInputFiles` 超时，需等页面空闲 15s 再补。**卡死/evaluate 超时后图片其实已全部落地，等 30s 页面自恢复即可，不要重传**，重传会造成重复。24 张一次传必卡，属已知现象。
- 主图 3:4 区五槽 = `视频图1..5`，**传完立刻数槽内图数=5**；8690 只传 4 张（漏**视频图2**，不是视频图5），当时没数就发布了。判缺哪张用 CDN `sx_<bytes>` 对本地文件字节数，别靠肉眼比缩略图。
- 尺码备注 `input[placeholder="备注"]` 平台不标必填、留空能发布，但**必须逐码填**（`建议100-115斤`）；8690 12 行全空。

### 14.4 素材归属（2026-11-18 用户纠正）

- `0面料成分.jpg` **属于商品详情页素材，必须放进 `790/` 目录一起上传**，不是「建议补充」里的独立图。
- `790/` 内按 `款号_NN.jpg` 顺序排；补进来的成分图排到最后（`0578_29.jpg`）。
- 「建议补充」位只放：`0吊牌.jpg`（吊牌）+ 从 `790/` 里检索出的尺码图。

### 14.5 已发布商品的补漏编辑（2026-11-18 8690 三处漏项，全程 14 分钟）

发布后发现问题走**编辑页**改，不要重新发品（会生成新商品 ID、把原链接销量评价断掉）。

- 入口：列表行「编辑」是 `span`，`mouse.click` 与 `el.click()` 都不跳转（点完 URL 仍是 `/ffa/g/list`）。**直接 `goto('https://fxg.jinritemai.com/ffa/g/create?product_id=<ID>')`** 最省事；进页先确认 URL 带 `product_id`。
- 编辑页是**新版**布局：顶部页签 `基础信息|图文信息|价格库存|尺码表|服务与履约|其他信息`，按钮在底部 `发布商品|保存草稿|填写检查`。
- **改规格值**（少「色」字）：点 `#skuValue-颜色分类` 里的 cascader chip → 面板底部「无合适选项？创建类型」→ `input[placeholder="请输入规格值"]` → 输入全名 → 点右侧第一个 `sp-icon`（绿勾，第二个是红叉）→ 自动提交，无「确定」。实测 SKU 行/价格/库存/编码/规格图均不被清空。全程必须在一个脚本里（面板跨脚本会关）。
- **补 3:4 图**：图文信息区 → 取 `input[type=file]` 中「向上 4 层父节点 innerText === `上传辅助图`」的那个 → `setInputFiles`。**编辑页有效**（发品页无效，见 §4.2）。补完后该槽位文案消失，判据改为「区内 `img` 数 = 5」。
- **缺哪张怎么判**（省时关键）：CDN 地址里带原始字节数 `sx_<bytes>`，用 `fs.statSync(本地视频图N.jpg).size` 逐一比对即可。8690 实测在架上的是 `555616/408391/412458/643943` = 视频图1/3/4/5，缺的是 **视频图2（542474）**，靠肉眼比对缩略图会认错。
- **补尺码备注**：`input[placeholder="备注"]` 前 2 个是颜色规格备注，后 N 个对应尺码；写成 `建议{体重min}-{体重max}斤`，写完逐条回读 `value`，SKU 表里会显示成 `M（建议100-115斤）`。
- **提交**：先点「填写检查」，底部出现「必填项已完成，可提交发布商品」再点「发布商品」。提交后提示「变更商品信息需审核通过后生效，审核周期 1-2 个工作日」，列表状态仍为**售卖中**，质量分不变（8690 = 91）。
- 提交后必复核：列表价格区间/总库存/状态 + 重开编辑页看规格值文本、3:4 图数、备注值是否都还在。

## 15. v3 发品页新实证（2026-11-20，三先森 877 卫衣，雅派店）

### 15.1 「批量设置」工具栏 = 价格/库存最快路径（优先用）
「价格与库存」区顶部有一行工具栏：`全部颜色分类｜全部尺码大小｜价格｜现货库存｜商家编码｜批量设置｜可售库存清零`。
- 三个输入都是普通受控 input，原生 setter + input/change 事件即可写入（`input[placeholder="价格"]`、`input[placeholder="现货库存"]`）。
- 写入后「批量设置」按钮由 `disabled` 变可点，点一次把**当前筛选范围的全部行**刷成该值；实测 36 行 → 价格 100%、总库存 1296000 = 36×36000，**库存是覆盖不是累加**。
- 到货新商品建议先「可售库存清零」再批量写，避免历史值叠加。
- 颜色筛选下拉实测勾选后不生效（勾出来的是内部 ID，如 `101,102,103 黑色`），**分档价格只能逐行改**，别在筛选上耗时间。

### 15.2 逐行写 SKU 的唯一稳法：单行单 evaluate
- Node 侧循环 `(组, 码)`，每次一个 evaluate：`h.scrollTop = 该行 offsetTop - 220` → 等 750ms → 取 offsetTop 最近（±25px）的 tr → setter 写 price/code → 回读。36 行 0 失败。
- **禁止把整组/整表塞进一个 evaluate**：超过 15s 必超时，且 renderer 会卡死。

### 15.3 renderer 卡死的识别与处置（不可恢复，只能 reload）
信号：点页签 `aria-selected` 不变、input 写完回读为空、`page.fill` 报 `did not accept the text`、`keyboard.type` / `insertText` / `cdp Input.insertText` 全部无效、setter 写工具栏输入返回空。
→ 结论：**页面已死，所有输入通道静默失效**。只能 `page.reload()` 重来（React state 全丢，本次损失约 25 分钟）。预防：所有 evaluate 控制在 8s 内。

### 15.4 切页签不要先 scrollIntoView
`scrollIntoView` 后重新取 rect 会偏移一个 tab（点「价格库存」落到「尺码表」）。直接用当前 rect 的 `mouse.click(x, y)`；tab 栏 sticky，本来就在视口顶部。

### 15.5 加绒色新增后 SKU 表是渐进重建
新增规格值并点「确定」后，`scrollH` 会随滚动逐步增长（1530 → 1863 → 2196），`marks` 只渲染可视窗口内的组。**不要据 marks 只有 3 组就判「颜色没生成」**；最终 6 组 × 366 = 2196 才对。

### 15.6 卫衣类目尺码表列序与预填
`0 尺码 | 1 胸围 | 2 衣长 | 3 肩宽 | 4 袖长 | 5 身高 | 6 体重 | 7 腰围`。
平台按详情图自动预填，**胸围/腰围会自动 ×2 成整圈**（详情图写 52 → 页面 104），身高/体重直接用详情图原值；877 全表预填即正确，不需要手改。

### 15.7 尺码备注的 12 个「备注」框
`input[placeholder="备注"]` 共 12 个 = **前 6 个是颜色规格备注，后 6 个是尺码备注**（DOM 顺序即 M/L/XL/2XL/3XL/4XL）。
写入后 SKU 表尺码列显示 `M（建议100-120斤）`，行高由 61 变 **92**（滚动定位算法要按新行高调整）。

### 15.8 3:4 主图「发布后才满 5 张」
发品页 3:4 区可能只显示 1 张（智能裁剪中间态），**提交发布后进编辑页实测已是 5 张**。不要在发品页反复试手动补图，也不要据此判漏项；验收时以编辑页 `imgs34 === 5` 为准。

## 16. 规格顺序与规格图（2026-11-20，冰猿 7081 休闲裤实测）

### 16.1 「仅第一组规格支持添加规格图片」——开关会弹窗要求置顶
颜色不是第一组规格时（例如尺码排在颜色前），点「添加规格图」开关会弹确认框：
> 开启后该规格组顺序将置顶｜仅第一组规格支持添加规格图片。若确认开启，当前规格组将置顶展示

- 点「开启」后**颜色组置顶**，SKU 表列序随之改变（`spec_0`=颜色、`spec_1`=尺码）。
- **已填的价格/库存/商家编码不会丢**（实测价格进度仍 100%），但行顺序与组高会变，逐行脚本必须按新列序重算。
- 不点「开启」就没有规格图上传框（`#skuValue-颜色分类` 内 `input[type=file]` 恒为 0）→ 缺规格图质量分卡 89。

### 16.2 这个确认框会盖住整页，且没有任何视觉提示
`document.elementFromPoint()` 在页面任何位置都返回 `SPAN.ecom-g-modal-confirm-title`，此时**所有 mouse.click / 键盘输入全部静默失效**，但 evaluate 正常、页签不切换、input 写不进。
→ 这是「点击突然全失效」的第二大元凶（第一是 renderer 卡死）。**排查第一步永远是 dump 可见 modal**：`[class*='modal-wrap']` 里有内容就先处理掉。

### 16.3 加绒色绿勾用 use[href] 精确定位（比坐标搜索稳）
创建类型的候选区结构（实测坐标关系）：
```
[输入框 135x29]  ✓(#icon-gouxuan)  ✗(#icon-guanbi)  [确定 (N)]
```
```js
const use = [...document.querySelectorAll('use[href="#icon-gouxuan"]')]
  .filter(u => { const s = u.closest("span"); const q = s.getBoundingClientRect(); return q.width > 6; });
const s = use[use.length - 1].closest("span");
const q = s.getBoundingClientRect();
await page.mouse.click(q.x + q.width/2, q.y + q.height/2);
```
坐标法（right-6 ~ right+90 扫 6-34px 元素）在同页会命中 `ecom-g-select-arrow`，导致「输进去了但没勾上、确定(3) 不变」。

### 16.4 尺码备注框的归属随规格顺序变
`input[placeholder="备注"]` 永远 12 个，但**前 6 / 后 6 谁是尺码不固定**：
- 颜色排第一（877）：前 6 = 颜色，后 6 = 尺码。
- 尺码排第一（7081）：前 6 = 尺码，后 6 = 颜色。
判据：比较 `#skuValue-尺码大小` 与 `#skuValue-颜色分类` 的 `getBoundingClientRect().y`，y 小的那组就是前 6 个。

### 16.5 尺码表「单值 / 区间」可以混列，只要同列不混
7081 平台预填：腰围/臀围/裤长 = 单值，身高/体重 = 区间，**发布无报错**（质量分 91、必填通过）。
→ 修正 §13.3 第 2 条：报错条件是**同一列内**单值与区间混用，不同列各用各的模式是允许的。

### 16.6 发布按钮点了没反应 ≠ 失败
7081 第一次点「发布商品」后轮询 30 秒都读不到成功文案，但列表查询显示上架时间就是那一次点击的时刻（16:06:41）。
→ 发布后**先等 20–40 秒**，再以商品列表（货号/ID/上架时间）为准，不要仅凭页面文案判失败；重复点会生成重复商品，风险极高。

## 17. v3 页 0578 复刻实测（2026-11-21，48 SKU 八色）

### 17.1 「建议补充」与「商品详情」两个 file input 的 ctx 极易混淆
材料页（旧版皮肤）file input 的上下文文本：
- i5 → `图片`（**商品详情**，multiple）
- i6 → `图片/表格`（**建议补充**，吊牌+尺码图）

用 `/图片/` 匹配会命中 i5，把吊牌和尺码图塞进商详。判据：`ctx === "图片/表格"`。
误传后果：商详多出 1–2 张；清理办法——悬停商详缩略图，卡片右下角出现 `styles_controls` 工具条，**第三个图标 `[class*='iconDelete']` 是删除**（前两个为查看/截图），点它即删（无二次确认）。

### 17.2 v3 页没有 `.styles_container__ZjYiw`（6601 的定位器失效）
0578 页面上该类不存在，`document.querySelectorAll("input[accept*='mp4']")` 也是 0。
本页视频槽：直接对该槽 label `waitForFileChooser` + `mouse.click` 即可成功；**成功判据不是 `<video>` 节点数**（恒为 0），而是槽位出现封面且带时长角标（如 `00:15`）。

### 17.3 SKU 表颜色列 = rowspan=6 的独立绝对定位 `tr`，与数据行差 ~2px
- 颜色组行：`style="position:absolute; top:Npx"`，其 `td.attr-column-field_spec_0` 有 `rowspan="6"` 且**该行 DOM 位置在 6 个数据行之后**（不是之前）。
- 数据行 `tr.offsetTop` 与颜色组行的 `top` 同一基准，但组行 top 通常比其首行大 2px。
- 判色规则（已收敛验证）：`color = 满足 anchor.top <= row.top + 6 且 row.top + 6 - anchor.top <= 560 的最大 top 锚点`。容差放大到 310 或只按 DOM 顺序都会串组。
- 验证方式：连续两轮全表扫描，第二轮 `fixed = 0` 才算收敛；单轮「改完即信」会残留错行。

### 17.4 填完备注后尺码列文本被污染，写编码必须先正则提取码名
填了尺码备注后 `td.attr-column-field_spec_1` 的 innerText 变成 `M（建议90-110斤）`。
若直接把它拼进编码，会写出 `Q8-0578-厚-咖啡色-L（建议110-125斤）` 这种废编码（本次踩过）。
**必须** `sizeRaw.match(/^(4XL|3XL|2XL|XL|M|L)/)[1]` 后再拼。

### 17.5 尺码表默认只渲染 5 行（M–3XL）
0578 首次进入尺码表只有 M/L/XL/2XL/3XL，4XL 缺失（SKU 有 6 码）→ 必须点「添加行」补 1 行（追加在末尾，顺序天然正确）再填。
判据：`tbody tr` 数 = 码数；新增行尺码名要写 `input.value`。

## 18. v3 发品页 9288 实证（2026-11-22，卡斯牛 9288 休闲裤，36 SKU）

### 18.1 「现货库存」逐行 setter **不落库**，必须走「批量设置」
- 现象：对 `td.attr-column-field_stock_info input[placeholder='请输入库存']` 用原生 setter + input/change/blur 写入，页面回读有值、质量分正常，但**保存后重载编辑页，全部库存变空**（价格与商家编码则正常保存）。
- 正解：用「价格与库存」工具栏 `input[placeholder="现货库存"]`（真实点击 + `keyboard.type`）→「批量设置」按钮由 disabled 变可点 → 点它，一次刷全表。36 行 ×10000 = 360000 实测成功。
- 验收：必须 `goto ?product_id=<ID>` 或 reload 后**回读库存**，不能只看保存前的页面值。

### 18.2 颜色新增框：点箭头才展开，新增只能点最后一列空框
- 点 `.ecom-g-cascader-picker` 中心在部分状态下无响应；改点该列 `.ecom-g-cascader-picker-arrow` 才弹出面板。
- **点已有颜色的 chip 会替换该值**（实测「黑色」被「藏青色」顶掉，颜色数不增反换）；新增必须点最后一列 `style_forCreate__c19CW` 的空 cascader。
- 面板「确定 (N)」全页有多个同名按钮（含隐藏副本），必须取 `rect.y` 在视口内的那个，否则点了没反应。
- 加绒色完整顺序：打开面板 → `keyboard.type(色名)` → 点「无合适选项？创建类型」→ 点 `input[placeholder="请输入规格值"]` 用真实键盘输入 → 点 `use[href="#icon-gouxuan"]` 绿勾（此时 N 应 +1）→ 点可见的「确定 (N)」。

### 18.3 备注写入后行高变化，虚拟表定位公式
- 尺码备注写入后行高 61 → 92，`scrollHeight` 随之增长（36 行 ≈ 3348）。
- 数据行的 `offsetTop` 是**相对可视窗口**的值，绝对位置 = `scrollTop + offsetTop`；按 `行号 × 61` 推算目标位置在加绒组之后会漂 40–60px。
- 稳法：分档扫描（步长 320，含 0 与 `scrollHeight-clientHeight`），每档读 `scrollTop + offsetTop` 并用颜色锚点（同基准）反推所属组，按 `(颜色,尺码)` 去重写入。

### 18.4 保存成功弹窗常驻 DOM
- 「保存成功，请前往商品管理-右侧草稿箱中查看编辑」弹窗关闭后仍在 DOM 中留有多份副本，`body.innerText` 有时读不到。
- 判定保存成功：查 `[class*='modal']` 里 `rect.height>50 && rect.y>0 && rect.y<innerHeight` 的可见弹窗，或直接进 `/ffa/g/draft` 看列表（含 ID 与创建时间）。

## 20. 新版发品页全流程（2026-12-15 厅长口径，按此顺序，一步不跳）

### 20.1 材料页
| 步 | 内容 | 要点 |
|---|---|---|
| 1 | 商品主图 | 5 张（主图1-5） |
| 2 | 商品详情 | **全选上传**：`790/` 下全部（26611 = 26 张，790_01~790_26） |
| 3 | 更多资料 | **5 样、按序逐个上传**：`0吊牌.jpg` → `商品规格表.xlsx` → `尺码表.xlsx` → `价格表.xlsx` → `基础信息表.xlsx`（每个单独 setInputFiles，间隔 ~9s；**批量塞 5 个只认吊牌 → 不出「规格」类型**，见 §20.6） |
| 4 | 商品标题 | ≤30 汉字 |
| 5 | 商品类目 | 系统无推荐时点「手动选择类目」→ 弹窗点「服装 > ... > 休闲裤」→ 点 **「确认」按钮**（BUTTON）→ 再点「确认信息，继续生成」 |
| 6 | 生成 | 等进入编辑页（8 页签） |

> 尺码图张数要按详情页实际张数，**不能只传 790_12 一张**（26611 少传 790_13 被厅长指出）。

### 20.2 编辑页（进入后按此顺序）
1. **导购短标题**（基础信息页，placeholder「建议填写简明准确的标题内容」）
2. **主图 3:4 五张 + 主图视频 + 白底图**（图文信息页：3:4 在「上传辅助图」槽、视频 `accept=".mp4"`、白底 label 含「白底」）
3. **对照基础属性**：空着的按《基础信息表》值填入
4. **颜色分类**：AI 没识别出的按 6 步手动创建（见 §3），然后**逐色上传 SKU 规格图**
5. **尺码大小**：填每个尺码的备注（建议体重）
6. **对照尺码表**：错的改、空的填 —— **直接在格子里填**（单元格本身就是 `input`，腰围/臀围/裤长已预填；身高/体重列是「推荐填写」占位；列多时用底部 **◀ ▶ 按钮**横向移动，或对滚动容器设 scrollLeft）。**尺码表没有「高级编辑」按钮**，那个按钮属详情装修页，不要点。
7. **价格库存商品编码对照**：空的填、错的改 —— 按行首「颜色分类」判断价格（绒=179 / 厚=159），按「颜色+尺码」判断编码；按颜色组（6 行一组）逐组填 + **逐行真实回读**核对，禁止只读最后一屏。

### 20.3 验收口径（防假阳性）
- 校验必须**读页面真实值逐行比对**，不能「填完读自己刚填的同一格」当通过（行序错位时同样报「全对」→ 假报告）。
- 每完成一大步就**保存草稿**（点错按钮跳走会丢未保存内容）。

### 20.4 全屏价格库存表的正确读法（2026-12-15 厅长口径，硬规则）
- **必须读「每行的颜色 + 尺码」**（两列文本），用 `颜色-尺码` 去查《尺码表.xlsx》/价格表得到该行的**价格与商家编码**再填。
- **只读尺码**（M/L/XL… 每 6 行重复一轮）会把其它颜色的行填错 —— 26611/413 都踩过。
- 全屏虚拟列表滚动：真正吃 `scrollTop` 的是 `ecom-g-table-tbody-virtual-holder`（`styles_scrollBody`/`styles_form` 改了不起作用），每次只渲染约 13 行；滚动后窗口可能偏移若干行，**切窗口后必须重新读颜色+尺码**再填。
- 颜色分类是合并单元格（每 6 行一组，组首行才有色名）；拿不到行内色名时，用「组首行色名 + 行内尺码」推算，禁止按序号硬对。

### 20.5 尺码图判定必须复核（2026-12-15 教训）
- AI 识图会把非尺码图误判成尺码图（413 的 `413 (27)`=碳灰色正背面、`413 (28)`=细节展示，被 llm.json `size_chart.source_indices=[27,28]` 误标），后续 manifest `size_imgs_abs` 直接采信 → 上传「更多资料」时把两张非尺码图当成尺码图。
- **规则**：AI 识图给出尺码图索引后，必须**打开原图肉眼确认**（是尺码表/尺码推荐图才用）；详情页确实没有尺码表 → 更多资料不塞假尺码图，尺码表数值按 `尺码兜底表.md` 处理，并在交付说明注明。
- 同理：AI 读出的尺码数值要能对回原图；原图不是尺码表 → 该数值视为不可信（不许直接填）。

### 20.6 更多资料上传顺序 + 逐个上传 → 「规格」类型四步改颜色分类（2026-12-15 实测通过）
- **上传顺序（厅长口径）**：`0吊牌.jpg` → `商品规格表.xlsx` → `尺码表.xlsx` → `价格表.xlsx` → `基础信息表.xlsx`（5 个文件，更多资料槽 `input[accept 含 csv|xls]`）。
- **必须一个一个传**：每次 `setInputFiles([单个文件])`，间隔约 9 秒。
  一次 `setInputFiles([5个])` 批量塞 → 平台只吃第一个（吊牌），生成后「商品规格」区只有 `颜色分类(空)` + `尺码大小`，**不会出现「规格」类型**（2026-12-15 实测踩坑：批量传 2 次都没规格，逐个传立刻有）。
- 逐个传 + 生成后，「商品规格」区结构 = `颜色分类(空)`、`尺码大小(M~4XL)`、`规格(8 个颜色值，input[placeholder="请输入规格"])`、「添加规格类型（3/3）」。
- **四步改颜色分类（按厅长流程，实测 OK）**：
  1. 点「规格」区块的「上移」（文末找文本=上移 且 向上 8 层容器 innerText 以 `规格 ` 开头）；上移一次换一位（第 3 位→第 2 位，**要点两次才到最上**）。
  2. 点「颜色分类」区块的删除图标：`use[href="#icon-shanchu"]` 且 **不带 `data-kora="删除规格值"`**（值级删除带 data-kora）；用最近容器的 innerText 含「颜色分类 添加规格图」定位；点后无弹窗直接删掉空的颜色分类（顺序变 `规格 > 尺码大小`）。
  3. 点「规格」类型名：`span.ecom-g-select-selection-item` 文本=规格（在 `#skuValue-规格` 之上那一行）；弹出下拉：`颜色分类 / 规格 / 无合适选项？创建类型`。
  4. 点下拉选项「颜色分类」→ 类型改名颜色分类，8 个颜色值保留，`#skuValue-颜色分类` 下 8 个值 + `#skuValue-尺码大小` 6 个码。之后可继续传 SKU 规格图 + 填尺码备注。
- **2026-12-16 教训（9860 串色）**：全屏 SKU 填必须**按 (颜色分类 + 尺码大小) 双键定位行/聚焦输入框**，禁止用 `rows[i]` 行索引 —— 聚焦会把虚拟表滚动，索引与视口错位 → 整组色串到下一组（军绿色行被写成安哥拉红色编码）。
  颜色取左侧固定列 `.styles_specName__NrgWt`（x<700）色块 rect 对行中心（rowspan=6）；尺码取 `td[1]` 前缀；任一读不到 → 跳过不写。
  写后必须**全表从头滚一遍回读校验**（覆盖 N/N、不符 0、漏 0 才 ALL_PASS），FAIL 不许退出全屏/保存。脚本：`scripts/sku_fill_fullscreen.mjs`（v2）。

### 20.7 「规格」类型有没有出来：判定 + fallback（2026-12-16 厅长口径/实测）
**判定（生成进编辑页后，切「价格库存」等 5s）**：
```js
const hasSpec = await page.evaluate(() => !!document.querySelector("#skuValue-规格"));
```
- `true`（有「规格」类型：8 个 `input[placeholder="请输入规格"]`）→ 走 §20.6 四步改名：上移到最上 → 删空「颜色分类」→ 点「规格」名字下拉选「颜色分类」
- `false`（只有 `颜色分类(空)` + `尺码大小`）→ 走 fallback（**厅长口径：没有规格就先填颜色分类，然后上传 SKU 图，然后填价格库存编码**）
  > 实测 9860：同顺序逐个上传，前一天手测出「规格」、网页端自动跑没出 → 疑似平台识别「商品规格表」是异步/有时序，未定论；所以脚本必须能判 + 兜底。

**fallback 流程（newflow.mjs `if (!hasSpec)`，实测 9860-0920 通过）**：
1. **手动创建颜色分类值**（`add_color_manual` 6 步，每个颜色一遍）：点 `#skuValue-颜色分类` 空 cascader 输入框 → 点弹层「无合适选项？创建类型」(<A>) → 在 `input[placeholder="请输入规格值"]` 键盘输入颜色名 → 点最下面 `use[href="#icon-gouxuan"]` 绿勾 → 点「确定 (N)」按钮；每步后 `#skuValue-颜色分类 .ecom-g-cascader-picker-label` 检查是否出现该色
2. **逐色传 SKU 规格图**：`#skuValue-颜色分类` 每行有 `input[type=file]`（叠加 `请上传规格图` 文案，比较时要去掉）；上传后**轮询该行 img 数 >0**（连续后 3 色常不出，要重试一次）
3. **全屏填价格/库存/编码**：按 §20.4 的「行颜色+尺码」双键定位逐行填 → 全表回读 ALL_PASS
4. **退出全屏 → 保存草稿**（保存成功弹「我知道了」要点掉，否则后续操作被遮罩挡住、点击无效）
