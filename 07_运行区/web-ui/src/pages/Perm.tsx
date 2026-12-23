import React, { useEffect, useMemo, useState } from 'react'
import {
  Card, Table, Button, Space, Tag, Modal, Form, Input, Select, Checkbox, Switch,
  Typography, Alert, Popconfirm, Tabs, App as AntApp, Tooltip,
} from 'antd'
import { PlusOutlined, ReloadOutlined, KeyOutlined, UserOutlined, SafetyOutlined } from '@ant-design/icons'
import { api, PermItem, RoleRow, UserRow } from '../api'

const { Text } = Typography

/** 权限管理（2026-12-10 厅长）：角色挂权限点，用户挂角色。 */
export default function Perm() {
  const { message } = AntApp.useApp()
  const [tab, setTab] = useState('users')
  const [roles, setRoles] = useState<RoleRow[]>([])
  const [users, setUsers] = useState<UserRow[]>([])
  const [catalog, setCatalog] = useState<PermItem[]>([])
  const [busy, setBusy] = useState(false)

  // 用户弹窗
  const [uOpen, setUOpen] = useState(false)
  const [uEdit, setUEdit] = useState<UserRow | null>(null)
  const [uForm] = Form.useForm()
  // 密码弹窗
  const [pOpen, setPOpen] = useState(false)
  const [pUser, setPUser] = useState<UserRow | null>(null)
  const [pForm] = Form.useForm()
  // 角色弹窗
  const [rOpen, setROpen] = useState(false)
  const [rEdit, setREdit] = useState<RoleRow | null>(null)
  const [rForm] = Form.useForm()
  const [rPerms, setRPerms] = useState<string[]>([])

  const load = async () => {
    setBusy(true)
    try {
      const [u, pc] = await Promise.all([api.users(), api.permCatalog()])
      setUsers(u.items || [])
      setRoles(u.roles || [])
      setCatalog(pc.items || [])
    } catch (e: any) {
      message.error('读取失败：' + (e.message || e))
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => { void load() }, [])

  const groups = useMemo(() => {
    const g: Record<string, PermItem[]> = {}
    catalog.forEach(p => { (g[p.group] = g[p.group] || []).push(p) })
    return g
  }, [catalog])

  // ── 用户 ──
  const openUser = (row?: UserRow) => {
    setUEdit(row || null)
    uForm.resetFields()
    if (row) {
      uForm.setFieldsValue({
        username: row.username, display_name: row.display_name,
        role_id: (row as any).role_id, password: '',
      })
    }
    setUOpen(true)
  }

  const saveUser = async () => {
    const v = await uForm.validateFields()
    try {
      if (uEdit) {
        await api.userUpdate(uEdit.id, {
          display_name: v.display_name, role_id: v.role_id,
        })
        message.success('已保存')
      } else {
        await api.userCreate({
          username: v.username, password: v.password,
          display_name: v.display_name, role_id: v.role_id,
        })
        message.success('已创建')
      }
      setUOpen(false)
      await load()
    } catch (e: any) {
      message.error(e.message || String(e))
    }
  }

  const savePwd = async () => {
    const v = await pForm.validateFields()
    try {
      await api.userPassword(pUser!.id, v.password)
      message.success('密码已重置（该用户需重新登录）')
      setPOpen(false)
    } catch (e: any) {
      message.error(e.message || String(e))
    }
  }

  const toggleActive = async (row: UserRow, on: boolean) => {
    try {
      await api.userUpdate(row.id, { active: on })
      await load()
    } catch (e: any) {
      message.error(e.message || String(e))
    }
  }

  const delUser = async (row: UserRow) => {
    try {
      await api.userDelete(row.id)
      message.success('已删除')
      await load()
    } catch (e: any) {
      message.error(e.message || String(e))
    }
  }

  // ── 角色 ──
  const openRole = (row?: RoleRow) => {
    setREdit(row || null)
    rForm.resetFields()
    setRPerms(row ? [...row.perms] : ['page:requirements'])
    if (row) rForm.setFieldsValue({ name: row.name, label: row.label })
    setROpen(true)
  }

  const saveRole = async () => {
    const v = await rForm.validateFields()
    try {
      if (rEdit) {
        await api.roleUpdate(rEdit.id, { label: v.label, perms: rPerms })
      } else {
        await api.roleCreate({ name: v.name, label: v.label, perms: rPerms })
      }
      message.success('已保存')
      setROpen(false)
      await load()
    } catch (e: any) {
      message.error(e.message || String(e))
    }
  }

  const delRole = async (row: RoleRow) => {
    try {
      await api.roleDelete(row.id)
      message.success('已删除')
      await load()
    } catch (e: any) {
      message.error(e.message || String(e))
    }
  }

  const permTag = (k: string) => {
    const it = catalog.find(c => c.key === k)
    return <Tag key={k} color={k.startsWith('op:') ? 'orange' : 'blue'}
      style={{ marginBottom: 4 }}>{it?.label || k}</Tag>
  }

  return (
    <Card
      size="small"
      title={<Space><SafetyOutlined /><Text>权限管理</Text>
        <Text type="secondary" style={{ fontSize: 12 }}>
          权限分配在角色上，用户挂角色；改完立即生效（不需要重启）
        </Text>
      </Space>}
      extra={<Button icon={<ReloadOutlined />} loading={busy} onClick={load}>刷新</Button>}
    >
      <Tabs
        activeKey={tab} onChange={setTab}
        items={[
          {
            key: 'users', label: <span><UserOutlined /> 用户（{users.length}）</span>,
            children: (
              <>
                <Space style={{ marginBottom: 12 }}>
                  <Button type="primary" icon={<PlusOutlined />} onClick={() => openUser()}>
                    新建用户
                  </Button>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    账号密码由管理员设定；停用后立即无法登录
                  </Text>
                </Space>
                <Table size="small" rowKey="id" dataSource={users} pagination={false}
                  columns={[
                    { title: '账号', dataIndex: 'username', width: 140 },
                    { title: '姓名', dataIndex: 'display_name', width: 140 },
                    {
                      title: '角色', dataIndex: 'roleLabel', width: 160,
                      render: (v: string, r: UserRow) => (
                        <Tag color={r.role === 'admin' ? 'red' : r.role === 'designer' ? 'blue' : 'default'}>
                          {v || '（未分配）'}
                        </Tag>
                      ),
                    },
                    {
                      title: '状态', dataIndex: 'active', width: 110,
                      render: (v: boolean, r: UserRow) => (
                        <Switch size="small" checked={v}
                          disabled={r.username === 'admin'}
                          onChange={c => toggleActive(r, c)}
                          checkedChildren="启用" unCheckedChildren="停用" />
                      ),
                    },
                    { title: '最后登录', dataIndex: 'last_login', width: 170,
                      render: (v: string) => <Text type="secondary" style={{ fontSize: 12 }}>{v || '—'}</Text> },
                    {
                      title: '操作', render: (_: any, r: UserRow) => (
                        <Space size={4}>
                          <Button size="small" onClick={() => openUser(r)}>编辑</Button>
                          <Button size="small" icon={<KeyOutlined />}
                            onClick={() => {
                              setPUser(r); pForm.resetFields(); setPOpen(true)
                            }}>重置密码</Button>
                          {r.username !== 'admin' && (
                            <Popconfirm title={`删除用户 ${r.username}？`}
                              description="删除后该账号立即失效，历史审计记录保留。"
                              okText="删除" cancelText="取消" okButtonProps={{ danger: true }}
                              onConfirm={() => delUser(r)}>
                              <Button size="small" danger>删除</Button>
                            </Popconfirm>
                          )}
                        </Space>
                      ),
                    },
                  ]} />
              </>
            ),
          },
          {
            key: 'roles', label: <span><SafetyOutlined /> 角色（{roles.length}）</span>,
            children: (
              <>
                <Alert type="info" showIcon style={{ marginBottom: 12 }}
                  message="内置三个角色：超级管理员（全部）/ 管理员（能出图，看不到配置审计、不能删除）/ 只读（不能出图）"
                  description="可以新建自己的角色，勾选任意权限点；用户在手第一个页签里分配角色。" />
                <Button type="primary" icon={<PlusOutlined />}
                  onClick={() => openRole()} style={{ marginBottom: 12 }}>新建角色</Button>
                <Table size="small" rowKey="id" dataSource={roles} pagination={false}
                  columns={[
                    { title: '角色名', dataIndex: 'label', width: 200,
                      render: (v: string, r: RoleRow) => (
                        <Space size={6}>
                          <Text strong>{v}</Text>
                          {r.builtin && <Tag color="gold">内置</Tag>}
                        </Space>
                      ) },
                    { title: '标识', dataIndex: 'name', width: 140,
                      render: (v: string) => <Text code>{v}</Text> },
                    { title: '权限', dataIndex: 'perms',
                      render: (ps: string[]) => (
                        <div style={{ maxWidth: 760 }}>
                          {ps.length ? ps.map(permTag) : <Text type="secondary">无</Text>}
                        </div>
                      ) },
                    {
                      title: '操作', width: 150, render: (_: any, r: RoleRow) => (
                        <Space size={4}>
                          <Button size="small" onClick={() => openRole(r)}>改权限</Button>
                          {!r.builtin && (
                            <Popconfirm title={`删除角色 ${r.label}？`} okText="删除" cancelText="取消"
                              okButtonProps={{ danger: true }} onConfirm={() => delRole(r)}>
                              <Button size="small" danger>删除</Button>
                            </Popconfirm>
                          )}
                        </Space>
                      ),
                    },
                  ]} />
              </>
            ),
          },
        ]}
      />

      {/* 新建 / 编辑用户 */}
      <Modal open={uOpen} title={uEdit ? `编辑用户：${uEdit.username}` : '新建用户'}
        okText="保存" cancelText="取消" onCancel={() => setUOpen(false)} onOk={saveUser}
        destroyOnClose>
        <Form form={uForm} layout="vertical" requiredMark={false}>
          <Form.Item name="username" label="账号（英文/数字，登录用）"
            rules={[{ required: true, message: '请输入账号' }]}>
            <Input disabled={!!uEdit} placeholder="如 wangwu" />
          </Form.Item>
          {!uEdit && (
            <Form.Item name="password" label="初始密码（至少 6 位）"
              rules={[{ required: true, min: 6, message: '至少 6 位' }]}>
              <Input.Password placeholder="给同事一个临时密码，让他自己改" />
            </Form.Item>
          )}
          <Form.Item name="display_name" label="姓名（页面右上角显示）">
            <Input placeholder="如 王五" />
          </Form.Item>
          <Form.Item name="role_id" label="角色" rules={[{ required: true, message: '请选择角色' }]}>
            <Select options={roles.map(r => ({
              value: r.id, label: `${r.label}（${r.perms.length} 个权限）`,
            }))} placeholder="选角色" />
          </Form.Item>
        </Form>
      </Modal>

      {/* 重置密码 */}
      <Modal open={pOpen} title={`重置密码：${pUser?.username || ''}`}
        okText="重置" cancelText="取消" onCancel={() => setPOpen(false)} onOk={savePwd}
        destroyOnClose>
        <Form form={pForm} layout="vertical" requiredMark={false}>
          <Form.Item name="password" label="新密码（至少 6 位）"
            rules={[{ required: true, min: 6, message: '至少 6 位' }]}>
            <Input.Password placeholder="新密码" />
          </Form.Item>
          <Text type="secondary" style={{ fontSize: 12 }}>
            重置后该用户所有会话立即失效，需要用新密码重新登录。
          </Text>
        </Form>
      </Modal>

      {/* 新建 / 编辑角色 */}
      <Modal open={rOpen} width={760}
        title={rEdit ? `改权限：${rEdit.label}` : '新建角色'}
        okText="保存" cancelText="取消" onCancel={() => setROpen(false)} onOk={saveRole}
        destroyOnClose>
        <Form form={rForm} layout="vertical" requiredMark={false}>
          <Space size={12} style={{ display: 'flex' }}>
            <Form.Item name="name" label="标识（英文，保存后不改）"
              rules={[{ required: true, message: '请输入标识' }]} style={{ flex: 1 }}>
              <Input disabled={!!rEdit} placeholder="如 artist" />
            </Form.Item>
            <Form.Item name="label" label="显示名"
              rules={[{ required: true, message: '请输入显示名' }]} style={{ flex: 1 }}>
              <Input placeholder="如 美工" />
            </Form.Item>
          </Space>
        </Form>
        {Object.entries(groups).map(([g, items]) => (
          <div key={g} style={{ marginBottom: 12 }}>
            <Text strong>{g}</Text>
            <div style={{ marginTop: 6 }}>
              <Checkbox.Group
                value={rPerms}
                onChange={v => setRPerms(v as string[])}
                options={items.map(i => ({ value: i.key, label: i.label }))}
              />
            </div>
          </div>
        ))}
        <Space size={8}>
          <Button size="small" onClick={() => setRPerms(catalog.map(c => c.key))}>全选</Button>
          <Button size="small" onClick={() => setRPerms([])}>清空</Button>
          <Tooltip title="管理员：能出图、不能删除/改配置/管用户">
            <Button size="small" onClick={() => setRPerms([
              'page:requirements', 'page:single', 'page:video',
              'page:stores', 'page:templates', 'page:handbook', 'page:rules', 'op:run',
            ])}>套用「管理员」</Button>
          </Tooltip>
          <Tooltip title="只读：能看，不能出图/删除">
            <Button size="small" onClick={() => setRPerms([
              'page:requirements', 'page:single', 'page:video',
              'page:stores', 'page:templates', 'page:handbook', 'page:rules',
            ])}>套用「只读」</Button>
          </Tooltip>
        </Space>
      </Modal>
    </Card>
  )
}
