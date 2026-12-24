import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  Card, Table, Tag, Button, Space, Input, InputNumber, Modal, Form, Typography, Empty,
  Tooltip, Drawer, Progress, Statistic, Row, Col, Alert, AutoComplete, Select, Switch, Popover,
  Dropdown, Popconfirm, Image, Tabs, App as AntApp, Checkbox, Radio, DatePicker
} from 'antd'
import {
  PlusOutlined, ReloadOutlined, UploadOutlined, DownloadOutlined, StopOutlined,
  DeleteOutlined, SearchOutlined, EditOutlined, CopyOutlined, PlayCircleOutlined, FileSearchOutlined,
  ThunderboltOutlined, WarningOutlined, ClockCircleOutlined, LoadingOutlined, MoreOutlined,
  CheckCircleOutlined, QuestionCircleOutlined, CloudUploadOutlined
} from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import dayjs, { Dayjs } from 'dayjs'
import { api, Job, Health, Requirement, AuthUser, fmtSec } from '../api'
import TitleSlots from '../components/TitleSlots'
import MaterialRules, { CopyRules } from '../components/MaterialRules'
import TplSelect from '../components/TplSelect'
import SlotEditor, { Slots } from '../components/SlotEditor'
import ImageSlotsUploader from '../components/ImageSlotsUploader'
import MaterialZones from '../components/MaterialZones'
import PathCopy from '../components/PathCopy'

const { Text } = Typography

/** 2026-12-04 厅长：品名单选 → 吊牌执行标准（与 `suite.EXEC_STD` 一一对应）
 *  选中品名后吊牌自动写入对应执行标准；安全类别固定 GB 18401-2010 B类。 */
export const PRODUCT_STD: Record<string, string> = {
  牛仔裤: 'FZ/T 81006-2017',
  休闲裤: 'FZ/T 81007-2022',
  T恤: 'GB/T 22846-2014',
  卫衣: 'FZ/T 73020-2019',
  衬衫: 'GB/T 2660-2017',
  防晒衣: 'GB/T 18830-2009',
  POLO衫: 'GB/T 22849-2014',
  夹克: 'FZ/T 81007-2012',
  背心: 'GB/T 22849-2014',
  针织裤: 'FZ/T 73029-2019',
  '毛衣/针织衫': 'FZ/T 73005-2021',
  羽绒服: 'GB/T 14272-2021',
}
export const SAFETY_CLASS = 'GB 18401-2010 B类'
/** 2026-12-07 厅长：安全类别按品名区分 —— 羽绒服 C类，其余 B类 */
export const SAFETY_BY_PNAME: Record<string, string> = { 羽绒服: 'GB 18401-2010 C类' }
export const safetyClassFor = (p?: string) => SAFETY_BY_PNAME[String(p || '')] || SAFETY_CLASS

/** 视频图3 的固定卡片模板：留空兜底走它们，缩略图取「视频图3」目录 */
const V3_CARDS = ['M01', 'M02', 'M03', 'S01', 'S02']

const STATUS: Record<string, { text: string; color: string }> = {
  new: { text: '未开始', color: 'default' },
  queued: { text: '排队中', color: 'default' },
  running: { text: '出图中', color: 'processing' },
  review: { text: '待验收', color: 'warning' },
  done: { text: '已完成', color: 'success' },
  failed: { text: '失败', color: 'error' },
  blocked: { text: '需补料', color: 'error' },
  void: { text: '作废', color: 'default' },
}

const FILTER_ORDER = ['new', 'queued', 'running', 'blocked', 'review', 'done', 'failed', 'void']

/** 单击变输入框，回车/失焦保存 —— 行内编辑 */
function Editable({ value, onSave, placeholder, ellipsis }: {
  value: string
  onSave: (v: string) => void
  placeholder?: string
  ellipsis?: boolean
}) {
  const [ed, setEd] = useState(false)
  const [v, setV] = useState(value || '')
  useEffect(() => { setV(value || '') }, [value])
  const commit = () => {
    setEd(false)
    if ((v || '') !== (value || '')) onSave(v)
  }
  if (ed) {
    return <Input size="small" autoFocus value={v} placeholder={placeholder}
      onChange={e => setV(e.target.value)} onBlur={commit} onPressEnter={commit} />
  }
  return (
    <Tooltip title={ellipsis ? value : undefined}>
      <div onClick={() => setEd(true)} style={{
        cursor: 'text', minHeight: 22,
        ...(ellipsis ? { maxWidth: 232, overflow: 'hidden', textOverflow: 'ellipsis',
                         whiteSpace: 'nowrap' as const } : {}),
      }}>
        {value || <Text type="secondary">—</Text>}
      </div>
    </Tooltip>
  )
}

/** 火焰组下拉：选项带缩略图，右侧看大图（和主图模板下拉同一套交互）。
 *  两种来源：
 *   - `library`：直接读 `psd母版/主图火焰组件/<编号>.png`，按数字编号显示图片，
 *     不依赖主图模板 spec（2026-12-02 厅长：新建需求按这个目录的编号选）；
 *   - 不传：从当前主图模板 spec 数 `sku火焰加绒-N`，反映该模板真实套数。 */
export function FlameSelect({ master, width = 156, value, onChange, library, cards, extra }: {
  master?: string
  width?: number | string
  value?: string
  onChange?: (v: string) => void
  library?: boolean
  /** 平铺成图片卡片（新建/编辑表单用）：五张图一眼看全，点图即选 */
  cards?: boolean
  /** 额外的前置选项（单张重出用「按需求当前值」）；不传则行为不变 */
  extra?: { value: string; label: string }[]
}) {
  const [items, setItems] = useState<{ value: string; label: string; thumb: string }[]>([])
  const [hover, setHover] = useState('')
  // 2026-12-10 厅长：SKU 模板（master='SKU'）的火焰预览走 **SKU 图库**
  // （psd母版/SKU模板/<N>.png）—— 它的火焰组里是 smartobject 引用，合成缩略图是空白。
  const isSkuTpl = String(master || '').toUpperCase() === 'SKU'
  useEffect(() => {
    let alive = true
    if (library || isSkuTpl) {
      api.flameLibrary(isSkuTpl ? 'sku' : 'main')
        .then(r => { if (alive) setItems(r.items || []) })
        .catch(() => { if (alive) setItems([]) })
      return () => { alive = false }
    }
    if (!master) { setItems([]); return }
    api.templateFlames(master)
      .then(r => { if (alive) setItems(r.items || []) })
      .catch(() => { if (alive) setItems([]) })
    return () => { alive = false }
  }, [master, library, isSkuTpl])
  const opts: { value: string; label: string }[] = [
    ...(extra || []), { value: '', label: '不加（常规款）' }, ...items]
  const cur = hover || String(value || '')
  const curLabel = opts.find(o => String(o.value) === cur)?.label || ''
  /** 缩略图：图库模式只截右下角（火焰 + 徽章，整图缩到 42px 看不出区别） */
  const _lib = library || isSkuTpl
  const _kind = (isSkuTpl ? 'sku' : 'main') as 'main' | 'sku'
  const small = (v: string, size: number) => _lib
    ? api.flamePic(Number(v), Math.max(96, size * 2), true, _kind)
    : api.flameThumb(master || '', Number(v), Math.max(96, size * 2))
  /** 大图：图库模式给整张样张（连裤型和徽章一起看） */
  const big = (v: string) => _lib
    ? api.flamePic(Number(v), 720, false, _kind)
    : api.flameThumb(master || '', Number(v), 420)
  const thumb = (v: string, size: number) => {
    if (extra?.some(e => String(e.value) === v)) {
      return <div style={{
        width: size, height: size, borderRadius: 4, border: '1px dashed #91caff',
        background: '#e6f4ff', display: 'flex', alignItems: 'center',
        justifyContent: 'center', flex: '0 0 auto', color: '#1677ff',
      }}><Text style={{ fontSize: 10, lineHeight: 1, color: '#1677ff' }}>默认</Text></div>
    }
    if (!v) {
      return <div style={{
        width: size, height: size, borderRadius: 4, border: '1px dashed #d9d9d9',
        background: '#fafafa', display: 'flex', alignItems: 'center',
        justifyContent: 'center', flex: '0 0 auto',
      }}><Text type="secondary" style={{ fontSize: 10, lineHeight: 1 }}>常规</Text></div>
    }
    return <img src={small(v, size)} alt={v} style={{
        width: size, height: size, borderRadius: 4, border: '1px solid #f0f0f0',
        objectFit: 'cover', background: '#fafafa', flex: '0 0 auto',
      }} />
  }
  return (
    cards ? (
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
        {[{ value: '', label: '不加（常规款）' }, ...items].map(o => {
          const v = String(o.value ?? '')
          const on = v === String(value ?? '')
          return (
            <div key={v || 'none'} onClick={() => onChange?.(v)}
              style={{ width: 84, cursor: 'pointer' }}>
              <div style={{
                position: 'relative', width: 84, height: 84, borderRadius: 6, overflow: 'hidden',
                border: on ? '2px solid #1677ff' : '1px solid #e5e5e5',
                background: '#fafafa', boxSizing: 'border-box',
              }}>
                {v ? (
                  <img src={small(v, 168)} alt={v}
                    style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }} />
                ) : (
                  <div style={{
                    height: '100%', display: 'flex', alignItems: 'center',
                    justifyContent: 'center', color: '#999', fontSize: 12,
                  }}>无火焰</div>
                )}
                <span style={{
                  position: 'absolute', left: 3, top: 3, padding: '0 5px', borderRadius: 3,
                  background: on ? '#1677ff' : 'rgba(0,0,0,.45)', color: '#fff',
                  fontSize: 11, lineHeight: '17px',
                }}>{v || '—'}</span>
              </div>
              <div style={{
                textAlign: 'center', fontSize: 11, marginTop: 3,
                color: on ? '#1677ff' : '#666',
              }}>{o.label}</div>
            </div>
          )
        })}
        {!items.length && (
          <Text type="secondary" style={{ fontSize: 12, lineHeight: '84px' }}>
            主图火焰组件目录里没有编号图片
          </Text>
        )}
      </div>
    ) : (
    <Select
      value={value} onChange={onChange}
      options={opts}
      placeholder="不加（常规款）"
      style={{ width }}
      popupMatchSelectWidth={false}
      onOpenChange={o => { if (o) setHover(String(value || '')) }}
      labelRender={(p: any) => (
        <Space size={6}>
          {thumb(String(p.value ?? ''), 24)}
          <span>{String(p.label ?? p.value ?? '')}</span>
        </Space>
      )}
      optionRender={(opt: any) => (
        <div onMouseEnter={() => setHover(String(opt.value))}
          style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          {thumb(String(opt.value ?? ''), 42)}
          <span>{opt.label}</span>
        </div>
      )}
      popupRender={(menu) => (
        <div style={{ display: 'flex', alignItems: 'stretch' }}>
          <div style={{ width: 190, flex: '0 0 auto' }}>{menu}</div>
          <div style={{
            width: 236, borderLeft: '1px solid #f0f0f0', padding: 8,
            display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 6,
          }}>
            {cur ? <>
              <img src={big(cur)} alt={cur}
                style={{
                  width: '100%', borderRadius: 6, border: '1px solid #f0f0f0',
                  display: 'block',
                }} />
              <Text type="secondary" style={{ fontSize: 12 }}>
                {curLabel || ('第 ' + cur + ' 套')}
              </Text>
              {_lib && (
                <Text type="secondary" style={{ fontSize: 11 }}>
                  {isSkuTpl ? 'SKU 模板' : '主图火焰组件'} / {cur}.png
                </Text>
              )}
            </> : <Text type="secondary" style={{ fontSize: 12, marginTop: 24 }}>
              {items.length ? '鼠标移到编号上看图'
                : (library ? '主图火焰组件目录里没有编号图片' : '该模板没有火焰组')}
            </Text>}
          </div>
        </div>
      )}
    />
    )
  )
}

/** SKU 火焰组件（飞书同名字段 1/2/3/4/5/否）。
 *  与「主图火焰组件」不同源：这里管 SKU 加绒图开第几套（`SKU图加绒模板-四种.psd` 的 5 组），
 *  同时也是「出不出加绒」的硬前提 —— 选「否」时哪怕颜色里写了「X加绒」也不出加绒图（E107.1）。
 *  2026-12-02：按 `psd母版/SKU模板/<编号>.png` 显示图片。
 *  2026-12-03 厅长：改成和主图火焰组件一样的**下拉 + 右侧大图**（不再平铺图卡）。 */
export function SkuFlameSelect({ width = 170, value, onChange, extra }: {
  width?: number | string
  value?: string
  onChange?: (v: string) => void
  /** 额外的前置选项（单张重出用「按需求当前值」）；不传则行为不变 */
  extra?: { value: string; label: string }[]
}) {
  const [items, setItems] = useState<{ value: string; label: string }[]>([])
  const [hover, setHover] = useState('')
  useEffect(() => {
    let alive = true
    api.flameLibrary('sku')
      .then(r => { if (alive) setItems(r.items || []) })
      .catch(() => { if (alive) setItems([]) })
    return () => { alive = false }
  }, [])
  const opts = [
    ...(extra || []),
    ...items.map(i => ({
      value: i.value,
      label: '第 ' + i.value + ' 套' + (i.value === '5' ? '（默认）' : ''),
    })),
    { value: '否', label: '否（不出加绒 SKU）' },
    { value: '', label: '未填（按第 5 套兜底）' },
  ]
  const cur = hover || String(value ?? '')
  const curLabel = opts.find(o => String(o.value) === cur)?.label || ''
  const isPic = !!cur && cur !== '否'
  const thumb = (v: string, size: number) => {
    if (extra?.some(e => String(e.value) === v)) {
      return <div style={{
        width: size, height: size, borderRadius: 4, border: '1px dashed #91caff',
        background: '#e6f4ff', display: 'flex', alignItems: 'center',
        justifyContent: 'center', flex: '0 0 auto',
      }}><Text style={{ fontSize: 10, lineHeight: 1, color: '#1677ff' }}>默认</Text></div>
    }
    if (!v) {
      return <div style={{
        width: size, height: size, borderRadius: 4, border: '1px dashed #d9d9d9',
        background: '#fafafa', display: 'flex', alignItems: 'center',
        justifyContent: 'center', flex: '0 0 auto',
      }}><Text type="secondary" style={{ fontSize: 10, lineHeight: 1 }}>未填</Text></div>
    }
    if (v === '否') {
      return <div style={{
        width: size, height: size, borderRadius: 4, border: '1px dashed #ffccc7',
        background: '#fff1f0', display: 'flex', alignItems: 'center',
        justifyContent: 'center', flex: '0 0 auto', color: '#cf1322', fontSize: 12,
      }}>否</div>
    }
    return <img src={api.flamePic(Number(v), Math.max(96, size * 2), false, 'sku')} alt={v}
      style={{
        width: size, height: size, borderRadius: 4, border: '1px solid #f0f0f0',
        objectFit: 'cover', background: '#fafafa', flex: '0 0 auto',
      }} />
  }
  return (
    <Select
      value={value} onChange={onChange}
      options={opts}
      placeholder="未填（按第 5 套兜底）"
      style={{ width }}
      popupMatchSelectWidth={false}
      onOpenChange={o => { if (o) setHover(String(value ?? '')) }}
      labelRender={(p: any) => (
        <Space size={6}>
          {thumb(String(p.value ?? ''), 24)}
          <span>{String(p.label ?? p.value ?? '')}</span>
        </Space>
      )}
      optionRender={(opt: any) => (
        <div onMouseEnter={() => setHover(String(opt.value))}
          style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          {thumb(String(opt.value ?? ''), 42)}
          <span>{opt.label}</span>
        </div>
      )}
      popupRender={(menu) => (
        <div style={{ display: 'flex', alignItems: 'stretch' }}>
          <div style={{ width: 210, flex: '0 0 auto' }}>{menu}</div>
          <div style={{
            width: 236, borderLeft: '1px solid #f0f0f0', padding: 8,
            display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 6,
          }}>
            {isPic ? <>
              <img src={api.flamePic(Number(cur), 720, false, 'sku')} alt={cur}
                style={{
                  width: '100%', borderRadius: 6, border: '1px solid #f0f0f0',
                  display: 'block',
                }} />
              <Text type="secondary" style={{ fontSize: 12 }}>
                {curLabel || ('第 ' + cur + ' 套')}
              </Text>
              <Text type="secondary" style={{ fontSize: 11 }}>SKU模板 / {cur}.png</Text>
            </> : <Text type="secondary" style={{ fontSize: 12, marginTop: 24 }}>
              {cur === '否'
                ? '不出加绒 SKU（哪怕颜色写了「加绒」）'
                : (items.length ? '鼠标移到编号上看图' : 'SKU模板 目录里没有编号图片')}
            </Text>}
          </div>
        </div>
      )}
    />
  )
}

type TplKind = 'main' | 'v2' | 'v3'

/** 模板缩略图（只给编号：S06 / M16 …；找不到就显示灰块，不报错） */
function TplThumb({ code, kind }: { code?: string; kind: TplKind }) {
  const [bad, setBad] = useState(false)
  useEffect(() => { setBad(false) }, [code])
  const box: React.CSSProperties = {
    width: 34, height: 34, borderRadius: 4, border: '1px solid #f0f0f0',
    objectFit: 'cover', background: '#fafafa', flex: '0 0 auto',
  }
  if (!code) return null
  if (bad) {
    return <div style={{ ...box, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
      <Text type="secondary" style={{ fontSize: 10 }}>无图</Text></div>
  }
  return (
    <Popover trigger="hover" mouseEnterDelay={0.25} placement="right"
      styles={{ body: { padding: 6 } }}
      content={
        <div style={{ width: 300 }}>
          <img src={api.tplThumb(code, kind, 420)} alt={code}
            style={{ width: '100%', borderRadius: 4, display: 'block' }} />
          <div style={{ textAlign: 'center', fontSize: 12, color: '#999', marginTop: 4 }}>{code}</div>
        </div>
      }>
      <img src={api.tplThumb(code, kind, 96)} alt={code} style={{ ...box, cursor: 'zoom-in' }}
        onError={() => setBad(true)} />
    </Popover>
  )
}

/** 模板单元格：缩略图 + 可编辑编号 */
function TplCell({ value, kind, onSave }: {
  value: string; kind: TplKind; onSave: (v: string) => void
}) {
  return (
    <Space size={6} style={{ width: '100%' }}>
      <TplThumb code={value} kind={kind} />
      <div style={{ minWidth: 0, flex: 1 }}>
        <Editable value={value} onSave={onSave} />
      </div>
    </Space>
  )
}

/** 模板缩略图（不套 hover），找不到就显示「无图」 */
/** 成品缩略（主图1）；没成品显示「—」，点开进详情 */
function OutputThumb({ need, has }: { need: string; has: boolean }) {
  const nav = useNavigate()
  const [bad, setBad] = useState(false)
  const box: React.CSSProperties = {
    width: 46, height: 46, borderRadius: 4, overflow: 'hidden', cursor: 'pointer',
    position: 'relative', background: '#f5f6f7', display: 'block',
  }
  if (!has) return <Text type="secondary">—</Text>
  // 2026-11-23 用户：点成品图要**放大**，不跳详情（详情右侧已有入口）
  if (bad) {
    return <div style={box} title="没有可预览的成品">
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center',
        height: '100%', color: '#bfbfbf', fontSize: 11 }}>无图</div>
    </div>
  }
  return (
    <div style={box} title="点开看大图" onClick={e => e.stopPropagation()}>
      <Image src={api.jobThumb(need, '主图1', 360)} alt=""
        width={46} height={46} style={{ objectFit: 'cover', borderRadius: 4 }}
        preview={{ src: api.jobThumb(need, '主图1', 1600), mask: '放大' }}
        onError={() => setBad(true)} />
    </div>
  )
}


/** 需求记录 ↔ SlotEditor 的受控值；提交时一次写全 4 个模板位和各自文案。 */
export function slotsFromReq(r: any): Slots {
  let copy: any = {}
  try {
    copy = typeof r.slot_copy === 'string' ? JSON.parse(r.slot_copy || '{}') : (r.slot_copy || {})
  } catch { copy = {} }
  const out: Slots = {}
  for (const i of [2, 3, 4, 5]) {
    const c = copy[String(i)] || {}
    out[i] = {
      tpl: String(r[`m${i}_tpl`] || ''),
      title: String(c.title || ''),
      sub: String(c.sub || ''),
    }
  }
  return out
}

export function applySlots(body: any, slots: Slots) {
  const copy: Record<string, { title: string; sub: string }> = {}
  for (const i of [2, 3, 4, 5]) {
    const s = slots[i] || { tpl: '', title: '', sub: '' }
    body[`m${i}_tpl`] = s.tpl || ''
    const title = String(s.title || '').trim()
    const sub = String(s.sub || '').trim()
    if (title || sub) copy[String(i)] = { title, sub }
  }
  body.slot_copy = JSON.stringify(copy)
}

export default function Requirements() {
  const { message, modal } = AntApp.useApp()
  const nav = useNavigate()
  const [rulesOpen, setRulesOpen] = useState(false)
  // 2026-11-23：模板位改成受控 state（Form.Item + useWatch 取不到值，槽位渲不出来）
  const [editTpls, setEditTpls] = useState<Record<string, string>>({})
  const [editSlots, setEditSlots] = useState<Slots>({})
  // 2026-12-03 厅长：视频图2–5 跟随开关（''=不跟随，'2,4'=只跟随这几张，'auto'=历史单）
  const [editFollow, setEditFollow] = useState<number[]>([])
  const [rows, setRows] = useState<Requirement[]>([])
  // 2026-11-27 厅长：需求清单加「批量作图」—— 勾选多套一次入队，不用每套点一遍
  const [batchSel, setBatchSel] = useState<string[]>([])
  const [listingSyncBusy, setListingSyncBusy] = useState(false)
  const [batchBusy, setBatchBusy] = useState(false)
  // 2026-11-27 厅长：同一批勾选也要能一次删掉（软删，不删成品）
  const [batchDelBusy, setBatchDelBusy] = useState(false)
  const [jobs, setJobs] = useState<Job[]>([])
  const [health, setHealth] = useState<Health | null>(null)
  const [down, setDown] = useState('')
  const [loading, setLoading] = useState(true)
  // 2026-11-27 厅长：每页条数写死 20，选其它值会被下一次渲染重置回 20 → 改成受控 state
  const [pageSize, setPageSize] = useState(20)
  const [kw, setKw] = useState('')
  const [fstatus, setFstatus] = useState('全部')
  // 2026-12-21：超级管理员（admin 角色）按姓名 + 出图日期筛选；管理员只看自己（后端已隔离）
  const [me, setMe] = useState<AuthUser | null>(null)
  const [ownerOpts, setOwnerOpts] = useState<{ value: string; label: string }[]>([])
  const [fOwner, setFOwner] = useState('')
  const [fDate, setFDate] = useState<[Dayjs, Dayjs] | null>(null)
  useEffect(() => {
    api.me().then(r => {
      setMe(r.user || null)
      if (r.user?.role === 'admin') {
        api.owners().then(o => setOwnerOpts((o.items || []).map((x: any) => ({
          value: x.id, label: `${x.display_name || x.username}（${x.username}）`,
        })))).catch(() => undefined)
      }
    }).catch(() => undefined)
  }, [])
  const isSuper = me?.role === 'admin'
  const [importInfo, setImportInfo] = useState<any>(null)
  const [editing, setEditing] = useState<Requirement | null>(null)
  const [ef] = Form.useForm()
  // 2026-12-14 厅长：新建时「+新建品名」加的自定义品名（棉马甲…）编辑页也要能选中，
  // 否则打开编辑看不到已存品名（旧实现只渲染 PRODUCT_STD 固定 12 项）。
  const [pnames, setPnames] = useState<string[]>([])
  const ePname = Form.useWatch('product_name', ef)
  // 下拉数据：档口 / 模板（实时扫母版库）
  const [storeOpts, setStoreOpts] = useState<{ value: string; label: string }[]>([])
  const [tplOpts, setTplOpts] = useState<{ value: string; label: string }[]>([])
  const [tplErr, setTplErr] = useState('')

  // 投料（从原「任务台」迁过来的：读本地需求 → 标题槽位预览 → 素材路径 → 只登记 / 投料并出图）
  const [openFeed, setOpenFeed] = useState(false)
  const [feedRow, setFeedRow] = useState<Requirement | null>(null)
  const [feedCopy, setFeedCopy] = useState('')
  const [feeding, setFeeding] = useState(false)
  const [loadingRow, setLoadingRow] = useState(false)
  const [ff] = Form.useForm()
  // 新建弹窗里的实时预览：选模板 + 打字 → 槽位立刻变
  // 2026-11-23：主图2–5 也要能看槽位。`useWatch([])` 取不到值（实测 2–5 渲不出来），
  // 改成逐位 watch（每份表单 4 个，共 8 个 hook）。
  // 编辑抽屉同样要实时预览槽位
  const eMaster = Form.useWatch('master', ef)
  const eTitle = Form.useWatch('copy_title', ef)
  const eV2 = Form.useWatch('v2tpl', ef)
  const eV2Copy = Form.useWatch('copy_v2', ef)
  // 2026-12-03：视频图3-5 模板与文案（编辑器全用 w 前缀，便于和新建页共用同一段 JSX）
  const wV2 = eV2
  const wV2Copy = eV2Copy
  const wV3 = Form.useWatch('v3tpl', ef)
  const wV3Copy = Form.useWatch('copy_v3', ef)
  const wV4 = Form.useWatch('v4tpl', ef)
  const wV4Copy = Form.useWatch('copy_v4', ef)
  const wV5 = Form.useWatch('v5tpl', ef)
  const wV5Copy = Form.useWatch('copy_v5', ef)
  const eColors = Form.useWatch('colors', ef)
  // 2026-11-23：编辑窗口的主图1模板以受控 state 为准。只靠 Form.useWatch 在
  // setFieldsValue 后取不到值，导致「主图文案」提示没模板、火焰组件显示「没有火焰组」。
  // 2026-12-03 修：原来 editTpls.master 优先，它是「打开抽屉时的旧值」→ 改主图1 模板后
  // 槽位预览和保存都还用旧值，表现为「改了保存还是原模板」。实时值优先。
  const editMaster = String(eMaster || editTpls.master || '')

  const load = async () => {
    setLoading(true)
    try {
      const [r, j, h] = await Promise.all([
        api.requirements(),
        api.jobs().catch(() => [] as Job[]),
        api.health().catch(() => null),
      ])
      setRows(r); setJobs(j || []); setHealth(h)
      api.productNames().then(l => setPnames((l || []).map(x => x.name))).catch(() => undefined)
      setDown('')
    } catch (e: any) {
      const msg = String(e?.message || e)
      setDown(msg)
      message.error('读取失败：' + msg)
    } finally { setLoading(false) }
  }
  useEffect(() => { load() /* eslint-disable-next-line */ }, [])

  // 2026-11-26：需求清单原来只在打开时拉一次 → 后台出完图它不会自己变，
  // 用户要切页/手动刷新才看到「已完成」，看着像「回传很慢」。
  // 现在：有任务在跑每 5 秒静默刷一次；空闲每 20 秒；切回窗口/聚焦立刻刷。
  const refresh = async () => {
    try {
      const [r, j, h] = await Promise.all([
        api.requirements(),
        api.jobs().catch(() => [] as Job[]),
        api.health().catch(() => null),
      ])
      setRows(r); setJobs(j || []); setHealth(h); setDown('')
    } catch { /* 静默失败：保留旧数据，不打断正在编辑的表单 */ }
  }
  const hotRef = useRef(false)
  useEffect(() => {
    hotRef.current = (jobs || []).some(j => j.status === 'running' || j.status === 'queued')
  }, [jobs])
  useEffect(() => {
    let n = 0
    const tick = () => {
      n += 1
      if (document.hidden) return                 // 页面不在前台就别刷
      // 2026-12-02 厅长：不再区分空闲/忙碌，统一每 5 秒
      refresh()
    }
    const t = setInterval(tick, 5000)
    const onWake = () => { if (!document.hidden) refresh() }
    document.addEventListener('visibilitychange', onWake)
    window.addEventListener('focus', onWake)
    return () => {
      clearInterval(t)
      document.removeEventListener('visibilitychange', onWake)
      window.removeEventListener('focus', onWake)
    }
  }, [])

  // 档口 + 模板下拉（模板实时扫母版库，新增 M/S 模板自动出现）
  useEffect(() => {
    api.stores().then(rs => setStoreOpts(rs.map(r => ({
      // 名字和编码一样时（如 Q8/Q8）不重复显示
      value: r.name,
      label: r.code && r.code !== r.name ? `${r.name}（${r.code}）` : r.name,
    })))).catch(() => undefined)
    // 2026-12-10 厅长：模板下拉读取失败要显示「读取失败，点重试」，不许静默成「暂无数据」
    loadTpls()
  }, [])

  function loadTpls() {
    setTplErr('')
    api.templateOptions().then(o => {
      setTplOpts((o.masters || []).map((m: any) => ({
        value: m.code,
        label: `${m.code}${String(m.code).toUpperCase().startsWith('S') ? '（上衣）' : ''}`
          + `${m.full ? '' : '（缺比例）'}`,
      })))
      if ((o as any).stale) {
        setTplErr(`共享盘暂不可达，用的是 ${(o as any).cached_at || '上次'} 的缓存`)
      }
    }).catch((e: any) => setTplErr(String(e?.message || e || '读取失败')))
  }

  const jobMap = useMemo(() => {
    const m: Record<string, Job> = {}
    jobs.forEach(j => { m[String(j.need)] = j })
    return m
  }, [jobs])

  const stats = useMemo(() => {
    const done = jobs.filter(j => j.status === 'done').length
    const queued = jobs.filter(j => j.status === 'queued' || j.status === 'running').length
    const blocked = jobs.filter(j => j.status === 'blocked').length
    // 耗时异常值（历史目录里文件 mtime 跨度可能是几个月）不计入平均
    // 平均耗时：优先队列记录的真实耗时（duration），没有才退回文件时间跨度
    const secs = jobs.map(j => j.duration).filter((x): x is number => !!x && x >= 5 && x <= 7200)
    const avg = secs.length ? secs.reduce((a, b) => a + b, 0) / secs.length : 0
    return { done, queued, blocked, avg }
  }, [jobs])

  /** 有效状态：有队列/缺料信息时以引擎结果为准，否则用本地工作流状态 */
  const effStatus = (r: Requirement) => {
    const j = jobMap[String(r.need)]
    if (j?.missing?.length) return 'blocked'
    if (j && ['done', 'queued', 'running', 'failed'].includes(j.status)) return j.status
    return r.status || 'new'
  }

  const fopts = useMemo(() => {
    const cnt: Record<string, number> = {}
    rows.forEach(r => { const s = effStatus(r); cnt[s] = (cnt[s] || 0) + 1 })
    return [
      { key: '全部', label: `全部 ${rows.length}` },
      ...FILTER_ORDER.filter(k => cnt[k]).map(k => ({
        key: k, label: `${STATUS[k]?.text || k} ${cnt[k]}`,
      })),
    ]
  }, [rows])

  const data = useMemo(() => {
    const k = kw.trim().toLowerCase()
    const df = fDate?.[0] ? fDate[0].format('YYYY-MM-DD') : ''
    const dt = fDate?.[1] ? fDate[1].format('YYYY-MM-DD') : ''
    return rows.filter(r => {
      if (fstatus !== '全部' && effStatus(r) !== fstatus) return false
      if (isSuper && fOwner && String((r as any).owner_id || '') !== fOwner) return false
      if (isSuper && (df || dt)) {
        const d = String((r as any).completed_at || '').slice(0, 10)
        if (!d) return false
        if (df && d < df) return false
        if (dt && d > dt) return false
      }
      if (!k) return true
      // 2026-12-09 厅长：搜索范围扩到 颜色 / 母版 / 素材目录 / 主图文案 / 备注。
      // 多个关键词用空格分隔，全部命中才算（AND）。
      const hay = [r.need, r.style, r.store, (r.colors || []).join(' '), r.master,
        r.src, r.copy_title, r.note].filter(Boolean).join(' ').toLowerCase()
      return k.split(/\s+/).every(t => hay.includes(t))
    })
  }, [rows, kw, fstatus, isSuper, fOwner, fDate])

  const save = async (need: string, field: string, raw: string) => {
    try {
      const body: any = {}
      if (field === 'colors') {
        body.colors = raw.split(/[\/,，、;；\s]+/).map(x => x.trim()).filter(Boolean)
      } else {
        body[field] = raw
      }
      await api.updateReq(need, body)
      message.success(`已保存：${need}`)
      await load()
    } catch (e: any) {
      message.error('保存失败：' + (e.message || e))
    }
  }

  const openEdit = (r: Requirement) => {
    setEditSlots(slotsFromReq(r))
    setEditFollow(String((r as any).v_follow || '').split(/[,，\s]+/)
      .map(x => parseInt(x, 10)).filter(n => n >= 2 && n <= 5))
    setEditTpls({ master: (r as any).m1_tpl || r.master || '' })
    ef.setFieldsValue({ ...r, colors: r.colors || [],
      all_fleece: !!(r as any).all_fleece,
      sku_pair: !!(r as any).sku_pair,
      force_tpl: !!(r as any).force_tpl,
      s17_tag: String((r as any).s17_tag || ''),
      master: (r as any).m1_tpl || r.master })
    setEditing(r)
  }

  const saveEdit = async () => {
    if (!editing) return
    let v: any
    try {
      v = await ef.validateFields()
    } catch {
      message.warning('还有必填项没填')
      return
    }
    try {
      // 2026-12-03：模板字段一律显式转成字符串再提交。
      // 原来靠 { ...v } 透传，allowClear 清空后是 undefined → JSON 里整个键消失 →
      // 服务端「没传就不改」→ 表现为「清了还是原来的」。改为空字符串也照发。
      const master = String(v.master ?? editTpls.master ?? '').trim()
      const body: any = {
        ...v,
        master,
        m1_tpl: master,
        v2tpl: String(v.v2tpl ?? ''),
        v3tpl: String(v.v3tpl ?? ''),
        v4tpl: String(v.v4tpl ?? ''),
        v5tpl: String(v.v5tpl ?? ''),
        colors: (Array.isArray(v.colors) ? v.colors : String(v.colors || '').split(/[\/,，、;；\s]+/))
          .map((x: string) => String(x).trim()).filter(Boolean),
      }
      applySlots(body, editSlots)
      body.v_follow = (editFollow || []).join(',')
      // 2026-12-03：用服务端返回值回填并核对 —— 保存后仍显示旧模板时，这里能直接暴露是哪几个字段没落库
      const res: any = await api.updateReq(editing.need, body)
      const rr: any = res?.requirement || {}
      const bad = ['v2tpl', 'v3tpl', 'v4tpl', 'v5tpl'].filter(
        k => String(body[k] ?? '') !== String(rr[k] ?? ''))
      const _bm = String(rr.m1_tpl || rr.master || '')
      if (master !== _bm) bad.push('主图1模板')
      if (bad.length) {
        message.error(`这些字段没存进去：${bad.join('、')}（提交 ${JSON.stringify({
          v2tpl: body.v2tpl, v3tpl: body.v3tpl, v4tpl: body.v4tpl, v5tpl: body.v5tpl, master })}
          → 实际 ${JSON.stringify({ v2tpl: rr.v2tpl, v3tpl: rr.v3tpl,
          v4tpl: rr.v4tpl, v5tpl: rr.v5tpl, master: _bm })}）`)
      } else {
        message.success(`已保存：${editing.need}`)
      }
      if (res?.requirement) {
        ef.setFieldsValue({ ...rr, colors: rr.colors || [], all_fleece: !!rr.all_fleece,
          sku_pair: !!rr.sku_pair, force_tpl: !!rr.force_tpl, master: rr.m1_tpl || rr.master })
        setEditSlots(slotsFromReq(rr))
      }
      setEditing(null)
      await load()
    } catch (e: any) {
      message.error('保存失败：' + (e.message || e))
    }
  }

  const copyRow = (r: Requirement) => {
    // 2026-12-02：新建改成独立页面，复制需求 → 跳过去并带上来源编号，由页面自己回填
    nav('/requirements/new?from=' + encodeURIComponent(r.need))
  }

  const syncListing = async (needs: string[]) => {
    if (!needs.length || listingSyncBusy) return
    const key = 'sync-listing'
    setListingSyncBusy(true)
    message.loading({ content: `正在同步 ${needs.length} 条到上架信息…`, key, duration: 0 })
    try {
      const res = await api.listingSync(needs)
      const openListing = <Button size="small" type="link" onClick={() => nav('/listing')}>查看上架信息</Button>
      const count = `已同步 ${res.count} 条到上架信息`
      if (res.skipCount) message.warning({
        content: <>{count}，{res.skipped.map(item => `${item.need} ${item.reason}`).join('、')}{openListing}</>,
        key, duration: 8,
      })
      else message.success({ content: <>{count}{openListing}</>, key, duration: 5 })
    } catch (e: any) {
      message.error({ content: '同步失败：' + (e?.message || e), key, duration: 6 })
    } finally {
      setListingSyncBusy(false)
    }
  }

  const doImport = (file: File) => {
    const rd = new FileReader()
    rd.onload = async () => {
      try {
        const r = await api.importCsv(String(rd.result || ''))
        setImportInfo(r)
        await load()
      } catch (e: any) {
        message.error('导入失败：' + (e.message || e))
      }
    }
    rd.readAsText(file, 'utf-8')
  }

  const doExport = async () => {
    // 2026-12-24 厅长：勾选了行 → 只导出选中的几条；没勾选 → 导出全部（原行为）
    const picked = batchSel.map(String)
    try {
      const r = await api.exportCsv(picked.length ? picked : undefined)
      const blob = new Blob([r.csv], { type: 'text/csv;charset=utf-8' })
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      const day = new Date().toISOString().slice(0, 10)
      a.download = picked.length ? `需求清单_选中${picked.length}条_${day}.csv` : `需求清单_${day}.csv`
      a.click()
      URL.revokeObjectURL(a.href)
      message.success(picked.length ? `已导出选中的 ${picked.length} 条` : '已导出全部需求')
    } catch (e: any) {
      message.error('导出失败：' + (e?.message || e))
    }
  }

  /** 打开投料弹窗（可带需求编号预填） */
  const openFeeding = (r?: Requirement) => {
    setFeedRow(null)
    setFeedCopy('')
    setOpenFeed(true)
    ff.resetFields()
    if (r) {
      ff.setFieldsValue({ need: r.need, src: r.src })
      void loadFeedRow(r.need)
    }
  }

  const loadFeedRow = async (needArg?: string) => {
    const need = String(needArg ?? ff.getFieldValue('need') ?? '').trim()
    if (!need) { message.warning('先填需求编号'); return }
    setLoadingRow(true)
    try {
      const r = await api.req(need)
      setFeedRow(r)
      setFeedCopy(r.copy_title || '')
      ff.setFieldValue('need', need)
      ff.setFieldValue('src', r.src || '')
      if (!r.master) message.warning('该需求没填「主图1模板」，无法预览槽位')
    } catch {
      setFeedRow(null)
      message.error(`本地清单没有需求 ${need} —— 先在下方列表新建`)
    } finally { setLoadingRow(false) }
  }

  const submitFeed = async (runAfter: boolean) => {
    const v = await ff.validateFields()
    setFeeding(true)
    const hide = runAfter
      ? message.loading('正在保存并提交出图…', 0)
      : message.loading('正在预检素材（约 30–60 秒）…', 0)
    try {
      if (v.src && (!feedRow || v.src !== feedRow.src)) {
        await api.updateReq(v.need, { src: v.src })
      }
      if (runAfter) {
        const r = await api.runAll(v.need, true)
        message.success(r.already
          ? `需求 ${v.need} 已在队列中（第 ${r.position || 1} 位）`
          : `已投料并入队（第 ${r.position || 1} 位）`)
        setOpenFeed(false); ff.resetFields(); setFeedRow(null)
        await load()
        return
      }
      const r = await api.materialCheck(v.need, v.src)
      let t: any = null
      for (let i = 0; i < 160; i++) {
        t = await api.task(r.taskId)
        if (t.status !== 'running') break
        await new Promise(res => setTimeout(res, 1500))
      }
      if (!t || t.status === 'running') throw new Error('预检超时（>4 分钟），请到详情页看运行日志')
      const res: any = t.result || {}
      const miss: string[] = res.missing || []
      if (res.ok) {
        message.success(`需求 ${v.need}：素材齐备，计划已生成`)
      } else {
        message.warning(`需求 ${v.need}：计划已生成，但有 ${miss.length} 项缺料 —— ${miss.slice(0, 3).join('；')}`)
      }
      setOpenFeed(false); ff.resetFields(); setFeedRow(null)
      await load()
    } catch (e: any) {
      message.error('投料失败：' + String(e?.message || e).slice(0, 180))
    } finally {
      hide()
      setFeeding(false)
    }
  }

  /** 出图 / 看缺口：一个按钮两态 */
  /** 入队（点确定后异步跑，不挡确认框） */
  const enqueue = async (r: Requirement) => {
    const key = `run-${r.need}`
    message.loading({ content: `正在入队 ${r.need}…`, key, duration: 0 })
    try {
      const res = await api.runAll(r.need)
      message.success({
        content: res.already ? `已在队列中（第 ${res.position || 1} 位）`
          : `已入队（第 ${res.position || 1} 位），后台按顺序出图`,
        key, duration: 3,
      })
      nav(`/jobs/${r.need}`)
    } catch (e: any) {
      message.error({ content: '没能出图：' + (e.message || e), key, duration: 6 })
    }
  }

  const runRow = (r: Requirement, rerun = false) => {
    const j = jobMap[String(r.need)]
    if (j?.missing?.length) {
      modal.info({
        title: `需求 ${r.need} 还需补料 ${j.missing.length} 项`,
        content: <div style={{ lineHeight: 1.9 }}>
          {j.missing.map((m, i) => <div key={i}>· {m}</div>)}
          <div style={{ marginTop: 10, color: '#8c8c8c' }}>
            补齐材料或改正模板编号后点「刷新」，缺料清零才能出图。
          </div>
        </div>,
        okText: '去详情页处理',
        onOk: () => nav(`/jobs/${r.need}`),
      })
      return
    }
    const done = j?.doneFiles || 0
    modal.confirm({
      title: `${rerun ? '整套重出' : '整套出图'}：需求 ${r.need} · 款号 ${r.style}`,
      content: rerun
        ? `会重新跑全部工序，${done ? `已有的 ${done} 张成品会被覆盖` : '已有成品会被覆盖'}；` +
          '入队后由后台串行执行（单台 PS，先到先跑），可以离开本页。'
        : '点「开始出图」会立刻入队（后台校验+出图），可以离开本页；进度到详情页看。',
      okText: rerun ? '开始重出' : '开始出图',
      okButtonProps: rerun ? { danger: true } : undefined,
      // 2026-11-22 用户：「点出图转好久，也不敢点取消」。
      // 现在点确定**立刻关框**，入队在后台做，几秒内用 toast 告诉结果。
      onOk: () => { void enqueue(r) },
    })
  }

  /** 批量出图：勾选多套一次入队（缺料/已在队列的由后端跳过并回报） */
  const doBatchRun = async () => {
    const key = 'batch-run'
    setBatchBusy(true)
    message.loading({ content: `正在入队 ${batchSel.length} 套…`, key, duration: 0 })
    try {
      const r = await api.batchRun(batchSel)
      message.success({
        content: `已入队 ${r.count} 套${r.skipCount ? `，跳过 ${r.skipCount} 套` : ''}，后台按顺序出图`,
        key, duration: 4,
      })
      if (r.skipCount) {
        modal.info({
          title: `跳过 ${r.skipCount} 套`,
          width: 560,
          content: <div style={{ lineHeight: 1.9 }}>
            {r.skipped.map(s => <div key={s.need}>· <b>{s.need}</b>：{s.reason}</div>)}
          </div>,
        })
      }
      setBatchSel([])
      await refresh()
    } catch (e: any) {
      message.error({ content: '批量出图失败：' + (e.message || e), key, duration: 6 })
    } finally { setBatchBusy(false) }
  }

  const confirmBatchRun = () => {
    const picked = rows.filter(r => batchSel.includes(String(r.need)))
    const miss = picked.filter(r => (jobMap[String(r.need)]?.missing || []).length > 0)
    const okRows = picked.filter(r => !(jobMap[String(r.need)]?.missing || []).length)
    modal.confirm({
      title: `批量出图：${okRows.length} 套`,
      width: 620,
      content: <div style={{ lineHeight: 1.9 }}>
        <div>按顺序入队（单台 PS 串行）：{' '}
          <b>{okRows.map(r => r.need).join('、') || '无'}</b></div>
        {miss.length > 0 && <div style={{ color: '#d46b08', marginTop: 6 }}>
          缺料会跳过：{miss.map(r =>
            `${r.need}（${(jobMap[String(r.need)]?.missing || []).length} 项）`).join('、')}
        </div>}
        <div style={{ color: '#8c8c8c', marginTop: 6, fontSize: 12 }}>
          已在队列里的不会重复入队；入队后可离开本页，进度到详情页看。
        </div>
      </div>,
      okText: '开始批量出图',
      onOk: () => { void doBatchRun() },
    })
  }

  /** 一键撤销全部排队（2026-11-30 厅长：跑到一半想停掉后面排队的） */
  const queueCount = useMemo(
    () => jobs.filter(j => String((j as Job).status) === 'queued').length, [jobs])

  const doCancelAll = () => {
    const key = 'cancel-queued'
    modal.confirm({
      title: `撤销全部排队（${queueCount} 套）？`,
      width: 520,
      content: <div style={{ lineHeight: 1.9 }}>
        <div>只撤「排队中」的任务；<b>正在出图的那一套不受影响</b>，会继续跑完。</div>
        <div style={{ color: '#8c8c8c', marginTop: 6, fontSize: 12 }}>
          撤销后需求退回「未开跑」，可随时重新入队。已出的成品不会删。
        </div>
      </div>,
      okText: '撤销排队',
      okButtonProps: { danger: true } as any,
      onOk: async () => {
        message.loading({ content: '正在撤销…', key, duration: 0 })
        try {
          const r = await api.cancelQueuedAll()
          message.success({
            content: r.count ? `已撤销 ${r.count} 套排队` : '没有排队中的任务',
            key, duration: 3,
          })
          await refresh()
        } catch (e: any) {
          message.error({ content: '撤销失败：' + (e.message || e), key, duration: 6 })
        }
      },
    })
  }

  /** 批量删除记录：同一批勾选一次删掉（软删，不删成品/计划/日志） */
  const doBatchDelete = async () => {
    const key = 'batch-del'
    setBatchDelBusy(true)
    message.loading({ content: `正在删除 ${batchSel.length} 条记录…`, key, duration: 0 })
    try {
      const r = await api.batchDeleteReq(batchSel)
      message.success({
        content: `已删除 ${r.count} 条记录${r.skipCount ? `，跳过 ${r.skipCount} 条` : ''}`,
        key, duration: 4,
      })
      if (r.skipCount) {
        modal.info({
          title: `跳过 ${r.skipCount} 条`,
          width: 560,
          content: <div style={{ lineHeight: 1.9 }}>
            {r.skipped.map(s => <div key={s.need}>· <b>{s.need}</b>：{s.reason}</div>)}
          </div>,
        })
      }
      setBatchSel([])
      await refresh()
    } catch (e: any) {
      message.error({ content: '批量删除失败：' + (e.message || e), key, duration: 6 })
    } finally { setBatchDelBusy(false) }
  }

  const confirmBatchDelete = () => {
    const picked = rows.filter(r => batchSel.includes(String(r.need)))
    const busy = picked.filter(r => ['queued', 'running'].includes(effStatus(r)))
    const free = picked.filter(r => !['queued', 'running'].includes(effStatus(r)))
    modal.confirm({
      title: `批量删除 ${picked.length} 条记录？`,
      width: 600,
      okText: `删除 ${free.length} 条`,
      okButtonProps: { danger: true, disabled: !free.length },
      content: <div style={{ lineHeight: 1.9 }}>
        <div>将删除：<b>{free.map(r => r.need).join('、') || '无'}</b></div>
        {busy.length > 0 && <div style={{ color: '#d46b08', marginTop: 6 }}>
          排队/出图中会跳过（先撤销排队）：{busy.map(r => r.need).join('、')}
        </div>}
        <div style={{ color: '#8c8c8c', marginTop: 8, fontSize: 12 }}>
          只删清单记录（软删），<b>不删成品、不删计划文件、不删日志和审计</b>；<br />
          同一个需求号以后可以重新新建，历史成品仍在输出目录里。
        </div>
      </div>,
      onOk: () => { void doBatchDelete() },
    })
  }

  /** 撤销排队（只在队列里还没开跑时有效） */
  const cancelQueue = async (r: Requirement) => {
    const key = `cancel-${r.need}`
    message.loading({ content: `正在撤销 ${r.need} 的排队…`, key, duration: 0 })
    try {
      await api.cancelRun(r.need)
      message.success({ content: `已撤销排队：${r.need} 退回「未开始」`, key, duration: 3 })
      await load()
    } catch (e: any) {
      message.error({ content: '撤销失败：' + (e.message || e), key, duration: 6 })
      await load()
    }
  }

  /** 待验收 → 通过：把状态推到已完成（等同详情页的「确认交付」，这里不动 PSD） */
  const approveRow = (r: Requirement) => {
    const j = jobMap[String(r.need)]
    const n = j?.doneFiles || 0
    modal.confirm({
      title: `确认验收：需求 ${r.need} · 款号 ${r.style}`,
      content: <div style={{ lineHeight: 1.9 }}>
        确认这 <b>{n || '全部'}</b> 张成品无误？通过后状态变「已完成」。
        <div style={{ marginTop: 8, color: '#8c8c8c' }}>
          有问题就别点通过：去「详情」里点那一张的「重出」，只重跑那一步。
        </div>
      </div>,
      okText: '确认通过',
      onOk: async () => {
        try {
          const res = await api.confirmDelivery(r.need, false)
          message.success(`已验收：${r.need}${res.moved ? `，${res.moved} 个 PSD 已移入回收站` : ''}`)
          await load()
        } catch (e: any) {
          message.error('验收失败：' + (e.message || e))
        }
      },
    })
  }

  /** 操作列主按钮：能做什么由状态决定（2026-11-22 用户口径）
   *  未开始 → 出图 ｜ 需补料 → 看缺口 ｜ 排队中/出图中 → 灰掉不可点
   *  待确认 → 不给任何出图按钮 ｜ 已完成 / 失败 → 整套重出
   */
  const actionOf = (r: Requirement): React.ReactNode => {
    const j = jobMap[String(r.need)]
    const missing = j?.missing?.length || 0
    const st = effStatus(r)
    const small = { size: 'small' as const }

    if (st === 'blocked' || missing) {
      return <Tooltip title={`缺料 ${missing} 项，补齐才能出图（点开看清单）`}>
        <Button {...small} type="primary" danger icon={<WarningOutlined />}
          onClick={() => runRow(r)}>看缺口</Button>
      </Tooltip>
    }
    if (st === 'queued') {
      // 2026-11-22：排队中给「撤销排队」——入错了、想改参数都还来得及；
      // 用 Popconfirm 而不是直接点，避免手滑撤掉；开跑后就撤不了了。
      return <Popconfirm title={`撤销 ${r.need} 的排队？`}
        description="会退回「未开始」，不影响其它单；已经开始出图就撤不了。"
        okText="撤销" cancelText="再等等" okButtonProps={{ danger: true }}
        onConfirm={() => cancelQueue(r)}>
        <Button {...small} icon={<ClockCircleOutlined />}>撤销排队</Button>
      </Popconfirm>
    }
    if (st === 'running') {
      return <Tooltip title="正在出图，跑完自动变状态">
        <Button {...small} disabled icon={<LoadingOutlined />}>出图中</Button>
      </Tooltip>
    }
    if (st === 'review') {
      // 待验收 = 图已出完、等人看图。不给任何会覆盖成品的按钮，只给「通过」；
      // 真发现单张有问题 → 走「详情」页里那一步的「重出」。
      return <Tooltip title="图已出完，看过后点这里转「已完成」">
        <Button {...small} type="primary" ghost icon={<CheckCircleOutlined />}
          onClick={() => approveRow(r)}>通过</Button>
      </Tooltip>
    }
    if (st === 'done' || st === 'failed') {
      return <Tooltip title={st === 'failed'
        ? '上次没跑完/出错了 → 整套重出'
        : '已完成，重出会覆盖现有成品'}>
        <Button {...small} danger={st === 'failed'} icon={<ReloadOutlined />}
          onClick={() => runRow(r, true)}>重出</Button>
      </Tooltip>
    }
    if (st === 'void') return null
    return <Tooltip title="整套出图（入队后后台跑）">
      <Button {...small} type="primary" icon={<PlayCircleOutlined />}
        onClick={() => runRow(r)}>出图</Button>
    </Tooltip>
  }

  const voidRow = (r: Requirement) => modal.confirm({
    title: `删除记录：需求 ${r.need}？`,
    width: 520,
    content: <div style={{ lineHeight: 1.9 }}>
      <div>只从需求清单里移除这条记录（软删，审计里仍可追溯）。</div>
      <div style={{ color: '#8c8c8c', fontSize: 12, marginTop: 4 }}>
        成品文件、出图计划、日志都保留；同一需求号可以重新新建。
        正在排队 / 出图的会先被拒绝 —— 请先撤销排队再删。
      </div>
    </div>,
    okText: '删除记录', okButtonProps: { danger: true },
    onOk: async () => {
      try {
        await api.voidReq(r.need)
        message.success(`已删除记录 ${r.need}`)
        setBatchSel(prev => prev.filter(x => x !== String(r.need)))
        await load()
      } catch (e: any) {
        message.error({ content: '删除失败：' + (e?.message || e), duration: 6 })
        throw e
      }
    }
  })

  const cols: any[] = [
    { title: '需求编号', dataIndex: 'need', width: 88, fixed: 'left' },
    {
      // 2026-12-10 厅长：编号后面显示「是谁新建的」（登录账号对应的姓名）
      title: '创建人', dataIndex: 'created_by', width: 92, fixed: 'left',
      render: (v: string) => (v
        ? <Text style={{ fontSize: 12 }}>{v}</Text>
        : <Text type="secondary" style={{ fontSize: 12 }}>—</Text>),
    },
    {
      title: '款号', width: 100,
      render: (_: any, r: Requirement) => <Editable value={r.style} onSave={v => save(r.need, 'style', v)} />
    },
    {
      title: '档口', width: 90,
      render: (_: any, r: Requirement) => <Editable value={r.store} onSave={v => save(r.need, 'store', v)} />
    },
    {
      title: '颜色', width: 150,
      render: (_: any, r: Requirement) => (
        <Editable value={(r.colors || []).join('/')} onSave={v => save(r.need, 'colors', v)} />
      )
    },
    {
      title: '成品图', width: 68,
      render: (_: any, r: Requirement) => {
        const j = jobMap[String(r.need)]
        return <OutputThumb need={String(r.need)} has={!!j && j.doneFiles > 0} />
      }
    },
    {
      title: '模板（主图1–5）', width: 210,
      render: (_: any, r: any) => {
        const codes = [r.m1_tpl || r.master, r.m2_tpl, r.m3_tpl, r.m4_tpl, r.m5_tpl]
        return <Space size={4} wrap>
          {codes.map((c, i) => (
            <Tooltip key={i} title={c ? `主图${i + 1}：${c}` : `主图${i + 1}：原图直出`}>
              <Tag color={c ? 'blue' : 'default'} style={{ marginRight: 0 }}>
                {i + 1}{c ? '·' + c : '·原图'}
              </Tag>
            </Tooltip>
          ))}
        </Space>
      }
    },
    {
      title: '尺寸', width: 108,
      render: (_: any, r: Requirement) => <Editable value={r.size} onSave={v => save(r.need, 'size', v)} />
    },
    {
      title: '素材路径', width: 250,
      render: (_: any, r: Requirement) => (
        <Editable ellipsis value={r.src} onSave={v => save(r.need, 'src', v)} />
      )
    },
    {
      title: '成品路径', width: 250,
      render: (_: any, r: Requirement) => <PathCopy value={r.outDir} width={222} compact />
    },
    {
      title: '状态', width: 96,
      render: (_: any, r: Requirement) => {
        const j = jobMap[String(r.need)]
        const missing = j?.missing?.length || 0
        if (missing) {
          return <Tooltip title={`缺：${j!.missing.join('、')}`}>
            <Tag icon={<WarningOutlined />} color="error">需补料 {missing}</Tag></Tooltip>
        }
        const m = STATUS[effStatus(r)] || STATUS.new
        return <Tag color={m.color}>{m.text}</Tag>
      }
    },
    {
      title: '出图完成', width: 122,
      render: (_: any, r: any) => (r.completed_at
        ? <Tooltip title={r.completed_at}><Text style={{ fontSize: 12 }}>{String(r.completed_at).slice(5, 16)}</Text></Tooltip>
        : <Text type="secondary">—</Text>)
    },
    {
      title: '进度', width: 132,
      render: (_: any, r: Requirement) => {
        const j = jobMap[String(r.need)]
        if (!j || !j.totalFiles) return <Text type="secondary">—</Text>
        const pct = Math.round((j.doneFiles / Math.max(1, j.totalFiles)) * 100)
        const st = j.missing?.length ? 'exception' : j.status === 'done' ? 'success' : 'active'
        return (
          <Space size={6}>
            <Progress percent={pct} size="small" showInfo={false} style={{ width: 70 }} status={st as any} />
            <Text type="secondary" style={{ fontSize: 12 }}>{j.doneFiles}/{j.totalFiles}</Text>
          </Space>
        )
      }
    },
    {
      title: '出图耗时', width: 100, sorter: (a: Requirement, b: Requirement) =>
        (jobMap[String(a.need)]?.duration || 0) - (jobMap[String(b.need)]?.duration || 0),
      render: (_: any, r: Requirement) => {
        const j = jobMap[String(r.need)]
        const sec = j?.duration
        if (!sec) return <Text type="secondary">—</Text>
        return <Tooltip title={j?.status === 'running'
          ? '正在出图，这是已用时间（跑完变成总耗时）'
          : '从开跑到最后一张落盘的实际耗时'}>
          <Text style={{ fontSize: 12 }}>{fmtSec(sec)}</Text>
        </Tooltip>
      }
    },
    {
      title: '操作', width: 186, fixed: 'right',
      render: (_: any, r: Requirement) => {
        const st = effStatus(r)
        return (
          <Space size={4}>
            {actionOf(r)}
            <Tooltip title="看详情（工序 / 日志 / 成品 / 单张重出）">
              <Button size="small" icon={<FileSearchOutlined />} onClick={() => nav(`/jobs/${r.need}`)} />
            </Tooltip>
            <Tooltip title="编辑全部字段">
              <Button size="small" icon={<EditOutlined />} onClick={() => openEdit(r)} />
            </Tooltip>
            <Dropdown trigger={['click']} menu={{
              items: [
                ...(['new', 'blocked'].includes(st)
                  ? [{ key: 'feed', icon: <ThunderboltOutlined />, label: '投料（校验素材）' }] : []),
                { key: 'sync', icon: <CloudUploadOutlined />, label: '同步到上架信息' },
                { key: 'copy', icon: <CopyOutlined />, label: '复制上一单' },
                { type: 'divider' as const },
                { key: 'void', icon: <DeleteOutlined />, danger: true, label: '删除记录' },
              ],
              onClick: ({ key }) => {
                if (key === 'feed') openFeeding(r)
                if (key === 'sync') void syncListing([String(r.need)])
                if (key === 'copy') copyRow(r)
                if (key === 'void') voidRow(r)
              },
            }}>
              <Button size="small" icon={<MoreOutlined />} />
            </Dropdown>
          </Space>
        )
      }
    }
  ]

  const foptsForSlot = useMemo(() => (fopts.some(o => o.key === fstatus) ? fopts
    : [{ key: '全部', label: `全部 ${rows.length}` }, ...fopts]), [fopts, fstatus, rows.length])

  return (
    <>
      <Row gutter={12} style={{ marginBottom: 12 }}>
        <Col span={5}><Card size="small"><Statistic title="已完成" value={stats.done} suffix="套" /></Card></Col>
        <Col span={5}><Card size="small"><Statistic title="排队 / 出图" value={stats.queued} suffix="套" /></Card></Col>
        <Col span={5}><Card size="small"><Statistic title="需补料" value={stats.blocked} suffix="套"
          valueStyle={{ color: stats.blocked ? '#cf1322' : undefined }} /></Card></Col>
        <Col span={5}><Card size="small"><Statistic title="平均耗时" value={fmtSec(stats.avg)} suffix="/套" /></Card></Col>
        <Col span={4}><Card size="small">
          <Statistic title="磁盘" value={health?.disk?.free ?? 0} suffix={`/ ${health?.disk?.total ?? 0} GB`}
            valueStyle={{ color: (health?.disk?.free ?? 999) < 50 ? '#cf1322' : undefined }} />
        </Card></Col>
      </Row>

      {down && (
        <Alert type="error" showIcon style={{ marginBottom: 12 }}
          message="后台服务连不上" description={down}
          action={<Button size="small" onClick={load}>重试</Button>} />
      )}

      <Card
        title={<Space size={10}>
          <Text>需求清单</Text>
          <Text type="secondary" style={{ fontSize: 12 }}>需求 → 出图 → 成品，都在这一页</Text>
        </Space>}
        extra={
          <Space wrap>
            <Input size="small" allowClear prefix={<SearchOutlined />}
              placeholder="搜 需求编号 / 款号 / 档口 / 颜色 / 母版 / 素材目录（空格=同时满足）"
              value={kw} onChange={e => setKw(e.target.value)} style={{ width: 320 }} />
            {isSuper && (
              <>
                <Select size="small" allowClear showSearch optionFilterProp="label"
                  placeholder="姓名（全部）" style={{ width: 150 }} value={fOwner || undefined}
                  options={ownerOpts}
                  onChange={v => { setFOwner(String(v || '')); setBatchSel([]) }} />
                <DatePicker.RangePicker size="small" value={fDate as any}
                  placeholder={['出图起', '出图止']}
                  onChange={v => {
                    setFDate(v && v[0] && v[1] ? [v[0] as Dayjs, v[1] as Dayjs] : null)
                    setBatchSel([])
                  }} />
              </>
            )}
            {kw.trim() && (
              <Text type="secondary" style={{ fontSize: 12 }}>
                筛出 {data.length} / {rows.length} 条
              </Text>
            )}
            <Button size="small" icon={<ReloadOutlined />} onClick={load} loading={loading}>刷新</Button>
            <Tooltip title={batchSel.length
              ? `只导出已勾选的 ${batchSel.length} 条`
              : '未勾选时导出全部；勾选行后只导出选中的几条'}>
              <Button size="small" icon={<DownloadOutlined />} onClick={doExport}>
                导出 CSV{batchSel.length ? `（选中 ${batchSel.length}）` : ''}
              </Button>
            </Tooltip>
            <Button size="small" icon={<UploadOutlined />}>
              <label style={{ cursor: 'pointer' }}>
                导入 CSV
                <input type="file" accept=".csv,text/csv" style={{ display: 'none' }}
                  onChange={e => {
                    const f = e.target.files?.[0]
                    if (f) doImport(f)
                    e.currentTarget.value = ''
                  }} />
              </label>
            </Button>
            <Button size="small" icon={<ThunderboltOutlined />} onClick={() => openFeeding()}>投料</Button>
            <Tooltip title={batchSel.length ? `已选 ${batchSel.length} 套，点这里一次入队`
              : '先在左侧勾选要出图的需求（可跨页）'}>
              <Button size="small" type="primary" icon={<ThunderboltOutlined />}
                disabled={!batchSel.length} loading={batchBusy} onClick={confirmBatchRun}>
                批量出图{batchSel.length ? `（${batchSel.length}）` : ''}
              </Button>
              <Button size="small" icon={<CloudUploadOutlined />} disabled={!batchSel.length}
                loading={listingSyncBusy} onClick={() => { void syncListing(batchSel) }}>
                一键同步到上架
              </Button>
            </Tooltip>
            <Tooltip title={queueCount ? `把「排队中」的 ${queueCount} 套一次撤掉（正在出图的不撤）`
              : '当前没有排队中的任务'}>
              <Button size="small" danger icon={<StopOutlined />}
                disabled={!queueCount} onClick={doCancelAll}>
                撤销排队{queueCount ? `（${queueCount}）` : ''}
              </Button>
            </Tooltip>
            <Tooltip title={batchSel.length ? `已选 ${batchSel.length} 条，点这里删除记录（不删成品）`
              : '先在左侧勾选要删除的需求（可跨页）'}>
              <Button size="small" danger icon={<DeleteOutlined />}
                disabled={!batchSel.length} loading={batchDelBusy} onClick={confirmBatchDelete}>
                批量删除{batchSel.length ? `（${batchSel.length}）` : ''}
              </Button>
            </Tooltip>
            <Tooltip title="素材怎么放、文案怎么填（读的是同一套规则）">
              <Button size="small" icon={<QuestionCircleOutlined />}
                onClick={() => setRulesOpen(true)}>素材规则</Button>
            </Tooltip>
            <Button size="small" type="primary" icon={<PlusOutlined />}
              onClick={() => nav('/requirements/new')}>新建需求</Button>
          </Space>
        }
      >
        <Space size={6} wrap style={{ marginBottom: 10 }}>
          {foptsForSlot.map(o => (
            <Button key={o.key} size="small" type={fstatus === o.key ? 'primary' : 'default'}
              onClick={() => setFstatus(o.key)}>{o.label}</Button>
          ))}
        </Space>
        <Table
          rowKey="need" size="small" dataSource={data} columns={cols}
          loading={loading}
          rowSelection={{
            selectedRowKeys: batchSel,
            onChange: keys => setBatchSel(keys as string[]),
            preserveSelectedRowKeys: true,
            columnWidth: 36,
          }}
          scroll={{ x: 1900 }}
          pagination={{
            pageSize, showSizeChanger: true, pageSizeOptions: [10, 20, 50, 100],
            onShowSizeChange: (_p, size) => setPageSize(size),
            showTotal: t => `共 ${t} 条`,
          }}
          locale={{ emptyText: <Empty description="还没有需求，点右上角「新建需求」或导入 CSV" /> }}
        />
      </Card>

      {/* ---- 投料（原任务台弹窗） ---- */}
      <Modal open={openFeed} title="投料（确认素材 → 出图）" width={760}
        onCancel={() => { setOpenFeed(false); setFeedRow(null) }}
        footer={[
          <Button key="cancel" onClick={() => { setOpenFeed(false); setFeedRow(null) }}>取消</Button>,
          <Button key="check" loading={feeding} onClick={() => submitFeed(false)}>只登记（预检缺料）</Button>,
          <Button key="run" type="primary" loading={feeding} onClick={() => submitFeed(true)}>投料并出图</Button>,
        ]}>
        <Alert type="info" showIcon style={{ marginBottom: 16 }}
          message="需求数据以本页清单为准"
          description="「投料并出图」直接入队（出图时才生成计划）；想先看缺什么料，点「只登记（预检缺料）」。缺料会被拦住，不出图。" />
        <Form form={ff} layout="vertical">
          <Form.Item label="需求编号" required>
            <Space.Compact style={{ width: '100%' }}>
              <Form.Item name="need" noStyle rules={[{ required: true, message: '填清单里的需求编号' }]}>
                <AutoComplete
                  options={rows.map(r => ({
                    value: String(r.need),
                    label: `${r.need} · ${r.style || '—'}${r.store ? ' (' + r.store + ')' : ''}`,
                  }))}
                  filterOption={(input, opt) =>
                    String(opt?.label || '').toLowerCase().includes(input.toLowerCase())}
                  onSelect={(v: string) => loadFeedRow(v)}
                >
                  <Input placeholder="输入需求号或款号搜索" onPressEnter={() => loadFeedRow()} />
                </AutoComplete>
              </Form.Item>
              <Button onClick={() => loadFeedRow()} loading={loadingRow}>读取本地需求</Button>
            </Space.Compact>
          </Form.Item>
          {feedRow && (
            <Alert type="success" showIcon style={{ marginBottom: 12 }}
              message={<Space size={8} wrap>
                <Tag color="blue">需求 {feedRow.need}</Tag>
                <Text>款号 {feedRow.style || '—'}</Text>
                <Text type="secondary">{feedRow.store || '—'}</Text>
                <Tag>主图1 {feedRow.master || '未填'}</Tag>
                <Tag>视频图2 {feedRow.v2tpl || '默认'}</Tag>
                <Tag>视频图3 {feedRow.v3tpl || '默认'}</Tag>
              </Space>}
              description={<Text type="secondary" style={{ fontSize: 12 }}>
                <span style={{ whiteSpace: 'pre-line' }}>颜色：{(feedRow.colors || []).join(' / ') || '—'}</span>
                {'　'}素材目录已自动填入下方，可改。
              </Text>} />
          )}
          {feedRow && feedRow.master && (
            <div style={{ marginBottom: 12 }}>
              <TitleSlots master={feedRow.master} copy={feedCopy} editable onChange={setFeedCopy} />
            </div>
          )}
          <Form.Item name="src" label="共享盘素材目录" rules={[{ required: true, message: '填素材目录' }]}>
            <Input placeholder="G:/3.PS模板/AI模板/输入/<档口>/<款号>" />
          </Form.Item>
        </Form>
      </Modal>

      <Drawer title={editing ? `编辑需求 ${editing.need}` : '编辑需求'} width={640}
        open={!!editing} onClose={() => setEditing(null)}
        extra={<Button type="primary" onClick={saveEdit}>保存</Button>}>
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message="跟「新建需求」同一套填法"
          description="档口/模板都是下拉（带缩略图，悬停看大图）；颜色按标签填，每个颜色出 1 张 SKU，带「加绒」的额外出带火球的那张。文案下方按母版槽位实时预览。" />
        <Form form={ef} layout="vertical">
          <Space size={12} wrap>
            <Form.Item label="档口" name="store" rules={[{ required: true, message: '请选择档口' }]}>
              <Select showSearch optionFilterProp="label" options={storeOpts}
                style={{ width: 220 }} placeholder="选择档口（可搜编码）" />
            </Form.Item>
            <Form.Item label="款号" name="style" rules={[{ required: true, message: '必填' }]}>
              <Input style={{ width: 150 }} />
            </Form.Item>
            <Form.Item label="输出尺寸" name="size">
              <Select style={{ width: 140 }}
                options={[{ value: '1200×1200', label: '1200×1200' }, { value: '800×800', label: '800×800' }]} />
            </Form.Item>
          </Space>

          {/* 2026-12-04 厅长：品名单选卡片 → 吊牌自动写对应执行标准（安全类别固定） */}
          <Form.Item label="品名" name="product_name"
            extra="选中后吊牌自动写入对应执行标准；安全类别固定 GB 18401-2010 B类">
            <Radio.Group style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
              {Array.from(new Set([...Object.keys(PRODUCT_STD), ...pnames,
                String(ePname || '')])).filter(Boolean).map((p) => (
                <Radio.Button key={p} value={p} style={{ borderRadius: 6 }}>{p}</Radio.Button>
              ))}
            </Radio.Group>
          </Form.Item>

          <Form.Item label="颜色" name="colors"
            extra="回车或 / 分隔；带「加绒」字样的颜色会额外出一张带火球的加绒 SKU">
            <Select mode="tags" tokenSeparators={['/', ',', '，', '、', ' ']}
              placeholder="黑色 / 灰色 / 军绿色加绒" />
          </Form.Item>

          {/* 2026-11-26 厅长：全色加绒开关（与新建弹窗同一口径） */}
          <Form.Item name="all_fleece" valuePropName="checked" style={{ marginTop: -10 }}
            extra="勾选 = 所有颜色都出加绒 SKU（SKU 火焰组件需为 1–4）；不勾 = 只出颜色里写了「加绒」的">
            <Checkbox>全色加绒</Checkbox>
          </Form.Item>

          <Form.Item label="主图1模板" name="master"
            extra="必选；主图1 / 视频图1 / 长图共用此母版">
            <TplSelect kind="main" options={tplOpts} width={170} placeholder="主图1" error={tplErr} onRetry={loadTpls} />
          </Form.Item>

          <Form.Item label="强制按所选模板" name="force_tpl" initialValue={false} valuePropName="checked"
            extra="默认关闭：素材是坐姿/近景（人物框宽高比 ≥0.90）时自动改用空模板（只换底图、不排文案）。打开后一律按所选主图1模板套版——文案/图标可能被人物压住，出图后请目检">
            <Switch checkedChildren="是" unCheckedChildren="否" />
          </Form.Item>
          {/* 2026-12-12 厅长：S17 标牌二选一（与新建同一口径） */}
          {String(editMaster || '').startsWith('S17') && (
            <Form.Item label="S17 标牌" name="s17_tag"
              extra="SK → 打开「SK/标牌层_黑」；BO → 打开「BO/标牌层_白」；都不选 → 两个都不打开">
              <Radio.Group>
                <Radio.Button value="">都不选</Radio.Button>
                <Radio.Button value="SK">SK（黑标牌）</Radio.Button>
                <Radio.Button value="BO">BO（白标牌）</Radio.Button>
              </Radio.Group>
            </Form.Item>
          )}
          {/* 2026-12-02 厅长：主图文案只在下方「标题槽位」卡片里填，这里只保留字段注册 */}
          <Form.Item name="copy_title" hidden>
            <Input />
          </Form.Item>
          {editMaster ? (
            <div style={{ marginBottom: 14 }}>
              <TitleSlots master={editMaster} copy={eTitle || ''} editable
                onChange={v => ef.setFieldValue('copy_title', v)} />
              <ImageSlotsUploader code={editMaster} ratio="1:1" prefix="主图1"
                mode="edit" need={editing?.need || ''} />
            </div>
          ) : (
            <Alert type="warning" showIcon style={{ marginBottom: 14 }}
              message="先选「主图1模板」，才会显示标题槽位预览" />
          )}

          <div style={{ margin: '4px 0 14px' }}>
            <Text strong style={{ fontSize: 13 }}>主图2–5（模板 / 文案 / 槽位）</Text>
            <div style={{ marginTop: 8 }}>
              <SlotEditor options={tplOpts} value={editSlots} onChange={setEditSlots} tplError={tplErr} onRetryTpl={loadTpls}
                follow={editFollow} onFollowChange={setEditFollow}
                uploadMode="edit" need={editing?.need || ''} />
            </div>
          </div>

          {/* 2026-11-26 厅长：主图2 空 + 视频图2 要套版时，在这里指定模板（E207） */}
                    <Form.Item label="视频图2模板" name="v2tpl"
            extra="不勾「视频图2 跟随」时用它：留空 = 视频图2 默认模板；选了就用该模板的 3:4">
            <TplSelect kind="v2" options={tplOpts} width={170} placeholder="留空 = 视频图2 默认模板" error={tplErr} onRetry={loadTpls} />
          </Form.Item>
          <Form.Item name="copy_v2" hidden><Input /></Form.Item>
          <div style={{ marginBottom: 14 }}>
            {!wV2 && (
              <Alert type="info" showIcon style={{ marginBottom: 6 }}
                message="不选模板 = 视频图2 默认模板（视频图2默认模板.psd，大图 + 1 个圆形小图）；下方文案照常登记" />
            )}
            {/* 2026-12-23 厅长：视频图2 用默认模板时也要有登记文案的文案框 */}
            <TitleSlots master={wV2 || '视频图2默认模板'} copy={wV2Copy || ''} editable label="视频图2文案"
              preferRatio="3比4"
              onChange={v => ef.setFieldValue('copy_v2', v)} />
            <ImageSlotsUploader code={wV2 || '视频图2默认模板'} ratio="3:4" prefix="视频图2"
              mode="edit" need={editing?.need || ''} />
          </div>

          <Form.Item label="视频图3模板" name="v3tpl"
            extra="和视频图2 一样选母版（M01/M02/M03 是视频图3 的固定卡片，不在这里）；留空且不勾跟随 → 自动兜底 M03">
            <TplSelect kind="v2" options={tplOpts.filter(o => !V3_CARDS.includes(o.value))} error={tplErr} onRetry={loadTpls}
              width={220} placeholder="留空 = 兜底 M03" />
          </Form.Item>
          <Form.Item name="copy_v3" hidden><Input /></Form.Item>
          <div style={{ marginBottom: 14 }}>
            {wV3 && !V3_CARDS.includes(wV3) && (
              <TitleSlots master={wV3} copy={wV3Copy || ''} editable label="视频图3文案"
                preferRatio="3比4"
                onChange={v => ef.setFieldValue('copy_v3', v)} />
            )}
            {wV3 && V3_CARDS.includes(wV3) && (
              <Alert type="info" showIcon style={{ marginBottom: 6 }}
                message={`视频图3 用卡片模板 ${wV3}：文案固定，不用填`} />
            )}
            <ImageSlotsUploader code={wV3 && !V3_CARDS.includes(wV3) ? wV3 : ''} ratio="3:4" prefix="视频图3"
              mode="edit" need={editing?.need || ''} />
          </div>

          <Form.Item label="视频图4模板" name="v4tpl"
            extra="所有模板都能选；留空且不勾跟随 → 按颜色数拼图（兜底）">
            <TplSelect kind="v2" options={tplOpts} width={200} placeholder="留空 = 按色数拼图" error={tplErr} onRetry={loadTpls} />
          </Form.Item>
          <Form.Item name="copy_v4" hidden><Input /></Form.Item>
          {wV4 ? (
            <div style={{ marginBottom: 14 }}>
              <TitleSlots master={wV4} copy={wV4Copy || ''} editable label="视频图4文案"
                preferRatio="3比4"
                onChange={v => ef.setFieldValue('copy_v4', v)} />
              <ImageSlotsUploader code={wV4} ratio="3:4" prefix="视频图4"
                mode="edit" need={editing?.need || ''} />
            </div>
          ) : null}

          <Form.Item label="视频图5模板" name="v5tpl"
            extra="所有模板都能选；留空且不勾跟随 → 四宫格（兜底）">
            <TplSelect kind="v2" options={tplOpts} width={200} placeholder="留空 = 四宫格" error={tplErr} onRetry={loadTpls} />
          </Form.Item>
          <Form.Item name="copy_v5" hidden><Input /></Form.Item>
          {wV5 ? (
            <div style={{ marginBottom: 14 }}>
              <TitleSlots master={wV5} copy={wV5Copy || ''} editable label="视频图5文案"
                preferRatio="3比4"
                onChange={v => ef.setFieldValue('copy_v5', v)} />
              <ImageSlotsUploader code={wV5} ratio="3:4" prefix="视频图5"
                mode="edit" need={editing?.need || ''} />
            </div>
          ) : null}
          {/* 2026-12-23 厅长：视频图5 细节图上传格放在「视频图5模板」正下方；
              选了模板 → 换成模板的「大图 + 小图」上传框（上方 ImageSlotsUploader），4 张细节格隐藏 */}
          {!wV5 && (
            <div style={{ margin: '-6px 0 14px' }}>
              <MaterialZones part="video5" mode="edit" need={editing?.need || ''}
                colors={Array.isArray(eColors) ? eColors : []} />
            </div>
          )}



          <Form.Item label="主图火焰组件" name="flame"
            extra="按「主图火焰组件」目录的数字编号显示（1–4 套），点开选、悬停看大图；常规厚度选「不加」">
            <FlameSelect library width={170} />
          </Form.Item>

          {/* 2026-11-27 厅长：SKU 火焰组件（''/1–5/否），与飞书同名字段一一对应 */}
          <Form.Item label="SKU模板" name="sku_tpl"
            extra="通用模板 = 带颜色名/文案（现行为）；无字模板 = SKU无字模板.psd，只换底图 + 火焰组件开关">
            <Radio.Group>
              <Radio.Button value="">通用模板</Radio.Button>
              <Radio.Button value="blank">无字模板</Radio.Button>
            </Radio.Group>
          </Form.Item>

          <Form.Item label="是否双拼" name="sku_pair" initialValue={false} valuePropName="checked"
            extra="选中后按双色模板给每个颜色的常规/加绒两两配对出双色 SKU 图（如 黑色+蓝色、黑色加绒+黑色）；单色 SKU 照常出。通用/无字模板各用对应的双色模板">
            <Switch checkedChildren="是" unCheckedChildren="否" />
          </Form.Item>

          <Form.Item label="SKU火焰组件" name="sku_flame"
            extra="按「SKU模板」目录的数字编号显示（1–5 套，5 = 默认），点开选、悬停看大图。选「否」= 不出加绒图">
            <SkuFlameSelect />
          </Form.Item>

          <div style={{ margin: '4px 0 14px' }}>
            <Text strong style={{ fontSize: 13 }}>素材上传（按类别一一对应）</Text>
            <MaterialZones part="rest" mode="edit" need={editing?.need || ''}
              colors={Array.isArray(eColors) ? eColors : []} />
          </div>

          <Form.Item label="素材路径" name="src"
            extra="G:/3.PS模板/AI模板/输入/<档口>/<款号>">
            <Input />
          </Form.Item>

          {/* 2026-11-24 用户：全局「副文案」出图完全不读（psrun 零引用），页面不再显示。
              保留 hidden 绑定，否则编辑保存时表单里没这个值 → 会把已有内容清空。 */}
          <Form.Item name="copy_sub" hidden><Input /></Form.Item>
          {/* 视频图2 跟随主图2，无独立文案（2026-11-23） */}

          <Form.Item label="吊牌面料成分" name="fabric_tag"
            tooltip="只印在「0吊牌」那五处文字里的成分行，按模板字数截断，不单独出图"><Input /></Form.Item>
          <Form.Item label="整体面料成分" name="fabric_body"
            tooltip={<span>
              填了会额外出一张「0面料成分.jpg」：纯白底、宽 790、高度按内容自适应，
              第一行「面料成分：」，之后逐行列出成分。<br />
              <b>常规 / 加绒 / 底布 要分段</b>：可以换行写，也可以用句号「。」分开
              （如 <code>常规面料:…。加绒面料:…。底布:…</code>），出图时自动各占一行。<br />
              <b>留空就不出这张图</b>；吊牌上的成分请填上面的「吊牌面料成分」。
            </span>}>
            <Input placeholder="如：常规面料:41.4%聚酯纤维…。加绒面料:37.9%聚酯纤维…。底布:96%聚酯纤维…" /></Form.Item>
          <Space size={12} wrap>
            <Form.Item label="备注" name="note"><Input style={{ width: 380 }} /></Form.Item>
          </Space>
        </Form>
        {editing && (
          <div style={{ marginTop: 18, paddingTop: 12, borderTop: '1px solid #f0f0f0' }}>
            <Button danger type="text" icon={<DeleteOutlined />}
              onClick={() => { const r = editing; setEditing(null); voidRow(r) }}>
              删除这条记录
            </Button>
            <Text type="secondary" style={{ marginLeft: 6, fontSize: 12 }}>
              只从清单移除，成品 / 计划 / 日志都保留；正在排队或出图的会先被拒绝
            </Text>
          </div>
        )}
      </Drawer>

      <Drawer title="规则说明" width={760} open={rulesOpen}
        onClose={() => setRulesOpen(false)}>
        <Tabs items={[
          { key: 'mat', label: '素材读取', children: <MaterialRules /> },
          { key: 'copy', label: '文案规则', children: <CopyRules /> },
        ]} />
      </Drawer>

      <Modal open={!!importInfo} title="CSV 导入结果" onCancel={() => setImportInfo(null)}
        onOk={() => setImportInfo(null)} okText="知道了">
        {importInfo && (
          <div>
            <p>新增：<b>{importInfo.created}</b> 条</p>
            {importInfo.skipped?.length > 0 && (
              <>
                <p>跳过（编号已存在）：<b>{importInfo.skipped.length}</b> 条</p>
                <ul style={{ maxHeight: 200, overflow: 'auto', paddingLeft: 18 }}>
                  {importInfo.skipped.slice(0, 50).map((s: any, i: number) => (
                    <li key={i}>第 {s.line} 行 · 需求 {s.need}：{s.reason}</li>
                  ))}
                </ul>
              </>
            )}
            {importInfo.errors?.length > 0 && (
              <p style={{ color: '#cf1322' }}>出错 {importInfo.errors.length} 条</p>
            )}
          </div>
        )}
      </Modal>
    </>
  )
}
