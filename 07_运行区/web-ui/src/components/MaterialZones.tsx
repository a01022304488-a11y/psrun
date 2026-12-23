import React, { useCallback, useEffect, useRef, useState } from 'react'
import { App, Spin, Typography } from 'antd'
import { api, MaterialItem, withTok } from '../api'
import type { NewUploadMap } from './ImageSlotsUploader'

const { Text } = Typography

const IMG_EXTS = /\.(jpe?g|jpe|jfif|png|webp|tiff?|bmp|gif)$/i
const JUNK = new Set(['thumbs.db', 'desktop.ini', '.ds_store'])
function isImageName(name: string) {
  const b = String(name || '').trim()
  return !!b && !b.startsWith('.') && !JUNK.has(b.toLowerCase()) && IMG_EXTS.test(b)
}
function baseColor(c: string) {
  return String(c || '').trim().replace(/加绒$/, '').trim()
}

/** 拖入的 DataTransferItem → 递归读取文件夹里所有文件（webkitGetAsEntry，readEntries 需循环到空） */
function readEntryAll(entry: any): Promise<File[]> {
  return new Promise(resolve => {
    if (!entry) { resolve([]); return }
    if (entry.isFile) {
      entry.file((f: File) => resolve([f]), () => resolve([]))
      return
    }
    if (entry.isDirectory) {
      const reader = entry.createReader()
      const all: any[] = []
      const readMore = () => {
        reader.readEntries(async (ents: any[]) => {
          if (!ents || !ents.length) {
            const out: File[] = []
            for (const e of all) out.push(...await readEntryAll(e))
            resolve(out)
            return
          }
          all.push(...ents)
          readMore()
        }, () => resolve([]))
      }
      readMore()
      return
    }
    resolve([])
  })
}

async function collectDrop(dt: DataTransfer): Promise<File[]> {
  const entries: any[] = []
  const items = dt.items
  if (items && items.length) {
    for (let i = 0; i < items.length; i++) {
      const it = items[i]
      if (it.kind !== 'file') continue
      const ent = (it as any).webkitGetAsEntry ? (it as any).webkitGetAsEntry() : null
      if (ent) entries.push(ent)
    }
  }
  if (entries.length) {
    const out: File[] = []
    for (const e of entries) out.push(...await readEntryAll(e))
    if (out.length) return out
  }
  return Array.from(dt.files || [])
}

/** 2026-12-23 厅长：分类素材上传格（一一对应，不能串素材）
 *  · 视频图5 细节图（默认四宫格，4 张）→ 视频图5 (1..4).ext
 *  · SKU 素材（按颜色）→ <颜色>.ext
 *  · 详情页图片（多张 / 选文件夹）→ 详情页/详情图 (K).ext
 *  · 白底图 → 白底.ext ；透明图 → 透明.ext
 */
export default function MaterialZones({
  mode, need, colors, uploads, onUploadsChange, part = 'all',
}: {
  mode: 'new' | 'edit'
  need?: string
  colors: string[]
  uploads?: NewUploadMap
  onUploadsChange?: (v: NewUploadMap) => void
  /** all=全部；video5=只要「视频图5 细节图」（放在视频图5模板下方）；rest=其余分类 */
  part?: 'all' | 'video5' | 'rest'
}) {
  const { message } = App.useApp()
  const [editMap, setEditMap] = useState<Record<string, MaterialItem>>({})
  const [busy, setBusy] = useState<Record<string, boolean>>({})
  const [dragKey, setDragKey] = useState<string | null>(null)
  const [dragDetail, setDragDetail] = useState(false)
  const oneRef = useRef<HTMLInputElement | null>(null)
  const pendingOne = useRef<string>('')

  const loadEdit = useCallback(() => {
    if (mode !== 'edit' || !need) return
    api.reqMaterials(need).then(d => {
      const map: Record<string, MaterialItem> = {}
      Object.values(d.slots || {}).forEach((it: MaterialItem) => {
        const slot = String(it.slot || '')
        if (/^(视频图5细节:|SKU:|白底:|透明:|详情页:)/.test(slot)) map[slot] = it
      })
      setEditMap(map)
    }).catch(() => undefined)
  }, [mode, need])

  useEffect(() => { setEditMap({}); if (mode === 'edit') loadEdit() }, [loadEdit, mode])

  const has = (key: string) => mode === 'new' ? !!uploads?.[key] : !!editMap[key]
  const itemOf = (key: string): { name: string; url: string; path?: string } | null => {
    if (mode === 'new') {
      const u = uploads?.[key]
      return u ? { name: u.name, url: u.url } : null
    }
    const it = editMap[key]
    return it ? { name: it.name, url: withTok(it.url), path: it.path } : null
  }

  const putMany = async (files: File[], keyOf: (i: number, f: File) => string, doneMsg: (n: number) => void) => {
    const valid = files.filter(f => isImageName(f.name))
    const skipped = files.length - valid.length
    if (!valid.length) {
      if (skipped) message.warning(`已跳过 ${skipped} 个非图片/系统文件`)
      return
    }
    if (skipped) message.info(`跳过 ${skipped} 个非图片/系统文件，上传 ${valid.length} 张`)
    let ok = 0
    for (let i = 0; i < valid.length; i++) {
      const f = valid[i]
      const key = keyOf(i, f)
      try {
        if (mode === 'new') {
          const res = await api.stagingUpload([f])
          const it = res.items && res.items[0]
          if (!it || (res.skipped && res.skipped.length)) {
            message.error(`上传失败：${f.name}`)
            continue
          }
          const url = URL.createObjectURL(f)
          onUploadsChange?.({ ...(uploads || {}), [key]: { token: it.token, name: f.name, url } })
          ok++
        } else {
          if (!need) return
          const res = await api.reqMaterialUpload(need, key, f)
          setEditMap(prev => ({ ...prev, [key]: { ...res.item, slot: key } }))
          ok++
        }
      } catch (e: any) {
        message.error(`上传失败：${f.name}（${e?.message || e}）`)
      }
    }
    if (ok) doneMsg(ok)
  }

  const putOne = async (key: string, file: File) => {
    if (!isImageName(file.name)) {
      message.warning(`已跳过：${file.name} 不是支持的图片`)
      return
    }
    setBusy(p => ({ ...p, [key]: true }))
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
        message.success(`已上传（点「创建/保存」时写入素材目录）`)
      } else {
        if (!need) return
        const res = await api.reqMaterialUpload(need, key, file)
        setEditMap(prev => ({ ...prev, [key]: { ...res.item, slot: key } }))
        message.success(`已保存：${res.item.name}`)
      }
    } catch (e: any) {
      message.error('上传失败：' + (e?.message || e))
    } finally {
      setBusy(p => { const n = { ...p }; delete n[key]; return n })
    }
  }

  const removeKey = async (key: string) => {
    if (mode === 'new') {
      const cur = uploads?.[key]
      if (cur?.url && cur.url.startsWith('blob:')) URL.revokeObjectURL(cur.url)
      const nx: NewUploadMap = { ...(uploads || {}) }
      delete nx[key]
      onUploadsChange?.(nx)
      return
    }
    const it = editMap[key]
    if (!it || !need) return
    try {
      await api.reqMaterialDelete(need, it.path)
      setEditMap(prev => { const n = { ...prev }; delete n[key]; return n })
      message.success('已移到回收目录')
    } catch (e: any) {
      message.error('移除失败：' + (e?.message || e))
    }
  }

  // 空格子
  const Box = ({ keyName, label, wide }: { keyName: string; label?: string; wide?: boolean }) => {
    const cur = itemOf(keyName)
    const drag = dragKey === keyName
    const b = !!busy[keyName]
    const w = wide ? 96 : 64
    return (
      <div style={{ width: w, textAlign: 'center' }}>
        <div
          title={cur ? `${cur.name}（点击换图）` : `点击上传${label || ''}`}
          onClick={() => { if (b) return; pendingOne.current = keyName; oneRef.current?.click() }}
          onDragOver={e => { e.preventDefault(); e.stopPropagation(); setDragKey(keyName) }}
          onDragLeave={() => setDragKey(k => k === keyName ? null : k)}
          onDrop={e => {
            e.preventDefault(); e.stopPropagation(); setDragKey(null)
            const f = e.dataTransfer?.files?.[0]
            if (f) void putOne(keyName, f)
          }}
          style={{
            width: w, height: 64, borderRadius: 6, position: 'relative', overflow: 'hidden',
            border: '1px dashed ' + (drag ? '#1677ff' : cur ? '#d9d9d9' : '#bfbfbf'),
            background: drag ? '#e6f4ff' : cur ? '#fff' : '#fafafa',
            cursor: 'pointer', display: 'flex', flexDirection: 'column',
            alignItems: 'center', justifyContent: 'center',
          }}
        >
          {b ? <Spin size="small" /> : cur ? (
            <>
              <img src={cur.url} alt={label || keyName} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
              <span title="移除" onClick={e => { e.stopPropagation(); void removeKey(keyName) }}
                style={{
                  position: 'absolute', top: 1, right: 1, width: 16, height: 16, borderRadius: '50%',
                  background: 'rgba(0,0,0,.55)', color: '#fff', fontSize: 12, lineHeight: '15px', textAlign: 'center',
                }}>×</span>
            </>
          ) : (
            <div style={{ fontSize: 12, color: drag ? '#1677ff' : '#8c8c8c', lineHeight: 1.35 }}>
              <div style={{ fontSize: 18, lineHeight: 1 }}>+</div>
              <div>{drag ? '松手' : '上传'}</div>
            </div>
          )}
        </div>
        {label && <div style={{ fontSize: 11, color: '#8c8c8c', marginTop: 2 }}>{label}</div>}
      </div>
    )
  }

  const colorsBase = Array.from(new Set((colors || []).map(baseColor).filter(Boolean)))
  const detailKeys = Object.keys(mode === 'new' ? (uploads || {}) : editMap)
    .filter(k => k.startsWith('详情页:'))
    .sort((a, b) => Number(a.split(':')[1]) - Number(b.split(':')[1]))
  const nextDetailSeq = () => {
    const mx = detailKeys.reduce((m, k) => Math.max(m, Number(k.split(':')[1]) || 0), 0)
    return mx + 1
  }

  const uploadDetails = async (files: File[]) => {
    const start = nextDetailSeq()
    await putMany(files, (i) => `详情页:${start + i}`, n => message.success(`详情页图片已上传 ${n} 张（点「创建/保存」时写入素材目录）`))
  }

  // 2026-12-23 厅长：详情页要能上传整个文件夹 —— 动态建 input 并直接设 webkitdirectory property
  // （静态渲染的 <input webkitdirectory> 部分环境不生效 → 只能选文件、选不了文件夹）
  const pickMany = () => {
    const el = document.createElement('input')
    el.type = 'file'
    el.multiple = true
    el.accept = '.jpg,.jpeg,.jpe,.jfif,.png,.webp,.tif,.tiff,.bmp,.gif,image/*'
    el.style.display = 'none'
    el.onchange = () => {
      const fs = Array.from(el.files || [])
      el.remove()
      void uploadDetails(fs)
    }
    document.body.appendChild(el)
    el.click()
  }
  const pickFolder = () => {
    const el = document.createElement('input')
    el.type = 'file'
    el.multiple = true
    el.setAttribute('webkitdirectory', '')
    el.setAttribute('directory', '')
    ;(el as any).webkitdirectory = true
    ;(el as any).directory = true
    el.style.display = 'none'
    el.onchange = () => {
      const fs = Array.from(el.files || [])
      el.remove()
      if (!fs.length) return
      // 文件夹里可能混有子目录/非图；只保留图片（按相对路径自然序）
      const imgs = fs.filter(f => isImageName(f.name))
      const skipped = fs.length - imgs.length
      if (!imgs.length) { message.warning(`文件夹里没有图片（跳过 ${skipped} 个非图片文件）`); return }
      if (skipped) message.info(`文件夹共 ${fs.length} 个文件：图片 ${imgs.length} 张，跳过 ${skipped} 个非图片`)
      void uploadDetails(imgs)
    }
    document.body.appendChild(el)
    el.click()
  }

  // 2026-12-23 厅长：详情页可拖整个文件夹（或拖多张图片）进来上传
  const onDetailDrop = async (e: React.DragEvent) => {
    e.preventDefault()
    e.stopPropagation()
    setDragDetail(false)
    if (!e.dataTransfer) return
    const files = await collectDrop(e.dataTransfer)
    if (!files.length) {
      message.warning('没读到图片（文件夹为空或里面没有图片）')
      return
    }
    const imgs = files.filter(f => isImageName(f.name))
    const skipped = files.length - imgs.length
    if (!imgs.length) {
      message.warning(`拖入 ${files.length} 个文件，没有支持的图片`)
      return
    }
    if (skipped) message.info(`拖入 ${files.length} 个文件：图片 ${imgs.length} 张，跳过 ${skipped} 个非图片`)
    imgs.sort((a, b) => String((a as any).webkitRelativePath || a.name)
      .localeCompare(String((b as any).webkitRelativePath || b.name), 'zh-CN', { numeric: true }))
    await uploadDetails(imgs)
  }

  const secTitle: React.CSSProperties = { fontSize: 13, fontWeight: 600, marginTop: 12 }
  const secHint: React.CSSProperties = { fontSize: 12, color: '#8c8c8c', marginLeft: 8, fontWeight: 400 }

  return (
    <div>
      <input ref={oneRef} type="file" style={{ display: 'none' }}
        accept=".jpg,.jpeg,.jpe,.jfif,.png,.webp,.tif,.tiff,.bmp,.gif,image/*"
        onChange={e => {
          const fs = e.target.files
          const k = pendingOne.current
          e.target.value = ''
          const f = fs && fs[0]
          if (f) void putOne(k, f)
        }} />

      {/* 视频图5 细节图（默认四宫格） */}
      {part !== 'rest' && (
        <>
          <div style={secTitle}>视频图5 细节图<span style={secHint}>（默认四宫格，需要 4 张）</span></div>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 6 }}>
            {[1, 2, 3, 4].map(k => <Box key={k} keyName={`视频图5细节:${k}`} label={`细节${k}`} />)}
          </div>
        </>
      )}

      {part !== 'video5' && (
      <>
      {/* SKU 素材（按颜色） */}
      <div style={secTitle}>
        SKU 素材（按颜色）
        <span style={secHint}>每个颜色传 1 张即可 —— 加绒与常规共用这张</span>
      </div>
      {colorsBase.length ? (
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 6 }}>
          {colorsBase.map(c => <Box key={c} keyName={`SKU:${c}`} label={c} />)}
        </div>
      ) : (
        <div style={{ fontSize: 12, color: '#bfbfbf', marginTop: 4 }}>先在「颜色」里填颜色，这里会自动出对应的格子</div>
      )}

      {/* 详情页图片（多张 / 整个文件夹：点选或拖入） */}
      <div style={secTitle}>详情页图片<span style={secHint}>（拖多张 / 拖整个文件夹 / 选整个文件夹）</span></div>
      <div
        onDragEnter={e => {
          if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files')) {
            e.preventDefault(); e.stopPropagation(); setDragDetail(true)
          }
        }}
        onDragOver={e => {
          if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files')) {
            e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = 'copy'
          }
        }}
        onDragLeave={e => {
          e.stopPropagation()
          if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragDetail(false)
        }}
        onDrop={e => { void onDetailDrop(e) }}
        style={{
          display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 6, alignItems: 'flex-start',
          minHeight: 72, padding: 6, borderRadius: 8,
          border: '1px dashed ' + (dragDetail ? '#1677ff' : 'transparent'),
          background: dragDetail ? '#e6f4ff' : 'transparent',
          transition: 'background .12s',
        }}>
        {detailKeys.map(k => {
          const cur = itemOf(k)
          if (!cur) return null
          return (
            <div key={k} style={{ width: 64, textAlign: 'center' }}>
              <div style={{ width: 64, height: 64, borderRadius: 6, position: 'relative', overflow: 'hidden', border: '1px solid #d9d9d9' }}>
                <img src={cur.url} alt={cur.name} title={cur.name} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
                <span title="移除" onClick={() => void removeKey(k)}
                  style={{
                    position: 'absolute', top: 1, right: 1, width: 16, height: 16, borderRadius: '50%',
                    background: 'rgba(0,0,0,.55)', color: '#fff', fontSize: 12, lineHeight: '15px', textAlign: 'center', cursor: 'pointer',
                  }}>×</span>
              </div>
              <div style={{ fontSize: 11, color: '#8c8c8c', marginTop: 2, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{cur.name}</div>
            </div>
          )
        })}
        <div style={{ width: 64, textAlign: 'center' }}>
          <div onClick={() => pickMany()}
            style={{ width: 64, height: 64, borderRadius: 6, border: '1px dashed #bfbfbf', background: '#fafafa', cursor: 'pointer', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', fontSize: 12, color: '#8c8c8c', lineHeight: 1.35 }}>
            <div style={{ fontSize: 18, lineHeight: 1 }}>+</div><div>上传</div>
          </div>
        </div>
        <div style={{ width: 96, textAlign: 'center' }}>
          <div onClick={() => pickFolder()}
            style={{ width: 96, height: 64, borderRadius: 6, border: '1px dashed #bfbfbf', background: '#fafafa', cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 12, color: '#8c8c8c' }}>
            选整个文件夹
          </div>
        </div>
      </div>

      {/* 白底图 / 透明图 */}
      <div style={secTitle}>白底图</div>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 6 }}>
        <Box keyName="白底:main" label="白底图" />
      </div>
      <div style={secTitle}>透明图<span style={secHint}>（可选，不传则自动抠图）</span></div>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 6 }}>
        <Box keyName="透明:main" label="透明图" />
      </div>
      </>
      )}
    </div>
  )
}
