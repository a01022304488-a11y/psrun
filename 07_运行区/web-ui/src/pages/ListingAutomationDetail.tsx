import { useEffect, useState } from 'react'
import { Alert, App, Button, Card, Descriptions, Modal, Progress, Select, Space, Spin, Tabs, Tag, Typography } from 'antd'
import { Link, useParams } from 'react-router-dom'
import { api, ListingAutomationDetailData, ListingArtifact } from '../api'
import PathCopy from '../components/PathCopy'
import { autoStatus } from '../listingStatus'

const { Text } = Typography

export function ListingDetail({ active }: { active: boolean }) {
  const { need } = useParams()
  return <>
    <Link to="/listing" style={{ display: 'inline-block', marginBottom: 12 }}>返回上架信息</Link>
    {need && <ListingAutomationDetail need={need} full active={active} />}
  </>
}

export default function ListingAutomationDetail({ need, full = false, active = true }: {
  need: string; full?: boolean; active?: boolean
}) {
  const { message } = App.useApp()
  const [detail, setDetail] = useState<ListingAutomationDetailData | null>(null)
  const [run, setRun] = useState('')
  const [loadError, setLoadError] = useState('')
  const [selected, setSelected] = useState<ListingArtifact | null>(null)
  const [preview, setPreview] = useState<Awaited<ReturnType<typeof api.listingAutomationPreview>> | null>(null)
  const [previewError, setPreviewError] = useState('')
  const [checking, setChecking] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    setDetail(null)
    setSelected(null)
    setRun('')
  }, [need])

  useEffect(() => {
    if (!active) return
    let mounted = true
    let timer: ReturnType<typeof setTimeout>
    const refresh = async () => {
      try {
        const data = await api.listingAutomationDetail(need, run)
        if (!mounted) return
        setDetail(data)
        setLoadError('')
        const processing = data.logs?.active || data.summary?.gen_status === '生成中'
        if (data.linked) timer = setTimeout(refresh, processing ? 2200 : 8500)
      } catch (error) {
        if (!mounted) return
        setLoadError(error instanceof Error ? error.message : '暂时无法读取上架详情')
        timer = setTimeout(refresh, 8500)
      }
    }
    void refresh()
    return () => { mounted = false; clearTimeout(timer) }
  }, [need, run, active, refreshKey])

  useEffect(() => {
    setPreview(null)
    setPreviewError('')
    if (!selected || !detail?.row?.id) return
    let mounted = true
    api.listingAutomationPreview(detail.row.id, selected.kind).then(data => {
      if (mounted) setPreview(data)
    }).catch(error => {
      if (mounted) setPreviewError(error.message)
    })
    return () => { mounted = false }
  }, [selected, detail?.row?.id])

  if (!detail?.linked) {
    if (!full) return null
    if (loadError || detail) return <Alert type="error" message={loadError || '这条上架记录不存在'} showIcon />
    return <Spin />
  }
  const summary = detail.summary
  const logs = detail.logs
  const error = loadError || detail.error || summary?.material_error || logs?.error || summary?.queue_error
  const id = summary?.product_id
  const queueMeta = autoStatus(summary)
  const preflight = detail.preflight
  const counts = preflight?.counts

  const checkOnly = async () => {
    if (!detail.row || checking) return
    setChecking(true)
    try {
      const result = await api.listingAutomationAction('preflight', [detail.row.id])
      if (result.accepted.length) message.success('素材预检通过')
      else message.warning(result.rejected[0]?.message || '素材预检未通过')
      setRefreshKey(value => value + 1)
    } catch (error) {
      message.error(error instanceof Error ? error.message : '素材预检未完成')
    } finally {
      setChecking(false)
    }
  }

  return (
    <Card title={full ? `上架详情 · ${detail.row?.style || need}` : '上架详情'} size="small" style={{ marginBottom: 14 }}>
      {full && detail.row && <Descriptions size="small" column={{ xs: 1, sm: 2, md: 3 }} style={{ marginBottom: 12 }}>
        <Descriptions.Item label="需求编号">{need}</Descriptions.Item>
        <Descriptions.Item label="档口">{detail.row.store}</Descriptions.Item>
        <Descriptions.Item label="类目">{detail.row.category || '待补充'}</Descriptions.Item>
        <Descriptions.Item label="成品目录" span={3}><PathCopy value={detail.row.out_dir} /></Descriptions.Item>
      </Descriptions>}
      <Space wrap style={{ marginBottom: 10 }}>
        <Tag color={({ 已生成: 'green', 生成中: 'blue', 生成失败: 'red' } as Record<string, string>)[summary?.gen_status || ''] || 'gold'}>
          {summary?.gen_status || '待生成'}{summary?.gen_status === '生成中' && summary.material_step ? ` ${summary.material_step}/5` : ''}
        </Tag>
        <Tag color={logs?.active && queueMeta.text === '待上架' ? 'blue' : queueMeta.color}>
          {logs?.active && queueMeta.text === '待上架' ? '上架中' : queueMeta.text}
        </Tag>
        {id ? <Text copyable={{ text: id }}>商品 ID {id}</Text>
          : summary?.queue_state === 'published' ? <Text type="secondary">商品 ID 待核对</Text> : null}
      </Space>
      {error && <Alert type="warning" message={error} showIcon style={{ marginBottom: 10 }} />}
      {detail.stale && <Alert type="info" message="上架信息已变更，请重新生成资料。" showIcon style={{ marginBottom: 10 }} />}
      <div style={{ marginBottom: 14 }}>
        <Space wrap style={{ marginBottom: 6 }}>
          <Text strong>素材预检</Text>
          {full && <Button size="small" onClick={() => { void checkOnly() }} loading={checking}>仅检查素材</Button>}
          {preflight && <Text type="secondary">{new Date(preflight.checked_at).toLocaleString('zh-CN')}</Text>}
        </Space>
        {preflight ? <Alert
          type={preflight.stale ? 'info' : preflight.ok ? 'success' : 'error'}
          message={preflight.stale ? '素材登记已变更，请重新预检' : preflight.ok ? '素材预检通过' : '素材预检未通过'}
          description={<>
            {counts && <div>主图 {counts.main}/5 张 · 详情图 {counts.detail} 张 · SKU 图 {counts.sku}/{counts.sku_expected} 张</div>}
            {!!preflight.issues.length && <ul style={{ margin: '4px 0 0', paddingLeft: 20 }}>
              {preflight.issues.map((issue, i) => <li key={i}>{issue.group} · {issue.message}</li>)}
            </ul>}
          </>} showIcon /> : <Text type="secondary" style={{ display: 'block' }}>还没有素材预检结果</Text>}
      </div>
      {!!detail.artifacts?.length && <div style={{ marginBottom: 14 }}>
        <Text strong>已生成资料</Text>
        {detail.artifacts.map(file => (
          <div key={file.kind} style={{ paddingTop: 4 }}>
            <Space size={10}>
              <Text>{file.label}</Text>
              <Button size="small" type="link" onClick={() => setSelected(file)}>预览</Button>
              <a href={api.listingAutomationDownload(detail.row!.id, file.kind)} target="_blank" rel="noreferrer">下载</a>
            </Space>
          </div>
        ))}
      </div>}
      {(logs?.runs?.length || logs?.active) ? (
        <>
          <Space wrap>
            <Text strong>上架日志</Text>
            {logs?.runs?.length ? <Select size="small" style={{ minWidth: 255 }}
              value={run || logs.selected || ''} onChange={setRun}
              options={[{ value: '', label: '最近任务' }, ...logs.runs.map(item => ({ value: item.id, label: item.label }))]} /> : null}
          </Space>
          {logs?.active && <Progress percent={logs.progress?.pct || 0} size="small"
            format={() => logs.progress?.stage || '排队中'} />}
          {!!logs?.lines?.length && <pre style={{ marginBottom: 0, maxHeight: 300, overflow: 'auto', whiteSpace: 'pre-wrap' }}>
            {logs.lines.join('\n')}
          </pre>}
        </>
      ) : null}
      <Modal title={selected?.label} open={!!selected} width={1000} footer={null} onCancel={() => setSelected(null)}>
        {previewError ? <Alert type="error" message={previewError} /> : !preview ? <Text>正在读取资料…</Text>
          : preview.sheets ? <Tabs items={preview.sheets.map((sheet, i) => ({
            key: String(i), label: sheet.name,
            children: <div style={{ maxHeight: 540, overflow: 'auto' }}>
              <table className="listing-artifact-preview" dangerouslySetInnerHTML={{ __html: sheet.thead + sheet.tbody }} />
            </div>,
          }))} /> : <pre style={{ maxHeight: 540, overflow: 'auto', whiteSpace: 'pre-wrap' }}>{preview.text}</pre>}
      </Modal>
    </Card>
  )
}
