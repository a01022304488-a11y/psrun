import React from 'react'
import { Typography } from 'antd'

const { Text } = Typography

/** 字段名 → 中文（操作记录里不再出现 status / master 这种英文） */
export const FIELD_CN: Record<string, string> = {
  need: '需求编号', style: '款号', store: '档口', colors: '颜色',
  master: '主图1模板', v2tpl: '视频图2模板', v3tpl: '视频图3模板',
  flame: '主图火焰组件', size: '输出尺寸', src: '素材路径',
  copy_title: '主图文案', copy_sub: '副文案', copy_v2: '视频图2文案',
  fabric_tag: '吊牌面料成分', fabric_body: '整体面料成分',
  priority: '优先级', note: '备注', keep_psd: '保留 PSD',
  status: '状态', code: '编码', name: '档口名',
}

const STATUS_CN: Record<string, string> = {
  new: '未开始', queued: '排队中', running: '出图中', review: '待验收',
  done: '已完成', failed: '失败', void: '已作废', blocked: '需补料',
  remote: '本机无成品', cancelled: '已撤销', ok: '成功', idle: '未开跑',
}

export const ACTION_CN: Record<string, string> = {
  'requirement.create': '新建需求',
  'requirement.update': '修改需求',
  'requirement.void': '作废需求',
  'run.enqueue': '入队出图',
  'run.cancel': '撤销排队',
  'delivery.confirm': '确认交付',
  'delivery.clean': '后台清理 PSD',
  'recycle.restore': '从回收站还原',
  'recycle.purge': '彻底删除',
  'store.upsert': '保存档口',
  'store.delete': '删除档口',
  'config.update': '改配置',
}

export function fieldCN(k: string) {
  return FIELD_CN[k] || k
}

/** 操作人：system / seed:feishu 这类内部名字换成中文 */
export function actorCN(a?: string) {
  const s = String(a || '').trim()
  if (!s) return '—'
  if (s === 'system') return '系统'
  if (s.startsWith('seed:')) {
    const src = s.slice(5)
    return src === 'feishu' ? '飞书导入' : `导入(${src})`
  }
  return s
}

/** 字段值：状态转中文、数组拼「/」、空值写「（空）」 */
export function fmtVal(field: string, v: any): string {
  if (v === null || v === undefined || v === '') return '（空）'
  if (field === 'status') return STATUS_CN[String(v)] || String(v)
  if (field === 'keep_psd') return Number(v) ? '是' : '否'
  if (Array.isArray(v)) return v.length ? v.join(' / ') : '（空）'
  if (typeof v === 'object') return JSON.stringify(v)
  return String(v)
}

/** 一句话说明：把「入队: step X」「修改需求 220：status」这类内部写法翻成人话 */
export function humanSummary(a: any): string {
  let s = String(a?.summary || a?.action || '').trim()

  // 入队类：full = 整套，step = 单张重出
  let m = s.match(/^入队[:：]\s*(full|step)\s*(.*)$/i)
  if (m) {
    const what = (m[2] || '').trim()
    if (/^full/i.test(m[1])) return '开始整套出图'
    if (what) return `重出「${what}」`
    return '重出单张'
  }

  // 修改需求 220：status  →  修改需求 220：状态
  m = s.match(/^(修改需求\s*\d+)\s*[:：]\s*(.+)$/)
  if (m) {
    const keys = Object.keys(a?.after_json || {})
    const names = (keys.length ? keys : m[2].split(/[、,，]/)).map(fieldCN)
    return `${m[1]}：${names.join('、')}`
  }

  // 确认交付 220（清理 PSD 18 个 → D:\...）→ 只留张数
  m = s.match(/^(确认交付\s*\d+)[（(]清理 PSD\s*(\d+)\s*个[^）)]*[）)]/)
  if (m) return `${m[1]}：${m[2]} 个 PSD 移到回收站`

  // 兜底：把裸露的英文状态词换掉（"status \"review\" → \"done\"" 这种）
  s = s.replace(/\bstatus\b/gi, '状态')
  Object.keys(STATUS_CN).forEach(k => {
    s = s.replace(new RegExp(`(["'])${k}\\1`, 'g'), STATUS_CN[k])
  })
  s = s.replace(/\bfull\b/gi, '整套').replace(/\bstep\b/gi, '单张')
  return s
}

/** 字段级改动：状态：待验收 → 已完成 */
export function AuditDiff({ before, after }: { before: any; after: any }) {
  if (!before || !after) return null
  const keys = Object.keys(after)
  if (!keys.length) return null
  return (
    <div style={{ fontSize: 12, lineHeight: 1.9 }}>
      {keys.map(k => (
        <div key={k}>
          <Text type="secondary">{fieldCN(k)}</Text>
          <span style={{ margin: '0 6px', color: '#cf1322' }}>{fmtVal(k, before?.[k])}</span>
          <span style={{ color: '#bfbfbf' }}>→</span>
          <span style={{ marginLeft: 6, color: '#389e0d' }}>{fmtVal(k, after?.[k])}</span>
        </div>
      ))}
    </div>
  )
}
