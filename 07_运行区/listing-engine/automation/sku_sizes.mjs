// Page actions are scoped to the size specification and its active cascader.
export function sizeSkuControl({action, size, group, chart = {}}) {
  const host = document.getElementById("skuValue-尺码大小");
  if (!host) return {ok:false};
  const visible = el => el.getClientRects().length > 0 && !el.closest('[aria-hidden="true"]');
  const clean = value => String(value ?? "").normalize("NFKC").replace(/\s+/g, "").toUpperCase();
  const text = el => el?.innerText || el?.textContent || "";
  const sizeText = value => clean(value).replace(/^(?:中国码|欧码)\//, "").replace(/^(\d+)码$/, "$1");
  const labels = ".ecom-g-cascader-picker-label";
  const chips = [...host.querySelectorAll(labels)].filter(visible);
  const sizes = chips.map(el => sizeText(text(el))).filter(Boolean);
  const searchSelector = "input[data-codex-size-search]";
  const popupSelector = '[class*="cascader-menus"], [class*="cascader-dropdown"]';
  const menuSelector = popupSelector + ', .ecom-g-cascader-menu';
  const optionSelector = '.ecom-g-cascader-menu-item, [role="option"], [role="menuitem"], [role="menuitemcheckbox"], li';

  if (action === "read" || action === "notes") {
    const notes = {};
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    for (const chip of chips) {
      const name = sizeText(text(chip));
      if (!Object.hasOwn(chart, name) || sizes.filter(value => value === name).length !== 1) continue;
      for (let row = chip.parentElement; row && row !== host; row = row.parentElement) {
        if (row.querySelectorAll(labels).length > 1) break;
        const marks = [...row.querySelectorAll('input[placeholder="备注"]')].filter(visible);
        if (marks.length > 1) break;
        if (!marks.length) continue;
        const [input] = marks;
        const note = chart[name].note;
        if (action === "notes" && note && input.isConnected && !input.disabled && !input.readOnly && input.value !== note) {
          set.call(input, note);
          input.dispatchEvent(new Event("input", {bubbles:true}));
          input.dispatchEvent(new Event("change", {bubbles:true}));
          input.dispatchEvent(new FocusEvent("focusout", {bubbles:true}));
        }
        notes[name] = input.value;
        break;
      }
    }
    return {ok:visible(host), sizes, notes};
  }

  if (action === "open") {
    const inputs = [...host.querySelectorAll("input.ecom-g-cascader-input")].filter(input =>
      visible(input) && !input.disabled && !input.readOnly && !input.value.trim());
    const placeholders = inputs.filter(input => input.closest('[class*="forCreate"]') ||
      input.placeholder.includes("请选择/输入尺码大小"));
    if (placeholders.length !== 1) return {ok:false};
    const [input] = placeholders;
    for (const old of host.querySelectorAll(searchSelector)) old.removeAttribute("data-codex-size-search");
    input.setAttribute("data-codex-size-search", "true");
    input.scrollIntoView({block:"center"});
    input.focus();
    if (input.getAttribute("aria-expanded") !== "true") input.click();
    return {ok:document.activeElement === input};
  }

  const search = host.querySelector(searchSelector);
  if (!search) return {ok:false};
  if (action === "select" && (document.activeElement !== search || clean(search.value) !== clean(size))) return {ok:false};
  const related = [search.getAttribute("aria-controls"), search.getAttribute("aria-owns")]
    .filter(Boolean).flatMap(value => value.split(/\s+/))
    .map(id => document.getElementById(id)).filter(Boolean)
    .map(el => el.closest(popupSelector) || el.closest(menuSelector) || el);
  const menus = [...new Set(related.length ? related : document.querySelectorAll(menuSelector))]
    .filter(el => visible(el) && el.querySelector(optionSelector));
  const panels = menus.filter(el => !menus.some(other => other !== el && other.contains(el)));
  if (panels.length !== 1) return {ok:false};
  let panel = panels[0];
  const confirmations = el => [...el.querySelectorAll("button")].filter(button =>
    visible(button) && /^确定(?:\(\d+\))?$/.test(clean(text(button))));
  if (!confirmations(panel).length && panel.parentElement && panel.parentElement !== document.body &&
      confirmations(panel.parentElement).length === 1) panel = panel.parentElement;
  const exact = [...panel.querySelectorAll(optionSelector)].filter(el =>
    visible(el) && clean(text(el)) === clean(`${group}/${size}`));
  const options = exact.filter(el => !exact.some(other => el !== other && el.contains(other)));
  if (options.length !== 1) return {ok:false};
  const [option] = options;
  const box = option.querySelector('input[type="checkbox"]');
  const ariaChecked = option.getAttribute("aria-checked") ?? option.querySelector('[role="checkbox"]')?.getAttribute("aria-checked");
  const checked = box ? box.checked : ariaChecked != null ? ariaChecked === "true" : undefined;
  if (action === "select") {
    if (box?.disabled || option.getAttribute("aria-disabled") === "true") return {ok:false};
    if (!checked) {
      option.scrollIntoView({block:"nearest"});
      (box || option).click();
    }
    return {ok:true};
  }
  const buttons = confirmations(panel);
  if (action !== "confirm" || checked === false || buttons.length !== 1 ||
      buttons[0].disabled || buttons[0].getAttribute("aria-disabled") === "true") return {ok:false};
  buttons[0].click();
  return {ok:true};
}

export async function fillSkuSizes(page, sizes, chart, log) {
  const control = (action, options = {}) => {
    const args = {action, ...options};
    return action === "read" || action === "notes" ? readPage(page, sizeSkuControl, args) : page.evaluate(sizeSkuControl, args);
  };
  async function waitFor(action, options, message, ready = result => result.ok) {
    for (let attempt = 0; attempt < 25; attempt++) {
      const result = await control(action, options);
      if (ready(result)) return result;
      await page.waitForTimeout(150);
    }
    throw new Error(message);
  }
  let state = await waitFor("read", {}, "未找到尺码大小规格");
  for (const size of sizes) {
    const times = state.sizes.filter(value => value === size).length;
    if (times > 1) throw new Error(`商品规格中存在重复尺码 ${size}`);
    if (times === 1) continue;

    const group = /^\d+$/.test(size) ? "欧码" : /^(?:[A-Z]|X[SL]|[2-9]X[SL]|X{2,5}[SL]|均码)$/.test(size) ? "中国码" : "";
    if (!group) throw new Error(`无法确定商品规格尺码 ${size} 的分类`);
    const options = {size, group};
    await waitFor("open", options, `找不到添加 ${size} 的空白尺码输入框`);
    await page.keyboard.type(size);
    await waitFor("select", options, `未找到精确尺码选项 ${group}/${size}`);
    await waitFor("confirm", options, `未确认尺码选项 ${group}/${size}`);
    state = await waitFor("read", {}, `确认后未读到尺码 ${size}`,
      result => result.ok && result.sizes.filter(value => value === size).length === 1);
    log("尺码规格已补齐", `${group}/${size}`);
  }
  const expected = sizes.filter(size => chart[size]?.note);
  const readNotes = result => result.ok && expected.every(size => result.notes[size] === chart[size].note);
  await waitFor("notes", {chart}, "尺码备注填写未完成", readNotes);
  const verified = await waitFor("read", {chart}, "尺码备注回读未确认", readNotes);
  log("尺码备注完成", `${expected.length} 项已核对`);
  return verified.notes;
}
import {readPage} from "./page_recovery.mjs";

