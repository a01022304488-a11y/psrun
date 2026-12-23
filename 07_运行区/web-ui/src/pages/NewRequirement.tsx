import React, { useEffect, useState } from 'react'
import {
  Card, Form, Input, Select, Checkbox, Switch, Alert, Space, Button, Typography, Radio, Modal,
  App as AntApp
} from 'antd'
import { PlusOutlined } from '@ant-design/icons'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api, ProductName } from '../api'
import TitleSlots from '../components/TitleSlots'
import TplSelect from '../components/TplSelect'
import SlotEditor, { Slots } from '../components/SlotEditor'
import ImageSlotsUploader, { NewUploadMap } from '../components/ImageSlotsUploader'
import MaterialZones from '../components/MaterialZones'
import { FlameSelect, SkuFlameSelect, applySlots, slotsFromReq, PRODUCT_STD, SAFETY_CLASS, safetyClassFor } from './Requirements'

const { Text } = Typography

/** 视频图3 的固定卡片模板：留空兜底走它们，缩略图取「视频图3」目录 */
const V3_CARDS = ['M01', 'M02', 'M03', 'S01', 'S02']

/** 2026-12-02 厅长：新建需求改成独立页面（原来是 900px 弹窗，字段多、要滚动）。
 *  表单内容与弹窗时期完全一致，只是外壳从 Modal 换成页面；
 *  提交成功后回列表页。 */
export default function NewRequirement() {
  const nav = useNavigate()
  const [search] = useSearchParams()
  const fromNeed = search.get('from') || ''
  const { message } = AntApp.useApp()
  const [form] = Form.useForm()
  const [newSlots, setNewSlots] = useState<Slots>({})
  // 2026-12-23：小图上传（新建模式先传 staging，创建时按图位落盘）
  const [uploadsNew, setUploadsNew] = useState<NewUploadMap>({})
  // 2026-12-03 厅长：视频图2–5 跟随开关（勾了才用主图N 的模板）
  const [newFollow, setNewFollow] = useState<number[]>([])
  // 2026-12-10 厅长：自定义品名（品名/执行标准/安全类别），存后端，只加不删
  const [customNames, setCustomNames] = useState<ProductName[]>([])
  const [addOpen, setAddOpen] = useState(false)
  const [addForm] = Form.useForm()
  const [adding, setAdding] = useState(false)
  const [storeOpts, setStoreOpts] = useState<{ value: string; label: string }[]>([])
  // 内置 12 个 + 自定义（只加不删）；自定义优先
  const allPnames = [...Object.keys(PRODUCT_STD), ...customNames.map(c => c.name)]
  const stdOf = (p?: string) =>
    customNames.find(c => c.name === p)?.execStd || PRODUCT_STD[String(p || '')] || ''
  const safetyOf = (p?: string) =>
    customNames.find(c => c.name === p)?.safetyClass || safetyClassFor(p)
  const [tplOpts, setTplOpts] = useState<{ value: string; label: string }[]>([])
  const [tplErr, setTplErr] = useState('')
  const [saving, setSaving] = useState(false)

  const wMaster = Form.useWatch('master', form)
  const wTitle = Form.useWatch('copy_title', form)
  const wPname = Form.useWatch('product_name', form)
  const wV2 = Form.useWatch('v2tpl', form)
  // 2026-12-03：视频图3-5 各自的模板与标题文案
  const wV3 = Form.useWatch('v3tpl', form)
  const wV3Copy = Form.useWatch('copy_v3', form)
  const wV4 = Form.useWatch('v4tpl', form)
  const wV4Copy = Form.useWatch('copy_v4', form)
  const wV5 = Form.useWatch('v5tpl', form)
  const wV5Copy = Form.useWatch('copy_v5', form)
  const wV2Copy = Form.useWatch('copy_v2', form)
  const newMaster = String(wMaster || '')
  const wColors = Form.useWatch('colors', form)

  // 2026-12-10 厅长：拉自定义品名
  useEffect(() => {
    api.productNames().then(setCustomNames).catch(() => undefined)
  }, [])

  useEffect(() => {
    api.stores().then(rs => setStoreOpts(rs.map(r => ({
      value: r.name,
      label: r.code && r.code !== r.name ? `${r.name}（${r.code}）` : r.name,
    })))).catch(() => undefined)
    loadTpls()
  }, [])

  // 2026-12-10 厅长：模板下拉读取失败要显示「读取失败，点重试」，不许静默成「暂无数据」
  function loadTpls() {
    setTplErr('')
    api.templateOptions().then(o => {
      setTplOpts((o.masters || []).map((m: any) => ({
        value: m.code,
        label: `${m.code}${String(m.code).toUpperCase().startsWith('S') ? '（上衣）' : ''}`
          + `${m.full ? '' : '（缺比例）'}`,
      })))
      if ((o as any).stale) {
        setTplErr(`共享盘暂不可达，用的是 ${(o as any).cached_at || '上次'} 的缓存`)
      }
    }).catch((e: any) => setTplErr(String(e?.message || e || '读取失败')))
  }

  // 从「复制需求」进来：把来源那单的字段与主图2–5 槽位带过来（需求编号仍自动生成）
  useEffect(() => {
    if (!fromNeed) return
    api.req(fromNeed).then((r: any) => {
      form.setFieldsValue({
        ...r,
        colors: r.colors || [],
        all_fleece: !!r.all_fleece,
        sku_pair: !!r.sku_pair,
        force_tpl: !!r.force_tpl,
        master: r.m1_tpl || r.master || '',
      })
      setNewSlots(slotsFromReq(r))
      setNewFollow(String(r.v_follow || '').split(/[,，\s]+/)
        .map(x => parseInt(x, 10)).filter(n => n >= 2 && n <= 5))
    }).catch(() => undefined)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fromNeed])

  const create = async () => {
    let v: any
    try {
      v = await form.validateFields()
    } catch {
      message.warning('还有必填项没填')
      return
    }
    const colors = (Array.isArray(v.colors) ? v.colors : String(v.colors || '').split(/[\/,，、;；\s]+/))
      .map((x: string) => String(x).trim()).filter(Boolean)
    setSaving(true)
    try {
      const master = String(v.master || '').trim()
      const uploadsPayload: Record<string, string> = {}
      Object.entries(uploadsNew || {}).forEach(([k, it]) => { if (it?.token) uploadsPayload[k] = it.token })
      const body: any = { ...v, master, m1_tpl: master, colors, uploads: uploadsPayload }
      applySlots(body, newSlots)
      body.v_follow = (newFollow || []).join(',')     // '' = 都不跟随（新建默认）
      const last: any = await api.createReq(body)
      message.success(`已新建需求 ${last?.need}`)
      nav('/requirements')
    } catch (e: any) {
      message.error('新建失败：' + (e.message || e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div style={{ maxWidth: 940, margin: '0 auto' }}>
      <Card
        title="新建需求"
        extra={<Button onClick={() => nav('/requirements')}>返回列表</Button>}
      >
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message="需求编号自动生成，不用填"
          description="颜色决定 SKU 张数：每个颜色出 1 张；带「加绒」的颜色额外出 1 张带火球的加绒 SKU。填文案时下方按母版槽位实时预览。" />
        <Form form={form} layout="vertical" initialValues={{ size: '1200×1200' }}>
          <Space size={12} wrap>
            <Form.Item label="档口" name="store" rules={[{ required: true, message: '请选择档口' }]}>
              <Select showSearch optionFilterProp="label" options={storeOpts}
                style={{ width: 210 }} placeholder="选择档口（可搜编码）" />
            </Form.Item>
            <Form.Item label="款号" name="style" rules={[{ required: true, message: '必填' }]}>
              <Input style={{ width: 160 }} />
            </Form.Item>
            <Form.Item label="输出尺寸" name="size">
              <Select style={{ width: 150 }}
                options={[{ value: '1200×1200', label: '1200×1200' }, { value: '800×800', label: '800×800' }]} />
            </Form.Item>
          </Space>

          {/* 2026-12-04 厅长：品名单选卡片 → 吊牌自动写对应执行标准（安全类别固定） */}
          <Form.Item label="品名" name="product_name"
            extra="选中后吊牌自动写入对应执行标准与安全类别；点右侧「+」可新建品名">
            <Space wrap size={8} align="center">
              <Radio.Group style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                {allPnames.map((p) => (
                  <Radio.Button key={p} value={p} style={{ borderRadius: 6 }}>{p}</Radio.Button>
                ))}
              </Radio.Group>
              <Button shape="circle" icon={<PlusOutlined />} title="新建品名"
                onClick={() => { addForm.resetFields(); setAddOpen(true) }} />
            </Space>
          </Form.Item>
          {wPname && stdOf(wPname) && (
            <Alert type="success" showIcon style={{ marginTop: -8, marginBottom: 12 }}
              message={`吊牌将写入：执行标准 ${stdOf(wPname)} · 安全类别 ${safetyOf(wPname)}`} />
          )}

          <Form.Item label="颜色" name="colors"
            extra="回车或 / 分隔；带「加绒」字样的颜色会额外出一张带火球的加绒 SKU">
            <Select mode="tags" tokenSeparators={['/', ',', '，', '、', ' ']}
              placeholder="黑色 / 灰色 / 军绿色加绒" />
          </Form.Item>

          <Form.Item name="all_fleece" valuePropName="checked" style={{ marginTop: -10 }}
            extra="勾选 = 所有颜色都出加绒 SKU（SKU 火焰组件需为 1–4）；不勾 = 只出颜色里写了「加绒」的">
            <Checkbox>全色加绒</Checkbox>
          </Form.Item>

          <Form.Item label="主图1模板" name="master"
            rules={[{ required: true, message: '主图1 必须选模板（要原图直出请用主图2–5）' }]}
            extra="主图1 必须套模板；主图2–5 在下方逐位设置（留空 = 原图直出）">
            <TplSelect kind="main" options={tplOpts} width={170} placeholder="主图1" error={tplErr} onRetry={loadTpls} />
          </Form.Item>

          <Form.Item label="强制按所选模板" name="force_tpl" initialValue={false} valuePropName="checked"
            extra="默认关闭：素材是坐姿/近景（人物框宽高比 ≥0.90）时自动改用空模板（只换底图、不排文案）。打开后一律按所选主图1模板套版——文案/图标可能被人物压住，出图后请目检">
            <Switch checkedChildren="是" unCheckedChildren="否" />
          </Form.Item>
          {/* 2026-12-12 厅长：主图1 选 S17 时，标牌组件二选一（SK=标牌层_黑 / BO=标牌层_白），也可都不选 */}
          {newMaster.startsWith('S17') && (
            <Form.Item label="S17 标牌" name="s17_tag" initialValue=""
              extra="SK → 打开模板里的「SK/标牌层_黑」；BO → 打开「BO/标牌层_白」；都不选 → 两个都不打开">
              <Radio.Group>
                <Radio.Button value="">都不选</Radio.Button>
                <Radio.Button value="SK">SK（黑标牌）</Radio.Button>
                <Radio.Button value="BO">BO（白标牌）</Radio.Button>
              </Radio.Group>
            </Form.Item>
          )}
          <Form.Item name="copy_title" hidden>
            <Input />
          </Form.Item>
          {newMaster ? (
            <div style={{ marginBottom: 14 }}>
              <TitleSlots master={newMaster} copy={wTitle || ''} editable
                onChange={v => form.setFieldValue('copy_title', v)} />
              <ImageSlotsUploader code={newMaster} ratio="1:1" prefix="主图1"
                mode="new" uploads={uploadsNew} onUploadsChange={setUploadsNew} />
            </div>
          ) : (
            <Alert type="warning" showIcon style={{ marginBottom: 14 }}
              message="先选「主图1模板」，才会显示标题槽位预览" />
          )}

          <div style={{ margin: '4px 0 14px' }}>
            <Text strong style={{ fontSize: 13 }}>主图2–5（模板 / 文案 / 槽位）</Text>
            <div style={{ marginTop: 8 }}>
              <SlotEditor options={tplOpts} value={newSlots} onChange={setNewSlots} tplError={tplErr} onRetryTpl={loadTpls}
                follow={newFollow} onFollowChange={setNewFollow}
                uploadMode="new" uploads={uploadsNew} onUploadsChange={setUploadsNew} />
            </div>
          </div>

                    <Form.Item label="视频图2模板" name="v2tpl"
            extra="不勾「视频图2 跟随」时用它：留空 = 视频图2 默认模板；选了就用该模板的 3:4">
            <TplSelect kind="v2" options={tplOpts} width={170} placeholder="留空 = 视频图2 默认模板" error={tplErr} onRetry={loadTpls} />
          </Form.Item>
          <Form.Item name="copy_v2" hidden><Input /></Form.Item>
          <div style={{ marginBottom: 14 }}>
            {!wV2 && (
              <Alert type="info" showIcon style={{ marginBottom: 6 }}
                message="不选模板 = 视频图2 默认模板（视频图2默认模板.psd，大图 + 1 个圆形小图）；下方文案照常登记" />
            )}
            {/* 2026-12-23 厅长：视频图2 用默认模板时也要有登记文案的文案框 */}
            <TitleSlots master={wV2 || '视频图2默认模板'} copy={wV2Copy || ''} editable label="视频图2文案"
              preferRatio="3比4"
              onChange={v => form.setFieldValue('copy_v2', v)} />
            <ImageSlotsUploader code={wV2 || '视频图2默认模板'} ratio="3:4" prefix="视频图2"
              mode="new" uploads={uploadsNew} onUploadsChange={setUploadsNew} />
          </div>

          <Form.Item label="视频图3模板" name="v3tpl"
            extra="和视频图2 一样选母版（M01/M02/M03 是视频图3 的固定卡片，不在这里）；留空且不勾跟随 → 自动兜底 M03">
            <TplSelect kind="v2" options={tplOpts.filter(o => !V3_CARDS.includes(o.value))} error={tplErr} onRetry={loadTpls}
              width={220} placeholder="留空 = 兜底 M03" />
          </Form.Item>
          <Form.Item name="copy_v3" hidden><Input /></Form.Item>
          <div style={{ marginBottom: 14 }}>
            {wV3 && !V3_CARDS.includes(wV3) && (
              <TitleSlots master={wV3} copy={wV3Copy || ''} editable label="视频图3文案"
                preferRatio="3比4"
                onChange={v => form.setFieldValue('copy_v3', v)} />
            )}
            {wV3 && V3_CARDS.includes(wV3) && (
              <Alert type="info" showIcon style={{ marginBottom: 6 }}
                message={`视频图3 用卡片模板 ${wV3}：文案固定，不用填`} />
            )}
            <ImageSlotsUploader code={wV3 && !V3_CARDS.includes(wV3) ? wV3 : ''} ratio="3:4" prefix="视频图3"
              mode="new" uploads={uploadsNew} onUploadsChange={setUploadsNew} />
          </div>

          <Form.Item label="视频图4模板" name="v4tpl"
            extra="所有模板都能选；留空且不勾跟随 → 按颜色数拼图（兜底）">
            <TplSelect kind="v2" options={tplOpts} width={200} placeholder="留空 = 按色数拼图" error={tplErr} onRetry={loadTpls} />
          </Form.Item>
          <Form.Item name="copy_v4" hidden><Input /></Form.Item>
          {wV4 ? (
            <div style={{ marginBottom: 14 }}>
              <TitleSlots master={wV4} copy={wV4Copy || ''} editable label="视频图4文案"
                preferRatio="3比4"
                onChange={v => form.setFieldValue('copy_v4', v)} />
              <ImageSlotsUploader code={wV4} ratio="3:4" prefix="视频图4"
                mode="new" uploads={uploadsNew} onUploadsChange={setUploadsNew} />
            </div>
          ) : null}

          <Form.Item label="视频图5模板" name="v5tpl"
            extra="所有模板都能选；留空且不勾跟随 → 四宫格（兜底）">
            <TplSelect kind="v2" options={tplOpts} width={200} placeholder="留空 = 四宫格" error={tplErr} onRetry={loadTpls} />
          </Form.Item>
          <Form.Item name="copy_v5" hidden><Input /></Form.Item>
          {wV5 ? (
            <div style={{ marginBottom: 14 }}>
              <TitleSlots master={wV5} copy={wV5Copy || ''} editable label="视频图5文案"
                preferRatio="3比4"
                onChange={v => form.setFieldValue('copy_v5', v)} />
              <ImageSlotsUploader code={wV5} ratio="3:4" prefix="视频图5"
                mode="new" uploads={uploadsNew} onUploadsChange={setUploadsNew} />
            </div>
          ) : null}
          {/* 2026-12-23 厅长：视频图5 细节图上传格放在「视频图5模板」正下方；
              选了模板 → 换成模板的「大图 + 小图」上传框（上方 ImageSlotsUploader），4 张细节格隐藏 */}
          {!wV5 && (
            <div style={{ margin: '-6px 0 14px' }}>
              <MaterialZones part="video5" mode="new" colors={Array.isArray(wColors) ? wColors : []}
                uploads={uploadsNew} onUploadsChange={setUploadsNew} />
            </div>
          )}



          <Form.Item label="主图火焰组件" name="flame" initialValue=""
            extra="按「主图火焰组件」目录的数字编号显示（1–4 套），点开选、悬停看大图；常规厚度选「不加」">
            <FlameSelect library width={170} />
          </Form.Item>

          <Form.Item label="SKU模板" name="sku_tpl" initialValue=""
            extra="通用模板 = 带颜色名/文案（现行为）；无字模板 = SKU无字模板.psd，只换底图 + 火焰组件开关">
            <Radio.Group>
              <Radio.Button value="">通用模板</Radio.Button>
              <Radio.Button value="blank">无字模板</Radio.Button>
            </Radio.Group>
          </Form.Item>

          <Form.Item label="是否双拼" name="sku_pair" initialValue={false} valuePropName="checked"
            extra="选中后按双色模板给每个颜色的常规/加绒两两配对出双色 SKU 图（如 黑色+蓝色、黑色加绒+黑色）；单色 SKU 照常出。通用/无字模板各用对应的双色模板">
            <Switch checkedChildren="是" unCheckedChildren="否" />
          </Form.Item>

          <Form.Item label="SKU火焰组件" name="sku_flame" initialValue="5"
            extra="按「SKU模板」目录的数字编号显示（1–5 套，5 = 默认），点开选、悬停看大图。选「否」= 不出加绒图">
            <SkuFlameSelect />
          </Form.Item>

          <div style={{ margin: '4px 0 14px' }}>
            <Text strong style={{ fontSize: 13 }}>素材上传（按类别一一对应）</Text>
            <MaterialZones part="rest" mode="new" colors={Array.isArray(wColors) ? wColors : []}
              uploads={uploadsNew} onUploadsChange={setUploadsNew} />
          </div>

          <Form.Item label="素材路径" name="src">
            <Input placeholder="G:/3.PS模板/AI模板/输入/<档口>/<款号>" />
          </Form.Item>

          <Form.Item label="吊牌面料成分" name="fabric_tag"
            extra="只印在 0吊牌 的成分行；留空 = 吊牌走默认">
            <Input placeholder="如：62%棉 38%聚酯纤维 里料:100%聚酯纤维" />
          </Form.Item>
          <Form.Item label="整体面料成分" name="fabric_body"
            extra="填了才出 0面料成分.jpg。常规 / 加绒 / 底布 各写一段，用换行或句号分开都行（会自动分段）；留空不出这张图">
            <Input placeholder="如：常规面料:41.4%聚酯纤维…。加绒面料:37.9%聚酯纤维…。底布:96%聚酯纤维…" />
          </Form.Item>

          <Form.Item label="备注" name="note"><Input /></Form.Item>
        </Form>

        <Space style={{ marginTop: 8 }}>
          <Button type="primary" loading={saving} onClick={create}>创建</Button>
          <Button onClick={() => nav('/requirements')}>取消</Button>
        </Space>
      </Card>

      {/* 2026-12-10 厅长：新建品名弹窗（品名 / 执行标准 / 安全类别），保存后加入列表可选 */}
      <Modal title="新建品名" open={addOpen} confirmLoading={adding}
        onCancel={() => setAddOpen(false)}
        onOk={async () => {
          let v: any
          try { v = await addForm.validateFields() } catch { return }
          setAdding(true)
          try {
            await api.addProductName({
              name: String(v.name || '').trim(),
              execStd: String(v.execStd || '').trim(),
              safetyClass: String(v.safetyClass || '').trim(),
            })
            const list = await api.productNames()
            setCustomNames(list)
            form.setFieldValue('product_name', String(v.name).trim())
            message.success('品名已保存')
            setAddOpen(false)
          } catch (e: any) {
            message.error(String(e?.message || e))
          } finally {
            setAdding(false)
          }
        }}>
        <Form form={addForm} layout="vertical">
          <Form.Item label="品名" name="name" rules={[{ required: true, message: '请填品名' }]}>
            <Input placeholder="如：冲锋衣" />
          </Form.Item>
          <Form.Item label="执行标准" name="execStd" rules={[{ required: true, message: '请填执行标准' }]}>
            <Input placeholder="如：GB/T 32614-2016" />
          </Form.Item>
          <Form.Item label="安全类别" name="safetyClass" rules={[{ required: true, message: '请填安全类别' }]}>
            <Input placeholder="如：GB 18401-2010 B类" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}
