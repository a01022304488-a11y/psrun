import {dispatchOnce} from "./page_recovery.mjs";

export function topShortTitle(title, category) {
  const text = String(title || "").replace(/\s+/g, "");
  const leaf = category.split(/[>＞›]/).at(-1).trim();
  let name = leaf;
  if (/针织衫|毛衣/.test(leaf)) {
    name = text.includes("开衫") ? "针织开衫" : text.includes("毛衣") ? "针织毛衣" : "针织衫";
  } else if (leaf.includes("/")) {
    const names = leaf.split("/").map(value => value.trim());
    name = names.find(value => text.includes(value)) || names[0];
  }
  const modifiers = [
    ["秋冬"],
    ["加绒加厚", "加绒", "加厚", "厚款"],
    ["宽松", "修身"],
    ["立领", "翻领", "圆领", "连帽"],
  ].map(group => group.find(word => text.includes(word)) || "");
  let details = "";
  for (const modifier of modifiers) {
    if (details.length + modifier.length + name.length <= 12) details += modifier;
  }
  const short = details + name;
  return short.length >= 6 ? short : "男士日常" + short;
}

export function titleConflictsWithGarment(title, top) {
  const upper = /上衣|毛衣|针织衫|羊绒衫|羊毛衫|开衫|卫衣|绒衫|帽衫|衬衫|衬衣|夹克|冲锋衣|羽绒服|棉服|棉衣|T恤|POLO衫/i.test(title);
  const pants = /裤/.test(title);
  return upper !== pants && upper !== top;
}

// Runs inside the materials page. Douyin groups related categories in slash-separated leaves.
export function topCategoryControl({category, aliases = [], action, expectedPath = ""}) {
  const text = el => (el?.innerText || el?.textContent || "").trim();
  const visible = el => el.getClientRects().length > 0 && !el.closest('[aria-hidden="true"]');
  const active = el => visible(el) && !el.disabled && el.getAttribute("aria-disabled") !== "true";
  const key = value => value.replace(/\s+/g, "").toLowerCase();
  const pathKey = value => key(value).replace(/[＞›]/g, ">");
  const leaves = name => name.split(/[/／]/).filter(Boolean);
  const leafOf = name => pathKey(name).split(">").at(-1);
  const registered = pathKey(category || "").replace(/[／]/g,"/");
  const registeredLeaf = leafOf(registered);
  const primary = leaves(registeredLeaf);
  const broad = /^(?:衣|裤|衫|上衣|下装|外套|长裤|裤装|服装)$/;
  const expected = new Set([...primary,...aliases.flatMap(name => leaves(leafOf(name)))]
    .filter(name => primary.includes(name) || !broad.test(name)));
  const categoryPath = (value, allowAbbreviation) => {
    const parts = pathKey(value).replace(/^商品类目[:：]?/, "").split(">");
    if (parts[0] !== "服装" || parts.length < 3) return null;
    if (parts.some(part => /^(?:女装|童装|童装\/婴儿装|婴儿装)$/.test(part) && !registered.split(">").includes(part))) return null;
    if (!allowAbbreviation && /^(?:\.{3}|…+)$/.test(parts[1])) return null;
    return parts;
  };
  const categoryRank = (path, allowAbbreviation = false) => {
    const parts = categoryPath(path, allowAbbreviation);
    if (!parts) return 0;
    const leaf = parts.at(-1);
    const names = leaves(leaf);
    if (parts.join(">") === registered) return 60;
    const preference = parts[1] === (registered.split(">")[1] || "男装") ? 2 : 0;
    if (leaf === registeredLeaf) return 50 + preference;
    if (names.some(name => primary.includes(name))) return 40 + preference;
    if (names.some(name => expected.has(name))) return 30 + preference;
    const close = names.some(name => [...expected].some(term => !broad.test(term) &&
      (name.endsWith(term) || (term.length >= 3 && name.includes(term.slice(0,-1)) && name.endsWith(term.at(-1))))));
    return close ? 20 + preference : 0;
  };
  const candidates = (root, selector, predicate) => [...root.querySelectorAll(selector)]
    .filter(el => active(el) && predicate(text(el)));
  const leafNodes = nodes => [...new Set(nodes)].filter(el => !nodes.some(child => child !== el && el.contains(child)));
  const breadcrumbs = root => leafNodes(candidates(root, "button,[role=button],li,div,span",
    value => value.length < 100 && categoryPath(value, false)));
  const dialogs = leafNodes([...document.querySelectorAll('[role="dialog"], .ecom-g-modal')].filter(visible));
  const locate = el => {
    el.scrollIntoView({block:"center", inline:"nearest", behavior:"instant"});
    const rect = el.getBoundingClientRect();
    const x = Math.round(rect.left + rect.width / 2);
    const y = Math.round(rect.top + rect.height / 2);
    if (el.contains(document.elementFromPoint(x,y))) return {ok:true,x,y};
    if (el.matches('button,a[href]') && active(el)) {
      el.focus({preventScroll:true});
      if (document.activeElement === el) return {ok:true, keyboard:true};
    }
    return {};
  };
  const selectedMarker = el => {
    for (let node = el, depth = 0; depth < 3 && node && node !== document.body; node = node.parentElement, depth++) {
      if (pathKey(text(node)) !== pathKey(text(el))) break;
      if (["aria-selected","aria-pressed","aria-checked","data-selected","data-checked"]
        .some(attr => node.getAttribute(attr) === "true") || node.getAttribute("data-state") === "checked" ||
        [...node.classList].some(name => /(?:^|[_-])(?:selected|checked|active|checkMark|isSelected|categorySelected)(?:$|[_-])/i.test(name)) ||
            node.querySelector('svg[data-icon="check"],[class*="selectedIcon"],[class*="checkIcon"]')) return true;
    }
    return false;
  };
  const pick = (paths, allowAbbreviation = false) => {
    const ranks = paths.filter(el => !expectedPath || pathKey(text(el)) === pathKey(expectedPath))
      .map(el => ({el, rank:categoryRank(text(el), allowAbbreviation)}));
    const highest = Math.max(0, ...ranks.map(option => option.rank));
    const matches = ranks.filter(option => highest && option.rank === highest);
    const first = matches[0]?.el;
    if (!first || matches.some(({el}) => el !== first && pathKey(text(el)) === pathKey(text(first)))) return null;
    return first;
  };
  if (["read","recommend","more"].includes(action)) {
    if (dialogs.length) return {};
    const labels = leafNodes(candidates(document, "div,span,label,h2,h3",
      value => /^\*?商品类目[:：]?$/.test(key(value))));
    let recommended = [];
    if (labels.length === 1) {
      let root = labels[0].parentElement;
      for (let depth = 0; root && root !== document.body && depth < 6; depth++, root = root.parentElement) {
        recommended = breadcrumbs(root);
        if (recommended.length) break;
      }
    }
    const paths = recommended.length ? recommended : breadcrumbs(document);
    const links = leafNodes(candidates(document, "button,a,[role=button],span,div",
      value => /^更多推荐$/.test(key(value))));
    if (action === "more") {
      if (links.length !== 1) return {};
      return locate(links[0].closest("button,a,[role=button]") || links[0]);
    }
    const selected = paths.filter(selectedMarker);
    const current = selected.length === 1 ? selected[0] : paths.length === 1 ? paths[0] : null;
    const path = current ? text(current) : "";
    const candidate = pick(paths);
    const rank = categoryRank(path);
    const status = {path, ok:expectedPath ? !!rank && pathKey(path) === pathKey(expectedPath) :
      rank >= (registered.includes(">") ? 60 : links.length ? 40 : 30), candidate:candidate ? text(candidate) : "", more:links.length === 1,
      choices:paths.map(text)};
    if (action === "recommend") {
      if (!candidate) return {};
      return {...locate(candidate.closest('[data-category-recommend-list] > div,button,[role="button"],label') ||
        candidate), path:text(candidate)};
    }
    return status;
  }
  if (action === "open") {
    const buttons = leafNodes(candidates(document, "button,a,[role=button],span",
      value => value === "手动选择类目"));
    if (buttons.length !== 1 || dialogs.length) return {};
    return locate(buttons[0].closest("button,a,[role=button]") || buttons[0]);
  }
  if (dialogs.length !== 1) return {};
  const [dialog] = dialogs;
  if (action === "search") {
    const inputs = [...dialog.querySelectorAll("input")].filter(el =>
      active(el) && !el.readOnly && /搜索|查找/.test(el.placeholder));
    if (inputs.length !== 1) return {};
    inputs[0].focus();
    return {ok:document.activeElement === inputs[0]};
  }
  if (action === "choose") {
    const paths = leafNodes(candidates(dialog, "button,[role=option],li,div,span",
      value => value.length < 100 && categoryRank(value, true)));
    const best = pick(paths,true);
    return best ? locate(best) : {};
  }
  if (action === "confirm") {
    const buttons = candidates(dialog, "button,[role=button]", value => value === "确认");
    if (buttons.length !== 1) return {};
    return locate(buttons[0]);
  }
  return {};
}

export async function chooseGarmentCategory(page, category, aliases, log, pants = false) {
  const kind = pants ? "裤装" : "上衣";
  const inspect = (action, expectedPath = "") => page.read(topCategoryControl, {category, aliases, action, expectedPath});
  const click = async (action, expectedPath = "") => {
    const state = await inspect(action, expectedPath);
    if (Number.isFinite(state.x)) await dispatchOnce(page, () => page.mouse.click(state.x, state.y));
    else if (state.keyboard) await dispatchOnce(page, () => page.keyboard.press("Enter"));
    return state;
  };
  const wait = async (read, predicate, attempts = 20) => {
    for (let i = 0; i < attempts; i++) {
      const state = await read();
      if (predicate(state)) return state;
      await page.waitForTimeout(500);
    }
    return null;
  };
  const initial = await wait(() => inspect("read"), state => state.choices?.length) || {};
  if (initial.ok) {
    log("已核对推荐" + kind + "类目", initial.path);
    return {path:initial.path, changed:false};
  }
  let available = initial;
  if (initial.more) {
    if (!(await click("more")).ok) throw new Error("抖店「更多推荐」按钮被遮挡或不可点击");
    log("展开抖店更多推荐，按登记类目匹配", category, initial.path || "");
    const choices = JSON.stringify(initial.choices);
    available = await wait(() => inspect("read"), state => state.choices?.length &&
      (!state.more || JSON.stringify(state.choices) !== choices)) || await inspect("read");
  }
  const option = available.candidate;
  if (option && option === available.path) {
    log("抖店当前推荐是最接近登记品名的类目", option);
    return {path:option, changed:false};
  }
  if (option && (await click("recommend", option)).ok) {
    const selected = await wait(() => inspect("read", option), state => state.ok, 12);
    if (!selected) throw new Error(`选择「${option}」后未能核对抖店的类目选中状态`);
    log("已选中并核对登记类目", selected.path);
    return {path:selected.path, changed:true};
  }
  if (!(await click("open")).ok) throw new Error(`抖店未提供与登记品名「${category}」相近的可确认类目，当前推荐为${available.choices?.join("、") || "空"}`);
  let chosen = await wait(() => click("choose"), state => state.ok, 6);
  if (!chosen && (await click("search")).ok) {
    await page.keyboard.press("Control+A");
    await page.keyboard.type(category.split(/[>＞›]/).at(-1).trim().split(/[/／]/)[0]);
    chosen = await wait(() => click("choose"), state => state.ok);
  }
  if (!chosen || !await wait(() => click("confirm"), state => state.ok)) throw new Error(`未能手动确认类目 ${category}`);
  const state = await wait(() => inspect("read"), state => state.ok || (state.path && state.path === state.candidate));
  if (!state) throw new Error(`手动选择后无法回读商品类目 ${category}`);
  log("已核对手动选择的" + kind + "类目", state.path);
  return {path:state.path, changed:true};
}

