import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { t } from '@/i18n'
import { readString, writeString } from '@/utils/storage'
import type { DetectionSocketState } from '@/types'

const SIDEBAR_KEY = 'ip_sidebar_collapsed'

export const useUiStore = defineStore('ui', () => {
  /* ------------------------------- 主题 ------------------------------- */

  // 单一浅色主题：样式令牌以 :root 浅色为默认，<html data-theme="light"> 只是
  // 保持属性一致（部分组件样式按它命中）。`theme` 仍保留为响应式引用，
  // useChartTheme 依赖它重算图表色板。
  const theme = ref<'light'>('light')

  /** 在 main.ts 挂载前把主题属性落到 <html>（与 index.html 的静态属性一致） */
  function initTheme(): void {
    if (typeof document === 'undefined') return
    document.documentElement.setAttribute('data-theme', 'light')
  }

  /* ------------------------------- 侧栏 ------------------------------- */

  // 默认展开：带文字的导航比纯图标轨更容易上手；用户仍可收起并记住偏好
  const sidebarCollapsed = ref(readString(SIDEBAR_KEY, '0') === '1')

  function toggleSidebar(): void {
    sidebarCollapsed.value = !sidebarCollapsed.value
    writeString(SIDEBAR_KEY, sidebarCollapsed.value ? '1' : '0')
  }

  function setSidebarCollapsed(value: boolean): void {
    sidebarCollapsed.value = value
    writeString(SIDEBAR_KEY, value ? '1' : '0')
  }

  /* ------------------------------ 全局加载 ------------------------------ */

  const globalLoading = ref(false)
  const globalLoadingText = ref('正在加载…')

  function setGlobalLoading(value: boolean, text = '正在加载…'): void {
    globalLoading.value = value
    globalLoadingText.value = text
  }

  /* --------------------------- 实时通道状态 --------------------------- */

  /** 由检测台的 useDetectionSocket 写入，顶部栏据此显示真实连接状态灯 */
  const liveSocketState = ref<DetectionSocketState>('idle')

  function setLiveSocketState(value: DetectionSocketState): void {
    liveSocketState.value = value
  }

  const liveSocketLabel = computed(() => {
    switch (liveSocketState.value) {
      case 'idle':
        return t('header.live.idle')
      case 'connecting':
        return t('header.live.connecting')
      case 'open':
        return t('header.live.open')
      case 'ready':
        return t('header.live.ready')
      case 'reconnecting':
        return t('header.live.reconnecting')
      case 'closed':
        return t('header.live.closed')
      case 'error':
        return t('header.live.error')
      default:
        return t('header.live.unknown')
    }
  })

  const liveSocketTone = computed<'ok' | 'warn' | 'err' | 'off'>(() => {
    switch (liveSocketState.value) {
      case 'ready':
        return 'ok'
      case 'connecting':
      case 'open':
      case 'reconnecting':
        return 'warn'
      case 'error':
        return 'err'
      default:
        return 'off'
    }
  })

  return {
    theme,
    initTheme,
    sidebarCollapsed,
    toggleSidebar,
    setSidebarCollapsed,
    globalLoading,
    globalLoadingText,
    setGlobalLoading,
    liveSocketState,
    setLiveSocketState,
    liveSocketLabel,
    liveSocketTone
  }
})
