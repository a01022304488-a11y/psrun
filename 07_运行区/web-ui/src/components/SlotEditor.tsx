import React, { useState } from 'react'
import { Space, Input, Typography, Tag, Checkbox, Tooltip } from 'antd'
import TplSelect from './TplSelect'
import TitleSlots from './TitleSlots'
import ImageSlotsUploader, { NewUploadMap } from './ImageSlotsUploader'
import { TemplateSlots } from '../api'

const { Text } = Typography

export type SlotVal = { tpl: string; title: string; sub: string }
export type Slots = Record<number, SlotVal>

const EMPTY: SlotVal = { tpl: '', title: '', sub: '' }

/** 主图2–5 的模板、独立文案与槽位预览。
 *
 * 完全受控：不在组件里再保存一份 value，避免打开另一条需求时旧值覆盖新值。
 * 模板和文案不注册到 antd Form；由父组件在提交时统一转换成接口字段。
 *
 * 2026-12-03 厅长：视频图2–5 与主图2–5 解耦 —— 每张主图后可勾「视频图N 跟随」，
 * 只有勾了才用该主图的模板出视频图N；不勾则视频图N 用自己选的模板或默认模板。
 */
export default function SlotEditor({ value, onChange, options, follow, onFollowChange,
  tplError, onRetryTpl, uploadMode, need, uploads, onUploadsChange }: {
  value?: Slots
  onChange?: (v: Slots) => void
  options: { value: string; label: string }[]
  /** 2026-12-10：把「模板读取失败 / 重试」透传给内层 TplSelect */
  tplError?: string
  onRetryTpl?: () => void
  follow?: number[]
  onFollowChange?: (v: number[]) => void
  /** 2026-12-23：小图上传框（新建走 staging / 编辑直接落素材目录） */
  uploadMode?: 'new' | 'edit'
  need?: string
  uploads?: NewUploadMap
  onUploadsChange?: (v: NewUploadMap) => void
}) {
  const slots = value || {}
  const fset = new Set(follow || [])
  const [sellSupport, setSellSupport] = useState<Record<number, boolean | undefined>>({})
  const [titleSupport, setTitleSupport] = useState<Record<number, boolean | undefined>>({})

  const set = (i: number, patch: Partial<SlotVal>) => {
    const next: Slots = { ...slots, [i]: { ...(slots[i] || EMPTY), ...patch } }
    onChange?.(next)
  }

  const toggleFollow = (i: number, on: boolean) => {
    const next = new Set(fset)
    if (on) next.add(i); else next.delete(i)
    onFollowChange?.([...next].sort())
  }

  const onSlotsLoaded = (i: number, data: TemplateSlots | null) => {
    const hasSell = !!data?.has_sell
    const hasTitle = !!data?.ratios.some(r => r.slots.length > 0)
    setSellSupport(prev => prev[i] === hasSell ? prev : { ...prev, [i]: hasSell })
    setTitleSupport(prev => prev[i] === hasTitle ? prev : { ...prev, [i]: hasTitle })
  }

  return (
    <div>
      {[2, 3, 4, 5].map(i => {
        const s = slots[i] || EMPTY
        const canSell = sellSupport[i] !== false
        const canTitle = titleSupport[i] !== false
        return (
          <div key={i} data-slot-row={i} style={{ marginBottom: 12 }}>
            <Space size={8} wrap align="start">
              <span style={{ width: 46, fontSize: 12, lineHeight: '24px' }}>主图{i}</span>
              <TplSelect kind="main" options={options} width={150} placeholder="模板（可空）"
                error={tplError} onRetry={onRetryTpl}
                value={s.tpl} onChange={v => {
                  setSellSupport(prev => ({ ...prev, [i]: undefined }))
                  setTitleSupport(prev => ({ ...prev, [i]: undefined }))
                  set(i, { tpl: v || '' })
                }} />
              <Input size="small" style={{ width: 170 }}
                placeholder={canTitle ? '主文案' : '该模板无标题槽位'}
                value={s.title} disabled={!s.tpl || !canTitle}
                onChange={e => set(i, { title: e.target.value })} />
              <Input size="small" style={{ width: 170 }}
                placeholder={canSell ? '副文案（卖点）' : '该模板无卖点层'}
                value={s.sub} disabled={!s.tpl || !canSell}
                onChange={e => set(i, { sub: e.target.value })} />
              {!s.tpl
                ? <Text type="secondary" style={{ fontSize: 11 }}>不选模板 = 原图直出</Text>
                : !canSell && <Text type="secondary" style={{ fontSize: 11 }}>无卖点层，不用填副文案</Text>}
              <Tooltip title={s.tpl
                ? `勾选后视频图${i} = 主图${i} 的 3:4 版（火焰同主图${i}）；不勾则视频图${i} 用自己的模板或默认模板`
                : `先给主图${i} 选模板才能勾选跟随`}>
                <Checkbox checked={fset.has(i)} disabled={!s.tpl}
                  onChange={e => toggleFollow(i, e.target.checked)}>
                  <span style={{ fontSize: 12 }}>视频图{i} 跟随</span>
                </Checkbox>
              </Tooltip>
            </Space>
            {/* 2026-12-23 厅长：不选模板（原图直出 / 默认模板）也要有「主图N 大图」上传格 */}
            <div data-slot-preview={i} style={{ marginTop: 6, paddingLeft: 54 }}>
              {s.tpl && <TitleSlots master={s.tpl} copy={s.title} onData={d => onSlotsLoaded(i, d)} />}
              <ImageSlotsUploader code={s.tpl} ratio="1:1" prefix={`主图${i}`}
                mode={uploadMode || 'new'} need={need} uploads={uploads} onUploadsChange={onUploadsChange} />
            </div>
          </div>
        )
      })}
      <Tag style={{ fontSize: 11 }}>
        选了模板才套版；视频图N 只在勾了「跟随」时才用主图N 的模板，否则用自己选的模板（空=默认）
      </Tag>
    </div>
  )
}
