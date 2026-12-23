import React, { useEffect, useState } from 'react'
import {
  Card, Form, Input, Select, Checkbox, Space, Button, Typography, Alert, Row, Col,
  App as AntApp, Spin,
} from 'antd'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { FlameSelect, SkuFlameSelect, PRODUCT_STD } from './Requirements'
import TplSelect from '../components/TplSelect'

const { Text } = Typography

const SIZES = ['1200×1200', '1200×1600', '1200×1800', '800×800', '750×1000']

/** 套装新建需求（E274）。
 *  单独选的两组字段（上衣 / 裤子）各占一列，字段宽度与需求清单一致；
 *  尺寸 / 模板 / 火焰 / 备注 只填一份，两件共同生效。 */
export default function SuitNew() {
  const nav = useNavigate()
  const { message } = AntApp.useApp()
  const [fTop] = Form.useForm()
  const [fBot] = Form.useForm()
  const [fPub] = Form.useForm()
  const [saving, setSaving] = useState(false)
  const [storeOpts, setStoreOpts] = useState<{ value: string; label: string }[]>([])
  const [tplOpts, setTplOpts] = useState<{ value: string; label: string }[]>([])
  const [tplErr, setTplErr] = useState('')
  // 2026-12-13：本页兼做「编辑」——带 ?need= 时读回原值，保存走 PATCH
  const [search] = useSearchParams()
  const params = useParams()
  const editNeed = String(params.need || search.get('need') || '')
  const [loaded, setLoaded] = useState(!editNeed)
  const [item, setItem] = useState<any>(null)
  const [suitTpl, setSuitTpl] = useState<any>({ 主图: [], 视频图2: [], 视频图3: [], 视频图4: [], 视频图5: [] })

  useEffect(() => {
    api.stores().then(rs => setStoreOpts(rs.map(r => ({
      value: r.name,
      label: r.code && r.code !== r.name ? `${r.name}（${r.code}）` : r.name,
    })))).catch(() => undefined)
    loadTpls()
  }, [])

  useEffect(() => {
    api.suitTemplateOptions().then((o: any) => setSuitTpl(o))
      .catch(() => undefined)
  }, [])

  function loadTpls() {
    setTplErr('')
    api.templateOptions().then((o: any) => {
      setTplOpts((o.masters || []).map((m: any) => ({
        value: m.code, label: `${m.code}${m.note ? ' · ' + m.note : ''}`,
      })))
    }).catch((e: any) => setTplErr(String(e?.message || '模板读取失败')))
  }

  // 编辑模式：先读回，再渲染表单（避免 setFieldsValue 早于 Form 挂载导致「改不动」）
  useEffect(() => {
    if (!editNeed) return
    api.suitReqDetail(editNeed).then((r: any) => {
      setItem(r?.item || null)
      setLoaded(true)
    }).catch((e: any) => {
      message.error('读取失败：' + (e?.message || e))
      setLoaded(true)
    })
  }, [editNeed])

  async function create() {
    let top: any, bot: any, pub: any
    try {
      top = await fTop.validateFields()
      bot = await fBot.validateFields()
      pub = await fPub.validateFields()
    } catch {
      message.warning('还有必填项没填')
      return
    }
    setSaving(true)
    try {
      const body: any = { ...pub }
      Object.keys(top).forEach(k => { body['top_' + k] = top[k] })
      Object.keys(bot).forEach(k => { body['bot_' + k] = bot[k] })
      body.top_colors = top.colors || []
      body.bot_colors = bot.colors || []
      if (editNeed) {
        await api.suitReqUpdate(editNeed, body)
        message.success('已保存修改 ' + editNeed)
      } else {
        const r: any = await api.suitReqCreate(body)
        message.success(`已新建套装需求 ${r?.item?.need || ''}`)
      }
      nav('/suit')
    } catch (e: any) {
      message.error('新建失败：' + (e?.message || e))
    } finally {
      setSaving(false)
    }
  }

  const sideInit = (side: '上衣' | '裤子') => {
    const k = side === '上衣' ? 'top_' : 'bot_'
    const v: any = {
      all_fleece: false, colors: [], store: undefined,
    }
    if (item) {
      v.store = item[k + 'store'] || undefined
      v.style = item[k + 'style'] || ''
      v.product_name = item[k + 'product_name'] || undefined
      v.colors = item[k + 'colors'] || []
      v.all_fleece = !!item[k + 'all_fleece']
      v.src = item[k + 'src'] || ''
      v.fabric_tag = item[k + 'fabric_tag'] || ''
      v.fabric_body = item[k + 'fabric_body'] || ''
    }
    return v
  }

  const pieceForm = (form: any, side: '上衣' | '裤子') => (
    <Form form={form} layout="vertical" initialValues={sideInit(side)}>
      <Space size={12} wrap>
        <Form.Item label="档口" name="store" rules={[{ required: true, message: '请选择档口' }]}>
          <Select showSearch optionFilterProp="label" options={storeOpts}
            style={{ width: 210 }} placeholder="选择档口（可搜编码）" />
        </Form.Item>
        <Form.Item label="款号" name="style" rules={[{ required: true, message: '必填' }]}>
          <Input style={{ width: 160 }} placeholder={`${side}款号`} />
        </Form.Item>
      </Space>
      <Form.Item label="品名" name="product_name">
        <Select showSearch style={{ width: 260 }} placeholder="选择品名"
          options={Object.keys(PRODUCT_STD).map(k => ({ value: k, label: k }))} />
      </Form.Item>
      <Form.Item label="颜色" name="colors" extra="每个颜色出 1 张；带「加绒」的额外出带火球 SKU">
        <Select mode="tags" style={{ width: '100%' }} placeholder="输入颜色后回车，如：黑色" />
      </Form.Item>
      <Form.Item name="all_fleece" valuePropName="checked" style={{ marginTop: -10 }}>
        <Checkbox>全色加绒（每个颜色都出加绒版）</Checkbox>
      </Form.Item>
      <Form.Item label="素材路径" name="src">
        <Input placeholder="G:/3.PS模板/AI模板/输入/<档口>/<款号>" />
      </Form.Item>
      <Form.Item label="吊牌面料成分" name="fabric_tag" extra="只印在 0吊牌 的成分行">
        <Input placeholder="如：62%棉 38%聚酯纤维" />
      </Form.Item>
      <Form.Item label="整体面料成分" name="fabric_body" extra="填了才出 0面料成分.jpg">
        <Input.TextArea rows={2} placeholder="常规面料:…。加绒面料:…" />
      </Form.Item>
    </Form>
  )

  if (!loaded) {
    return <div style={{ padding: 60, textAlign: 'center' }}><Spin tip="读取套装需求…" /></div>
  }

  return (
    <div style={{ maxWidth: 1900, margin: '0 auto' }}>
      <Card title={editNeed ? `编辑套装需求 ${editNeed}` : '套装新建需求'}
        extra={<Button onClick={() => nav('/suit')}>返回清单</Button>}>
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message="套装编号自动生成（套装S0001 起）"
          description="档口 / 款号 / 品名 / 颜色 / 全色加绒 / 素材路径 / 吊牌成分 / 整体成分 两件分别填；尺寸 / 模板 / 火焰 / 备注 只填一份，两件共同生效。" />

        <Row gutter={24}>
          <Col span={12}>
            <Card size="small" title={<Text strong>上衣</Text>} type="inner">
              {pieceForm(fTop, '上衣')}
            </Card>
          </Col>
          <Col span={12}>
            <Card size="small" title={<Text strong>裤子</Text>} type="inner">
              {pieceForm(fBot, '裤子')}
            </Card>
          </Col>
        </Row>

        <Card size="small" title={<Text strong>共同设置（两件生效）</Text>}
          type="inner" style={{ marginTop: 16 }}>
          <Form form={fPub} layout="vertical"
            initialValues={{
              size: item?.size || '1200×1200', sku_flame: item?.sku_flame || '5',
              flame: item?.flame || '', note: item?.note || '',
              m1_tpl: item?.m1_tpl || 'T02', m2_tpl: item?.m2_tpl || 'T02',
              m3_tpl: item?.m3_tpl || 'T02', m4_tpl: item?.m4_tpl || 'T02',
              m5_tpl: item?.m5_tpl || 'T02',
              v2tpl: item?.v2tpl || 'T01', v3tpl: item?.v3tpl || 'T01',
              v4tpl: item?.v4tpl || '24_HK26693_视频图4', v5tpl: item?.v5tpl || '视频图5',
              // 2026-12-13 厅长：主图1 默认 T02 空模板；视频图2-5 各给默认模板
            }}>
            <Space size={12} wrap>
              <Form.Item label="尺寸" name="size">
                <Select style={{ width: 150 }}
                  options={SIZES.map(s => ({ value: s, label: s }))} />
              </Form.Item>
              <Form.Item label="主图1模板" name="m1_tpl">
                <TplSelect kind="main" width={190} placeholder="原图直出" thumb={api.suitTplThumb}
                  options={(suitTpl.主图 || []).map((v: string) => ({ value: v, label: v }))} />
              </Form.Item>
              <Form.Item label="主图2模板" name="m2_tpl">
                <TplSelect kind="main" width={170} placeholder="不套模板" thumb={api.suitTplThumb}
                  options={(suitTpl.主图 || []).map((v: string) => ({ value: v, label: v }))} />
              </Form.Item>
              <Form.Item label="主图3模板" name="m3_tpl">
                <TplSelect kind="main" width={170} placeholder="不套模板" thumb={api.suitTplThumb}
                  options={(suitTpl.主图 || []).map((v: string) => ({ value: v, label: v }))} />
              </Form.Item>
              <Form.Item label="主图4模板" name="m4_tpl">
                <TplSelect kind="main" width={170} placeholder="不套模板" thumb={api.suitTplThumb}
                  options={(suitTpl.主图 || []).map((v: string) => ({ value: v, label: v }))} />
              </Form.Item>
              <Form.Item label="主图5模板" name="m5_tpl">
                <TplSelect kind="main" width={170} placeholder="不套模板" thumb={api.suitTplThumb}
                  options={(suitTpl.主图 || []).map((v: string) => ({ value: v, label: v }))} />
              </Form.Item>
            </Space>
            <Space size={12} wrap>
              <Form.Item label="视频图2模板" name="v2tpl">
                <TplSelect kind="v2" width={170} placeholder="跟随主图2" thumb={api.suitTplThumb}
                  options={(suitTpl.视频图2 || []).map((v: string) => ({ value: v, label: v }))} />
              </Form.Item>
              <Form.Item label="视频图3模板" name="v3tpl">
                <TplSelect kind="v3" width={170} placeholder="默认" thumb={api.suitTplThumb}
                  options={(suitTpl.视频图3 || []).map((v: string) => ({ value: v, label: v }))} />
              </Form.Item>
              <Form.Item label="视频图4模板" name="v4tpl">
                <TplSelect kind="v4" width={170} placeholder="按颜色拼图" thumb={api.suitTplThumb}
                  options={(suitTpl.视频图4 || []).map((v: string) => ({ value: v, label: v }))} />
              </Form.Item>
              <Form.Item label="视频图5模板" name="v5tpl">
                <TplSelect kind="v5" width={170} placeholder="默认" thumb={api.suitTplThumb}
                  options={(suitTpl.视频图5 || []).map((v: string) => ({ value: v, label: v }))} />
              </Form.Item>
              <Form.Item label="主图火焰组件" name="flame" initialValue="">
                <FlameSelect />
              </Form.Item>
              <Form.Item label="SKU火焰组件" name="sku_flame" initialValue="5">
                <SkuFlameSelect />
              </Form.Item>
            </Space>
            <Form.Item label="备注" name="note">
              <Input placeholder="选填" />
            </Form.Item>
          </Form>
          {tplErr && (
            <Alert type="error" showIcon message={tplErr}
              action={<Button size="small" onClick={loadTpls}>重试</Button>} />
          )}
        </Card>

        <Space style={{ marginTop: 16 }}>
          <Button type="primary" loading={saving} disabled={!loaded} onClick={create}>
            {editNeed ? '保存修改' : '创建'}
          </Button>
          <Button onClick={() => nav('/suit')}>取消</Button>
        </Space>
      </Card>
    </div>
  )
}
