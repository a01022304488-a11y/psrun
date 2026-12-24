export type JobStatus = 'queued' | 'running' | 'blocked' | 'done' | 'failed' | 'idle' | 'remote' | 'review'
export type ShiftMode = 'base' | 'components'

export interface Job {
  need: string
  style: string
  store: string
  master: string
  m1_tpl?: string
  m2_tpl?: string
  m3_tpl?: string
  m4_tpl?: string
  m5_tpl?: string
  slot_copy?: string
  v2tpl?: string
  v3tpl?: string
  v4tpl?: string
  v5tpl?: string
  vFollow?: string
  /** 主图火焰组件：''=不加 / 1-4=开第 N 套 / 否=全关（2026-12-10 单张重出可选） */
  flame?: string
  /** SKU 火焰组件：''/否=不出加绒 / 1-5=开第 N 套 */
  skuFlame?: string
  v_follow?: string
  colors: string[]
  size: string
  fleece?: boolean
  status: JobStatus
  doneFiles: number
  totalFiles: number
  elapsed?: number | null
  /** 出图耗时（秒）：优先队列记录的真实耗时，没有则按成品文件时间跨度估算 */
  duration?: number | null
  outDir: string
  srcDir?: string
  missing: string[]
  /** E229：缺料明细（每条带影响哪些成品 / 等级 skip|block） */
  missingFiles?: { msg: string; files: string[]; level: string }[]
  /** E229：上次因缺料跳过的成品文件（补料后只重出这些） */
  skipped?: { file: string; reason?: string }[]
  /** E233：视频出片状态（缺哪张 / 是否已有 视频.mp4 / 是否在跑） */
  video?: {
    exists: boolean
    size: number
    mtime: string
    missing: string[]
    ready: boolean
    running: boolean
  }
  submitAt?: string
  finishedAt?: string
  fstatus?: string
  /** 本机无成品、飞书已交付（历史生产机出的图） */
  remoteOnly?: boolean
  reqStatus?: string
  confirmedAt?: string
  keepPsd?: boolean
  priority?: number
  feishuFiles?: number
}

export interface Step {
  seq: number
  label: string
  kind: string
  status: 'ok' | 'skip' | 'fail' | 'running' | 'remote'
  detail?: string
  sec?: number
  /** E251：该步骤产出的文件名（一步多张时用来给每张图挂「重出」按钮） */
  files?: string[]
}

export interface JobDetail extends Job {
  steps: Step[]
  log: string
  /** false = 还没有计划文件（刚入队/刚建需求，队列开跑时才会生成） */
  planned?: boolean
  /** 计划文件早于引擎 → 缺料结论可能是老口径 */
  planStale?: boolean
  planAt?: string
  qc: { code: string; name: string; status: 'pass' | 'fail' | 'skip'; detail: string }[]
  /** 质检还在后台算（页面先渲染，随后轮询 /qc 补齐） */
  qcPending?: boolean
}

export interface OutFile {
  movable?: boolean
  version?: string
  name: string
  size: number
  mtime: string
  ext: string
  /** 这张图用的母版（M66 / M66_3比4 / …），空 = 原图直出 */
  master?: string
  /** 有没有可手改的小字层（有才显示「小字」入口） */
  small?: boolean
}

/** 模板「小字」：除主标题外的可编辑文字层（U 类） */
export interface SmallLayer {
  layer: string
  kind: string
  size: number
  /** 母版原文（1:1 为准） */
  orig: string
  lines: number
  /** 各比例的 bbox：[x1, y1, x2, y2] */
  bounds: Record<string, number[]>
  /** 包住该层的底衬层名（如「黄色胶囊底条」），隐藏时要一起关 */
  backs: string[]
  /** 该比例没有这一层 */
  away: string[]
  /** A2/T 层：默认由规则自动填；留空 = 跟随规则，填了 = 覆盖（2026-11-25 厅长） */
  auto?: boolean
  /** 主标题层（2026-11-25 厅长：主标题文案也要能改） */
  title?: boolean
}

/** 吊牌五行（款号/品名/颜色/执行标准/面料成份） */
export interface TagLine { key: string; label: string; value: string }
export interface TagTextsResp { need: string; lines: TagLine[]; note: string }

export interface SmallTextsResp {
  code: string
  ratios: string[]
  canvas: Record<string, number[]>
  layers: SmallLayer[]
  readonly: { layer: string; kind: string; size: number; orig?: string;
    bounds?: Record<string, number[]> }[]
  has_layers: boolean
}

export interface ConfigItem {
  key: string
  label: string
  type: 'string' | 'path' | 'int' | 'float' | 'bool'
  unit: string
  desc: string
  min?: number | null
  max?: number | null
  value: any
  default: any
  modified: boolean
}

export interface ConfigData {
  status: { path: string; exists: boolean; updated_at: string; error: string }
  groups: { name: string; items: ConfigItem[] }[]
  leftovers: { what: string; where: string; why: string }[]
}

export interface MasterItem {
  name: string
  code: string
  ratio: string
  has_thumb: boolean
  mb: number
  mtime: string
  spec: 'ok' | 'stale' | 'missing'
}

export interface MasterLibrary {
  root: string
  root_exists: boolean
  root_source: string
  engine_root: string
  cls: string
  categories: { name: string; psd: number; thumb: number }[]
  summary: { psd: number; sets: number; full: number; incomplete: number; no_thumb: number }
  items: MasterItem[]
  sync: {
    same: boolean
    g_count: number
    d_count: number
    only_g: number
    only_d: number
    size_diff: number
    newer_g: number
    newer_d: number
    checked_at: string
  } | null
  generated_at: string
}

export interface Health {
  ok: boolean
  ps: { running: boolean; version?: string; automation?: boolean }
  masters: { count: number; classes: Record<string, number>; manifestOk?: boolean }
  disk: { total: number; free: number }
  queue: number
  today: { done: number; failed: number }
  events: { t: string; level: 'info' | 'warn' | 'error'; msg: string }[]
  python: string
  runDir: string
  psRestart?: { state: 'idle' | 'starting' | 'ok' | 'failed'; msg: string; t: number }
  worker?: { enabled: boolean; mode: string }
  watchdog?: { enabled: boolean }
}

export interface HandbookBug {
  id: string
  date: string
  severity: string
  title: string
  symptom: string
  root_cause: string
  fix: string
  files: string[]
  verify: string
  scope: string
}

export interface HandbookStep {
  step: number
  name: string
  desc: string
  code: string
}

export interface Handbook {
  updated: string
  intro: string
  changelog: HandbookBug[]
  pipeline: HandbookStep[]
  conventions: string[]
}

export interface SlotInfo {
  name: string
  size: number
  cap: number
  bounds: number[]
}

export interface RatioSlots {
  ratio: string
  master: string
  canvas: number[]
  slots: SlotInfo[]
  caps: number[]
  total: number
  lines: number
}

export interface TemplateSlots {
  code: string
  ratios: RatioSlots[]
  consistent: boolean
  common_caps: number[] | null
  /** 母版是否有「卖点」文字层；没有时不需要填副文案 */
  has_sell: boolean
  sell_layers: string[]
}

export type TicketStatus = 'open' | 'fixing' | 'check' | 'done' | 'ignored' | 'blocked'

export interface RepairRegion {
  type: string
  bbox?: { x: number; y: number; w: number; h: number } | null
  note?: string
  expect?: string
  whole?: boolean
}

export interface RepairTicket {
  id: number
  ticket_no: string
  ts: string
  updated_at: string
  need: string
  image: string
  types: string[]
  note: string
  expect: string
  regions: RepairRegion[]
  status: TicketStatus
  fix_action: string
  fix_label: string
  fix_reason: string
  fix_source: string
  fix_params: Record<string, any>
  run_id: string
  last_error: string
  resolved_at: string
  resolved_by: string
  actor: string
  image_url?: string
  /** 成品目录（重出直接覆盖这里的同名文件），2026-11-25 */
  outDir?: string
  outPath?: string
  run?: any
}

export interface JobRow {
  need: string
  style: string
  store: string
  master: string
  v2tpl: string
  v3tpl: string
  v_follow?: string
  copy: string
  sub: string
  colors: string
  sku_flame: string
  main_flame: string
  size: string
  src: string
}

const BASE = ''

// ── RBAC 会话（2026-12-10 厅长）──────────────────────────────────────────
const TOKEN_KEY = 'psrun_token'
export const getToken = () => {
  try { return localStorage.getItem(TOKEN_KEY) || '' } catch { return '' }
}
export const setToken = (t: string) => {
  try { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY) } catch { /* 隐私模式 */ }
}
let _onUnauthorized: (() => void) | null = null
/** 401 时由 App 注册：清 token、跳登录页 */
export const setUnauthorizedHandler = (fn: (() => void) | null) => { _onUnauthorized = fn }
/** 给图片/下载 URL 带上 token（<img>/<a> 发不了 Authorization 头） */
export const withTok = (u: string) => {
  const t = getToken()
  if (!t || !u) return u
  return u + (u.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(t)
}

function _authHeaders(extra?: HeadersInit): Record<string, string> {
  const h: Record<string, string> = { 'Content-Type': 'application/json' }
  const t = getToken()
  if (t) h.Authorization = `Bearer ${t}`
  return { ...h, ...(extra as Record<string, string> | undefined) }
}

async function req<T>(path: string, init?: RequestInit, timeoutMs = 45000): Promise<T> {
  // 2026-11-21：后台进程退出时浏览器只给一句 "Failed to fetch"，用户看不出该干什么；
  // 这里统一转成「服务连不上 + 怎么启动」，并加超时，避免按钮一直转圈。
  // 2026-12-03（E232）：20s → 45s。出图时 PS + G 盘被占满，内网别人的页面偶尔会等十几秒，
  // 原来 20 秒就弹「后台 20 秒没响应」，其实是正常的队列延迟，不是服务挂了。
  const ctl = new AbortController()
  const timer = setTimeout(() => ctl.abort(), timeoutMs)
  let r: Response
  try {
    r = await fetch(BASE + path, {
      ...init,
      headers: _authHeaders(init?.headers as HeadersInit | undefined),
      signal: ctl.signal,
    })
  } catch (e: any) {
    if (e?.name === 'AbortError') {
      throw new Error(`后台 ${Math.round(timeoutMs / 1000)} 秒没响应：${path}（可能在出图，稍后会自动恢复）`)
    }
    const origin = window.location.origin || 'http://127.0.0.1:8765'
    throw new Error(`后台服务连不上（${origin}）—— 请在服务器上双击「启动服务.bat」`)
  } finally {
    clearTimeout(timer)
  }
  if (r.status === 401) {
    setToken('')
    _onUnauthorized?.()
    throw new Error('登录已过期，请重新登录')
  }
  if (!r.ok) {
    const t = await r.text()
    let msg = t
    try {                                    // FastAPI 的 {"detail": "..."} 直接取出中文原因
      const j = JSON.parse(t)
      msg = j.detail || j.message || t
      if (typeof msg !== 'string') msg = JSON.stringify(msg)
    } catch { /* 不是 JSON 就用原文 */ }
    throw new Error(msg.slice(0, 300))
  }
  return r.json() as Promise<T>
}

/** 表单上传（小图上传）：不设 Content-Type，浏览器自动带 boundary；其余错误处理同 req */
async function uploadReq<T>(path: string, fd: FormData, timeoutMs = 180000): Promise<T> {
  const ctl = new AbortController()
  const timer = setTimeout(() => ctl.abort(), timeoutMs)
  let r: Response
  try {
    const headers: Record<string, string> = {}
    const t = getToken()
    if (t) headers.Authorization = `Bearer ${t}`
    r = await fetch(BASE + path, { method: 'POST', body: fd, headers, signal: ctl.signal })
  } catch (e: any) {
    if (e?.name === 'AbortError') throw new Error(`上传超时：${path}`)
    throw new Error('后台服务连不上 —— 请确认服务已启动')
  } finally {
    clearTimeout(timer)
  }
  if (r.status === 401) {
    setToken('')
    _onUnauthorized?.()
    throw new Error('登录已过期，请重新登录')
  }
  if (!r.ok) {
    const t = await r.text()
    let msg = t
    try {
      const j = JSON.parse(t)
      msg = j.detail || j.message || t
      if (typeof msg !== 'string') msg = JSON.stringify(msg)
    } catch { /* 原文 */ }
    throw new Error(msg.slice(0, 300))
  }
  return r.json() as Promise<T>
}

export interface ImageSlotInfo {
  code: string; ratio: string; master: string; exists: boolean; count: number
  main: boolean
  slots: { index: number; kind: 'main' | 'aux'; label: string }[]
}
export interface StagingUploadResp {
  ok: boolean
  items: { token: string; name: string; ext: string; size: number }[]
  skipped: { name: string; reason: string }[]
}
export interface MaterialItem {
  slot?: string; index?: number; prefix?: string; kind?: 'main' | 'aux' | 'detail' | 'sku'
  name: string; path: string; size?: number; url: string
}
export interface MaterialsResp {
  need: string; src: string; dir_exists: boolean
  slots: Record<string, MaterialItem>; files: MaterialItem[]
}

export interface StoreRow {
  name: string
  code: string
  note?: string
}

export interface Requirement {
  id: string
  need: string
  style: string
  store: string
  category?: string
  product_name?: string
  colors: string[]
  master: string
  v2tpl: string
  v3tpl: string
  /** 视频图2–5 跟随开关：''=不跟随 / '2,4'=只跟随这几张 / 'auto'=历史单 */
  v_follow?: string
  /** 主图火焰组件：'' = 不加（常规款）/ 1-4 = 打开第 N 套 / 否 */
  flame?: string
  size: string
  src: string
  copy_title: string
  copy_sub: string
  copy_v2: string
  fabric_tag: string
  fabric_body: string
  /** 全色加绒开关：1 = 所有基色都出加绒 SKU（2026-11-26 厅长） */
  all_fleece?: number
  /** SKU火焰组件：''/1/2/3/4/5/否（2026-11-27，对齐飞书同名字段；否 = 不出加绒 SKU） */
  sku_flame?: string
  priority: number
  note: string
  status: string
  keep_psd: number
  legacy_status?: string
  outDir?: string
  source?: string
  /** 出图时手填的小字（JSON 串，按母版分组） */
  small_texts?: string
  created_at?: string
  /** 新建这条需求的人（登录用户姓名） */
  created_by?: string
  /** 归属账号（隔离） */
  owner_id?: string
  owner_name?: string
  /** 出图完成时间（review/done 第一次进入；工作量统计按此日期） */
  completed_at?: string
  /** 强制按所选主图1模板（坐姿/近景素材也不自动改空白模板） */
  force_tpl?: number | boolean
  updated_at?: string
}

export interface AuditRow {
  id: number
  ts: string
  actor: string
  action: string
  target_type: string
  target_id: string
  summary: string
  before_json?: any
  after_json?: any
}

export type ProductName = { name: string; execStd: string; safetyClass: string; createdAt?: string }

export const api = {
  // 2026-12-10 厅长：自定义品名（品名/执行标准/安全类别），存后端，只加不删
  productNames: () => req<ProductName[]>('/api/product-names'),
  addProductName: (data: { name: string; execStd: string; safetyClass: string }) =>
    req<{ ok: boolean; name: string }>('/api/product-names',
      { method: 'POST', body: JSON.stringify(data) }),
  requirements: () => req<Requirement[]>('/api/requirements'),
  req: (need: string) => req<Requirement>(`/api/requirements/${need}`),
  createReq: (data: any) =>
    req<Requirement>('/api/requirements', { method: 'POST', body: JSON.stringify(data) }),
  smalltexts: (code: string) =>
    req<SmallTextsResp>(`/api/templates/${encodeURIComponent(code)}/smalltexts`),
  smalltextsRecent: (master: string, excludeNeed = '') =>
    req<{ need: string; at: string; layers: Record<string, any>; note: string }>(
      `/api/smalltexts/recent?master=${encodeURIComponent(master)}&exclude_need=${encodeURIComponent(excludeNeed)}`),
  requirementImpact: (need: string, master: string) =>
    req<{ need: string; master: string; count: number; note?: string;
      files: { label: string; file?: string; master: string }[] }>(
      `/api/requirements/${encodeURIComponent(need)}/impact?master=${encodeURIComponent(master)}`),
  updateReq: (need: string, patch: any) =>
    req<{ requirement: Requirement; diff: any }>(`/api/requirements/${need}`,
      { method: 'PATCH', body: JSON.stringify(patch) }),
  voidReq: (need: string) =>
    req<{ ok: boolean }>(`/api/requirements/${need}`, { method: 'DELETE' }),
  /** 批量删除记录（软删）：只隐藏清单记录，不删成品/计划/日志（2026-11-27 厅长） */
  batchDeleteReq: (needs: string[], reason = '批量删除') =>
    req<{ ok: boolean; deleted: { need: string; style: string }[];
          skipped: { need: string; reason: string }[];
          count: number; skipCount: number }>(
      '/api/requirements/batch_delete',
      { method: 'POST', body: JSON.stringify({ needs, reason }) }, 120000),
  importCsv: (csv: string) =>
    req<{ created: number; skipped: any[]; errors: any[] }>('/api/requirements/import',
      { method: 'POST', body: JSON.stringify({ csv }) }, 60000),
  exportCsv: (needs?: string[]) => {
    const q = needs && needs.length ? `?needs=${encodeURIComponent(needs.join(','))}` : ''
    return req<{ csv: string }>('/api/req-export' + q)
  },
  audit: (target = '', limit = 100, actor = '', action = '') =>
    req<AuditRow[]>(`/api/audit?limit=${limit}`
      + (target ? `&target=${encodeURIComponent(target)}` : '')
      + (actor ? `&actor=${encodeURIComponent(actor)}` : '')
      + (action ? `&action=${encodeURIComponent(action)}` : '')),
  /** 回收站（确认交付时清理的 PSD 落在这里，可还原） */
  recycle: () => req<{ root: string; files: number; size: number;
    entries: { need: string; ts: string; path: string; files: number;
      names: string[]; size: number; at: string }[] }>('/api/recycle', undefined, 60000),
  recycleRestore: (path: string) =>
    req<{ ok: boolean; need: string; moved: number; out: string }>('/api/recycle/restore',
      { method: 'POST', body: JSON.stringify({ path }) }, 120000),
  recyclePurge: (body: { path?: string; all?: boolean }) =>
    req<{ ok: boolean; removed: number; freed: number }>('/api/recycle/purge',
      { method: 'POST', body: JSON.stringify(body) }, 120000),
  defectsSummary: (days = 30) =>
    req<{ total: number; by_type: Record<string, number>; by_need: Record<string, number>;
          by_day: Record<string, number>; by_status?: Record<string, number> }>(
      `/api/defects/summary?days=${days}`),
  defects: (need = '', days = 30) =>
    req<any[]>(`/api/defects?days=${days}${need ? `&need=${encodeURIComponent(need)}` : ''}`),
  addDefect: (need: string, body: {
    image: string; types: string[]; note?: string; expect?: string; regions?: RepairRegion[];
  }) => req<{ ok: boolean; ticket: RepairTicket; types: string[] }>(
    `/api/jobs/${need}/defects`, { method: 'POST', body: JSON.stringify(body) }),
  repairTickets: (q: { status?: string; need?: string; type?: string; days?: number } = {}) => {
    const p = new URLSearchParams()
    Object.entries(q).forEach(([k, v]) => { if (v !== undefined && v !== '') p.set(k, String(v)) })
    return req<RepairTicket[]>(`/api/repair-tickets?${p.toString()}`, undefined, 60000)
  },
  repairTicketSummary: (days = 30) =>
    req<{ total: number; by_status: Record<string, number> }>(
      `/api/repair-tickets/summary?days=${days}`, undefined, 60000),
  repairTicket: (id: number) =>
    req<RepairTicket>(`/api/repair-tickets/${id}`, undefined, 60000),
  diagnoseTicket: (id: number) =>
    req<{ action: string; label: string; reason: string; params: any; confidence: number;
      ai: boolean; model: string; ticket: RepairTicket }>(
      `/api/repair-tickets/${id}/diagnose`, { method: 'POST' }, 120000),
  /** 修复工单：shiftDx 正数=底图主体右移、负数=左移（E215 人工位移，单位=成品像素） */
  /** 轻量质检：只取缓存/踢后台算，不同步跑 check_suite（2026-11-25 卡顿治理） */
  qc: (need: string) =>
    req<{ need: string; rows: JobDetail['qc']; pending: boolean; fail: number; inflight: boolean }>(
      `/api/jobs/${encodeURIComponent(need)}/qc`, undefined, 30000),
  runTicketRepair: (id: number, action?: string, shiftDx?: number | null) =>
    req<{ ok: boolean; runId: string; already: boolean; ticket: RepairTicket }>(
      `/api/repair-tickets/${id}/repair`,
      { method: 'POST', body: JSON.stringify({ action: action || '', shift_dx: shiftDx ?? null }) },
      60000),
  acceptTicket: (id: number) =>
    req<{ ok: boolean; ticket: RepairTicket }>(
      `/api/repair-tickets/${id}/accept`, { method: 'POST' }, 30000),
  ignoreTicket: (id: number, reason = '') =>
    req<{ ok: boolean; ticket: RepairTicket }>(
      `/api/repair-tickets/${id}/ignore`,
      { method: 'POST', body: JSON.stringify({ reason }) }, 30000),
  reopenTicket: (id: number) =>
    req<{ ok: boolean; ticket: RepairTicket }>(
      `/api/repair-tickets/${id}/reopen`, { method: 'POST' }, 30000),
  rules: () => req<any[]>('/api/rules'),
  saveRule: (data: any) =>
    req<{ ok: boolean; id: string }>('/api/rules', { method: 'POST', body: JSON.stringify(data) }),
  llmStatus: () =>
    req<{ configured: boolean; key: string; model: string; budget_cny: number; shadow: boolean;
          stats: { month: string; calls: number; cost_cny: number; ok: number };
          recent: any[]; defect_types: string[];
          points: { key: string; title: string; desc: string }[] }>('/api/llm/status'),
  rulesDoc: () => req<{ total: number; auto: number; doc_only: number; dead: number;
    file: string; items: { code: string; title: string; summary: string;
      auto: boolean; dead: boolean }[] }>('/api/rules/doc', undefined, 60000),
  llmConfig: (data: any) =>
    req<any>('/api/llm/config', { method: 'POST', body: JSON.stringify(data) }),
  /** 2026-12-12：大模型「测试连接」—— 用输入框里（未保存）的 Key 发一次最小会话 */
  llmTest: (data: { api_key?: string; model?: string; base_url?: string }) =>
    req<{ ok: boolean; ms: number; model: string; base_url: string; key_source: string;
          reply?: string; error?: string;
          usage?: { prompt_tokens?: number; completion_tokens?: number; total_tokens?: number } }>(
      '/api/llm/test', { method: 'POST', body: JSON.stringify(data) }, 35000),
  cleanupScan: () =>
    req<{ disk_free_gb: number; items: { path: string; kind: string; store: string;
      size: number; mtime: string }[] }>('/api/cleanup/scan', undefined, 120000),
  health: () => req<Health>('/api/system/health'),
  jobs: () => req<Job[]>('/api/jobs'),
  jobThumb: (need: string, name = '主图1.jpg', size = 120) =>
    withTok(`/api/jobs/${need}/thumb?name=${encodeURIComponent(name)}&size=${size}`),
  job: (need: string) => req<JobDetail>(`/api/jobs/${need}`),
  outputs: (need: string) => req<OutFile[]>(`/api/jobs/${need}/outputs`),
  packUrl: (need: string, imagesOnly: boolean) =>
    withTok(`/api/jobs/${need}/pack${imagesOnly ? '?images_only=1' : ''}`),
  task: (tid: string) =>
    req<{ id: string; need: string; only: string; kind?: string; status: 'running' | 'ok' | 'failed'; log: string; t0: number; t1?: number; result?: any }>(
      `/api/tasks/${tid}`),
  confirmDelivery: (need: string, cleanPsd: boolean, manualOk?: boolean) =>
    req<{ ok: boolean; moved: number; dest: string; background?: boolean }>(`/api/jobs/${need}/confirm`,
      { method: 'POST', body: JSON.stringify({ clean_psd: cleanPsd, manual_ok: !!manualOk }) }, 60000),
  runStatus: (need: string) =>
    req<{ running: boolean; status?: string; position?: number; runId?: string;
          elapsed?: number; kind?: string; only?: string }>(`/api/jobs/${need}/run`),
  /** 单张出图：上传素材 → 出图 */
  // ── 视频制作（独立页面，2026-12-05）：上传多张图 → 同一引擎出片 ──
  videoStudioUpload: (files: File[]) => {
    const fd = new FormData()
    files.forEach(f => fd.append('files', f))
    const _t2 = getToken()
    return fetch(`${BASE}/api/video-studio`, {
      method: 'POST', body: fd,
      headers: _t2 ? { Authorization: `Bearer ${_t2}` } : undefined,
    })
      .then(async r => {
        const t = await r.text()
        if (!r.ok) { try { throw new Error(JSON.parse(t).detail) } catch (e: any) { if (e?.message) throw e; throw new Error(t.slice(0, 200)) } }
        return JSON.parse(t)
      })
  },
  videoStudioMake: (id: string) => req<any>(`/api/video-studio/${id}/make`, { method: 'POST' }),
  // 轮询用：12s 超时（默认 45s 会让 2.5s 轮询堆积，页面看起来「卡住」）
  videoStudioState: (id: string) => req<any>(`/api/video-studio/${id}`, undefined, 12000),
  videoStudioList: () => req<{ items: any[]; max?: number; outDir?: string }>('/api/video-studio'),
  videoStudioDelete: (id: string) => req<{ ok: boolean }>(`/api/video-studio/${id}`, { method: 'DELETE' }),

  singleUpload: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    const _t = getToken()
    return fetch(`${BASE}/api/single/upload`, {
      method: 'POST', body: fd,
      headers: _t ? { Authorization: `Bearer ${_t}` } : undefined,
    })
      .then(r => r.json() as Promise<{ ok: boolean; path: string; name: string }>)
  },
  singleShot: (body: { img: string; master: string; ratio: string; title?: string;
    sub?: string; name?: string; flame?: string; sku_flame?: string;
    /** 单张 SKU（master=SKU）用：颜色名称 / 数量 / 权益文案，留空=母版原文 */
    sku_color?: string; sku_qty?: string; sku_benefit?: string }) =>
    req<{ ok: boolean; runId: string; already: boolean; position: number; jpg: string }>(
      '/api/single', { method: 'POST', body: JSON.stringify(body) }, 60000),
  /** 成品图加火球：模板候选（只列有火焰组的母版） */
  mastersWithFlames: () => req<{ items: { code: string; flames: number; kind?: string }[] }>(
    '/api/masters/with-flames'),
  /** 成品图加火球：成品图铺满母版画布 + 第 N 套火焰组 → JPG + PSD */
  // ── 套装需求清单（E274）──
  suitReqList: (q = '') =>
    req<{ ok: boolean; items: any[] }>(`/api/suit-requirements?q=${encodeURIComponent(q)}`),
  suitReqDetail: (need: string) =>
    req<{ ok: boolean; item: any }>(`/api/suit-requirements/${encodeURIComponent(need)}`),
  suitReqCreate: (body: any) =>
    req<{ ok: boolean; item: any }>('/api/suit-requirements',
      { method: 'POST', body: JSON.stringify(body) }),
  suitReqUpdate: (need: string, body: any) =>
    req<{ ok: boolean; item: any }>(`/api/suit-requirements/${encodeURIComponent(need)}`,
      { method: 'PATCH', body: JSON.stringify(body) }),
  suitReqDelete: (need: string) =>
    req<{ ok: boolean }>(`/api/suit-requirements/${encodeURIComponent(need)}`,
      { method: 'DELETE' }),

  // ── 套装套版（E273）──
  suitUpload: (kind: 'top' | 'bot', file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return req<{ ok: boolean; path: string; name: string; kind: string }>(
      `/api/suit/upload?kind=${kind}`, { method: 'POST', body: fd })
  },
  suitTemplates: () =>
    req<{ ok: boolean; templates: { name: string; w: number; h: number; avail: number;
      pad_l: number; pad_r: number; gap: number; flat?: boolean; bg?: string }[] }>(
      '/api/suit/templates'),
  /** 套装模板选项（读 套装模板 目录：主图/视频图2-5） */
  suitTemplateOptions: () =>
    req<{ ok: boolean; root: string; 主图: string[]; 视频图2: string[]; 视频图3: string[];
          视频图4: string[]; 视频图5: string[] }>('/api/suit-templates'),
  /** 套装「出整套」：入队 kind=suit（主图1-5/视频图1-5/长图/白底/透明/SKU） */
  suitReqRun: (need: string) =>
    req<{ ok: boolean; rid: string; outdir: string }>(
      `/api/suit-req/${encodeURIComponent(need)}/run`, { method: 'POST' }, 60000),
  suitReqOutputs: (need: string) =>
    req<{ ok: boolean; outdir: string; exists: boolean; run: any;
          items: { name: string; group: string; path: string; size: number; mtime: string }[] }>(
      `/api/suit-req/${encodeURIComponent(need)}/outputs`),
  suitBuild: (body: { top: string; bot: string; templates: string[]; name?: string }) =>
    req<{ ok: boolean; outdir: string;
      outs: { tpl: string; psd: string; jpg: string; png?: string; flat?: boolean }[];
      seconds: number; log: string }>('/api/suit/build',
      { method: 'POST', body: JSON.stringify(body) }, 600000),

  singleAddFlame: (body: { img: string; master: string; flame: string; fit?: string;
    name?: string }) =>
    req<{ ok: boolean; jpg: string; psd: string; log: string; error: string }>(
      '/api/single/add-flame', { method: 'POST', body: JSON.stringify(body) }, 600000),
  /** 单条队列记录（单步重出轮询用） */
  run: (rid: string) =>
    req<{ id: string; need: string; kind: string; only: string; status: string;
      error: string; started_at?: string; finished_at?: string; log: string }>(
      `/api/runs/${encodeURIComponent(rid)}`, undefined, 30000),
  /** 撤销排队（只对 queued 有效） */
  cancelRun: (need: string) =>
    req<{ ok: boolean; runId: string }>(`/api/jobs/${need}/cancel`,
      { method: 'POST' }, 30000),
  /** 一键撤销全部排队（正在出图的不撤） */
  cancelQueuedAll: () =>
    req<{ ok: boolean; count: number; needs: string[] }>(`/api/runs/cancel_queued`,
      { method: 'POST' }, 60000),
  runAll: (need: string, keepPsd = true) =>
    req<{ ok: boolean; runId: string; already?: boolean; position?: number; status?: string }>(
      `/api/jobs/${need}/run`,
      { method: 'POST', body: JSON.stringify({ keep_psd: keepPsd }) }, 180000),   // 入队前会先跑 --plan 查缺料
  /** 批量整套出图：一次给多套入队（2026-11-27 厅长）；缺料/已在队列的由后端跳过并回报 */
  batchRun: (needs: string[], keepPsd = true) =>
    req<{ ok: boolean; queued: { need: string; runId: string; already: boolean }[];
          skipped: { need: string; reason: string }[];
          count: number; skipCount: number; position: number }>(
      `/api/jobs/batch_run`,
      { method: 'POST', body: JSON.stringify({ needs, keep_psd: keepPsd }) }, 120000),
  tagTexts: (need: string) =>
    req<TagTextsResp>(`/api/jobs/${encodeURIComponent(need)}/tagtexts`, undefined, 30000),
  shiftBase: (need: string, image: string, dx: number, mode: ShiftMode = 'base') =>
    req<{ ok: boolean; runId: string }>(
      `/api/jobs/${encodeURIComponent(need)}/shift-base?image=${encodeURIComponent(image)}&dx=${dx}&mode=${mode}`,
      { method: 'POST' },
    ),
  /** 单张重出；shiftDx 正=底图主体右移、负=左移（2026-11-26 厅长，与修复工单同一套位移）
   *  2026-12-03：`running=true` = 这张正在跑，本次位移没生效（前端必须提示，不能报成功） */
  rerun: (need: string, only: string, shiftDx?: number | null,
          flame?: string, skuFlame?: string) =>
    req<{ ok: boolean; runId: string; already: boolean; running?: boolean;
          note?: string; shiftDx?: number }>(
      `/api/jobs/${need}/rerun?only=${encodeURIComponent(only)}`
      + (shiftDx ? `&shift_dx=${shiftDx}` : '')
      + (flame && flame !== '默认' ? `&flame=${encodeURIComponent(flame)}` : '')
      + (skuFlame && skuFlame !== '默认' ? `&sku_flame=${encodeURIComponent(skuFlame)}` : ''),
      { method: 'POST' }
    ),
  plan: (need: string) => req<{ ok: boolean; text: string }>(`/api/jobs/${need}/plan`, { method: 'POST' }),
  /** E229：补料后只重出「上次因缺料跳过」的那几张 */
  rerunMissing: (need: string) =>
    req<{ ok: boolean; runId: string; already: boolean; files: string[]; count: number }>(
      `/api/jobs/${encodeURIComponent(need)}/rerun_missing`, { method: 'POST' }),
  /** E233：把成品目录里的 视频图1..5 合成 视频.mp4（本地出片，不回写飞书） */
  makeVideo: (need: string) =>
    req<{ ok: boolean; runId: string; already: boolean; outDir: string }>(
      `/api/jobs/${encodeURIComponent(need)}/video`, { method: 'POST' }),
  config: () => req<ConfigData>('/api/config'),
  saveConfig: (values: Record<string, any>) =>
    req<{ ok: boolean; saved: Record<string, any>; message: string }>('/api/config',
      { method: 'POST', body: JSON.stringify({ values }) }),
  mastersLibrary: (cls: string, q = '') =>
    req<MasterLibrary>(`/api/masters/library?cls=${encodeURIComponent(cls)}&q=${encodeURIComponent(q)}`),
  // 需求清单：只给模板编号取缩略图（kind: main / v2 / v3）
  tplThumb: (code: string, kind: string, size = 120) =>
    withTok(`${BASE}/api/masters/thumb_by_code?code=${encodeURIComponent(code)}&kind=${encodeURIComponent(kind)}&size=${size}`),
  /** 套装成品缩略图（服务端缓存的 360px 小图，别在列表里直连 G: 原图） */
  suitThumb: (need: string, group: string, name: string, size = 360) =>
    withTok(`/api/suit-req/${encodeURIComponent(need)}/thumb`
      + `?name=${encodeURIComponent(name)}&group=${encodeURIComponent(group)}&size=${size}`),
  /** 套装模板缩略图（kind: main / v2 / v3 / v4 / v5） */
  suitTplThumb: (code: string, kind: string, size = 240) =>
    withTok(`${BASE}/api/suit/tpl-thumb?code=${encodeURIComponent(code)}`
      + `&kind=${encodeURIComponent(kind)}&size=${size}`),
  masterThumb: (cls: string, name: string, size = 360) =>
    withTok(`/api/masters/thumb?cls=${encodeURIComponent(cls)}&name=${encodeURIComponent(name)}&size=${size}`),
  psRestart: () => req<{ ok: boolean; state: string; msg?: string }>('/api/system/ps/restart', { method: 'POST' }),
  mastersVerify: () => req<{ ok: boolean; text: string }>('/api/system/masters/verify'),
  feishuStatus: (force = false) =>
    req<{ cached: boolean; data: Record<string, string>; error?: string }>(
      `/api/feishu/status${force ? '?force=1' : ''}`, undefined, 90000),
  materialCheck: (need: string, src: string) =>
    req<{ taskId: string; src: string }>(
      `/api/jobs/${need}/material/check?src=${encodeURIComponent(src)}`, { method: 'POST' }
    ),
  upload: (need: string, files: { name: string; kind: string }[]) =>
    req<{ ok: boolean }>(`/api/jobs/${need}/upload`, { method: 'POST', body: JSON.stringify({ files }) }),
  handbook: () => req<Handbook>('/api/handbook'),
  jobRow: (need: string) => req<JobRow>(`/api/jobs/${need}/row`),
  templateSlots: (code: string) => req<TemplateSlots>(`/api/templates/${encodeURIComponent(code)}/slots`),
  // 2026-12-23：小图上传框（模板小图槽位数 / staging 上传 / 素材目录读写）
  templateImageSlots: (code: string, ratio = '1:1') =>
    req<ImageSlotInfo>(`/api/templates/${encodeURIComponent(code)}/image_slots?ratio=${encodeURIComponent(ratio)}`),
  stagingUpload: (files: File[]) => {
    const fd = new FormData()
    files.forEach(f => fd.append('files', f))
    return uploadReq<StagingUploadResp>('/api/staging/upload', fd)
  },
  reqMaterials: (need: string) =>
    req<MaterialsResp>(`/api/requirements/${encodeURIComponent(need)}/materials`),
  reqMaterialUpload: (need: string, slot: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return uploadReq<{ ok: boolean; item: MaterialItem }>(
      `/api/requirements/${encodeURIComponent(need)}/material?slot=${encodeURIComponent(slot)}`, fd)
  },
  reqMaterialDelete: (need: string, path: string) =>
    req<{ ok: boolean; trash: string }>(
      `/api/requirements/${encodeURIComponent(need)}/material?path=${encodeURIComponent(path)}`,
      { method: 'DELETE' }),
  preflight: (payload: { need?: string; row?: Record<string, any>; src?: string }) =>
    req<any>('/api/preflight', { method: 'POST', body: JSON.stringify(payload) }),
  // 档口编码（新建需求下拉用）
  stores: (q = '') => req<StoreRow[]>(`/api/stores?q=${encodeURIComponent(q)}`, undefined, 60000),
  saveStore: (body: { name: string; code: string; note?: string }) =>
    req<{ ok: boolean; name: string; code: string }>('/api/stores',
      { method: 'POST', body: JSON.stringify(body) }),
  deleteStore: (name: string) =>
    req<{ ok: boolean; deleted: number }>(`/api/stores/${encodeURIComponent(name)}`,
      { method: 'DELETE' }),
  templateOptions: () => req<{ masters: any[]; v3: string[]; flame: string[]; flame_main: string[]; stale_count: number; fresh_count: number; source: string }>('/api/templates/options'),
  // 主图火焰组：按模板 spec 实际套数返回，带每套预览图 URL
  parseTemplateSpec: (code: string) =>
    req<{ ok: boolean; cached: boolean; ms: number }>(
      `/api/templates/${encodeURIComponent(code)}/spec`,
      { method: 'POST' }, 120000),
  templateFlames: (code: string) =>
    req<{ code: string; count: number; items: { value: string; label: string; thumb: string }[] }>(
      `/api/templates/${encodeURIComponent(code)}/flames`),
  // v=2：2026-11-23 火焰缩略图从「整张主图」改成「只截火焰」，URL 必须换版本，
  // 否则浏览器按 max-age=86400 继续用旧图（用户亲眼看到的就是缓存的旧图）
  flameThumb: (code: string, n: number, size = 120) =>
    withTok(`${BASE}/api/masters/flame_thumb?code=${encodeURIComponent(code)}&n=${n}&size=${size}&v=2`),
  // 火焰组件图库：直接读 psd母版/主图火焰组件、SKU模板 下的 <编号>.png（2026-12-02 厅长）
  flameLibrary: (kind: 'main' | 'sku' = 'main') =>
    req<{ kind: string; dir: string; count: number; items: { value: string; label: string; thumb: string; full: string }[] }>(
      `/api/masters/flame_library?kind=${kind}`),
  flamePic: (n: number, size = 200, crop = false, kind: 'main' | 'sku' = 'main') =>
    withTok(`${BASE}/api/masters/flame_pic?kind=${kind}&n=${n}&size=${size}${crop ? '&crop=1' : ''}`),

  // ── 登录 / 用户 / 角色（RBAC）────────────────────────────────────────
  login: (username: string, password: string, remember?: boolean) =>
    req<{ ok: boolean; token: string; expiresAt: number; user: AuthUser;
          perms: string[]; permCatalog: PermItem[] }>(
      '/api/auth/login', { method: 'POST', body: JSON.stringify({ username, password, remember }) }),
  logout: () => req<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),
  me: () => req<{ user: AuthUser | null }>('/api/auth/me'),
  owners: () => req<{ items: { id: string; username: string; display_name: string; role?: string }[] }>('/api/meta/owners'),
  statsWorkload: (p: { date_from?: string; date_to?: string; owner?: string } = {}) => {
    const qs = Object.entries(p).filter(([, v]) => v !== undefined && v !== '')
      .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`).join('&')
    return req<any>('/api/stats/workload' + (qs ? `?${qs}` : ''))
  },
  permCatalog: () => req<{ items: PermItem[] }>('/api/auth/perm_catalog'),
  roles: () => req<{ items: RoleRow[] }>('/api/roles'),
  roleCreate: (body: { name: string; label: string; perms: string[] }) =>
    req<RoleRow>('/api/roles', { method: 'POST', body: JSON.stringify(body) }),
  roleUpdate: (id: string, body: { name?: string; label: string; perms: string[] }) =>
    req<RoleRow>(`/api/roles/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  roleDelete: (id: string) => req<{ ok: boolean }>(`/api/roles/${id}`, { method: 'DELETE' }),
  users: () => req<{ items: UserRow[]; roles: RoleRow[] }>('/api/users'),
  userCreate: (body: { username: string; password: string; display_name?: string; role_id: string }) =>
    req<UserRow>('/api/users', { method: 'POST', body: JSON.stringify(body) }),
  userUpdate: (id: string, body: { display_name?: string; role_id?: string; active?: boolean }) =>
    req<UserRow>(`/api/users/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  userPassword: (id: string, password: string) =>
    req<{ ok: boolean }>(`/api/users/${id}/password`,
      { method: 'POST', body: JSON.stringify({ password }) }),
  userDelete: (id: string) => req<{ ok: boolean }>(`/api/users/${id}`, { method: 'DELETE' }),

  // ── 上架信息（2026-12-12 厅长）：需求清单里点「同步到上架信息」带过来 ──────
  listing: () => req<{ items: ListingRow[]; count: number }>('/api/listing'),
  listingCategories: () => req<string[]>('/api/meta/listing-categories'),
  listingCreate: (data: Pick<ListingRow, 'store' | 'style' | 'category' | 'colors' | 'out_dir'> &
    Partial<Pick<ListingRow, 'code' | 'goods_code' | 'price_normal' | 'price_fleece'>>) =>
    req<{ item: ListingRow }>('/api/listing', { method: 'POST', body: JSON.stringify(data) }),
  listingAutomationAction: (action: 'generate' | 'queue' | 'preflight', ids: string[]) =>
    req<{ accepted: string[]; rejected: { id: string; need?: string; message: string; preflight_failed?: boolean }[] }>(
      '/api/listing/automation/actions/' + action, { method: 'POST', body: JSON.stringify({ ids }) }, 120000),
  listingParseDirectory: (path: string) =>
    req<ListingDirectoryScan>('/api/listing/automation/parse', { method: 'POST', body: JSON.stringify({ path }) }),
  listingAutomationDetail: (need: string, run = '') =>
    req<ListingAutomationDetailData>('/api/listing/automation/details/' + encodeURIComponent(need) + '?run=' + encodeURIComponent(run)),
  listingAutomationPreview: (id: string, kind: string) =>
    req<{name: string; label: string; text?: string; sheets?: {name: string; thead: string; tbody: string}[]}>(
      '/api/listing/automation/artifacts/' + encodeURIComponent(id) + '/' + encodeURIComponent(kind) + '?view=true'),
  listingAutomationDownload: (id: string, kind: string) =>
    withTok(BASE + '/api/listing/automation/artifacts/' + encodeURIComponent(id) + '/' + encodeURIComponent(kind)),
  listingSync: (needs: string | string[]) =>
    req<{ ok: boolean; count: number; created: boolean; item: ListingRow;
      items: { need: string; created: boolean; item: ListingRow }[];
      skipped: { need: string; reason: string }[]; skipCount: number }>(
      '/api/listing/sync', { method: 'POST', body: JSON.stringify({ needs: typeof needs === 'string' ? [needs] : needs }) }, 60000),
  listingUpdate: (id: string, patch: Partial<ListingRow>) =>
    req<{ item: ListingRow; diff: any }>(`/api/listing/${id}`,
      { method: 'PATCH', body: JSON.stringify(patch) }),
  listingDelete: (id: string) =>
    req<{ ok: boolean; deleted: number }>(`/api/listing/${id}`, { method: 'DELETE' }),
  listingBatchDelete: (ids: string[]) =>
    req<{ ok: boolean; count: number; skipCount: number;
      skipped: { id: string; reason: string }[] }>('/api/listing/batch_delete',
      { method: 'POST', body: JSON.stringify({ ids }) }, 120000),
}

/** 上架信息：一条需求对应一条（need 唯一，重复同步=更新前六个字段） */
export interface ListingRow {
  id: string
  need: string
  /** 创建人（需求的新建人） */
  created_by: string
  store: string
  style: string
  category: string
  source: 'sync' | 'manual'
  /** 编码：通用 / 班尼路（''=未选） */
  code: string
  /** 商品编码（人填） */
  goods_code: string
  colors: string[]
  /** 成品路径 */
  out_dir: string
  /** 待上架 / 已上架 / 暂缓 */
  status: string
  /** 常规拿货价（元，空表示未登记） */
  price_normal: string
  /** 加绒拿货价（元，空表示未登记） */
  price_fleece: string
  note: string
  synced_at: string
  synced_by: string
  updated_at: string
  owner_id?: string
  owner_name?: string
  automation?: ListingAutomationSummary | null
  stale?: boolean
}

export interface ListingAutomationSummary {
  gen_status: string
  material_step?: number
  material_error?: string
  status: string
  queue_state?: string
  queue_error?: string
  product_id?: string
}

export interface ListingArtifact { kind: string; label: string; name: string; size: number }
export interface ListingDirectoryScan {
  path_norm: string
  stall: string
  style_no: string
  colors: { name: string; fleece: boolean }[]
  scan: {
    exists: boolean; main: number; t34: number; detail: number; tag: boolean; white: boolean; video: boolean
    size_imgs: string[]; size_img_state: string; error_kind: string; errors: string[]
  }
}

export interface ListingPreflight {
  ok: boolean
  checked_at: string
  stale?: boolean
  counts?: { main: number; detail: number; sku: number; sku_expected: number }
  issues: { group: string; message: string }[]
}

export interface ListingAutomationDetailData {
  linked: boolean
  row?: ListingRow
  summary?: ListingAutomationSummary | null
  stale?: boolean
  preflight?: ListingPreflight | null
  error?: string
  artifacts?: ListingArtifact[]
  logs?: {
    status?: string; active?: boolean; selected?: string; error?: string;
    lines?: string[]; runs?: { id: string; label: string }[];
    progress?: { pct: number; stage: string }
  }
}

export interface PermItem { key: string; label: string; group: string }
export interface RoleRow {
  id: string; name: string; label: string; perms: string[]; builtin: boolean
}
export interface AuthUser {
  id: string; username: string; display_name: string; role: string; roleLabel: string
  perms: string[]; active: boolean; created_at: string; last_login: string
}
export interface UserRow {
  id: string; username: string; display_name: string; role: string; roleLabel: string
  role_id?: string; active: boolean; created_at: string; last_login: string
}

export const fmtSec = (s?: number | null) =>
  !s ? '—' : `${Math.floor(s / 60)}′${String(Math.round(s % 60)).padStart(2, '0')}″`

export const fmtSize = (n: number) =>
  n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`

export const STATUS_META: Record<JobStatus, { color: string; text: string }> = {
  queued: { color: 'default', text: '排队中' },
  running: { color: 'processing', text: '出图中' },
  blocked: { color: 'error', text: '需补料' },
  done: { color: 'success', text: '已完成' },
  failed: { color: 'error', text: '失败' },
  idle: { color: 'default', text: '未开跑' },
  remote: { color: 'default', text: '本机无成品' },
  review: { color: 'warning', text: '待确认' }
}
