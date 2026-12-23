import React, { useState } from 'react'
import {
  Card, Row, Col, Statistic, Timeline, Button, Space, Tag, Descriptions, Progress, Typography,
  Alert, App as AntApp, Tooltip, Spin
} from 'antd'
import { ReloadOutlined, PoweroffOutlined, SafetyOutlined, ClearOutlined } from '@ant-design/icons'
import { Health, api } from '../api'
import useAutoRefresh from '../hooks/useAutoRefresh'

const { Text } = Typography

/** 把后端的 {"detail": "..."} 拆成一句人话 */
function errText(e: any): string {
  const raw = String(e?.message || e)
  const m = raw.match(/\{"detail":"([^"]*)"/)
  return m ? m[1] : raw.slice(0, 180)
}

export default function System({ health, onRefresh }: { health: Health | null; onRefresh: () => void }) {
  const { message, modal } = AntApp.useApp()
  const free = health?.disk.free ?? 0
  const total = health?.disk.total ?? 1
  const freePct = Math.round((free / total) * 100)

  const [verifying, setVerifying] = useState(false)
  // 2026-12-02 厅长：健康状态每 5 秒自动刷新
  useAutoRefresh(onRefresh)
  const [restarting, setRestarting] = useState(false)
  const psRestart = health?.psRestart

  const doVerify = async () => {
    setVerifying(true)
    try {
      const r = await api.mastersVerify()
      modal[r.ok ? 'success' : 'warning']({
        title: r.ok ? '母版完整性：一致' : '母版完整性：有差异',
        width: 620,
        content: <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap', maxHeight: 360, overflow: 'auto' }}>{r.text || '（无输出）'}</pre>
      })
    } catch (e: any) {
      message.error('校验失败：' + errText(e))
    } finally {
      setVerifying(false)
    }
  }

  const doRestart = async () => {
    setRestarting(true)
    try {
      await api.psRestart()
      message.loading({ content: '正在重启 Photoshop（约 15 秒）…', key: 'ps', duration: 20 })
      // 轮询状态，直到 ok / failed
      let n = 0
      const timer = setInterval(async () => {
        n += 1
        onRefresh()
        if (n >= 25) { clearInterval(timer); setRestarting(false); message.destroy('ps') }
      }, 2000)
      setTimeout(() => { clearInterval(timer); setRestarting(false) }, 50000)
    } catch (e: any) {
      setRestarting(false)
      message.error(errText(e))
    }
  }

  return (
    <>
      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        <Col span={6}>
          <Card>
            <Statistic title="Photoshop"
              value={health?.ps.running ? (health.ps.version || '已连接') : '未运行'}
              valueStyle={{ color: health?.ps.running ? '#3f8600' : '#cf1322' }} />
            <Text type="secondary" style={{ fontSize: 12 }}>COM /Automation 通道</Text>
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="母版库" value={health?.masters.count ?? 0} suffix="PSD" />
            <Text type="secondary" style={{ fontSize: 12 }}>
              {Object.entries(health?.masters.classes || {}).map(([k, v]) => `${k} ${v}`).join(' · ')}
            </Text>
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="磁盘可用" value={free} suffix="GB"
              valueStyle={{ color: free < 50 ? '#cf1322' : undefined }} />
            <Progress percent={freePct} size="small" showInfo={false}
              status={free < 50 ? 'exception' : 'normal'} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="队列 / 今日" value={health?.queue ?? 0}
              suffix={<Text type="secondary" style={{ fontSize: 13 }}>/{health?.today.done ?? 0} 套完成</Text>} />
            <Text type="secondary" style={{ fontSize: 12 }}>Python {health?.python}</Text>
          </Card>
        </Col>
      </Row>

      <Row gutter={16}>
        <Col span={15}>
          <Card title="今日事件" extra={<Button size="small" icon={<ReloadOutlined />} onClick={onRefresh}>刷新</Button>}>
            {(health?.events || []).length ? (
              <Timeline items={(health!.events).map(e => ({
                color: e.level === 'error' ? 'red' : e.level === 'warn' ? 'orange' : 'green',
                children: <Space><Text type="secondary">{e.t}</Text><span>{e.msg}</span></Space>
              }))} />
            ) : <Text type="secondary">暂无事件</Text>}
          </Card>
        </Col>
        <Col span={9}>
          <Card title="运维操作">
            <Space direction="vertical" style={{ width: '100%' }} size={10}>
              <Button block icon={<ReloadOutlined />}
                onClick={async () => { onRefresh(); message.success('已刷新状态') }}>重跑环境自检</Button>

              <Button block icon={verifying ? <Spin size="small" /> : <SafetyOutlined />}
                loading={verifying} onClick={doVerify}>
                校验母版完整性
              </Button>

              <Button block icon={<PoweroffOutlined />} danger
                loading={restarting || psRestart?.state === 'starting'}
                onClick={() => modal.confirm({
                  title: '重启 Photoshop？',
                  content: '会结束当前 PS 进程，再由 COM 以 /Automation 方式重新拉起（约 15 秒）。有任务正在出图时会被拒绝。',
                  okText: '确认重启', okButtonProps: { danger: true },
                  onOk: doRestart
                })}>重启 Photoshop</Button>

              {psRestart && psRestart.state !== 'idle' && (
                <Text type={psRestart.state === 'failed' ? 'danger' : psRestart.state === 'ok' ? 'success' : 'secondary'}
                  style={{ fontSize: 12 }}>
                  {psRestart.state === 'starting' ? '⏳' : psRestart.state === 'ok' ? '✅' : '❌'} {psRestart.msg}
                </Text>
              )}

              <Tooltip title="队列功能尚未启用：当前是「点即执行」直跑模式，没有排队任务可清">
                <Button block icon={<ClearOutlined />} disabled>清空队列</Button>
              </Tooltip>
            </Space>
          </Card>
          <Card title="运行环境" style={{ marginTop: 16 }} size="small">
            <Descriptions column={1} size="small">
              <Descriptions.Item label="运行目录"><Text code copyable>{health?.runDir || '—'}</Text></Descriptions.Item>
              <Descriptions.Item label="队列模式">
                {health?.worker?.enabled
                  ? <Tag color="success">{health.worker.mode}</Tag>
                  : <><Tag>未启用</Tag><Text type="secondary" style={{ fontSize: 12 }}>直跑：点即执行</Text></>}
              </Descriptions.Item>
              <Descriptions.Item label="看门狗">
                {health?.watchdog?.enabled
                  ? <Tag color="success">运行中</Tag>
                  : <><Tag>未启用</Tag><Text type="secondary" style={{ fontSize: 12 }}>异常需人工介入</Text></>}
              </Descriptions.Item>
            </Descriptions>
          </Card>

          <Card title="输入字段说明（飞书填报）" style={{ marginTop: 16 }} size="small">
            <Alert type="info" showIcon style={{ marginBottom: 12 }}
              message="读取飞书行时自动校验；不合规直接停止出图并打印问题单，不会静默猜测或兜底。" />
            <Space direction="vertical" size={6} style={{ width: '100%' }}>
              <div><Text code>主图文案</Text><Text type="secondary" style={{ fontSize: 12 }}> 只填要印上图的标题，如「三色可选」；留空＝保持母版原文。不要写「文案跟模板一样，都是：…」这类说明句，会被按槽位截成错乱标题。</Text></div>
              <div><Text code>颜色</Text><Text type="secondary" style={{ fontSize: 12 }}> 空格/换行分隔；「X加绒」表示出加绒 SKU，不是第 4 个颜色。色名不要带 (3) 之类的序号。</Text></div>
              <div><Text code>素材路径</Text><Text type="secondary" style={{ fontSize: 12 }}> 纯目录路径，不要 Markdown 链接、不要引号、不要换行。</Text></div>
              <div><Text code>成品位置</Text><Text type="secondary" style={{ fontSize: 12 }}> 留空。这是回写结果字段，程序按「档口名/款号」自动算。</Text></div>
              <div><Text code>视频图3模板</Text><Text type="secondary" style={{ fontSize: 12 }}> M01 / M02 / M03 三选一；留空按 M03。</Text></div>
              <div><Text type="secondary" style={{ fontSize: 12 }}>完整字段表与合法值：<Text code copyable>00_文档/rules/上架图-输入契约与校验说明.md</Text></Text></div>
              <div><Text type="secondary" style={{ fontSize: 12 }}>字段规范只有一份数据（input_contract.CONTRACT），页面、API、校验器共用；改口径只改数据，不加 if 分支。</Text></div>
            </Space>
          </Card>
        </Col>
      </Row>
    </>
  )
}
