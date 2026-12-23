import React, { useEffect, useState } from 'react'
import { Card, Tabs, Collapse, Tag, Typography, Space, Alert, Spin, Steps, Descriptions, Empty, App as AntApp, Button } from 'antd'
import { useNavigate } from 'react-router-dom'
import { api, Handbook as HB } from '../api'

const { Text, Paragraph } = Typography

const SEV: Record<string, string> = { 高: 'error', 中: 'warning', 低: 'default' }

export default function Handbook() {
  const { message } = AntApp.useApp()
  const nav = useNavigate()
  const [data, setData] = useState<HB | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    (async () => {
      try {
        setData(await api.handbook())
      } catch (e: any) {
        message.error('读取台账失败：' + e.message)
      } finally {
        setLoading(false)
      }
    })()
  }, [])

  if (loading) return <Card><Spin /></Card>
  if (!data) return <Card><Empty description="台账未加载" /></Card>

  const eCodes = (b: any) => {
    const t = [b.title, b.symptom, b.root_cause, b.fix, b.verify].join(' ')
    return Array.from(new Set((t.match(/E\d+(?:\.\d+)?/g) || [])))
  }
  const bugItems = data.changelog.map(b => ({
    key: b.id,
    label: (
      <Space size={8} wrap>
        <Tag color={SEV[b.severity] || 'default'}>{b.severity}</Tag>
        <Text code>{b.id}</Text>
        <Text strong>{b.title}</Text>
        <Text type="secondary" style={{ fontSize: 12 }}>{b.date}</Text>
        {eCodes(b).slice(0, 3).map(c => <Tag key={c} color="green" style={{ marginInlineEnd: 0 }}>{c}</Tag>)}
        {eCodes(b).length === 0 && <Tag style={{ marginInlineEnd: 0 }}>未沉淀</Tag>}
      </Space>
    ),
    children: (
      <Descriptions column={1} size="small" bordered
        styles={{ label: { width: 90, verticalAlign: 'top' } }}>
        <Descriptions.Item label="现象">{b.symptom}</Descriptions.Item>
        <Descriptions.Item label="根因">{b.root_cause}</Descriptions.Item>
        <Descriptions.Item label="修法">{b.fix}</Descriptions.Item>
        <Descriptions.Item label="验证">{b.verify}</Descriptions.Item>
        <Descriptions.Item label="影响面">{b.scope}</Descriptions.Item>
        <Descriptions.Item label="涉及文件">
          <Space direction="vertical" size={2}>
            {b.files.map(f => <Text key={f} code style={{ fontSize: 12 }}>{f}</Text>)}
          </Space>
        </Descriptions.Item>
      </Descriptions>
    )
  }))

  return (
    <>
      <Alert type="info" showIcon style={{ marginBottom: 16 }}
        message={`缺陷台账 = 历史错题本（只读，更新于 ${data.updated}）`}
        description={<span>
          每条都是<Text strong>已经发生并修过</Text>的引擎/流程错误，记录现象、根因、修法、验证，用来快速定位同类问题和沉淀规则；
          它<Text strong>不是待修清单</Text>。修图相关问题去「规则库」对照口径。
          <Space size={8} style={{ marginLeft: 10 }}>
            <Button size="small" onClick={() => nav('/rules')}>看对应规则</Button>
          </Space>
        </span>} />

      <Card styles={{ body: { paddingTop: 8 } }}>
        <Tabs
          items={[
            {
              key: 'bugs',
              label: `缺陷台账 · 历史踩坑（${data.changelog.length}）`,
              children: (
                <Collapse items={bugItems} defaultActiveKey={data.changelog.slice(0, 1).map(b => b.id)} />
              )
            },
            {
              key: 'pipeline',
              label: `出图逻辑（${data.pipeline.length} 步）`,
              children: (
                <Steps
                  direction="vertical"
                  size="small"
                  current={-1}
                  items={data.pipeline.map(s => ({
                    title: <Space size={8}><Text strong>{s.name}</Text><Text code style={{ fontSize: 12 }}>{s.code}</Text></Space>,
                    description: <Paragraph style={{ margin: 0, maxWidth: 860 }}>{s.desc}</Paragraph>,
                    status: 'process' as const
                  }))}
                />
              )
            },
            {
              key: 'conv',
              label: `硬约定（${data.conventions.length}）`,
              children: (
                <Space direction="vertical" size={10} style={{ width: '100%' }}>
                  {data.conventions.map((c, i) => (
                    <div key={i} style={{ display: 'flex', gap: 8 }}>
                      <Tag color="blue">{i + 1}</Tag>
                      <Text style={{ flex: 1 }}>{c}</Text>
                    </div>
                  ))}
                </Space>
              )
            }
          ]}
        />
      </Card>
    </>
  )
}
