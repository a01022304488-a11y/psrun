import React, { useEffect, useState } from 'react'
import { Card, Form, Input, Button, Typography, Alert, Checkbox, Space, App as AntApp } from 'antd'
import { UserOutlined, LockOutlined } from '@ant-design/icons'
import { api, setToken, AuthUser } from '../api'

const { Text } = Typography

/** 登录页（2026-12-10 厅长）：账号 + 密码；成功后把 token 交给 App。 */
export default function Login({ onLogin }: { onLogin: (u: AuthUser) => void }) {
  const { message } = AntApp.useApp()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [remember, setRemember] = useState(true)

  const submit = async (v: { username: string; password: string }) => {
    setBusy(true)
    setErr('')
    try {
      const r = await api.login(v.username.trim(), v.password, remember)
      setToken(r.token)
      localStorage.setItem('who', r.user?.display_name || v.username)
      message.success(`欢迎，${r.user?.display_name || v.username}`)
      onLogin(r.user)
    } catch (e: any) {
      setErr(String(e?.message || e || '登录失败'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={{
      height: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center',
      background: 'linear-gradient(135deg, #eef3ff 0%, #f7f9fc 55%, #eaf4ff 100%)',
    }}>
      <Card style={{ width: 400, boxShadow: '0 12px 40px rgba(0,0,0,.08)' }}>
        <div style={{ textAlign: 'center', marginBottom: 20 }}>
          <div style={{ fontSize: 20, fontWeight: 600 }}>主图工坊</div>
          <Text type="secondary" style={{ fontSize: 12 }}>psrun 上架图工作台 · 内网单机版</Text>
        </div>
        {err && (
          <Alert type="error" showIcon message={err} style={{ marginBottom: 12 }} />
        )}
        <Form layout="vertical" onFinish={submit} requiredMark={false}>
          <Form.Item name="username" label="账号" rules={[{ required: true, message: '请输入账号' }]}>
            <Input prefix={<UserOutlined />} placeholder="账号" autoComplete="username"
              autoFocus size="large" />
          </Form.Item>
          <Form.Item name="password" label="密码" rules={[{ required: true, message: '请输入密码' }]}>
            <Input.Password prefix={<LockOutlined />} placeholder="密码"
              autoComplete="current-password" size="large" />
          </Form.Item>
          <Form.Item style={{ marginBottom: 12 }}>
            <Space style={{ width: '100%', justifyContent: 'space-between' }}>
              <Checkbox checked={remember} onChange={e => setRemember(e.target.checked)}>
                记住我（7 天）
              </Checkbox>
              <Text type="secondary" style={{ fontSize: 12 }}>忘记密码找管理员重置</Text>
            </Space>
          </Form.Item>
          <Button type="primary" htmlType="submit" block size="large" loading={busy}>
            登录
          </Button>
        </Form>
      </Card>
    </div>
  )
}
