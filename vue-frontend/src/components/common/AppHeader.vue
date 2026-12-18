<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ElAvatar,
  ElButton,
  ElDropdown,
  ElDropdownItem,
  ElDropdownMenu,
  ElTooltip
} from 'element-plus'
import AccountDialog from '@/components/common/AccountDialog.vue'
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
  const title = route.meta.title
  return typeof title === 'string' && title.length > 0 ? title : '害虫与病虫害识别监测系统'
})

/** 标题下的一行说明：让每个页面一眼知道"这页是干什么的" */
const PAGE_SUB: Record<string, string> = {
  detect: '拍照识别 · 记录虫情',
  history: '检测记录 · 报告导出',
  dashboard: '虫情趋势 · 分类分布',
  alerts: '阈值告警 · 处置进度',
  models: '模型注册 · 切换与对比',
  species: '识别对象 · 防治要点',
  devices: '已绑定树莓派 · 实时画面',
  device: '本机运行状态',
  audit: '操作留痕 · 哈希链校验'
}

const pageSub = computed(() => {
  const name = typeof route.name === 'string' ? route.name : ''
  return PAGE_SUB[name] ?? ''
})

const backendTone = computed<'ok' | 'warn' | 'err'>(() => {
  if (!models.backendOnline) return 'err'
  return models.modelLoaded ? 'ok' : 'warn'
})

const backendLabel = computed(() => {
  if (models.healthLoading && !models.health) return '检测后端…'
  if (!models.backendOnline) return '后端离线'
  return models.modelLoaded ? '后端在线 · 模型已加载' : '后端在线 · 未加载模型'
})

const backendTooltip = computed(() => {
  const health = models.health
  if (!health) return models.healthError ?? '无法连接 /api/health'
  const lines = [
    `版本 ${health.version}`,
    `设备 ${health.device}${health.gpu_available ? ' · GPU 可用' : ' · CPU'}`,
    `推理后端 ${health.backend}`,
    `权重 ${health.model_path ?? '未加载'}`,
    `类别 ${health.class_count ?? 0} 个`
  ]
  if (health.fallback_reason) {
    lines.push(`⚠ 后端已回退：${health.fallback_reason}`)
  }
  return lines.join('\n')
})

/** 后端回退原因（非空说明配置的后端没生效，实际用了 torch） */
const fallbackReason = computed(() => models.health?.fallback_reason ?? null)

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
    lines.push(`架构 ${current.arch}`)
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
    title: '退出登录',
    message: '确认退出当前账号？未保存的检测结果不会自动保留。',
    confirmText: '退出',
    danger: true
  })
  if (!ok) return
  await user.logout()
  notifySuccess('已退出登录')
  await router.replace({ name: 'login' })
}

function stateClass(tone: 'ok' | 'warn' | 'err' | 'off'): string {
  return `ip-dot ip-dot--${tone}`
}
</script>

<template>
  <header class="app-header">
    <div class="app-header__left">
      <ElButton
        class="app-header__collapse"
        text
        :aria-label="ui.sidebarCollapsed ? '展开导航栏' : '收起导航栏'"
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
      <!-- 后端与模型状态本来在标题下重复显示了一次，这里只保留一处，并把
           版本/设备/权重路径/回退原因都放进提示里。
           注意**不能加 raw-content**：这些字段（尤其 model_path / fallback_reason /
           device）来自 /api/health 的服务端字符串，raw-content 会走 innerHTML，
           等于把后端文本当 HTML 执行；默认的 content 走插值转义，同样一行显示。 -->
      <ElTooltip :content="backendTooltip" placement="bottom">
        <div class="app-header__chip" role="status" :aria-label="`后端状态：${backendLabel}`">
          <span :class="stateClass(backendTone)" aria-hidden="true" />
          <span class="app-header__chip-text">{{ backendLabel }}</span>
        </div>
      </ElTooltip>

      <!-- 推理后端回退是部署时最容易漏的问题：配置写了 onnx 却在跑 torch，
           只看配置文件发现不了。非空时必须显式告警。 -->
      <ElTooltip v-if="fallbackReason" :content="fallbackReason" placement="bottom">
        <div class="app-header__chip app-header__chip--warn" role="alert">
          <span class="ip-dot ip-dot--warn" aria-hidden="true" />
          <span class="app-header__chip-text">后端已回退</span>
        </div>
      </ElTooltip>

      <div
        class="app-header__chip"
        role="status"
        :aria-label="`实时通道状态：${ui.liveSocketLabel}`"
      >
        <span :class="stateClass(ui.liveSocketTone)" aria-hidden="true" />
        <span class="app-header__chip-text">实时通道 {{ ui.liveSocketLabel }}</span>
      </div>

      <!-- 只显示权重文件名；完整路径与指标进提示，避免标题栏被长路径撑开 -->
      <ElTooltip :content="modelTooltip" placement="bottom">
        <div class="app-header__chip app-header__chip--model" role="status">
          <span class="app-header__chip-text ip-truncate">{{ modelName }}</span>
        </div>
      </ElTooltip>

      <ElDropdown trigger="click" @command="handleCommand">
        <button class="app-header__user" type="button" aria-label="打开用户菜单">
          <ElAvatar :size="26" :src="user.avatarUrl || undefined">
            {{ user.initial }}
          </ElAvatar>
          <span class="app-header__user-name ip-truncate">{{ user.displayName }}</span>
        </button>
        <template #dropdown>
          <ElDropdownMenu>
            <ElDropdownItem disabled>
              账号 ID {{ formatTaskNo(user.user?.id ?? null) }}
            </ElDropdownItem>
            <ElDropdownItem v-if="!IS_EDGE" command="account">账号与密码</ElDropdownItem>
            <ElDropdownItem v-if="!IS_EDGE" command="logout" divided>退出登录</ElDropdownItem>
          </ElDropdownMenu>
        </template>
      </ElDropdown>
    </div>
  </header>

  <AccountDialog v-if="!IS_EDGE" v-model="accountOpen" @logout="onAccountLogout" />
</template>

<style scoped lang="scss">
.app-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  height: var(--ip-header-h);
  padding: 0 20px;
  background: var(--ip-panel);
  border-bottom: 1px solid var(--ip-line);
  flex: 0 0 auto;

  &__left,
  &__right {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }

  &__collapse {
    padding: 4px;
    color: var(--ip-text-2);
  }

  &__title-group {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  &__title {
    font-size: 18px;
    font-weight: 600;
    letter-spacing: 0;
    line-height: 1.25;
    margin: 0;
  }

  &__subtitle {
    margin: 2px 0 0;
    font-size: 12.5px;
    letter-spacing: 0.01em;
    color: var(--ip-text-3);
  }

  &__chip {
    display: flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 12px;
    border: 1px solid var(--ip-line);
    border-radius: 999px;
    background: var(--ip-panel);
    font-size: 12px;
    color: var(--ip-text-2);
    white-space: nowrap;
  }

  &__chip-text {
    font-size: 12px;
  }

  /* 后端回退告警：用琥珀色，区别于普通状态 */
  &__chip--warn {
    border-color: var(--ip-warn-line);
    background: var(--ip-warn-weak);
    color: var(--ip-warn);
    cursor: help;
  }

  /* 当前模型：只放文件名，完整路径与指标在提示里 */
  &__chip--model {
    max-width: 190px;
    font-family: var(--ip-font-mono);
    cursor: help;

    .app-header__chip-text {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
  }

  &__user {
    display: flex;
    align-items: center;
    gap: 7px;
    padding: 3px 8px 3px 3px;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 999px;
    color: var(--ip-text);
    cursor: pointer;
    max-width: 160px;
  }

  &__user:hover {
    border-color: var(--ip-line-strong);
    background: var(--ip-panel-2);
  }

  &__user-name {
    font-size: 12.5px;
    font-weight: 500;
    max-width: 100px;
  }
}

@media (max-width: 1279px) {
  /* 小尺寸笔记本上收起状态标签文字，只留状态灯，避免顶栏被挤爆 */
  .app-header__chip-text {
    display: none;
  }

  .app-header__chip {
    padding: 4px 6px;
  }

  /* 只留圆点后模型标签就是一个空胶囊，直接藏掉；完整模型信息在模型页/提示里 */
  .app-header__chip--model {
    display: none;
  }
}
</style>
