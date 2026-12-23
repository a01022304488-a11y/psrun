import { useEffect, useState } from 'react'
import { Drawer, Space, Button, InputNumber, Radio, Segmented, Typography, App } from 'antd'
import { DragOutlined } from '@ant-design/icons'
import { api, type ShiftMode } from '../api'

export default function DxDrawer({ open, need, file, onClose, onChanged }: {
  open: boolean
  need: string
  file: string
  onClose: () => void
  onChanged?: () => void
}) {
  const { message } = App.useApp()
  const [mode, setMode] = useState<ShiftMode>('base')
  const [direction, setDirection] = useState<'left' | 'right'>('left')
  const [pixels, setPixels] = useState<number | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [runId, setRunId] = useState('')

  useEffect(() => {
    if (open) setMode('base')
  }, [open, file])

  useEffect(() => {
    if (!runId) return
    let closed = false
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      const run = await api.run(runId).catch(() => null)
      if (closed) return
      if (!run || run.status === 'queued' || run.status === 'running') {
        timer = setTimeout(poll, 2000)
        return
      }
      setRunId('')
      if (run.status === 'ok') {
        message.success(`已移动 ${file}`)
        setPixels(null)
        onChanged?.()
      } else {
        message.error(run.error || '位移未完成')
      }
    }
    timer = setTimeout(poll, 1500)
    return () => { closed = true; clearTimeout(timer) }
  }, [runId, file, message, onChanged])

  const submit = async () => {
    if (!file || !pixels || submitting || runId) return
    setSubmitting(true)
    try {
      const dx = direction === 'right' ? pixels : -pixels
      const run = await api.shiftBase(need, file, dx, mode)
      setRunId(run.runId)
      message.info(`已提交 ${file} 的位移`)
    } catch (error) {
      message.error(error instanceof Error ? error.message : '提交位移失败')
    } finally {
      setSubmitting(false)
    }
  }

  const busy = submitting || !!runId
  return (
    // 2026-12-23 厅长：位移抽屉不遮挡整页（非模态）—— 打开/提交后页面照常可滚动可操作，
    // 抽屉随时可关（关闭不取消后台任务，轮询仍在继续，跑完自动刷新）。
    <Drawer open={open} onClose={onClose} closable width={380}
      mask={false} maskClosable={false}
      rootStyle={{ pointerEvents: 'none' }}
      styles={{
        content: { pointerEvents: 'auto', boxShadow: '-6px 0 16px rgba(0,0,0,.12)' },
      }}
      title={<Space size={6}><DragOutlined /><span>位移 · {file}</span></Space>}
      footer={<Space style={{ display: 'flex', justifyContent: 'flex-end' }}>
        <Button onClick={onClose}>关闭</Button>
        <Button type="primary" loading={busy} disabled={!pixels} onClick={submit}>
          {mode === 'base' ? '移动底图' : '移动整体组件'}
        </Button>
      </Space>}>
      <Space direction="vertical" size={12}>
        <Radio.Group aria-label="位移对象" value={mode} disabled={busy} onChange={e => setMode(e.target.value)}>
          <Radio.Button value="base">底图大图</Radio.Button>
          <Radio.Button value="components">整体组件</Radio.Button>
        </Radio.Group>
        <Space size={8} wrap>
          <Segmented value={direction} disabled={busy} onChange={value => setDirection(value === 'right' ? 'right' : 'left')}
            options={[{ label: '向左', value: 'left' }, { label: '向右', value: 'right' }]} />
          <InputNumber min={1} max={600} precision={0} value={pixels} disabled={busy}
            onChange={value => setPixels(value === null ? null : Number(value))}
            placeholder="像素" style={{ width: 106 }} addonAfter="px" />
        </Space>
        <Typography.Text type="secondary">
          {mode === 'base'
            ? '移动背景大图，露空处从背景边缘补齐。提交后在后台跑，可关掉抽屉继续操作页面，跑完自动刷新。'
            : '一起移动「整体组件」组里的文字、小图和装饰。提交后在后台跑，可关掉抽屉继续操作，跑完自动刷新。'}
        </Typography.Text>
      </Space>
    </Drawer>
  )
}
