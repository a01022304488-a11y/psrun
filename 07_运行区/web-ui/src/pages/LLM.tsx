import React, { useEffect, useState } from 'react'
import {
  Card, Table, Tag, Button, Space, Input, InputNumber, Form, Typography,
  Row, Col, Statistic, Alert, App as AntApp, Switch
} from 'antd'
import { ApiOutlined, ReloadOutlined, SaveOutlined } from '@ant-design/icons'
import { api } from '../api'
import useAutoRefresh from '../hooks/useAutoRefresh'

const { Text } = Typography

/**
 * 2026-11-23：智能质检（影子判断/建议）已删除，本页只保留「大模型」本身：
 * 配置 + 调用记录 + 介入点。工单诊断靠这里配的 Key 出参数（ops）。
 */
export default function LLM() {
  const { message } = AntApp.useApp()
  const [st, setSt] = useState<any>(null)
  const [recent, setRecent] = useState<any[]>([])
  const [form] = Form.useForm()
  // 2026-12-12 厅长：测试连接（用输入框里还没保存的 Key 也能测）
  const [testing, setTesting] = useState(false)
  const [testRes, setTestRes] = useState<any>(null)

  const load = async (silent = false) => {
    try {
      const s = await api.llmStatus()
      setSt(s); setRecent(s.recent || [])
      // 自动刷新不覆盖正在填的表单
      if (!silent) form.setFieldsValue({ model: s.model, budget_cny: s.budget_cny, shadow: s.shadow })
    } catch (e: any) {
      message.error('读取失败：' + (e.message || e))
    }
  }
  useEffect(() => { load() /* eslint-disable-next-line */ }, [])
  // 2026-12-02 厅长：每 5 秒自动刷新（只刷「最近调用」，不动表单）
  useAutoRefresh(() => load(true))

  const testConn = async () => {
    const v = form.getFieldsValue()
    setTesting(true)
    setTestRes(null)
    try {
      const r = await api.llmTest({ api_key: v.api_key || '', model: v.model || '' })
      setTestRes(r)
      if (r.ok) message.success(`连接成功 · ${r.model} · ${r.ms}ms`)
      else message.error('连接失败：' + (r.error || '未知原因'))
    } catch (e: any) {
      const msg = String(e?.message || e)
      setTestRes({ ok: false, error: msg })
      message.error('测试失败：' + msg)
    } finally {
      setTesting(false)
    }
  }

  const save = async () => {
    const v = await form.validateFields()
    try {
      await api.llmConfig(v)
      message.success('已保存')
      form.setFieldValue('api_key', '')
      await load()
    } catch (e: any) {
      message.error('保存失败：' + (e.message || e))
    }
  }

  return (
    <>
      <Alert type="info" showIcon style={{ marginBottom: 16 }}
        message="大模型只出参数，不动像素"
        description="修复工单诊断时，模型读框选特写 + 你的描述 + 该图版式，输出移动/缩放参数（白名单 + 钳制），由确定性引擎执行并过验收。素材/模板/文案内容/颜色仍需人工。" />

      <Row gutter={16} style={{ marginBottom: 16 }}>
        <Col span={6}><Card><Statistic title="本月调用" value={st?.stats?.calls ?? 0} suffix="次" /></Card></Col>
        <Col span={6}><Card><Statistic title="本月花费" value={st?.stats?.cost_cny ?? 0} prefix="¥" precision={2} /></Card></Col>
        <Col span={6}><Card><Statistic title="预算" value={st?.budget_cny ?? 0} prefix="¥" /></Card></Col>
        <Col span={6}><Card>
          <Statistic title="状态" value={st?.configured ? '已接入' : '未配置'}
            valueStyle={{ color: st?.configured ? '#389e0d' : '#cf1322' }} />
          <Text type="secondary" style={{ fontSize: 12 }}>{st?.model || '—'}</Text>
        </Card></Col>
      </Row>

      <Row gutter={16}>
        <Col span={10}>
          <Card title="接入配置" style={{ marginBottom: 16 }}
            extra={<Space size={8}>
              <Button size="small" icon={<ApiOutlined />} loading={testing} onClick={testConn}>
                测试连接
              </Button>
              <Button size="small" type="primary" icon={<SaveOutlined />} onClick={save}>保存</Button>
            </Space>}>
            <Form form={form} layout="vertical">
              <Form.Item label="DeepSeek API Key" name="api_key"
                extra={st?.configured ? `当前：${st.key}（留空表示不修改）` : '还没有配置'}>
                <Input.Password placeholder="sk-..." autoComplete="off" />
              </Form.Item>
              <Form.Item label="模型" name="model"><Input /></Form.Item>
              <Space size={12} wrap>
                <Form.Item label="月预算（元）" name="budget_cny"><InputNumber min={0} style={{ width: 120 }} /></Form.Item>
                <Form.Item label="影子模式" name="shadow" valuePropName="checked">
                  <Switch />
                </Form.Item>
              </Space>
              <Text type="secondary" style={{ fontSize: 12 }}>
                影子模式只记录结果、不执行参数。工单「重出这张」用的是诊断时落库的参数，不受此开关影响。
              </Text>
            </Form>
            {testRes && (testRes.ok
              ? <Alert type="success" showIcon style={{ marginTop: 12 }}
                  message={`连接正常 · ${testRes.model} · ${testRes.ms}ms`}
                  description={<span style={{ fontSize: 12 }}>
                    用的是{testRes.key_source}；接口返回「{testRes.reply || '（空）'}」
                    {testRes.usage?.total_tokens ? `，tokens ${testRes.usage.total_tokens}` : ''}
                    {testRes.key_source?.includes('未保存') ? '　—— 记得点右上角「保存」才会生效' : ''}
                  </span>} />
              : <Alert type="error" showIcon style={{ marginTop: 12 }}
                  message="连接失败"
                  description={<span style={{ fontSize: 12 }}>
                    {testRes.error || '未知原因'}<br />
                    排查：Key 有没有多余空格 / 是不是完整 sk- 开头；模型名是否存在；
                    服务器能否访问 api.deepseek.com（内网需放行）。
                  </span>} />
            )}
          </Card>

          <Card title="介入点">
            {(st?.points || []).map((p: any) => (
              <div key={p.key} style={{ marginBottom: 10 }}>
                <Tag color="blue">{p.title}</Tag>
                <Text style={{ fontSize: 12 }}>{p.desc}</Text>
              </div>
            ))}
          </Card>
        </Col>

        <Col span={14}>
          <Card title="最近调用" extra={<Button size="small" icon={<ReloadOutlined />} onClick={() => load()}>刷新</Button>}>
            <Table size="small" rowKey="id" dataSource={recent} pagination={{ pageSize: 12 }}
              columns={[
                { title: '时间', dataIndex: 'ts', width: 150 },
                { title: '需求', dataIndex: 'need', width: 70 },
                { title: '用途', dataIndex: 'kind', width: 100 },
                { title: '模型', dataIndex: 'model', width: 130 },
                { title: 'Token', width: 100, render: (_: any, r: any) => `${r.prompt_tokens}+${r.completion_tokens}` },
                { title: '花费', width: 90, render: (_: any, r: any) => `¥${Number(r.cost_cny || 0).toFixed(4)}` },
                { title: '结果', width: 80, render: (_: any, r: any) =>
                  r.ok ? <Tag color="green">OK</Tag> : <Tag color="red">失败</Tag> },
              ]} />
          </Card>
        </Col>
      </Row>
    </>
  )
}
