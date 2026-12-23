import React, { useEffect, useState, useCallback, useMemo } from 'react'
import {
  Card, Table, Tag, Space, Button, Input, Typography, App as AntApp, Popconfirm, Tooltip,
  Drawer, Row, Col, Image, Empty, Spin, Dropdown, DatePicker, Select,
} from 'antd'
import { PlusOutlined, ReloadOutlined, ThunderboltOutlined, DeleteOutlined,
  PictureOutlined, FileSearchOutlined, EditOutlined, MoreOutlined } from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import dayjs, { Dayjs } from 'dayjs'
import { api, withTok, AuthUser } from '../api'

const { Text } = Typography

type SuitReq = {
  need: string
  top_store: string; top_style: string; top_product_name: string
  top_colors: string[]; top_all_fleece: number; top_src: string
  bot_store: string; bot_style: string; bot_product_name: string
  bot_colors: string[]; bot_all_fleece: number; bot_src: string
  size: string
  m1_tpl: string; m2_tpl: string; m3_tpl: string; m4_tpl: string; m5_tpl: string
  v2tpl: string; v3tpl: string; v4tpl: string; v5tpl: string
  flame: string; sku_flame: string; note: string
  status: string; created_at: string; created_by?: string
  owner_id?: string; owner_name?: string; completed_at?: string
  // 2026-12-14：清单新增 输出路径 / 进度 / 出图耗时
  outdir?: string; progress?: string; duration_s?: number; out_count?: number
}

const STATUS: Record<string, { color: string; text: string }> = {
  new: { color: 'default', text: '未开始' },
  queued: { color: 'processing', text: '排队中' },
  running: { color: 'processing', text: '出图中' },
  review: { color: 'gold', text: '待验收' },
  done: { color: 'green', text: '已完成' },
  failed: { color: 'red', text: '失败' },
  void: { color: 'default', text: '已删除' },
}

/** 套装需求清单（E274）。一行 = 一套（上衣 + 裤子），
 *  档口/款号/品名/颜色/加绒/素材/成分 各自一份，模板/尺寸/火焰 共同一份。 */
export default function SuitRequirements() {
  const nav = useNavigate()
  const { message } = AntApp.useApp()
  const [items, setItems] = useState<SuitReq[]>([])
  const [loading, setLoading] = useState(false)
  const [q, setQ] = useState('')
  // 2026-12-21：超管按姓名 + 出图日期筛选；管理员只看自己的（后端隔离）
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
  const shown = useMemo(() => {
    const df = fDate?.[0] ? fDate[0].format('YYYY-MM-DD') : ''
    const dt = fDate?.[1] ? fDate[1].format('YYYY-MM-DD') : ''
    return items.filter(r => {
      if (isSuper && fOwner && String(r.owner_id || '') !== fOwner) return false
      if (isSuper && (df || dt)) {
        const d = String(r.completed_at || '').slice(0, 10)
        if (!d) return false
        if (df && d < df) return false
        if (dt && d > dt) return false
      }
      return true
    })
  }, [items, isSuper, fOwner, fDate])
  // 2026-12-13：出整套 + 成品预览
  const [busy, setBusy] = useState<string>('')
  const [drawer, setDrawer] = useState<SuitReq | null>(null)
  const [outs, setOuts] = useState<any>(null)
  const [outLoading, setOutLoading] = useState(false)

  const load = useCallback(() => {
    setLoading(true)
    api.suitReqList(q)
      .then((r: any) => setItems(r.items || []))
      .catch((e: any) => message.error('读取失败：' + (e?.message || e)))
      .finally(() => setLoading(false))
  }, [q])

  useEffect(() => { load() }, [load])

  // 有排队/在跑的套装 → 每 5 秒刷新一次状态
  useEffect(() => {
    const live = items.some(r => r.status === 'queued' || r.status === 'running')
    if (!live) return
    const t = setInterval(() => load(), 5000)
    return () => clearInterval(t)
  }, [items, load])

  async function runAll(r: SuitReq) {
    setBusy(r.need)
    try {
      const res: any = await api.suitReqRun(r.need)
      message.success('已入队，开始出整套：' + (res?.outdir || ''))
      load()
    } catch (e: any) {
      message.error('出图失败：' + (e?.message || e))
    } finally { setBusy('') }
  }

  async function openOuts(r: SuitReq) {
    setDrawer(r); setOuts(null); setOutLoading(true)
    try {
      setOuts(await api.suitReqOutputs(r.need))
    } catch (e: any) {
      message.error('读取成品失败：' + (e?.message || e))
    } finally { setOutLoading(false) }
  }

  async function del(need: string) {
    try {
      await api.suitReqDelete(need)
      message.success('已删除 ' + need)
      load()
    } catch (e: any) {
      message.error('删除失败：' + (e?.message || e))
    }
  }

  const cols: any[] = [
    {
      title: '套装编号', dataIndex: 'need', width: 116, fixed: 'left',
      render: (v: string) => (
        <a onClick={() => nav(`/suit/detail/${encodeURIComponent(v)}`)}>
          <Text strong>{v}</Text>
        </a>
      ),
    },
    {
      title: '创建人', width: 86,
      render: (_: any, r: SuitReq) => (r.owner_name || r.created_by || <Text type="secondary">—</Text>),
    },
    {
      title: '完成时间', width: 118,
      render: (_: any, r: SuitReq) => (r.completed_at
        ? <Tooltip title={r.completed_at}><Text style={{ fontSize: 12 }}>{String(r.completed_at).slice(5, 16)}</Text></Tooltip>
        : <Text type="secondary">—</Text>),
    },
    {
      title: '上衣', width: 190,
      render: (_: any, r: SuitReq) => (
        <div>
          <Tag color="blue">{r.top_store || '—'}</Tag>
          <Text>{r.top_style || '—'}</Text>
          {r.top_product_name && <Text type="secondary" style={{ marginLeft: 6 }}>{r.top_product_name}</Text>}
        </div>
      ),
    },
    {
      title: '裤子', width: 190,
      render: (_: any, r: SuitReq) => (
        <div>
          <Tag color="purple">{r.bot_store || '—'}</Tag>
          <Text>{r.bot_style || '—'}</Text>
          {r.bot_product_name && <Text type="secondary" style={{ marginLeft: 6 }}>{r.bot_product_name}</Text>}
        </div>
      ),
    },
    {
      title: '颜色（上衣 / 裤子）', width: 200,
      render: (_: any, r: SuitReq) => {
        const f = (a: string[], fl: number) => ((a || []).join('/') || '—') + (fl ? ' · 全加绒' : '')
        return (
          <div>
            <div><Text type="secondary">上：</Text>{f(r.top_colors, r.top_all_fleece)}</div>
            <div><Text type="secondary">下：</Text>{f(r.bot_colors, r.bot_all_fleece)}</div>
          </div>
        )
      },
    },
    {
      title: '模板（主图1–5）', width: 190,
      render: (_: any, r: SuitReq) => {
        const codes = [r.m1_tpl, r.m2_tpl, r.m3_tpl, r.m4_tpl, r.m5_tpl]
        return (
          <Space size={4} wrap>
            {codes.map((c, i) => (
              <Tooltip key={i} title={c ? `主图${i + 1}：${c}` : `主图${i + 1}：原图直出`}>
                <Tag color={c ? 'blue' : 'default'} style={{ marginRight: 0 }}>
                  {i + 1}{c ? '·' + c : '·原图'}
                </Tag>
              </Tooltip>
            ))}
          </Space>
        )
      },
    },
    {
      title: '尺寸', dataIndex: 'size', width: 100,
      render: (v: string) => v || '—',
    },
    {
      title: '创建人', width: 90,
      render: (_: any, r: SuitReq) => <Text>{r.created_by || '—'}</Text>,
    },
    {
      title: '输出路径', width: 300,
      render: (_: any, r: SuitReq) => (
        <Text copyable={!!r.outdir} style={{ fontSize: 12 }}
          ellipsis={{ tooltip: r.outdir }}>{r.outdir || '—'}</Text>
      ),
    },
    {
      title: '进度', width: 130,
      render: (_: any, r: SuitReq) => {
        const st = STATUS[r.status] || STATUS.new
        return <Tag color={st.color}>{r.progress || st.text}</Tag>
      },
    },
    {
      title: '出图耗时', width: 100,
      render: (_: any, r: SuitReq) => {
        const d = Number(r.duration_s || 0)
        if (!d) return <Text type="secondary">—</Text>
        return <Text>{Math.floor(d / 60)}分{d % 60}秒</Text>
      },
    },
    {
      title: '状态', width: 90,
      render: (_: any, r: SuitReq) => {
        const m = STATUS[r.status] || STATUS.new
        return <Tag color={m.color}>{m.text}</Tag>
      },
    },

    {
      title: '操作', width: 250, fixed: 'right',
      render: (_: any, r: SuitReq) => {
        const live = r.status === 'queued' || r.status === 'running'
        return (
          <Space size={4}>
            <Button size="small" type={live ? 'default' : 'primary'} ghost
              icon={<ThunderboltOutlined />} loading={busy === r.need} disabled={live}
              onClick={() => runAll(r)}>出整套</Button>
            <Tooltip title="看详情（登记信息 / 成品）">
              <Button size="small" icon={<FileSearchOutlined />}
                onClick={() => nav(`/suit/detail/${encodeURIComponent(r.need)}`)} />
            </Tooltip>
            <Tooltip title="编辑全部字段">
              <Button size="small" icon={<EditOutlined />}
                onClick={() => nav(`/suit/edit/${encodeURIComponent(r.need)}`)} />
            </Tooltip>
            <Dropdown trigger={['click']} menu={{
              items: [
                { key: 'out', icon: <PictureOutlined />, label: '成品预览' },
                { type: 'divider' as const },
                { key: 'del', icon: <DeleteOutlined />, danger: true, label: '删除记录' },
              ],
              onClick: ({ key }) => {
                if (key === 'out') openOuts(r)
                if (key === 'del') del(r.need)
              },
            }}>
              <Button size="small" icon={<MoreOutlined />} />
            </Dropdown>
          </Space>
        )
      },
    },
  ]

  return (
    <div style={{ padding: 16 }}>
      <Card
        title="套装需求清单"
        extra={
          <Space>
            <Input.Search allowClear placeholder="搜编号 / 款号 / 档口" style={{ width: 240 }}
              value={q} onChange={e => setQ(e.target.value)} onSearch={() => load()} />
            {isSuper && (
              <>
                <Select allowClear showSearch optionFilterProp="label" placeholder="姓名（全部）"
                  style={{ width: 150 }} value={fOwner || undefined} options={ownerOpts}
                  onChange={v => setFOwner(String(v || ''))} />
                <DatePicker.RangePicker value={fDate as any} placeholder={['出图起', '出图止']}
                  onChange={v => setFDate(v && v[0] && v[1] ? [v[0] as Dayjs, v[1] as Dayjs] : null)} />
              </>
            )}
            <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={() => nav('/suit/new')}>
              套装新建需求
            </Button>
          </Space>
        }
      >
        <Text type="secondary" style={{ display: 'block', marginBottom: 8 }}>
          一行 = 一套（上衣 + 裤子）。档口/款号/品名/颜色/加绒/素材/成分 各填一份；
          尺寸/模板/火焰/备注 两件共同生效。
        </Text>
        <Table
          rowKey="need" size="small" dataSource={shown} columns={cols} loading={loading}
          scroll={{ x: 1900 }} pagination={{ pageSize: 50, showSizeChanger: true }}
          locale={{ emptyText: '还没有套装需求，点右上角「套装新建需求」' }}
        />
      </Card>

      <Drawer width={980} open={!!drawer} onClose={() => setDrawer(null)}
        title={drawer ? `成品 · ${drawer.need}（${drawer.top_style}+${drawer.bot_style}）` : ''}>
        {outLoading && <div style={{ textAlign: 'center', padding: 40 }}><Spin tip="读取中…" /></div>}
        {!outLoading && outs && (
          <>
            <Text type="secondary" style={{ fontSize: 12 }}>
              输出目录：{outs.outdir || '—'}　{outs.items?.length ? `共 ${outs.items.length} 张` : ''}
            </Text>
            {!outs.items?.length
              ? <Empty description="还没有成品，点「出整套」" style={{ marginTop: 40 }} />
              : ["根目录", "SKU", "SKU_加绒"].map(g => {
                  const list = (outs.items || []).filter((x: any) => x.group === g)
                  if (!list.length) return null
                  return (
                    <div key={g} style={{ marginTop: 16 }}>
                      <Text strong>{g}</Text>
                      <Row gutter={8} style={{ marginTop: 8 }}>
                        {list.map((it: any) => (
                          <Col key={it.path} span={6} style={{ marginBottom: 10 }}>
                            <a href={withTok(`/api/suit/file?path=${encodeURIComponent(it.path)}`)}
                              target="_blank" title={it.name}>
                              <Image src={api.suitThumb(drawer?.need || '', g, it.name, 320)}
                                preview={{ src: withTok(`/api/suit/file?path=${encodeURIComponent(it.path)}`) }}
                                height={110} width="100%"
                                style={{ objectFit: 'contain', background: '#fafafa' }} />
                            </a>
                            <div style={{ fontSize: 11, color: '#888', marginTop: 2 }}>{it.name}</div>
                          </Col>
                        ))}
                      </Row>
                    </div>
                  )
                })}
          </>
        )}
      </Drawer>
    </div>
  )
}
