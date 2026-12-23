import React, { useEffect, useState } from 'react'
import { Select, Space, Typography } from 'antd'
import { api } from '../api'

const { Text } = Typography

export type TplKind = 'main' | 'v2' | 'v3' | 'v4' | 'v5'

function TplImg({ code, kind, size, thumb }: { code?: string; kind: TplKind; size: number;
  thumb?: (code: string, kind: string, size: number) => string }) {
  const [bad, setBad] = useState(false)
  useEffect(() => { setBad(false) }, [code])
  const box: React.CSSProperties = {
    width: size, height: size, borderRadius: 4, border: '1px solid #f0f0f0',
    objectFit: 'cover', background: '#fafafa', flex: '0 0 auto',
  }
  if (!code) return null
  if (bad) {
    return <div style={{ ...box, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
      <Text type="secondary" style={{ fontSize: 10, lineHeight: 1 }}>无图</Text></div>
  }
  const src = thumb ? thumb(code, kind, Math.max(96, size * 2))
    : api.tplThumb(code, kind, Math.max(96, size * 2))
  return <img src={src} alt={code}
    style={box} onError={() => setBad(true)} />
}

/** 模板下拉：选项带缩略图，鼠标悬停时在右侧显示大图预览 */
function TplSelect({ kind, kindOf, options, placeholder, width = 150,
  value, onChange, error, onRetry, thumb }: {
    kind: TplKind
    /** 自定义缩略图取法（套装模板：/api/suit/tpl-thumb） */
    thumb?: (code: string, kind: string, size: number) => string
    /** 2026-12-03：同一份列表里混了两种来源（如视频图3 的卡片模板 + 普通母版）时，
     *  按 code 决定缩略图走哪个目录，否则选普通母版会显示「无图」。 */
    kindOf?: (code: string) => TplKind
    options: { value: string; label: string }[]
    placeholder?: string
    width?: number
    value?: string
    onChange?: (v: string) => void
    /** 2026-12-10 厅长：模板列表读取失败时不要显示「暂无数据」——显示「读取失败，点重试」。 */
    error?: string
    onRetry?: () => void
  }) {
  const [hover, setHover] = useState<string>('')
  const cur = hover || String(value || '')
  return (
    <Space size={4}>
    <Select
      showSearch allowClear
      value={value} onChange={onChange}
      optionFilterProp="label"
      options={options}
      placeholder={placeholder}
      status={error ? 'error' : undefined}
      style={{ width }}
      // 读取失败时下拉里给「读取失败，点重试」，不显示「暂无数据」
      notFoundContent={error ? (
        <div style={{ padding: '6px 4px', textAlign: 'center' }}>
          <Text type="danger" style={{ fontSize: 12 }}>读取失败：{String(error).slice(0, 60)}</Text>
          <br />
          <a style={{ fontSize: 12 }} onClick={() => onRetry && onRetry()}>点重试</a>
        </div>
      ) : <Text type="secondary" style={{ fontSize: 12 }}>没有可用的模板</Text>}
      // 下拉要比输入框宽（缩略图 + 右侧大图），不能跟输入框同宽
      popupMatchSelectWidth={false}
      onOpenChange={o => { if (o) setHover(String(value || options[0]?.value || '')) }}
      // 收起状态也显示缩略图，跟表格里一致
      labelRender={(p: any) => (p.value ? (
        <Space size={6}>
          <TplImg code={String(p.value)} kind={(kindOf && kindOf(String(p.value))) || kind} size={24}
            thumb={thumb} />
          <span>{String(p.label ?? p.value)}</span>
        </Space>
      ) : null)}
      // 选项：缩略图 + 编号
      optionRender={(opt: any) => (
        <div onMouseEnter={() => setHover(String(opt.value))}
          style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <TplImg code={String(opt.value)} kind={(kindOf && kindOf(String(opt.value))) || kind} size={42}
            thumb={thumb} />
          <span>{opt.label}</span>
        </div>
      )}
      // 悬停放大：大图固定在下拉右侧，不遮挡选项、也不出屏幕
      popupRender={(menu) => (
        <div style={{ display: 'flex', alignItems: 'stretch' }}>
          <div style={{ width: 216, flex: '0 0 auto' }}>{menu}</div>
          <div style={{
            width: 236, borderLeft: '1px solid #f0f0f0', padding: 8,
            display: 'flex', flexDirection: 'column', alignItems: 'center',
            justifyContent: 'flex-start', gap: 6,
          }}>
            {cur ? <>
              <img src={thumb ? thumb(cur, kind, 420) : api.tplThumb(cur, kind, 620)} alt={cur}
                style={{ width: '100%', borderRadius: 6, border: '1px solid #f0f0f0', display: 'block' }} />
              <Text type="secondary" style={{ fontSize: 12 }}>{cur}</Text>
            </> : <Text type="secondary" style={{ fontSize: 12, marginTop: 24 }}>鼠标移到模板上看大图</Text>}
          </div>
        </div>
      )}
    />
    {error ? <a style={{ fontSize: 12 }} onClick={() => onRetry && onRetry()}>点重试</a> : null}
    </Space>
  )
}


export default TplSelect
