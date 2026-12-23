import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  Card, Table, Tag, Button, Space, Input, InputNumber, Typography, Empty, Tooltip,
  Row, Col, Statistic, Alert, Select, App as AntApp, DatePicker
} from 'antd'
import {
  ReloadOutlined, SearchOutlined, DownloadOutlined, DeleteOutlined, CopyOutlined,
  LinkOutlined, PlusOutlined
} from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import dayjs, { Dayjs } from 'dayjs'
import { api, ListingRow, AuthUser } from '../api'
import PathCopy, { copyText } from '../components/PathCopy'
import { listingStatus, genStatusInfo } from '../listingStatus'

const { Text } = Typography

const STATUS_ORDER = ['待上架', '上架中', '上架成功', '上架失败']

const csvCell = (v: any) => `"${String(v ?? '').replace(/"/g, '""')}"`
const actionLabel = { generate: '生表', queue: '上架' }
type ListingAction = keyof typeof actionLabel

function missingFields(row: ListingRow) {
  const colors = row.colors || []
  return [
    !row.category && '类目',
    colors.some(color => !color.includes('加绒')) && !(Number(row.price_normal) > 0) && '常规拿货价',
    colors.some(color => color.includes('加绒')) && !(Number(row.price_fleece) > 0) && '加绒拿货价',
    row.code === '班尼路' && !row.goods_code?.trim() && '班尼路编码',
  ].filter(Boolean)
}

/** 价格单元格：本地编辑，失焦/回车才落库（避免每敲一个数字都发请求） */
function PriceInput({ value, onSave }: { value?: string; onSave: (v: string) => void }) {
  const [v, setV] = useState<string>(String(value ?? ''))
  useEffect(() => { setV(String(value ?? '')) }, [value])
  const commit = () => {
    const raw = String(v ?? '').trim()
    const norm = raw === '' ? '' : String(Number(raw))
    if (norm !== String(value ?? '')) onSave(norm)
  }
  return (
    <InputNumber
      size="small" min={0} precision={2} prefix="¥"
      style={{ width: 100 }}
      value={v === '' || v === null ? null : Number(v)}
      onChange={x => setV(x === null || x === undefined ? '' : String(x))}
      onBlur={commit}
      onPressEnter={e => (e.target as HTMLInputElement).blur()}
    />
  )
}

export default function ListingInfo({ active }: { active: boolean }) {
  const { message, modal } = AntApp.useApp()
  const nav = useNavigate()
  const [rows, setRows] = useState<ListingRow[]>([])
  const [loading, setLoading] = useState(true)
  const [down, setDown] = useState('')
  const [kw, setKw] = useState('')
  const [fstatus, setFstatus] = useState('全部')
  // 2026-12-21：超管（admin）按姓名 + 同步日期筛选；管理员只看自己的（后端强制隔离）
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
  const [sel, setSel] = useState<string[]>([])
  const [pageSize, setPageSize] = useState(20)
  const [busy, setBusy] = useState(false)
  const [actionBusy, setActionBusy] = useState<{ action: ListingAction; ids: string[]; batch: boolean }>()
  const pendingSaves = useRef(new Map<string, Promise<boolean>>())
  const startListing = async (action: ListingAction, id?: string) => {
    const ids = id ? [id] : sel
    if (!ids.length || actionBusy) return
    setActionBusy({ action, ids, batch: !id })
    try {
      const results = await Promise.all(ids.map(item => pendingSaves.current.get(item) || true))
      const ready = ids.filter((_, i) => results[i])
      if (ready.length !== ids.length) message.warning('有记录保存失败，请检查编码或售价后重试')
      if (!ready.length) return
      const data = await api.listingAutomationAction(action, ready)
      if (data.accepted.length) message.success(action === 'generate'
        ? `已安排 ${data.accepted.length} 款生成资料` : `${data.accepted.length} 款已加入上架队列`)
      if (data.rejected.length) {
        const dialog = modal.warning({ title: data.accepted.length ? '部分记录未受理' : '任务未受理',
          content: <ul>{data.rejected.map(item => <li key={item.id}>
            {item.need ? `#${item.need} ` : ''}{item.message}
            {item.preflight_failed && item.need && <Button size="small" type="link" onClick={() => {
              dialog.destroy()
              nav('/listing/' + encodeURIComponent(item.need!))
            }}>查看详情</Button>}
          </li>)}</ul> })
      }
      void load(true)
    } catch (error) {
      message.error(error instanceof Error ? error.message : '上架工作台暂时无法响应')
    } finally {
      setActionBusy(undefined)
    }
  }

  const load = async (silent = false) => {
    if (!silent) setLoading(true)
    try {
      const r = await api.listing()
      setRows(r.items || [])
      setDown('')
    } catch (e: any) {
      const msg = String(e?.message || e)
      setDown(msg)
      if (!silent) message.error('读取失败：' + msg)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!active) return
    void load(true)
    const t = setInterval(() => { if (!document.hidden) load(true) }, 20000)
    const onWake = () => { if (!document.hidden) load(true) }
    document.addEventListener('visibilitychange', onWake)
    window.addEventListener('focus', onWake)
    return () => {
      clearInterval(t)
      document.removeEventListener('visibilitychange', onWake)
      window.removeEventListener('focus', onWake)
    }
  }, [active])

  const stats = useMemo(() => {
    const c: Record<string, number> = {}
    rows.forEach(r => {
      const k = listingStatus(r).text
      c[k] = (c[k] || 0) + 1
    })
    return c
  }, [rows])
  const statusTabs = useMemo(() => {
    const extra = Object.keys(stats).filter(k => !STATUS_ORDER.includes(k) && stats[k] > 0)
    return [...STATUS_ORDER, ...extra]
  }, [stats])

  const data = useMemo(() => {
    const k = kw.trim().toLowerCase()
    const df = fDate?.[0] ? fDate[0].format('YYYY-MM-DD') : ''
    const dt = fDate?.[1] ? fDate[1].format('YYYY-MM-DD') : ''
    return rows.filter(r => {
      if (fstatus !== '全部' && listingStatus(r).text !== fstatus) return false
      if (isSuper && fOwner && String((r as any).owner_id || '') !== fOwner) return false
      if (isSuper && (df || dt)) {
        const d = String(r.synced_at || r.updated_at || '').slice(0, 10)
        if (!d) return false
        if (df && d < df) return false
        if (dt && d > dt) return false
      }
      if (!k) return true
      const hay = [r.need, r.created_by, r.store, r.style, r.category, (r.colors || []).join(' '), r.out_dir, r.note,
        listingStatus(r).text, r.automation?.product_id || '']
        .filter(Boolean).join(' ').toLowerCase()
      return k.split(/\s+/).every(t => hay.includes(t))
    })
  }, [rows, kw, fstatus, isSuper, fOwner, fDate])

  // 2026-12-23 厅长：主表勾选若干需求 → 复制这些需求的商品ID（逗号隔开，纯ID）
  const copySelectedPids = async () => {
    if (!sel.length) { message.warning('请先在主表左侧勾选要复制的需求'); return }
    const picked = rows.filter(r => sel.includes(r.id))
    const ids = picked.map(r => String(r.automation?.product_id || '')).filter(Boolean)
    if (!ids.length) { message.warning('选中的记录还没有商品ID（未上架成功）'); return }
    const ok = await copyText(ids.join(','))
    if (ok) {
      const miss = picked.length - ids.length
      message.success(`已复制 ${ids.length} 个商品ID（逗号隔开）` + (miss ? `，跳过 ${miss} 条无商品ID` : ''))
    } else message.error('复制失败，请手动选中复制')
  }

  const patch = (r: ListingRow, body: Partial<ListingRow>, okText?: string) => {
    const previous = pendingSaves.current.get(r.id) || Promise.resolve(true)
    const saved = previous.then(async () => {
      try {
        const res = await api.listingUpdate(r.id, body)
        setRows(prev => prev.map(x => x.id === r.id ? { ...x, ...res.item, category: res.item.category || x.category } : x))
        if (okText) message.success(okText)
        return true
      } catch (e: any) {
        message.error('保存失败：' + (e?.message || e))
        return false
      }
    })
    pendingSaves.current.set(r.id, saved)
    void saved.then(() => {
      if (pendingSaves.current.get(r.id) !== saved) return
      pendingSaves.current.delete(r.id)
      void load(true)
    })
  }

  const copyRow = async (r: ListingRow) => {
    const line = [r.need, r.created_by, r.store, r.style, r.category, r.code, r.goods_code,
      (r.colors || []).join('/'), r.out_dir, r.price_normal, r.price_fleece,
      listingStatus(r).text, r.automation?.product_id || ''].join('\t')
    const ok = await copyText(line)
    if (ok) message.success(`已复制 ${r.need}（可直接粘到上架表）`)
    else message.error('复制失败，请手动选中复制')
  }

  const doExport = () => {
    const head = ['需求编号', '创建人', '档口', '款号', '类目', '编码', '商品编码', '颜色', '成品路径',
      '常规拿货价', '加绒拿货价', '状态', '商品ID', '同步时间']
    const lines = [head.map(csvCell).join(',')].concat(data.map(r => [
      r.need, r.created_by, r.store, r.style, r.category, r.code, r.goods_code,
      (r.colors || []).join('/'), r.out_dir, r.price_normal, r.price_fleece,
      listingStatus(r).text, r.automation?.product_id || '', r.synced_at].map(csvCell).join(',')))
    const blob = new Blob(['\ufeff' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `上架信息_${new Date().toISOString().slice(0, 10)}.csv`
    a.click()
    URL.revokeObjectURL(a.href)
  }

  const delRow = (r: ListingRow) => modal.confirm({
    title: `从「上架信息」里删除 ${r.need}？`,
    content: <div style={{ lineHeight: 1.9 }}>
      只删这条上架记录，<b>不动需求清单、不删成品</b>；需要时再同步一次就会回来。
    </div>,
    okText: '删除', okButtonProps: { danger: true },
    onOk: async () => {
      try {
        await api.listingDelete(r.id)
        setSel(prev => prev.filter(x => x !== r.id))
        setRows(prev => prev.filter(x => x.id !== r.id))
        message.success(`已删除 ${r.need}`)
      } catch (e: any) {
        message.error('删除失败：' + (e?.message || e))
        throw e
      }
    },
  })

  const doBatchDelete = async () => {
    setBusy(true)
    try {
      const r = await api.listingBatchDelete(sel)
      message.success(`已删除 ${r.count} 条${r.skipCount ? `，跳过 ${r.skipCount} 条` : ''}`)
      setSel([])
      await load(true)
    } catch (e: any) {
      message.error('批量删除失败：' + (e?.message || e))
    } finally { setBusy(false) }
  }

  const cols: any[] = [
    {
      title: '需求编号', dataIndex: 'need', width: 140, fixed: 'left',
      render: (v: string) => (
        <Tooltip title="查看上架详情">
          <a onClick={() => nav('/listing/' + encodeURIComponent(v))}><LinkOutlined /> {v}</a>
        </Tooltip>
      ),
    },
    {
      title: '创建人', dataIndex: 'created_by', width: 92,
      render: (v: string) => (v ? <Text style={{ fontSize: 12 }}>{v}</Text>
        : <Text type="secondary" style={{ fontSize: 12 }}>—</Text>),
    },
    { title: '档口', dataIndex: 'store', width: 90,
      render: (v: string) => v || <Text type="secondary">—</Text> },
    { title: '款号', dataIndex: 'style', width: 110,
      render: (v: string) => <Text strong>{v || '—'}</Text> },
    { title: '类目', dataIndex: 'category', width: 125,
      render: (v: string) => v || <Text type="warning">待登记</Text> },
    {
      title: <Tooltip title="通用编码 / 班尼路编码（需求里填了会跟着同步过来）">编码</Tooltip>,
      dataIndex: 'code', width: 122,
      render: (v: string, r: ListingRow) => (
        <Select size="small" style={{ width: 108 }} allowClear placeholder="选编码"
          value={v || undefined}
          options={[{ value: '通用', label: '通用编码' }, { value: '班尼路', label: '班尼路编码' }]}
          onChange={x => patch(r, { code: String(x ?? '') },
            x ? `已把 ${r.need} 标为「${x}」编码` : `已清空 ${r.need} 的编码`)} />
      ),
    },
    {
      title: <Tooltip title="上架用的商品编码，手工填">商品编码</Tooltip>,
      dataIndex: 'goods_code', width: 140,
      render: (v: string, r: ListingRow) => (
        <Input key={v || ''} size="small" defaultValue={v} aria-label="商品编码"
          onBlur={e => {
            const nv = e.target.value.trim()
            if (nv !== (r.goods_code || '')) void patch(r, { goods_code: nv })
          }}
          onPressEnter={e => (e.target as HTMLInputElement).blur()} />
      ),
    },
    {
      title: '颜色',
      dataIndex: 'colors', width: 200,
      render: (values: string[]) => (
        <Space size={8} wrap>{(values || []).map((color, i) => {
          const fleece = color.includes('加绒')
          const base = color.replace(/加绒/g, '').trim() || color
          const name = base.replace(/色/g, '').trim() || base
          return <span key={i} aria-label={fleece ? name + ' 加绒' : name}
            style={{ display: 'inline-flex', alignItems: 'center', flexDirection: 'column', minHeight: 25 }}>
            {name}
            {fleece && <span aria-hidden="true" style={{ background: '#389e0d', borderRadius: '50%', width: 5, height: 5 }} />}
          </span>
        })}</Space>
      ),
    },
    {
      title: '成品路径', dataIndex: 'out_dir', width: 260,
      render: (v: string) => <PathCopy value={v} width={232} compact />,
    },
    {
      title: <Tooltip title="填写常规款的拿货价，生成资料时按定价表换算上架价">常规拿货价</Tooltip>,
      dataIndex: 'price_normal', width: 112,
      render: (v: string, r: ListingRow) => (
        <PriceInput value={v}
          onSave={x => patch(r, { price_normal: x }, `已保存 ${r.need} 常规拿货价`)} />
      ),
    },
    {
      title: <Tooltip title="填写加绒款的拿货价，没有加绒色可以留空">加绒拿货价</Tooltip>,
      dataIndex: 'price_fleece', width: 112,
      render: (v: string, r: ListingRow) => (
        <PriceInput value={v}
          onSave={x => patch(r, { price_fleece: x }, `已保存 ${r.need} 加绒拿货价`)} />
      ),
    },
    {
      title: '上架状态', dataIndex: 'status', width: 128,
      render: (_: string, r: ListingRow) => {
        const st = listingStatus(r)
        const gen = genStatusInfo(r)
        return (
          <Space direction="vertical" size={2}>
            <Tag color={st.color} style={{ marginInlineEnd: 0 }}>{st.text}</Tag>
            <Tag color={gen.color} style={{ marginInlineEnd: 0 }}>{gen.text}</Tag>
            {!!missingFields(r).length && <Text type="warning" style={{ fontSize: 12 }}>
              待补{missingFields(r).join('、')}
            </Text>}
          </Space>
        )
      },
    },
    {
      title: '商品ID', dataIndex: 'product_id', width: 196,
      render: (_: any, r: ListingRow) => {
        const pid = r.automation?.product_id
        return pid
          ? <Text copyable={{ text: pid }} style={{ fontSize: 12 }}>{pid}</Text>
          : <Text type="secondary">—</Text>
      },
    },
    {
      title: '登记时间', dataIndex: 'synced_at', width: 150,
      render: (v: string, r: ListingRow) => (
        <Tooltip title={r.synced_by ? `由 ${r.synced_by} 同步` : undefined}>
          <Text type="secondary" style={{ fontSize: 12 }}>{v || '—'}</Text>
        </Tooltip>
      ),
    },
    {
      title: '操作', width: 220, fixed: 'right',
      render: (_: any, r: ListingRow) => (
        <Space size={4}>
          <Button size="small" onClick={() => nav('/listing/' + encodeURIComponent(r.need))}>详情</Button>
          {(Object.keys(actionLabel) as ListingAction[]).map(action =>
            <Button key={action} size="small" type={action === 'queue' ? 'primary' : 'default'}
              disabled={!!actionBusy} loading={actionBusy?.action === action && !actionBusy.batch && actionBusy.ids.includes(r.id)}
              title={action === 'queue' ? '先预检素材，通过后加入上架队列' : undefined}
              onClick={() => { void startListing(action, r.id) }}>{actionLabel[action]}</Button>
          )}
          <Tooltip title="复制这一行">
            <Button size="small" aria-label="复制这一行" icon={<CopyOutlined />} onClick={() => copyRow(r)} />
          </Tooltip>
          <Tooltip title="删除这条上架记录（不动需求/成品）">
            <Button size="small" danger icon={<DeleteOutlined />} onClick={() => delRow(r)} />
          </Tooltip>
        </Space>
      ),
    },
  ]

  return (
    <>
      <Row gutter={12} style={{ marginBottom: 12 }}>
        <Col span={4}><Card size="small">
          <Statistic title="总记录" value={rows.length} suffix="条" /></Card></Col>
        {STATUS_ORDER.map(s => (
          <Col span={5} key={s}><Card size="small">
            <Statistic title={s} value={stats[s] || 0} suffix="条"
              valueStyle={{ color: (({ 待上架: '#d48806', 上架中: '#1677ff',
                上架成功: '#389e0d', 上架失败: '#cf1322' } as Record<string, string>)[s] || '#1677ff') }} />
          </Card></Col>
        ))}
      </Row>

      {down && (
        <Alert type="error" showIcon style={{ marginBottom: 12 }}
          message="后台服务连不上" description={down}
          action={<Button size="small" onClick={() => load()}>重试</Button>} />
      )}

      <Card
        title="上架信息"
        extra={<Space wrap>
          <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => nav('/listing/new')}>新建上架</Button>
          <Button size="small" disabled={!sel.length || !!actionBusy} loading={actionBusy?.batch && actionBusy.action === 'generate'}
            onClick={() => { void startListing('generate') }}>批量生表</Button>
          <Button size="small" disabled={!sel.length || !!actionBusy} loading={actionBusy?.batch && actionBusy.action === 'queue'}
            onClick={() => { void startListing('queue') }}>批量上架</Button>
          <Input size="small" allowClear prefix={<SearchOutlined />}
            placeholder="搜索需求、档口或款号"
            value={kw} onChange={e => setKw(e.target.value)} style={{ width: 320 }} />
          {isSuper && (
            <>
              <Select size="small" allowClear showSearch optionFilterProp="label"
                placeholder="姓名（全部）" style={{ width: 145 }} value={fOwner || undefined}
                options={ownerOpts} onChange={v => { setFOwner(String(v || '')); setSel([]) }} />
              <DatePicker.RangePicker size="small" value={fDate as any}
                placeholder={['同步起', '同步止']}
                onChange={v => { setFDate(v && v[0] && v[1] ? [v[0] as Dayjs, v[1] as Dayjs] : null); setSel([]) }} />
            </>
          )}
          {kw.trim() && <Text type="secondary" style={{ fontSize: 12 }}>
            筛出 {data.length} / {rows.length} 条
          </Text>}
          <Button size="small" icon={<ReloadOutlined />} onClick={() => load()} loading={loading}>刷新</Button>
          <Tooltip title="复制主表左侧勾选的需求的商品ID，多个ID用英文逗号隔开">
            <Button size="small" icon={<CopyOutlined />} disabled={!sel.length}
              onClick={() => { void copySelectedPids() }}>
              复制选中商品ID{sel.length ? `（${sel.length}）` : ''}
            </Button>
          </Tooltip>
          <Button size="small" icon={<DownloadOutlined />} onClick={doExport}
            disabled={!data.length}>导出 CSV</Button>
          <Tooltip title={sel.length ? `删除选中的 ${sel.length} 条上架记录（不动需求/成品）`
            : '先在左侧勾选要删除的记录'}>
            <Button size="small" danger icon={<DeleteOutlined />}
              disabled={!sel.length} loading={busy}
              onClick={() => modal.confirm({
                title: `删除 ${sel.length} 条上架信息？`,
                content: '只删这张表里的记录，不动需求清单和成品文件。',
                okText: '删除', okButtonProps: { danger: true },
                onOk: () => { void doBatchDelete() },
              })}>
              批量删除{sel.length ? `（${sel.length}）` : ''}
            </Button>
          </Tooltip>
        </Space>}
      >
        <Space size={6} wrap style={{ marginBottom: 10 }}>
          {[{ key: '全部', label: `全部 ${rows.length}` }, ...statusTabs.map(s => ({
            key: s, label: `${s} ${stats[s] || 0}`,
          }))].map(o => (
            <Button key={o.key} size="small" type={fstatus === o.key ? 'primary' : 'default'}
              onClick={() => setFstatus(o.key)}>{o.label}</Button>
          ))}
        </Space>
        <Table
          rowKey="id" size="small" dataSource={data} columns={cols}
          loading={loading}
          rowSelection={{
            selectedRowKeys: sel,
            onChange: keys => setSel(keys as string[]),
            preserveSelectedRowKeys: true,
            columnWidth: 36,
          }}
          scroll={{ x: 2220 }}
          pagination={{
            pageSize, showSizeChanger: true, pageSizeOptions: [10, 20, 50, 100],
            onShowSizeChange: (_p, size) => setPageSize(size),
            showTotal: t => `共 ${t} 条`,
          }}
          locale={{ emptyText: <Empty description={
            <span>还没有上架记录，可新建或从需求清单同步</span>
          } /> }}
        />
      </Card>

    </>
  )
}
