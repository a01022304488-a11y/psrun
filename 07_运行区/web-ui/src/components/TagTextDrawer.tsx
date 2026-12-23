import React, { useEffect, useState } from 'react'
import {
  Drawer, Button, Space, Typography, Alert, Input, Tag, Spin, App as AntApp
} from 'antd'
import { api } from '../api'

const { Text } = Typography

/** 吊牌九行：款号 / 品名 / 型号 / 颜色 / 执行标准 / 安全技术类别 / 质量等级 / 质检员 / 面料成份
 *  2026-11-26 厅长：这九处全部可改。 */
const KEYS = ['款号', '品名', '型号', '颜色', '执行标准',
  '安全技术类别', '质量等级', '质检员', '面料成份']
const HINTS: Record<string, string> = {
  款号: '默认取需求的款号，后面不带 #',
  品名: '默认取需求的品名；改了不影响执行标准（标准仍按默认那张查表）',
  型号: '默认取模板原文「L码(170/76A)」，留空则用默认',
  颜色: '默认取实测裤色',
  执行标准: '默认按品名查表（如 FZ/T 81007-2022）',
  安全技术类别: '默认 GB 18401-2010 B类',
  质量等级: '默认「合格品」',
  质检员: '默认「03」',
  面料成份: '可多行；第一行外层、第二行里料',
}

export default function TagTextDrawer(props: {
  open: boolean
  need: string
  onClose: () => void
  onChanged?: () => void
}) {
  const { open, need, onClose, onChanged } = props
  const { message } = AntApp.useApp()
  const [vals, setVals] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [note, setNote] = useState('')

  useEffect(() => {
    if (!open || !need) return
    let alive = true
    setLoading(true)
    setNote('')
    api.tagTexts(need)
      .then((r) => {
        if (!alive) return
        const v: Record<string, string> = {}
        ;(r.lines || []).forEach((l) => { v[l.key] = l.value })
        setVals(v)
        setNote(r.note || '')
      })
      .catch((e: any) => alive && message.error('读吊牌失败：' + (e?.message || e)))
      .finally(() => alive && setLoading(false))
    return () => { alive = false }
  }, [open, need])

  const doSave = async (andRerun: boolean) => {
    setSaving(true)
    try {
      const keep: Record<string, string> = {}
      KEYS.forEach((k) => {
        const v = String(vals[k] || '').trim()
        if (v) keep[k] = v
      })
      await api.updateReq(need, { tag_texts: JSON.stringify(keep) })
      message.success(Object.keys(keep).length
        ? `已保存 ${Object.keys(keep).length} 项吊牌文字（只对需求 ${need} 生效）`
        : '已清空吊牌覆盖，回到默认规则')
      onChanged?.()
      if (andRerun) {
        await api.rerun(need, '0吊牌.jpg')
          .catch((e: any) => message.error('重出吊牌失败：' + (e?.message || e)))
        message.info('已提交「0吊牌.jpg」重出，跑完看右上角进度')
      }
      onClose()
    } catch (e: any) {
      message.error('保存失败：' + (e?.message || e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Drawer
      title={<Space size={8}><span>吊牌文字</span><Tag color="blue">只对本需求生效</Tag></Space>}
      width={520}
      open={open}
      onClose={onClose}
      extra={
        <Space size={8}>
          <Button onClick={() => doSave(false)} loading={saving}>只保存</Button>
          <Button type="primary" onClick={() => doSave(true)} loading={saving}>保存并重出</Button>
        </Space>
      }
    >
      {loading ? <Spin /> : (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert type="info" showIcon
            message="留空 = 走默认规则；填了就覆盖。改完必须重出「0吊牌.jpg」才生效。"
            description={note || undefined} />
          {KEYS.map((k) => (
            <div key={k}>
              <Text style={{ fontSize: 13 }}>{k}</Text>
              <div style={{ marginTop: 4 }}>
                {k === '面料成份' ? (
                  <Input.TextArea
                    rows={3}
                    value={vals[k] || ''}
                    placeholder={HINTS[k]}
                    onChange={(e) => setVals({ ...vals, [k]: e.target.value })}
                  />
                ) : (
                  <Input
                    value={vals[k] || ''}
                    placeholder={HINTS[k]}
                    onChange={(e) => setVals({ ...vals, [k]: e.target.value })}
                  />
                )}
              </div>
              <Text type="secondary" style={{ fontSize: 11 }}>{HINTS[k]}</Text>
            </div>
          ))}
          <Text type="secondary" style={{ fontSize: 11 }}>
            尺寸/底色/字距沿用母版（E84/E86/E87：吊牌参数已锁死，只换文字）。
          </Text>
        </Space>
      )}
    </Drawer>
  )
}
