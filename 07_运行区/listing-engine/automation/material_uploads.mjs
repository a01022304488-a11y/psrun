import path from "node:path";
import {dispatchOnce, isPageUnresponsive, readPage} from "./page_recovery.mjs";

class PreviewTimeoutError extends Error {}

// These functions are evaluated in the listing page by the browser SDK.
export function locateMaterialInputs(options) {
  const inputs = [...document.querySelectorAll('input[type="file"]')];
  const candidates = inputs.filter(input => !input.disabled);
  const main = candidates.find(input => (input.accept || "") === "image/*" && input.multiple);
  const detail = candidates.find(input => /\.png/i.test(input.accept || "") && !/csv|xls/i.test(input.accept || "") && input.multiple);
  const extra = candidates.find(input => /csv|xls/i.test(input.accept || ""));
  const found = {main: !!main, detail: !!detail, extra: !!extra};
  const ok = found.main && found.detail && found.extra;
  if (options?.readyOnly) return ok;
  const controls = [["xg-nmain", main], ["xg-ndet", detail], ["xg-nmore", extra]];
  for (const [id, input] of controls) {
    const former = document.getElementById(id);
    if (former && former !== input) former.removeAttribute("id");
    if (input) {
      if (input.id !== id) input.id = id;
      const list = input.closest('[class*="materialUploadList__"], [class*="batchImageUpload__"]');
      if (list) list.setAttribute("data-codex-material-list", id);
    }
  }
  return {...found, ok, count: inputs.length};
}

export function uploadedImagePreviews(request) {
  const {selector, count, waitMs, revealLatest, index, filename} =
    typeof request === "string" ? {selector:request} : request;
  const cardSelector = '[aria-roledescription="sortable"]';
  const single = Number.isInteger(index);
  function findList() {
    const input = document.querySelector(selector);
    // The example cards are outside the uploader's own list.
    let scope = input?.closest('[class*="materialUploadList__"], [class*="batchImageUpload__"]') ||
      document.querySelector(`[data-codex-material-list="${selector.slice(1)}"]`);
    // The main photo chooser can disappear when its list reaches the five-photo limit.
    if (!scope && !input && selector === "#xg-nmain") {
      const lists = [...document.querySelectorAll('[class*="batchImageUpload__"]')].filter(el => el.getClientRects().length);
      if (lists.length === 1) scope = lists[0];
    }
    if (!scope && input) {
      scope = input.parentElement;
      while (scope.parentElement && scope.parentElement !== document.body &&
             scope.parentElement.querySelectorAll('input[type="file"]').length === 1) {
        scope = scope.parentElement;
      }
    }
    return scope;
  }
  function belongsToUploads(img) {
    return !img.closest('[class*="examples__"], [class*="guideExample"]') &&
      ![img.alt, img.title].some(label => /^(?:商品详情|商品主图|详情图|主图)示例$/.test(label || ""));
  }
  function cardFilename(card) {
    return card?.querySelector('button[aria-label^="删除"]')?.getAttribute("aria-label").slice(2).trim();
  }
  function preview(img) {
    if (!img || !img.complete || img.naturalWidth <= 100 || !belongsToUploads(img)) return null;
    const src = img.currentSrc || img.src;
    if (!src || /^(?:blob:|data:|about:)/i.test(src) ||
        img.closest('[class*="uploading" i], [aria-busy="true"]') || !img.getClientRects().length) return null;
    const source = img.src && !/^(?:blob:|data:|about:)/i.test(img.src) ? img.src : src;
    return {src, source, names:[cardFilename(img.closest(cardSelector)), img.alt, img.title, img.src,
      img.closest("[title]")?.title, img.closest("[data-filename]")?.dataset.filename].filter(Boolean)};
  }
  function imageAt(scope) {
    let card = scope.children?.[index];
    if (!card?.matches(cardSelector)) {
      card = scope.querySelector?.(`:scope > :nth-child(${index + 1} of ${cardSelector})`);
    }
    const label = cardFilename(card);
    if (filename && label && label !== filename) {
      // Use the filename if the platform inserted the new thumbnail before older ones.
      // The final pass checks its position.
      const button = scope.querySelector(`button[aria-label="${CSS.escape("删除" + filename)}"]`);
      return button?.closest(cardSelector)?.querySelector("img") || null;
    }
    if (card || scope.querySelector?.(`:scope > ${cardSelector}`)) return card?.querySelector("img") || null;
    return [...scope.querySelectorAll("img")].filter(belongsToUploads)[index] || null;
  }
  let scope = findList();
  function read() {
    if (!scope || scope.isConnected === false) scope = findList();
    if (!scope) return null;
    if (single) {
      const current = preview(imageAt(scope));
      return current ? [current] : [];
    }
    return [...scope.querySelectorAll("img")].map(preview).filter(Boolean);
  }
  const isReady = images => images?.length >= (single ? 1 : count);
  const initial = read();
  if (revealLatest && scope && !isReady(initial)) {
    const next = single ? imageAt(scope) : [...scope.querySelectorAll("img")].filter(belongsToUploads).at(-1);
    next?.scrollIntoView?.({block:"nearest", inline:"nearest"});
  }
  if (!waitMs || isReady(initial)) return initial;

  // Wake on a loaded thumbnail or an upload-list update. The timer also handles
  // a re-render that replaces the entire list while we're observing it.
  return new Promise(resolve => {
    const target = scope || document.body;
    const observer = new MutationObserver(check);
    const interval = setInterval(check, 150);
    const deadline = setTimeout(() => finish(read()), waitMs);
    function finish(images) {
      observer.disconnect();
      target.removeEventListener("load", check, true);
      clearInterval(interval);
      clearTimeout(deadline);
      resolve(images);
    }
    function check() {
      const images = read();
      if (isReady(images)) finish(images);
    }
    target.addEventListener("load", check, true);
    observer.observe(target, {childList:true, subtree:true, attributes:true,
      attributeFilter:["src", "srcset", "class", "aria-busy"]});
  });
}

export function checkImageOrder(previews, files, label, offset = 0) {
  const names = files.map(file => path.basename(file).toLowerCase());
  for (const [index, preview] of previews.entries()) {
    const known = (preview.names || []).map(name => {
      let decoded = name;
      try { decoded = decodeURIComponent(name); } catch {}
      return decoded.trim().split(/[?#]/, 1)[0].split(/[\\/]/).at(-1).toLowerCase();
    }).filter(name => names.includes(name));
    if (known.length && !known.includes(names[index + offset])) {
      throw new Error(`第 ${index + offset + 1} 张${label}的文件顺序与提交顺序不一致`);
    }
  }
}

export function supplementalUploadState({name, names = [name], beforeImages = [], photo = false}) {
  const input = document.getElementById("xg-nmore");
  let scope = input?.closest('[class*="materialUploadList__"]') || input?.closest('[class*="batchImageUpload__"]') ||
    document.querySelector('[data-codex-material-list="xg-nmore"]');
  if (!scope && input) {
    scope = input.parentElement;
    while (scope.parentElement && scope.parentElement !== document.body &&
           scope.parentElement.querySelectorAll('input[type="file"]').length === 1) {
      scope = scope.parentElement;
    }
  }
  if (!scope) return {ok:false, busy:false, missing:true, images:[]};
  const visible = el => el.getClientRects().length > 0 &&
    !el.closest('[aria-hidden="true"],[class*="examples__"],[class*="guideExample"],[class*="exampleCard"]');
  const progress = '[role="progressbar"],[aria-busy="true"],[class*="uploading" i],[class*="uploadLoading"],[class*="item-loading"],[class*="item-processing"]';
  const busy = scope.matches('[aria-busy="true"]') || [...scope.querySelectorAll(progress)].some(visible) ||
    [...scope.querySelectorAll('span,div,p')].some(el => visible(el) && !el.children.length &&
      /上传中|正在上传|处理中|正在处理/.test(el.innerText || el.textContent));
  const errorSelector = '.ecom-g-upload-list-item-error,[class*="item-error"],[class*="item-fail"],[class*="uploadError"]';
  const failed = [...scope.querySelectorAll(errorSelector + ',[role="alert"],span,p,div')].find(el =>
    visible(el) && (el.matches(errorSelector) || (!el.children.length || el.matches('[role="alert"]')) &&
      /上传失败|上传异常|上传超时|格式不支持|不支持此格式|文件过大/.test(el.innerText || el.textContent)));
  if (failed) return {ok:false, busy, error:"抖店提示补充资料上传失败", images:[]};

  // Some file cards split the stem and extension into separate labels, or only show the stem.
  const normalize = value => String(value ?? "").normalize("NFKC").replace(/[\s\u200b]/g, "").toLowerCase();
  const labels = new Set();
  const documents = new Set();
  // Confirmed cards become draggable role=button wrappers after upload. Their
  // filename label and remove button survive replacement of the file input.
  for (const card of scope.querySelectorAll('[class*="materialUploadCard__"]')) {
    if (!visible(card) || card.querySelector('input[type="file"]')) continue;
    const remove = card.querySelector('button[aria-label^="删除"]');
    const name = normalize(remove?.getAttribute("aria-label")?.slice(2));
    if (!name || !name.endsWith(".xlsx")) continue;
    const filename = [...card.querySelectorAll('[aria-label]')].find(el =>
      el !== remove && visible(el) && !el.matches("button") && normalize(el.getAttribute("aria-label")) === name);
    if (!filename) continue;
    labels.add(name);
    documents.add(name);
  }
  for (const el of scope.querySelectorAll('[title],[alt],[data-filename],[data-file-name],[aria-label],[download],a,span,div,li,p')) {
    if (!visible(el) || el.matches("input,button,option") || el.closest('button,[role="button"]')) continue;
    const text = el.innerText ?? el.textContent;
    for (const raw of [el.title, el.getAttribute("alt"), el.getAttribute("data-filename"),
      el.getAttribute("data-file-name"), el.getAttribute("aria-label"), el.getAttribute("download"), text]) {
      if (!raw) continue;
      const label = normalize(raw).replace(/(\.xlsx)(?:\d+(?:\.\d+)?[km]?b)?(?:预览|删除|下载)*$/, "$1");
      labels.add(label);
      if ((raw !== text || !el.children.length) && /^[^/\\…]+\.xlsx$/.test(label) &&
          !label.includes("...") && !label.startsWith(".") && !label.includes("示例")) documents.add(label);
    }
  }
  const matched = names.filter(value => {
    const exact = normalize(value);
    return labels.has(exact) || (/\.xlsx$/.test(exact) && labels.has(exact.slice(0, -5)));
  });
  // An upload can be rendered as an icon-only document. Count completed cards,
  // never the file chooser, help examples, local previews, or nested wrappers.
  const cardSelector = 'li,[role="listitem"],[class*="upload-list-item"],[class*="materialItem" i],[class*="materialUploadCard__"],' +
    '[class*="uploadItem" i],[class*="fileItem" i],[class*="fileCard" i],[data-file-id]';
  const cards = [...scope.querySelectorAll(cardSelector)]
    .filter(el => visible(el) && !el.querySelector('input[type="file"],img[src^="blob:"]') &&
      (el.matches('[class*="item-done"],[class*="item-success"],[data-file-id]') ||
      el.querySelector('[download],[class*="delete" i],[aria-label="删除"],[title="删除"],[class*="excel" i],svg use[href*="excel" i]') ||
      /\.xlsx\b|^XLSX$/i.test(el.textContent.trim())));
  const count = cards.filter(el => !cards.some(child => child !== el && el.contains(child))).length;
  const images = [...scope.querySelectorAll("img")].filter(img =>
    visible(img) && img.complete && img.naturalWidth > 100 &&
    !img.closest('[class*="materialUploadCard__"]')?.querySelector('button[aria-label$=".xlsx" i]') &&
    !/示例/.test(img.alt || img.title || "") && !img.closest('[class*="upload-list-item-uploading"]') &&
    /^https?:/i.test(img.currentSrc || img.src)).map(img => img.currentSrc || img.src);
  const newImage = photo && images.some(src => !beforeImages.includes(src));
  return {ok:!busy && (photo ? newImage : matched.length === names.length), busy, images,
    matched, documents:[...documents], count, multiple:!!input?.multiple};
}

export async function uploadSupplementalMaterials(page, files, log, {batch = false} = {}) {
  const pending = files.slice();
  while (pending.length) {
    const start = performance.now();
    const name = path.win32.basename(pending[0]);
    const requested = (batch ? pending : pending.slice(0, 1)).map(file => path.win32.basename(file));
    let before;
    for (let attempt = 0; attempt < 30; attempt++) {
      if ((await readPage(page, locateMaterialInputs)).extra) {
        before = await readPage(page, supplementalUploadState, {name, names:requested});
        if (before.error) throw new Error(`${name}：${before.error}`);
        if (!before.missing && !before.busy) break;
      }
      await page.waitForTimeout(200);
    }
    if (!before || before.missing || before.busy) throw new Error(`${name}：更多资料上传入口未就绪`);
    if (before.matched?.length) throw new Error(`更多资料已有同名文件，未重复提交：${before.matched.join("、")}`);
    const group = pending.splice(0, batch && before.multiple ? pending.length : 1);
    const names = requested.slice(0, group.length);
    const label = names.join("、");
    const normalized = names.map(value => value.normalize("NFKC").replace(/[\s\u200b]/g, "").toLowerCase());
    const photo = /\.(jpe?g|png|webp)$/i.test(name);
    const sent = await dispatchOnce(page, () => page.setInputFiles("#xg-nmore", group));
    log(group.length > 1 ? "更多资料批量上传:" : "更多资料逐个上传:", label);
    if (!sent) log("更多资料提交回执不明，复查原列表，不重复上传", label);
    let lastReceipt = "";
    let stable = 0;
    const submitted = performance.now();
    for (let attempt = 0; attempt < 100; attempt++) {
      if (attempt === 60) log("更多资料尚未确认，正在复查原列表", label);
      const state = await readPage(page, supplementalUploadState, {name, names, photo, beforeImages:before.images});
      if (state.error) throw new Error(`${label}：${state.error}`);
      const added = (state.count ?? 0) - (before.count ?? 0);
      const unseen = (state.documents || []).filter(doc => !before.documents?.includes(doc));
      const retained = (before.documents || []).every(doc => state.documents?.includes(doc));
      if (!state.busy && !state.missing && !photo && unseen.some(doc => !normalized.some(full =>
          full === doc || (full.endsWith(doc) && unseen.includes(full))))) {
        throw new Error(`${label}：更多资料出现不属于本次提交的表格，请核对`);
      }
      if (!state.busy && added > names.length) throw new Error(`${label}：新增文件卡片多于本次提交数量`);
      const byCards = !photo && added === names.length;
      const receipt = !state.busy && !state.missing && retained && (state.ok || byCards) ?
        JSON.stringify([state.count, state.matched, photo ? state.images : unseen]) : "";
      stable = receipt && receipt === lastReceipt ? stable + 1 : 1;
      if (receipt && stable >= (state.ok ? 2 : 4)) {
        const evidence = photo ? "吊牌缩略图" : state.ok ? "全部文件名" : `新增 ${added} 张文件卡片`;
        log("更多资料上传确认", label, evidence,
          `提交 ${Math.round(submitted - start)}ms，等待 ${Math.round(performance.now() - submitted)}ms`);
        break;
      }
      lastReceipt = receipt;
      if (attempt === 99) {
        const reason = state.missing ? "上传列表不可见" : state.busy ? "仍在上传" :
          !retained ? "先前已确认的表格从列表消失" : photo ? "没有新增吊牌缩略图" :
          `匹配文件名 ${state.matched?.length || 0}/${names.length}，新增卡片 ${added}/${names.length}`;
        throw new Error(`${label}：复查后仍未确认上传（${reason}），未重复提交`);
      }
      await page.waitForTimeout(attempt < 60 ? 150 : 250);
    }
  }
}

// Shared prefix for production and the separate image test.
export async function prepareDetailUpload(page, {mainPhotos, detailPhotos, log}) {
  if (mainPhotos.length !== 5) throw new Error("主图必须是主图1至5，共5张");
  if (!detailPhotos.length) throw new Error("没有详情图可上传");

  const mainSelector = "#xg-nmain";
  const detailSelector = "#xg-ndet";
  const errorText = error => isPageUnresponsive(error) ? "抖店发品页无响应" : error.message || String(error);

  async function ensureEmpty(selector, label) {
    const images = await readPage(page, uploadedImagePreviews, selector);
    if (!images) throw new Error(`无法读取${label}上传列表`);
    if (images.length) throw new Error(`${label}上传列表已有 ${images.length} 张商品图片，任务已停止`);
  }

  async function waitForControl(field) {
    for (let attempt = 0; attempt < 30; attempt++) {
      if ((await readPage(page, locateMaterialInputs))[field]) return;
      await page.waitForTimeout(200);
    }
    throw new Error("上传控件不可用");
  }

  async function waitForMainPreviews() {
    for (let attempt = 0; attempt < 150; attempt++) {
      const images = await readPage(page, uploadedImagePreviews, mainSelector);
      if (images?.length > 5) throw new Error("主图上传列表出现了额外图片");
      if (images?.length === 5) return images;
      await page.waitForTimeout(350);
    }
    throw new PreviewTimeoutError("未看到预期的 5 张已上传缩略图");
  }

  try {
    await ensureEmpty(mainSelector, "主图");
    await waitForControl("main");
    await dispatchOnce(page, () => page.setInputFiles(mainSelector, mainPhotos));
    log("主图已提交 5 张（批量）");
    const previews = await waitForMainPreviews();
    checkImageOrder(previews, mainPhotos, "主图");
  } catch (error) {
    throw new Error(`主图批量上传未确认：${errorText(error)}`, {cause: error});
  }

  log("主图上传确认 5/5，开始上传详情图");
  await ensureEmpty(detailSelector, "详情");
  return {waitForControl, detailSelector, errorText};
}

export async function uploadListingImages(page, {mainPhotos, detailPhotos, log}) {
  const {waitForControl, detailSelector, errorText} =
    await prepareDetailUpload(page, {mainPhotos, detailPhotos, log});
  const receipts = [];
  const imageKey = image => (image.source || image.src).split(/[?#]/, 1)[0];
  async function waitForNewPreview(index, filename, recovering = false) {
    for (let attempt = 0; attempt < (recovering ? 20 : 25); attempt++) {
      const images = await readPage(page, uploadedImagePreviews, {
        selector:detailSelector, index, filename, waitMs:1000, revealLatest:recovering && attempt === 0,
      });
      if (images?.length === 1) return images[0];
    }
    throw new PreviewTimeoutError(`未看到 ${filename} 的新缩略图`);
  }

  for (const [index, file] of detailPhotos.entries()) {
    const position = `${index + 1}/${detailPhotos.length}`;
    const filename = path.basename(file);
    try {
      await waitForControl("detail");
      log(`正在上传详情 ${position}`, filename);
      const started = performance.now();
      let uncertain;
      try {
        await page.setInputFiles(detailSelector, [file]);
      } catch (error) {
        if (!isPageUnresponsive(error)) throw error;
        uncertain = error;
      }
      const submitted = performance.now();
      let preview;
      if (!uncertain) {
        try {
          preview = await waitForNewPreview(index, filename);
        } catch (error) {
          if (!(error instanceof PreviewTimeoutError) && !isPageUnresponsive(error)) throw error;
          uncertain = error;
        }
      }
      if (uncertain) {
        log(`详情 ${position} 未及时确认，复查原上传列表`, filename);
        if (isPageUnresponsive(uncertain) && page.recover) await page.recover(uncertain);
        try {
          preview = await waitForNewPreview(index, filename, true);
        } catch (error) {
          if (!(error instanceof PreviewTimeoutError)) throw error;
          throw new Error("复查后仍未确认上传，未重复提交", {cause:error});
        }
        log(`详情 ${position} 复查已确认，继续按序上传`, filename);
      }
      checkImageOrder([preview], detailPhotos, "详情图", index);
      receipts.push(imageKey(preview));
      log(`详情逐张上传 ${position}`, filename,
        `提交 ${Math.round(submitted - started)}ms，确认缩略图 ${Math.round(performance.now() - submitted)}ms`);
    } catch (error) {
      throw new Error(`详情 ${position}（${filename}）未确认：${errorText(error)}`, {cause: error});
    }
  }
  const finalPreviews = await readPage(page, uploadedImagePreviews, {
    selector:detailSelector, count:receipts.length, waitMs:1000,
  });
  if (finalPreviews?.length !== receipts.length) {
    throw new Error(`详情图最终核对 ${finalPreviews?.length || 0}/${receipts.length}，张数不一致`);
  }
  const mismatch = finalPreviews.findIndex((image, i) => imageKey(image) !== receipts[i]);
  if (mismatch >= 0) throw new Error(`详情图最终核对发现第 ${mismatch + 1} 张顺序不一致，已停止`);
  checkImageOrder(finalPreviews, detailPhotos, "详情图");
  log(`详情图全部核对 ${receipts.length}/${receipts.length}，顺序一致`);
}
