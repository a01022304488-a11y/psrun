import {dispatchOnce, readPage} from "./page_recovery.mjs";

// Runs in the page to keep dropdown options bound to one attribute control.
export function attributeControl({field, action, expected = ""}) {
  const visible = el => el.getClientRects().length > 0 && !el.closest('[aria-hidden="true"], .ecom-g-select-dropdown-hidden');
  const clean = value => String(value ?? "").replace(/\s+/g, "");
  const recommendationSuffix = /(?:\s+(?:系统|AI)\s*推荐|[（(](?:系统|AI)\s*推荐[）)])$/i;
  const labelOf = text => text.replace(recommendationSuffix, "").trim();
  const root = [...document.querySelectorAll("[attr-field-id]")].find(el => el.getAttribute("attr-field-id") === field && visible(el));
  if (!root) return {miss:true};
  const select = root.querySelector(".ecom-g-select");
  const input = select?.querySelector("input");
  if (action === "read") {
    const selected = [...(select?.querySelectorAll(".ecom-g-select-selection-item") || [])]
      .map(el => labelOf((el.innerText || "").trim()).split("\n")[0].trim()).filter(Boolean).join("、");
    return {cur:selected || (!select ? root.querySelector("input")?.value : "") || "", sel:!!select,
      tree:!!root.querySelector(".ecom-g-select-tree-select, [class*=multiSelect], [class*=tree-select]"),
      special:!!root.querySelector("[class*=composition]"), hasInput:!!root.querySelector("input")};
  }
  if (!input || input.disabled) return {ok:false};
  const isFocused = document.activeElement === input;
  const expanded = input.getAttribute("aria-expanded");
  if (action === "open") {
    input.scrollIntoView({block:"center", inline:"nearest"});
    input.focus();
    if (expanded !== "true" && !select.classList.contains("ecom-g-select-open")) input.click();
    return {ok:document.activeElement === input, searchable:!input.readOnly, query:input.value || ""};
  }
  if (action === "focus") return {ok:isFocused};
  if (!isFocused || (expanded === "false" && !select.classList.contains("ecom-g-select-open"))) return {};
  if (action === "recommendation" && input.value) return {};

  const ids = [input.getAttribute("aria-controls"), input.getAttribute("aria-owns")].filter(Boolean)
    .flatMap(value => value.split(/\s+/));
  const linked = [...new Set(ids.map(id => document.getElementById(id)?.closest(".ecom-g-select-dropdown")).filter(Boolean))];
  const shown = (linked.length ? linked : [...document.querySelectorAll(".ecom-g-select-dropdown")]).filter(visible);
  if (shown.length !== 1 || shown[0].querySelector('[aria-busy="true"], .ecom-g-spin-spinning')) return {};
  const options = [...shown[0].querySelectorAll(".ecom-g-select-item-option")].filter(el =>
    visible(el) && el.getAttribute("aria-disabled") !== "true" && !el.classList.contains("ecom-g-select-item-option-disabled"))
    .map(el => {
      const text = (el.innerText || "").trim();
      return {el, label:labelOf(text), recommended:recommendationSuffix.test(text)};
    }).filter(option => option.label);
  const target = clean(expected);
  const candidates = action === "recommendation"
    ? options.filter(option => option.recommended)
    : options.filter(option => target && clean(option.label) === target);
  if (candidates.length !== 1) return {};
  const [{el, label}] = candidates;
  el.scrollIntoView({block:"nearest", inline:"nearest"});
  const rect = el.getBoundingClientRect();
  const x = Math.round(rect.left + rect.width / 2);
  const y = Math.round(rect.top + rect.height / 2);
  if (!el.contains(document.elementFromPoint(x, y))) return {};
  return {label, x, y};
}

export async function chooseAttribute(page, field, expected, currentValue) {
  const control = (action, extra = {}) => readPage(page, attributeControl, {field, action, ...extra});
  const candidates = [...new Set([expected, expected.slice(0, 2), expected.slice(0, 1)])].filter(Boolean);
  const normalize = value => String(value ?? "").replace(/\s+/g, "");
  if (!normalize(expected)) return null;
  if (normalize(currentValue) === normalize(expected)) return {value:currentValue, source:"matched"};

  const close = async () => {
    if ((await control("focus")).ok) await page.keyboard.press("Escape");
  };
  async function pick(option, source) {
    await dispatchOnce(page, () => page.mouse.click(option.x, option.y));
    for (let attempt = 0; attempt < 18; attempt++) {
      const current = await control("read");
      if (normalize(current.cur) === normalize(option.label)) return {value:current.cur, source};
      await page.waitForTimeout(120);
    }
    return null;
  }
  for (const query of candidates) {
    const opened = await control("open");
    if (!opened.ok) return null;
    const displayed = await control("option", {expected});
    if (displayed.label) return pick(displayed, "table");
    if (opened.searchable) {
      if (!(await control("focus")).ok) return null;
      await page.keyboard.press("Control+A");
      await page.keyboard.type(query, {delay:25});
    }
    for (let attempt = 0; attempt < 18; attempt++) {
      const option = await control("option", {expected});
      if (option.label) return pick(option, "table");
      await page.waitForTimeout(120);
    }
    await close();
    if (!opened.searchable) break;
  }

  const {cur} = await control("read");
  if (cur) return {value:cur, source:"prefilled"};
  const opened = await control("open");
  if (!opened.ok) return null;
  if (opened.searchable && opened.query) {
    if (!(await control("focus")).ok) return null;
    await page.keyboard.press("Control+A");
    await page.keyboard.press("Backspace");
  }
  for (let attempt = 0; attempt < 18; attempt++) {
    const option = await control("recommendation");
    if (option.label) return pick(option, "recommended");
    await page.waitForTimeout(120);
  }
  await close();
  return null;
}

