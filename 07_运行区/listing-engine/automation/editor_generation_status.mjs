const origin = "https://fxg.jinritemai.com";
const startPath = "/product/tproduct/asyncRefetchSchema";
const pollPath = "/product/tproduct/getAsyncRefetchSchema";
const states = {
  running:"running", pending:"running", processing:"running", queued:"running",
  success:"success", succeeded:"success", completed:"success",
  failed:"failed", fail:"failed", error:"failed", canceled:"failed", cancelled:"failed", timeout:"failed", expired:"failed",
};

export function schemaResponse(kind, status, body) {
  if (status >= 400) return kind === "start" ? {state:"failed", reason:`HTTP ${status}`} : null;
  let data;
  try { data = JSON.parse(body); } catch { return null; }
  if (!data || typeof data !== "object") return null;
  const response = data.data || {};
  const message = String(response.status_msg || response.error_msg || response.message ||
    data.status_msg || data.error_msg || data.msg || data.message || "").replace(/\s+/g," ").trim().slice(0,140);
  const error = ["errno","err_no","code","status_code"].map(key => data[key])
    .find(value => value != null && ![0,200,"0","200",""].includes(value));
  if (error != null || data.success === false) return {state:"failed",reason:message || `回执码 ${error ?? "失败"}`};
  const state = states[String(response.status || "").toLowerCase()];
  if (state) return {state, reason:message};
  if (kind === "start" && [0,"0"].some(value => data.code === value || data.errno === value)) return {state:"submitted"};
  return null;
}

export async function watchEditorGeneration(page) {
  if (!page.cdp || !page.events) return null;
  try {
    await page.cdp("Network.enable");
    await page.events();
  } catch { return null; }
  const requests = new Map();
  let outcome = {state:"idle"};
  let startedAt = null;
  let hasStart = false;
  let acceptExistingPolls = false;
  let polls = 0;
  const record = next => {
    if (next?.state === "submitted" && outcome.state === "running") return;
    if (next && !["failed","success"].includes(outcome.state)) outcome = next;
  };
  return {
    async begin(at, {existing = false} = {}) {
      await page.events().catch(() => []);
      requests.clear();
      outcome = {state:"idle"};
      polls = 0;
      hasStart = false;
      acceptExistingPolls = existing;
      startedAt = at ?? Date.now();
    },
    async read() {
      if (startedAt === null) return outcome;
      const buffer = await page.events().catch(() => []);
      const events = Array.isArray(buffer) ? buffer : buffer?.events || [];
      for (const {method, params:p} of events) {
        if (!p?.requestId) continue;
        if (method === "Network.requestWillBeSent" && p.request?.method === "POST") {
          const url = /^https:\/\/fxg\.jinritemai\.com\//.test(p.request.url || "") ? new URL(p.request.url) : null;
          if (url?.origin !== origin || ![startPath,pollPath].includes(url.pathname)) continue;
          if (Number.isFinite(p.wallTime) && p.wallTime * 1000 < startedAt) continue;
          const kind = url.pathname === startPath ? "start" : "poll";
          if (kind === "poll" && !hasStart && !acceptExistingPolls) continue;
          if (requests.has(p.requestId)) continue;
          if (kind === "start") hasStart = true;
          if (kind === "poll") polls++;
          requests.set(p.requestId,{kind});
          if (outcome.state === "idle") record({state:"request"});
          continue;
        }
        const request = requests.get(p.requestId);
        if (!request) continue;
        if (method === "Network.responseReceived") {
          request.http = p.response?.status;
          if (request.http >= 400) record(schemaResponse(request.kind,request.http,""));
        }
        if (method === "Network.loadingFailed") requests.delete(p.requestId);
        if (method !== "Network.loadingFinished") continue;
        requests.delete(p.requestId);
        const result = await page.cdp("Network.getResponseBody",{requestId:p.requestId},{timeout:1500}).catch(() => null);
        if (result?.body) {
          const body = result.base64Encoded ? Buffer.from(result.body,"base64").toString("utf8") : result.body;
          record(schemaResponse(request.kind,request.http,body));
        }
      }
      return {...outcome,polls};
    },
    async close() { await page.cdp("Network.disable").catch(() => {}); },
  };
}
