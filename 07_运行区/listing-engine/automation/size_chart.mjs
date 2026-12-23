import {sizeChecks} from "./listing_checks.mjs";
import {readPage} from "./page_recovery.mjs";

// Runs inside the edit page. Header positions are only valid in this viewport.
export function sizeChartWindow({mode, chart = {}, rowKeys = {}, left = 0, sizeToAdd, allowAppend = false}) {
  const visible = el => el.getClientRects().length > 0 && !el.closest('[aria-hidden="true"]');
  const clean = value => String(value ?? "").replace(/\s+/g, "").replace(/[（(].*$/, "").replace(/码$/, "");
  const names = {
    身高:/身高/, 体重:/体重/, 腰围:/腰围|^腰$/, 臀围:/臀围|坐围/,
    脚口:/脚口|裤口/, 裤长:/裤长|外长/,
  };
  const fieldName = label => {
    const normalized = clean(label).replace(/^重要[＊*]?/, "").replace(/区间值$/, "");
    return Object.keys(names).find(name => names[name].test(normalized)) || normalized;
  };
  const expectsRange = name => name === "身高" || name === "体重";
  const headerRows = root => [...root.querySelectorAll("thead tr")].filter(visible);
  const isSize = value => /^(?:商品)?尺码(?:大小|名称)?$/.test(String(value || "").replace(/\s+/g, ""));
  const valueInput = 'input:not([type="checkbox"]):not([type="hidden"])';
  const addButtons = root => [...(root.closest('[class*="tableContainer__"]')
    ?.querySelectorAll('button, [role="button"]') || [])].filter(button =>
    visible(button) && (button.innerText || button.textContent || "").trim() === "添加行");
  const marker = "data-codex-size-chart";
  let host = document.querySelector(`[${marker}]`);
  if (!host || !visible(host)) {
    const candidates = [...document.querySelectorAll(".ecom-g-table, table")].filter(visible).filter(root => {
      const hasSizeHeaders = headerRows(root).some(row => {
        const labels = [...row.cells].filter(visible).map(cell => cell.textContent);
        return labels.some(isSize) && labels.some(label => /身高|体重|腰围|裤长|衣长|胸围|肩宽|袖长/.test(label));
      });
      return hasSizeHeaders && ([...root.querySelectorAll(`tbody ${valueInput}`)].some(input =>
        visible(input) && !input.disabled && !input.readOnly) ||
        (root.closest(".ecom-g-table") && addButtons(root).length === 1));
    });
    const tables = [...new Set(candidates.map(root => root.closest(".ecom-g-table") || root.parentElement))];
    if (tables.length !== 1) return {ok:false};
    [host] = tables;
    host.setAttribute(marker, "true");
  }
  const rows = [...host.querySelectorAll("tbody tr")].filter(visible);
  if (mode === "scroll") {
    let container = (rows[0]?.closest("table") || host.querySelector?.("table"))?.parentElement;
    while (container && host.contains(container)) {
      const width = container.clientWidth;
      const limit = container.scrollWidth - width;
      if (width > 0 && limit > 2 && /auto|scroll|overlay|hidden/.test(getComputedStyle(container).overflowX)) {
        const previous = container.scrollLeft;
        container.scrollLeft = Math.min(limit, Math.max(0, left));
        return {ok:true, left:container.scrollLeft, limit, width, moved:Math.abs(container.scrollLeft - previous) > 1};
      }
      if (container === host) break;
      container = container.parentElement;
    }
    return {ok:true, left:0, limit:0, width:0, moved:false};
  }

  const sourceLabels = [...new Set(Object.values(chart).flatMap(row => Object.keys(row.fields)))];
  const requiredColumns = new Set(sourceLabels.map(fieldName));
  const isMeasurement = cell => {
    const name = fieldName(cell.textContent);
    return name && (requiredColumns.has(name) || expectsRange(name) || /区间值/.test(cell.textContent));
  };
  // Keep the real table positions, including any hidden placeholders or colspan cells.
  const indexed = row => {
    let index = 0;
    return [...row.cells].map(cell => {
      const start = index;
      index += cell.colSpan || 1;
      return {cell, start, end:index};
    });
  };
  const headers = headerRows(host).map(row => indexed(row).filter(({cell}) => visible(cell)))
    .filter(columns => columns.some(({cell}) => isMeasurement(cell) || isSize(cell.textContent)));
  if (headers.length !== 1) return {ok:false};
  const [columns] = headers;
  const tableColumns = columns.map(({cell, start}) => ({cell, start, name:fieldName(cell.textContent)}));
  const sizeColumn = columns.find(({cell}) => isSize(cell.textContent));
  const identified = rows.map(row => {
    const cells = indexed(row);
    const findCell = start => cells.find(cell => start >= cell.start && start < cell.end)?.cell;
    const key = row.getAttribute("data-row-key");
    const sizeCell = sizeColumn && findCell(sizeColumn.start);
    const sizeInput = sizeCell?.querySelector(valueInput);
    const label = clean(sizeInput ? sizeInput.value : sizeCell?.textContent);
    const size = sizeCell ? label : (key && Object.hasOwn(rowKeys, key) ? rowKeys[key] : "");
    return {row, findCell, key, size, sizeInput, hasLabel:!!sizeCell};
  });
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  function setInput(input, value) {
    set.call(input, value);
    input.dispatchEvent(new Event("input", {bubbles:true}));
    input.dispatchEvent(new Event("change", {bubbles:true}));
  }
  if (mode === "labels" || mode === "ensure-row") {
    if (!sizeColumn) return {ok:false};
    const sizeRows = identified.filter(({hasLabel, size, sizeInput}) => hasLabel &&
      (size || (sizeInput && visible(sizeInput))));
    const labels = sizeRows.map(entry => entry.size);
    if (mode === "labels") return {ok:true, labels};
    if (!Object.hasOwn(chart, sizeToAdd)) return {ok:true, error:"待补尺码不在源表中"};
    const matches = labels.filter(label => label === sizeToAdd).length;
    if (matches === 1) return {ok:true, action:"present"};
    if (matches > 1) return {ok:true, error:`尺码表中有重复的 ${sizeToAdd} 行`};

    const emptyNames = sizeRows.filter(entry => !entry.size);
    const blank = emptyNames.find(({row, sizeInput}) => sizeInput.isConnected && !sizeInput.disabled &&
      !sizeInput.readOnly && [...row.querySelectorAll(valueInput)].every(i => !i.value.trim()));
    if (blank) {
      blank.sizeInput.focus({preventScroll:true});
      setInput(blank.sizeInput, sizeToAdd);
      blank.sizeInput.blur();
      return {ok:true, action:"named"};
    }
    if (emptyNames.length) return {ok:true, error:"尺码表有无法安全填写的空白行"};
    if (!allowAppend) return {ok:true, error:"没有找到新增的空白行"};
    const add = addButtons(host);
    if (add.length !== 1 || add[0].disabled || add[0].getAttribute("aria-disabled") === "true") {
      return {ok:true, error:"尺码表中的「添加行」按钮不可用"};
    }
    add[0].click();
    return {ok:true, action:"appended"};
  }
  const uniqueColumns = new Map();
  for (const col of tableColumns) {
    if (isMeasurement(col.cell)) uniqueColumns.set(col.name, uniqueColumns.has(col.name) ? null : col);
  }
  const checkboxes = [...uniqueColumns].flatMap(([name, column]) => {
    const box = column?.cell.querySelector('input[type="checkbox"]');
    return box ? [{name, box, range:expectsRange(name)}] : [];
  });
  if (mode === "configure") {
    let toggled = 0;
    for (const {box, range} of checkboxes) {
      if (!box.disabled && box.checked !== range) {
        box.click();
        toggled++;
      }
    }
    return {ok:true, toggled};
  }

  const actual = {};
  const wrongModes = new Set(checkboxes.filter(({box, range}) => box.checked !== range).map(({name}) => name));
  const keys = {};
  for (const {findCell, key, size, hasLabel} of identified) {
    if (!Object.hasOwn(chart, size) || identified.filter(row => row.size === size).length !== 1) continue;
    if (hasLabel && key) keys[key] = size;
    actual[size] = {};
    for (const [label, expected] of Object.entries(chart[size].fields)) {
      const name = fieldName(label);
      const column = uniqueColumns.get(name);
      const cell = column && findCell(column.start);
      if (!cell || !visible(cell) || wrongModes.has(name)) continue;
      const inputs = [...cell.querySelectorAll(valueInput)].filter(visible);
      const fieldCount = expectsRange(name) ? 2 : 1;
      if (inputs.length !== fieldCount || expected.length !== fieldCount) continue;
      actual[size][label] = inputs.map((input, i) => {
        const value = expected[i];
        if (mode === "write" && value !== "" && input.isConnected && !input.disabled && !input.readOnly && input.value !== value) {
          setInput(input, value);
        }
        return input.value;
      });
    }
  }
  // 重复表头仍算已显示，不能把无法定位的单元格当作缺列跳过。
  const available = sourceLabels.filter(label => uniqueColumns.has(fieldName(label)));
  return {ok:true, fields:actual, rowKeys:keys, available, wrongModes:[...wrongModes]};
}

export async function fillSizeChart(page, chart, notes, log, {resuming = false} = {}) {
  for (const [size, {fields}] of Object.entries(chart)) {
    for (const [name, values] of Object.entries(fields)) {
      const range = /身高|体重/.test(name);
      const valid = Array.isArray(values) && values.length === (range ? 2 : 1) &&
        (!range || (values.every(value => /^\d+(?:\.\d+)?$/.test(value)) && Number(values[0]) < Number(values[1])));
      if (!valid) throw new Error(`尺码 ${size} 的${name}需要${range ? "有效区间（下限小于上限）" : "单值"}`);
    }
  }
  const rowKeys = {};
  const call = (mode, extra = {}) => {
    const args = {mode, chart, rowKeys, ...extra};
    return mode === "ensure-row" ? page.evaluate(sizeChartWindow, args) : readPage(page, sizeChartWindow, args);
  };
  async function ready(mode, extra = {}, confirm = () => true, message = "尺码表控件未就绪") {
    for (let attempt = 0; attempt < 30; attempt++) {
      const result = await call(mode, extra);
      if (result.ok && confirm(result)) return result;
      await page.waitForTimeout(150);
    }
    throw new Error(message);
  }
  // 只跳过整次横向扫描都未出现的列。写入时出现过、回读时消失的列仍需校验。
  const displayed = new Set();
  async function scan(write) {
    const fields = {};
    const wrongModes = new Set();
    let views = 0;
    let left = 0;
    for (;;) {
      const position = await call("scroll", {left});
      if (!position.ok) throw new Error("找不到尺码表横向滚动区");
      if (position.moved) await page.waitForTimeout(180);
      if (write && (await ready("configure")).toggled) await page.waitForTimeout(180);
      const result = await ready(write ? "write" : "read");
      Object.assign(rowKeys, result.rowKeys);
      for (const name of result.available) displayed.add(name);
      for (const name of result.wrongModes) wrongModes.add(name);
      for (const [size, values] of Object.entries(result.fields)) {
        fields[size] ??= {};
        for (const [name, value] of Object.entries(values)) {
          if (!Object.hasOwn(fields[size], name)) fields[size][name] = value;
          else if (JSON.stringify(fields[size][name]) !== JSON.stringify(value)) fields[size][name] = null;
        }
      }
      views++;
      if (position.left >= position.limit - 1) return {fields, views, wrongModes};
      const next = Math.min(position.limit, position.left + Math.max(1, Math.floor(position.width * 0.8)));
      if (views >= 60 || next <= left) throw new Error("未能完整横向读取尺码表");
      left = next;
    }
  }
  if ((await ready("scroll")).moved) await page.waitForTimeout(180);
  let {labels} = await ready("labels");
  for (const size of Object.keys(chart)) {
    const matches = labels.filter(label => label === size).length;
    if (matches > 1) throw new Error(`尺码表中有重复的 ${size} 行`);
    if (matches === 1) continue;
    // A timed-out 添加行 click could already have been accepted. Only reuse a blank row on recovery.
    let result = await ready("ensure-row", {sizeToAdd:size, allowAppend:!resuming});
    if (result.action === "appended") {
      const previousCount = labels.length;
      await ready("labels", {}, state => state.labels.length === previousCount + 1 && state.labels.includes(""),
        `点击添加行后未确认 ${size} 的空白行`);
      result = await ready("ensure-row", {sizeToAdd:size});
    }
    if (result.error) throw new Error(`补充尺码 ${size} 失败：${result.error}`);
    ({labels} = await ready("labels", {}, state => state.labels.filter(label => label === size).length === 1,
      `补充尺码 ${size} 后回读未确认`));
    log("尺码表已补行", size);
  }
  let checked;
  let received;
  const expected = new Set(Object.values(chart).flatMap(row => Object.keys(row.fields)));
  for (let attempt = 0; attempt < 3; attempt++) {
    await scan(true);
    await page.waitForTimeout(250);
    received = await scan(false);
    checked = sizeChecks(chart, {notes, fields:received.fields}, displayed);
    if (!checked.errors.length && !received.wrongModes.size) break;
  }
  if ((await call("scroll")).moved) await page.waitForTimeout(180);
  ({labels} = await ready("labels"));
  const missingRows = Object.keys(chart).filter(size => labels.filter(label => label === size).length !== 1);
  if (missingRows.length) throw new Error(`尺码行回读不符：${missingRows.join("、")}`);
  log("尺码表横向扫描", `${received.views} 个视口`);
  const skipped = [...expected].filter(name => !displayed.has(name));
  if (skipped.length) log("尺码表跳过抖店未显示的列", skipped.join("、"));
  if (received.wrongModes.size) throw new Error(`尺码表区间开关回读不符：${[...received.wrongModes].join("、")}`);
  if (checked.errors.length) {
    throw new Error(`尺码回读不符 ${checked.errors.length} 项：${checked.errors.join("、")}`);
  }
  return checked;
}
