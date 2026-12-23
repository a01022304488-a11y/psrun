import React, { useEffect, useMemo, useState } from 'react'
import { Card, Input, Tag, Space, Typography, Alert, Spin, Divider } from 'antd'
import { api, TemplateSlots, RatioSlots, SlotInfo } from '../api'

const { Text } = Typography

type SlotWithChars = SlotInfo & { chars?: string[] }
type RatioWithChars = Omit<RatioSlots, 'slots'> & { slots: SlotWithChars[] }

/** 与后端 suite.bind_new_master 同一套均分算法（4字2层→2+2，5字2层→2+3） */
function allocChars(total: number, caps: number[]): number[] {
  const n = caps.length
  if (!n) return []
  const a = new Array(n).fill(0)
  let left = total
  for (let i = 0; i < n; i++) {
    const want = Math.floor(left / (n - i))
    const take = Math.min(caps[i], Math.max(1, want))
    a[i] = take
    left -= take
  }
  for (let i = 0; i < n && left > 0; i++) {
    const add = Math.min(caps[i] - a[i], left)
    if (add > 0) { a[i] += add; left -= add }
  }
  return a
}

/** 与后端 suite._VERTICAL_TITLE 同名单：只有这几个是双列竖排 */
const VERTICAL_MASTERS = new Set(['M16', 'M25', 'M34', 'M82'])
function baseMaster(m: string) {
  return String(m || '').replace(/_(?:3比4|2比3)$/, '')
}

/**
 * 槽位接口按「层名顺序」返回，不是视觉顺序（M06 会给出 01,02,04,03,05）。
 * 这里按与后端 bind_new_master 同一套规则重排：
 *   横排 = y 聚行（±15px）→ 行内按 x；竖排 = 按中心 x 分列（>40px）→ 列内按 y。
 * 分配字符必须用这个顺序，否则预览和真实出图对不上。
 */
function visualOrder(slots: SlotInfo[], master: string): SlotInfo[] {
  if (!slots.length) return []
  const items = slots.map((s, i) => ({
    s, i,
    x: Number(s.bounds?.[0] ?? 0),
    y: Number(s.bounds?.[1] ?? 0),
    cx: (Number(s.bounds?.[0] ?? 0) + Number(s.bounds?.[2] ?? 0)) / 2,
  }))
  if (VERTICAL_MASTERS.has(baseMaster(master))) {
    const byX = [...items].sort((a, b) => a.cx - b.cx || a.i - b.i)
    const cols: (typeof items)[] = [[byX[0]]]
    for (const it of byX.slice(1)) {
      const cur = cols[cols.length - 1]
      if (it.cx - cur[cur.length - 1].cx > 40) cols.push([it])
      else cur.push(it)
    }
    return cols.flatMap((c) => c.sort((a, b) => a.y - b.y || a.i - b.i).map((v) => v.s))
  }
  const byY = [...items].sort((a, b) => a.y - b.y || a.x - b.x || a.i - b.i)
  const rows: (typeof items)[] = []
  for (const it of byY) {
    const last = rows[rows.length - 1]
    if (last && Math.abs(it.y - last[0].y) <= 15) last.push(it)
    else rows.push([it])
  }
  return rows.flatMap((r) => r.sort((a, b) => a.x - b.x || a.i - b.i).map((v) => v.s))
}

/** 单个字格（一个槽位层能放几个字就画几格） */
function Cell({ ch, cap }: { ch: string; cap: number }) {
  const empty = !ch
  return (
    <div style={{
      width: 40, height: 48, border: '1px dashed ' + (empty ? '#d9d9d9' : '#8c8c8c'),
      borderRadius: 4, display: 'flex', alignItems: 'center', justifyContent: 'center',
      fontSize: 20, background: empty ? '#fafafa' : '#fff', color: empty ? '#bfbfbf' : undefined,
      marginRight: 6
    }} title={cap > 1 ? `本层可放 ${cap} 字` : ''}>
      {empty ? '·' : ch}
    </div>
  )
}

function RatioBlock({ r }: { r: RatioWithChars }) {
  // 2026-12-23 厅长：槽位文案框改为**横向**排布（原来每层一行竖着堆，浪费高度）——
  // 各层的字格 + 层名标签并排在一条自动换行的 flex 里。
  return (
    <div style={{ marginBottom: 8 }}>
      <Space size={6} wrap style={{ marginBottom: 6 }}>
        <Tag color="blue">{r.ratio}</Tag>
        <Text type="secondary" style={{ fontSize: 12 }}>
          {r.master} · {r.canvas.join('×')} · {r.lines} 行 · 共 {r.total} 字
        </Text>
      </Space>
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px 18px' }}>
        {r.slots.map((s, i) => (
          <div key={i} style={{ display: 'inline-flex', alignItems: 'center' }}>
            <Space size={0}>
              {Array.from({ length: s.cap }).map((_, k) => (
                <Cell key={k} ch={s.chars?.[k] || ''} cap={s.cap} />
              ))}
            </Space>
            <Text type="secondary" style={{ fontSize: 12, marginLeft: 6, whiteSpace: 'nowrap' }}>
              {s.name} · {s.size}pt · {s.cap} 字
              {s.chars && s.chars.length > s.cap ? <Text type="danger">（超出 {s.chars.length - s.cap}）</Text> : null}
            </Text>
          </div>
        ))}
      </div>
    </div>
  )
}

export default function TitleSlots(props: {
  master: string
  copy: string
  editable?: boolean
  onChange?: (v: string) => void
  /** 槽位数据加载成功后回传，供外层按模板能力控制输入项 */
  onData?: (data: TemplateSlots | null) => void
  /** 输入框标题（默认「主图文案」；视频图2 用「视频图2文案」） */
  label?: string
  /** 主预览用哪个比例（视频图2 实际走 3:4，不指定就用 ratios[0] = 1:1） */
  preferRatio?: string
  /** 2026-12-02 厅长：外层已有「主图文案」输入框时，卡片里不再重复一个（只留槽位格子） */
  hideInput?: boolean
}) {
  const { master, copy, editable, onChange, onData, label = '主图文案', preferRatio, hideInput } = props
  const [data, setData] = useState<TemplateSlots | null>(null)
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState('')
  const [parsing, setParsing] = useState('')

  useEffect(() => {
    if (!master) { setData(null); onData?.(null); return }
    let alive = true
    setLoading(true); setErr(''); setParsing('')
    const load = () => api.templateSlots(master)
    load()
      .then(d => { if (alive) { setData(d); onData?.(d) } })
      .catch(async (e) => {
        // 2026-11-23 用户：没解析过就直接在这里解析（实测约 10–20 秒，之后有缓存）
        const msg = e?.message || String(e)
        if (/还没解析|not found|404/i.test(msg)) {
          if (alive) setParsing('首次解析该模板约需 10–20 秒，以后直接读缓存…')
          try {
            await api.parseTemplateSpec(master)
            const d2 = await load()
            if (alive) { setData(d2); onData?.(d2); setParsing('') }
            return
          } catch (e2: any) {
            if (alive) { setErr('解析失败：' + (e2?.message || e2)); setParsing('') }
            return
          }
        }
        if (alive) { setData(null); onData?.(null); setErr(msg) }
      })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [master])

  const text = (copy || '').replace(/\s+/g, '')

  const filled = useMemo(() => {
    if (!data) return null
    const base = (preferRatio && data.ratios.find(r => r.ratio === preferRatio)) || data.ratios[0]
    if (!base) return null
    // 先按母版阅读顺序重排，再分配字符（与后端 bind_new_master 一致）
    const ordered = visualOrder(base.slots, base.master || master)
    const alloc = allocChars(text.length, ordered.map((s) => s.cap))
    let p = 0
    const slots = ordered.map((s, i) => {
      const n = alloc[i] || 0
      const chars = text.slice(p, p + n).split('')
      p += n
      return { ...s, chars }
    })
    return { ratio: base, alloc, slots, rest: text.slice(p) }
  }, [data, text, preferRatio, master])

  if (!master) return null
  if (parsing) return <Card size="small"><Spin size="small" /> {parsing}</Card>
  if (loading) return <Card size="small"><Spin size="small" /> 读取槽位…</Card>
  if (err) return (
    <Alert type="info" showIcon
      message={`模板 ${master} 还没解析过槽位`}
      description="出图时会自动解析，不影响投料；这里只是预览不到。" />
  )
  if (!data) return null
  if (!data.ratios.some(r => r.slots.length > 0)) {
    return <Alert type="info" showIcon message="该模板没有标题槽位"
      description="可以正常套版出图；主文案不用填，母版标题保持原样。" />
  }

  const _base = (preferRatio && data.ratios.find(r => r.ratio === preferRatio)) || null
  const _caps = _base ? _base.caps : data.common_caps
  const total = _caps ? _caps.reduce((a, b) => a + b, 0) : null
  const over = total !== null && text.length > total
  const under = total !== null && text.length > 0 && text.length < total

  return (
    <Card size="small" title={<Space>标题槽位 <Tag>{master}</Tag>
      {data.consistent
        ? <Tag color="green">{data.ratios.length} 个比例槽位一致</Tag>
        : <Tag color="orange">各比例槽位不同</Tag>}
    </Space>}>
      <Space direction="vertical" size={10} style={{ width: '100%' }}>
        <div>
          {!hideInput && (
            <>
              <Text type="secondary" style={{ fontSize: 12 }}>{label}</Text>
              {editable ? (
                <Input value={copy} onChange={e => onChange?.(e.target.value)}
                  placeholder="例如：宽松直筒" style={{ marginTop: 4 }} />
              ) : (
                <div style={{ marginTop: 4 }}><Text strong>{copy || '（空）'}</Text></div>
              )}
            </>
          )}
          <div style={{ marginTop: hideInput ? 0 : 4 }}>
            <Text type="secondary" style={{ fontSize: 12 }}>
              当前 {text.length} 字{total !== null ? ` / 该模板可放 ${total} 字` : ''}
            </Text>
          </div>
        </div>

        {over && <Alert type="error" showIcon
          message={`超字数：将按槽位容量截断，末行可能断词`}
          description={`模板最多 ${total} 字，当前 ${text.length} 字。建议删到 ${total} 字以内，或换一个槽位更大的模板。`} />}
        {under && <Alert type="warning" showIcon
          message={`字数不足：末行会留空`}
          description={`模板可放 ${total} 字，当前 ${text.length} 字。留空通常没问题，但标题块会比母版窄一些。`} />}

        <Divider style={{ margin: '4px 0' }} />

        {filled && <RatioBlock r={{ ...filled.ratio, slots: filled.slots }} />}

        {data.ratios.length > 1 && (
          <>
            <Text type="secondary" style={{ fontSize: 12 }}>各产出槽位</Text>
            <Space size={[8, 4]} wrap>
              {data.ratios.map(r => (
                <Tag key={r.ratio} color={r.caps.join('+') === (data.common_caps || []).join('+') ? 'default' : 'orange'}>
                  {r.ratio}：{r.caps.join('+')} = {r.total} 字
                </Tag>
              ))}
            </Space>
          </>
        )}

        <Text type="secondary" style={{ fontSize: 12 }}>
          分行由母版槽位决定，字数按「剩余层数均分」（4 字 2 行 → 2+2）。断词需人工判断时，用 TITLE_SPLIT 按款号钉死。
        </Text>
      </Space>
    </Card>
  )
}
