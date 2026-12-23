import type { ListingAutomationSummary, ListingRow } from './api'

export interface StatusMeta { text: string; color: string }

/** 上架状态（统一口径）：待上架=黄 / 上架中=蓝 / 上架成功=绿 / 上架失败=红 */
export function autoStatus(a?: ListingAutomationSummary | null): StatusMeta {
  const q = String(a?.queue_state || '')
  const s = String(a?.status || '')
  if (q === 'published' || s === '已发布（下架）' || s === '已上架') return { text: '上架成功', color: 'green' }
  if (q === 'queued' || q === 'launching' || q === 'running'
    || s === '上架中' || s === '排队中' || s === '启动中') return { text: '上架中', color: 'blue' }
  if (q === 'failed' || s === '上架失败') return { text: '上架失败', color: 'red' }
  if (q === 'review' || s === '发布待核对') return { text: '发布待核对', color: 'orange' }
  if (q === 'canceled' || s === '已取消') return { text: '已取消', color: 'default' }
  return { text: '待上架', color: 'gold' }
}

/** 列表行上架状态：自动化状态优先，没有自动化记录时退回人工/历史状态 */
export function listingStatus(r: Pick<ListingRow, 'status' | 'automation'>): StatusMeta {
  if (r.automation) {
    const st = autoStatus(r.automation)
    if (st.text !== '待上架') return st
  }
  const s = String(r.status || '')
  if (s === '已上架') return { text: '上架成功', color: 'green' }
  if (s === '暂缓') return { text: '暂缓', color: 'orange' }
  return { text: '待上架', color: 'gold' }
}

/** 生成表格（资料）状态：待生成=黄 / 生成中=蓝 / 已生成=绿 / 生成失败=红 */
export function genStatusInfo(r: Pick<ListingRow, 'automation'> & { stale?: boolean }): StatusMeta {
  if (r.stale) return { text: '资料待更新', color: 'gold' }
  const g = String(r.automation?.gen_status || '')
  if (g === '已生成') return { text: '已生成', color: 'green' }
  if (g === '生成中') return { text: '生成中', color: 'blue' }
  if (g === '生成失败') return { text: '生成失败', color: 'red' }
  return { text: g || '待生表', color: 'gold' }
}
