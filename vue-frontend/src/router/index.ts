import { createRouter, createWebHistory } from 'vue-router'
import { getToken } from '@/api/client'
import { useUserStore } from '@/stores/user'
import { health } from '@/api/system'
// 构建期被 alias 成 routes.edge.ts 或 routes.center.ts（见 vite.config.ts）：
// 只把当前角色的那张表拉进包，另一端页面连 chunk 都不会生成。
import { activeRoutes } from '@/router/routes.active'
// 手机端 /m 页面组：与桌面端同一张路由表、同一套 API，只是视图更窄。
// 放在 activeRoutes 之前注册，路径互不重叠，桌面端行为不变。
import { mobileRoutes } from '@/router/mobile.routes'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [...mobileRoutes, ...activeRoutes],
  scrollBehavior: () => ({ top: 0 })
})

const APP_TITLE = '害虫与病虫害识别监测系统'

let edgeLoginAttempt: Promise<boolean> | null = null

/** Pi edge_mode：后端自动签发本地账号令牌，页面不再要求登录。 */
async function tryEdgeLogin(): Promise<boolean> {
  if (edgeLoginAttempt) return edgeLoginAttempt
  edgeLoginAttempt = (async () => {
    try {
      // 先看公开 health：电脑端 edge_mode=false，直接回登录页，
      // 不要先打一个必然 404 的 /auth/edge（会弹错误提示）。
      const info = await health()
      if (info.edge_mode !== true) return false
      await useUserStore().loginAsEdge()
      return true
    } catch {
      edgeLoginAttempt = null
      return false
    }
  })()
  return edgeLoginAttempt
}

router.beforeEach(async (to) => {
  const token = getToken()
  const hasToken = token !== null && token.length > 0
  const isPublic = to.meta.public === true
  const isMobile = to.path === '/m' || to.path.startsWith('/m/')

  // 手机端单独一条：登录页用 m-login（手机版样式），其余页面未登录都回它。
  // edge（树莓派）模式下同样先尝试自动登录，这样手机上直接打开就能看。
  if (isMobile) {
    if (!hasToken) {
      if (await tryEdgeLogin()) return true
      return isPublic ? true : { name: 'm-login', query: { redirect: to.fullPath } }
    }
    if (to.name === 'm-login') return { name: 'm-alerts' }
    return true
  }

  if (!hasToken && !isPublic) {
    if (await tryEdgeLogin()) return true
    return {
      name: 'login',
      query: to.fullPath === '/' ? undefined : { redirect: to.fullPath }
    }
  }
  if (hasToken && to.name === 'login') {
    return { name: 'detect' }
  }
  return true
})

// 懒加载 chunk 失效（开发期 Vite 重新优化依赖返回 504、生产期换了新构建但页面还开着）
// 时，router 只会静默失败 → 白屏，用户以为"要刷新一次"。这里自动重载一次。
const CHUNK_ERROR = /dynamically imported module|Importing a module script failed/i
const CHUNK_RELOAD_FLAG = 'ip_chunk_reload'

router.afterEach((to) => {
  const title = typeof to.meta.title === 'string' ? to.meta.title : ''
  document.title = title ? `${title} · ${APP_TITLE}` : APP_TITLE
  // 正常导航成功，说明上次的自动重载已经生效，清掉标记
  try {
    sessionStorage.removeItem(CHUNK_RELOAD_FLAG)
  } catch {
    // 隐私模式禁用 storage 时忽略
  }
})

router.onError((err) => {
  const message = err instanceof Error ? err.message : String(err)
  if (!CHUNK_ERROR.test(message)) return
  try {
    if (sessionStorage.getItem(CHUNK_RELOAD_FLAG) === '1') return
    sessionStorage.setItem(CHUNK_RELOAD_FLAG, '1')
  } catch {
    // storage 不可用时不做去重，宁可刷一次
  }
  window.location.reload()
})

export default router
