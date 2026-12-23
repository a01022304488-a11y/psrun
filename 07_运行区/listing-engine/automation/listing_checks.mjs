import { createHash } from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";
import {readPage} from "./page_recovery.mjs";

export async function readBoundInputs(manifestFile, manifest, fillFile, sizeFile) {
  const directory = path.dirname(path.resolve(manifestFile));
  const bound = manifest.binding;
  if (!bound || bound.project_id !== manifest.id || bound.stem !== `${manifest.stall}-${manifest.style_no}` ||
      !bound.item_no || bound.item_no !== manifest.item_no || !manifest.task_name?.startsWith(`workbuddy-listing-${manifest.id}-`) ||
      path.basename(directory) !== manifest.task_name || path.basename(manifestFile) !== `${bound.stem}-manifest.json`) {
    throw new Error("需求编号、货号与任务资料绑定不一致");
  }
  const files = {xlsx: manifest.xlsx, size_xlsx: manifest.size_xlsx, spec_xlsx: manifest.spec_xlsx,
    base_xlsx: manifest.base_xlsx, fill: fillFile, size_data: sizeFile};
  const parsed = {};
  for (const [kind, file] of Object.entries(files)) {
    const record = bound.inputs?.[kind];
    if (!file || !record || path.resolve(file) !== path.join(directory, record.file) ||
        path.basename(record.file) !== record.file || !record.file.startsWith(`${bound.stem}-`)) {
      throw new Error(`任务表格路径不匹配：${kind}`);
    }
    const bytes = await fs.readFile(file);
    if (createHash("sha256").update(bytes).digest("hex") !== record.sha256) {
      throw new Error(`任务表格已变化：${kind}`);
    }
    if (kind === "fill" || kind === "size_data") parsed[kind] = JSON.parse(bytes.toString("utf8"));
  }
  const colors = manifest.colors.map(color => color.name);
  const expected = new Set(colors.flatMap(color => manifest.sizes.map(size => `${color}-${size}`)));
  if (!expected.size || parsed.fill.length !== expected.size || Object.keys(parsed.size_data).length !== manifest.sizes.length ||
      manifest.sizes.some(size => !Object.hasOwn(parsed.size_data, size)) ||
      parsed.fill.some(row => row.spec !== `${row.color}-${row.size}` || !expected.delete(row.spec))) {
    throw new Error("任务价格表、颜色与尺码表明细不一致");
  }
  return parsed;
}

export function sizeChecks(chart, observed, displayedColumns) {
  const errors = [];
  let count = 0;
  const clean = value => String(value ?? "").trim().replace(/\s+/g, "");
  const equal = (a, b) => clean(a) === clean(b) || (clean(a) !== "" && clean(b) !== "" &&
    /^\d+(\.\d+)?$/.test(clean(a)) && /^\d+(\.\d+)?$/.test(clean(b)) && Number(a) === Number(b));
  for (const [size, row] of Object.entries(chart)) {
    if (row.note) {
      count++;
      if (!equal(row.note, observed.notes[size])) errors.push(`${size} 尺码备注`);
    }
    for (const [name, expected] of Object.entries(row.fields)) {
      if (displayedColumns && !displayedColumns.has(name)) continue;
      expected.forEach((value, index) => {
        if (value === "") return;
        count++;
        if (!equal(value, observed.fields[size]?.[name]?.[index])) {
          errors.push(`${size} ${name}${expected.length > 1 ? (index ? "上限" : "下限") : ""}`);
        }
      });
    }
  }
  return {count, errors};
}

// 货号用完整值核对，避免把款号当成已经填写的完整货号。
export function itemNumberControl({expected, write = false}) {
  if (location.origin !== "https://fxg.jinritemai.com") return {value:null};
  const fields = [...document.querySelectorAll('[attr-field-id="货号"] input:not([type="hidden"])')]
    .filter(input => input.getClientRects().length && !input.closest('[aria-hidden="true"]'));
  if (fields.length !== 1) return {value:null};
  const [input] = fields;
  const value = input.value;
  if (!write || !expected || value === expected || input.disabled || input.readOnly) return {value};
  input.focus({preventScroll:true});
  const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  setValue.call(input, expected);
  input.dispatchEvent(new Event("input", {bubbles:true}));
  input.dispatchEvent(new Event("change", {bubbles:true}));
  input.blur();
  return {value, changed:true};
}

export async function fillItemNumber(page, expected) {
  const initial = await readPage(page, itemNumberControl, {expected, write:true});
  if (initial.value === expected) return initial;
  let current = initial;
  if (initial.changed) {
    for (let attempt = 0; attempt < 6; attempt++) {
      await page.waitForTimeout(150);
      current = await readPage(page, itemNumberControl, {expected});
      if (current.value === expected) return {...current, previous:initial.value, changed:true};
    }
  }
  throw new Error(`当前编辑页货号未核对一致，预期 ${expected}，页面 ${current.value ?? "未识别"}`);
}

export function publishResult(text, itemNo) {
  const evidence = text.match(/(?:商品发布成功|发布提交成功|商品提交成功|商品已提交审核|发布成功)(?!率)/);
  if (!evidence) return null;
  if (/发布失败|发布未成功|提交失败/.test(text)) return null;
  return {itemNo, productId: text.match(/商品\s*ID\s*[：:]?\s*(\d{8,})/i)?.[1] ?? null,
    evidence: evidence[0]};
}

// This function runs inside the browser page via page.evaluate.
export function offlineAction(action) {
  const visible = el => el.getClientRects().length > 0;
  const name = el => (el.innerText || el.textContent || "").replace(/\s+/g, "").trim();
  const radios = [...document.querySelectorAll('input[type="radio"], [role="radio"]')].flatMap(radio => {
    const host = radio.closest("label") || (radio.matches('[role="radio"]') ? radio : radio.parentElement?.parentElement);
    return host && visible(host) && /^(上架|下架)$/.test(name(host)) ? [{radio, host, text:name(host)}] : [];
  });
  const byHost = new Map();
  for (const item of radios) {
    if (!byHost.has(item.host) || item.radio.matches('input[type="radio"]')) byHost.set(item.host, item);
  }
  const options = [...byHost.values()];
  const pairs = new Map();
  for (const off of options.filter(item => item.text === "下架")) {
    for (let parent = off.host.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
      const members = options.filter(item => parent.contains(item.host));
      if (members.length > 2) break;
      if (members.length !== 2 || !members.some(item => item.text === "上架")) continue;
      const label = [...parent.querySelectorAll("label,span,div")].some(el => visible(el) && /^[*＊]?商品状态[：:]?$/.test(name(el)));
      if (label) { pairs.set(off.host, {off, on:members.find(item => item.text === "上架")}); break; }
    }
  }
  if (pairs.size !== 1) return {ok:false, reason:"未找到唯一的商品状态下架选项"};
  const {off, on} = [...pairs.values()][0];
  const checked = item => item.radio.checked === true || item.radio.getAttribute("aria-checked") === "true";
  const offShelf = checked(off) && !checked(on);
  if (action === "select") {
    if (off.radio.disabled || off.radio.getAttribute("aria-disabled") === "true") return {ok:false, reason:"下架选项被禁用"};
    if (!offShelf) off.host.click();
    return {ok:true};
  }
  if (!offShelf) return {ok:false, reason:"商品状态回读未确认下架"};
  if (action === "publish") {
    const buttons = [...document.querySelectorAll("button")].filter(el => visible(el) && name(el) === "发布商品");
    if (buttons.length !== 1 || buttons[0].disabled || buttons[0].getAttribute("aria-disabled") === "true") {
      return {ok:false, reason:"发布商品按钮不存在或不可用"};
    }
    buttons[0].click();
  }
  return {ok:true};
}
