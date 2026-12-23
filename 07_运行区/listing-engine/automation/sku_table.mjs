// One call handles the rows the virtual table has currently mounted.
export async function skuViewport({expected, write = false, scrollTo, guard}) {
  const visible = el => el.getClientRects().length > 0 && !el.closest('[aria-hidden="true"]');
  const codeSelector = 'input[placeholder="请输入erp编码"]';
  const scopes = [...document.querySelectorAll(".ecom-g-table-tbody-virtual-holder")].filter(visible)
    .map(holder => ({holder, scope:holder.closest(".ecom-g-table") || holder})).filter(({scope}) => scope.querySelector(codeSelector));
  if (scopes.length !== 1) return {ok:false, rows:[], written:0, duplicate:[]};
  const [{holder, scope}] = scopes;
  if (scrollTo !== undefined) {
    holder.scrollTop = scrollTo;
    return {ok:true};
  }
  const top = Math.round(holder.scrollTop);
  const bounds = holder.getBoundingClientRect?.();
  const height = Math.round(holder.clientHeight || bounds?.height || 0);
  const maxTop = Math.max(0, Math.round((holder.scrollHeight || height) - height));
  const headers = [...scope.querySelectorAll('th,[role="columnheader"]')].filter(visible);
  const findColumn = pattern => {
    const positions = new Set(headers.filter(cell => pattern.test((cell.innerText || cell.textContent || "")
      .replace(/^[\s*＊]+/, "").trim())).map(cell => {
      const siblings = [...cell.parentElement.children].filter(sibling => sibling.matches('th,[role="columnheader"]'));
      return siblings.slice(0, siblings.indexOf(cell)).reduce((index, sibling) => index + (sibling.colSpan || 1), 0);
    }));
    return positions.size === 1 ? [...positions][0] : null;
  };
  const sizeColumn = findColumn(/^(?:尺码大小|尺码)$/);
  const priceColumn = findColumn(/^(?:商品价格|销售价格|售价|价格)(?:\s*[（(]元[）)])?$/);
  if (sizeColumn === null || priceColumn === null) {
    return {ok:false, rows:[], written:0, duplicate:[], reason:"未找到唯一的尺码和价格表头"};
  }
  const priceFields = ["price", "stock", "code"];
  const codeOf = (color, size) => `${color}-${size}`;
  function listRows() {
    const colors = [...scope.querySelectorAll('[class*="specName__"]')].filter(visible).map(el => ({
      name:(el.textContent || "").trim(), rect:el.getBoundingClientRect(),
    })).filter(({name, rect}) => name && rect.width > 0 && rect.x < 700);
    return [...scope.querySelectorAll("tr, .ecom-g-table-row")].filter(row => visible(row) && row.querySelector(codeSelector)).map(row => {
      const rect = row.getBoundingClientRect();
      const cy = rect.top + rect.height / 2;
      const hits = [...new Set(colors.filter(({rect}) => cy >= rect.top - 2 && cy <= rect.bottom + 2).map(color => color.name))];
      const cells = row.cells || [...row.querySelectorAll(':scope > .ecom-g-table-cell, :scope > [role="cell"]')];
      const color = hits.length === 1 ? hits[0] : "";
      const size = (cells[sizeColumn]?.innerText || "").trim().split(/[\s（(]/, 1)[0].replace(/码$/, "");
      const priceInputs = [...(cells[priceColumn]?.querySelectorAll('input:not([type="file"]):not([type="hidden"])') || [])];
      const inputs = {
        price:priceInputs.length === 1 ? priceInputs[0] : null, stock:row.querySelector('input[placeholder="请输入库存"]'),
        code:row.querySelector(codeSelector),
      };
      // Ignore offscreen overscan rows whose merged color labels may not be mounted yet.
      const inView = !bounds || (cy >= bounds.top && cy < bounds.top + height);
      const id = row.getAttribute?.("data-row-key") || row.getAttribute?.("aria-rowindex") || "";
      return {color, size, inputs, inView, id, y:Math.round(cy - (bounds?.top || 0) + top)};
    }).filter(row => row.inView);
  }
  const rendered = listRows();
  const occurrences = new Map();
  for (const {color, size} of rendered) {
    if (!color || !size) continue;
    const key = codeOf(color, size);
    occurrences.set(key, (occurrences.get(key) || 0) + 1);
  }
  const duplicate = [...occurrences].filter(([, count]) => count > 1).map(([key]) => key);
  const rows = rendered.map(({color, size, inputs, id, y}) => ({color, size, id, y,
    price:inputs.price?.value || "", stock:inputs.stock?.value || "", code:inputs.code?.value || ""}));
  let written = 0;
  if (write) {
    // The virtual table can recycle a row between the stable read and the mutation.
    if (guard && (guard.top !== top || guard.rows.length !== rows.length ||
        rows.some((row, index) => Object.keys(row).some(key => row[key] !== guard.rows[index][key])))) {
      return {ok:false, written:0, stale:true};
    }
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    for (const row of rows) {
      if (!row.color || !row.size || Math.round(holder.scrollTop) !== top) continue;
      const key = codeOf(row.color, row.size);
      const data = Object.hasOwn(expected, key) && expected[key];
      if (!data || data.color !== row.color || data.size !== row.size || occurrences.get(key) !== 1) continue;
      for (const field of priceFields) {
        const value = String(data[field]);
        if (row[field] === value || Math.round(holder.scrollTop) !== top) continue;
        const current = listRows().filter(match => match.color === data.color && match.size === data.size);
        if (current.length !== 1 || current[0].id !== row.id || current[0].y !== row.y ||
            new Set(Object.values(current[0].inputs)).size !== 3 ||
            Object.values(current[0].inputs).some(input => !input?.isConnected)) continue;
        const input = current[0].inputs[field];
        if (input.disabled || input.readOnly || input.value === value || input.value !== row[field]) continue;
        set.call(input, value);
        input.dispatchEvent(new Event("input", {bubbles:true}));
        input.dispatchEvent(new Event("change", {bubbles:true}));
        input.dispatchEvent(new FocusEvent("focusout", {bubbles:true}));
        await Promise.resolve();
        if (input.isConnected && input.value === value) written++;
      }
    }
  }
  return {ok:rows.length > 0, top, height, maxTop, rows, written, duplicate};
}

// These functions run in Node. Only skuViewport is serialized into the browser.
async function stableWindow(viewport, wait, target) {
  if (!(await viewport({scrollTo:target})).ok) return null;
  let last;
  for (let i = 0; i < 16; i++) {
    await wait(125);
    const batch = await viewport();
    if (!batch.ok || !batch.height || !batch.rows.length ||
        Math.abs(batch.top - Math.min(target, batch.maxTop)) > 1) {
      last = undefined;
      continue;
    }
    const snapshot = JSON.stringify([batch.top, batch.height, batch.maxTop, batch.rows]);
    if (snapshot === last) return batch;
    last = snapshot;
  }
  return null;
}

export async function scanSkuTable({expected, count, viewport, wait, log}) {
  const entries = Object.entries(expected);
  const matches = (row, data) => row.price === String(data.price) &&
    row.stock === String(data.stock) && row.code === data.code;
  async function scan(write) {
    const found = new Map();
    const duplicates = new Set();
    const identities = new Map();
    let previous = new Set();
    let target = 0, wrote = 0, attempted = false, complete = false, uncertain = false;

    // Overlap adjacent views so that edge rows are covered. Even a small window
    // can inspect long listings, without relying on a fixed 25-scroll limit.
    for (let round = 0; round < Math.max(25, count * 2 + 2); round++) {
      const batch = await stableWindow(viewport, wait, target);
      if (!batch) break;
      const keys = new Set();
      let needsWrite = false;
      for (const key of batch.duplicate) duplicates.add(key);
      for (const row of batch.rows) {
        const key = row.color + "-" + row.size;
        const data = expected[key];
        if (!row.color || !row.size || !data || data.color !== row.color || data.size !== row.size) {
          uncertain = true;
          log("  SKU 未匹配行", key);
          continue;
        }
        // Repeated keys are normal only for the very same row in the overlap.
        const before = found.get(key);
        if (keys.has(key) || (before && (!previous.has(key) || before.id !== row.id ||
            Math.abs(before.y - row.y) > 3))) duplicates.add(key);
        if (row.id && identities.has(row.id) && identities.get(row.id) !== key) uncertain = true;
        if (row.id) identities.set(row.id, key);
        // A value corrected in the previous view should now match this SKU.
        if (before && !matches(row, before) && !(attempted && matches(row, data))) uncertain = true;
        keys.add(key);
        found.set(key, row);
        if (!matches(row, data)) needsWrite = true;
      }
      if (write && needsWrite && !duplicates.size && !uncertain) {
        attempted = true;
        const result = await viewport({write:true, guard:{top:batch.top, rows:batch.rows}});
        wrote += result.written;
        if (!result.ok) uncertain = true;
      }
      if (write) log("SKU R" + round, "scroll=" + batch.top, "行" + batch.rows.length, "wrote(cum)=" + wrote);
      if (batch.top >= batch.maxTop - 1) { complete = true; break; }
      previous = keys;
      target = Math.min(batch.maxTop, batch.top + Math.max(1, Math.floor(batch.height * 0.65)));
    }
    const missing = [], bad = [];
    for (const [key, data] of entries) {
      const row = found.get(key);
      if (!row) missing.push(key);
      else if (!matches(row, data)) bad.push(key);
    }
    const pass = complete && !uncertain && !duplicates.size && !bad.length && !missing.length &&
      count > 0 && entries.length === count && found.size === count;
    return {pass, attempted, complete, uncertain, found, duplicates, missing, bad};
  }

  let result = await scan(true);
  if (result.attempted || !result.pass) {
    log("SKU 独立回读", result.attempted ? "已尝试修改" : "首轮未能完整确认");
    result = await scan(false);
  } else {
    log("SKU 首轮全量核对一致，未尝试修改");
  }
  if (!result.complete) log("SKU 滚动区未稳定或未扫描到底");
  if (result.uncertain) log("SKU 行标识或重叠区域数值不一致");
  for (const key of result.missing) log("  SKU MISS", key);
  for (const key of result.bad) {
    const data = expected[key];
    log("  SKU BAD", key, JSON.stringify(result.found.get(key)), "exp", data.price, data.stock, data.code);
  }
  if (result.pass) {
    const prices = new Map();
    for (const {color, price} of result.found.values()) {
      if (!prices.has(color)) prices.set(color, new Map());
      const byPrice = prices.get(color);
      byPrice.set(price, (byPrice.get(price) || 0) + 1);
    }
    for (const [color, byPrice] of prices) {
      log("SKU 价格已回读", color, [...byPrice].map(([price, rows]) => `¥${price} × ${rows}`).join("、"));
    }
  }
  log("SKU 校验", "覆盖 " + result.found.size + "/" + count, "| 不符 " + result.bad.length,
    "| 漏 " + result.missing.length, "| 重复 " + result.duplicates.size);
  log(result.pass ? "SKU_ALL_PASS" : "SKU_FAIL");
  return result.pass;
}
