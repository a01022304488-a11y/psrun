import React, { useEffect, useMemo, useState } from 'react'
import {
  Card, Row, Col, Tag, Button, Space, Typography, Input, InputNumber, Switch,
  Alert, Spin, Divider, Table, App as AntApp, Badge, Collapse
} from 'antd'
import { SaveOutlined, ReloadOutlined, UndoOutlined, FileTextOutlined } from '@ant-design/icons'
import { api, ConfigData, ConfigItem } from '../api'
import MaterialRules from '../components/MaterialRules'

const { Text, Paragraph } = Typography

export default function Config() {
  const { message } = AntApp.useApp()
  const [data, setData] = useState<ConfigData | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [values, setValues] = useState<Record<string, any>>({})

  const load = async () => {
    setLoading(true)
    try {
      const r = await api.config()
      setData(r)
      const v: Record<string, any> = {}
      r.groups.forEach(g => g.items.forEach(it => { v[it.key] = it.value }))
      setValues(v)
    } catch (e: any) {
      message.error('读取配置失败：' + (e.message || e))
    } finally { setLoading(false) }
  }
  useEffect(() => { load() /* eslint-disable-next-line */ }, [])

  const items = useMemo(
    () => (data?.groups || []).flatMap(g => g.items.map(it => ({ ...it, group: g.name }))),
    [data])

  const changed = useMemo(
    () => items.filter(it => values[it.key] !== it.value),
    [items, values])

  const setVal = (k: string, v: any) => setValues(prev => ({ ...prev, [k]: v }))

  const save = async () => {
    if (!changed.length) { message.info('没有改动'); return }
    const payload: Record<string, any> = {}
    changed.forEach(it => { payload[it.key] = values[it.key] })
    setSaving(true)
    try {
      const r = await api.saveConfig(payload)
      message.success(r.message)
      await load()
    } catch (e: any) {
      message.error('保存失败：' + (e.message || e))
    } finally { setSaving(false) }
  }

  const control = (it: ConfigItem & { group?: string }) => {
    if (it.type === 'bool') {
      return <Switch checked={!!values[it.key]}
        onChange={v => setVal(it.key, v)} checkedChildren="开" unCheckedChildren="关" />
    }
    if (it.type === 'int' || it.type === 'float') {
      return (
        <Space.Compact>
          <InputNumber
            style={{ width: 150 }}
            value={values[it.key]}
            min={it.min ?? undefined}
            max={it.max ?? undefined}
            step={it.type === 'float' ? 0.01 : 1}
            onChange={v => setVal(it.key, v)}
          />
          {it.unit && <span style={{ padding: '4px 8px', color: '#8c8c8c' }}>{it.unit}</span>}
        </Space.Compact>
      )
    }
    return <Input style={{ width: 380 }} value={values[it.key]}
      onChange={e => setVal(it.key, e.target.value)} />
  }

  if (loading && !data) return <Spin style={{ display: 'block', margin: '80px auto' }} />

  const st = data?.status

  return (
    <>
      <Card size="small" style={{ marginBottom: 12 }}
        title={<Space size={8}><FileTextOutlined /><Text>常用配置</Text>
          {changed.length > 0 && <Badge count={changed.length} size="small" />}
        </Space>}
        extra={<Space size={8}>
          <Button size="small" icon={<ReloadOutlined />} onClick={load}>重新读取</Button>
          <Button size="small" type="primary" icon={<SaveOutlined />}
            loading={saving} disabled={!changed.length} onClick={save}>
            保存{changed.length ? `（${changed.length} 项）` : ''}
          </Button>
        </Space>}>
        <Paragraph copyable={{ text: st?.path }} style={{ marginBottom: 4, fontFamily: 'monospace', fontSize: 12 }}>
          {st?.path}
        </Paragraph>
        <Space size={12} wrap>
          <Tag color={st?.exists ? 'success' : 'warning'}>{st?.exists ? '配置文件已存在' : '尚未生成（用内置默认值）'}</Tag>
          {st?.updated_at && <Text type="secondary" style={{ fontSize: 12 }}>更新于 {st.updated_at}</Text>}
          <Text type="secondary" style={{ fontSize: 12 }}>
            保存后：新的出图 / 验收进程立即生效；后台服务的路径类配置需重启后刷新
          </Text>
        </Space>
        {st?.error && <Alert style={{ marginTop: 8 }} type="error" showIcon message={st.error} />}
      </Card>

      {(data?.groups || []).map(g => (
        <Card key={g.name} size="small" title={`${g.name}（${g.items.length}）`}
          style={{ marginBottom: 12 }} styles={{ body: { padding: '4px 16px' } }}>
          {g.items.map((it, i) => {
            const dirty = values[it.key] !== it.value
            return (
              <div key={it.key}>
                {i > 0 && <Divider style={{ margin: '10px 0' }} />}
                <Row align="middle" gutter={16} wrap={false}>
                  <Col flex="auto">
                    <Space size={6} wrap>
                      <Text strong>{it.label}</Text>
                      <Text code style={{ fontSize: 11 }}>{it.key}</Text>
                      {dirty && <Tag color="processing" style={{ marginRight: 0 }}>已改</Tag>}
                      {it.modified && !dirty && <Tag color="warning" style={{ marginRight: 0 }}>非默认</Tag>}
                    </Space>
                    <div>
                      <Text type="secondary" style={{ fontSize: 12 }}>{it.desc}</Text>
                      {it.min != null && it.max != null && (
                        <Text type="secondary" style={{ fontSize: 12 }}>（范围 {it.min}–{it.max}{it.unit}）</Text>
                      )}
                    </div>
                  </Col>
                  <Col flex="none">
                    <Space size={8}>
                      {control(it)}
                      <Button size="small" type="text" icon={<UndoOutlined />}
                        disabled={values[it.key] === it.default}
                        onClick={() => setVal(it.key, it.default)}
                        title={`恢复默认：${String(it.default)}`} />
                    </Space>
                  </Col>
                </Row>
              </div>
            )
          })}
        </Card>
      ))}

      <Card size="small" title="素材命名与识别规则"
        extra={<Text type="secondary" style={{ fontSize: 12 }}>
          引擎读素材的真实逻辑（suite.py 的 scan / pair_*）
        </Text>}
        style={{ marginBottom: 12 }}>
        <Collapse ghost items={[{
          key: 'rules', label: '展开查看：图位怎么认 / 推荐命名 / 两个坑',
          children: <MaterialRules />,
        }]} />
      </Card>

      <Card size="small" title="检查过、但故意没抽离的硬编码"
        extra={<Text type="secondary" style={{ fontSize: 12 }}>抽出去风险大于收益，需先改设计</Text>}
        styles={{ body: { padding: 0 } }}>
        <Table size="small" rowKey="what" pagination={false}
          dataSource={data?.leftovers || []}
          columns={[
            { title: '硬编码内容', dataIndex: 'what' },
            { title: '位置', dataIndex: 'where', width: 240, render: (t: string) => <Text code>{t}</Text> },
            { title: '为什么不抽', dataIndex: 'why', width: 420 },
          ]} />
      </Card>
    </>
  )
}
