import React, { useCallback, useEffect, useRef, useState } from 'react'
import { App, Spin, Typography } from 'antd'
import { api, MaterialItem, withTok } from '../api'

const { Text } = Typography

/** 新建模式：key = `${prefix}:${slot}`（slot = 'main' 或 1..N）→ staging token + 本地预览 url */
export type NewUploadMap = Record<string, { token: string; name: string; url: string }>

const IMG_EXTS = /\.(jpe?g|jpe|jfif|png|webp|tiff?|bmp|gif)$/i
const JUNK = new Set(['thumbs.db', 'desktop.ini', '.ds_store'])

function isImageName(name: string) {
  const b = String(name || '').trim()
  return !!b && !b.startsWith('.') && !JUNK.has(b.toLowerCase()) && IMG_EXTS.test(b)
}

/** 哪些图位有「大图」格：主图1–5、视频图2–5（2026-12-23 厅长：视频图4/5 选模板后也要有大图框） */
function mainAllowed(prefix: string) {
  return /^(主图[1-5]|视频图[2-5])$/.test(prefix)
}

// 整页拖拽：拖到空白处不要打开图片，提示「把图片拖到具体的图位格子里」（全局只绑一次）
let _globalDropBound = false
let _globalMsg: any = null
function ensureGlobalDrop(message: any) {
  _globalMsg = message
  if (_globalDropBound) return
  _globalDropBound = true
  window.addEventListener('dragover', (e: DragEvent) => {
    if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files')) e.preventDefault()
  })
  window.addEventListener('drop', (e: DragEvent) => {
    if (e.defaultPrevented) return
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
      e.preventDefault()
      _globalMsg?.warning?.('把图片拖到具体的图位格子里')
    }
  })
}

type SlotDef = { local: string; kind: 'main' | 'aux'; label: string; w: number }

export default function ImageSlotsUploader({
  code, prefix, ratio = '1:1', mode, need, uploads, onUploadsChange, fallbackItems,
}: {
  code: string
  /** 图位前缀：主图1..5 / 视频图2..5 */
  prefix: string
  ratio?: '1:1' | '3:4'
  mode: 'new' | 'edit'
  /** 编辑模式必传 */
  need?: string
  /** 新建模式：父组件保存的上传暂存表 */
  uploads?: NewUploadMap
  onUploadsChange?: (v: NewUploadMap) => void
  /** 编辑模式可由父组件预载素材（可选，不传则自己拉） */
  fallbackItems?: Record<string, MaterialItem>
}) {
  const { message } = App.useApp()
  const [count, setCount] = useState(0)
  const [hasMain, setHasMain] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [uploading, setUploading] = useState<Record<string, boolean>>({})
  const [dragKey, setDragKey] = useState<string | null>(null)
  const [editMap, setEditMap] = useState<Record<string, MaterialItem>>({})
  const inputRef = useRef<HTMLInputElement | null>(null)
  const pendingLocal = useRef<string>('1')

  useEffect(() => {
    ensureGlobalDrop(message)
  }, [message])

  useEffect(() => {
    setCount(0)
    setHasMain(false)
    setLoaded(false)
    if (!code) {
      // 2026-12-23 厅长：不选模板（用默认模板 / 原图直出）时也要有「大图」上传格
      setHasMain(mainAllowed(prefix))
      setLoaded(true)
      return
    }
    let alive = true
    api.templateImageSlots(code, ratio)
      .then(r => {
        if (!alive) return
        setCount(Number(r.count) || 0)
        // SS 拼图模板按颜色取 SKU，不读单张大图；视频图4/5 的素材按颜色/多格取
        const isSS = /^SS\d/i.test(code)
        setHasMain(!!r.main && !isSS && mainAllowed(prefix))
        setLoaded(true)
      })
      .catch(() => { if (alive) { setCount(0); setHasMain(mainAllowed(prefix)); setLoaded(true) } })
    return () => { alive = false }
  }, [code, ratio, prefix])

  // 新建模式：模板槽位变化后，剔除已失效图位的暂存上传（防串素材）
  useEffect(() => {
    if (mode !== 'new' || !loaded || !onUploadsChange || !uploads) return
    const nx: NewUploadMap = { ...uploads }
    let changed = false
    Object.keys(nx).forEach(k => {
      if (!k.startsWith(prefix + ':')) return
      const local = k.slice(prefix.length + 1)
      if (local === 'main') {
        if (!hasMain) { delete nx[k]; changed = true }
        return
      }
      const n = Number(local)
      if (!Number.isInteger(n) || n < 1 || n > count) { delete nx[k]; changed = true }
    })
    if (changed) onUploadsChange(nx)
  }, [mode, loaded, hasMain, count, prefix, uploads, onUploadsChange])

  const loadEdit = useCallback(() => {
    if (mode !== 'edit' || !need) return
    api.reqMaterials(need).then(d => {
      const map: Record<string, MaterialItem> = {}
      Object.values(d.slots || {}).forEach((it: MaterialItem) => {
        if (it.prefix === prefix) map[it.slot || ''] = it
      })
      setEditMap(map)
    }).catch(() => undefined)
  }, [mode, need, prefix])

  useEffect(() => {
    setEditMap({})
    if (mode === 'edit') loadEdit()
  }, [loadEdit, mode])

  // 父组件已加载素材时同步（可选）
  useEffect(() => {
    if (mode !== 'edit' || !fallbackItems) return
    const map: Record<string, MaterialItem> = {}
    Object.values(fallbackItems).forEach((it: MaterialItem) => {
      if (it && it.prefix === prefix) map[it.slot || ''] = it
    })
    if (Object.keys(map).length) setEditMap(map)
  }, [fallbackItems, mode, prefix])

  const labelOf = (local: string) => (local === 'main' ? '大图' : `小图${local}`)

  const doUpload = async (local: string, file: File) => {
    if (!isImageName(file.name)) {
      message.warning(`已跳过：${file.name} 不是支持的图片`)
      return
    }
    const key = `${prefix}:${local}`
    const lb = labelOf(local)
    setUploading(prev => ({ ...prev, [local]: true }))
    try {
      if (mode === 'new') {
        const res = await api.stagingUpload([file])
        const it = res.items && res.items[0]
        if (!it || (res.skipped && res.skipped.length)) {
          message.error('上传失败：' + (res.skipped?.[0]?.reason || '未知原因'))
          return
        }
        const url = URL.createObjectURL(file)
        onUploadsChange?.({ ...(uploads || {}), [key]: { token: it.token, name: file.name, url } })
        message.success(`${prefix} ${lb} 已上传（点「创建/保存」时写入素材目录）`)
      } else {
        if (!need) return
        const res = await api.reqMaterialUpload(need, key, file)
        const item: MaterialItem = {
          ...res.item, slot: key, prefix,
          kind: local === 'main' ? 'main' : 'aux',
          index: local === 'main' ? 0 : Number(local),
        }
        setEditMap(prev => ({ ...prev, [key]: item }))
        message.success(`${prefix} ${lb} 已保存：${res.item.name}`)
      }
    } catch (e: any) {
      message.error('上传失败：' + (e?.message || e))
    } finally {
      setUploading(prev => {
        const n = { ...prev }
        delete n[local]
        return n
      })
    }
  }

  const handleFiles = async (local: string, fileList: FileList | File[] | null | undefined) => {
    const files = Array.from(fileList || [])
    if (!files.length) return
    const valid = files.filter(f => isImageName(f.name))
    const skipped = files.length - valid.length
    if (files.length > 1) {
      message.info(`每个格只收 1 张，已取第 1 张${skipped ? `（跳过 ${skipped} 个非图片/系统文件）` : ''}`)
    } else if (skipped) {
      message.warning(`已跳过：${files[0]?.name} 不是支持的图片（或系统垃圾文件）`)
      return
    }
    const f = valid[0]
    if (!f) {
      if (files.length > 1) message.warning(`已跳过 ${skipped} 个非图片/系统文件`)
      return
    }
    await doUpload(local, f)
  }

  const doRemove = async (local: string) => {
    const key = `${prefix}:${local}`
    const lb = labelOf(local)
    if (mode === 'new') {
      const cur = uploads?.[key]
      if (cur?.url) URL.revokeObjectURL(cur.url)
      const nx: NewUploadMap = { ...(uploads || {}) }
      delete nx[key]
      onUploadsChange?.(nx)
      return
    }
    const it = editMap[key]
    if (!it || !need) return
    try {
      await api.reqMaterialDelete(need, it.path)
      setEditMap(prev => {
        const n = { ...prev }
        delete n[key]
        return n
      })
      message.success(`${prefix} ${lb} 已移到回收目录`)
    } catch (e: any) {
      message.error('移除失败：' + (e?.message || e))
    }
  }

  if (!loaded) return null
  const defs: SlotDef[] = [
    ...(hasMain ? [{ local: 'main', kind: 'main' as const, label: `${prefix} 大图`, w: 96 }] : []),
    ...Array.from({ length: count }).map((_, i) => ({
      local: String(i + 1), kind: 'aux' as const, label: `小图${i + 1}`, w: 64,
    })),
  ]
  if (!defs.length) return null
  if (mode === 'edit' && !need) return null
  const total = defs.length
  const hasAux = defs.some(d => d.kind === 'aux')

  return (
    <div style={{ marginTop: 6 }}>
      <Text type="secondary" style={{ fontSize: 12 }}>
        {hasAux
          ? `${prefix} 素材（${total} 格${hasMain ? `：1 张大图 + ${count} 张小图` : `：${count} 张小图`}）· 点击上传或把图片拖进格子`
          : `${prefix} 大图 · 点击上传或把图片拖进格子${code ? '' : '（未选模板：用默认模板出图）'}`}
      </Text>
      <input ref={inputRef} type="file" style={{ display: 'none' }}
        accept=".jpg,.jpeg,.jpe,.jfif,.png,.webp,.tif,.tiff,.bmp,.gif,image/*"
        onChange={e => {
          const fs = e.target.files
          const local = pendingLocal.current
          e.target.value = ''
          void handleFiles(local, fs)
        }} />
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 4, alignItems: 'flex-end' }}>
        {defs.map(d => {
          const key = `${prefix}:${d.local}`
          const cur = mode === 'new' ? uploads?.[key] : editMap[key]
          const drag = dragKey === d.local
          const busy = !!uploading[d.local]
          const imgUrl = cur ? (mode === 'new' ? (cur as any).url : withTok(cur.url)) : ''
          return (
            <div key={d.local} style={{ width: d.w, textAlign: 'center' }}>
              <div
                title={cur ? `${cur.name}（点击换图）` : '点击选择图片'}
                onClick={() => { if (busy) return; pendingLocal.current = d.local; inputRef.current?.click() }}
                onDragOver={e => { e.preventDefault(); e.stopPropagation(); setDragKey(d.local) }}
                onDragLeave={() => setDragKey(k => (k === d.local ? null : k))}
                onDrop={e => {
                  e.preventDefault()
                  e.stopPropagation()
                  setDragKey(null)
                  void handleFiles(d.local, e.dataTransfer?.files)
                }}
                style={{
                  width: d.w, height: d.w, borderRadius: 6, position: 'relative', overflow: 'hidden',
                  border: '1px dashed ' + (drag ? '#1677ff' : cur ? '#d9d9d9' : '#bfbfbf'),
                  background: drag ? '#e6f4ff' : cur ? '#fff' : '#fafafa',
                  cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center',
                }}
              >
                {busy ? <Spin size="small" /> : cur ? (
                  <>
                    <img src={imgUrl} alt={d.label}
                      style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
                    <span
                      title="移除"
                      onClick={e => { e.stopPropagation(); void doRemove(d.local) }}
                      style={{
                        position: 'absolute', top: 1, right: 1, width: 16, height: 16, borderRadius: '50%',
                        background: 'rgba(0,0,0,.55)', color: '#fff', fontSize: 12,
                        lineHeight: '15px', textAlign: 'center',
                      }}>×</span>
                  </>
                ) : (
                  <div style={{ fontSize: d.kind === 'main' ? 13 : 12, color: drag ? '#1677ff' : '#8c8c8c' }}>
                    {drag ? '松手' : `上传${d.label}`}
                  </div>
                )}
              </div>
              <div style={{ fontSize: 11, color: d.kind === 'main' ? '#1677ff' : '#8c8c8c', marginTop: 2 }}>
                {d.label}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
