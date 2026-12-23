/**
 * 当前激活的页签路径（App.tsx 的 Tabs 会同时挂载多个页面，切走只隐藏不卸载）。
 *
 * 2026-12-03：厅长开了 10 个需求页签，每个页面 5 秒轮询一次 → 每 5 秒 30+ 请求，
 * 出图时后端被拖到 20 秒不响应（前端弹「后台 20 秒没响应」）。
 * 轮询时用它判断「自己是不是当前页签」：非激活页签降频到 30 秒。
 */
let active = ''

export const setActivePath = (p: string) => { active = String(p || '') }
export const getActivePath = () => active
