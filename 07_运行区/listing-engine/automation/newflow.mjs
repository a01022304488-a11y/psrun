// newflow.mjs — 2026-12-15 新版抖店上架全流程（manifest 驱动）
// 调度入口由 runner.py 为本次任务生成，独立绑定清单、SKU 和尺码数据。
// 流程：材料页(主图5/详情全部/吊牌→规格表→尺码、价格和基础信息表/标题/类目/生成)
//       → 短标题 + 3:4五张 + 视频 + 白底
//       → 规格四步（规格上移×2 → 删空颜色分类 → 规格名下拉选「颜色分类」）
//       → 规格图 → 尺码及 SKU 回读 → 选择下架 → 发布并确认结果
import fs from "node:fs/promises";
import { appendFileSync } from "node:fs";
import path from "node:path";
import { fillItemNumber, itemNumberControl, offlineAction, readBoundInputs } from "./listing_checks.mjs";
import { locateMaterialInputs, uploadListingImages } from "./material_uploads.mjs";
import { uploadOrderedMaterials } from "./supplemental.mjs";
import { uploadEditorMedia, uploadSourceWhiteImage } from "./editor_media.mjs";
import { fillSizeChart } from "./size_chart.mjs";
import { attributeControl, chooseAttribute } from "./attribute_selects.mjs";
import { skuViewport, scanSkuTable } from "./sku_table.mjs";
import { uploadSkuImages } from "./sku_images.mjs";
import { fillSkuSizes } from "./sku_sizes.mjs";
import { titleConflictsWithGarment, topShortTitle } from "./top_category.mjs";
import { prepareListingHeading } from "./listing_heading.mjs";
import { isPageUnresponsive, recoverablePage, resumeEditorStep } from "./page_recovery.mjs";
import { readLaunch, openListingSpace } from "./launch_context.mjs";
import { resumeMaterialSpace, verifyUploadedMaterials } from "./verified_materials.mjs";
import { enterProductEditor } from "./editor_transition.mjs";
import { readPublishPage, waitForPublication, watchPublishRequests } from "./publish_id.mjs";

const {manifest: M, manifestPath: MP, fillPath, sizePath, top, title, shortTitle} = await readLaunch(import.meta.url);
const SRC = (M.src || "").replace(/\\/g, "/");
const LOGF = M.log || path.join(path.dirname(MP), "newflow.log");
const T0 = Date.now();
const log = (...a) => { const s = `[+${((Date.now() - T0) / 1000).toFixed(0)}s] ` + a.map(String).join(" "); try { appendFileSync(LOGF, s + "\n", "utf-8"); } catch (e) { } console.log(s); };

const COLORS = (M.colors || []).map(c => (typeof c === "string" ? c : c.name));
const SIZES = M.sizes || ["M", "L", "XL", "2XL", "3XL", "4XL"];
const { fill: FILL, size_data: chart } = await readBoundInputs(MP, M, fillPath, sizePath);
const abort = (message) => { log("ABORT", message); throw new Error(message); };
const topAliases = M.top_category_aliases || [];
if (top !== Boolean(topAliases.length)) abort("上衣类目和执行脚本不一致");
let SHORT = shortTitle;
function shortFromTitle(title){
  const t = (title || "").replace(/\s+/g, "");
  const th = ["加绒加厚","加绒","加厚","厚款"].find(w => t.includes(w)) || "";
  const fit = ["宽松直筒","宽松","直筒","修身","阔腿"].find(w => t.includes(w)) || "";
  const cat = ["休闲裤","牛仔裤","针织裤","卫裤","长裤"].find(w => t.includes(w)) || M.category;
  let s = `${th}${fit}${cat}`.replace("加绒加厚宽松直筒休闲裤", "加绒加厚宽松直筒裤");
  if (s.length > 12) s = s.slice(0, 12);
  if (s.length < 6) s = "男士日常" + s;
  return s;
}

log("阶段 | 打开浏览器任务空间");
const task = M.resume_materials ? await resumeMaterialSpace(M, log) : await openListingSpace(M, log);
const page = recoverablePage(task.page("p1"), log);

const sleep = (ms) => page.waitForTimeout(ms);
async function waitFor(fn, arg, tries = 40, gap = 2000, {repeatable = false, allowEditorTransition = false} = {}) {
  for (let i = 0; i < tries; i++) {
    const r = repeatable ? await page.read(fn, arg, {allowEditorTransition}) : await page.evaluate(fn, arg ?? null);
    if (r && r.ok) return r;
    await sleep(gap);
  }
  return null;
}

// ============ 1. 材料页 ============
const mains = [1, 2, 3, 4, 5].map(i => `${SRC}/主图${i}.jpg`);
const detDir = `${SRC}/790`;
const detAll = (await fs.readdir(detDir)).filter(f => /\.(jpg|jpeg|png)$/i.test(f))
  .sort((a, b) => a.localeCompare(b, "zh-CN", {numeric: true})).map(file => `${detDir}/${file}`);
if (!detAll.length) abort("没有详情图可上传");
const extra = [M.tag, M.spec_xlsx, M.size_xlsx, M.xlsx, M.base_xlsx].map(p => (p || "").replace(/\\/g, "/"));
log("素材：主图", mains.length, "| 详情", detAll.length, "| 更多资料", extra.length);

if (M.resume_materials) {
  log("阶段 | 复查原页面材料");
  await page.bindDocument();
  await verifyUploadedMaterials(page, M.resume_materials, detAll, extra);
  log("更多资料批量上传已复核，原页 5 张主图、" + detAll.length + " 张有序详情、吊牌和四份表格均已确认，未重复上传");
} else {
  await uploadMaterials();
}

async function uploadMaterials() {
  log("阶段 | 打开发品页");
  await page.goto("https://fxg.jinritemai.com/ffa/g/create", { timeout: 90000 }).catch(() => { });
  const MATERIAL_URL = "/ffa/g/create";
  const markInputs = () => page.read(locateMaterialInputs);
  const waitMaterials = () => waitFor(locateMaterialInputs, null, 55, 450, {repeatable:true});
  let ready;
  try {
    ready = await waitMaterials();
  } catch (error) {
    if (!isPageUnresponsive(error) && !isPageUnresponsive(error.cause)) throw error;
    log("发品材料页尚未上传，尝试重新加载一次");
  }
  if (!ready) {
    const current = new URL(await page.url());
    if (current.origin !== "https://fxg.jinritemai.com" || current.pathname !== MATERIAL_URL || current.searchParams.has("product_id")) {
      abort("未到达抖店材料页，请检查店铺登录和页面提示");
    }
    log("材料区控件暂未齐全，刷新后等待");
    await page.reload({ timeout: 45000 });
    ready = await waitMaterials();
  }
  if (!ready) abort(`材料页上传控件未加载齐：${JSON.stringify(await markInputs())}`);
  const materialPage = new URL(await page.url());
  if (materialPage.origin !== "https://fxg.jinritemai.com" || materialPage.pathname !== MATERIAL_URL || materialPage.searchParams.has("product_id")) {
    abort("当前页不是独立任务的空白发品材料页");
  }
  await page.bindDocument();
  log("材料区就绪", JSON.stringify(ready));
  try {
    log("阶段 | 批量上传主图");
    await uploadListingImages(page, {mainPhotos: mains, detailPhotos: detAll, log});
    const [tag, spec, ...remaining] = extra;
    await uploadOrderedMaterials(page, {tag, spec, remaining, log});
  } catch (error) {
    log("ABORT", error.message);
    throw error;
  }
}
let heading;
try {
  heading = await prepareListingHeading(page,{
    category:M.category, aliases:top ? topAliases : [M.category], top, title,
  },log);
} catch (error) {
  abort(error.message);
}

if (!heading.changed && titleConflictsWithGarment(SHORT,top)) abort("导购短标题与已核对的商品类目不一致");
SHORT = (!heading.changed && SHORT) ||
  (top ? topShortTitle(heading.title, heading.path) : shortFromTitle(heading.title));
log("短标题", SHORT, SHORT.length + "字");
log("阶段 | 生成商品编辑页");
try {
  await enterProductEditor(page, log);
} catch (error) {
  abort(error.message);
}
await page.bindDocument({allowEditorTransition:true});

const showEditorSection = label => page.read(section => {
  const tab = [...document.querySelectorAll(".ecom-g-tabs-tab-btn")].find(el => el.innerText.trim() === section);
  if (tab) tab.click();
  return !!tab;
}, label);

// ============ 2. 短标题 + 3:4 + 视频 + 白底 ============
await showEditorSection("基础信息");
if (SHORT) await waitFor((value) => {
  const input = [...document.querySelectorAll("input")].find(el => /标题内容/.test(el.placeholder || "") && el.getClientRects().length);
  if (!input) return null;
  if (input.value !== value) {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, value);
    input.dispatchEvent(new Event("input", {bubbles:true}));
  }
  return {ok:input.value === value};
}, SHORT, 25, 150, {repeatable:true});

await showEditorSection("图文信息");
const editorAssets = [];
if (M.video) editorAssets.push({kind:"video", files:M.video.replace(/\\/g, "/")});
editorAssets.push({kind:"ratio", files:[1, 2, 3, 4, 5].map(i => `${SRC}/视频图${i}.jpg`)});
for (const asset of editorAssets) {
  log("阶段 | " + (asset.kind === "video" ? "上传主图视频" : "上传 3:4 图"));
  try {
    for (const file of [asset.files].flat()) await fs.access(file);
    await uploadEditorMedia(page, {...asset, log});
  } catch (error) {
    const label = {video:"主图视频", ratio:"3:4 图"}[asset.kind];
    abort(`${label}阶段：${error.message}`);
  }
}
try {
  log("阶段 | 上传白底图");
  await uploadSourceWhiteImage(page, SRC, log);
} catch (error) {
  abort(`白底图阶段：${error.message}`);
}

// ============ 2.5 属性对照（表格精确匹配，缺项使用抖店推荐） ============
await showEditorSection("属性信息");
async function syncItemNumber() {
  try {
    await page.bindDocument();
    const result = await fillItemNumber(page, M.item_no);
    if (result.changed) log("货号已修正并回读", `${result.previous || "(空)"} → ${result.value}`);
  } catch (error) {
    abort(error.message);
  }
}

if (M.fields_raw || M.fields) {
  log("阶段 | 核对商品属性");
  const ATTR_RAW = top ? M.fields || {} : M.fields_raw || M.fields || {};
  // 厅长口径：这些字段保持页面值，不按表改（适用人群=通用 / 秋冬功能保暖优先 / 里料材质、里料材质成分含量不清空）
  const ATTR_KEEP = new Set(["里料材质", "里料材质成分含量", "辅料材质", "拉链品牌", "克重",
    "颜色分类", "尺码大小", "尺码表数值", "尺码备注", "价格", "现货库存", "商家编码", "商品标题", "导购短标题", "是否加绒", "货号"]);
  if (!top) {
    ATTR_KEEP.add("适用人群");
    ATTR_KEEP.add("功能");
  }
  const nt = (x) => String(x == null ? "" : x).replace(/\s+/g, "").trim();
  const attrNames = Object.keys(ATTR_RAW).filter(name => !ATTR_KEEP.has(name));
  if (attrNames.length) {
    await waitFor(names => ({
      ok:[...document.querySelectorAll("[attr-field-id]")].some(el =>
        names.includes(el.getAttribute("attr-field-id")) && el.getClientRects().length),
    }), attrNames, 25, 160, {repeatable:true});
  }
  const attrState = field => page.read(attributeControl, {field, action:"read"});
  let cnt = { ok: 0, changed: 0, recommended: 0, skip: 0, none: 0 };
  for (const [f, rawV] of Object.entries(ATTR_RAW)) {
    if (ATTR_KEEP.has(f)) continue;
    const expected = nt(rawV);
    if (!expected || /^(留空|无|0|N\/A)$/i.test(expected)) continue;
    const st = await attrState(f);
    if (st.miss || st.tree || st.special) { cnt.skip++; continue; }
    const current = nt(st.cur);
    if (st.sel) {
      const picked = await chooseAttribute(page, f, expected, st.cur);
      if (picked?.source === "matched") { cnt.ok++; }
      else if (picked?.source === "table") {
        cnt.changed++;
        log(`  属性改: ${f}  ${st.cur || "(空)"} → ${picked.value}`);
      } else if (picked) {
        cnt.recommended++;
        log(`  属性采用抖店${picked.source === "prefilled" ? "预填" : "推荐"}: ${f} 表=${expected} 使用=${picked.value}`);
      } else {
        cnt.none++;
        log(`  属性未确认可用选项: ${f} 表=${expected}`);
      }
    } else if (current && (current.includes(expected) || expected.includes(current))) {
      cnt.ok++;
    } else if (st.hasInput && f === "商品系列") {
      const ok = await page.evaluate(({ ff, v }) => { const inp = document.querySelector(`[attr-field-id="${ff}"] input`); if (!inp) return false; inp.scrollIntoView({ block: "center" }); inp.focus();
        const set = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set; set.call(inp, v); inp.dispatchEvent(new Event("input", { bubbles: true })); inp.dispatchEvent(new Event("change", { bubbles: true })); inp.blur(); return true; }, { ff: f, v: expected });
      if (ok) { cnt.changed++; log(`  属性改: ${f}  ${st.cur || "(空)"} → ${expected}`); }
    } else { cnt.none++; }
  }
  log(`属性对照完成: 已对 ${cnt.ok} | 改 ${cnt.changed} | 抖店预填或推荐 ${cnt.recommended} | 跳过(树/组件/无控件) ${cnt.skip} | 未确认 ${cnt.none}`);
}
await syncItemNumber();

// ============ 3. 规格四步 ============
await showEditorSection("价格库存");
await sleep(5000);
const hasSpec = await page.read(() => !!document.querySelector("#skuValue-规格"));
log("商品规格区：规格类型存在=", hasSpec);
if (hasSpec) {
  for (let k = 0; k < 4; k++) {
    const first = await page.read(() => { const e = document.querySelector("[id^=skuValue-]"); return e ? e.id : ""; });
    if (first === "skuValue-规格") break;
    await page.evaluate(() => {
      const ups = [...document.querySelectorAll("*")].filter(e => /^上移$/.test((e.innerText || "").trim()) && e.getClientRects().length && e.children.length === 0);
      for (const u of ups) { let p = u; for (let i = 0; i < 8 && p; i++, p = p.parentElement) { const t = (p.innerText || "").replace(/\s+/g, " ").trim(); if (/^规格\s/.test(t)) { u.click(); return true; } } }
      return false;
    });
    await sleep(1500);
  }
  log("上移后顺序:", await page.read(() => [...document.querySelectorAll("[id^=skuValue-]")].map(e => e.id).join(" > ")));
  // 删空颜色分类
  const del = await page.evaluate(() => {
    const uses = [...document.querySelectorAll("use")].filter(u => /shanch/i.test(u.getAttribute("href") || "") && !u.closest("[data-kora]"));
    for (const u of uses) {
      const h = u.closest("span,i,button,div") || u.parentElement; let q = h, name = "";
      // 2026-12-16 修：原来 slice(0,8) 把「添加规格图」截断 → /添加规格图/ 永远不匹配 → 删不掉空颜色分类；改 slice(0,48)
      for (let k = 0; k < 12 && q; k++, q = q.parentElement) { const t = (q.innerText || "").replace(/\s+/g, " ").trim(); if (/^颜色分类\s/.test(t)) { name = t.slice(0, 48); break; } }
      if (/^颜色分类/.test(name) && /添加规格图/.test(name)) { const r = h.getBoundingClientRect(); return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }; }
    }
    return null;
  });
  if (del) { await page.mouse.click(del.x, del.y); await sleep(2000); }
  else log("没找到空的颜色分类删除按钮(可能已删)");
  // 点「规格」类型名 → 下拉选 颜色分类
  const namePos = await page.evaluate(() => {
    const s = [...document.querySelectorAll("span.ecom-g-select-selection-item")].find(e => (e.innerText || "").trim() === "规格" && e.getClientRects().length);
    if (!s) return null; s.scrollIntoView({ block: "center" }); const r = s.getBoundingClientRect();
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
  });
  if (namePos) {
    await page.mouse.click(namePos.x, namePos.y); await sleep(2000);
    const opt = await page.evaluate(() => { const dd = [...document.querySelectorAll(".ecom-g-select-dropdown")].filter(e => e.getClientRects().length).pop(); if (!dd) return null; const it = [...dd.querySelectorAll(".ecom-g-select-item-option")].find(e => (e.innerText || "").trim() === "颜色分类"); if (!it) return null; const r = it.getBoundingClientRect(); return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }; });
    if (opt) { await page.mouse.click(opt.x, opt.y); await sleep(2500); log("已选 颜色分类"); }
    else log("下拉无颜色分类选项");
  } else log("没找到规格名字 select");
}
const colState = async () => page.read(() => { const w = document.querySelector("#skuValue-颜色分类"); if (!w) return []; return [...w.children].map(c => ({ t: (c.innerText || "").replace(/\n+/g, "").replace(/请上传规格图/g, "").trim().slice(0, 12), imgs: c.querySelectorAll("img").length, files: c.querySelectorAll("input[type=file]").length })); });
log("颜色分类值:", JSON.stringify((await colState()).map(x => x.t).filter(Boolean)));

// 无“规格”类型时只补表格中缺少的完整颜色名，并在规格图之前回读。
if (!hasSpec) {
  try {
    const {fillMissingColors} = await import("./color_creation.mjs");
    await fillMissingColors(page, COLORS, log);
  } catch (error) {
    abort(error.message);
  }
}

// ============ 4. 规格图 ============
try {
  log("阶段 | 上传规格图");
  await uploadSkuImages(page, COLORS, SRC, log);
} catch (error) {
  abort(error.message);
}

// ============ 5–6. Apply workbook sizes, then read back the actual fields ============
const noSource = SIZES.flatMap(size => ["身高", "体重", "尺码备注"].filter(name =>
  name === "尺码备注" ? !chart[size].note : !chart[size].fields[name]).map(name => `${size} ${name}`));
if (noSource.length) log("源表缺值（保留空白）", noSource.join("、"));

let notes;
try {
  log("阶段 | 填写尺码规格与备注");
  notes = await fillSkuSizes(page, SIZES, chart, log);
} catch (error) {
  abort(error.message);
}
log("阶段 | 填写与核对尺码表");
const tab = await showEditorSection("尺码表");
if (!tab) abort("未找到尺码表页签");

let checked;
try {
  checked = await resumeEditorStep(page, "尺码表", verifyItem,
    resuming => fillSizeChart(page, chart, notes, log, {resuming}), log);
} catch (error) {
  abort(error.message);
}
log("尺码表校验通过", `${checked.count} 项有值字段和备注`, `源表缺值 ${noSource.length} 项`);

async function verifyItem() {
  await page.bindDocument();
  const {value} = await page.read(itemNumberControl, {expected:M.item_no});
  if (value !== M.item_no) {
    abort(`当前编辑页货号未核对一致，预期 ${M.item_no}，页面 ${value ?? "未识别"}`);
  }
}

// ============ 7. SKU 全屏填 ============
await verifyItem();
if (FILL.length) {
  log("阶段 | 价格、库存、商家编码");
  log("SKU 按本需求价格表核对颜色、尺码", path.basename(M.xlsx), FILL.length + " 条");
  const map = Object.fromEntries(FILL.map(row => [row.spec, row]));
  await showEditorSection("价格库存");
  const full = await waitFor(() => {
    const controls = [...document.querySelectorAll("button,span,a")].filter(e => e.getClientRects().length);
    if (controls.some(e => (e.innerText || "").trim() === "退出全屏")) return {ok:true};
    const button = controls.find(e => (e.innerText || "").trim() === "全屏" && !e.disabled);
    if (!button) return null;
    button.click();
    return {ok:true};
  }, null, 25, 250);
  if (!full) abort("未找到 SKU 全屏入口");
  if (!(await waitFor(() => ({ok:[...document.querySelectorAll("button,span,a")].some(el =>
    (el.innerText || "").trim() === "退出全屏" && el.getClientRects().length)}), null, 24, 250, {repeatable:true}))) abort("SKU 全屏未就绪");
  log("已点全屏");
  if (!(await waitFor(skuViewport, {expected:map}, 30, 250, {repeatable:true}))) abort("SKU 表未就绪");

  const viewport = (options = {}) => page.read(skuViewport, {expected:map, ...options});
  const skuPass = await resumeEditorStep(page, "价格库存", verifyItem,
    () => scanSkuTable({expected:map, count:FILL.length, viewport, wait:sleep, log}), log);
  if (!skuPass) abort("SKU 校验失败");
  const ex = await page.evaluate(() => {
    const button = [...document.querySelectorAll("button,span,a")].find(e =>
      (e.innerText || "").trim() === "退出全屏" && e.getClientRects().length);
    if (!button) return false;
    button.click();
    return true;
  });
  log("退出全屏", ex);
  if (!ex) abort("退出全屏失败");
}

// ============ 8. Submit with the item switched off shelf ============
log("阶段 | 检查下架状态");
const offlineControls = (action) => page.evaluate(offlineAction, action);
let selected = await offlineControls("select");
if (!selected.ok) {
  const expanded = await page.evaluate(() => {
    const titles = [...document.querySelectorAll("h1,h2,h3,h4,div,span")].filter(el =>
      el.getClientRects().length && el.children.length === 0 && el.textContent.trim() === "服务与履约");
    for (const title of titles) {
      let scope = title.parentElement;
      for (let depth = 0; depth < 6 && scope && scope !== document.body; depth++, scope = scope.parentElement) {
        const buttons = [...scope.querySelectorAll('button,a,[role="button"],span')].filter(el =>
          el.getClientRects().length && /^展开(?:更多)?\s*[⌄↓∨]?$/.test(el.innerText?.trim() || ""));
        const targets = [...new Set(buttons.map(el => el.closest('button,a,[role="button"]') || el))];
        if (targets.length > 1) break;
        if (targets.length === 1) { targets[0].click(); return true; }
      }
    }
    return false;
  });
  if (expanded) {
    await sleep(400);
    selected = await offlineControls("select");
  }
}
if (!selected.ok) abort(selected.reason);
let offline = false;
for (let attempt = 0; attempt < 12; attempt++) {
  if ((await page.read(offlineAction, "read")).ok) { offline = true; break; }
  await sleep(250);
}
if (!offline) abort("商品状态回读未确认下架");
log("已选择下架");

await verifyItem();
const before = await page.read(readPublishPage);
const publishRequests = await watchPublishRequests(page);
log("准备点击发布商品", M.item_no);
try {
  const click = await offlineControls("publish");
  if (!click.ok) abort(click.reason);
  log("已点击发布商品", M.item_no);
} catch (error) {
  if (!isPageUnresponsive(error)) throw error;
  log("发布点击回执未确认，仅读取发布结果", M.item_no);
}

let result;
try {
  result = await waitForPublication(page, before, publishRequests, M.item_no);
} catch (error) {
  abort("发布结果暂未确认，等待核对：" + error.message);
}
if (!result) abort("发布请求未取得平台成功回执，请在商品管理核对后再操作");
if (result.productId) log("抖店商品 ID", result.productId);
else log("已收到抖店发布回执，商品 ID 待核对");
log("PUBLISH_CONFIRMED", JSON.stringify(result));
await task.finish({keep:[page.label]});
process.exit(0);
