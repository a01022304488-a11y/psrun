import React, { useEffect, useState } from 'react'
import {
  Card, Descriptions, Tag, Space, Button, Typography, App as AntApp, Row, Col, Image, Empty, Spin,
  Divider, Alert,
} from 'antd'
import { ArrowLeftOutlined, EditOutlined, ThunderboltOutlined, ReloadOutlined } from '@ant-design/icons'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, withTok } from '../api'

const { Text, Title } = Typography

const STATUS: Record<string, { color: string; text: string }> = {
  new: { color: 'default', text: '未开始' },
  queued: { color: 'processing', text: '排队中' },
  running: { color: 'processing', text: '出图中' },
  done: { color: 'green', text: '已完成' },
  failed: { color: 'red', text: '失败' },
  void: { color: 'default', text: '已删除' },
}

/** 套装需求详情（E274）：看全部登记信息 + 成品预览 + 出整套 / 编辑。 */
export default function SuitDetail() {
  const nav = useNavigate()
  const { message } = AntApp.useApp()
  const [search] = useSearchParams()
  const params = useParams()
  // 2026-12-14：页签按路径记，`?need=` 会被丢掉 → 改成 /suit/detail/:need（search 仅兼容老链接）
  const need = String(params.need || search.get('need') || '')
  const [it, setIt] = useState<any>(null)
  const [outs, setOuts] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)

  const load = () => {
    if (!need) return
    setLoading(true)
    Promise.all([
      api.suitReqDetail(need),
      api.suitReqOutputs(need).catch(() => null),
    ]).then(([d, o]: any[]) => {
      setIt(d?.item || null)
      setOuts(o)
    }).catch((e: any) => message.error('读取失败：' + (e?.message || e)))
      .finally(() => setLoading(false))
  }

  useEffect(load, [need])

  useEffect(() => {
    if (!it) return
    if (it.status !== 'queued' && it.status !== 'running') return
    const t = setInterval(load, 5000)
    return () => clearInterval(t)
  }, [it])

  async function runAll() {
    setBusy(true)
    try {
      await api.suitReqRun(need)
      message.success('已入队，开始出整套')
      load()
    } catch (e: any) {
      message.error('出图失败：' + (e?.message || e))
    } finally { setBusy(false) }
  }

  if (!need) return <Alert type="warning" message="缺少套装编号" style={{ margin: 16 }} />
  if (loading && !it) return <div style={{ padding: 60, textAlign: 'center' }}><Spin tip="读取中…" /></div>
  if (!it) return <Empty description="套装需求不存在" style={{ marginTop: 80 }} />

  const st = STATUS[it.status] || STATUS.new
  const colors = (a: string[]) => ((a || []).join('、') || '—')

  return (
    <div style={{ padding: 16, maxWidth: 1500, margin: '0 auto' }}>
      <Space style={{ marginBottom: 12 }} wrap>
        <Button icon={<ArrowLeftOutlined />} onClick={() => nav('/suit')}>返回清单</Button>
        <Button icon={<EditOutlined />} onClick={() => nav(`/suit/edit/${encodeURIComponent(need)}`)}>
          编辑
        </Button>
        <Button type="primary" icon={<ThunderboltOutlined />} loading={busy} onClick={runAll}>
          出整套
        </Button>
        <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
      </Space>

      <Card size="small"
        title={<Space><Title level={5} style={{ margin: 0 }}>{need}</Title>
          <Tag color={st.color}>{st.text}</Tag></Space>}
        extra={<Text type="secondary" style={{ fontSize: 12 }}>创建：{it.created_at}　{it.created_by || ''}</Text>}>
        <Descriptions bordered size="small" column={2} labelStyle={{ width: 130 }}>
          <Descriptions.Item label="上衣档口 / 款号">
            <Tag color="blue">{it.top_store || '—'}</Tag>{it.top_style || '—'}
          </Descriptions.Item>
          <Descriptions.Item label="裤子档口 / 款号">
            <Tag color="purple">{it.bot_store || '—'}</Tag>{it.bot_style || '—'}
          </Descriptions.Item>
          <Descriptions.Item label="上衣品名 / 颜色">
            {it.top_product_name || '—'}　｜　{colors(it.top_colors)}
            {it.top_all_fleece ? '（全色加绒）' : ''}
          </Descriptions.Item>
          <Descriptions.Item label="裤子品名 / 颜色">
            {it.bot_product_name || '—'}　｜　{colors(it.bot_colors)}
            {it.bot_all_fleece ? '（全色加绒）' : ''}
          </Descriptions.Item>
          <Descriptions.Item label="上衣素材">{it.top_src || '（按档口/款号默认）'}</Descriptions.Item>
          <Descriptions.Item label="裤子素材">{it.bot_src || '（按档口/款号默认）'}</Descriptions.Item>
          <Descriptions.Item label="上衣成分">{it.top_fabric_tag || it.top_fabric_body || '—'}</Descriptions.Item>
          <Descriptions.Item label="裤子成分">{it.bot_fabric_tag || it.bot_fabric_body || '—'}</Descriptions.Item>
          <Descriptions.Item label="主图模板">
            {[it.m1_tpl, it.m2_tpl, it.m3_tpl, it.m4_tpl, it.m5_tpl].map((c, i) => (
              <Tag key={i}>{i + 1}：{c || '原图'}</Tag>
            ))}
          </Descriptions.Item>
          <Descriptions.Item label="视频图模板">
            <Tag>2：{it.v2tpl || '默认'}</Tag>
            <Tag>3：{it.v3tpl || '默认'}</Tag>
            <Tag>4：{it.v4tpl || '拼图'}</Tag>
            <Tag>5：{it.v5tpl || '默认'}</Tag>
          </Descriptions.Item>
          <Descriptions.Item label="尺寸">{it.size || '—'}</Descriptions.Item>
          <Descriptions.Item label="火焰">
            主图 {it.flame || '无'}　｜　SKU {it.sku_flame || '5'}
          </Descriptions.Item>
          <Descriptions.Item label="备注" span={2}>{it.note || '—'}</Descriptions.Item>
        </Descriptions>
      </Card>

      <Divider orientation="left" style={{ marginTop: 20 }}>成品</Divider>
      {!outs?.items?.length
        ? <Empty description="还没有成品，点上方「出整套」" />
        : (
          <>
            <Text type="secondary" style={{ fontSize: 12 }}>
              输出目录：{outs.outdir}　共 {outs.items.length} 张
            </Text>
            {["根目录", "SKU", "SKU_加绒"].map(g => {
              const list = (outs.items || []).filter((x: any) => x.group === g)
              if (!list.length) return null
              return (
                <div key={g} style={{ marginTop: 12 }}>
                  <Text strong>{g}（{list.length}）</Text>
                  <Row gutter={8} style={{ marginTop: 8 }}>
                    {list.map((x: any) => (
                      <Col key={x.path} span={4} style={{ marginBottom: 10 }}>
                        <a href={withTok(`/api/suit/file?path=${encodeURIComponent(x.path)}`)}
                          target="_blank" title={x.name}>
                          {/* 列表里用小图（服务端缓存），点开看原图 */}
                          <Image src={api.suitThumb(need, g, x.name, 320)}
                            preview={{ src: withTok(`/api/suit/file?path=${encodeURIComponent(x.path)}`) }}
                            height={110} width="100%"
                            style={{ objectFit: 'contain', background: '#fafafa' }} />
                        </a>
                        <div style={{ fontSize: 11, color: '#888', marginTop: 2 }}>{x.name}</div>
                      </Col>
                    ))}
                  </Row>
                </div>
              )
            })}
          </>
        )}
    </div>
  )
}
