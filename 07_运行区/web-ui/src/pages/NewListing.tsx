import { useState } from 'react'
import { Alert, App, Button, Card, Form, Input, InputNumber, Select, Space, Tag } from 'antd'
import { useNavigate } from 'react-router-dom'
import { api, ListingDirectoryScan } from '../api'
import ListingCategorySelect from '../components/ListingCategorySelect'

interface Fields {
  store: string
  style: string
  category: string
  out_dir: string
  regular?: string[]
  fleece?: string[]
  code: string
  goods_code?: string
  price_normal?: number
  price_fleece?: number
}

export default function NewListing() {
  const nav = useNavigate()
  const { message } = App.useApp()
  const [form] = Form.useForm<Fields>()
  const [saving, setSaving] = useState(false)
  const [parsing, setParsing] = useState(false)
  const [directory, setDirectory] = useState<ListingDirectoryScan | null>(null)
  const [parseError, setParseError] = useState('')
  const tokens = ['/', ',', '，', '、']
  const name = (value: string) => value.trim().replace(/加绒$/, '').trim()

  const parse = async () => {
    if (parsing) return
    const path = form.getFieldValue('out_dir')?.trim()
    if (!path) {
      form.setFields([{ name: 'out_dir', errors: ['请先填写成品目录'] }])
      return
    }
    setParsing(true)
    setDirectory(null)
    setParseError('')
    try {
      const result = await api.listingParseDirectory(path)
      if (form.getFieldValue('out_dir')?.trim() !== path) return
      form.setFieldsValue({ out_dir: result.path_norm, store: result.stall, style: result.style_no })
      if (result.scan.exists && !result.scan.error_kind) {
        form.setFieldsValue({
          regular: result.colors.filter(color => !color.fleece).map(color => color.name),
          fleece: result.colors.filter(color => color.fleece).map(color => name(color.name)),
        })
      }
      setDirectory(result)
    } catch (error) {
      if (form.getFieldValue('out_dir')?.trim() === path) {
        setParseError(error instanceof Error ? error.message : '解析成品目录失败')
      }
    } finally {
      setParsing(false)
    }
  }

  const create = async (values: Fields) => {
    if (saving || parsing) return
    const regular = (values.regular || []).map(name).filter(Boolean)
    const fleece = (values.fleece || []).map(name).filter(Boolean)
    if (!regular.length && !fleece.length) {
      form.setFields([{ name: 'regular', errors: ['请至少填写一种常规或加绒颜色'] }])
      return
    }
    const names = new Set([...regular, ...fleece])
    const colors = Array.from(names).flatMap(color => [
      ...(regular.includes(color) ? [color] : []),
      ...(fleece.includes(color) ? [color.includes('加绒') ? color : color + '加绒'] : []),
    ])
    setSaving(true)
    try {
      const { item } = await api.listingCreate({
        store: values.store, style: values.style, category: values.category, out_dir: values.out_dir,
        colors, code: values.code, goods_code: values.goods_code,
        price_normal: String(values.price_normal ?? ''), price_fleece: String(values.price_fleece ?? ''),
      })
      form.resetFields()
      setDirectory(null)
      setParseError('')
      message.success('已新建上架需求')
      nav('/listing/' + encodeURIComponent(item.need))
    } catch (error) {
      message.error(error instanceof Error ? error.message : '新建上架需求失败')
    } finally {
      setSaving(false)
    }
  }

  const scan = directory?.scan
  return <Card title="新建上架需求" style={{ maxWidth: 780, margin: '0 auto' }}
    extra={<Button onClick={() => nav('/listing')}>返回上架信息</Button>}>
    <Form form={form} layout="vertical" onFinish={create} initialValues={{ code: '通用' }}>
      <Form.Item label="成品目录">
        <Space.Compact style={{ width: '100%' }}>
          <Form.Item noStyle name="out_dir" rules={[{ required: true, whitespace: true, message: '请填写成品目录' }]}>
            <Input aria-label="成品目录" onChange={() => { setDirectory(null); setParseError('') }}
              onPressEnter={event => { event.preventDefault(); void parse() }} />
          </Form.Item>
          <Button onClick={() => { void parse() }} loading={parsing}>解析</Button>
        </Space.Compact>
        {parseError && <Alert type="error" showIcon message={parseError} style={{ marginTop: 8 }} />}
        {scan && <div style={{ marginTop: 8 }}>
          <Space size={[4, 6]} wrap>
            <Tag color={scan.exists && !scan.error_kind ? 'green' : 'red'}>
              {scan.exists && !scan.error_kind ? '目录可读取' : '目录无法读取'}
            </Tag>
            <Tag color={scan.main >= 5 ? 'green' : 'red'}>主图 {scan.main} 张</Tag>
            <Tag color={scan.t34 ? 'green' : undefined}>3:4 图 {scan.t34} 张</Tag>
            <Tag color={scan.detail ? 'green' : 'red'}>详情图 {scan.detail} 张</Tag>
            <Tag>SKU 颜色 {directory.colors.length} 种</Tag>
            <Tag color={scan.tag ? 'green' : undefined}>{scan.tag ? '有吊牌图' : '缺吊牌图'}</Tag>
            <Tag color={scan.white ? 'green' : undefined}>{scan.white ? '有白底图' : '缺白底图'}</Tag>
            <Tag color={scan.video ? 'green' : undefined}>{scan.video ? '有视频' : '无视频'}</Tag>
            <Tag>{scan.size_imgs.length ? `尺码图候选 ${scan.size_imgs.join('、')}` : '尺码图待生成资料时识别'}</Tag>
          </Space>
          {!!scan.errors.length && <Alert type="warning" showIcon message={scan.errors.join('；')} style={{ marginTop: 8 }} />}
        </div>}
      </Form.Item>
      <Space wrap size={12}>
        <Form.Item label="档口" name="store" rules={[{ required: true, whitespace: true }]}>
          <Input />
        </Form.Item>
        <Form.Item label="款号" name="style" rules={[{ required: true, whitespace: true }]}>
          <Input />
        </Form.Item>
        <Form.Item label="类目" name="category" rules={[{ required: true }]}>
          <ListingCategorySelect width={160} />
        </Form.Item>
      </Space>
      <Space wrap size={12}>
        <Form.Item label="常规颜色" name="regular">
          <Select mode="tags" tokenSeparators={tokens} style={{ width: 220 }} />
        </Form.Item>
        <Form.Item label="加绒颜色" name="fleece">
          <Select mode="tags" tokenSeparators={tokens} style={{ width: 220 }} />
        </Form.Item>
      </Space>
      <div>
        <Space wrap size={12}>
          <Form.Item label="编码类型" name="code">
            <Select style={{ width: 140 }} options={[
              { label: '通用编码', value: '通用' }, { label: '班尼路编码', value: '班尼路' },
            ]} />
          </Form.Item>
          <Form.Item label="商品编码" name="goods_code">
            <Input />
          </Form.Item>
        </Space>
      </div>
      <Space wrap size={12}>
        <Form.Item label="常规拿货价" name="price_normal" tooltip="生成资料时按定价表换算上架价">
          <InputNumber prefix="¥" min={0.01} precision={2} />
        </Form.Item>
        <Form.Item label="加绒拿货价" name="price_fleece" tooltip="生成资料时按定价表换算上架价">
          <InputNumber prefix="¥" min={0.01} precision={2} />
        </Form.Item>
      </Space>
      <div><Button type="primary" htmlType="submit" loading={saving} disabled={parsing}>保存上架需求</Button></div>
    </Form>
  </Card>
}
