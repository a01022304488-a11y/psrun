import React, { useEffect, useMemo, useState } from 'react'
import {
  Card, Row, Col, Statistic, Space, Select, DatePicker, Button, Table,
  Typography, Alert, App as AntApp
} from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import dayjs, { Dayjs } from 'dayjs'
import { api, AuthUser } from '../api'

const { Text } = Typography
const { RangePicker } = DatePicker

/** 成品统计（2026-12-21 厅长）
 *  口径：1 条整套需求 = 1 套（普通需求 + 套装 Sxxxx 合并），状态「待验收 / 已完成」都计入，
 *  按出图完成日期归日；重出、补跑不重复计。
 *  超管（admin 角色）：看全部，可按姓名 + 日期筛选；
 *  管理员 / 只读：只看自己，可按日期筛选。
 *  页面 = 顶部汇总 +「全部」成品套图明细表。 */
export default function Stats() {
  const { message } = AntApp.useApp()
  const nav = useNavigate()
  const [me, setMe] = useState<AuthUser | null>(null)
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(false)
  const [owner, setOwner] = useState('')
  const [range, setRange] = useState<[Dayjs, Dayjs] | null>(null)
  const isSuper = me?.role === 'admin'

  const load = async (own = owner, rg: any = range) => {
    setLoading(true)
    try {
      const r = await api.statsWorkload({
        owner: isSuper ? own : undefined,
        date_from: rg?.[0] ? rg[0].format('YYYY-MM-DD') : '',
        date_to: rg?.[1] ? rg[1].format('YYYY-MM-DD') : '',
      })
      setData(r)
    } catch (e: any) {
      message.error('读取统计失败：' + (e?.message || e))
    } finally { setLoading(false) }
  }

  useEffect(() => {
    api.me().then(r => {
      setMe(r.user || null)
      if (r.user) {
        // 默认全部日期：一进页面就能看到全部成品
        api.statsWorkload({}).then(setData).catch((e: any) => message.error('读取统计失败：' + (e?.message || e)))
      }
    }).catch(() => undefined)
    /* eslint-disable-next-line react-hooks/exhaustive-deps */
  }, [])

  const quick = (kind: 'today' | '7d' | 'month' | 'all') => {
    const t = dayjs()
    let rg: any = [t, t]
    if (kind === '7d') rg = [t.subtract(6, 'day'), t]
    if (kind === 'month') rg = [t.startOf('month'), t]
    if (kind === 'all') rg = null
    setRange(rg)
    void load(owner, rg)
  }

  const owners = data?.owners || []
  const items = data?.items || []
  const today = dayjs().format('YYYY-MM-DD')
  const todayCount = useMemo(
    () => (items || []).filter((x: any) => String(x.completed_at || '').slice(0, 10) === today).length,
    [items, today])
  const days = useMemo(() => new Set((items || []).map((x: any) =>
    String(x.completed_at || '').slice(0, 10)).filter(Boolean)).size, [items])

  const cols: any[] = [
    {
      title: '完成时间', dataIndex: 'completed_at', width: 150,
      sorter: (a: any, b: any) => String(a.completed_at).localeCompare(String(b.completed_at)),
      render: (v: string) => (v
        ? <Text style={{ fontSize: 12 }}>{v.slice(0, 16)}</Text>
        : <Text type="secondary">—</Text>),
    },
    {
      title: '类型', dataIndex: 'kindLabel', width: 92,
      render: (v: string, r: any) => (
        <Text>{v || (r.kind === 'suit' ? '套装套图' : '普通套图')}</Text>
      ),
    },
    {
      title: '需求编号', dataIndex: 'need', width: 124,
      render: (v: string, r: any) => (
        <a onClick={() => nav(r.kind === 'suit'
          ? `/suit/detail/${encodeURIComponent(v)}`
          : `/jobs/${encodeURIComponent(v)}`)}>
          <Text strong>{v}</Text>
        </a>
      ),
    },
    { title: '姓名', dataIndex: 'name', width: 100 },
    { title: '档口', dataIndex: 'store', width: 150, ellipsis: true },
    { title: '款号', dataIndex: 'style', width: 160, ellipsis: true },
    { title: '颜色', dataIndex: 'colors', width: 220, ellipsis: true },
    {
      title: '成品路径', dataIndex: 'outDir', width: 300,
      render: (v: string) => (v
        ? <Text copyable={{ text: v }} style={{ fontSize: 12 }} ellipsis={{ tooltip: v }}>
            {v}
          </Text>
        : <Text type="secondary">—</Text>),
    },
  ]

  const scopeText = !isSuper ? '仅本人' : (owner
    ? `姓名：${owners.find((o: any) => o.id === owner)?.name || owner}`
    : '全部账号')

  return (
    <>
      <Row gutter={12} style={{ marginBottom: 12 }}>
        <Col span={6}><Card size="small"><Statistic title="合计" value={data?.total ?? 0} suffix="套" /></Card></Col>
        <Col span={6}><Card size="small"><Statistic title="今日" value={todayCount} suffix="套" /></Card></Col>
        <Col span={6}><Card size="small"><Statistic title="有出图天数" value={days} suffix="天" /></Card></Col>
        <Col span={6}><Card size="small"><Statistic title="范围" value={scopeText} /></Card></Col>
      </Row>

      <Alert type="info" showIcon style={{ marginBottom: 12 }}
        message="统计口径：1 条整套需求 = 1 套（普通需求 + 套装 Sxxxx 合并）；待验收、已完成都计入；按出图完成日期归日；重出、补跑不重复计。"
        description={isSuper
          ? '超级管理员可看全部账号，按姓名 + 日期筛选。'
          : '管理员账号只能查看自己的出图数据，可按日期筛选。'} />

      <Card
        title={`成品统计 · 全部套图信息（${data?.total ?? 0} 套）`}
        extra={
          <Space wrap>
            {isSuper && (
              <Select allowClear showSearch optionFilterProp="label" placeholder="姓名（全部）"
                style={{ width: 165 }} value={owner || undefined}
                options={owners.map((o: any) => ({ value: o.id, label: `${o.name}（${o.username}）` }))}
                onChange={v => { setOwner(v || ''); void load(v || '', range) }} />
            )}
            <RangePicker size="small" value={range as any}
              placeholder={['出图起', '出图止']}
              onChange={v => {
                const rg: [Dayjs, Dayjs] | null = (v && v[0] && v[1]) ? [v[0] as Dayjs, v[1] as Dayjs] : null
                setRange(rg)
                void load(owner, rg)
              }} />
            <Button size="small" onClick={() => quick('today')}>今天</Button>
            <Button size="small" onClick={() => quick('7d')}>近7天</Button>
            <Button size="small" onClick={() => quick('month')}>本月</Button>
            <Button size="small" type={range === null ? 'primary' : 'default'}
              onClick={() => quick('all')}>全部</Button>
            <Button size="small" icon={<ReloadOutlined />} loading={loading}
              onClick={() => load()}>刷新</Button>
          </Space>
        }
      >
        <Table
          rowKey={(r: any) => `${r.kind}-${r.need}`}
          size="small" loading={loading}
          columns={cols} dataSource={items}
          scroll={{ x: 1300 }}
          pagination={{ pageSize: 20, showSizeChanger: true, pageSizeOptions: [10, 20, 50, 100],
            showTotal: t => `共 ${t} 套` }}
          locale={{ emptyText: '所选范围内没有成品套图' }}
        />
      </Card>
    </>
  )
}
