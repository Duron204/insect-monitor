<script setup lang="ts">
import { onBeforeUnmount, watch } from 'vue'
import { RouterView, useRoute } from 'vue-router'
import { ElConfigProvider } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import ErrorBanner from '@/components/common/ErrorBanner.vue'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import { useAlertsStore } from '@/stores/alerts'
import { useModelsStore } from '@/stores/models'
import { useUiStore } from '@/stores/ui'
import { useUserStore } from '@/stores/user'
import { IS_EDGE } from '@/role'

const route = useRoute()
const ui = useUiStore()
const models = useModelsStore()
const alerts = useAlertsStore()
const user = useUserStore()

/**
 * Element Plus 的内置文案（分页「共 N 条」、日期面板、空状态等）默认是英文。
 * 组件都是按需 import 的，没有 app.use(ElementPlus)，所以语言包只能走 ConfigProvider。
 */
const elementLocale = zhCn

/** 未确认告警数的刷新间隔：告警不需要秒级实时，1 分钟足够且不会压后端 */
const ALERT_POLL_MS = 60_000
let alertTimer: ReturnType<typeof setInterval> | null = null

/** 手机端 /m 页面自己按 20 秒轮询告警，桌面这套后台轮询不必再开一份。 */
function isMobileRoute(path: string): boolean {
  return path === '/m' || path.startsWith('/m/')
}

function startAlertPolling(): void {
  // 只有真正从“没轮询”变成“轮询”时才立刻拉一次。登录 watcher 与路由 watcher
  // 可能在同一时刻各调一次 start，之前会在登录瞬间打两个 /alerts 请求。
  if (alertTimer !== null) return
  void alerts.refresh()
  alertTimer = setInterval(() => void alerts.refresh(), ALERT_POLL_MS)
}

function stopAlertPolling(): void {
  if (alertTimer !== null) {
    clearInterval(alertTimer)
    alertTimer = null
  }
  alerts.setUnacked(0)
}

/**
 * 用 watch 而不是 onMounted：App 只在首次加载时挂载一次，
 * 而登录发生在挂载之后 —— 只写 onMounted 的话，登录后侧栏红点不会开始轮询。
 */
watch(
  () => user.isAuthenticated,
  async (authed) => {
    if (authed) {
      if (!isMobileRoute(route.path)) {
        models.startHealthPolling()
        // 告警是主机端功能：树莓派上这个接口直接 403，轮询只会每小时白打 60 次
        if (!IS_EDGE) startAlertPolling()
      }
      // 用已存 token 静默刷新一次用户信息（token 失效会被拦截器处理并登出）
      try {
        await user.fetchMe()
      } catch {
        // 有意留空：拦截器已经处理了未授权，这里不该再抛到控制台
      }
    } else {
      models.stopHealthPolling()
      stopAlertPolling()
    }
  },
  { immediate: true }
)

/**
 * 桌面 ↔ 手机页面互切时把轮询开关跟着切：
 * 手机上打开 /m 就不再拉健康状态（那是顶栏"后端在线/模型已加载"用的），
 * 把流量和唤醒留给手机端自己的告警轮询。
 */
watch(
  () => route.path,
  (path) => {
    if (!user.isAuthenticated) return
    if (isMobileRoute(path)) {
      models.stopHealthPolling()
      stopAlertPolling()
      return
    }
    models.startHealthPolling()
    if (!IS_EDGE) startAlertPolling()
  }
)

onBeforeUnmount(() => {
  models.stopHealthPolling()
  stopAlertPolling()
})
</script>

<template>
  <ElConfigProvider :locale="elementLocale">
    <div class="app-root">
      <RouterView />
      <ErrorBanner />
      <LoadingOverlay :visible="ui.globalLoading" :text="ui.globalLoadingText" />
    </div>
  </ElConfigProvider>
</template>

<style scoped lang="scss">
.app-root {
  min-height: 100%;
  background: var(--ip-bg);
  color: var(--ip-text);
}
</style>
