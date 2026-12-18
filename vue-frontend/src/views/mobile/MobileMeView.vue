<template>
  <MobileShell title="我的">
    <section class="profile">
      <img v-if="avatarUrl" class="profile__avatar" :src="avatarUrl" alt="" />
      <span v-else class="profile__avatar">{{ initial }}</span>
      <div class="profile__main">
        <p class="profile__name">{{ displayName }}</p>
        <p class="profile__server">{{ serverText }}</p>
      </div>
    </section>

    <section class="card">
      <h3 class="card__title">告警通知</h3>
      <div class="row">
        <span>前台实时刷新</span>
        <strong>每 20 秒</strong>
      </div>
      <div class="row">
        <span>后台 / 锁屏通知</span>
        <strong>{{ appText }}</strong>
      </div>
      <p class="hint">{{ pushHint }}</p>
    </section>

    <section class="card">
      <h3 class="card__title">数据</h3>
      <div class="row">
        <span>照片保存时长</span>
        <strong>30 天</strong>
      </div>
      <p class="hint">照片到期会被服务端清理，识别记录本身保留。</p>
    </section>

    <section class="card">
      <h3 class="card__title">关于</h3>
      <div class="row">
        <span>版本</span>
        <strong>{{ version }}</strong>
      </div>
      <div class="row">
        <span>服务地址</span>
        <strong class="mono">{{ serverText }}</strong>
      </div>
    </section>

    <button class="logout" type="button" @click="logout">退出登录</button>
  </MobileShell>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import MobileShell from '@/components/mobile/MobileShell.vue'
import { useUserStore } from '@/stores/user'
import { clearSessionInApp, isAndroidApp } from '@/composables/useAndroidBridge'
import { get } from '@/api/client'

interface HealthOut {
  version?: string
}

const router = useRouter()
const userStore = useUserStore()
const version = ref('v2.0.0')
const android = isAndroidApp()

const displayName = computed(() => userStore.displayName)
const avatarUrl = computed(() => userStore.avatarUrl)
const initial = computed(() => userStore.initial)
const serverText = computed(() => window.location.origin)
const appText = computed(() => (android ? '已开启' : '需安装 App'))
const pushHint = computed(() =>
  android
    ? '离开网页后由 App 后台轮询，锁屏也能弹出告警；可在手机设置里允许通知与后台运行。'
    : '浏览器只在页面打开时刷新告警；要锁屏提醒请安装安卓 App（同一局域网）。'
)

async function loadVersion(): Promise<void> {
  try {
    const health = await get<HealthOut>('/health')
    if (health.version) version.value = `v${health.version}`
  } catch {
    /* 忽略：版本号不是关键信息 */
  }
}

async function logout(): Promise<void> {
  try {
    await userStore.logout()
  } catch {
    /* 令牌可能已过期，忽略 */
  }
  clearSessionInApp()
  await router.replace('/m/login')
}

onMounted(loadVersion)
</script>

<style scoped lang="scss">
.profile {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px;
  margin-bottom: 12px;
  border-radius: var(--mm-radius);
  background: var(--mm-grad);
  color: #fff;

  &__avatar {
    width: 52px;
    height: 52px;
    flex: 0 0 auto;
    display: grid;
    place-items: center;
    border-radius: 50%;
    background: rgba(255, 255, 255, 0.2);
    font-size: 20px;
    font-weight: 700;
    object-fit: cover;
  }

  &__main {
    min-width: 0;
  }

  &__name {
    margin: 0;
    font-size: 17px;
    font-weight: 600;
  }

  &__server {
    margin: 4px 0 0;
    font-size: 11.5px;
    color: rgba(255, 255, 255, 0.86);
    word-break: break-all;
  }
}

.card {
  padding: 14px;
  margin-bottom: 12px;
  border-radius: var(--mm-radius);
  background: var(--mm-card);
  border: 1px solid var(--mm-line);

  &__title {
    margin: 0 0 8px;
    font-size: 14px;
    font-weight: 600;
  }
}

.row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 0;
  font-size: 12.5px;

  span {
    color: var(--mm-muted);
  }

  strong {
    font-weight: 600;
  }

  .mono {
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 11.5px;
    word-break: break-all;
    text-align: right;
  }
}

.hint {
  margin: 6px 0 0;
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--mm-muted);
}

.logout {
  width: 100%;
  height: 48px;
  margin-top: 4px;
  border: 1px solid color-mix(in srgb, var(--ip-danger) 40%, transparent);
  border-radius: var(--mm-radius-btn);
  background: #fff;
  color: var(--ip-danger);
  font-size: 15px;
  cursor: pointer;
}
</style>
