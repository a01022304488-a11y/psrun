import React, { useEffect, useMemo, useState } from 'react'
import {
  Card, Table, Tag, Button, Space, Input, Modal, Form, Typography, Empty,
  Tooltip, Popconfirm, App as AntApp, Alert
} from 'antd'
import { PlusOutlined, ReloadOutlined, SearchOutlined, EditOutlined, DeleteOutlined } from '@ant-design/icons'
import { api, StoreRow } from '../api'
import useAutoRefresh from '../hooks/useAutoRefresh'

const { Text } = Typography

/** 档口编码（数据来自《档口编码.xlsx》导入的 stores 表；新建需求时下拉选这里） */
export default function Stores() {
  const { message } = AntApp.useApp()
  const [rows, setRows] = useState<StoreRow[]>([])
  // 2026-11-27：pageSize 写死会被下次渲染重置 → 受控
  const [pageSize, setPageSize] = useState(30)
  const [loading, setLoading] = useState(true)
  const [kw, setKw] = useState('')
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<StoreRow | null>(null)
  const [saving, setSaving] = useState(false)
  const [form] = Form.useForm()

  const load = async (silent = false) => {
    if (!silent) setLoading(true)
    try { setRows(await api.stores()) }
    catch (e: any) { message.error('读取档口失败：' + (e.message || e)) }
    finally { if (!silent) setLoading(false) }
  }
  useEffect(() => { load() /* eslint-disable-next-line */ }, [])
  // 2026-12-02 厅长：每 5 秒自动刷新（静默）
  useAutoRefresh(() => load(true))

  const data = useMemo(() => {
    const k = kw.trim().toLowerCase()
    if (!k) return rows
    return rows.filter(r => r.name.toLowerCase().includes(k)
      || String(r.code || '').toLowerCase().includes(k))
  }, [rows, kw])

  const openEdit = (r?: StoreRow) => {
    setEditing(r || null)
    form.setFieldsValue(r ? { name: r.name, code: r.code } : { name: '', code: '' })
    setOpen(true)
  }

  const save = async () => {
    const v = await form.validateFields()
    setSaving(true)
    try {
      await api.saveStore({ name: v.name.trim(), code: (v.code || '').trim() })
      message.success(`已保存：${v.name}`)
      setOpen(false)
      await load()
    } catch (e: any) {
      message.error('保存失败：' + (e.message || e))
    } finally { setSaving(false) }
  }

  const cols: any[] = [
    { title: '档口名', dataIndex: 'name', width: 320 },
    { title: '编码', dataIndex: 'code', width: 200, align: 'center' as const,
      render: (t: string) => <Text code>{t || '—'}</Text> },
    {
      title: '操作', width: 110, align: 'center' as const,
      render: (_: any, r: StoreRow) => (
        <Space size={4}>
          <Tooltip title="编辑"><Button size="small" icon={<EditOutlined />} onClick={() => openEdit(r)} /></Tooltip>
          <Popconfirm title={`删除档口「${r.name}」？`} okText="删除" cancelText="取消"
            okButtonProps={{ danger: true }}
            onConfirm={async () => {
              await api.deleteStore(r.name)
              message.success(`已删除 ${r.name}`)
              load()
            }}>
            <Button size="small" danger icon={<DeleteOutlined />} />
          </Popconfirm>
        </Space>
      )
    }
  ]

  return (
    // 2026-11-22 用户：页面留白太大不好看 → 内容居中、限宽
    <div style={{ maxWidth: 900, margin: '0 auto' }}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }}
        message="档口编码用于「新建需求」下拉（可按名字或编码搜）；成品目录按档口名命名，不用编码。"
        description="初始数据来自《档口编码.xlsx》（714 条），2026-12-03 已按《上架任务表-档口编码》同步（806 家，其中 20 家标「档口不做」，编码留空）；后续增删改都在这里做。" />

      <Card
        title={<Space size={10}><Text>档口编码</Text><Tag>{rows.length} 个</Tag></Space>}
        extra={
          <Space wrap>
            <Input size="small" allowClear prefix={<SearchOutlined />} placeholder="档口名 / 编码"
              value={kw} onChange={e => setKw(e.target.value)} style={{ width: 200 }} />
            <Button size="small" icon={<ReloadOutlined />} onClick={() => load()} loading={loading}>刷新</Button>
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => openEdit()}>新增档口</Button>
          </Space>
        }>
        <Table rowKey="name" size="small" dataSource={data} columns={cols} loading={loading}
          pagination={{
            pageSize, showSizeChanger: true, pageSizeOptions: [10, 20, 30, 50, 100],
            onShowSizeChange: (_p, size) => setPageSize(size),
            showTotal: t => `共 ${t} 个档口`,
          }}
          locale={{ emptyText: <Empty description="还没有档口，点右上角「新增档口」" /> }} />
      </Card>

      <Modal open={open} title={editing ? `编辑档口 ${editing.name}` : '新增档口'} width={480}
        onCancel={() => setOpen(false)} onOk={save} okText="保存" confirmLoading={saving}>
        <Form form={form} layout="vertical">
          <Form.Item label="档口名" name="name" rules={[{ required: true, message: '必填' }]}>
            <Input placeholder="例如：观朗" disabled={!!editing} />
          </Form.Item>
          <Form.Item label="编码" name="code" extra="英文缩写，如 GL / YD / QD">
            <Input placeholder="例如：GL" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}
