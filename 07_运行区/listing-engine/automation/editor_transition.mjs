import {isPageUnresponsive, readPage} from "./page_recovery.mjs";
import {watchEditorGeneration} from "./editor_generation_status.mjs";

// Runs in the original merchant document. Arming only observes the click and finds an unobstructed point.
export function readEditorTransition({arm = "", startedAt = 0} = {}) {
  const visible = element => element.getClientRects().length && !element.closest('[aria-hidden="true"]');
  const text = element => (element.innerText || "").replace(/\s+/g, " ").trim();
  const tabs = [...document.querySelectorAll(".ecom-g-tabs-tab-btn")].filter(visible).map(text);
  const buttons = [...document.querySelectorAll("button")].filter(visible);
  const matches = buttons.filter(element => /^(?:确认信息\s*[，,]?\s*)?继续生成$/.test(text(element)));
  const button = matches.length === 1 ? matches[0] : null;
  const notices = [...document.querySelectorAll(
    '[role="alert"], .ecom-g-message, .ecom-g-notification, [class*="messageContent"], [class*="errorMessage"]',
  )].filter(visible).map(text).filter(value => value && value.length <= 200);
  const generating = !!button?.closest('[aria-busy="true"]') ||
    !!button?.matches('[class*="loading" i]') ||
    buttons.some(element => /^(?:商品)?(?:生成中|正在生成)[….\s]*$/.test(text(element)));
  const editor = tabs.includes("基础信息") && tabs.includes("图文信息") &&
    tabs.some(label => ["属性信息","价格库存","服务与履约","尺码表"].includes(label));
  const origin = location.origin;
  const path = location.pathname;
  const existing = new URL(location.href).searchParams.has("product_id");
  const disabled = !!button?.disabled || button?.getAttribute("aria-disabled") === "true";
  const state = {
    origin, path, existing, editor, tabs, button:button ? text(button) : "", disabled, generating, notices,
    startedAt: performance.timeOrigin,
    click: window.__codexEditorClick ? {token:window.__codexEditorClick.token, received:window.__codexEditorClick.received} : null,
  };
  if (!arm || editor || generating || disabled || !button || existing || startedAt !== performance.timeOrigin ||
      origin !== "https://fxg.jinritemai.com" || path !== "/ffa/g/create") return state;

  button.scrollIntoView({block:"nearest", inline:"nearest", behavior:"instant"});
  const rect = button.getBoundingClientRect();
  const left = Math.max(0, rect.left);
  const right = Math.min(innerWidth, rect.right);
  const top = Math.max(0, rect.top);
  const bottom = Math.min(innerHeight, rect.bottom);
  if (right <= left || bottom <= top) return state;
  const x = Math.round((left + right) / 2);
  const y = Math.round((top + bottom) / 2);
  if (!button.contains(document.elementFromPoint(x,y))) return state;

  window.__codexEditorClick?.controller.abort();
  const controller = new AbortController();
  const activation = {token:arm, received:false, controller};
  window.__codexEditorClick = activation;
  document.addEventListener("click", event => {
    if (event.isTrusted && event.composedPath().includes(button)) {
      activation.received = true;
      controller.abort();
    }
  }, {capture:true, passive:true, signal:controller.signal});
  return {...state, point:{x,y}, click:{token:arm, received:false}};
}

export async function enterProductEditor(page, log, options = {}) {
  const watcher = await watchEditorGeneration(page);
  try {
    return await waitForEditor(page,log,watcher,options);
  } finally {
    await watcher?.close();
  }
}

async function waitForEditor(page, log, watcher, {
  timeoutMs = 300_000, activationMs = 20_000, noPollMs = 75_000, renderMs = 30_000, pollMs = 750,
}) {
  const recovery = {allowEditorTransition:true};
  const observe = args => readPage(page, readEditorTransition, args, recovery);
  const verifyOrigin = state => {
    if (state.origin !== "https://fxg.jinritemai.com" || !state.path.startsWith("/ffa/g/")) {
      throw new Error("已离开发品页面，无法确认商品编辑页");
    }
  };
  const ready = state => {
    log("编辑页就绪", state.tabs.join("、"));
    return state;
  };
  const before = await observe();
  verifyOrigin(before);
  if (before.editor) return ready(before);
  if (before.path !== "/ffa/g/create" || before.existing || (!before.button && !before.generating)) {
    throw new Error("未找到原素材页唯一的「确认信息，继续生成」按钮");
  }
  const existingNotices = new Set(before.notices);
  const sameMaterials = state => state.path === before.path && state.startedAt === before.startedAt &&
    !state.existing && !!state.button;
  const deadline = Date.now() + timeoutMs;
  let activationDeadline = Math.min(deadline, Date.now() + activationMs);
  let nextProgress = Date.now() + 15_000;
  let attempts = 0;
  let token = "";
  let responded = before.generating;
  let receiptLogged = false;
  let uncertain = false;
  let current = before;
  let platform = "idle";
  let noPollDeadline = null;
  let renderDeadline = null;
  if (before.generating) await watcher?.begin(0,{existing:true});
  while (true) {
    verifyOrigin(current);
    if (current.editor) return ready(current);
    const reply = await watcher?.read();
    if (reply?.state === "failed") {
      throw new Error("抖店返回商品生成失败" + (reply.reason ? `（${reply.reason}）` : "") + "，原素材页可复查");
    }
    const received = token && current.click?.token === token ? current.click.received : null;
    if (received && !receiptLogged) {
      log("已核对「继续生成」按钮收到真实点击");
      receiptLogged = true;
    }
    if (reply && reply.state !== platform) {
      platform = reply.state;
      if (platform !== "idle") responded = true;
      if (platform === "request") log("已观察到点击后的抖店生成请求，等待回执");
      if (platform === "submitted") {
        noPollDeadline = Math.min(deadline,Date.now() + noPollMs);
        log(receiptLogged ? "抖店已受理本次点击后的生成请求" : "已收到点击尝试后的生成回执，按钮点击回执尚未确认");
      }
      if (platform === "running") log("阶段 | 抖店正在生成商品编辑页");
      if (platform === "success") {
        renderDeadline = Math.min(deadline,Date.now() + renderMs);
        log("阶段 | 抖店已生成，正在核对编辑表单");
      }
    }
    const failure = current.notices.find(message => !existingNotices.has(message) &&
      /生成失败|无法生成|生成异常|生成超时|请求失败|网络异常|请(?:先)?(?:选择|填写|补充)|不支持|不符合|校验失败/.test(message));
    if (failure) throw new Error(`抖店未进入编辑页，页面提示「${failure}」`);
    if (!responded && (current.generating || !sameMaterials(current) || (attempts > 0 && current.disabled))) {
      responded = true;
      log("「继续生成」后页面状态已变化，等待编辑页");
    }
    if (!responded && !current.disabled && (attempts === 0 ||
        (attempts === 1 && !uncertain && received === false && Date.now() >= activationDeadline))) {
      token = `${Date.now()}-${attempts + 1}`;
      const prepared = await observe({arm:token, startedAt:before.startedAt});
      verifyOrigin(prepared);
      if (prepared.editor) return ready(prepared);
      if (prepared.point) {
        if (attempts) log("首次点击未到达按钮，复核原页后补点一次");
        attempts++;
        await watcher?.begin();
        log("正在点击「确认信息，继续生成」");
        try {
          const result = await page.mouse.click(prepared.point.x, prepared.point.y, {label:"确认材料并继续生成"});
          if (result?.dialog) throw new Error("抖店生成时弹出浏览器对话框，请检查原页面");
        } catch (error) {
          if (!isPageUnresponsive(error) || !page.recover) throw error;
          uncertain = true;
          await page.recover(error, recovery);
          log("点击回执不明，正在复核原页面");
        }
        activationDeadline = Math.min(deadline, Date.now() + activationMs);
        current = await observe();
        continue;
      }
      current = prepared;
    }
    if (!responded && Date.now() >= activationDeadline) {
      if (!attempts) throw new Error("「继续生成」按钮未就绪或被遮挡，素材页仍可检查");
      throw new Error(receiptLogged ? "抖店未响应「继续生成」点击，仍停在素材页" :
        "未确认「继续生成」按钮收到点击，仍停在素材页");
    }
    if (renderDeadline !== null && Date.now() >= renderDeadline) {
      throw new Error("抖店已返回生成成功，但原页面未加载商品编辑表单，原素材页可复查");
    }
    if (platform === "submitted" && noPollDeadline !== null &&
        Date.now() >= noPollDeadline && !reply?.polls && sameMaterials(current) && !current.generating) {
      throw new Error("抖店返回生成已受理，但未观察到后续状态查询，原页面仍停在素材页");
    }
    if (Date.now() >= deadline) {
      const detail = platform === "running" ? "抖店最后回执仍在生成" :
        platform === "submitted" ? "抖店已受理但未返回生成结果" :
        platform === "request" ? "生成请求尚未收到可用回执" :
        current.generating ? "抖店仍显示生成中" : "抖店未出现编辑表单";
      throw new Error(`等待商品编辑页超时，${detail}`);
    }
    if (Date.now() >= nextProgress && responded) {
      log(platform === "running" ? "抖店回执：正在生成，继续等待原页面" :
        platform === "success" ? "生成已成功，编辑页仍在加载" :
        platform === "submitted" ? `抖店已受理，生成状态查询 ${reply?.polls || 0} 次，仍未进入编辑页` :
        platform === "request" ? "生成请求已发出，等待抖店回执" : "等待抖店商品编辑页");
      nextProgress = Date.now() + 15_000;
    }
    await page.waitForTimeout(pollMs);
    current = await observe();
  }
}
