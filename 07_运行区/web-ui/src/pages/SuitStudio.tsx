import React, { useEffect, useState } from 'react'
import {
  Card, Row, Col, Button, Space, Input, Typography, Alert, Upload,
  App as AntApp, Image, Checkbox, Divider, Tag, Spin,
} from 'antd'
import { InboxOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { useSearchParams } from 'react-router-dom'
import { api, withTok } from '../api'

const { Text, Title } = Typography

type TplInfo = { name: string; w: number; h: number; avail: number; pad_l: number;
  pad_r: number; gap: number; flat?: boolean; bg?: string }
type Out = { tpl: string; psd: string; jpg: string; png?: string; flat?: boolean }

/** 套装套版（E273）：上衣 + 裤子两件素材 → 6:4 布局 → 套进模板。
 *  上衣占 6 成宽度、裤子占 4 成，中间留固定间隙不遮挡；高度按素材宽高比自己算。 */
export default function SuitStudio() {
  const { message } = AntApp.useApp()
  const [top, setTop] = useState('')
  const [bot, setBot] = useState('')
  const [topName, setTopName] = useState('')
  const [botName, setBotName] = useState('')
  const [tpls, setTpls] = useState<TplInfo[]>([])
  // 2026-12-13 厅长：白底 / 透明 也要一起出（抠透明 → 6:4 → 纯白 / 透明底）
  const [picked, setPicked] = useState<string[]>(['主图1', '白底', '透明'])
  const [name, setName] = useState('套装')
  const [busy, setBusy] = useState(false)
  const [outs, setOuts] = useState<Out[]>([])
  const [log, setLog] = useState('')
  const [outdir, setOutdir] = useState('')

  const [search] = useSearchParams()

  useEffect(() => {
    api.suitTemplates().then(r => setTpls(r.templates || [])).catch(() => {})
  }, [])

  // 从套装需求清单跳过来（?need=套装S0001）：自动带入两件素材路径与命名
  useEffect(() => {
    const need = search.get('need')
    if (!need) return
    api.suitReqDetail(need).then((r: any) => {
      const it = r?.item
      if (!it) return
      setName(`${it.top_style || '套装'}+${it.bot_style || ''}`.replace(/\+$/, '') || '套装')
      if (it.top_src) setTop(String(it.top_src))
      if (it.bot_src) setBot(String(it.bot_src))
      if (it.top_src) setTopName(String(it.top_src).split(/[\\/]/).pop() || '')
      if (it.bot_src) setBotName(String(it.bot_src).split(/[\\/]/).pop() || '')
    }).catch(() => {})
  }, [search])

  async function upload(kind: 'top' | 'bot', file: File) {
    try {
      const r = await api.suitUpload(kind, file)
      if (kind === 'top') { setTop(r.path); setTopName(r.name) } else { setBot(r.path); setBotName(r.name) }
      message.success(`${kind === 'top' ? '上衣' : '裤子'}已上传：${r.name}`)
    } catch (e: any) {
      message.error('上传失败：' + (e?.message || e))
    }
    return false
  }

  async function run() {
    if (!top || !bot) { message.warning('先上传上衣和裤子两张素材'); return }
    if (!picked.length) { message.warning('至少选一个模板'); return }
    setBusy(true); setOuts([]); setLog('')
    try {
      const r = await api.suitBuild({ top, bot, templates: picked, name })
      setOuts(r.outs || []); setLog(r.log || ''); setOutdir(r.outdir || '')
      message.success(`出图完成，${r.seconds}s`)
    } catch (e: any) {
      message.error('出图失败：' + (e?.message || e))
    } finally { setBusy(false) }
  }

  const topTpl = tpls.find(t => t.name === '主图1')

  return (
    <div style={{ padding: 16 }}>
      <Title level={4} style={{ marginTop: 0 }}>套装套版</Title>
      <Text type="secondary">
        一套衣服 = 上衣 + 裤子。上衣占 <b>6 成宽度</b>、裤子占 <b>4 成</b>，中间留固定间隙互不遮挡；
        高度按各自素材的宽高比推（不裁切、不拉伸）。素材会先自动抠成透明底；
        白底图 = 抠好后按 6:4 摆在 <b>800×800 纯白</b>画布上，透明图 = 同样的摆法但留透明通道（PNG），
        跟主图的 800白底 / 800透明 同一口径。
      </Text>

      <Row gutter={16} style={{ marginTop: 16 }}>
        <Col span={12}>
          <Card size="small" title={<Space>上衣素材 {topName && <Tag color="green">{topName}</Tag>}</Space>}>
            <Upload.Dragger accept=".jpg,.jpeg,.png,.webp" showUploadList={false}
              beforeUpload={(f) => upload('top', f)} disabled={busy}>
              <p className="ant-upload-drag-icon"><InboxOutlined /></p>
              <p className="ant-upload-text">拖入或点击选上衣图</p>
            </Upload.Dragger>
            {top && (
              <div style={{ marginTop: 8, textAlign: 'center' }}>
                <Image src={withTok(`/api/suit/file?path=${encodeURIComponent(top)}`)}
                  height={200} style={{ objectFit: 'contain' }} />
              </div>
            )}
          </Card>
        </Col>
        <Col span={12}>
          <Card size="small" title={<Space>裤子素材 {botName && <Tag color="green">{botName}</Tag>}</Space>}>
            <Upload.Dragger accept=".jpg,.jpeg,.png,.webp" showUploadList={false}
              beforeUpload={(f) => upload('bot', f)} disabled={busy}>
              <p className="ant-upload-drag-icon"><InboxOutlined /></p>
              <p className="ant-upload-text">拖入或点击选裤子图</p>
            </Upload.Dragger>
            {bot && (
              <div style={{ marginTop: 8, textAlign: 'center' }}>
                <Image src={withTok(`/api/suit/file?path=${encodeURIComponent(bot)}`)}
                  height={200} style={{ objectFit: 'contain' }} />
              </div>
            )}
          </Card>
        </Col>
      </Row>

      <Divider />

      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <Space wrap>
          <Text strong>模板：</Text>
          <Checkbox.Group
            value={picked}
            onChange={(v) => setPicked(v as string[])}
            options={tpls.map(t => ({
              label: t.flat
                ? `${t.name}（${t.w}×${t.h}，${t.bg === 'white' ? '纯白底 JPG' : '透明底 PNG'}）`
                : `${t.name}（${t.w}×${t.h}，可用宽 ${t.avail}）`,
              value: t.name,
            }))}
          />
        </Space>
        <Space wrap>
          <Text strong>命名：</Text>
          <Input value={name} onChange={e => setName(e.target.value)} style={{ width: 220 }}
            placeholder="成品文件名前缀" />
          <Button type="primary" icon={<ThunderboltOutlined />} loading={busy} onClick={run}>
            开始套版
          </Button>
          {topTpl && (
            <Text type="secondary">
              主图1：可用宽 {topTpl.avail}（{topTpl.w} − {topTpl.pad_l} − {topTpl.pad_r} − {topTpl.gap}），
              上衣约 {Math.round(topTpl.avail * 0.6)} 宽、裤子约 {Math.round(topTpl.avail * 0.4)} 宽
            </Text>
          )}
        </Space>
      </Space>

      {busy && <div style={{ marginTop: 24, textAlign: 'center' }}><Spin tip="抠图 + 套版中…" /></div>}

      {!!outs.length && (
        <>
          <Divider>成品</Divider>
          <Row gutter={16}>
            {outs.map(o => (
              <Col key={o.tpl} span={24 / Math.max(1, Math.min(3, outs.length))}>
                <Card size="small"
                  title={<Space size={6}>{o.tpl}
                    {o.flat && <Tag color={o.png ? 'blue' : 'default'}>{o.png ? 'PNG' : 'JPG'}</Tag>}
                  </Space>}
                  extra={<a href={withTok(`/api/suit/file?path=${encodeURIComponent(o.jpg || o.psd)}`)}
                    download>下载</a>}>
                  {o.jpg
                    ? <Image src={withTok(`/api/suit/file?path=${encodeURIComponent(o.jpg)}`)}
                        style={{ width: '100%', background: o.png ? '#f0f0f0' : '#fff' }} />
                    : <Alert type="warning" message={o.flat ? '图片未生成' : 'JPG 未生成'} />}
                </Card>
              </Col>
            ))}
          </Row>
          {outdir && <Text type="secondary" style={{ display: 'block', marginTop: 8 }}>输出目录：{outdir}</Text>}
        </>
      )}

      {!!log && (
        <Card size="small" title="执行日志" style={{ marginTop: 16 }}>
          <pre style={{ margin: 0, fontSize: 12, maxHeight: 260, overflow: 'auto' }}>{log}</pre>
        </Card>
      )}
    </div>
  )
}
