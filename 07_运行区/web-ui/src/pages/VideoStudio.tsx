import React, { useEffect, useRef, useState } from 'react'
import {
  Card, Button, Space, Upload, Typography, Alert, Empty, Tag, App as AntApp,
} from 'antd'
import {
  InboxOutlined, VideoCameraOutlined, DeleteOutlined, ArrowUpOutlined,
  ArrowDownOutlined, DownloadOutlined, ReloadOutlined,
} from '@ant-design/icons'
import { api, withTok } from '../api'

const { Text } = Typography

const MAX_FALLBACK = 10   // 后端 /api/video-studio 会返回真实上限（引擎 max_images）

type Item = { uid: string; file: File; url: string }

/**
 * 视频制作（2026-12-05 厅长）：左侧导航新增的独立页面。
 * 详情页原有的「生成视频」不动；这里是把**多张图直接上传**进来出片，
 * 制作方式与原来完全一样：按顺序命名 视频图1..N → 同一个引擎 make.py（原图尺寸 / 25fps / BGM）。
 */
export default function VideoStudio() {
  const { message } = AntApp.useApp()
  const [items, setItems] = useState<Item[]>([])
  const [task, setTask] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [MAX, setMax] = useState(MAX_FALLBACK)
  const [outDir, setOutDir] = useState('')
  const [dragging, setDragging] = useState<number | null>(null)
  const [overIdx, setOverIdx] = useState<number | null>(null)
  const dragIdx = useRef<number | null>(null)
  const timer = useRef<number | null>(null)

  useEffect(() => {
    api.videoStudioList()
      .then(r => { if (r?.max) setMax(r.max); if (r?.outDir) setOutDir(r.outDir) })
      .catch(() => undefined)
  }, [])

  useEffect(() => () => {
    if (timer.current) window.clearInterval(timer.current)
    items.forEach(i => URL.revokeObjectURL(i.url))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const add = (files: File[]) => {
    setItems(prev => {
      const room = MAX - prev.length
      if (room <= 0) {
        message.warning(`最多 ${MAX} 张（引擎上限）`)
        return prev
      }
      if (files.length > room) message.warning(`只收了前 ${room} 张，最多 ${MAX} 张`)
      const next = files.slice(0, room).map((file, k) => ({
        uid: `${Date.now()}-${k}-${Math.random().toString(36).slice(2, 7)}`,
        file,
        url: URL.createObjectURL(file),
      }))
      return [...prev, ...next]
    })
  }

  /** 拖动换位置：把 from 抽出来插到 to —— 中间的依次往后排（不是两两交换）。 */
  const reorder = (from: number, to: number) => setItems(prev => {
    if (from === to || from < 0 || to < 0 || from >= prev.length || to >= prev.length) return prev
    const next = [...prev]
    const [it] = next.splice(from, 1)
    next.splice(to, 0, it)
    return next
  })

  const removeAt = (k: number) => setItems(prev => {
    URL.revokeObjectURL(prev[k].url)
    return prev.filter((_, i) => i !== k)
  })

  const move = (k: number, d: number) => setItems(prev => {
    const j = k + d
    if (j < 0 || j >= prev.length) return prev
    const next = [...prev]
    const [it] = next.splice(k, 1)
    next.splice(j, 0, it)
    return next
  })

  const [refreshing, setRefreshing] = useState(false)
  const [startTs, setStartTs] = useState<number>(0)

  const stopPoll = () => {
    if (timer.current) { window.clearTimeout(timer.current); timer.current = null }
  }


  /** 手动刷新：有任务就重新拉状态（必要时恢复轮询），没任务就重拉配置。 */
  const refresh = async () => {
    setRefreshing(true)
    try {
      if (task?.id) {
        const st = await api.videoStudioState(task.id)
        setTask(st)
        if (st.state === 'running') {
          if (!timer.current) { setStartTs(Date.now()); poll(st.id) }
          message.info('出片中，已恢复状态轮询')
        } else if (st.state === 'done') {
          stopPoll(); message.success('已完成')
        } else if (st.state === 'failed') {
          stopPoll(); message.error(st.error || '出片失败')
        } else {
          message.success('已刷新')
        }
      } else {
        const r = await api.videoStudioList()
        if (r?.max) setMax(r.max)
        if (r?.outDir) setOutDir(r.outDir)
        message.success('已刷新')
      }
    } catch (e: any) {
      message.error(e?.message || '刷新失败')
    } finally {
      setRefreshing(false)
    }
  }

  const reset = () => {
    stopPoll()
    items.forEach(i => URL.revokeObjectURL(i.url))
    setItems([])
    setTask(null)
  }

  /** 2026-12-07 厅长：原来 setInterval 2.5s + 45s 超时 → 请求堆积，页面看起来「卡住」。
   *  改成 setTimeout 递归：上一次回来才排下一次；连续失败 3 次就停，交给「刷新」手动恢复。 */
  const poll = (id: string, fails = 0) => {
    stopPoll()
    timer.current = window.setTimeout(async () => {
      try {
        const st = await api.videoStudioState(id)
        setTask(st)
        if (st.state === 'done') { stopPoll(); message.success('视频已生成'); return }
        if (st.state === 'failed') { stopPoll(); message.error(st.error || '出片失败'); return }
        // 2026-12-07：服务重启会丢内存里的任务状态 → 后端返回 idle。
        // 原来只认 done/failed，idle 会一直轮询下去（页面永远「出片中」）。
        if (st.state !== 'running') {
          stopPoll()
          message.warning('任务状态已重置（服务可能重启过），点「重新出片」')
          return
        }
        poll(id, 0)
      } catch (e: any) {
        if (fails + 1 >= 3) {
          stopPoll()
          message.error('状态读取连续失败，点「刷新」重试')
          return
        }
        poll(id, fails + 1)
      }
    }, 2500)
  }

  const make = async () => {
    if (!items.length) { message.warning('先上传图片'); return }
    setBusy(true)
    try {
      const t = await api.videoStudioUpload(items.map(i => i.file))
      setTask(t)
      setStartTs(Date.now())
      await api.videoStudioMake(t.id)
      message.info('开始出片…')
      poll(t.id)
    } catch (e: any) {
      message.error(e?.message || '提交失败')
    } finally {
      setBusy(false)
    }
  }

  const running = task?.state === 'running'

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card
        title={<Space><VideoCameraOutlined />视频制作</Space>}
        extra={<Tag color="blue">最多 {MAX} 张 · 原图尺寸 / 25fps / BGM</Tag>}
      >
        <Alert
          type="info" showIcon style={{ marginBottom: 12 }}
          message="和详情页的「生成视频」是同一个引擎"
          description="这里直接上传多张图，按列表顺序当作 视频图1..N 出片（详情页那套走成品目录，两边互不影响）。支持 jpg / jpeg / png。"
        />
        {outDir && (
          <Alert
            type="success" showIcon style={{ marginBottom: 12 }}
            message={<span>输出目录：<Text code copyable={{ text: outDir }}>{outDir}</Text></span>}
            description="成品自动命名 视频1.mp4 / 视频2.mp4 … 往后排，不覆盖已有文件"
          />
        )}
        <Upload.Dragger
          accept=".jpg,.jpeg,.png" multiple showUploadList={false}
          beforeUpload={(file, fileList) => {
            // antd 逐个回调：只在最后一个文件时批量加入，保证顺序 = 选择顺序
            if (file.uid === fileList[fileList.length - 1]?.uid) add(fileList as any)
            return false
          }}
          style={{ padding: '8px 0' }}
        >
          <p className="ant-upload-drag-icon"><InboxOutlined /></p>
          <p className="ant-upload-text">把图片拖到这里，或点击选择（可多选）</p>
          <p className="ant-upload-hint">顺序就是视频里的出场顺序 —— 加进来后**按住卡片左右拖动**换位置，后面的自动往后排</p>
        </Upload.Dragger>

        {items.length === 0 ? (
          <Empty description="还没有图片" style={{ margin: '16px 0 0' }} />
        ) : (
          <div style={{ marginTop: 16, display: 'flex', flexWrap: 'wrap', gap: 12 }}>
            {items.map((it, k) => (
              <Card
                key={it.uid} size="small"
                style={{
                  width: 170, cursor: 'grab',
                  opacity: dragging === k ? 0.45 : 1,
                  outline: overIdx === k && dragging !== null && dragging !== k
                    ? '2px dashed #1677ff' : undefined,
                }}
                draggable
                onDragStart={e => {
                  dragIdx.current = k
                  setDragging(k)
                  const dt = e.dataTransfer
                  dt.effectAllowed = 'move'
                  // 清掉浏览器自带的 URL/文本数据，否则松手时会触发「下载」
                  try { dt.clearData() } catch { /* 老浏览器没有 clearData */ }
                  dt.setData('text/plain', it.uid)
                  try { dt.setDragImage(e.currentTarget as HTMLElement, 30, 30) } catch { /* ignore */ }
                }}
                onDragOver={e => {
                  e.preventDefault()
                  e.dataTransfer.dropEffect = 'move'
                  if (overIdx !== k) setOverIdx(k)
                }}
                onDrop={e => {
                  e.preventDefault()
                  if (dragIdx.current !== null) reorder(dragIdx.current, k)
                  dragIdx.current = null
                  setDragging(null)
                  setOverIdx(null)
                }}
                onDragEnd={() => {
                  dragIdx.current = null
                  setDragging(null)
                  setOverIdx(null)
                }}
                styles={{ body: { padding: 8 } }}
                title={<Tag color={k === 0 ? 'green' : 'default'}>视频图{k + 1}</Tag>}
                extra={
                  <Space size={2}>
                    <Button size="small" type="text" icon={<ArrowUpOutlined />}
                      disabled={k === 0} onClick={() => move(k, -1)} />
                    <Button size="small" type="text" icon={<ArrowDownOutlined />}
                      disabled={k === items.length - 1} onClick={() => move(k, 1)} />
                    <Button size="small" type="text" danger icon={<DeleteOutlined />}
                      onClick={() => removeAt(k)} />
                  </Space>
                }
              >
                {/* 必须是原生 <img draggable={false}>：antd Image 默认 draggable，
                    按住图片拖时浏览器会以 img 为拖动源并携带 URL → 显示「拖放到此处完成下载」。 */}
                <img src={it.url} alt={it.file.name} draggable={false}
                  style={{ height: 150, width: '100%', objectFit: 'contain', display: 'block',
                           userSelect: 'none', WebkitUserDrag: 'none' } as any} />
                <Text ellipsis style={{ display: 'block', fontSize: 12 }} title={it.file.name}>
                  {it.file.name}
                </Text>
              </Card>
            ))}
          </div>
        )}

        <Space style={{ marginTop: 16 }}>
          <Button type="primary" icon={<VideoCameraOutlined />}
            loading={busy || running} disabled={!items.length || running}
            onClick={make}>
            {running ? '出片中…' : task?.video?.exists ? '重新出片' : '生成视频'}
          </Button>
          <Button icon={<ReloadOutlined />} onClick={refresh} loading={refreshing}>
            刷新
          </Button>
          <Button icon={<ReloadOutlined />} onClick={reset} disabled={running}>
            清空重来
          </Button>
          {items.length > 0 && <Text type="secondary">{items.length} 张 → 约 {(items.length * 3.4 - (items.length - 1) * 1.0).toFixed(1)} 秒</Text>}
        </Space>
      </Card>

      {task && (
        <Card title={<Space>出片结果{task.video?.name ? <Tag color="blue">{task.video.name}</Tag> : null}</Space>} extra={<Tag color={
          task.state === 'done' ? 'green' : task.state === 'failed' ? 'red'
            : task.state === 'running' ? 'processing' : 'default'
        }>{{ idle: '待出片', running: '出片中', done: '已完成', failed: '失败' }[task.state as string] || task.state}</Tag>}>
          {task.error && <Alert type="error" showIcon message={task.error} style={{ marginBottom: 12 }} />}
          {running && startTs > 0 && Date.now() - startTs > 8 * 60 * 1000 && (
            <Alert type="warning" showIcon style={{ marginBottom: 12 }}
              message="出片已超过 8 分钟，可能卡住了"
              description="点上方「刷新」重新读状态；仍显示出片中就到服务器看「视频制作」的 python 进程是否还在。" />
          )}
          {task.video?.exists ? (
            <Space direction="vertical" size={8} style={{ width: '100%' }}>
              <video src={withTok(task.video.url)} controls
                style={{ maxWidth: '100%', maxHeight: 460, background: '#000' }} />
              <Space wrap>
                <Text strong style={{ fontSize: 16 }}>{task.video.name}</Text>
                <a href={withTok(task.video.url)} download={task.video.name || '视频.mp4'}>
                  <Button icon={<DownloadOutlined />}>下载</Button>
                </a>
                <Text type="secondary">
                  {(task.video.size / 1048576).toFixed(2)} MB · {task.video.mtime}
                </Text>
              </Space>
              <div>
                <Text type="secondary">保存位置：</Text>
                <Text code copyable={{ text: task.video.path }}>{task.video.path}</Text>
              </div>
            </Space>
          ) : (
            <Empty description={running ? '正在合成…' : '还没有成品'} />
          )}
          {task.log && (
            <pre style={{
              marginTop: 12, maxHeight: 220, overflow: 'auto', background: '#fafafa',
              padding: 8, fontSize: 12, whiteSpace: 'pre-wrap',
            }}>{task.log}</pre>
          )}
        </Card>
      )}
    </Space>
  )
}
