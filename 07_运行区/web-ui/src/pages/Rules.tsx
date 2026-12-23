import React, { useEffect, useMemo, useState } from 'react'
import {
  Card, Table, Tag, Input, Space, Typography, Row, Col, Statistic, Segmented,
  Alert, App as AntApp, Empty, Button, Steps, Tooltip,
} from 'antd'
import { ReloadOutlined, SearchOutlined } from '@ant-design/icons'
import { api } from '../api'
import useAutoRefresh from '../hooks/useAutoRefresh'

const { Text, Paragraph } = Typography

const STAGE: Record<string, { text: string; color: string }> = {
  full: { text: '代码 + 验收', color: 'success' },
  code: { text: '只有代码', color: 'processing' },
  check: { text: '只有验收', color: 'warning' },
  // 2026-11-26：天生无法自动判定的规则不再挂「仅文档」，改登记为人工确认项 / 并入他条
  manual: { text: '人工确认', color: 'purple' },
  merged: { text: '已并入', color: 'cyan' },
  doc: { text: '仅文档', color: 'default' },
  dead: { text: '已作废', color: 'default' },
}

/**
 * 2026-11-24 用户要求：把「事件 → 规则 → 工程落地」串成一条链展示，不要四张互不相干的清单。
 * 规则本体只存一处（纪律清单 md）；台账是来源事件，代码与 check_suite 是落地。
 */
export default function Rules() {
  const { message } = AntApp.useApp()
  const [data, setData] = useState<any>(null)
  // 2026-11-27：pageSize 写死会被下次渲染重置 → 受控
  const [pageSize, setPageSize] = useState(20)
  const [loading, setLoading] = useState(true)
  const [kw, setKw] = useState('')
  const [tab, setTab] = useState('all')

  const load = async (silent = false) => {
    if (!silent) setLoading(true)
    try {
      setData(await api.rulesDoc())
    } catch (e: any) {
      message.error('读取规则失败：' + (e.message || e))
    } finally { if (!silent) setLoading(false) }
  }
  useEffect(() => { load() /* eslint-disable-next-line */ }, [])
  // 2026-12-02 厅长：每 5 秒自动刷新（静默）
  useAutoRefresh(() => load(true))

  const rows = useMemo(() => {
    const all = (data?.items || []) as any[]
    const q = kw.trim().toLowerCase()
    return all.filter(r => {
      if (tab !== 'all' && r.stage !== tab) return false
      if (!q) return true
      const bugs = (r.bugs || []).map((b: any) => b.id).join(' ')
      return (r.code + ' ' + r.title + ' ' + r.summary + ' ' + bugs).toLowerCase().includes(q)
    })
  }, [data, kw, tab])

  const st = data?.stages || {}

  return (
    <>
      <div style={{ display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between', marginBottom: 14 }}>
        <div>
          <Text type="secondary" style={{ fontSize: 12 }}>台账与逻辑 / 规则库</Text>
          <h2 style={{ margin: '4px 0 2px', fontSize: 20 }}>通用规则（一条规则的一生）</h2>
          <Text type="secondary" style={{ fontSize: 12 }}>
            规则只写一份：00_文档/rules/上架图-出图纪律与自检清单.md
          </Text>
        </div>
        <Button icon={<ReloadOutlined />} onClick={() => load()}>刷新</Button>
      </div>

      <Card size="small" style={{ marginBottom: 12 }}>
        <Steps size="small" current={3} items={[
          { title: '① 发生', description: '缺陷台账 BUG / 日记' },
          { title: '② 抽象成规则', description: '纪律清单 E 编号' },
          { title: '③ 写进引擎', description: 'psrun 代码引用该编号' },
          { title: '④ 自动拦截', description: 'check_suite 同名项' },
        ]} />
        <Text type="secondary" style={{ fontSize: 12 }}>
          自动验收不是另一份规则：它就是同一个 E 编号在 check_suite 里的执行项。缺哪一环，下面状态就写哪一环。
        </Text>
      </Card>

      <Row gutter={12} style={{ marginBottom: 12 }}>
        <Col span={4}><Card size="small"><Statistic title="规则总数" value={data?.total ?? 0} /></Card></Col>
        <Col span={4}><Card size="small"><Statistic title="闭环" value={st.full ?? 0}
          valueStyle={{ color: '#389e0d' }} /></Card></Col>
        <Col span={4}><Card size="small"><Statistic title="只有代码" value={st.code ?? 0}
          valueStyle={{ color: '#1677ff' }} /></Card></Col>
        <Col span={4}><Card size="small"><Statistic title="人工确认" value={st.manual ?? 0}
          valueStyle={{ color: '#722ed1' }} /></Card></Col>
        <Col span={4}><Card size="small"><Statistic title="已并入他条" value={st.merged ?? 0}
          valueStyle={{ color: '#13c2c2' }} /></Card></Col>
        <Col span={4}><Card size="small"><Statistic title="仍仅文档" value={st.doc ?? 0}
          valueStyle={{ color: (st.doc ?? 0) > 0 ? '#cf1322' : '#8c8c8c' }} /></Card></Col>
      </Row>

      <Alert type="info" showIcon style={{ marginBottom: 12 }}
        message="怎么新增：先在纪律清单加 E 条（写清现象、判据），再在引擎里按它写代码，最后在 check_suite 加同名验收。"
        description={<span>
          台账里的 BUG 正文只要写到 E 编号，本页就会自动把它算作这条规则的「来源事件」。<br />
          <b>「人工确认」不是未落地</b>：这类规则天生无法自动判定（目检 / 审美 / 一次性记录），
          已在 <code>psrun/rule_registry.py</code> 登记「看什么、怎么判」，验收时逐条确认；
          「已并入」表示该条由另一个编号的验收覆盖，不重复造闸。
        </span>} />

      <Card size="small" styles={{ body: { padding: 0 } }} loading={loading}>
        <div style={{ padding: '10px 14px', borderBottom: '1px solid #f0f0f0', display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' }}>
          <Segmented value={tab} onChange={v => setTab(String(v))}
            options={[{ label: '全部', value: 'all' }, { label: '闭环', value: 'full' },
              { label: '只有代码', value: 'code' }, { label: '只有验收', value: 'check' },
              { label: '人工确认', value: 'manual' }, { label: '已并入', value: 'merged' },
              { label: '仅文档', value: 'doc' }, { label: '已作废', value: 'dead' }]} />
          <Input allowClear prefix={<SearchOutlined />} placeholder="搜编号 / 规则 / BUG 号，如 E165、压字、BUG-019"
            style={{ width: 340 }} value={kw} onChange={e => setKw(e.target.value)} />
          <Text type="secondary" style={{ fontSize: 12 }}>共 {rows.length} 条</Text>
        </div>
        <Table rowKey="code" size="small" dataSource={rows}
          pagination={{
            pageSize, showSizeChanger: true, pageSizeOptions: [10, 20, 50, 100],
            onShowSizeChange: (_p, size) => setPageSize(size),
          }}
          locale={{ emptyText: <Empty description="没有匹配的规则" /> }}
          expandable={{ expandedRowRender: (r: any) => (
            <div style={{ fontSize: 12, color: '#595959' }}>
              <Paragraph style={{ margin: '0 0 6px' }}>{r.summary || '—'}</Paragraph>
              <div>
                来源事件：
                {(r.bugs || []).length === 0 ? <Text type="secondary">台账里没记（早期规则）</Text>
                  : (r.bugs || []).map((b: any) => (
                    <Tag key={b.id} color={b.severity === '高' ? 'error' : 'warning'} style={{ marginBottom: 2 }}>
                      {b.id} · {b.date}
                    </Tag>
                  ))}
              </div>
            </div>
          ) }}
          columns={[
            { title: '编号', dataIndex: 'code', width: 78, render: (t: string) => <Text code>{t}</Text> },
            { title: '规则', dataIndex: 'title', ellipsis: true },
            {
              title: '来源', width: 190,
              render: (_: any, r: any) => (r.bugs || []).length === 0
                ? <Text type="secondary" style={{ fontSize: 11 }}>—</Text>
                : <Space size={4} wrap>
                  {(r.bugs || []).slice(0, 2).map((b: any) => <Tag key={b.id}>{b.id}</Tag>)}
                  {(r.bugs || []).length > 2 && <Text type="secondary" style={{ fontSize: 11 }}>+{r.bugs.length - 2}</Text>}
                </Space>
            },
            {
              title: '落地', width: 300,
              render: (_: any, r: any) => (
                <Space size={4} wrap>
                  {r.impl && r.impl !== '-' && (
                    <Tooltip title={r.note || ''}>
                      <Text style={{ fontSize: 11 }} ellipsis={{ tooltip: r.impl }}>
                        {String(r.impl).split('；')[0].slice(0, 42)}
                      </Text>
                    </Tooltip>
                  )}
                  {(r.code_files || []).map((f: string) => <Tag key={f} color="blue">{f}</Tag>)}
                  {r.auto && <Tag color="green">验收</Tag>}
                  {r.stage === 'manual' && <Tag color="purple">人工</Tag>}
                  {r.merged_into && <Tag color="cyan">→ {r.merged_into}</Tag>}
                  {r.stage === 'doc' && <Text type="secondary" style={{ fontSize: 11 }}>未落地</Text>}
                </Space>
              )
            },
            {
              title: '状态', width: 110,
              render: (_: any, r: any) => <Tag color={STAGE[r.stage]?.color}>{STAGE[r.stage]?.text || r.stage}</Tag>
            },
          ]} />
      </Card>
    </>
  )
}
