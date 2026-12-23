import { pathToFileURL } from 'url'
import { JSDOM } from 'jsdom'
import fs from 'fs'
import path from 'path'

const dir = 'dist/assets'
const file = fs.readdirSync(dir).find(f => f.endsWith('.js'))

const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>',
  { url: 'http://localhost:8765/', pretendToBeVisual: true })
const w = dom.window
for (const k of Object.getOwnPropertyNames(w)) {
  if (k in globalThis) continue
  try { Object.defineProperty(globalThis, k, { value: w[k], configurable: true, writable: true }) } catch (e) {}
}
for (const k of ['window', 'document', 'navigator', 'localStorage', 'sessionStorage']) {
  try { Object.defineProperty(globalThis, k, { value: w[k], configurable: true }) } catch (e) {}
}
w.matchMedia = (q) => ({ matches: false, media: q, onchange: null,
  addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent() { return false } })
globalThis.matchMedia = w.matchMedia
if (w.ResizeObserver === undefined) {
  w.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} }
}
globalThis.ResizeObserver = w.ResizeObserver

const logs = []
const origErr = console.error
console.error = (...a) => { logs.push(a.map(x => (x && x.stack) ? x.stack : String(x)).join(' ')) }

// 2026-11-23：默认返回 [] 而不是 {}，否则页面 .forEach/.filter 直接炸（冒烟假失败）
const LIST_LIKE = /\/api\/(requirements|jobs|stores|audit|templates|runs)($|\?)/
const payloads = {
  '/api/requirements': '[]',
  '/api/jobs': '[]',
  '/api/stores': '[]',
  '/api/audit': '[]',
  '/api/system/health': JSON.stringify({ ok: true, ps: { running: false }, masters: { count: 0, classes: {} }, disk: { total: 1, free: 1 }, queue: 0, today: { done: 0, failed: 0 }, events: [], python: '3.13', runDir: 'D:/x' })
}
globalThis.fetch = async (u) => {
  const key = Object.keys(payloads).find(k => String(u).includes(k))
  const body = key ? payloads[key] : (LIST_LIKE.test(String(u)) ? '[]' : '{}')
  return { ok: true, status: 200, json: async () => JSON.parse(body), text: async () => body }
}
w.fetch = globalThis.fetch

console.log('importing', file)
try {
  await import(pathToFileURL(path.resolve(dir, file)).href)
  console.log('imported ok')
  await new Promise(r => setTimeout(r, 1000))
  const html = w.document.getElementById('root').innerHTML
  origErr('ROOT 长度:', html.length)
  origErr('渲染片段:', html.slice(0, 200) || '(空)')
} catch (e) {
  origErr('顶层异常:', e && e.message ? e.message : String(e))
}
origErr('---- console.error ----')
console.error = origErr
for (const l of logs.slice(0, 3)) console.log(l.slice(0, 1500))
process.exit(0)
