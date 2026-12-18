<template>
  <div class="mm-root">
    <header class="mm-head">
      <button v-if="back" class="mm-back" type="button" @click="goBack" aria-label="返回">‹</button>
      <div class="mm-head__main">
        <h1 class="mm-title">{{ title }}</h1>
        <p v-if="subtitle" class="mm-subtitle">{{ subtitle }}</p>
      </div>
      <slot name="action" />
    </header>

    <main class="mm-body">
      <slot />
    </main>

    <nav v-if="tabs" class="mm-tabbar">
      <RouterLink to="/m/alerts" class="mm-tab" :class="{ 'is-active': active === 'alerts' }">
        <span class="mm-tab__dot" />
        <span>告警</span>
      </RouterLink>
      <RouterLink to="/m/records" class="mm-tab" :class="{ 'is-active': active === 'records' }">
        <span class="mm-tab__dot" />
        <span>记录</span>
      </RouterLink>
      <RouterLink to="/m/me" class="mm-tab" :class="{ 'is-active': active === 'me' }">
        <span class="mm-tab__dot" />
        <span>我的</span>
      </RouterLink>
    </nav>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getToken } from '@/api/client'
import { useUserStore } from '@/stores/user'
import { handSessionToApp } from '@/composables/useAndroidBridge'

withDefaults(
  defineProps<{
    title: string
    subtitle?: string
    back?: boolean
    tabs?: boolean
  }>(),
  { subtitle: '', back: false, tabs: true }
)

const route = useRoute()
const router = useRouter()


onMounted(() => {
  // 安卓壳里：页面一加载就把已有登录态交给原生层，前台服务才能开始轮询告警。
  //（登录页里还会在登录成功后交一次，这里管"已经登录过、直接打开 App"的情况。）
  const token = getToken()
  if (token) {
    try {
      handSessionToApp(token, useUserStore().displayName)
    } catch {
      /* 非安卓环境或无桥接时忽略 */
    }
  }
})


const active = computed(() => {
  if (route.name === 'm-me') return 'me'
  if (route.name === 'm-records' || route.name === 'm-record-detail') return 'records'
  return 'alerts'
})

function goBack(): void {
  if (window.history.length > 1) router.back()
  else router.replace('/m/alerts')
}
</script>

<style scoped lang="scss">
.mm-root {
  --mm-bg: var(--ip-bg);
  --mm-card: var(--ip-panel);
  --mm-line: var(--ip-line);
  --mm-ink: var(--ip-text);
  --mm-muted: var(--ip-text-3);
  --mm-primary: var(--ip-primary);
  --mm-primary-soft: var(--ip-primary-weak);
  --mm-grad: var(--ip-primary-grad);
  --mm-danger: var(--ip-danger);
  --mm-warn: var(--ip-warn);
  --mm-info: var(--ip-info);
  --mm-radius: 20px;
  --mm-radius-btn: 15px;

  display: flex;
  flex-direction: column;
  min-height: 100vh;
  min-height: 100dvh;
  background: var(--mm-bg);
  color: var(--mm-ink);
  font-family: 'PingFang SC', 'Microsoft YaHei', system-ui, sans-serif;
  -webkit-tap-highlight-color: transparent;

}

.mm-head {
  position: sticky;
  top: 0;
  z-index: 10;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px 16px 10px;
  background: var(--mm-bg);
}

.mm-head__main {
  flex: 1;
  min-width: 0;
}

.mm-title {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
  letter-spacing: 0.01em;
}

.mm-subtitle {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--mm-muted);
}

.mm-back,
.mm-theme {
  width: 34px;
  height: 34px;
  flex: 0 0 auto;
  border: 1px solid var(--mm-line);
  border-radius: 11px;
  background: var(--mm-card);
  color: var(--mm-ink);
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
}

.mm-back {
  font-size: 22px;
  padding-bottom: 3px;
}

.mm-body {
  flex: 1;
  padding: 4px 16px 88px;
}

.mm-tabbar {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 20;
  display: flex;
  gap: 4px;
  padding: 8px 14px calc(10px + env(safe-area-inset-bottom));
  background: var(--mm-card);
  border-top: 1px solid var(--mm-line);
}

.mm-tab {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 8px 0 6px;
  border-radius: 12px;
  color: var(--mm-muted);
  font-size: 11px;
  text-decoration: none;

  &__dot {
    width: 18px;
    height: 18px;
    border-radius: 50%;
    border: 2px solid currentColor;
  }

  &.is-active {
    color: var(--mm-primary);
    background: var(--mm-primary-soft);

    .mm-tab__dot {
      background: currentColor;
    }
  }
}
</style>
