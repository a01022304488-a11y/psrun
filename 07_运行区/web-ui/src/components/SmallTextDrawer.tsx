import React, { useEffect, useMemo, useState } from 'react'
import {
  Drawer, Button, Space, Typography, Alert, Input, Switch, Tag, Spin, Checkbox,
  Empty, App as AntApp, Divider, InputNumber, Segmented
} from 'antd'
import { api, SmallLayer, SmallTextsResp } from '../api'

const { Text } = Typography

/** 除主标题外，模板上所有可见文字层 = 「小字」。这里是出图时的覆盖面板。 */
/** 2026-12-03 厅长：`color` = 人工指定字色（6 位 hex，无 #）；有值时整组一起改、优先于 E106 自动翻白 */
type Cfg = { v: string; vis: number; hide_back: string[]; color?: string }

function baseCode(m: string) {
  return String(m || '').replace(/_(?:3比4|2比3)$/, '')
}

/** 与后端 suite._VERTICAL_TITLE 同名单：只有这几个是双列竖排 */
const VERTICAL_MASTERS = new Set(['M16', 'M25', 'M34', 'M82'])

function boxOf(l: SmallLayer): number[] {
  return (l.bounds || {})['1比1'] || Object.values(l.bounds || {})[0] || [0, 0, 0, 0]
}
function cxOf(b: number[]) {
  return (Number(b[0] || 0) + Number(b[2] || 0)) / 2
}

/**
 * 2026-12-02 厅长（「图片下方的小字那里重填文案的那个不要弄得一个字一个字的分开」）：
 * 原来这里是「每个文字层 = 一个输入框」，M12 的标题 01/02/03/04 和下方 8 个文案层
 * 都是一层一个字 → 一排排单字框，顺序还按层名（01,02,04,03），看着像要逐字填。
 * 现在把**单字层按视觉行/列合并成一组**，一行一个输入框，保存时再按顺序拆回各层。
 */
type LayerGroup = {
  key: string
  layers: SmallLayer[]
  /** 组内每层能放几个字（单字层 = 1） */
  caps: number[]
  title: boolean
}

function isSingleChar(l: SmallLayer) {
  return Number(l.lines || 1) === 1 && String(l.orig || '').replace(/\s+/g, '').length === 1
}

function buildGroups(layers: SmallLayer[], master: string): LayerGroup[] {
  const singles = layers.filter(isSingleChar)
  const others = layers.filter((l) => !isSingleChar(l))
  const vertical = VERTICAL_MASTERS.has(baseCode(master))

  const items = singles.map((l, i) => ({ l, i, b: boxOf(l) }))
  const primary = (b: number[]) => (vertical ? cxOf(b) : Number(b[1] || 0))
  const sorted = [...items].sort((a, b) => primary(a.b) - primary(b.b) || a.i - b.i)
  const clusters: (typeof items)[] = []
  for (const it of sorted) {
    const last = clusters[clusters.length - 1]
    const tol = vertical ? 40 : Math.max(12, Number(it.l.size || 40) * 0.5)
    if (last && Math.abs(primary(it.b) - primary(last[0].b)) <= tol) last.push(it)
    else clusters.push([it])
  }

  const groups: LayerGroup[] = clusters.map((c) => {
    const ordered = [...c].sort((a, b) =>
      vertical ? Number(a.b[1] || 0) - Number(b.b[1] || 0) || a.i - b.i
        : Number(a.b[0] || 0) - Number(b.b[0] || 0) || a.i - b.i)
    const ls = ordered.map((x) => x.l)
    return {
      key: 'row:' + ls[0].layer,
      layers: ls,
      caps: ls.map(() => 1),
      title: ls.some((l) => !!l.title),
    }
  })

  for (const l of others) {
    groups.push({ key: 'one:' + l.layer, layers: [l], caps: [Math.max(1, String(l.orig || '').replace(/\s+/g, '').length)], title: !!l.title })
  }

  // 组间按视觉位置（上→下、左→右）；竖排按列从左到右
  groups.sort((a, b) => {
    const ba = boxOf(a.layers[0]); const bb = boxOf(b.layers[0])
    if (vertical) return cxOf(ba) - cxOf(bb) || Number(ba[1]) - Number(bb[1])
    return Number(ba[1]) - Number(bb[1]) || Number(ba[0]) - Number(bb[0])
  })
  return groups
}

/** 把整段文字按每层容量拆开 */
function splitByCaps(text: string, caps: number[]): string[] {
  const out: string[] = []
  let p = 0
  for (const c of caps) {
    out.push(text.slice(p, p + c))
    p += c
  }
  return out
}

/** 容量估算：以母版原文为标尺（原文宽度 ≡ bbox 宽），中文 1em / 英文 0.52em */
function charEm(ch: string) {
  return /[\u4e00-\u9fa5\u3000-\u303f\uff00-\uffef]/.test(ch) ? 1 : 0.52
}
function estW(s: string, size: number) {
  return Array.from(String(s || '')).reduce((a, c) => a + charEm(c), 0) * size
}
function pxOf(l: SmallLayer, s: string, line = 0) {
  const box = l.bounds['1比1'] || Object.values(l.bounds)[0] || [0, 0, 0, 0]
  const w = box[2] - box[0]
  const ol = String(l.orig || '').split('\n')
  const o = ol[Math.min(line, ol.length - 1)] || ol[0] || ''
  const base = estW(o, l.size) || l.size
  return { px: Math.round(estW(s, l.size) * (w / base)), w }
}

export default function SmallTextDrawer(props: {
  open: boolean
  need: string
  master: string
  file?: string
  onClose: () => void
  onChanged?: () => void
}) {
  const { open, need, master, file, onClose, onChanged } = props
  const { message, modal } = AntApp.useApp()
  const base = baseCode(master)

  const [loading, setLoading] = useState(false)
  const [spec, setSpec] = useState<SmallTextsResp | null>(null)
  const [vals, setVals] = useState<Record<string, string>>({})
  /** 合并组的输入草稿（整段文字）；为空则从各层值拼出来 */
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [show, setShow] = useState<Record<string, boolean>>({})
  const [backsOn, setBacksOn] = useState<Record<string, boolean>>({})
  const [pre, setPre] = useState<Set<string>>(new Set())
  const [preNote, setPreNote] = useState('')
  const [impact, setImpact] = useState<{ label: string; master: string; file?: string }[]>([])
  // 2026-12-02 厅长：默认只重出当前这张；同母版其它图要手动勾选
  const [syncAll, setSyncAll] = useState(false)
  const [saving, setSaving] = useState(false)
  const [ratio] = useState('1比1')
  // 2026-11-26 厅长：改文案的同时可以挪大图（正=右移、负=左移，0=不挪）
  // 2026-12-03 厅长：字体颜色 —— 取色器 + 每组勾选，点「应用颜色」统一写入（整组一起改）
  const [pickColor, setPickColor] = useState<string>('#FFFFFF')
  const [colorSel, setColorSel] = useState<Set<string>>(new Set())
  const [layerColor, setLayerColor] = useState<Record<string, string>>({})

  useEffect(() => {
    if (!open || !base) return
    let alive = true
    setLoading(true)
    setDraft({})                  // 合并组草稿也重置，值从各层重新拼
    setColorSel(new Set())        // 改色勾选重置
    ;(async () => {
      try {
        const [sp, req] = await Promise.all([
          api.smalltexts(base),
          api.req(need).catch(() => null as any)
        ])
        if (!alive) return
        setSpec(sp)
        let allSaved: any = {}
        try { allSaved = JSON.parse(req?.small_texts || '{}') || {} } catch { allSaved = {} }
        const saved: Record<string, Cfg> = allSaved[base] || {}
        // 2026-12-04：字色按**具体图**存（M05_3比4 / M05_2比3），文案仍按母版族（M05）共用。
        // 原来色也塞在 base 里 → 改视频图1 的色会连主图1 一起改。
        const savedColor: Record<string, any> = (master && master !== base ? (allSaved[master] || {}) : {})
        const nextV: Record<string, string> = {}
        const nextShow: Record<string, boolean> = {}
        const nextBack: Record<string, boolean> = {}
        const nextColor: Record<string, string> = {}
        sp.layers.forEach((l) => {
          const c = saved[l.layer]
          nextV[l.layer] = c ? String(c.v || '') : ''
          nextShow[l.layer] = c ? Number(c.vis ?? 1) !== 0 : true
          nextBack[l.layer] = true
          const cc = (c as Cfg)?.color || savedColor[l.layer]?.color
          if (cc) nextColor[l.layer] = String(cc).replace('#', '').toUpperCase()
        })
        setVals(nextV); setShow(nextShow); setBacksOn(nextBack); setPre(new Set()); setPreNote('')
        setLayerColor(nextColor)

        // 没有存过 → 预填「最近一次同母版」
        if (!Object.keys(saved).length && sp.layers.length) {
          try {
            const rc = await api.smalltextsRecent(base, need)
            if (!alive) return
            if (rc.need && Object.keys(rc.layers || {}).length) {
              const p = new Set<string>()
              const v2 = { ...nextV }
              sp.layers.forEach((l) => {
                const c = (rc.layers as any)[l.layer]
                const v = typeof c === 'string' ? c : c?.v
                if (v && String(v).trim()) { v2[l.layer] = String(v); p.add(l.layer) }
              })
              setVals(v2); setPre(p)
              setPreNote(`已套用需求 ${rc.need}（${String(rc.at || '').slice(5, 16)}）在同一母版填过的小字 · ${p.size} 层`)
            }
          } catch { /* 预填失败不影响手填 */ }
        }

        const im = await api.requirementImpact(need, base).catch(() => null)
        if (alive && im) setImpact(im.files || [])
      } catch (e: any) {
        if (alive) message.error('读取小字层失败：' + (e?.message || e))
      } finally { if (alive) setLoading(false) }
    })()
    return () => { alive = false }
  }, [open, base, need])

  const groups = useMemo(
    () => (spec ? buildGroups(spec.layers, master) : []),
    [spec, master]
  )

  const dirty = useMemo(() => {
    if (!spec) return false
    return spec.layers.some((l) => String(vals[l.layer] || '').trim() || show[l.layer] === false)
  }, [spec, vals, show])

  const overList = useMemo(() => {
    if (!spec) return [] as string[]
    const out: string[] = []
    // 合并组：整段超出总容量（保存时只取前 N 字，先在这里提示）
    for (const g of groups) {
      if (g.layers.length === 1) continue
      if (g.layers.every((l) => show[l.layer] === false)) continue
      const cap = g.caps.reduce((a, b) => a + b, 0)
      const v = draft[g.key] !== undefined
        ? draft[g.key]
        : g.layers.map((l) => vals[l.layer] || '').join('')
      if (v.length > cap) {
        out.push(`${g.layers[0].layer.replace('（可编辑）', '')} 等 ${g.layers.length} 层（${v.length}/${cap} 字）`)
      }
    }
    // 单层：按 bbox 估宽（合并组里的层已由上面按总容量判断，这里跳过）
    const merged = new Set<string>()
    groups.filter((g) => g.layers.length > 1).forEach((g) => g.layers.forEach((l) => merged.add(l.layer)))
    spec.layers.filter((l) => {
      if (merged.has(l.layer)) return false
      if (show[l.layer] === false) return false
      const v = vals[l.layer] || ''
      if (!v.trim()) return false
      return String(v).split('\n').some((s, i) => {
        const { px, w } = pxOf(l, s, i)
        return px > w * 1.05
      })
    }).forEach((l) => out.push(l.layer))
    return out
  }, [spec, vals, show, groups, draft])

  const previewBox = spec?.canvas?.[ratio] || [800, 800]
  const layersForPreview = spec?.layers || []

  /** 组当前色（取组内第一个有值的层） */
  const groupHex = (g: LayerGroup) => g.layers.map((x) => layerColor[x.layer]).find(Boolean) || ''

  const toggleColorGroup = (key: string, on: boolean) => {
    const s = new Set(colorSel)
    if (on) s.add(key); else s.delete(key)
    setColorSel(s)
  }

  /** 2026-12-03 厅长：整组一起改色 —— 勾选的组内**每一层**都写同一个色，杜绝只改一两个字 */
  const applyColorTo = (sel: Set<string>) => {
    const hex = pickColor.replace('#', '').toUpperCase()
    const nv = { ...layerColor }
    let n = 0
    groups.forEach((g) => {
      if (!sel.has(g.key)) return
      g.layers.forEach((l) => { nv[l.layer] = hex })
      n += g.layers.length
    })
    setLayerColor(nv)
    return { nv, hex, n }
  }

  const applyColor = () => {
    const hex = pickColor.replace('#', '').toUpperCase()
    if (!/^[0-9A-F]{6}$/.test(hex)) { message.warning('色值格式不对'); return }
    if (!colorSel.size) { message.warning('先勾选要改色的文案组'); return }
    const { n } = applyColorTo(colorSel)
    message.success(`已给 ${colorSel.size} 组（${n} 层）设为 #${hex}；点「保存并重出」生效`)
  }

  const clearColor = () => {
    if (!colorSel.size) { message.warning('先勾选要清除的文案组'); return }
    const nv = { ...layerColor }
    groups.forEach((g) => {
      if (!colorSel.has(g.key)) return
      g.layers.forEach((l) => { delete nv[l.layer] })
    })
    setLayerColor(nv)
    setColorSel(new Set())
  }

  const doSave = async (andRerun: boolean, colorMap: Record<string, string> = layerColor) => {
    if (!spec) return
    setSaving(true)
    try {
      const req = await api.req(need)
      let all: any = {}
      try { all = JSON.parse(req.small_texts || '{}') || {} } catch { all = {} }
      const mine: Record<string, Cfg> = {}
      const mineColor: Record<string, { color: string }> = {}
      spec.layers.forEach((l) => {
        const v = String(vals[l.layer] || '')
        const vis = show[l.layer] === false ? 0 : 1
        const col = colorMap[l.layer]
        // 文案 / 隐藏按母版族存（三比例共用）
        if (v.trim() || vis === 0) {
          mine[l.layer] = {
            v, vis,
            hide_back: vis === 0 && (l.backs || []).length && backsOn[l.layer] !== false
              ? l.backs : []
          }
        }
        // 2026-12-04：字色按**具体图**存（master 带比例），不许串到同母版其它图
        if (col) mineColor[l.layer] = { color: col }
      })
      if (Object.keys(mine).length) all[base] = mine
      else delete all[base]
      const colorKey = master && master !== base ? master : base
      if (Object.keys(mineColor).length) {
        if (colorKey === base) {
          const m = { ...(all[base] || {}) }
          Object.entries(mineColor).forEach(([k, v]) => { m[k] = { ...(m[k] || {}), ...v } })
          all[base] = m
        } else {
          all[colorKey] = mineColor
        }
      } else if (colorKey !== base) {
        delete all[colorKey]
      }
      await api.updateReq(need, { small_texts: JSON.stringify(all) })
      const _nT = Object.keys(mine).length
      const _nC = Object.keys(mineColor).length
      message.success((_nT || _nC)
        ? `已保存：${file || base} 的 ${_nT} 层小字${_nC ? ` + ${_nC} 层字色` : ''}（只对需求 ${need} 生效）`
        : `已清空：需求 ${need} 的 ${base} 小字回到「不覆盖」`)
      onChanged?.()
      if (andRerun) {
        // 2026-12-04：默认只重出**当前这张**（原来取 impact[0] = 主图1，
        // 从视频图1 打开抽屉也会重出主图1 → 看起来「改色没生效」）。
        const _stem = String(file || '').replace(/\.(jpe?g|png)$/i, '')
        const _pick = impact.filter((f) => {
          if (!_stem) return false
          if (f.file && f.file === file) return true
          return String(f.label || '').split('（')[0].trim() === _stem
        })
        const files = syncAll && impact.length ? impact
          : (_pick.length ? _pick.slice(0, 1) : impact.slice(0, 1))
        if (!files.length) {
          message.warning('还没有计划文件，先跑一次「整套出图」或「预检」')
        } else {
          const dx: number | null = null   // 2026-12-15：位移已拆到独立「位移」按钮（DxDrawer）
          const busy: string[] = []
          for (const f of files) {
            try {
              // eslint-disable-next-line no-await-in-loop
              const r = await api.rerun(need, f.label, dx)
              // 2026-12-03：这张正在跑 → 位移没生效，必须如实提示，不能报「已入队」
              if (r?.running) busy.push(f.label)
            } catch (e: any) {
              message.error(`重出「${f.label}」失败：${e?.message || e}`)
            }
          }
          const okN = files.length - busy.length
          if (okN > 0) {
            message.success(`已入队重出 ${okN} 张：${files.filter((f) => !busy.includes(f.label))
              .map((f) => f.label).join(' / ')}`
              + (dx ? `（底图主体${dx > 0 ? '右' : '左'}移 ${Math.abs(dx)}px）` : ''))
          }
          if (busy.length) {
            message.warning(`${busy.join(' / ')} 正在跑，本次位移没生效；等它跑完再点一次「保存并重出」`)
          }
        }
      }
      onClose()
    } catch (e: any) {
      message.error('保存失败：' + (e?.message || e))
    } finally { setSaving(false) }
  }

  const askSave = (andRerun: boolean) => {
    // 2026-12-04：勾了「改色」却没点「应用颜色」→ 保存前拦一下（需求 1000007 就是这样没生效）
    const pending = groups.filter((g) => colorSel.has(g.key) && !groupHex(g))
    if (pending.length) {
      modal.confirm({
        title: `${pending.length} 组勾了「改色」但还没应用颜色`,
        content: `要按当前色 ${pickColor.toUpperCase()} 应用后再保存吗？`,
        okText: '应用并保存', cancelText: '返回',
        onOk: () => {
          const hex = pickColor.replace('#', '').toUpperCase()
          const nv = { ...layerColor }
          pending.forEach((g) => g.layers.forEach((l) => { nv[l.layer] = hex }))
          setLayerColor(nv)
          void doSave(andRerun, nv)
        }
      })
      return
    }
    if (!overList.length) { doSave(andRerun); return }
    modal.confirm({
      title: `${overList.length} 处超字数`,
      content: `超出的层：${overList.map((x) => x.replace('（可编辑）', '')).join('、')}。`
        + '出图时会被压字号（QC 会报 E170），仍要保存吗？',
      okText: '仍要保存', cancelText: '回去改',
      onOk: () => doSave(andRerun)
    })
  }

  return (
    <Drawer
      open={open} onClose={onClose} width={480}
      title={<Space size={8}>
        <Text strong>{file || base}</Text>
        <Tag>{master || base}</Tag>
        <Text type="secondary" style={{ fontSize: 12 }}>模板小字 · 只对本需求生效</Text>
      </Space>}
      footer={
        <Space style={{ display: 'flex', justifyContent: 'flex-end' }} size={8}>
          <Checkbox checked={syncAll} onChange={(e) => setSyncAll(e.target.checked)}>
            同母版 {Math.max(0, impact.length - 1)} 张一起重出
          </Checkbox>
          <Button onClick={() => askSave(false)} loading={saving} disabled={!spec}>只保存</Button>
          <Button type="primary" onClick={() => askSave(true)} loading={saving} disabled={!spec}>
            保存并重出
          </Button>
        </Space>
      }>
      {String(master || '').toUpperCase().startsWith('S') && (
        <Alert type="warning" showIcon style={{ marginBottom: 8 }}
          message="上衣模板：支持改文案 / 显隐；「字色」暂不生效（后续补）" />
      )}
      {loading ? <Spin /> : !spec ? <Empty description="读不到小字层" /> : (
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          {/* 2026-12-03 厅长：字体颜色 —— 勾选文案组 + 取色器，点「应用颜色」整组统一改 */}
          <div style={{ padding: '8px 10px', background: '#fafafa', borderRadius: 6 }}>
            <Space size={8} wrap align="center">
              <Text style={{ fontSize: 12 }}>字体颜色</Text>
              <input type="color" value={pickColor}
                onChange={(e) => setPickColor(e.target.value.toUpperCase())}
                style={{
                  width: 36, height: 26, border: '1px solid #d9d9d9', borderRadius: 4,
                  padding: 2, background: '#fff', cursor: 'pointer'
                }} />
              <Text code style={{ fontSize: 11 }}>{pickColor.toUpperCase()}</Text>
              <Button size="small" type="primary" disabled={!colorSel.size} onClick={applyColor}>
                应用颜色{colorSel.size ? `（${colorSel.size} 组）` : ''}
              </Button>
              <Button size="small" disabled={!colorSel.size} onClick={clearColor}>清除改色</Button>
            </Space>
            <div style={{ fontSize: 11, color: '#8c8c8c', marginTop: 4 }}>
              先勾选下面文案组的「改色」，再点应用颜色 —— 组内所有字一起改，不动字号/位置
            </div>
          </div>
          {preNote && (
            <Alert type="info" showIcon
              message={<Space size={6} wrap>
                <span>{preNote}</span>
                <Button size="small" type="link" style={{ padding: 0 }}
                  onClick={() => { setVals({}); setPre(new Set()); setPreNote('') }}>整组清除</Button>
              </Space>} />
          )}
          {!spec.layers.length && (
            <Alert type="info" showIcon message="这个母版没有可手改的小字层"
              description="文字都由规则生成（卖点 / 英文池 / 标签）。" />
          )}

          {spec.layers.length > 0 && (
            <Text type="secondary" style={{ fontSize: 11, textAlign: 'center', display: 'block' }}>
              版面示意：主标题按本单文案填充，这里只画母版原文与位置。
              层名是母版命名，图上文字由卖点/规则生成，可能与层名不同（例：层名「保暖」→ 图上「舒适」）
            </Text>
          )}
          {spec.layers.length > 0 && (
            <div style={{
              position: 'relative', width: 240, margin: '0 auto',
              aspectRatio: `${previewBox[0]} / ${previewBox[1]}`,
              background: '#f7f8fa', border: '1px solid #f0f1f2', borderRadius: 6, overflow: 'hidden'
            }}>
              <div style={{ position: 'absolute', left: '10%', top: '8%', width: '42%', height: '84%',
                background: 'repeating-linear-gradient(45deg,#eceef1,#eceef1 6px,#f3f4f6 6px,#f3f4f6 12px)',
                borderRadius: 3 }} />
              {(spec.readonly || []).map((r) => {
                const box = (r.bounds || {})[ratio] || [0, 0, 0, 0]
                if (!box[2]) return null
                return (
                  <div key={r.layer} style={{
                    position: 'absolute',
                    left: `${(box[0] / previewBox[0]) * 100}%`,
                    top: `${(box[1] / previewBox[1]) * 100}%`,
                    fontSize: Math.max(7, (r.size / previewBox[0]) * 240),
                    lineHeight: 1.05, whiteSpace: 'pre',
                    color: r.kind === 'T' ? '#111' : '#c0c4cc',
                    fontWeight: r.kind === 'T' ? 700 : 400
                  }}>{r.orig || ''}</div>
                )
              })}
              {layersForPreview.map((l) => {
                const box = l.bounds[ratio] || [0, 0, 0, 0]
                if (show[l.layer] === false) return null
                const v = vals[l.layer] || l.orig
                const isBack = /胶囊|底条|色块/.test(l.backs?.[0] || '')
                const lc = layerColor[l.layer]
                return (
                  <React.Fragment key={l.layer}>
                    {isBack && (l.backs || []).map((b) => (
                      <div key={b} style={{
                        position: 'absolute',
                        left: `${(Math.max(0, box[0] - 16) / previewBox[0]) * 100}%`,
                        top: `${(Math.max(0, box[1] - 10) / previewBox[1]) * 100}%`,
                        width: `${((box[2] - box[0] + 32) / previewBox[0]) * 100}%`,
                        height: `${((box[3] - box[1] + 20) / previewBox[1]) * 100}%`,
                        background: '#ffd400', borderRadius: 2
                      }} />
                    ))}
                    <div style={{
                      position: 'absolute',
                      left: `${(box[0] / previewBox[0]) * 100}%`,
                      top: `${(box[1] / previewBox[1]) * 100}%`,
                      fontSize: Math.max(8, (l.size / previewBox[0]) * 240),
                      lineHeight: 1.15, whiteSpace: 'pre',
                      color: lc ? `#${lc}` : '#111',
                      textShadow: lc && /^F/i.test(lc) ? '0 0 2px #666' : 'none'
                    }}>{v}</div>
                  </React.Fragment>
                )
              })}
            </div>
          )}

          {groups.map((g) => {
            // 单字层按行/列合并：一行一个输入框（整段填，保存时拆回各层）
            if (g.layers.length > 1) {
              const gval = draft[g.key] !== undefined
                ? draft[g.key]
                : g.layers.map((x) => vals[x.layer] || '').join('')
              const gcap = g.caps.reduce((a, b) => a + b, 0)
              const goff = g.layers.every((x) => show[x.layer] === false)
              const gpre = g.layers.some((x) => pre.has(x.layer))
              const gover = gval.length > gcap
              const names = g.layers.map((x) => x.layer.replace('（可编辑）', ''))
              return (
                <div key={g.key} style={{
                  border: '1px solid #eef0f3', borderRadius: 8,
                  background: goff ? '#fafbfc' : '#fff', opacity: goff ? 0.85 : 1
                }}>
                  <div style={{ padding: '6px 10px', borderBottom: '1px solid #f5f6f7',
                    display: 'flex', alignItems: 'center', gap: 8 }}>
                    <Text style={{ fontSize: 13 }} delete={goff}>
                      {names[0].replace(/-\d+$/, '')}
                    </Text>
                    {g.title && <Tag color="blue" style={{ marginInlineEnd: 0 }}>主标题</Tag>}
                    <Tag style={{ marginInlineEnd: 0 }}>{g.layers.length} 层合并</Tag>
                    <Text type="secondary" style={{ fontSize: 11, marginLeft: 'auto' }}>
                      {g.layers[0].size.toFixed(2)}pt · 共 {gcap} 字
                    </Text>
                    <Checkbox checked={colorSel.has(g.key)}
                      onChange={(e) => toggleColorGroup(g.key, e.target.checked)}>
                      <span style={{ fontSize: 12 }}>改色</span>
                    </Checkbox>
                    {groupHex(g) && (
                      <span title={'#' + groupHex(g)} style={{
                        width: 14, height: 14, borderRadius: 3, display: 'inline-block',
                        background: '#' + groupHex(g), border: '1px solid #d9d9d9'
                      }} />
                    )}
                  </div>
                  <div style={{ padding: '8px 10px' }}>
                    <Input size="small" disabled={goff} value={gval}
                      placeholder={g.layers.map((x) => x.orig).join('')}
                      status={gover ? 'error' : undefined}
                      style={gpre ? { borderStyle: 'dashed' } : undefined}
                      onChange={(e) => {
                        const raw = e.target.value.replace(/\s+/g, '')
                        setDraft((d) => ({ ...d, [g.key]: raw }))
                        const parts = splitByCaps(raw, g.caps)
                        const nv = { ...vals }
                        g.layers.forEach((x, i) => { nv[x.layer] = parts[i] || '' })
                        setVals(nv)
                        const p = new Set(pre); g.layers.forEach((x) => p.delete(x.layer)); setPre(p)
                      }} />
                    <div style={{ fontSize: 11, color: gover ? '#cf1322' : '#8c8c8c', marginTop: 2 }}>
                      共 {gval.length} / {gcap} 字
                      {gover ? `（超 ${gval.length - gcap} 字，出图只取前 ${gcap} 字）` : ''}
                      {' · 出图时按视觉顺序拆到 '}
                      {names.length <= 3 ? names.join(' / ') : `${names.length} 个文字层`}
                    </div>
                    <Space size={12} style={{ marginTop: 2 }}>
                      <Space size={4}>
                        <Switch size="small" checked={!goff}
                          onChange={(ck) => {
                            const ns = { ...show }
                            g.layers.forEach((x) => { ns[x.layer] = ck })
                            setShow(ns)
                          }} />
                        <Text style={{ fontSize: 12 }}>显示这几层</Text>
                      </Space>
                      <Text type="secondary" style={{ fontSize: 11 }}>
                        原文：{g.layers.map((x) => x.orig).join('')}
                      </Text>
                    </Space>
                  </div>
                </div>
              )
            }

            const l = g.layers[0]
            const isOff = show[l.layer] === false
            const v = vals[l.layer] || ''
            const isPre = pre.has(l.layer)
            return (
              <div key={l.layer} style={{
                border: '1px solid #eef0f3', borderRadius: 8,
                background: isOff ? '#fafbfc' : '#fff', opacity: isOff ? 0.85 : 1
              }}>
                <div style={{ padding: '6px 10px', borderBottom: '1px solid #f5f6f7',
                  display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Text style={{ fontSize: 13 }} delete={isOff}>{l.layer.replace('（可编辑）', '')}</Text>
                  {l.title && <Tag color="blue" style={{ marginInlineEnd: 0 }}>主标题</Tag>}
                  {!l.title && l.auto && <Tag color="gold" style={{ marginInlineEnd: 0 }}>自动填</Tag>}
                  <Text type="secondary" style={{ fontSize: 11, marginLeft: 'auto' }}>
                    {l.size.toFixed(2)}pt · {l.lines} 行
                  </Text>
                  <Checkbox checked={colorSel.has(g.key)}
                    onChange={(e) => toggleColorGroup(g.key, e.target.checked)}>
                    <span style={{ fontSize: 12 }}>改色</span>
                  </Checkbox>
                  {groupHex(g) && (
                    <span title={'#' + groupHex(g)} style={{
                      width: 14, height: 14, borderRadius: 3, display: 'inline-block',
                      background: '#' + groupHex(g), border: '1px solid #d9d9d9'
                    }} />
                  )}
                </div>
                <div style={{ padding: '8px 10px' }}>
                  {Array.from({ length: l.lines }).map((_, i) => {
                    const cur = String(v || '').split('\n')[i] || ''
                    const { px, w } = pxOf(l, cur || String(l.orig).split('\n')[i] || '', i)
                    const over = !!cur && px > w * 1.05
                    return (
                      <div key={i} style={{ marginBottom: 6 }}>
                        {l.lines > 1 && <Text type="secondary" style={{ fontSize: 11 }}>第 {i + 1} 行</Text>}
                        <Input size="small" disabled={isOff} value={cur}
                          placeholder={String(l.orig).split('\n')[i] || l.orig}
                          status={over ? 'error' : undefined}
                          style={isPre ? { borderStyle: 'dashed' } : undefined}
                          onChange={(e) => {
                            const arr = String(vals[l.layer] || '').split('\n')
                            while (arr.length < l.lines) arr.push('')
                            arr[i] = e.target.value
                            setVals({ ...vals, [l.layer]: arr.join('\n').replace(/\n+$/, '') })
                            const p = new Set(pre); p.delete(l.layer); setPre(p)
                          }} />
                        <div style={{ fontSize: 11, color: over ? '#cf1322' : '#8c8c8c', marginTop: 2 }}>
                          ≈ {px} / 母版 {w} px
                          {over ? `（超 ${px - w}，会压字号）` : ''}
                          {isPre ? ' · 沿用上次'
                            : (cur ? ' · 本单填写'
                              : (l.title ? ' · 留空 = 跟随本单「主图文案」'
                                : (l.auto ? ' · 留空 = 跟随规则（引擎自动填）' : ' · 留空 = 不覆盖')))}
                        </div>
                      </div>
                    )
                  })}
                  <Space size={12} style={{ marginTop: 2 }}>
                    <Space size={4}>
                      <Switch size="small" checked={!isOff}
                        onChange={(ck) => setShow({ ...show, [l.layer]: ck })} />
                      <Text style={{ fontSize: 12 }}>显示这层</Text>
                    </Space>
                    <Text type="secondary" style={{ fontSize: 11 }}>
                      原文：{String(l.orig).replace(/\n/g, ' / ')}
                    </Text>
                  </Space>
                  {isOff && (l.backs || []).length > 0 && (
                    <Alert style={{ marginTop: 8, padding: '4px 8px' }} type="warning" showIcon
                      message={<Space size={6} wrap>
                        <span>检测到底衬：{l.backs.join('、')}</span>
                        <Checkbox checked={backsOn[l.layer] !== false}
                          onChange={(e) => setBacksOn({ ...backsOn, [l.layer]: e.target.checked })}>
                          一起隐藏
                        </Checkbox>
                      </Space>} />
                  )}
                </div>
              </div>
            )
          })}

          {spec.readonly.length > 0 && (
            <>
              <Divider style={{ margin: '4px 0' }}>只读层（主标题 / 火焰组内文字）</Divider>
              <Space size={[6, 6]} wrap>
                {spec.readonly.map((r) => (
                  <Tag key={r.layer} color={r.kind === 'T' ? 'blue' : 'default'}>
                    {r.layer.replace('（可编辑）', '')} · {r.size.toFixed(0)}pt
                    {r.kind === 'T' ? ' 主标题' : (r.kind === 'A1' ? ' 火焰组内·只读' : ' 自动填')}
                  </Tag>
                ))}
              </Space>
            </>
          )}

          {impact.length > 0 && (
            <Text type="secondary" style={{ fontSize: 12 }}>
              本单用 {base} 的图：{impact.map((f) => f.label.replace(/（.*$/, '')).join(' / ')}
              （改一处这几张一起变）
            </Text>
          )}
          {!impact.length && (
            <Text type="secondary" style={{ fontSize: 12 }}>
              还没读到本单的计划，重出时会按母版自动匹配。
            </Text>
          )}
          {dirty && <Text type="warning" style={{ fontSize: 12 }}>有未保存的改动</Text>}
        </Space>
      )}
    </Drawer>
  )
}
