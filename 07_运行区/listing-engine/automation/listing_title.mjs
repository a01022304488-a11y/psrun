import {dispatchOnce} from "./page_recovery.mjs";
import {titleConflictsWithGarment} from "./top_category.mjs";

const normalize = value => String(value || "").replace(/\s+/g,"").toLowerCase();
const titleLength = value => [...String(value || "")].reduce((count, char) => count + (/[^\x00-\x7f]/.test(char) ? 2 : 1),0);
export const validTitle = value => titleLength(value) >= 16 && titleLength(value) <= 60;

export function listingTitleRank(value, {category, aliases = [], path, top}) {
  if (!validTitle(value) || titleConflictsWithGarment(value,top)) return 0;
  const terms = name => normalize(name).split(/[>＞›]/).at(-1).split(/[/／]/).filter(Boolean);
  const leaf = terms(path);
  const primary = terms(category);
  const broad = /^(?:上衣|下装|外套|长裤|裤装|服装)$/;
  const text = normalize(value);
  const match = list => Math.max(0,...list.filter(term => text.includes(term)).map(term => term.length));
  const actual = match(leaf.filter(term => !broad.test(term) || primary.includes(term)));
  const registered = match(primary);
  if (actual) return 100 + actual + registered;
  if (registered) return 30 + registered;
  return match(aliases.flatMap(terms).filter(term => !broad.test(term)));
}

// Runs in the materials page, scoped to the AI title control and its suggestion panel.
export function titleControl({action = "read", value = ""} = {}) {
  const visible = el => el.getClientRects().length && !el.closest('[aria-hidden="true"]');
  const text = el => (el?.innerText || el?.textContent || "").replace(/\s+/g," ").trim();
  const leaf = nodes => nodes.filter(el => !nodes.some(other => other !== el && el.contains(other)));
  const find = (root, expression) => leaf([...root.querySelectorAll("button,[role=button],div,span,p,a")].filter(el =>
    visible(el) && !el.disabled && el.getAttribute("aria-disabled") !== "true" && expression.test(text(el))));
  const field = [...document.querySelectorAll("input,textarea")].filter(el => visible(el) && el.type !== "file" &&
    /2-60|15-60|8-30|标题/.test(el.placeholder || ""));
  if (field.length !== 1) return {};
  const [input] = field;
  const fieldRoot = input.closest('[attr-field-id="商品标题"],[class*="style_title__"]');
  const title = input.value;
  if (action === "set") {
    if (title === value) return {title};
    const proto = input.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto,"value").set.call(input,value);
    input.dispatchEvent(new Event("input",{bubbles:true}));
    input.dispatchEvent(new Event("change",{bubbles:true}));
    input.blur();
    return {title:input.value};
  }
  const locate = el => {
    const target = el.closest("button,[role=button],a") || el;
    target.scrollIntoView({block:"center",inline:"nearest",behavior:"instant"});
    const r = target.getBoundingClientRect();
    const x = Math.round((Math.max(r.left,0) + Math.min(r.right,innerWidth)) / 2);
    const y = Math.round((Math.max(r.top,0) + Math.min(r.bottom,innerHeight)) / 2);
    return target.contains(document.elementFromPoint(x,y)) ? {x,y} : {};
  };
  let ai = fieldRoot ? find(fieldRoot,/^(?:✦\s*)?AI\s*推荐$/i) : [];
  for (let root = input.parentElement, depth = 0; root && depth < 6 && !ai.length; root = root.parentElement, depth++) {
    ai = find(root,/^(?:✦\s*)?AI\s*推荐$/i);
  }
  const control = ai.length === 1 ? ai[0] : null;
  const inlineLists = [...(fieldRoot?.querySelectorAll('[class*="candidateList__"]') || [])].filter(visible);
  const dropdownClass = input.getAttribute("dropdownclassname");
  const portals = dropdownClass ? [...document.getElementsByClassName(dropdownClass)].filter(visible) : [];
  const liveMenu = portals.length === 1 ? portals[0] : null;
  const wrappers = [...document.querySelectorAll('.ecom-g-dropdown,[role="listbox"],[class*="aiGenerateDropdown"]')]
    .filter(el => visible(el) && /重新生成|换一批/.test(text(el)));
  const popup = liveMenu || (wrappers.length === 1 ? wrappers[0] : null);
  if (action === "open" || action === "openInPage") {
    if (popup) return {opened:true};
    if (!control || control.matches('[class*="candidateLabel__"]')) return {};
    const button = control.closest('[class*="aiGenerateButton__"],button,[role=button]') || control;
    if (action === "openInPage") {
      button.click();
      return {opened:true};
    }
    return locate(button);
  }
  const scope = popup || (inlineLists.length === 1 ? inlineLists[0] : null);
  const candidates = scope ? [...scope.querySelectorAll('div,span,p,button,[role=option]')] : [];
  const suggestions = candidates.filter(el => {
    if (!visible(el) || el.children.length > 1) return false;
    const label = text(el);
    const units = [...label].reduce((count, char) => count + (/[^\x00-\x7f]/.test(char) ? 2 : 1),0);
    if (units < 16 || units > 60 || !/[\u4e00-\u9fa5]{6}/.test(label) ||
        /AI\s*推荐|换一批|重新生成|商品标题|商品类目|请选择|补充|查看|上传|[>＞›]/.test(label)) return false;
    return true;
  });
  const refreshLabel = /^(?:AI\s*)?(?:重新生成|换一批)$/i;
  const inlineRefresh = fieldRoot ? find(fieldRoot,refreshLabel) : [];
  const refresh = popup ? find(popup,refreshLabel) : inlineRefresh;
  if (action === "refresh") return refresh.length === 1 ? locate(refresh[0]) : {};
  const items = leaf(suggestions);
  if (action === "choose") {
    const matches = items.filter(el => text(el) === value);
    return matches.length === 1 ? locate(matches[0]) : {};
  }
  return {title, items:[...new Set(items.map(text))], canRefresh:refresh.length === 1, opened:!!popup};
}

export async function recommendListingTitle(page, log, {fresh = false, previous = [], accept = validTitle, rank = () => 0} = {}) {
  const inspect = (action = "read", value) => page.read(titleControl,{action,value});
  const press = async (action,value) => {
    const target = await inspect(action,value);
    if (target.opened) return true;
    if (!Number.isFinite(target.x)) return false;
    const confirmed = await dispatchOnce(page, () => page.mouse.click(target.x,target.y));
    if (!confirmed && action === "open") return !!(await inspect("openInPage")).opened;
    return true;
  };
  const shown = await inspect();
  if ((fresh || !shown.items?.length) && !shown.opened && !await press("open") &&
      !(await inspect("openInPage")).opened && (!fresh || !shown.items?.length)) {
    const current = await inspect();
    if (!fresh && accept(current.title)) return {title:current.title, items:[]};
    throw new Error("未找到商品标题的「AI 推荐」入口");
  }
  const old = [...new Set([...previous,...(fresh ? shown.items || [] : [])])];
  let refreshed = false;
  for (let attempt = 0; attempt < 36; attempt++) {
    const state = await inspect();
    const items = state.items || [];
    const candidate = items.filter(text => (!fresh || (!old.includes(text) && text !== shown.title)) && accept(text))
      .sort((a,b) => rank(b)-rank(a))[0];
    if (fresh && !candidate && !refreshed && state.canRefresh) {
      for (const item of items) if (!old.includes(item)) old.push(item);
      if (!await press("refresh")) throw new Error("切换类目后未能重新生成 AI 标题");
      refreshed = true;
      continue;
    }
    if (candidate) {
      if (!await press("choose",candidate)) throw new Error("AI 标题候选已改变，未能确认选择");
      for (let check = 0; check < 8; check++) {
        const current = await inspect();
        if (current.title === candidate) {
          log(fresh ? "类目切换后已回读新 AI 标题" : "已回读 AI 推荐标题",candidate);
          return {title:candidate,items};
        }
        await page.waitForTimeout(250);
      }
      throw new Error("已选 AI 标题，标题框尚未回读相同内容");
    }
    await page.waitForTimeout(500);
  }
  const state = await inspect();
  if (!fresh && accept(state.title)) return {title:state.title, items:state.items || []};
  throw new Error("抖店尚未生成与选中类目相符的新标题");
}

export async function setListingTitle(page,value) {
  const state = await page.read(titleControl,{action:"set",value});
  if (state.title !== value || !validTitle(value)) throw new Error("商品标题未通过回读或长度校验");
  return {title:state.title,items:[]};
}
