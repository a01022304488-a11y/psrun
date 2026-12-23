import React, { useEffect, useRef, useState } from 'react'
import { Layout, Menu, Badge, Tag, Space, Select, Tooltip, Tabs, Typography, Dropdown, App as AntApp } from 'antd'
import { setActivePath } from './activePath'
import {
  PictureOutlined, ThunderboltOutlined, ShopOutlined, AppstoreOutlined, SettingOutlined, ReloadOutlined, BookOutlined,
  ControlOutlined, UnorderedListOutlined, HistoryOutlined, RobotOutlined,
  SafetyCertificateOutlined, VideoCameraOutlined, TeamOutlined, LogoutOutlined,
  TagsOutlined, BarChartOutlined, PushpinOutlined, FileTextOutlined
} from '@ant-design/icons'
import { Routes, Route, Navigate, useNavigate, useLocation, useParams } from 'react-router-dom'
import { api, Health, AuthUser, getToken, setToken, setUnauthorizedHandler } from './api'
import Requirements from './pages/Requirements'
import Stats from './pages/Stats'
import ListingInfo from './pages/ListingInfo'
import NewListing from './pages/NewListing'
import { ListingDetail } from './pages/ListingAutomationDetail'
import NewRequirement from './pages/NewRequirement'
import Audit from './pages/Audit'
import LLM from './pages/LLM'
import JobDetail from './pages/JobDetail'
import Templates from './pages/Templates'
import System from './pages/System'
import Handbook from './pages/Handbook'
import Rules from './pages/Rules'
import Config from './pages/Config'
import SingleShot from './pages/SingleShot'
import SuitStudio from './pages/SuitStudio'
import SuitRequirements from './pages/SuitRequirements'
import SuitNew from './pages/SuitNew'
import SuitDetail from './pages/SuitDetail'
import Stores from './pages/Stores'
import VideoStudio from './pages/VideoStudio'
import Perm from './pages/Perm'
import Login from './pages/Login'

const { Header, Sider, Content } = Layout
const { Text } = Typography

const OPERATORS = ['美工A', '美工B', '美工C', '运维']

// 侧栏菜单 = 页签的标题来源。点菜单 → 顶部开一个页签（同一路由不重复开），点 × 才关。
const MENU = [
  { key: 'requirements', path: '/requirements', label: '需求清单', icon: <UnorderedListOutlined /> },
  { key: 'stats', path: '/stats', label: '成品统计', icon: <BarChartOutlined /> },
  { key: 'listing', path: '/listing', label: '上架信息', icon: <TagsOutlined /> },
  { key: 'single', path: '/single', label: '单张出图', icon: <ThunderboltOutlined /> },
  { key: 'suit', path: '/suit', label: '套装需求清单', icon: <AppstoreOutlined /> },
  { key: 'video', path: '/video', label: '视频制作', icon: <VideoCameraOutlined /> },
  { key: 'stores', path: '/stores', label: '档口编码', icon: <ShopOutlined /> },
  { key: 'templates', path: '/templates', label: '母版库预览', icon: <AppstoreOutlined /> },
  { key: 'handbook', path: '/handbook', label: '台账与逻辑', icon: <BookOutlined /> },
  { key: 'rules', path: '/rules', label: '规则库', icon: <SafetyCertificateOutlined /> },
  { key: 'config', path: '/config', label: '常用配置', icon: <ControlOutlined /> },
  { key: 'audit', path: '/audit', label: '操作审计', icon: <HistoryOutlined /> },
  { key: 'ai', path: '/ai', label: '大模型', icon: <RobotOutlined /> },
  { key: 'system', path: '/system', label: '系统状态', icon: <SettingOutlined /> },
  { key: 'perm', path: '/perm', label: '权限管理', icon: <TeamOutlined /> },
]
// 2026-12-10 RBAC：每个菜单对应一个页面权限点（没权限的菜单不显示）
const MENU_PERM: Record<string, string> = {
  requirements: 'page:requirements', stats: 'page:requirements', listing: 'page:listing',
  single: 'page:single', suit: 'page:suit',
  video: 'page:video', stores: 'page:stores', templates: 'page:templates',
  handbook: 'page:handbook', rules: 'page:rules',
  config: 'page:config', audit: 'page:audit', ai: 'page:ai', system: 'page:system',
  perm: 'op:user',
}

const PINNED = MENU[0].path                    // 需求清单常驻，不可关
// 2026-12-23 厅长：页签支持右键「关闭右侧 / 关闭其它 / 固定」（固定=缩成图标排最左、不可关、不被批量关）
type Tab = { key: string; label: string; pinned?: boolean }
/** 固定页签只显示图标：菜单页取菜单图标，其余（详情页等）用文档图标 */
function tabIcon(key: string) {
  return MENU.find(m => m.path === key)?.icon || <FileTextOutlined />
}

/** 路由 → 页签标题（详情页用「需求 xxx / 质检 xxx」） */
function tabLabel(path: string) {
  const m = MENU.find(x => x.path === path)
  if (m) return m.label
  let mm = path.match(/^\/jobs\/([^/]+)$/)
  if (mm) return `需求 ${decodeURIComponent(mm[1])}`
  if (path === '/requirements/new') return '新建需求'   // 2026-12-02：新建改成独立页面
  if (path === '/listing/new') return '新建上架需求'
  const listing = path.match(/^\/listing\/([^/]+)$/)
  if (listing) return `上架 ${decodeURIComponent(listing[1])}`
  // 2026-12-13 厅长：套装子页/其它子路由的页签原来显示成原始路径（/suit/new），
  // 统一在这里给出中文标题；没有登记的再退回路径。
  if (path === '/suit/new') return '套装新建需求'
  if (path === '/suit/build') return '套装套版'
  if (path === '/suit/detail') return '套装详情'
  const msd = path.match(/^\/suit\/detail\/([^/]+)$/)
  if (msd) return `套装 ${decodeURIComponent(msd[1])}`
  const mse = path.match(/^\/suit\/edit\/([^/]+)$/)
  if (mse) return `编辑 ${decodeURIComponent(mse[1])}`
  if (path.startsWith('/suit/')) return '套装'
  return path
}

/** 老链接 /qc/<need> → 需求详情页 */
function QcRedirect() {
  const { need } = useParams()
  return <Navigate to={need ? `/jobs/${need}` : '/requirements'} replace />
}

function loadTabs(): Tab[] {
  try {
    const raw = JSON.parse(localStorage.getItem('tabs') || '[]')
    const list: Tab[] = Array.isArray(raw)
      ? raw.filter((t: any) => t && typeof t.key === 'string' && t.label)
      : []
    // 2026-11-22：任务台已并入需求清单 —— 丢掉旧页签 /jobs、/
    // 2026-11-22：任务台并入需求清单、成品与质检并入需求详情 —— 丢掉旧页签
    // 2026-12-23 厅长：修复工单、清理与回收站页面已下线 —— 丢掉旧页签
    const drop = new Set([PINNED, '/jobs', '/', '/qc', '/repairs', '/cleanup'])
    const rest = list.filter(t => !drop.has(t.key) && !t.key.startsWith('/qc/'))
      .map(t => ({ key: t.key, label: tabLabel(t.key), pinned: !!t.pinned }))
    // 固定页签排最左（需求清单常驻在第一位）
    return [{ key: PINNED, label: tabLabel(PINNED) },
            ...rest.filter(t => t.pinned), ...rest.filter(t => !t.pinned)]
  } catch {
    return [{ key: PINNED, label: tabLabel(PINNED) }]
  }
}

export default function App() {
  const nav = useNavigate()
  const loc = useLocation()
  const { message } = AntApp.useApp()
  const [health, setHealth] = useState<Health | null>(null)
  const [who, setWho] = useState(localStorage.getItem('who') || '美工A')
  // 2026-12-10 RBAC：登录态（token 在 localStorage；启动先 /api/auth/me 验一下）
  const [user, setUser] = useState<AuthUser | null>(null)
  const [authReady, setAuthReady] = useState(false)

  useEffect(() => {
    setUnauthorizedHandler(() => { setToken(''); setUser(null) })
    if (!getToken()) { setAuthReady(true); return }
    api.me()
      .then(r => { if (r?.user) { setUser(r.user); localStorage.setItem('who', r.user.display_name || r.user.username) } else setToken('') })
      .catch(() => { /* 401 已由 handler 处理 */ })
      .finally(() => setAuthReady(true))
    return () => setUnauthorizedHandler(null)
    /* eslint-disable-next-line react-hooks/exhaustive-deps */
  }, [])

  useEffect(() => {
    if (!user) return
    const ps = user.perms || []
    if (!ps.includes('page:requirements')) {
      const first = MENU.find(m => MENU_PERM[m.key] && ps.includes(MENU_PERM[m.key]))
      if (first && loc.pathname !== first.path) nav(first.path, { replace: true })
    }
    /* eslint-disable-next-line react-hooks/exhaustive-deps */
  }, [user])

  const logout = async () => {
    try { await api.logout() } catch { /* 忽略 */ }
    setToken('')
    setUser(null)
  }
  // 顶部页签栏（对齐聚水潭那种多页签）。任务台常驻、不可关；其余点 × 才关。
  const [tabs, setTabs] = useState<Tab[]>(loadTabs)
  const activePath = loc.pathname === '/' ? '/requirements'
    : loc.pathname === '/jobs' ? '/requirements' : loc.pathname
  // 2026-12-03：把「当前是哪个页签」告诉轮询钩子 —— 非激活页签的 5 秒轮询要降频，
  // 否则开十来个需求页签会把后端打满（出图时前端弹「后台 20 秒没响应」）。
  useEffect(() => { setActivePath(activePath) }, [activePath])
  // 2026-11-22 用户：切回页签不要重新加载 —— 每个页签各自挂载、切走只隐藏不卸载，
  // 数据与滚动位置都留着。`mounted` 记录点开过的页签（懒挂载，避免启动时一次性全请求）。
  const [mounted, setMounted] = useState<string[]>([activePath])

  const load = async () => {
    if (!getToken()) return              // 未登录不请求（否则 401 又触发一次登出）
    try { setHealth(await api.health()) } catch { /* 后端未启动时静默 */ }
  }

  useEffect(() => {
    // 2026-11-21 用户：页头状态不轮询 —— 切换页面时读一次；要手动刷新点页头那个 ↻
    load() /* eslint-disable-next-line react-hooks/exhaustive-deps */
  }, [loc.pathname])

  useEffect(() => {
    // 新开的页签才挂载；已挂载的切回来不再重新渲染数据
    setMounted(m => (m.includes(activePath) ? m : [...m, activePath]))
  }, [activePath])

  useEffect(() => {
    // 旧入口 / 与 /jobs 都归到需求清单（任务台已并入）
    if (loc.pathname === '/' || loc.pathname === '/jobs') nav('/requirements', { replace: true })
    /* eslint-disable-next-line react-hooks/exhaustive-deps */
  }, [loc.pathname])

  useEffect(() => {
    // 当前路由不在页签里 → 补一个（点菜单/跳详情都走这里）
    setTabs(prev => {
      if (prev.some(t => t.key === activePath)) return prev
      const next = [...prev, { key: activePath, label: tabLabel(activePath) }]
      localStorage.setItem('tabs', JSON.stringify(next))
      return next
    })
    /* eslint-disable-next-line react-hooks/exhaustive-deps */
  }, [activePath])

  // 2026-11-22 用户：顶部页签可拖动排序（原生 HTML5 拖放，不引新依赖）
  const dragKey = useRef<string | null>(null)
  const [dragging, setDragging] = useState<string | null>(null)
  const saveTabs = (next: Tab[]) => {
    setTabs(next)
    localStorage.setItem('tabs', JSON.stringify(next))
  }
  const canDrag = (key: string) => key !== PINNED && !tabs.find(t => t.key === key)?.pinned
  const moveTab = (from: string, to: string) => {
    if (!from || !to || from === to) return
    if (!canDrag(from) || to === PINNED || tabs.find(t => t.key === to)?.pinned) return
    setTabs(prev => {
      const i = prev.findIndex(t => t.key === from)
      const j = prev.findIndex(t => t.key === to)
      if (i < 0 || j < 0 || i === j) return prev
      const next = [...prev]
      const [x] = next.splice(i, 1)
      next.splice(j, 0, x)
      localStorage.setItem('tabs', JSON.stringify(next))
      return next
    })
  }

  /** 批量关页签：固定页签（含需求清单）不关 */
  const closeKeys = (keys: string[], clickedKey?: string) => {
    const ks = keys.filter(k => k !== PINNED && !tabs.find(t => t.key === k)?.pinned)
    if (!ks.length) return
    const set = new Set(ks)
    const next = tabs.filter(t => !set.has(t.key))
    setTabs(next)
    setMounted(m => m.filter(k => !set.has(k)))
    localStorage.setItem('tabs', JSON.stringify(next))
    if (set.has(activePath)) {
      if (clickedKey && next.some(t => t.key === clickedKey)) { nav(clickedKey); return }
      const i = tabs.findIndex(t => t.key === activePath)
      const back = next[Math.max(0, Math.min(i - 1, next.length - 1))] || next[0]
      nav(back ? back.key : PINNED)
    }
  }
  const closeTab = (key: string) => closeKeys([key])
  /** 关闭右侧：右边所有非固定页签 */
  const closeRight = (key: string) => {
    const i = tabs.findIndex(t => t.key === key)
    if (i < 0) return
    closeKeys(tabs.slice(i + 1).map(t => t.key), key)
  }
  /** 关闭其它：除当前以外所有非固定页签 */
  const closeOthers = (key: string) => closeKeys(tabs.filter(t => t.key !== key).map(t => t.key), key)
  /** 固定 / 取消固定：固定的排最左、只显示图标、记进 localStorage 下次打开仍在 */
  const togglePin = (key: string) => {
    if (key === PINNED) return
    const updated = tabs.map(t => t.key === key ? { ...t, pinned: !t.pinned } : t)
    const pins = updated.filter(t => t.key !== PINNED && t.pinned)
    const rest = updated.filter(t => t.key !== PINNED && !t.pinned)
    saveTabs([...updated.filter(t => t.key === PINNED), ...pins, ...rest])
  }

  const pickWho = (v: string) => {
    setWho(v); localStorage.setItem('who', v)
    message.success(`已切换为 ${v}（仅用于操作留痕）`)
  }

  const selected = loc.pathname.startsWith('/requirements') ? 'requirements'
    : loc.pathname.startsWith('/listing') ? 'listing'
    : loc.pathname.startsWith('/jobs') ? 'requirements'      /* 详情页也高亮需求清单 */
    : loc.pathname.startsWith('/single') ? 'single'
    : loc.pathname.startsWith('/stores') ? 'stores'
    : loc.pathname.startsWith('/audit') ? 'audit'
    : loc.pathname.startsWith('/ai') ? 'ai'
    : loc.pathname.startsWith('/templates') ? 'templates'
    : loc.pathname.startsWith('/config') ? 'config'
    : loc.pathname.startsWith('/system') ? 'system'
    : loc.pathname.startsWith('/perm') ? 'perm' : 'jobs'

  const ps = health?.ps
  const perms = user?.perms || []
  // 2026-12-23 厅长：只在「管理员」角色（designer）隐藏「台账与逻辑」「规则库」；
  // 超级管理员（admin）两个页面照常显示。
  const hideLedger = user?.role === 'designer' || user?.roleLabel === '管理员'
  const ADMIN_HIDDEN = new Set(['handbook', 'rules'])
  const ADMIN_HIDDEN_PATHS = new Set(['/handbook', '/rules'])
  const menu = MENU.filter(m => (!MENU_PERM[m.key] || perms.includes(MENU_PERM[m.key]))
    && !(hideLedger && ADMIN_HIDDEN.has(m.key)))
  const shownTabs = hideLedger ? tabs.filter(t => !ADMIN_HIDDEN_PATHS.has(t.key)) : tabs

  if (!authReady) {
    return <div style={{ height: '100vh', display: 'flex', alignItems: 'center',
      justifyContent: 'center', color: '#8c8c8c' }}>加载中…</div>
  }
  if (!user) {
    return <Login onLogin={u => setUser(u)} />
  }

  return (
    <Layout style={{ height: '100vh', overflow: 'hidden' }}>
      <Header style={{
        background: '#fff', borderBottom: '1px solid #f0f0f0', display: 'flex',
        alignItems: 'center', gap: 12, paddingInline: 20, flexShrink: 0, zIndex: 10
      }}>
        <span style={{ fontWeight: 600, fontSize: 15 }}>主图工坊</span>
        <Tag>内网单机版</Tag>
        <Tooltip title={health?.runDir}><Tag color="blue">{health?.runDir?.split(/[\\/]/).slice(-2).join('\\') || '未连接'}</Tag></Tooltip>
        <div style={{ flex: 1 }} />
        <Space size={16}>
          {ps?.running
            ? <Badge status="success" text={`Photoshop ${ps.version || ''} 就绪`} />
            : <Badge status="error" text="Photoshop 未就绪" />}
          <Badge status={health ? 'success' : 'default'} text={`队列 ${health?.queue ?? 0}`} />
          <Tooltip title={`账号 ${user.username}`}>
            <Space size={6}>
              <Tag color={user.role === 'admin' ? 'red' : 'blue'}>
                {user.roleLabel || user.role || '用户'}
              </Tag>
              <Text>{user.display_name || user.username}</Text>
            </Space>
          </Tooltip>
          <Tooltip title="刷新状态">
            <ReloadOutlined onClick={load} style={{ cursor: 'pointer', color: '#8a8f99' }} />
          </Tooltip>
          <Tooltip title="退出登录">
            <LogoutOutlined onClick={logout} style={{ cursor: 'pointer', color: '#8a8f99' }} />
          </Tooltip>
        </Space>
      </Header>
      <Layout style={{ height: 'calc(100vh - 64px)' }}>
        <Sider width={190} theme="light"
          style={{ borderRight: '1px solid #f0f0f0', height: '100%', overflow: 'auto', flexShrink: 0 }}>
          <Menu mode="inline" selectedKeys={[selected]}
            onClick={e => nav(menu.find(m => m.key === e.key)?.path || '/jobs')}
            style={{ borderInlineEnd: 0, paddingTop: 8 }}
            items={menu.map(m => ({ key: m.key, icon: m.icon, label: m.label }))} />
        </Sider>
        <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column' }}>
          <Tabs
            size="small" type="editable-card" hideAdd
            activeKey={activePath}
            onChange={k => nav(k)}
            onEdit={(k, action) => { if (action === 'remove') closeTab(String(k)) }}
            items={shownTabs.map((t, idx) => {
              const rightCloseable = tabs.slice(idx + 1).some(x => x.key !== PINNED && !x.pinned)
              const othersCloseable = tabs.some(x => x.key !== t.key && x.key !== PINNED && !x.pinned)
              const ctxItems = [
                { key: 'closeRight', label: '关闭右侧标签页', disabled: !rightCloseable },
                { key: 'closeOthers', label: '关闭其它标签页', disabled: !othersCloseable },
                { type: 'divider' as const },
                { key: 'pin', label: t.key === PINNED ? '已固定' : (t.pinned ? '取消固定' : '固定标签页'),
                  disabled: t.key === PINNED, icon: <PushpinOutlined /> },
              ]
              const onCtx = ({ key, domEvent }: any) => {
                domEvent?.stopPropagation?.()
                if (key === 'closeRight') closeRight(t.key)
                else if (key === 'closeOthers') closeOthers(t.key)
                else if (key === 'pin') togglePin(t.key)
              }
              return {
                key: t.key,
                closable: t.key !== PINNED && !t.pinned,
                label: (
                  <Dropdown trigger={['contextMenu']} menu={{ items: ctxItems, onClick: onCtx }}>
                    {t.pinned ? (
                      <Tooltip title={`${t.label}（已固定 · 右键可取消固定）`} mouseEnterDelay={0.4}>
                        <span style={{ display: 'inline-flex', alignItems: 'center' }}>{tabIcon(t.key)}</span>
                      </Tooltip>
                    ) : (
                      <span
                        draggable
                        title="拖动可调整页签顺序；右键可关闭右侧/其它或固定"
                        onDragStart={e => {
                          dragKey.current = t.key
                          setDragging(t.key)
                          e.dataTransfer.effectAllowed = 'move'
                        }}
                        onDragOver={e => { e.preventDefault(); e.dataTransfer.dropEffect = 'move' }}
                        onDrop={e => {
                          e.preventDefault()
                          if (dragKey.current) moveTab(dragKey.current, t.key)
                          dragKey.current = null
                          setDragging(null)
                        }}
                        onDragEnd={() => { dragKey.current = null; setDragging(null) }}
                        style={{
                          cursor: 'grab', display: 'inline-block',
                          opacity: dragging === t.key ? 0.45 : 1,
                        }}
                      >{t.label}</span>
                    )}
                  </Dropdown>
                ),
              }
            })}
            style={{ background: '#fff', margin: 0, padding: '6px 12px 0', flexShrink: 0,
                     borderBottom: '1px solid #f0f0f0' }}
            tabBarStyle={{ marginBottom: 0 }}
          />
          <Content style={{ background: '#f5f6f7', flex: 1, minHeight: 0, overflow: 'hidden' }}>
            {/* 每个页签一个独立滚动容器：切走只 display:none，不卸载 → 不重新请求、不丢滚动位置 */}
            {tabs.filter(t => mounted.includes(t.key)).map(t => (
              <div key={t.key}
                style={{
                  display: t.key === activePath ? 'block' : 'none',
                  height: '100%', overflow: 'auto', padding: 20,
                }}>
                <Routes location={t.key}>
                  <Route path="/" element={<Navigate to="/requirements" replace />} />
                  <Route path="/jobs" element={<Navigate to="/requirements" replace />} />
                  <Route path="/jobs/:need" element={<JobDetail />} />
                  <Route path="/requirements" element={<Requirements />} />
                  <Route path="/stats" element={<Stats />} />
                  <Route path="/requirements/new" element={<NewRequirement />} />
                  <Route path="/listing" element={<ListingInfo active={t.key === activePath} />} />
                  <Route path="/listing/new" element={<NewListing />} />
                  <Route path="/listing/:need" element={<ListingDetail active={t.key === activePath} />} />
                  <Route path="/single" element={<SingleShot />} />
                  <Route path="/suit" element={<SuitRequirements />} />
                  <Route path="/suit/new" element={<SuitNew />} />
                  <Route path="/suit/detail" element={<SuitDetail />} />
                  <Route path="/suit/detail/:need" element={<SuitDetail />} />
                  <Route path="/suit/edit/:need" element={<SuitNew />} />
                  <Route path="/suit/build" element={<SuitStudio />} />
                  <Route path="/video" element={<VideoStudio />} />
                  <Route path="/stores" element={<Stores />} />
                  <Route path="/audit" element={<Audit />} />
            <Route path="/ai" element={<LLM />} />
                  {/* 2026-11-22：「成品与质检」并入需求详情（预览+质检明细都在那儿），老链接自动跳 */}
                  <Route path="/qc" element={<Navigate to="/requirements" replace />} />
                  <Route path="/qc/:need" element={<QcRedirect />} />
                  <Route path="/templates" element={<Templates />} />
                  <Route path="/handbook" element={hideLedger ? <Navigate to="/requirements" replace /> : <Handbook />} />
            <Route path="/rules" element={hideLedger ? <Navigate to="/requirements" replace /> : <Rules />} />
                  <Route path="/config" element={<Config />} />
                  <Route path="/system" element={<System health={health} onRefresh={load} />} />
                  <Route path="/perm" element={<Perm />} />
                </Routes>
              </div>
            ))}
          </Content>
        </div>
      </Layout>
    </Layout>
  )
}
