import React, { useEffect, useMemo, useState } from 'react'
import {
  Card, Row, Col, Button, Space, Select, Input, Typography, Alert, Empty,
  App as AntApp, Image, Segmented, Tag, Upload, Divider,
} from 'antd'
import { InboxOutlined, ThunderboltOutlined, ReloadOutlined } from '@ant-design/icons'
import { api, withTok } from '../api'
import { FlameSelect, SkuFlameSelect } from './Requirements'

const { Text } = Typography

const RATIOS = ['1:1', '3:4', '2:3']

/** 单张出图：一张素材 + 一个模板 + 一个比例 → 出一张（JPG+PSD），不动整套 */
export default function SingleShot() {
  const { message } = AntApp.useApp()
  const [img, setImg] = useState('')
  const [imgName, setImgName] = useState('')
  const [master, setMaster] = useState<string | undefined>()
  const [ratio, setRatio] = useState('1:1')
  const [title, setTitle] = useState('')
  const [sub, setSub] = useState('')
  const [name, setName] = useState('单张')
  // 2026-12-10 厅长：单张出图也能加火球（主图 + SKU 火焰组件，带预览图）
  const [flame, setFlame] = useState('')
  const [skuFlame, setSkuFlame] = useState('')
  // 2026-12-10 厅长：模板选 SKU 时 = 出单张 SKU 图（颜色名/数量/权益文案可编辑）
  const [skuColor, setSkuColor] = useState('')
  const [skuQty, setSkuQty] = useState('1件')
  const [skuBenefit, setSkuBenefit] = useState('')
  const [tpls, setTpls] = useState<{ value: string; label: string }[]>([])
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<{ jpg: string; log: string } | null>(null)
  // 2026-12-10 厅长：成品图加火球模式
  const [mode, setMode] = useState<'shot' | 'flame'>('shot')
  const [flameTpls, setFlameTpls] = useState<{ value: string; label: string }[]>([])
  const [afMaster, setAfMaster] = useState<string | undefined>()
  const [afFlame, setAfFlame] = useState('')   // 未选模板时留空，避免火焰下拉显示断图
  const [afFit, setAfFit] = useState('cover')
  const [afName, setAfName] = useState('加火球')
  const [afBusy, setAfBusy] = useState(false)
  const [afResult, setAfResult] = useState<{ jpg: string; psd: string; log: string } | null>(null)

  const addFlame = async () => {
    if (!img) { message.warning('先上传成品图'); return }
    if (!afMaster) { message.warning('先选模板（决定火焰位置）'); return }
    if (!afFlame) { message.warning('先选火焰套数'); return }
    setAfBusy(true)
    const key = 'addflame'
    try {
      message.loading({ content: '正在加火球…', key, duration: 0 })
      const r = await api.singleAddFlame({
        img, master: afMaster, flame: afFlame, fit: afFit, name: afName,
      })
      message.destroy(key)
      if (r.ok) {
        message.success('加好了')
        setAfResult({ jpg: r.jpg, psd: r.psd, log: r.log })
      } else {
        message.error(r.error || '失败')
        setAfResult({ jpg: '', psd: '', log: r.log })
      }
    } catch (e: any) {
      message.destroy(key)
      message.error('失败：' + (e.message || e))
    } finally {
      setAfBusy(false)
    }
  }

  // 2026-12-10 厅长（模板下拉「暂无数据」）：原来 catch 是空的 —— 请求一失败
  //（服务刚重启、冷启动慢、45s 超时）下拉就永久空着，还不告诉人为什么。
  // 现在失败要留错误、给「重新读取」按钮，且两个下拉各自独立报错。
  const [tplErr, setTplErr] = useState('')
  const [afTplErr, setAfTplErr] = useState('')

  const loadTpls = () => {
    setTplErr('')
    api.templateOptions().then(o => {
      setTpls((o.masters || []).map((m: any) => ({
        value: m.code, label: `${m.code}${m.full ? '' : '（缺比例）'}`,
      })))
    }).catch((e: any) => setTplErr(String(e?.message || e || '读取失败')))
  }

  const loadFlameTpls = () => {
    setAfTplErr('')
    api.mastersWithFlames().then(r => setFlameTpls((r.items || []).map(m => ({
      value: m.code,
      label: (m.code === 'SKU')
        ? `SKU（SKU 图模板 · ${m.flames} 套火焰）`
        : `${m.code}（${m.flames} 套火焰）`,
    })))).catch((e: any) => setAfTplErr(String(e?.message || e || '读取失败')))
  }

  useEffect(() => { loadTpls(); loadFlameTpls() }, [])

  const doUpload = async (file: File) => {
    try {
      const r = await api.singleUpload(file)
      setImg(r.path); setImgName(r.name || file.name)
      const base = String(r.name || file.name).replace(/\.[^.]+$/, '')
      setName(base || '单张')
      message.success('素材已就绪')
    } catch (e: any) {
      message.error('上传失败：' + (e.message || e))
    }
    return false
  }

  const shoot = async () => {
    if (!img) { message.warning('先选一张素材'); return }
    if (!master) { message.warning('选一个模板'); return }
    setBusy(true); setResult(null)
    const key = 'single'
    message.loading({ content: '已入队，排队中…', key, duration: 0 })
    try {
      const isSku = String(master || '').toUpperCase() === 'SKU'
      const r = await api.singleShot({
        img, master, ratio: isSku ? '1:1' : ratio, title, sub, name,
        flame: flame === '否' ? '否' : flame,
        sku_flame: isSku ? '' : skuFlame,
        sku_color: isSku ? skuColor : undefined,
        sku_qty: isSku ? skuQty : undefined,
        sku_benefit: isSku ? skuBenefit : undefined,
      })
      // 真排队：等 worker 跑完（和整套共用一个 PS）
      let st: any = null
      for (let i = 0; i < 240; i++) {              // 最多等 8 分钟
        await new Promise(res => setTimeout(res, 2000))
        st = await api.run(r.runId).catch(() => null)
        if (!st) continue
        if (st.status === 'queued') {
          message.loading({ content: `排队中（第 ${r.position || 1} 位）…`, key, duration: 0 })
        } else if (st.status === 'running') {
          message.loading({ content: '正在出图…', key, duration: 0 })
        } else break
      }
      message.destroy(key)
      if (st?.status === 'ok') {
        message.success('出好了')
        setResult({ jpg: r.jpg, log: st.log || '' })
      } else {
        message.error('出图失败，看日志')
        setResult({ jpg: '', log: (st?.error ? st.error + '\n' : '') + (st?.log || '') })
      }
    } catch (e: any) {
      message.destroy(key)
      message.error('失败：' + (e.message || e))
    } finally { setBusy(false) }
  }

  const tplCount = useMemo(() => tpls.length, [tpls])
  // 2026-12-10 厅长（为什么加火球的裤子模板少几个）：按系列分开数，一眼看清差在哪
  const flameCount = useMemo(() => ({
    m: flameTpls.filter(t => String(t.value).startsWith('M')).length,
    s: flameTpls.filter(t => String(t.value).startsWith('S')).length,
  }), [flameTpls])

  return (
    <div style={{ maxWidth: 1080, margin: '0 auto' }}>
      <Card size="small" title={<Space><Text>单张出图</Text>
        <Tag color="blue">只出一张</Tag>
        <Text type="secondary" style={{ fontSize: 12 }}>不建需求、不动已有成品；JPG + PSD 都出</Text>
      </Space>} extra={
        <Segmented value={mode} onChange={v => setMode(v as any)}
          options={[
            { label: '素材套模板出图', value: 'shot' },
            { label: '成品图加火球', value: 'flame' },
          ]} />
      } style={{ marginBottom: 12 }}>
        <Row gutter={16}>
          <Col span={9}>
            {/* 2026-12-10 厅长：拖进图片后**就在这个框里**显示图片，
                点击/拖入即可换图（原来只在框下面挂一张 120px 小图，框里还是提示文字）。 */}
            <Upload.Dragger accept=".jpg,.jpeg,.png,.webp" showUploadList={false}
              beforeUpload={doUpload}
              style={{ padding: img ? 0 : '8px 0', minHeight: 320,
                       background: img ? '#fff' : undefined }}>
              {img ? (
                <div style={{ padding: 8 }}>
                  <img src={withTok(`/api/single/file?path=${encodeURIComponent(img)}`)} alt={imgName}
                    style={{
                      width: '100%', maxHeight: 420, objectFit: 'contain',
                      display: 'block', borderRadius: 6,
                    }} />
                  <div style={{ marginTop: 6, fontSize: 12, color: '#8c8c8c' }}>
                    {imgName} · 点击或再拖一张即可换图
                  </div>
                </div>
              ) : (
                <>
                  <p className="ant-upload-drag-icon"><InboxOutlined /></p>
                  <p style={{ margin: 0 }}>拖一张图进来，或点击选择</p>
                  <p style={{ margin: 0, color: '#8c8c8c', fontSize: 12 }}>jpg / png / webp，一次一张</p>
                </>
              )}
            </Upload.Dragger>
          </Col>

          <Col span={15}>
            {mode === 'flame' ? (
            <Space direction="vertical" style={{ width: '100%' }} size={10}>
              <Alert type="info" showIcon
                message="上传的已经是成品图（带文案/版式/色卡）"
                description="只做一件事：按所选模板的火焰位置，在成品图上加一套火焰组件。成品图等比铺满母版画布，不裁不缩；出 JPG + PSD。" />
              <div>
                <Space size={6}>
                  <Text style={{ fontSize: 12 }}>模板（决定火焰位置与样式，只列有火焰组的）</Text>
                  <a style={{ fontSize: 12 }} onClick={loadFlameTpls}>重新读取</a>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    裤子 {flameCount.m} · 上衣 {flameCount.s}（只列有火焰组的）
                  </Text>
                </Space>
                <Select showSearch style={{ width: '100%', marginTop: 4 }} value={afMaster}
                  onChange={v => { setAfMaster(v); setAfFlame('1'); setAfResult(null) }}
                  options={flameTpls} placeholder="选模板，如 S17"
                  notFoundContent={afTplErr
                    ? <Text type="danger" style={{ fontSize: 12 }}>
                        读取失败：{afTplErr.slice(0, 80)}（点上面「重新读取」）
                      </Text>
                    : <Text type="secondary" style={{ fontSize: 12 }}>没有可用的模板</Text>}
                  filterOption={(input, o) => String(o?.value || '').toLowerCase().includes(input.toLowerCase())} />
              </div>
              <div>
                <Text style={{ fontSize: 12 }}>火焰组件（第几套）</Text>
                <div style={{ marginTop: 4 }}>
                  {afMaster ? (
                    <FlameSelect master={afMaster} width="100%" value={afFlame}
                      onChange={setAfFlame} />
                  ) : (
                    <Select disabled style={{ width: '100%' }}
                      placeholder="先选上面的模板，火焰套数会跟着出来" options={[]} />
                  )}
                </div>
              </div>
              <div>
                <Text style={{ fontSize: 12 }}>画布适配（成品图与母版画布比例不同时）</Text>
                <div style={{ marginTop: 4 }}>
                  <Segmented value={afFit} onChange={v => setAfFit(String(v))}
                    options={[
                      { label: '铺满（等比裁切）', value: 'cover' },
                      { label: '留白（完整显示）', value: 'contain' },
                    ]} />
                </div>
              </div>
              <div>
                <Text style={{ fontSize: 12 }}>输出文件名</Text>
                <Input style={{ marginTop: 4 }} value={afName} onChange={e => setAfName(e.target.value)} />
              </div>
              <Space>
                <Button type="primary" icon={<ThunderboltOutlined />} loading={afBusy} onClick={addFlame}>
                  加火球
                </Button>
                <Button icon={<ReloadOutlined />}
                  onClick={() => { setImg(''); setAfResult(null) }}>清空</Button>
              </Space>
            </Space>
            ) : (
            <Space direction="vertical" style={{ width: '100%' }} size={10}>
              <div>
                <Space size={6}>
                  <Text style={{ fontSize: 12 }}>模板（{tplCount} 个可用）</Text>
                  <a style={{ fontSize: 12 }} onClick={loadTpls}>重新读取</a>
                </Space>
                <Select showSearch style={{ width: '100%', marginTop: 4 }} value={master}
                  onChange={v => { setMaster(v); setFlame('') }}
                  options={[{ value: 'SKU', label: 'SKU（SKU 图模板 · 出单张 SKU 图）' }, ...tpls]}
                  placeholder="选模板，如 M40"
                  notFoundContent={tplErr
                    ? <Text type="danger" style={{ fontSize: 12 }}>
                        读取失败：{tplErr.slice(0, 80)}（点上面「重新读取」）
                      </Text>
                    : <Text type="secondary" style={{ fontSize: 12 }}>没有可用的模板</Text>}
                  filterOption={(input, o) => String(o?.value || '').toLowerCase().includes(input.toLowerCase())} />
              </div>
              {String(master || '').toUpperCase() === 'SKU' ? (
                <>
                  <div>
                    <Text style={{ fontSize: 12 }}>
                      火焰组件（加绒组件）—— 选「不加」= 常规 SKU，选 1/5 = 加绒 SKU
                    </Text>
                    <div style={{ marginTop: 4 }}>
                      <FlameSelect master="SKU" width="100%" value={flame} onChange={setFlame} />
                    </div>
                  </div>
                  <Row gutter={8}>
                    <Col span={12}>
                      <Text style={{ fontSize: 12 }}>颜色名称（留空=母版原文）</Text>
                      <Input style={{ marginTop: 4 }} value={skuColor}
                        onChange={e => setSkuColor(e.target.value)} placeholder="如 黑色加绒" />
                    </Col>
                    <Col span={12}>
                      <Text style={{ fontSize: 12 }}>数量</Text>
                      <Input style={{ marginTop: 4 }} value={skuQty}
                        onChange={e => setSkuQty(e.target.value)} placeholder="1件" />
                    </Col>
                  </Row>
                  <div>
                    <Text style={{ fontSize: 12 }}>权益文案（留空=母版原文）</Text>
                    <Input style={{ marginTop: 4 }} value={skuBenefit}
                      onChange={e => setSkuBenefit(e.target.value)}
                      placeholder="收藏加购即可获得闪电发货权益" />
                  </div>
                  <Text type="secondary" style={{ fontSize: 12 }}>画布固定 800×800（SKU 模板规格）</Text>
                </>
              ) : (
                <>
                  <div>
                    <Text style={{ fontSize: 12 }}>主图火焰组件（火球）</Text>
                    <div style={{ marginTop: 4 }}>
                      <FlameSelect master={master} width="100%" value={flame} onChange={setFlame} />
                    </div>
                  </div>
                  <div>
                    <Text style={{ fontSize: 12 }}>SKU 火焰组件</Text>
                    <div style={{ marginTop: 4 }}>
                      <SkuFlameSelect width="100%" value={skuFlame} onChange={setSkuFlame} />
                    </div>
                  </div>
                  <div>
                    <Text style={{ fontSize: 12 }}>比例</Text>
                    <div style={{ marginTop: 4 }}>
                      <Segmented value={ratio} onChange={v => setRatio(String(v))}
                        options={RATIOS.map(r => ({ label: r, value: r }))} />
                    </div>
                  </div>
                  <Row gutter={8}>
                    <Col span={12}>
                      <Text style={{ fontSize: 12 }}>主文案（留空=母版原文）</Text>
                      <Input style={{ marginTop: 4 }} value={title} onChange={e => setTitle(e.target.value)} />
                    </Col>
                    <Col span={12}>
                      <Text style={{ fontSize: 12 }}>副文案</Text>
                      <Input style={{ marginTop: 4 }} value={sub} onChange={e => setSub(e.target.value)} />
                    </Col>
                  </Row>
                </>
              )}
              <div>
                <Text style={{ fontSize: 12 }}>输出文件名</Text>
                <Input style={{ marginTop: 4 }} value={name} onChange={e => setName(e.target.value)} />
              </div>
              <Space>
                <Button type="primary" icon={<ThunderboltOutlined />} loading={busy} onClick={shoot}>
                  出这一张
                </Button>
                <Button icon={<ReloadOutlined />} onClick={() => { setImg(''); setResult(null); setTitle(''); setSub('') }}>
                  清空
                </Button>
              </Space>
            </Space>
            )}
          </Col>
        </Row>
      </Card>

      {afResult && (
        <Card size="small" title={afResult.jpg ? '加火球结果（确认无误后下载）' : '加火球失败'}>
          {afResult.jpg ? (
            <Space align="start" size={16} wrap>
              <Image src={withTok(`/api/single/file?path=${encodeURIComponent(afResult.jpg)}`)} width={420} />
              <Space direction="vertical">
                <Text type="secondary" style={{ fontSize: 12 }}>{afResult.jpg}</Text>
                <a href={withTok(`/api/single/file?path=${encodeURIComponent(afResult.jpg)}`)} download>
                  <Button>下载 JPG</Button>
                </a>
                <a href={withTok(`/api/single/file?path=${encodeURIComponent(afResult.psd)}`)} download>
                  <Button>下载 PSD</Button>
                </a>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  火焰位置不对？换模板或换套数重来。
                </Text>
              </Space>
            </Space>
          ) : (
            <pre style={{ maxHeight: 260, overflow: 'auto', fontSize: 12, whiteSpace: 'pre-wrap' }}>
              {afResult.log}
            </pre>
          )}
        </Card>
      )}

      {result && (
        <Card size="small" title={result.jpg ? '出图结果' : '出图失败'}>
          {result.jpg ? (
            <Space align="start" size={16}>
              <Image src={withTok(`/api/single/file?path=${encodeURIComponent(result.jpg)}`)} width={260}
                style={{ borderRadius: 8 }} />
              <div>
                <Text code copyable={{ text: result.jpg }}>{result.jpg}</Text>
                <div style={{ marginTop: 8 }}>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    同目录下还有一份 PSD（同名），要改字/改图直接开 PSD。
                  </Text>
                </div>
              </div>
            </Space>
          ) : (
            <>
              <Alert type="error" showIcon message="没出成功" style={{ marginBottom: 8 }} />
              <pre style={{ maxHeight: 260, overflow: 'auto', fontSize: 12 }}>{result.log}</pre>
            </>
          )}
        </Card>
      )}

      {!result && (
        <Card size="small">
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={
            <span style={{ fontSize: 12, color: '#8c8c8c' }}>
              出图后会显示在这里。单张走的是和整套一样的模板与位移口径，只是不建需求、不动别人。
            </span>} />
        </Card>
      )}
    </div>
  )
}
