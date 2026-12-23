import React, { useEffect, useMemo, useState } from 'react'
import {
  Card, Table, Tag, Button, Space, Input, Select, Typography, Empty
} from 'antd'
import { ReloadOutlined, SearchOutlined } from '@ant-design/icons'
import { api, AuditRow } from '../api'
import { ACTION_CN, AuditDiff, actorCN, humanSummary } from '../auditText'

const { Text } = Typography

const ACTIONS = Object.keys(ACTION_CN)

function Diff({ before, after }: { before: any; after: any }) {
  return <AuditDiff before={before} after={after} />
}

export default function Audit() {
  const [rows, setRows] = useState<AuditRow[]>([])
  const [loading, setLoading] = useState(true)
  const [actor, setActor] = useState('')
  const [action, setAction] = useState('')
  const [target, setTarget] = useState('')

  const load = async () => {
    setLoading(true)
    try { setRows(await api.audit(target, 500, actor, action)) }
    catch (e) { console.error(e) }
    finally { setLoading(false) }
  }
  useEffect(() => { load() /* eslint-disable-next-line */ }, [])

  const actors = useMemo(
    () => Array.from(new Set(rows.map(r => r.actor).filter(Boolean))).sort(),
    [rows])

  return (
    <Card
      title="操作审计（字段级）"
      extra={
        <Space wrap>
          <Select size="small" allowClear placeholder="操作人" style={{ width: 140 }}
            value={actor || undefined} onChange={v => setActor(v || '')}
            options={actors.map(a => ({ value: a, label: a }))} />
          <Select size="small" allowClear placeholder="动作" style={{ width: 150 }}
            value={action || undefined} onChange={v => setAction(v || '')}
            options={ACTIONS.map(a => ({ value: a, label: ACTION_CN[a] }))} />
          <Input size="small" allowClear prefix={<SearchOutlined />} placeholder="需求号"
            value={target} onChange={e => setTarget(e.target.value)} style={{ width: 120 }} />
          <Button size="small" icon={<ReloadOutlined />} onClick={load} loading={loading}>查询</Button>
        </Space>
      }
    >
      <Table
        rowKey="id" size="small" dataSource={rows} loading={loading}
        pagination={{ pageSize: 30, showTotal: t => `共 ${t} 条` }}
        locale={{ emptyText: <Empty description="没有符合条件的记录" /> }}
        expandable={{
          rowExpandable: r => !!(r.before_json && r.after_json),
          expandedRowRender: r => <Diff before={r.before_json} after={r.after_json} />,
        }}
        columns={[
          { title: '时间', dataIndex: 'ts', width: 160 },
          { title: '操作人', dataIndex: 'actor', width: 110,
            render: (a: string) => actorCN(a) },
          {
            title: '动作', dataIndex: 'action', width: 110,
            render: (a: string) => <Tag>{ACTION_CN[a] || a}</Tag>
          },
          { title: '需求', dataIndex: 'target_id', width: 80 },
          { title: '说明', dataIndex: 'summary', ellipsis: true,
            render: (_: any, r: AuditRow) => humanSummary(r) },
        ]}
      />
    </Card>
  )
}
