import {publishResult} from "./listing_checks.mjs";
import {isPageUnresponsive} from "./page_recovery.mjs";

const merchant = "https://fxg.jinritemai.com";
const idValue = value => /^\d{8,26}$/.test(String(value || "")) ? String(value) : null;
const publishPath = /(?:product|goods).*?(?:publish|submit|create|add)|(?:publish|submit|create|add).*?(?:product|goods)/i;

function urlOf(value) {
  try { return new URL(value); } catch { return null; }
}

export function productIdFromSuccessUrl(href, beforeHref) {
  const url = urlOf(href);
  if (url?.origin !== merchant || url.pathname !== "/ffa/g/create") return null;
  const ids = url.searchParams.getAll("product_id");
  const id = ids.length === 1 ? idValue(ids[0]) : null;
  return id && !urlOf(beforeHref)?.searchParams.getAll("product_id").includes(id) ? id : null;
}

export function readPublishPage() {
  const lines = document.body?.innerText.split(/\n+/) || [];
  const messages = [...document.querySelectorAll('[role="alert"], [role="dialog"], .ecom-g-form-item-explain-error')]
    .filter(el => el.getClientRects().length).flatMap(el => el.innerText.split(/\n+/));
  return {url:location.href, messages:[...new Set([...messages, ...lines].map(line => line.trim()).filter(Boolean))]};
}

export async function waitForPublication(page, before, watched, itemNo, {attempts = 60, urlWait = 8, pollMs = 850} = {}) {
  const seen = new Set(before.messages);
  let confirmed = null;
  let remaining = urlWait;
  for (let attempt = 0; attempt < attempts; attempt++) {
    let state;
    try {
      state = await page.evaluate(readPublishPage);
    } catch (error) {
      if (!isPageUnresponsive(error)) {
        if (confirmed) return confirmed;
        throw error;
      }
    }
    if (state && urlOf(state.url)?.origin === merchant) {
      const fresh = state.messages.filter(message => !seen.has(message)).join("\n");
      const result = publishResult(fresh, itemNo);
      if (result) {
        const urlId = productIdFromSuccessUrl(state.url, before.url);
        if (urlId) return {...result, productId:urlId};
        if (!confirmed || result.productId) confirmed = result;
      }
      const failure = fresh.split("\n").find(line => /发布失败|发布未成功|提交失败|填写不完整|请完善|请填写必填/.test(line));
      if (!confirmed && failure) throw new Error("平台阻止发布：" + failure);
    }
    if (confirmed && (remaining-- <= 0 || attempt === attempts - 1)) {
      if (!confirmed.productId) confirmed.productId = await readPublishedProductId(page, watched, itemNo);
      return confirmed;
    }
    if (attempt + 1 < attempts) {
      try {
        await page.waitForTimeout(pollMs);
      } catch (error) {
        if (confirmed) return confirmed;
        throw error;
      }
    }
  }
  return null;
}

export function publishResponseId(body, itemNo, requestBody = "", explicitPublish = false) {
  let parsed;
  try {
    parsed = JSON.parse(body.replace(/("(?:product_?id|goods_?id)"\s*:\s*)(\d{8,})(?=\s*[,}])/gi,
      '$1"$2"'));
  } catch { return null; }
  if (!parsed || typeof parsed !== "object") return null;
  if (parsed.success === false || parsed.ok === false) return null;
  if (["code","err_no","error_code","status_code","statusCode"].some(key => key in parsed &&
      ![0,200,"0","200"].includes(parsed[key]))) return null;
  const ids = new Set();
  const sellers = new Set();
  const visit = (node, depth = 0) => {
    if (!node || typeof node !== "object" || depth > 6) return;
    for (const [key,value] of Object.entries(node)) {
      if (/^(?:product_?id|goods_?id)$/i.test(key) && idValue(value)) ids.add(idValue(value));
      if (/^(?:out_?product_?id|outer_?product_?id|item_?no|merchant_?sku_?code|product_?code|goods_?code)$/i.test(key) &&
          typeof value === "string") sellers.add(value.trim());
      if (value && typeof value === "object") visit(value, depth + 1);
    }
  };
  visit(parsed);
  const hasExpected = sellers.has(itemNo) || requestBody.includes(JSON.stringify(itemNo));
  if (!hasExpected && (!explicitPublish || sellers.size)) return null;
  return ids.size === 1 ? [...ids][0] : null;
}

function visiblePublishLink() {
  const dialogs = [...document.querySelectorAll('[role="dialog"],.ecom-g-modal')].filter(node =>
    node.getClientRects().length && /发布成功|商品提交成功|商品已提交审核/.test(node.innerText));
  const ids = [];
  for (const root of dialogs) for (const link of root.querySelectorAll("a[href]")) {
    if (!/查看|商品|详情/.test(link.innerText.trim())) continue;
    const url = new URL(link.href, location.href);
    if (url.origin !== location.origin) continue;
    const id = url.searchParams.get("product_id") || url.searchParams.get("productId");
    if (/^\d{8,26}$/.test(id || "")) ids.push(id);
  }
  return [...new Set(ids)];
}

export async function watchPublishRequests(page) {
  if (!page.events || !page.cdp) return null;
  try {
    await page.cdp("Network.enable", {maxPostDataSize:100000});
    await page.events();
    return {requests:new Map(), responses:new Map()};
  } catch { return null; }
}

export async function readPublishedProductId(page, watched, itemNo) {
  const links = await page.evaluate(visiblePublishLink).catch(() => []);
  if (links.length === 1) return links[0];
  if (!watched) return null;
  try {
    const data = await page.events();
    const events = Array.isArray(data) ? data : (data.events || []);
    for (const event of events) {
      const {method, params:p} = event;
      if (method === "Network.requestWillBeSent") {
        const url = urlOf(p.request?.url);
        if (p.request?.method === "POST" && url?.protocol === "https:" &&
            /(?:^|\.)jinritemai\.com$/i.test(url.hostname) && publishPath.test(url.pathname)) {
          watched.requests.set(p.requestId, {body:p.request.postData || "", url:url.pathname});
        }
      }
      if (method === "Network.responseReceived" && p.response?.status >= 200 && p.response.status < 300) {
        watched.responses.set(p.requestId, p.response.status);
      }
    }
    const ids = new Set();
    for (const [requestId, request] of watched.requests) {
      if (!watched.responses.has(requestId)) continue;
      const result = await page.cdp("Network.getResponseBody", {requestId}, {timeout:2000}).catch(() => null);
      if (!result?.body) continue;
      const body = result.base64Encoded ? Buffer.from(result.body, "base64").toString("utf8") : result.body;
      const id = publishResponseId(body, itemNo, request.body, /publish|submit/i.test(request.url));
      if (id) ids.add(id);
    }
    return ids.size === 1 ? [...ids][0] : null;
  } catch { return null; }
}
