import ListingAutomationDetail from './ListingAutomationDetail'
import React, { useEffect, useMemo, useState } from 'react'
import {
  Card, Table, Tag, Button, Space, Descriptions, Steps, Alert, Typography,
  Row, Col, Spin, App as AntApp, Tooltip, Segmented, Image, Empty, Checkbox, Drawer, Modal, Popconfirm,
  Select
} from 'antd'
import {
  ReloadOutlined, ArrowLeftOutlined, RedoOutlined, FolderOpenOutlined, FileZipOutlined,
  PlayCircleOutlined, EditOutlined, TagOutlined, CopyOutlined,
  VideoCameraOutlined, DragOutlined
} from '@ant-design/icons'
import PathCopy, { copyText } from '../components/PathCopy'
import SmallTextDrawer from '../components/SmallTextDrawer'
import DxDrawer from '../components/DxDrawer'
import TagTextDrawer from '../components/TagTextDrawer'
import { useNavigate, useParams } from 'react-router-dom'
import { api, JobDetail as JobDetailT, OutFile, fmtSec, fmtSize, STATUS_META, withTok } from '../api'
import { FlameSelect, SkuFlameSelect } from './Requirements'
import useAutoRefresh from '../hooks/useAutoRefresh'
import { AuditDiff, actorCN, humanSummary } from '../auditText'

const { Text } = Typography

const IMG_RE = /\.(jpg|jpeg|png|webp)$/i
const PSD_RE = /\.psd$/i

/** 成品排序：吊牌 → 白底 → 透明 → SKU → 主图N → 视频图N → 单色图 → 长图 → 其它 */
function fileRank(name: string, colors: Set<string>): [number, number, string] {
  const base = name.replace(/\.[^.]+$/, '')
  if (colors.has(base.replace(/加绒$/, ''))) return [5.5, 0, name] as [number, number, string]
  const order: [RegExp, number][] = [
    [/^0?吊牌/, 0], [/^800\s*白底/, 1], [/^800\s*透明/, 2], [/^SKU/, 3],
    [/^主图/, 4], [/^视频图/, 5], [/^长图/, 6],
  ]
  const hit = order.find(([re]) => re.test(name))
  const num = (name.match(/(\d+)/) || [0, 0])[1]
  return [hit ? hit[1] : 9, parseInt(String(num), 10) || 0, name] as [number, number, string]
}

export default function JobDetail() {
  const { need = '' } = useParams()
  const nav = useNavigate()
  const { message, modal } = AntApp.useApp()
  const [job, setJob] = useState<JobDetailT | null>(null)
  const [files, setFiles] = useState<OutFile[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [rerunBusy, setRerunBusy] = useState(false)
  // 2026-12-10 厅长：单张重出可选火焰组件（只对本次生效，不改需求）
  const [rerunTarget, setRerunTarget] = useState('')
  const [rfFlame, setRfFlame] = useState('默认')
  const [rfSkuFlame, setRfSkuFlame] = useState('默认')
  const [videoOpen, setVideoOpen] = useState('')
  const [busySince, setBusySince] = useState(0)
  const [nowTick, setNowTick] = useState(0)
  // 整套出图：{taskId, 起始时间, 日志尾}；非空 = 正在跑
  const [running, setRunning] = useState<{ tid: string; t0: number; log: string; status?: string; position?: number } | null>(null)
  const [keepPsd, setKeepPsd] = useState(true)
  // 2026-11-24：质检明细「跳过项」折叠开关。必须放在所有 early return 之前，
  // 否则加载完成后 hook 数量变化 → React 报错白屏。
  const [showSkipped, setShowSkipped] = useState(false)
  const [auditOpen, setAuditOpen] = useState(false)
  // 2026-11-24：模板小字（出图时覆盖）抽屉
  const [smallOpen, setSmallOpen] = useState(false)
  // 2026-11-25 厅长：吊牌里的信息也要能改
  const [tagOpen, setTagOpen] = useState(false)
  const [smallTarget, setSmallTarget] = useState<{ file: string; master: string }>({ file: '', master: '' })
  // 2026-12-15 厅长：位移从「小字」抽屉拆出，独立按钮固定在每张图下（标记 前）
  const [dxOpen, setDxOpen] = useState(false)
  const [dxTarget, setDxTarget] = useState('')
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [cleanOnConfirm, setCleanOnConfirm] = useState(true)
  // P0-2（2026-11-27 厅长拍板）：有「跳过项」= 黄灯，必须勾选「我已逐条核对」才能交付
  const [manualOk, setManualOk] = useState(false)
  const [audits, setAudits] = useState<any[]>([])
  // 2026-11-25：接口超时/报错时不能显示「没有计划文件」——那会让人以为计划丢了
  const [loadErr, setLoadErr] = useState('')

  const load = async () => {
    setLoading(true)
    try {
      const [j, fs] = await Promise.all([
        api.job(need),
        api.outputs(need).catch(() => [] as OutFile[]),
      ])
      setJob(j); setFiles(fs); setLoadErr('')
    } catch (e: any) {
      setLoadErr(String(e.message || e))
      message.error('读取失败：' + (e.message || e))
    } finally { setLoading(false) }
  }
  useEffect(() => { if (need) { load(); loadRun() } /* eslint-disable-next-line */ }, [need])

  // 只刷新数据、不显示 loading（计划文件生成后自动接上，不闪屏）
  const refresh = async () => {
    const j = await api.job(need).catch(() => null)
    if (j) setJob(j)
    const fs = await api.outputs(need).catch(() => null)
    if (fs) setFiles(fs)
  }

  // 2026-12-02 厅长：页面数据每 5 秒自动刷新（静默，不闪 loading）；有任务在跑时交给下面的轮询
  useAutoRefresh(refresh, 5000, !running)

  // 有整套任务在跑时，每 5 秒同步一次（离开页面就停，后台照跑）
  useEffect(() => {
    if (!running) return
    const t = setInterval(async () => {
      const r = await api.runStatus(need).catch(() => null)
      if (r?.running) {
        setRunning({ tid: r.runId || '', t0: Date.now() - (r.elapsed || 0) * 1000,
                     log: '', status: r.status, position: r.position })
        // 计划文件是 worker 开跑时才生成的 —— 还没有工序就先静默拉一次
        if (!(job?.steps?.length)) await refresh()
      } else {
        setRunning(null)
        message.success('整套出图完成')
        load()
      }
    }, 5000)
    return () => clearInterval(t)
  }, [!!running, need])

  // 2026-11-25：详情接口不再同步跑 check_suite（47s/次，会把服务打死）。
  // 打开页面先渲染，质检在后台算；这里隔 4 秒取一次，pending=false 就停。
  useEffect(() => {
    if (!job?.qcPending) return
    let n = 0
    const t = setInterval(async () => {
      n += 1
      const r = await api.qc(need).catch(() => null)
      if (r && !r.pending) {
        setJob(prev => (prev ? { ...prev, qc: r.rows, qcPending: false } : prev))
        clearInterval(t)
      } else if (n >= 30) {
        clearInterval(t)                 // 最多等 2 分钟（两个需求排队时更久），别无限轮询
      }
    }, 4000)
    return () => clearInterval(t)
  }, [job?.qcPending, need])

  const loadRun = async () => {
    const r = await api.runStatus(need).catch(() => null)
    if (r?.running) {
      setRunning({ tid: r.runId || '', t0: Date.now() - (r.elapsed || 0) * 1000,
                   log: '', status: r.status, position: r.position })
    } else {
      setRunning(null)
    }
  }

  useEffect(() => {
    if (!busy) return
    const t = setInterval(() => setNowTick(x => x + 1), 5000)
    return () => clearInterval(t)
  }, [busy])

  const startRunAll = async () => {
    const key = 'run-all'
    message.loading({ content: '正在入队…', key, duration: 0 })
    try {
      const r = await api.runAll(need, keepPsd)
      message.success({
        content: r.already
          ? `该需求已在队列中（第 ${r.position || 1} 位），进度会自动同步`
          : `已入队（第 ${r.position || 1} 位）—— 可离开此页，后台会继续跑`,
        key, duration: 4,
      })
      await loadRun()
    } catch (e: any) {
      message.error({ content: '没能出图：' + (e.message || e), key, duration: 6 })
    }
  }

  /** 重出前的确认。
   *  2026-11-22 用户：确认框和「重出中」提示同时出现，看着像「点取消也没用」。
   *  → 有任务在跑时不再弹第二个确认框；确认框按钮写清「开始重出 / 取消（不做任何操作）」。
   */
  const askRerun = (label: string) => {
    if (busy) {
      message.warning(`正在重出「${busy}」，等它跑完再操作其它步骤`)
      return
    }
    setRfFlame('默认')
    setRfSkuFlame('默认')
    setRerunTarget(label)
  }

  const rerun = async (only: string, flame?: string, skuFlame?: string) => {
    setBusy(only)
    setBusySince(Date.now())
    const key = 'rerun-' + only
    try {
      const r = await api.rerun(need, only, null, flame, skuFlame)
      // 2026-11-22 用户：单张重出「卡住，页面一直转 1935 秒」。
      // 原因：接口返回的是 {runId}，前端却去轮询 r.taskId（undefined）→ 每次都 404 →
      // 循环 900 次 × 2 秒 = 整整 30 分钟。改成按 runId 查队列记录。
      let t: any = null
      let queuedMsg = false
      for (let i = 0; i < 300; i++) {                 // 最多等 10 分钟
        await new Promise(res => setTimeout(res, 2000))
        t = await api.run(r.runId).catch(() => null)
        if (!t) continue
        if (t.status === 'queued' && !queuedMsg) {
          queuedMsg = true
          message.info({ content: `「${only}」已入队，等前面的跑完自动开始`, key, duration: 4 })
        }
        if (t.status !== 'queued' && t.status !== 'running') break
      }
      if (t?.status === 'ok') {
        message.success({ content: `重出完成：${only}`, key, duration: 4 })
      } else if (t?.status === 'queued' || t?.status === 'running') {
        message.warning({ content: `「${only}」还在跑，稍后点「刷新」看结果`, key, duration: 8 })
      } else {
        const tail = String(t?.error || t?.log || '').split('\n').filter(Boolean).slice(-2).join(' / ').slice(-200)
        message.error({ content: `重出失败：${tail || '未知原因'}`, key, duration: 12 })
      }
      await load()
    } catch (e: any) {
      message.error({ content: '提交失败：' + (e.message || e), key })
    } finally { setBusy('') }
  }

  const doConfirm = async () => {
    if (skipped > 0 && !manualOk) {
      message.warning(`还有 ${skipped} 项「跳过」未核对，请先逐条看过再勾选`)
      return
    }
    // 2026-12-24 厅长：点「确认交付」立即关弹窗，PSD 清理在后端后台跑，不再卡几十秒
    const clean = cleanOnConfirm
    setConfirmOpen(false)
    try {
      const r = await api.confirmDelivery(need, clean, skipped > 0 ? manualOk : false)
      message.success(r.background
        ? '已确认交付，PSD 正在后台移到 _回收站（可继续操作页面）'
        : `已确认交付${r.moved ? `，${r.moved} 个 PSD 已移到 _回收站` : ''}`)
      await load()
    } catch (e: any) {
      message.error('确认失败：' + (e.message || e))
    }
  }

  const openAudit = async () => {
    setAuditOpen(true)
    try { setAudits(await api.audit(need, 100)) }
    catch (e: any) { message.error('读取操作记录失败：' + (e.message || e)) }
  }

  const images = useMemo(() => {
    const colors = new Set((job?.colors || []).map(c => c.replace(/加绒$/, '')))
    return files.filter(f => IMG_RE.test(f.name))
      .sort((a, b) => {
        const x = fileRank(a.name, colors), y = fileRank(b.name, colors)
        return x[0] - y[0] || x[1] - y[1]
      })
  }, [files, job])
  const psds = useMemo(
    () => files.filter(f => PSD_RE.test(f.name)).sort((a, b) => a.name.localeCompare(b.name, 'zh')),
    [files])
  const videos = useMemo(
    () => files.filter(f => /\.mp4$/i.test(f.name)).sort((a, b) => a.name.localeCompare(b.name, 'zh')),
    [files])

  /** E229：补料后只重出上次因缺料跳过的那几张（老计划会先自动重算一次，约 1 分钟） */
  const doRerunMissing = async () => {
    setRerunBusy(true)
    try {
      const r = await api.rerunMissing(need)
      message.success(r.already
        ? '这批已在队列里，等它跑就行'
        : `已入队：只补跑 ${r.count} 张（${r.files.slice(0, 6).join('、')}${r.files.length > 6 ? '…' : ''}）`)
      refresh()
    } catch (e: any) {
      message.error(e?.message || '补跑失败，看服务日志')
    } finally {
      setRerunBusy(false)
    }
  }

  /** E233：生成/重做视频（视频图1–5 → 视频.mp4，13 秒） */
  const doMakeVideo = async () => {
    try {
      const r = await api.makeVideo(need)
      message.success(r.already ? '视频任务已在队列里，等它跑完' : '已入队：正在合成视频，约 30 秒')
      refresh()
    } catch (e: any) {
      message.error(e?.message || '生成视频失败，看服务日志')
    }
  }

  const doPack = (imagesOnly: boolean) => {
    message.info({
      content: `正在打包${imagesOnly ? '图片' : '全部文件'}，大单约 5–20 秒，浏览器下载栏会显示进度`,
      key: 'pack', duration: 3
    })
    const fr = document.createElement('iframe')
    fr.style.display = 'none'
    fr.src = api.packUrl(need, imagesOnly)
    document.body.appendChild(fr)
    setTimeout(() => fr.remove(), 30000)
  }

  if (loading && !job) return <Spin style={{ display: 'block', margin: '80px auto' }} />
  if (!job && loadErr) {
    return (
      <Card>
        <Empty description={`需求 ${need} 读取失败：${loadErr}`}>
          <Space>
            <Button type="primary" onClick={() => load()}>重试</Button>
            <Button onClick={() => nav('/requirements')}>回需求清单</Button>
          </Space>
        </Empty>
      </Card>
    )
  }
  if (!job) {
    return (
      <Card>
        <Empty description={`需求 ${need} 没有计划文件（可能还没生成，或链接里的编号不是需求编号）`}>
          <Button onClick={() => nav('/jobs')}>返回任务台</Button>
        </Empty>
      </Card>
    )
  }

  const stepItems: any[] = job.steps.slice(0, 8).map(s => ({
    title: s.label.replace(/\.(jpg|png|psd)$/, ''),
    description: s.status === 'skip' ? '跳过' : s.status === 'remote' ? '未生成'
      : s.sec ? `${s.sec.toFixed(1)}s` : undefined,
    status: s.status === 'running' ? 'process'
      : s.status === 'fail' ? 'error' : s.status === 'skip' ? 'error'
        : s.status === 'remote' ? 'wait' : 'finish'
  }))

  const qc = job.qc || []
  // 2026-11-23：原来计数只认 'fail'，表格却把「非 pass / 非 skip」一律画成「不通过」。
  // 一旦后端冒出第四种状态（或旧缓存字段不同），就会出现「左上角全通过 + 右边一堆不通过」。
  // 现在计数与渲染共用同一个判据，永远不会自相矛盾。
  const isFail = (q: any) => q.status !== 'pass' && q.status !== 'skip'
  const passed = qc.filter(q => q.status === 'pass').length
  const skipped = qc.filter(q => q.status === 'skip').length
  const failed = qc.filter(isFail).length

  // 2026-11-24 用户：E7 每张图一行（14 行）太占地方 → 合并成一行「尺寸 N/N」；
  // 跳过项默认折叠（不适用 ≠ 失败，但需要能展开查看跳过了什么）。
  const qcRows = (() => {
    const e7 = qc.filter((q: any) => q.code === 'E7')
    const rest = qc.filter((q: any) => q.code !== 'E7')
    const rows: any[] = []
    if (e7.length) {
      const okN = e7.filter((q: any) => q.status === 'pass').length
      const badN = e7.filter((q: any) => isFail(q)).length
      rows.push({
        code: 'E7',
        status: badN ? 'fail' : 'pass',
        name: `尺寸（${okN}/${e7.length} 张符合口径）`,
        detail: e7.map((q: any) => `${q.name}：${q.detail || q.status}`).join('\n'),
      })
    }
    return rows.concat(rest)
  })()
  const qcVisible = qcRows.filter((r: any) => showSkipped || r.status !== 'skip')

  // 成品文件 → 对应工序（用于在图旁直接重出）。
  // E251（2026-12-04）：一步出多张的工序（SKU常规 ×3 / SKU加绒 ×2）label 里没有文件名，
  // 原来匹配不到 → SKU 图上永远没有「重出」按钮。现在按后端下发的 step.files 兜底匹配。
  const stepFor = (name: string) => {
    const base = name.replace(/\.[^.]+$/, '')
    const byLabel = job.steps.find(s => {
      const lab = (s.label || '').replace(/\.(jpg|png|psd)$/i, '')
      return lab === base || lab.startsWith(base + '（') || lab.startsWith(base + '(') || lab.startsWith(base + ' ·')
    })
    if (byLabel) return byLabel
    return job.steps.find(s =>
      (s.files || []).some(f => f === name || f.replace(/\.[^.]+$/, '') === base))
  }

  const stepCols: any[] = [
    { title: '#', dataIndex: 'seq', width: 50 },
    { title: '产出 / 工序', dataIndex: 'label' },
    { title: '类型', dataIndex: 'kind', width: 110, render: (t: string) => <Tag>{t}</Tag> },
    {
      title: '结果', dataIndex: 'status', width: 90,
      render: (s: string) => s === 'ok' ? <Tag color="success">OK</Tag>
        : s === 'running' ? <Tag color="processing">进行中</Tag>
        : s === 'remote' ? <Tag>未生成</Tag>
        : s === 'skip' ? <Tag color="warning">跳过</Tag> : <Tag color="error">失败</Tag>
    },
    { title: '耗时', dataIndex: 'sec', width: 82, render: (s: number) => s ? `${s.toFixed(1)}s` : '—' },
    { title: '备注', dataIndex: 'detail', ellipsis: true },
    {
      title: '', width: 76,
      render: (_: any, r: any) => (
        <Tooltip title="只重出这一步，其余文件不动">
          <Button size="small" icon={<RedoOutlined />}
            loading={busy === r.label} disabled={!!busy && busy !== r.label}
            onClick={() => askRerun(r.label)}>重出</Button>
        </Tooltip>
      )
    }
  ]

  return (
    <>
      <Space style={{ marginBottom: 14 }} wrap>
        <Button icon={<ArrowLeftOutlined />} onClick={() => nav('/jobs')}>返回</Button>
        <Text strong style={{ fontSize: 16 }}>需求 {job.need} · 款号 {job.style}</Text>
        <Tag color={STATUS_META[job.status].color}>{STATUS_META[job.status].text}</Tag>
        <Button size="small" icon={<ReloadOutlined />} onClick={load}>刷新</Button>
        <Button size="small" onClick={openAudit}>操作记录</Button>
        {job.reqStatus !== 'done' && (
          <Button size="small" onClick={() => { setManualOk(false); setConfirmOpen(true) }}>确认交付</Button>
        )}
        <Checkbox checked={keepPsd} onChange={e => setKeepPsd(e.target.checked)}
          title="默认保留 PSD；不勾则只出 JPG/PNG（一套约 10MB，勾选约 1GB）">
          保留 PSD
        </Checkbox>
        <Tooltip title={job.missing.length && !job.planStale
          ? `先修正缺料再出图：${job.missing.join('；')}`
          : job.planStale ? '计划较旧；直接出图时后台会按最新需求重算'
          : '入队后由后台串行出图'}>
          <Button size="small" type="primary" icon={<PlayCircleOutlined />}
            loading={!!running}
            /* 2026-11-22：有缺料直接拦住；但计划文件比引擎旧时缺料可能是老结论，交给后台 precheck 判 */
            /* 2026-12-04：「成品缺失 N 张」是**软缺料**（计划里有、成品还没出），
               正是要重出的理由，不能拿来禁用按钮，否则死锁——缺一张就永远点不了整套。 */
            disabled={!!running || (job.missing.some(m => !String(m).startsWith('成品缺失')) && !job.planStale)}
            onClick={() => modal.confirm({
              title: `整套出图：需求 ${job.need} · 款号 ${job.style}`,
              content: `会跑全部 ${job.steps.length} 个工序，已存在的成品会被覆盖；大单约 5–15 分钟，`
                + '期间请保持 Photoshop 打开。'
                + (job.planStale ? '（计划比当前需求旧，后台会先按最新需求重算）' : ''),
              okText: '开始出图',
              // 点确定立刻关框，入队在后台（否则按钮要转很久，用户不敢点取消）
              onOk: () => { void startRunAll() }
            })}>
            {running ? `出图中 ${Math.round((Date.now() - running.t0) / 1000)}s` : '整套出图'}
          </Button>
        </Tooltip>
        <Tooltip title={!job.video?.ready
          ? `缺 ${(job.video?.missing || []).join('、') || '视频图1'}，补齐后才能生成视频`
          : job.video?.exists
            ? '已有 视频.mp4，点击覆盖重做（13 秒视频，约 30 秒出片）'
            : '把成品目录里的 视频图1–5 合成 13 秒视频（约 30 秒）'}>
          <Button size="small" icon={<VideoCameraOutlined />}
            loading={!!job.video?.running}
            disabled={!job.video?.ready || !!job.video?.running}
            onClick={() => {
              if (job.video?.exists) {
                modal.confirm({
                  title: `重做视频：需求 ${job.need} · 款号 ${job.style}`,
                  content: '会用当前 视频图1–5 重新合成，并**覆盖**成品目录里已有的 视频.mp4。',
                  okText: '覆盖重做',
                  onOk: () => { void doMakeVideo() }
                })
              } else {
                void doMakeVideo()
              }
            }}>
            {job.video?.running ? '视频生成中…' : job.video?.exists ? '重做视频（覆盖）' : '生成视频'}
          </Button>
        </Tooltip>
      </Space>

      {running && (
        <Alert type="info" showIcon style={{ marginBottom: 16 }}
          message={running.status === 'queued'
            ? `已排队 · 第 ${running.position || 1} 位（单台 PS 串行，前面的跑完自动开始）`
            : `整套出图中 · 已用 ${Math.max(1, Math.round((Date.now() - running.t0) / 1000))} 秒 —— 可离开此页，后台继续跑`}
          description={<Text style={{ fontSize: 12, whiteSpace: 'pre-wrap' }}>
            {running.status === 'queued'
              ? '队列按「重出优先、其余先进先出」；可以关闭页面，不影响排队。'
              : (running.log.split('\n').filter(Boolean).slice(-1)[0] || '正在准备…')}
          </Text>}
          action={running.status === 'queued' ? (
            <Popconfirm title="撤销排队？" description="会退回「未开始」，不影响其它单"
              okText="撤销" cancelText="再等等" okButtonProps={{ danger: true }}
              onConfirm={async () => {
                try {
                  await api.cancelRun(need)
                  message.success('已撤销排队')
                  await loadRun(); await load()
                } catch (e: any) { message.error('撤销失败：' + (e.message || e)) }
              }}>
              <Button size="small" danger>撤销排队</Button>
            </Popconfirm>
          ) : undefined} />
      )}

      {busy && (
        <Alert type="info" showIcon style={{ marginBottom: 16 }}
          message={`正在重出「${busy}」 · 已用 ${Math.max(1, Math.round(((nowTick ? Date.now() : Date.now()) - busySince) / 1000))} 秒`}
          description="单步重出约 30 秒–2 分钟，可离开此页；期间其它重出按钮会锁住，避免重复提交。"
          action={<Button size="small" onClick={load}>刷新</Button>} />
      )}

      {!job.steps.length && !job.remoteOnly && (
        <Alert type="info" showIcon style={{ marginBottom: 16 }}
          message={job.status === 'queued' ? '已入队，等待开跑（第 1 位往前排）'
            : job.status === 'running' ? '正在出图，计划文件还在生成'
            : '还没有计划文件'}
          description="计划由队列开跑时自动生成，本页会自己刷新，不用手动重载。" />
      )}

      {job.remoteOnly && (
        <Alert type="warning" showIcon style={{ marginBottom: 16 }}
          message={`本机无成品 · 飞书已有 ${job.feishuFiles || 0} 张附件（状态：${job.fstatus || '已输出'}）`}
          description={'本机输出目录里没有这个需求的文件，历史成品是旧生产机出的、只存在飞书附件里。'
            + '这不是出图失败。要拿回本地就点「整套出图」重跑（跑完再决定是否覆盖飞书）。'} />
      )}

      {job.missing.length > 0 && (() => {
        const skipFiles = Array.from(new Set([
          ...(job.skipped || []).map(s => s.file),
          ...(job.missingFiles || []).filter(m => m.level !== 'block')
            .flatMap(m => m.files || []),
        ]))
        const blocked = (job.missingFiles || []).some(m => m.level === 'block')
        return (
          <Alert type="error" showIcon style={{ marginBottom: 16 }}
            message={`缺料 ${job.missing.length} 项${job.planStale ? '（计划较旧，结论可能已过时）' : ''}：${job.missing.join('、')}`}
            description={job.planStale
              ? '这份计划比当前需求旧（缺料清单可能不全）。点右侧按钮会先重算计划，再只补跑缺的那几张。'
              : (blocked
                ? '这是硬缺料（素材目录 / 母版缺失），整单出不了；补齐后再点「整套出图」。'
                : `只缺这几张的会跳过，其余照常出。${skipFiles.length
                  ? ` 上次跳过 ${skipFiles.length} 张：${skipFiles.slice(0, 8).join('、')}${skipFiles.length > 8 ? '…' : ''}`
                  : ''}`)}
            action={!blocked ? (
              <Button size="small" type="primary" ghost loading={rerunBusy}
                onClick={doRerunMissing}>
                {skipFiles.length
                  ? `补料后重出缺的 ${skipFiles.length} 张`
                  : '重算计划并补跑缺的图'}
              </Button>
            ) : undefined} />
        )
      })()}

      <Descriptions size="small" column={5} bordered style={{ marginBottom: 16, background: '#fff' }}>
        <Descriptions.Item label="主图模板">{job.master}</Descriptions.Item>
        <Descriptions.Item label="视频图2">{job.v2tpl || '—'}</Descriptions.Item>
        <Descriptions.Item label="视频图3">{job.v3tpl || '—'}</Descriptions.Item>
        <Descriptions.Item label="视频图4">{job.v4tpl || '按色数拼图'}</Descriptions.Item>
        <Descriptions.Item label="视频图5">{job.v5tpl || '四宫格'}</Descriptions.Item>
        <Descriptions.Item label="视频跟随">
          {job.vFollow === 'auto' ? '历史单（自动）'
            : job.vFollow ? job.vFollow.split(',').map(x => `视频图${x}`).join('、')
            : '不跟随'}
        </Descriptions.Item>
        <Descriptions.Item label="尺寸">{job.size}</Descriptions.Item>
        <Descriptions.Item label="出图耗时">
          {job.duration ? fmtSec(job.duration) : '—'}
        </Descriptions.Item>
        <Descriptions.Item label="颜色" span={2}>{job.colors.join(' / ')}</Descriptions.Item>
        <Descriptions.Item label="输出目录" span={3}>
          <PathCopy value={job.outDir} />
        </Descriptions.Item>
      </Descriptions>

      <ListingAutomationDetail need={need} />

      {/* ① 成品预览（在上） */}
      <Card
        title={<Space size={8}><Text>成品预览</Text>
          <Tag>{images.length} 张</Tag>
          {qc.length > 0 && (failed
            ? <Tag color="error">质检 {passed} 通过 / {failed} 不通过</Tag>
            : <Tag color="success">质检 {passed} 项全通过</Tag>)}
        </Space>}
        extra={<Space size={8}>
          <Tooltip title="复制这个需求的成品文件夹路径，粘贴到资源管理器即可打开">
            <Button size="small" icon={<CopyOutlined />}
              onClick={async () => {
                const ok = await copyText(job.outDir)
                ok ? message.success('成品路径已复制') : message.error('复制失败，请手动复制')
              }}>复制路径</Button>
          </Tooltip>
          <Button size="small" icon={<FileZipOutlined />} disabled={!files.length}
            onClick={() => doPack(true)}>下载图片</Button>
          <Button size="small" icon={<FolderOpenOutlined />} disabled={!files.length}
            onClick={() => doPack(false)}>打包全部</Button>
        </Space>}
        style={{ marginBottom: 16 }} loading={loading}>
        {images.length === 0 ? (
          <Empty description={job.remoteOnly
            ? `本机还没有产出图片（飞书已有 ${job.feishuFiles || 0} 张，点上方「整套出图」在本机重出）`
            : '该需求还没有产出图片'} />
        ) : (
          <Image.PreviewGroup>
            <Row gutter={[12, 12]}>
              {images.map(f => {
                const st = stepFor(f.name)
                return (
                  <Col xs={12} sm={8} md={6} xl={4} key={f.name}>
                    <Card size="small" styles={{ body: { padding: 6 } }}
                      cover={
                        <div className="thumb-frame">
                          <Image
                            src={withTok(`/api/jobs/${need}/file/${encodeURIComponent(f.name)}?v=${encodeURIComponent(f.version || f.mtime || '')}`)}
                            preview={{ mask: '查看大图' }} />
                        </div>
                      }>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 2 }}>
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <Text style={{ fontSize: 12 }} ellipsis={{ tooltip: f.name }}>{f.name}</Text>
                          <div>
                            <Text type="secondary" style={{ fontSize: 11 }}>{fmtSize(f.size)}</Text>
                            {f.small && <Tag style={{ marginLeft: 4, fontSize: 10, lineHeight: '14px' }}
                              color="processing">{f.master}</Tag>}
                          </div>
                        </div>
                        {/* 2026-11-25 厅长：三个按钮（标记/小字/重出）都要带小图标，
                            图标紧挨文字（gap:2），按钮之间留 10px，不再挤成一条 */}
                        <Space size={10}>
                          {f.movable && (
                            <Tooltip title="左右移动底图大图或整体组件">
                              <Button size="small" type="link" icon={<DragOutlined />}
                                style={{ padding: 0, height: 22, fontSize: 12, gap: 2 }}
                                onClick={() => { setDxTarget(f.name); setDxOpen(true) }}>位移</Button>
                            </Tooltip>
                          )}
                          {/* 2026-12-15 厅长：**除视频图4/5 外，其它图固定显示「小字」**（不随 small 判定消失） */}
                          {(f.small || !/^视频图[45]/.test(f.name)) && (
                            <Tooltip title={f.master ? `改这张的模板小字（${f.master}），可只重出受影响的图` : '改这张的模板小字'}>
                              <Button size="small" type="link" icon={<EditOutlined />}
                                style={{ padding: 0, height: 22, fontSize: 12, gap: 2 }}
                                onClick={() => { setSmallTarget({ file: f.name, master: f.master || '' }); setSmallOpen(true) }}>
                                小字
                              </Button>
                            </Tooltip>
                          )}
                          {f.name === '0吊牌.jpg' && (
                            <Tooltip title="改吊牌上的五行文字（款号/品名/颜色/执行标准/面料成份）">
                              <Button size="small" type="link" icon={<TagOutlined />}
                                style={{ padding: 0, height: 22, fontSize: 12, gap: 2 }}
                                onClick={() => setTagOpen(true)}>吊牌</Button>
                            </Tooltip>
                          )}
                          {st && (
                            <Tooltip title={`只重出「${st.label}」，其余文件不动`}>
                              <Button size="small" type="link" icon={<RedoOutlined />}
                                style={{ padding: 0, height: 22, fontSize: 12, gap: 2 }}
                                loading={busy === st.label} disabled={!!busy && busy !== st.label}
                                onClick={() => askRerun(st.label)}>重出</Button>
                            </Tooltip>
                          )}
                        </Space>
                      </div>
                    </Card>
                  </Col>
                )
              })}
            </Row>
          </Image.PreviewGroup>
        )}
        {images.length > 0 && (
          <div style={{ marginTop: 10, fontSize: 12, color: '#8c8c8c' }}>
            单张「重出」重出它所属的那道工序；SKU 色图、视频图4 拼图这类**一步出多张**的，点其中一张会整步重出（其余同名工序产出一起刷新）。
          </div>
        )}
      </Card>

      {/* E233：视频成品（视频图1–5 合成，13 秒） */}
      {videos.length > 0 && (
        <Card size="small" style={{ marginBottom: 16 }}
          title={<Space size={8}><VideoCameraOutlined /><Text>视频成品</Text>
            <Tag>{videos.length} 个</Tag></Space>}
          extra={<Text type="secondary" style={{ fontSize: 12 }}>
            由 视频图1–5 合成，13.000 秒
          </Text>}>
          {videos.map(v => (
            <Space key={v.name} size={14} wrap style={{ marginBottom: 6 }}>
              <Text code>{v.name}</Text>
              <Text type="secondary">{fmtSize(v.size)}</Text>
              <Text type="secondary">{v.mtime}</Text>
              <Button size="small" icon={<PlayCircleOutlined />}
                onClick={() => setVideoOpen(v.name)}>播放</Button>
              <a href={withTok(`/api/jobs/${need}/file/${encodeURIComponent(v.name)}`)}
                download={v.name}>下载</a>
            </Space>
          ))}
        </Card>
      )}

      <Modal open={!!videoOpen} onCancel={() => setVideoOpen('')} footer={null}
        width={780} title={videoOpen} destroyOnClose>
        {videoOpen && (
          <video src={withTok(`/api/jobs/${need}/file/${encodeURIComponent(videoOpen)}`)}
            controls autoPlay style={{ width: '100%', background: '#000' }} />
        )}
      </Modal>

      <Card size="small"
        title={<Space size={8}><Text>质检明细</Text>
          {qc.length > 0 && (failed ? <Tag color="error">{failed} 项不通过 / {passed} 通过</Tag>
            : <Tag color="success">{passed} 通过{skipped ? ` / ${skipped} 跳过` : '，全通过'}</Tag>)}
        </Space>}
        extra={<Space size={12}>
          {skipped > 0 && (
            <Button size="small" type="link" onClick={() => setShowSkipped(v => !v)}>
              {showSkipped ? '收起跳过项' : `显示 ${skipped} 项跳过`}
            </Button>
          )}
          <Text type="secondary" style={{ fontSize: 12 }}>
            逐项自动验收（与「打包清单」同一套）· 左侧 + 展开看实测值
          </Text>
        </Space>}
        style={{ marginBottom: 16 }} styles={{ body: { padding: 0 } }}>
        {qc.length === 0 ? (
          <Empty style={{ padding: 20 }} image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="还没有质检结果（出图完成后自动跑，或点上方「刷新」）" />
        ) : (
          <Table rowKey="_k" size="small" pagination={false}
            dataSource={qcVisible.map((q, i) => ({ ...q, _k: `${q.code}|${q.name}|${i}` })) as any}
            columns={[
              { title: '项', dataIndex: 'code', width: 74,
                render: (t: string) => <Text code>{t}</Text> },
              { title: '检查', dataIndex: 'name' },
              {
                title: '结果', dataIndex: 'status', width: 80,
                // 2026-11-23：同一项代码会出现多行（E7 每张图一行），旧 rowKey="code" 导致
                // React 复用错行 → 表头计数与「结果」列对不上（全通过 + 一堆不通过）。
                render: (v: string) => v === 'pass' ? <Tag color="success">通过</Tag>
                  : v === 'skip' ? <Tag color="default">跳过</Tag>
                    : <Tooltip title={v === 'fail' ? '未通过' : `未知状态：${v}`}>
                      <Tag color="error">不通过</Tag>
                    </Tooltip>
              }
            ]}
            expandable={{
              expandedRowRender: (r: any) =>
                <Text type="secondary" style={{ fontSize: 12 }}>{r.detail}</Text>
            }} />
        )}
      </Card>

      {/* ② 分批进度 */}
      <Card size="small" title="分批进度" style={{ marginBottom: 16 }}>
        <Steps size="small" current={stepItems.length} items={stepItems} />
      </Card>

      {/* ③ 工序表 + 日志 */}
      <Row gutter={16} style={{ marginBottom: 16 }}>
        <Col span={15}>
          <Card title={`工序表（${job.steps.length} 步）`} styles={{ body: { padding: 0 } }}>
            <Table rowKey="seq" size="small" columns={stepCols} dataSource={job.steps}
              pagination={false} scroll={{ y: 420 }} />
          </Card>
        </Col>
        <Col span={9}>
          <Card title="运行日志" extra={<Segmented size="small" options={['全部', '仅错误']} />}
            styles={{ body: { padding: 8 } }}>
            <pre style={{
              background: '#0f172a', color: '#cbd5e1', padding: 12, borderRadius: 6, margin: 0,
              fontSize: 12, lineHeight: 1.7, height: 420, overflow: 'auto',
              fontFamily: 'ui-monospace, Consolas, monospace', whiteSpace: 'pre-wrap'
            }}>{job.log || '暂无日志'}</pre>
          </Card>
        </Col>
      </Row>

      {/* ④ PSD 源文件（在下） */}
      <Card
        title={<Space size={8}><Text>PSD 源文件</Text><Tag>{psds.length} 个</Tag>
          <Text type="secondary" style={{ fontSize: 12 }}>按文件名排序，可单独下载</Text>
        </Space>}
        styles={{ body: { padding: 0 } }} loading={loading}>
        {psds.length === 0 ? <Empty style={{ padding: 24 }} description="没有 PSD（可能只产出了图片）" /> : (
          <Table size="small" rowKey="name" pagination={false} dataSource={psds}
            columns={[
              { title: '文件名', dataIndex: 'name', render: (t: string) => <Text code>{t}</Text> },
              { title: '大小', dataIndex: 'size', width: 110, render: (s: number) => fmtSize(s) },
              { title: '修改时间', dataIndex: 'mtime', width: 150 },
              {
                title: '', width: 90,
                render: (_: any, r: OutFile) => (
                  <a href={withTok(`/api/jobs/${need}/file/${encodeURIComponent(r.name)}`)}
                    download={r.name}>下载</a>
                )
              }
            ]} />
        )}
      </Card>

      {/* 2026-12-15：位移抽屉（独立） */}
      <DxDrawer open={dxOpen} need={need} file={dxTarget}
        onClose={() => setDxOpen(false)}
        onChanged={() => { load() }} />

      {/* 2026-11-24：模板小字 —— 出图时覆盖（只对本需求生效） */}
      <SmallTextDrawer open={smallOpen} need={need}
        master={smallTarget.master} file={smallTarget.file}
        onClose={() => setSmallOpen(false)}
        onChanged={() => { load() }} />

      {/* 2026-11-25 厅长：吊牌文字覆盖（只对本需求生效，改完重出 0吊牌.jpg） */}
      <TagTextDrawer open={tagOpen} need={need}
        onClose={() => setTagOpen(false)}
        onChanged={() => { load() }} />

      <Modal open={confirmOpen} title={`确认交付：需求 ${need}`}
        onCancel={() => setConfirmOpen(false)} onOk={doConfirm} okText="确认交付"
        width={620}
        okButtonProps={{ disabled: skipped > 0 && !manualOk }}>
        <p>确认这套图没问题？确认后需求状态变为「已完成」。</p>
        {skipped > 0 && (
          <Alert type="warning" showIcon style={{ marginBottom: 10 }}
            message={`黄灯：有 ${skipped} 项「跳过」，没有经过自动验证`}
            description={
              <div style={{ maxHeight: 180, overflow: 'auto', fontSize: 12 }}>
                {qc.filter((q: any) => q.status === 'skip').map((q: any) => (
                  <div key={`${q.code}-${q.name}`} style={{ marginBottom: 2 }}>
                    <Text code style={{ fontSize: 11 }}>{q.code}</Text>{' '}
                    <b>{q.name}</b>
                    <Text type="secondary"> — {q.detail || '无说明'}</Text>
                  </div>
                ))}
              </div>
            } />
        )}
        {skipped > 0 && (
          <Checkbox checked={manualOk} onChange={e => setManualOk(e.target.checked)}
            style={{ marginBottom: 10 }}>
            我已逐条核对上述 {skipped} 项，确认可以交付
          </Checkbox>
        )}
        <Checkbox checked={cleanOnConfirm} onChange={e => setCleanOnConfirm(e.target.checked)}>
          同时清理 PSD（移动到 _回收站，可恢复；不勾选则保留）
        </Checkbox>
      </Modal>

      <Drawer title={`需求 ${need} · 操作记录`} width={520} open={auditOpen}
        onClose={() => setAuditOpen(false)}>
        {audits.length === 0 ? <Empty description="还没有操作记录" /> : (
          <div>
            {audits.map(a => (
              <div key={a.id} style={{ borderBottom: '1px solid #f0f0f0', padding: '8px 0' }}>
                <div>
                  <Text type="secondary" style={{ fontSize: 12 }}>{a.ts}</Text>
                  <Tag style={{ marginLeft: 8 }}>{actorCN(a.actor)}</Tag>
                  <Text style={{ fontSize: 13 }}>{humanSummary(a)}</Text>
                </div>
                {a.before_json && a.after_json && (
                  <div style={{ marginTop: 4 }}>
                    <AuditDiff before={a.before_json} after={a.after_json} />
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </Drawer>

      {/* 2026-12-10 厅长：单张重出可选火焰组件（主图 / SKU），只对本次生效 */}
      <Modal
        open={!!rerunTarget}
        title={`重出「${rerunTarget}」？`}
        okText="开始重出"
        cancelText="取消"
        onCancel={() => setRerunTarget('')}
        onOk={() => {
          const t = rerunTarget
          setRerunTarget('')
          void rerun(t, rfFlame, rfSkuFlame)
        }}
      >
        <div style={{ marginBottom: 12 }}>
          只会重跑这一步，其它产出文件不受影响。点「取消」不会有任何操作。
        </div>
        <div style={{ marginBottom: 4 }}>
          <Text strong>主图火焰组件</Text>
          <Text type="secondary" style={{ fontSize: 12, marginLeft: 8 }}>
            只对本次重出生效，不改需求设置
          </Text>
        </div>
        <div style={{ marginBottom: 14 }}>
          <FlameSelect
            master={job?.master}
            width="100%"
            value={rfFlame}
            onChange={setRfFlame}
            extra={[{ value: '默认', label: `按需求当前值（${job?.flame || '未设'}）` }]}
          />
        </div>
        <div style={{ marginBottom: 4 }}>
          <Text strong>SKU 火焰组件</Text>
          <Text type="secondary" style={{ fontSize: 12, marginLeft: 8 }}>
            只对本次重出生效，不改需求设置
          </Text>
        </div>
        <SkuFlameSelect
          width="100%"
          value={rfSkuFlame}
          onChange={setRfSkuFlame}
          extra={[{ value: '默认', label: `按需求当前值（${job?.skuFlame || '未设'}）` }]}
        />
      </Modal>
    </>
  )
}
