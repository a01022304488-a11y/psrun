import React, { useState } from 'react'
import { Button, Tooltip, Typography, App as AntApp } from 'antd'
import { CopyOutlined, CheckOutlined } from '@ant-design/icons'

const { Text } = Typography

/**
 * 复制文本到剪贴板。
 * 内网用 http://192.168.x.x:8765 访问时不是安全上下文，navigator.clipboard 不可用，
 * 必须回退 execCommand，否则「一键复制」在同事机器上点了没反应。
 */
export async function copyText(t: string): Promise<boolean> {
  const s = String(t || '')
  if (!s) return false
  if (window.isSecureContext && navigator.clipboard?.writeText) {
    try { await navigator.clipboard.writeText(s); return true } catch { /* 回退 */ }
  }
  const ta = document.createElement('textarea')
  ta.value = s
  ta.setAttribute('readonly', '')
  ta.style.position = 'fixed'
  ta.style.top = '-1000px'
  ta.style.opacity = '0'
  document.body.appendChild(ta)
  ta.select()
  ta.setSelectionRange(0, s.length)
  let ok = false
  try { ok = document.execCommand('copy') } catch { ok = false }
  document.body.removeChild(ta)
  return ok
}

/** 长路径折叠成 `盘符:\…\末两三级`，首尾都保留，中间省略。悬停可看全文。 */
export function compactPath(p: string, keepTail = 3): string {
  const s = String(p || '')
  if (!s) return ''
  const parts = s.split(/[\\/]/).filter(Boolean)
  if (parts.length <= keepTail + 2) return s
  const head = parts[0].endsWith(':') ? parts[0] + '\\' : parts[0] + '\\'
  const tail = parts.slice(-keepTail).join('\\')
  return `${head}…\\${tail}`
}

type Props = {
  value?: string
  /** 行内模式占的最大宽度（px）；不传则填满父容器 */
  width?: number
  /** 块状模式：路径整行展示 + 右侧复制按钮，适合详情页 */
  block?: boolean
  /** 折叠中间段（列表里省地方），默认关 */
  compact?: boolean
  /** 复制按钮前的小标题，如「成品位置」 */
  label?: string
}

/** 路径展示 + 一键复制（复制的是完整路径，不是折叠后的显示文本） */
export default function PathCopy({ value, width, block, compact, label }: Props) {
  const { message } = AntApp.useApp()
  const [done, setDone] = useState(false)
  const v = String(value || '')

  const onCopy = async () => {
    if (!v) return
    const ok = await copyText(v)
    if (ok) {
      setDone(true)
      window.setTimeout(() => setDone(false), 1500)
      message.success('路径已复制，可直接粘贴到资源管理器')
    } else {
      message.error('复制失败，请手动选中路径复制')
    }
  }

  if (!v) return <Text type="secondary">—</Text>

  const btn = (
    <Tooltip title={done ? '已复制' : '复制完整路径'}>
      <Button
        size="small"
        type={block ? 'default' : 'text'}
        icon={done ? <CheckOutlined style={{ color: '#52c41a' }} /> : <CopyOutlined />}
        onClick={onCopy}
        style={block ? { flex: '0 0 auto' } : { flex: '0 0 auto', paddingInline: 6, height: 22 }}
      />
    </Tooltip>
  )

  if (block) {
    return (
      <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
        <div style={{
          flex: 1, minWidth: 0, background: '#fafafa', border: '1px solid #f0f0f0',
          borderRadius: 4, padding: '4px 8px',
        }}>
          {label && <Text type="secondary" style={{ fontSize: 11, marginRight: 6 }}>{label}</Text>}
          <Text code style={{ fontSize: 12, wordBreak: 'break-all' }}>{v}</Text>
        </div>
        {btn}
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 2, maxWidth: width, minWidth: 0 }}>
      <Tooltip title={v}>
        <span style={{
          flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis',
          whiteSpace: 'nowrap', fontSize: 12, color: '#595959',
        }}>
          {compact ? compactPath(v) : v}
        </span>
      </Tooltip>
      {btn}
    </div>
  )
}
