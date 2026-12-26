import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { ElLoading } from 'element-plus'

/*
 * 样式顺序很重要：Element Plus 基础样式 → 主题覆盖 → 全局基础样式
 *
 * 这里**按需引入** Element Plus 样式，而不是 `element-plus/dist/index.css`
 * （后者 349.1 KB / gzip 46.7 KB，其中大部分组件本项目根本没用）：
 *  - 全项目模板里没有裸用未导入的 `<el-*>` 标签，组件一律在 `<script setup>` 里显式
 *    `import { ElXxx } from 'element-plus'`，所以 `unplugin-vue-components` 的
 *    ElementPlusResolver 不会（也没办法）给这些组件注入样式；
 *  - 于是按需样式只能在这里手写：下面逐个列出实际用到的样式模块（31 个组件名 →
 *    25 个样式目录），每个 `style/css` 模块会自动带上 base 和它依赖的组件样式
 *    （popper / overlay / scrollbar / checkbox / option / tooltip 等）；
 *  - **新增组件时必须在下面补一行**，否则该组件会掉样式（表现为裸 HTML 观感）。
 * 实测：CSS 体积 349.1 → 154.1 KB（gzip 46.7 → 20.9 KB），视觉与全量引入完全一致。
 */
import 'element-plus/es/components/base/style/css'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/avatar/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/config-provider/style/css'
import 'element-plus/es/components/date-picker/style/css'
import 'element-plus/es/components/descriptions/style/css'
import 'element-plus/es/components/descriptions-item/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/drawer/style/css'
import 'element-plus/es/components/dropdown/style/css'
import 'element-plus/es/components/dropdown-item/style/css'
import 'element-plus/es/components/dropdown-menu/style/css'
import 'element-plus/es/components/empty/style/css'
import 'element-plus/es/components/form/style/css'
import 'element-plus/es/components/form-item/style/css'
import 'element-plus/es/components/image/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/input-number/style/css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import 'element-plus/es/components/option/style/css'
import 'element-plus/es/components/pagination/style/css'
import 'element-plus/es/components/progress/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/slider/style/css'
import 'element-plus/es/components/tab-pane/style/css'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/table-column/style/css'
import 'element-plus/es/components/tabs/style/css'
import 'element-plus/es/components/tag/style/css'
import 'element-plus/es/components/tooltip/style/css'
import '@/styles/element-plus.scss'
import '@/styles/base.scss'
import '@/styles/refresh.scss'

import App from './App.vue'
import router from './router'
import { i18n, t } from '@/i18n'
import { setUnauthorizedHandler } from '@/api/client'
import { useUiStore } from '@/stores/ui'
import { notifyWarning } from '@/utils/notify'

const app = createApp(App)

app.use(createPinia())
app.use(i18n)
app.use(router)

// 这里刻意**不做 `app.use(ElementPlus)` 全量注册**：
//  - 各组件都在自己的 <script setup> 里显式 import（模板里没有裸用未导入的 el- 组件），
//    显式导入本身就够用，全量注册只会把整个组件库塞进主包；
//  - 全量注册原本唯一不可替代的作用是全局注册 `v-loading` 指令（`TaskDetailDrawer` 在用），
//    用下面这行单独注册即可；
//  - 全量注册图标（约 300 个）此前也无一处使用，已移除。
// 注意：正因为不做全量注册，Element Plus 的样式也只能按需引入（见文件顶部的 import）。
app.use(ElLoading)

// 挂载前把 <html data-theme="light"> 落定（与 index.html 静态属性、浅色令牌一致）
const ui = useUiStore()
ui.initTheme()

/**
 * 401 统一处理：把 Pinia 里的登录态一起清掉，再跳登录页。
 *
 * 只清 localStorage（`api/client` 的 `clearToken()` 已经做了）是不够的：
 * `user` store 里的 `token` / `user` 仍是旧值，界面会继续显示成已登录、
 * `App.vue` 里 `watch(user.isAuthenticated)` 也不会停掉 health / 告警轮询，
 * 于是后面每个请求继续 401 —— 直到手动刷新页面。
 *
 * 用动态 import 拿 store：`main.ts → api/client` 是静态依赖，而
 * `stores/user → api/auth → api/client` 也是静态依赖，此处若静态 import 会构成初始化环。
 */
let sessionExpiredRedirecting = false

async function handleSessionExpired(): Promise<void> {
  // 并发 401：只处理第一个，后面的直接忽略，避免重复弹提示 / 重复导航
  if (sessionExpiredRedirecting) return
  sessionExpiredRedirecting = true
  try {
    try {
      const { useUserStore } = await import('@/stores/user')
      useUserStore().clearSession()
    } catch {
      // Pinia 尚未就绪的极端早期 401：localStorage 已由 client 清掉，继续跳登录即可
    }
    const current = router.currentRoute.value
    // 已经在登录页（典型场景：登录接口本身返回 401）：既不提示"登录状态已失效"，也不重复跳转
    if (current.name === 'login') return
    notifyWarning(t('header.user.sessionExpired'))
    try {
      await router.replace({
        name: 'login',
        query: current.fullPath === '/' ? undefined : { redirect: current.fullPath }
      })
    } catch {
      // 导航失败（例如初始化期导航被取消）：退回整页跳转，保证一定离开当前页
      window.location.assign(`${import.meta.env.BASE_URL}login`)
    }
  } finally {
    sessionExpiredRedirecting = false
  }
}

setUnauthorizedHandler(() => {
  void handleSessionExpired()
})

// 等首屏路由解析完再挂载：`index.html` 里的启动占位会一直显示到第一页真正渲染，
// 而不是"JS 一跑就把占位换掉、路由还在等 health()"留下白屏（要手动刷新才出来）。
router
  .isReady()
  .catch(() => {
    // 首次导航失败也要挂载：chunk 失效由 router.onError 负责自动重载一次。
  })
  .finally(() => app.mount('#app'))
