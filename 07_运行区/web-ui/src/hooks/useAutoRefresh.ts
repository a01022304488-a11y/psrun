import { useEffect, useRef } from 'react'
import { getActivePath } from '../activePath'

/**
 * 页面数据每 ms 毫秒自动刷新一次（2026-12-02 厅长：刷新按钮改成自动）。
 *
 * 约定：
 *  - 只做**静默刷新** —— 调用方传进来的函数不要开 loading、不要重置表单，否则每 5 秒闪一次；
 *  - 页面在后台（document.hidden）时跳过，不白跑请求；
 *  - 上一次还没跑完时不叠加（用 ref 里的 running 标记拦一层）；
 *  - **非当前页签降频**（2026-12-03）：App 的多页签是「切走只隐藏不卸载」，
 *    10 个页签同时 5 秒轮询会把后端打满（出图时 20 秒不响应）。
 *    非激活页签改成 30 秒一次；切回来自动立即补一次。
 */
export default function useAutoRefresh(
  fn: () => void | Promise<void>,
  ms = 5000,
  enabled = true,
) {
  const ref = useRef(fn)
  ref.current = fn
  const busy = useRef(false)
  const lastRun = useRef(Date.now())
  const wasActive = useRef(true)

  useEffect(() => {
    if (!enabled) return
    const tick = async () => {
      if (document.hidden || busy.current) return
      const cur = getActivePath()
      const isActive = !cur || cur === window.location.pathname
      if (isActive && !wasActive.current) lastRun.current = 0   // 切回来立即补一次
      wasActive.current = isActive
      const gap = isActive ? ms : Math.max(ms * 6, 30000)
      if (Date.now() - lastRun.current < gap - 800) return
      lastRun.current = Date.now()
      busy.current = true
      try {
        await ref.current()
      } catch {
        /* 失败就等下一轮，不弹窗 */
      } finally {
        busy.current = false
      }
    }
    const t = setInterval(tick, ms)
    return () => clearInterval(t)
  }, [ms, enabled])
}
