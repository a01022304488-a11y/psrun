import React, { useEffect, useMemo, useState } from 'react'
import {
  Card, Tag, Button, Space, Row, Col, Statistic, Typography, Input, Tabs,
  Select, Empty, Spin, Modal, Tooltip, Alert, App as AntApp
} from 'antd'
import { ReloadOutlined, FolderOpenOutlined } from '@ant-design/icons'
import { api, MasterItem, MasterLibrary } from '../api'

const { Text, Paragraph } = Typography
const RATIOS = ['1比1', '3比4', '2比3']

const SPEC_META: Record<string, { color: string; label: string }> = {
  ok: { color: '#52c41a', label: '几何 spec 已抽取且为最新' },
  stale: { color: '#faad14', label: '几何 spec 已过期，需重抽' },
  missing: { color: '#bfbfbf', label: '几何 spec 未抽取（首次出图会自动抽）' },
}

type Filter = 'all' | 'incomplete' | 'spec_missing' | 'spec_stale' | 'no_thumb'

interface Preview {
  cls: string
  name: string
  label: string
  meta?: MasterItem
}

export default function Templates() {
  const { message } = AntApp.useApp()
  const [lib, setLib] = useState<MasterLibrary | null>(null)
  const [cls, setCls] = useState('主图1')
  const [loading, setLoading] = useState(true)
  const [kw, setKw] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [preview, setPreview] = useState<Preview | null>(null)

  const load = async (target = cls) => {
    setLoading(true)
    try {
      const r = await api.mastersLibrary(target)
      setLib(r)
      if (r.cls !== target) setCls(r.cls)
    } catch (e: any) {
      message.error('读取母版库失败：' + (e.message || e))
    } finally { setLoading(false) }
  }

  useEffect(() => { load(cls) /* eslint-disable-next-line */ }, [cls])

  const items = lib?.items || []
  // 2026-11-22：上衣模板/主图1 这种二层分类也按「成套三比例」展示
  const isMain = /(^|\/)主图1$/.test(lib?.cls || '')

  const shown = useMemo(() => {
    let arr = items
    if (kw.trim()) {
      const k = kw.trim().toLowerCase()
      arr = arr.filter(x => x.name.toLowerCase().includes(k))
    }
    if (filter === 'spec_missing') arr = arr.filter(x => x.spec === 'missing')
    if (filter === 'spec_stale') arr = arr.filter(x => x.spec === 'stale')
    if (filter === 'no_thumb') arr = arr.filter(x => !x.has_thumb)
    return arr
  }, [items, kw, filter])

  // 主图1 按编号聚合成「套」，其它图类按单个文件平铺
  const sets = useMemo(() => {
    if (!isMain) return []
    const map: Record<string, MasterItem[]> = {}
    shown.forEach(x => { (map[x.code] = map[x.code] || []).push(x) })
    return Object.keys(map)
      .sort((a, b) => parseInt(a.replace(/\D/g, '')) - parseInt(b.replace(/\D/g, '')))
      .map(code => ({ code, list: map[code] }))
  }, [shown, isMain])

  const incompleteSets = useMemo(() => {
    if (!isMain) return 0
    const map: Record<string, number> = {}
    items.forEach(x => { map[x.code] = (map[x.code] || 0) + 1 })
    return Object.values(map).filter(n => n < 3).length
  }, [items, isMain])

  const finalSets = filter === 'incomplete' ? sets.filter(s => s.list.length < 3) : sets
  const thumbUrl = (name: string, size = 360) => api.masterThumb(lib?.cls || cls, name, size)

  const sync = lib?.sync
  const syncOk = !!sync?.same

  const specDot = (s: string) => (
    <Tooltip title={SPEC_META[s]?.label}>
      <span style={{
        display: 'inline-block', width: 8, height: 8, borderRadius: 4,
        background: SPEC_META[s]?.color || '#bfbfbf'
      }} />
    </Tooltip>
  )

  const thumbBox = (it: MasterItem, ratioLabel: string) => (
    <div key={it.name} style={{ cursor: it.has_thumb ? 'zoom-in' : 'default' }}
      onClick={() => it.has_thumb && setPreview({
        cls: lib?.cls || cls, name: it.name,
        label: it.name + (ratioLabel ? ' · ' + ratioLabel : ''), meta: it
      })}>
      <div style={{
        position: 'relative', aspectRatio: '1 / 1', background: '#fafafa',
        border: '1px solid #f0f0f0', borderRadius: 4, overflow: 'hidden'
      }}>
        {it.has_thumb ? (
          <img src={thumbUrl(it.name)} alt={it.name} loading="lazy"
            style={{ width: '100%', height: '100%', objectFit: 'contain', display: 'block' }} />
        ) : (
          <div style={{
            height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center',
            color: '#bfbfbf', fontSize: 12
          }}>无缩略图</div>
        )}
        <div style={{ position: 'absolute', top: 4, right: 4 }}>{specDot(it.spec)}</div>
      </div>
      <div style={{ fontSize: 11, textAlign: 'center', color: '#8c8c8c', marginTop: 3 }}>
        {ratioLabel || it.mb + ' MB'}
      </div>
    </div>
  )

  return (
    <>
      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        <Col span={6}><Card><Statistic title="母版 PSD" value={lib?.summary.psd ?? 0} suffix="个" /></Card></Col>
        <Col span={6}><Card><Statistic title="主图模板套数" value={lib?.summary.sets ?? 0} suffix="套" /></Card></Col>
        <Col span={6}>
          <Card><Statistic title="三比例齐全" value={lib?.summary.full ?? 0} suffix="套"
            valueStyle={{ color: incompleteSets === 0 ? '#3f8600' : '#cf1322' }} /></Card>
        </Col>
        <Col span={6}>
          <Card><Statistic title="G ↔ D 副本" value={syncOk ? '一致' : '有差异'}
            valueStyle={{ fontSize: 24, color: syncOk ? '#3f8600' : '#cf1322' }} /></Card>
        </Col>
      </Row>

      <Card size="small" style={{ marginBottom: 12 }}
        title={<Space size={8}><FolderOpenOutlined /><Text>母版库预览</Text>
          <Tag color={lib?.root_source === 'source' ? 'blue' : 'orange'}>
            {lib?.root_source === 'source' ? '源库（paths.masters_source）' : '源库不可达 · 已退回引擎副本'}
          </Tag>
        </Space>}
        extra={<Space size={8}>
          <Text type="secondary" style={{ fontSize: 12 }}>
            {sync ? '比对 ' + sync.checked_at + ' · 源库 ' + sync.g_count + ' / 引擎 ' + sync.d_count : '—'}
          </Text>
          <Button size="small" icon={<ReloadOutlined />} onClick={() => load()}>重新扫描</Button>
        </Space>}>
        <Paragraph copyable={{ text: lib?.root }} style={{ marginBottom: 4, fontFamily: 'monospace', fontSize: 12 }}>
          {lib?.root || '—'}
        </Paragraph>
        <Text type="secondary" style={{ fontSize: 12, fontFamily: 'monospace' }}>
          引擎读取 → {lib?.engine_root || '—'}
        </Text>
        {sync && !sync.same && (
          <Alert style={{ marginTop: 10 }} type="warning" showIcon
            message="源库与引擎副本不一致，出图用的是引擎副本（paths.masters）"
            description={'仅源库有 ' + sync.only_g + ' · 仅引擎有 ' + sync.only_d +
              ' · 大小不同 ' + sync.size_diff + ' · 源库更新 ' + sync.newer_g} />
        )}
        {lib && !lib.root_exists && (
          <Alert style={{ marginTop: 10 }} type="error" showIcon message="母版库路径不可达" />
        )}
      </Card>

      <Card
        title={
          <Tabs activeKey={lib?.cls || cls} onChange={setCls} size="small"
            style={{ marginBottom: -16 }}
            items={(lib?.categories || []).map(c => ({
              key: c.name,
              label: c.name + ' ' + c.psd,
            }))} />
        }
        extra={
          <Space size={8}>
            <Select size="small" value={filter} onChange={v => setFilter(v as Filter)} style={{ width: 150 }}
              options={[
                { value: 'all', label: '全部' },
                ...(isMain ? [{ value: 'incomplete', label: '缺比例 ' + incompleteSets }] : []),
                { value: 'spec_missing', label: 'spec 未抽取' },
                { value: 'spec_stale', label: 'spec 已过期' },
                { value: 'no_thumb', label: '缺缩略图' },
              ]} />
            <Input.Search size="small" allowClear placeholder="搜编号，如 M35" style={{ width: 170 }}
              value={kw} onChange={e => setKw(e.target.value)} />
          </Space>
        }
        styles={{ body: { padding: 16 } }}>
        <Spin spinning={loading}>
          {isMain ? (
            finalSets.length === 0 ? <Empty description="没有匹配的模板" /> : (
              <div style={{
                display: 'grid', gap: 12,
                gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))'
              }}>
                {finalSets.map(s => {
                  const byRatio: Record<string, MasterItem> = {}
                  s.list.forEach(x => { if (x.ratio) byRatio[x.ratio] = x })
                  const miss = RATIOS.filter(r => !byRatio[r])
                  return (
                    <div key={s.code} style={{
                      border: '1px solid #f0f0f0', borderRadius: 6, padding: 10, background: '#fff'
                    }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <Text strong style={{ fontFamily: 'monospace', fontSize: 14 }}>{s.code}</Text>
                        {miss.length === 0
                          ? <Tag color="success" style={{ marginRight: 0 }}>三比例齐</Tag>
                          : <Tag color="warning" style={{ marginRight: 0 }}>缺 {miss.join(' ')}</Tag>}
                      </div>
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 6, marginTop: 8 }}>
                        {RATIOS.map(r => byRatio[r]
                          ? thumbBox(byRatio[r], r)
                          : (
                            <div key={r}>
                              <div style={{
                                aspectRatio: '1 / 1', border: '1px dashed #ffccc7', borderRadius: 4,
                                background: '#fff1f0', display: 'flex', alignItems: 'center',
                                justifyContent: 'center', color: '#ff7875', fontSize: 12
                              }}>缺</div>
                              <div style={{ fontSize: 11, textAlign: 'center', color: '#bfbfbf', marginTop: 3 }}>{r}</div>
                            </div>
                          )
                        )}
                      </div>
                      <div style={{ marginTop: 6, fontSize: 11, color: '#8c8c8c', textAlign: 'right' }}>
                        {s.list[0]?.mtime}
                      </div>
                    </div>
                  )
                })}
              </div>
            )
          ) : (
            shown.length === 0 ? <Empty description="没有匹配的模板" /> : (
              <div style={{
                display: 'grid', gap: 12,
                gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))'
              }}>
                {shown.map(it => (
                  <div key={it.name} style={{
                    border: '1px solid #f0f0f0', borderRadius: 6, padding: 8, background: '#fff'
                  }}>
                    {thumbBox(it, '')}
                    <div style={{ marginTop: 4, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <Text style={{ fontFamily: 'monospace', fontSize: 12 }} ellipsis>{it.name}</Text>
                      {specDot(it.spec)}
                    </div>
                  </div>
                ))}
              </div>
            )
          )}
          <div style={{ marginTop: 12, fontSize: 12, color: '#8c8c8c' }}>
            共 {isMain ? finalSets.length + ' 套' : shown.length + ' 个'} ·
            绿点 = spec 最新，橙点 = spec 过期，灰点 = 未抽取 ·
            扫描于 {lib?.generated_at || '—'}
          </div>
        </Spin>
      </Card>

      <Modal open={!!preview} footer={null} width={720}
        title={<Space>
          <Text strong style={{ fontFamily: 'monospace' }}>{preview?.label}</Text>
          {preview?.meta && <Tag>{preview.meta.mb} MB</Tag>}
          {preview?.meta && <Tag>{preview.meta.mtime}</Tag>}
          {preview?.meta && (
            <Tag color={preview.meta.spec === 'ok' ? 'green' : preview.meta.spec === 'stale' ? 'orange' : 'default'}>
              spec {preview.meta.spec}
            </Tag>
          )}
        </Space>}
        onCancel={() => setPreview(null)}>
        {preview && (
          <div style={{ textAlign: 'center', background: '#fafafa' }}>
            <img src={thumbUrl(preview.name, 1200)} alt={preview.name}
              style={{ maxWidth: '100%', maxHeight: '70vh', objectFit: 'contain' }} />
          </div>
        )}
      </Modal>
    </>
  )
}
