import {dispatchOnce, readPage} from "./page_recovery.mjs";

// Browser-side operations. A false result means no click or text entry happened.
export function colorControl({action, color, previous = [], beforeCount = null}) {
  const host = document.getElementById("skuValue-颜色分类");
  const visible = el => el?.getClientRects().length && !el.closest('[aria-hidden="true"]');
  const text = el => (el?.innerText || el?.textContent || "").trim();
  const available = el => visible(el) && !el.disabled && el.getAttribute("aria-disabled") !== "true";
  const popup = '[class*="cascader-menus"],[class*="cascader-dropdown"]';
  const waiting = {ok:false};
  if (!visible(host)) return waiting;
  const labels = ".ecom-g-cascader-picker-label";
  const chips = [...host.querySelectorAll(labels)].filter(visible).map(text).filter(Boolean);
  // Some prefilled rows use plain text rather than a cascader label.
  for (const row of host.children) {
    if (!visible(row) || row.matches('[class*="forCreate"]') || row.querySelector(labels)) continue;
    const value = text(row).replace(/\n+/g, "").replace(/请上传规格图/g, "").trim();
    if (value && value !== "请选择/输入颜色分类") chips.push(value);
  }
  if (action === "read") return {ok:true, chips};
  if (action === "open" || action === "focus" || action === "create") {
    const writable = [...host.querySelectorAll("input.ecom-g-cascader-input")].filter(el => available(el) && !el.readOnly);
    const emptyRows = writable.filter(el => el.closest('[class*="forCreate"]'));
    const inputs = emptyRows.length ? emptyRows : writable.filter(el =>
      el.placeholder?.includes("请选择/输入颜色分类") && !text(el.parentElement?.querySelector(labels)));
    if (inputs.length !== 1 || chips.includes(color)) return waiting;
    const [search] = inputs;
    if (action === "open") {
      if (search.value) return waiting;
      search.scrollIntoView({block:"center"});
      search.focus();
      if (search.getAttribute("aria-expanded") !== "true") search.click();
      return {ok:true};
    }
    if (document.activeElement !== search) return waiting;
    if (action === "focus") return {ok:search.value === ""};
    if (search.value !== color) return waiting;
    const related = search.getAttribute("aria-controls") || search.getAttribute("aria-owns");
    const menu = related && document.getElementById(related)?.closest(popup);
    const controls = [...(menu || document).querySelectorAll("a,button,span,div")].filter(el =>
      available(el) && /^(?:无合适选项[？?])?创建类型$/.test(text(el).replace(/\s+/g, "")) &&
      /无合适选项[？?]\s*创建类型/.test(text(el.parentElement)));
    const matches = controls.filter(el => !controls.some(other => el !== other && el.contains(other)));
    if (matches.length !== 1) return waiting;
    matches[0].click();
    return {ok:true};
  }

  const entrySelector = 'input[placeholder="请输入规格值"]';
  const panelSelector = '[data-codex-color-entry]';
  const buttons = scope => [...scope.querySelectorAll("button")].filter(button =>
    visible(button) && /^确定(?:\(\d+\))?$/.test(text(button).normalize("NFKC").replace(/\s+/g, "")));
  const count = button => Number(text(button).normalize("NFKC").match(/\d+/)?.[0] || 0);
  if (action === "confirm" || action === "check-confirm") {
    const panels = [...document.querySelectorAll(panelSelector)].filter(visible);
    if (panels.length !== 1) return waiting;
    const [panel] = panels;
    const options = buttons(panel);
    if (options.length !== 1 || !available(options[0]) ||
        chips.length !== previous.length || !previous.every(value => chips.includes(value))) return waiting;
    const [button] = options;
    const menu = panel.closest(popup) || panel;
    if ([...menu.querySelectorAll(entrySelector)].some(el => visible(el) && el.value)) return waiting;

    // A filtered cascader can show a count from a different set of options.
    const candidates = [...menu.querySelectorAll('.ecom-g-cascader-menu-item[role="menuitem"]')]
      .filter(visible).map(row => ({
        name:text(row).split(/[\/／]/).at(-1).trim(),
        checked:!!row.querySelector('input[type="checkbox"]:checked,[role="checkbox"][aria-checked="true"]'),
      }));
    const target = candidates.filter(row => row.name === color);
    const selected = candidates.filter(row => row.checked).map(row => row.name);
    let evidence = "目标候选已勾选";
    if (target.length || selected.length) {
      if (target.length !== 1 || !target[0].checked) return {ok:false, reason:"未看到唯一同名颜色被勾选"};
      const extras = selected.filter(name => name !== color && !previous.includes(name));
      if (extras.length) return {ok:false, reason:"还选中了其他新颜色 " + extras.join("、")};
    } else {
      // Some versions expose the new candidate only through the button count.
      const n = count(button);
      const advanced = beforeCount === null ? n === 1 || n === previous.length + 1 : n === beforeCount + 1;
      if (!advanced) return {ok:false, reason:"页面未显示目标颜色的勾选，确定按钮显示数量 " + n};
      evidence = "已核对确认按钮的计数变化";
    }
    if (action === "confirm") button.click();
    return {ok:true, evidence};
  }

  const inputs = [...document.querySelectorAll(entrySelector)].filter(el => available(el) && !el.readOnly);
  if (inputs.length !== 1) return waiting;
  const [input] = inputs;
  if (action === "value") {
    if (input.value !== color) {
      input.focus();
      if (document.activeElement !== input) return waiting;
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, color);
      input.dispatchEvent(new Event("input", {bubbles:true}));
      input.dispatchEvent(new Event("change", {bubbles:true}));
    }
    return {ok:true};
  }
  if (action !== "green" || input.value !== color) return waiting;
  // Identify this input's checkmark and footer before committing the candidate.
  let green, panel;
  for (let scope = input.parentElement; scope && scope !== document.body; scope = scope.parentElement) {
    if (!green) {
      const icons = [...scope.querySelectorAll('use[href="#icon-gouxuan"]')].map(icon =>
        icon.closest("button,span") || icon.parentElement).filter(available);
      if (icons.length > 1) return waiting;
      green = icons[0];
    }
    const confirm = buttons(scope);
    if (confirm.length > 1) return waiting;
    if (green && confirm.length) { panel = scope; break; }
  }
  // Some dialogs render the confirmation button only after a candidate exists.
  panel ||= input.closest(popup);
  if (!green || !panel || !panel.contains(green)) return waiting;
  for (const old of document.querySelectorAll(panelSelector)) old.removeAttribute("data-codex-color-entry");
  panel.setAttribute("data-codex-color-entry", "true");
  const [button] = buttons(panel);
  const prior = button ? count(button) : null;
  green.click();
  return {ok:true, beforeCount:prior};
}

export async function fillMissingColors(page, colors, log) {
  const expected = new Set(colors);
  if (!colors.length || expected.size !== colors.length || colors.some(c => !c || c.trim() !== c)) {
    throw new Error("颜色清单为空、重复或名称不规范");
  }
  async function wait(args, message, accept = result => result.ok) {
    const read = args.action === "read" || args.action === "focus";
    let reason;
    for (let i = 0; i < 40; i++) {
      let result;
      if (read) result = await readPage(page, colorControl, args);
      else {
        const sent = await dispatchOnce(page, async () => { result = await page.evaluate(colorControl, args); });
        if (!sent) throw new Error(message + "，页面暂时无响应，未重复操作");
      }
      if (accept(result)) return result;
      reason = result.reason;
      await page.waitForTimeout(150);
    }
    throw new Error(reason ? message + "，" + reason : message);
  }
  const readColors = async (previous = [], color = "") => {
    const result = await wait({action:"read"}, color ? `确定后没有完整读到颜色 ${color}` : "未找到颜色分类", state => {
      if (!state.ok) return false;
      const {chips} = state;
      if (new Set(chips).size !== chips.length) throw new Error("页面出现重复颜色：" + chips.join("、"));
      const unexpected = chips.filter(value => !expected.has(value));
      if (unexpected.length) throw new Error("颜色全名与表格不符：" + unexpected.join("、"));
      if (!color) return true;
      if (chips.length > previous.length + 1) throw new Error(`添加 ${color} 后增加了多个颜色`);
      return chips.includes(color) && previous.every(value => chips.includes(value));
    });
    return result.chips;
  };
  let have = await readColors();
  for (const color of colors) {
    if (have.includes(color)) continue;
    await page.keyboard.press("Escape");
    await wait({action:"open", color}, `未找到添加 ${color} 的空白颜色框`);
    await wait({action:"focus", color}, `${color} 搜索框未取得焦点`);
    await page.keyboard.type(color, {delay:25});
    await wait({action:"create", color}, `${color} 搜索值未确认或找不到创建类型`);
    await wait({action:"value", color}, `${color} 规格值输入框未就绪`);
    const {beforeCount} = await wait({action:"green", color}, `${color} 规格值未确认或找不到绿色对号`);
    const {evidence} = await wait({action:"confirm", color, previous:have, beforeCount},
      color + " 绿色对号后未确认候选或确定按钮");
    have = await readColors(have, color);
    log("  颜色 ->", color, "OK", evidence);
  }
  const verified = await readColors();
  if (verified.length !== expected.size) throw new Error("颜色分类缺少：" + colors.filter(c => !verified.includes(c)).join("、"));
  log("颜色分类值(手动):", JSON.stringify(verified));
}
