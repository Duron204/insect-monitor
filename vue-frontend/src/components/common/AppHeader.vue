<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ElAvatar,
  ElButton,
  ElDropdown,
  ElDropdownItem,
  ElDropdownMenu,
  ElPopover
} from 'element-plus'
import AccountDialog from '@/components/common/AccountDialog.vue'
import LanguageSwitcher from '@/components/common/LanguageSwitcher.vue'
import { t, type MessageKey } from '@/i18n'
import { IS_EDGE } from '@/role'
import { useModelsStore } from '@/stores/models'
import { useUiStore } from '@/stores/ui'
import { useUserStore } from '@/stores/user'
import { confirmAction, notifySuccess } from '@/utils/notify'
import { formatTaskNo } from '@/utils'

const route = useRoute()
const router = useRouter()
const ui = useUiStore()
const models = useModelsStore()
const user = useUserStore()

/** 账号/头像/改密从「设置」页搬到顶栏：主机端不再有设置页 */
const accountOpen = ref(false)

const pageTitle = computed(() => {
  return t(route.meta.titleKey ?? 'app.title')
})

/** 标题下的一行说明：让每个页面一眼知道"这页是干什么的" */
const PAGE_SUB: Record<string, MessageKey> = {
  detect: 'header.subtitle.detect',
  history: 'header.subtitle.history',
  dashboard: 'header.subtitle.dashboard',
  alerts: 'header.subtitle.alerts',
  models: 'header.subtitle.models',
  species: 'header.subtitle.species',
  devices: 'header.subtitle.devices',
  device: 'header.subtitle.device'
}

const pageSub = computed(() => {
  const name = typeof route.name === 'string' ? route.name : ''
  const key = PAGE_SUB[name]
  return key ? t(key) : ''
})

const backendTone = computed<'ok' | 'warn' | 'err'>(() => {
  if (!models.backendOnline) return 'err'
  return models.modelLoaded ? 'ok' : 'warn'
})

const backendLabel = computed(() => {
  if (models.healthLoading && !models.health) return t('header.backend.checking')
  if (!models.backendOnline) return t('header.backend.offline')
  return models.modelLoaded ? t('header.backend.ready') : t('header.backend.noModel')
})

const backendTooltip = computed(() => {
  const health = models.health
  if (!health) return models.healthError ?? t('header.backend.unreachable')
  const lines = [
    t('header.backend.version', { value: health.version }),
    t(health.gpu_available ? 'header.backend.deviceGpu' : 'header.backend.deviceCpu', {
      value: health.device
    }),
    t('header.backend.engine', { value: health.backend }),
    t('header.backend.weights', { value: health.model_path ?? t('header.model.notLoaded') }),
    t('header.backend.classes', { count: health.class_count ?? 0 })
  ]
  if (health.fallback_reason) {
    lines.push(t('header.backend.fellBack', { reason: health.fallback_reason }))
  }
  return lines.join('\n')
})

/** 后端回退原因（非空说明配置的后端没生效，实际用了 torch） */
const fallbackReason = computed(() => models.health?.fallback_reason ?? null)

const backendAdvice = computed(() => {
  if (models.healthLoading && !models.health) return t('header.backend.adviceChecking')
  if (!models.backendOnline) {
    return t('header.backend.adviceOffline')
  }
  if (fallbackReason.value) {
    return t('header.backend.adviceFallback')
  }
  if (!models.modelLoaded) {
    return t('header.backend.adviceNoModel')
  }
  return t('header.backend.adviceReady')
})

const modelName = computed(() => models.currentName)

/**
 * 模型提示：完整路径 + 指标。
 *
 * 注意不要再把路径回退到 header 的可见文本里 —— 注册表匹配不到指标时，
 * 原先会把整条 `D:\...\weights\insect-yolo11s.pt` 塞进标题栏然后被截断，
 * 既难看又没信息量。路径只放提示。
 */
const modelTooltip = computed(() => {
  const current = models.currentModel
  const lines: string[] = [models.currentPath ?? modelName.value]
  if (current) {
    lines.push(t('header.model.arch', { value: current.arch }))
    if (current.map50 !== null && current.map50 !== undefined) {
      lines.push(`mAP50 ${current.map50.toFixed(4)}`)
    }
    if (current.map50_95 !== null && current.map50_95 !== undefined) {
      lines.push(`mAP50-95 ${current.map50_95.toFixed(4)}`)
    }
  }
  return lines.join('\n')
})

async function handleCommand(command: string): Promise<void> {
  if (command === 'account') {
    accountOpen.value = true
    return
  }
  if (command === 'logout') {
    await logoutAndGoLogin()
  }
}

/** 对话框里已做过二次确认，这里只负责登出与跳转 */
async function onAccountLogout(): Promise<void> {
  await logoutAndGoLogin()
}

async function logoutAndGoLogin(): Promise<void> {
  const ok = await confirmAction({
    title: t('header.user.logout'),
    message: t('header.user.logoutConfirm'),
    confirmText: t('header.user.logoutConfirmButton'),
    danger: true
  })
  if (!ok) return
  await user.logout()
  notifySuccess(t('header.user.loggedOut'))
  await router.replace({ name: 'login' })
}

function stateClass(tone: 'ok' | 'warn' | 'err' | 'off'): string {
  return `ip-dot ip-dot--${tone}`
}

async function goModels(): Promise<void> {
  if (route.name !== 'models') await router.push({ name: 'models' })
}

async function goDetect(): Promise<void> {
  if (route.name !== 'detect') await router.push({ name: 'detect' })
}
</script>

<template>
  <header class="app-header">
    <div class="app-header__left">
      <ElButton
        class="app-header__collapse"
        text
        :aria-label="ui.sidebarCollapsed ? t('header.expandNav') : t('header.collapseNav')"
        @click="ui.toggleSidebar()"
      >
        <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
          <path
            d="M2 4h12M2 8h12M2 12h12"
            stroke="currentColor"
            stroke-width="1.5"
            stroke-linecap="round"
          />
        </svg>
      </ElButton>
      <div class="app-header__title-group">
        <h1 class="app-header__title">{{ pageTitle }}</h1>
        <p v-if="pageSub" class="app-header__subtitle">{{ pageSub }}</p>
      </div>
    </div>

    <div class="app-header__right">
      <!-- 状态读数条：把后端 / 实时通道 / 模型三组读数收进一个描边容器，
           像仪器面板的一排表头；读数本身仍是真实状态驱动。 -->
      <div class="app-header__readouts" role="group" :aria-label="t('header.systemStatus')">
      <!-- 后端与模型状态：点击读数展开完整信息与直接处置入口。
           注意内容只用文本插值渲染（不用 raw-content），避免服务端字符串被当作 HTML。 -->
      <ElPopover
        placement="bottom"
        trigger="click"
        :width="310"
        popper-class="app-header-pop"
      >
        <template #reference>
          <button
            class="app-header__chip app-header__chip--action"
            type="button"
            :aria-label="t('header.backend.aria', { status: backendLabel })"
          >
            <span :class="stateClass(backendTone)" aria-hidden="true" />
            <span class="app-header__chip-text">{{ backendLabel }}</span>
          </button>
        </template>
        <div class="app-header-pop__body">
          <p class="app-header-pop__title">{{ t('header.backend.popTitle', { status: backendLabel }) }}</p>
          <p class="app-header-pop__text">{{ backendTooltip }}</p>
          <p class="app-header-pop__hint">{{ backendAdvice }}</p>
          <div class="app-header-pop__actions">
            <ElButton v-if="!IS_EDGE" size="small" type="primary" plain @click="goModels">
              {{ t('header.goModels') }}
            </ElButton>
            <ElButton v-else size="small" type="primary" plain @click="goDetect">
              {{ t('header.goDetect') }}
            </ElButton>
          </div>
        </div>
      </ElPopover>

      <!-- 推理后端回退是部署时最容易漏的问题：配置写了 onnx 却在跑 torch，
           只看配置文件发现不了。非空时必须显式告警。 -->
      <ElPopover
        v-if="fallbackReason"
        placement="bottom"
        trigger="click"
        :width="300"
        popper-class="app-header-pop"
      >
        <template #reference>
          <button
            class="app-header__chip app-header__chip--warn app-header__chip--action"
            type="button"
            role="alert"
          >
            <span class="ip-dot ip-dot--warn" aria-hidden="true" />
            <span class="app-header__chip-text">{{ t('header.fallback.chip') }}</span>
          </button>
        </template>
        <div class="app-header-pop__body">
          <p class="app-header-pop__title">{{ t('header.fallback.title') }}</p>
          <p class="app-header-pop__text">{{ fallbackReason }}</p>
          <p class="app-header-pop__hint">
            {{ t('header.fallback.hint') }}
          </p>
        </div>
      </ElPopover>

      <ElPopover
        placement="bottom"
        trigger="click"
        :width="290"
        popper-class="app-header-pop"
      >
        <template #reference>
          <button
            class="app-header__chip app-header__chip--action"
            type="button"
            :aria-label="t('header.live.aria', { status: ui.liveSocketLabel })"
          >
            <span :class="stateClass(ui.liveSocketTone)" aria-hidden="true" />
            <span class="app-header__chip-text">{{
              t('header.live.chip', { status: ui.liveSocketLabel })
            }}</span>
          </button>
        </template>
        <div class="app-header-pop__body">
          <p class="app-header-pop__title">
            {{ t('header.live.popTitle', { status: ui.liveSocketLabel }) }}
          </p>
          <p class="app-header-pop__hint">
            {{ t('header.live.hint') }}
          </p>
          <div class="app-header-pop__actions">
            <ElButton
              size="small"
              type="primary"
              plain
              :disabled="route.name === 'detect'"
              @click="goDetect"
            >
              {{ t('header.goDetect') }}
            </ElButton>
          </div>
        </div>
      </ElPopover>

      <!-- 只显示权重文件名；完整路径与指标放进点击详情，避免标题栏被长路径撑开 -->
      <ElPopover
        placement="bottom"
        trigger="click"
        :width="310"
        popper-class="app-header-pop"
      >
        <template #reference>
          <button
            class="app-header__chip app-header__chip--model app-header__chip--action"
            type="button"
            :aria-label="t('header.model.aria', { name: modelName })"
          >
            <span class="app-header__chip-text ip-truncate">{{ modelName }}</span>
          </button>
        </template>
        <div class="app-header-pop__body">
          <p class="app-header-pop__title">{{ t('header.model.popTitle', { name: modelName }) }}</p>
          <p class="app-header-pop__text">{{ modelTooltip }}</p>
          <p class="app-header-pop__hint">
            {{ t('header.model.hint') }}
          </p>
          <div class="app-header-pop__actions">
            <ElButton
              size="small"
              type="primary"
              plain
              :disabled="route.name === 'models'"
              @click="goModels"
            >
              {{ t('header.goModels') }}
            </ElButton>
          </div>
        </div>
      </ElPopover>
      </div>

      <LanguageSwitcher />

      <ElDropdown trigger="click" @command="handleCommand">
        <button class="app-header__user" type="button" :aria-label="t('header.user.openMenu')">
          <ElAvatar :size="26" :src="user.avatarUrl || undefined">
            {{ user.initial }}
          </ElAvatar>
          <span class="app-header__user-name ip-truncate">{{ user.displayName }}</span>
        </button>
        <template #dropdown>
          <ElDropdownMenu>
            <ElDropdownItem disabled>
              {{ t('header.user.accountId', { id: formatTaskNo(user.user?.id ?? null) }) }}
            </ElDropdownItem>
            <ElDropdownItem v-if="!IS_EDGE" command="account">{{
              t('header.user.account')
            }}</ElDropdownItem>
            <ElDropdownItem v-if="!IS_EDGE" command="logout" divided>{{
              t('header.user.logout')
            }}</ElDropdownItem>
          </ElDropdownMenu>
        </template>
      </ElDropdown>
    </div>
  </header>

  <AccountDialog v-if="!IS_EDGE" v-model="accountOpen" @logout="onAccountLogout" />
</template>

<style scoped lang="scss">
.app-header {
  position: relative;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: var(--ip-header-h);
  padding: 0 28px;
  flex: 0 0 auto;
  background: rgba(255, 255, 255, 0.84);
  backdrop-filter: blur(14px);
  border-bottom: 1px solid var(--ip-line);

  &__left,
  &__right {
    display: flex;
    align-items: center;
    gap: 12px;
    min-width: 0;
  }

  &__left {
    gap: 14px;
  }

  &__right {
    flex: 0 0 auto;
  }

  &__collapse {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 38px;
    height: 38px;
    padding: 0;
    color: var(--ip-text-2);
    border: 1px solid var(--ip-line);
    border-radius: 12px;
    background: var(--ip-panel);
    transition:
      color var(--ip-dur-fast) var(--ip-ease),
      border-color var(--ip-dur-fast) var(--ip-ease),
      background var(--ip-dur-fast) var(--ip-ease);

    &:hover {
      color: var(--ip-primary-hover);
      border-color: var(--ip-primary-line);
      background: var(--ip-primary-weak);
    }
  }

  &__title-group {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  &__title {
    font-size: 20px;
    font-weight: 750;
    letter-spacing: -0.01em;
    line-height: 1.2;
    margin: 0;
    color: var(--ip-text);
  }

  &__subtitle {
    margin: 2px 0 0;
    font-size: 12px;
    letter-spacing: 0.01em;
    color: var(--ip-text-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  &__readouts {
    display: flex;
    align-items: center;
    gap: 8px;
    height: auto;
    background: transparent;
    border: none;
    border-radius: 0;
    overflow: visible;
  }

  &__chip {
    display: flex;
    align-items: center;
    gap: 7px;
    height: 34px;
    padding: 0 12px;
    background: var(--ip-panel);
    border: 1px solid var(--ip-line);
    border-radius: 999px;
    font-size: 12px;
    font-weight: 500;
    color: var(--ip-text-2);
    white-space: nowrap;
    box-shadow: 0 1px 2px rgba(16, 38, 27, 0.03);
  }

  &__chip + &__chip {
    border-left: 1px solid var(--ip-line);
  }

  &__chip--action {
    font-family: inherit;
    cursor: pointer;
    transition:
      border-color var(--ip-dur-fast) var(--ip-ease),
      background var(--ip-dur-fast) var(--ip-ease),
      box-shadow var(--ip-dur-fast) var(--ip-ease);

    &:hover {
      border-color: var(--ip-primary-line);
      box-shadow: 0 4px 12px -8px var(--ip-primary-glow);
    }
  }

  &__chip-text {
    font-size: 12px;
  }

  /* 后端回退告警：琥珀底提示 */
  &__chip--warn {
    background: var(--ip-warn-weak);
    border-color: transparent;
    color: var(--ip-warn);
    cursor: help;
  }

  /* 当前模型：只放文件名，等宽小字，完整路径与指标在提示里 */
  &__chip--model {
    max-width: 200px;
    background: var(--ip-primary-weak);
    border-color: transparent;
    font-family: var(--ip-font-mono);
    font-size: 11.5px;
    font-weight: 600;
    color: var(--ip-primary-hover);
    cursor: help;

    .app-header__chip-text {
      font-size: 11.5px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
  }

  &__user {
    display: flex;
    align-items: center;
    gap: 8px;
    height: 38px;
    padding: 3px 12px 3px 4px;
    background: var(--ip-panel);
    border: 1px solid var(--ip-line);
    border-radius: 999px;
    color: var(--ip-text);
    cursor: pointer;
    max-width: 176px;
    transition:
      border-color var(--ip-dur-fast) var(--ip-ease),
      box-shadow var(--ip-dur-fast) var(--ip-ease);

    :deep(.el-avatar) {
      background: var(--ip-primary-grad);
      color: #ffffff;
      font-weight: 700;
      font-size: 12px;
    }
  }

  &__user:hover {
    border-color: var(--ip-primary-line);
    box-shadow: 0 4px 12px -6px var(--ip-primary-glow);
  }

  &__user-name {
    font-size: 13px;
    font-weight: 650;
    max-width: 100px;
  }
}

@media (max-width: 1279px) {
  /* 小尺寸笔记本上收起状态文字，只留状态灯，避免顶栏被挤爆 */
  .app-header__chip-text {
    display: none;
  }

  .app-header__chip {
    padding: 0 11px;
  }

  /* 只留圆点后模型读数就没意义了，直接藏掉；完整模型信息在模型页/提示里 */
  .app-header__chip--model {
    display: none;
  }
}</style>


<style lang="scss">
.app-header-pop.el-popover.el-popper {
  padding: 14px;
  border-radius: var(--ip-radius-lg);
  border-color: var(--ip-line);
  box-shadow: var(--ip-shadow-md);
}

.app-header-pop {
  &__body {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  &__title {
    margin: 0;
    font-size: var(--ip-fs-sm);
    font-weight: 650;
    color: var(--ip-text);
  }

  &__text {
    margin: 0;
    font-size: var(--ip-fs-xs);
    line-height: 1.65;
    color: var(--ip-text-2);
    white-space: pre-line;
    overflow-wrap: anywhere;
  }

  &__hint {
    margin: 0;
    font-size: var(--ip-fs-xs);
    line-height: 1.6;
    color: var(--ip-text-3);
  }

  &__actions {
    display: flex;
    justify-content: flex-end;
    gap: 6px;
    margin-top: 2px;
  }
}
</style>
