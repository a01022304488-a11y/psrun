const MERCHANT_ORIGIN = "https://fxg.jinritemai.com";

export function isPageUnresponsive(error) {
  return /PageEvaluationTimeoutError|PageUnresponsiveError|EGO_PAGE_(?:UNRESPONSIVE|EVALUATION_TIMED_OUT)|page\.evaluate .*timed out|did not answer Input\.dispatchMouseEvent|renderer is probably hung|Page is still unresponsive|main-frame navigation had started/i
    .test([error?.name, error?.code, error?.message].join(" "));
}

function pageIdentity() {
  return {origin:location.origin, href:location.href, startedAt:performance.timeOrigin,
    editor:document.querySelectorAll(".ecom-g-tabs-tab-btn").length >= 5};
}

function evaluatePage(page, fn, arg) {
  // Ego distinguishes an omitted argument from an explicit undefined.
  return arg === undefined ? page.evaluate(fn) : page.evaluate(fn, arg);
}

export function recoverablePage(page, log) {
  let checkpoint = null;
  const snapshot = () => page.evaluate(pageIdentity);
  function checkIdentity(current, allowEditorTransition) {
    if (current.origin !== MERCHANT_ORIGIN || !current.href.startsWith(`${MERCHANT_ORIGIN}/ffa/g/`)) {
      throw new Error("恢复时已离开抖店发品页面，无法继续");
    }
    const enteringEditor = checkpoint && !checkpoint.editor && current.editor;
    if (checkpoint && (checkpoint.startedAt !== current.startedAt || checkpoint.href !== current.href ||
        enteringEditor) && !(allowEditorTransition && enteringEditor)) {
      throw new Error("恢复时发品页面已切换，无法继续原任务");
    }
  }
  async function recover(error, {allowEditorTransition = false} = {}) {
    if (!isPageUnresponsive(error)) throw error;
    log("发品页暂时无响应，正在复查原页面");
    let lastError = error;
    for (let attempt = 0; attempt < 2; attempt++) {
      await page.waitForTimeout(1200).catch(() => {});
      let current;
      try {
        current = await snapshot();
      } catch (error) {
        if (!isPageUnresponsive(error)) throw error;
        lastError = error;
        continue;
      }
      checkIdentity(current, allowEditorTransition);
      log("发品页已恢复响应");
      return current;
    }
    throw new Error("抖店发品页复查后仍无响应", {cause:lastError});
  }
  async function read(fn, arg, recoveryOptions) {
    try {
      return await evaluatePage(page, fn, arg);
    } catch (error) {
      await recover(error, recoveryOptions);
      return evaluatePage(page, fn, arg);
    }
  }
  async function bindDocument({allowEditorTransition = false} = {}) {
    const current = await read(pageIdentity, undefined, {allowEditorTransition});
    checkIdentity(current, allowEditorTransition);
    checkpoint = current;
  }
  const methods = {read, recover, bindDocument};
  return new Proxy(page, {
    get(target, name) {
      if (Object.hasOwn(methods, name)) return methods[name];
      const value = Reflect.get(target, name, target);
      return typeof value === "function" ? value.bind(target) : value;
    },
  });
}

// Local mocks and simple callers can use the same read paths without an SDK wrapper.
export function readPage(page, fn, arg, options) {
  return page.read ? page.read(fn, arg, options) : evaluatePage(page, fn, arg);
}

// The browser may have accepted a mutation before its reply timed out.
// Callers use an independent receipt to decide whether they can continue.
export async function dispatchOnce(page, action) {
  try {
    await action();
    return true;
  } catch (error) {
    if (!page.recover || !isPageUnresponsive(error)) throw error;
    await page.recover(error);
    return false;
  }
}

// Resume only read-before-write editor steps. Never replay media, creation or publishing.
export async function resumeEditorStep(page, label, verifyItem, execute, log) {
  if (!["尺码表", "价格库存"].includes(label)) throw new Error("该操作不支持断点恢复");
  try {
    return await execute(false);
  } catch (error) {
    const cause = isPageUnresponsive(error) ? error : error.cause;
    if (!page.recover || !isPageUnresponsive(cause)) throw error;
    const identity = await page.recover(cause);
    if (!identity.editor) throw new Error("当前页面不是原商品编辑页，停止恢复");
    await verifyItem();
    log("原编辑页与货号已核对，从当前步骤恢复", label);
    return execute(true);
  }
}
