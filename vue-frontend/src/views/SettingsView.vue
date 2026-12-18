<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  ElAvatar,
  ElButton,
  ElForm,
  ElFormItem,
  ElInput,
  ElProgress,
  ElTag
} from 'element-plus'
import ErrorBanner from '@/components/common/ErrorBanner.vue'
import LocalCameraPanel from '@/components/detection/LocalCameraPanel.vue'
import { useModelsStore } from '@/stores/models'
import { useUserStore } from '@/stores/user'
import { formatDateTime } from '@/utils'
import { confirmAction, notifyApiError, notifySuccess, notifyWarning } from '@/utils/notify'

const user = useUserStore()
const models = useModelsStore()
const router = useRouter()

const avatarInput = ref<HTMLInputElement | null>(null)
const avatarUploading = ref(false)
const avatarPercent = ref(0)
const avatarError = ref<string | null>(null)

const passwordForm = reactive({ oldPassword: '', newPassword: '', confirmPassword: '' })
const passwordError = ref<string | null>(null)
const passwordSubmitting = ref(false)

const healthLoading = computed(() => models.healthLoading)
const health = computed(() => models.health)

const deviceText = computed(() => {
  const data = health.value
  if (!data) return '—'
  return `${data.device}${data.gpu_available ? '（GPU 可用）' : '（CPU）'}`
})

const modelStatusText = computed(() => {
  const data = health.value
  if (!data) return '未知'
  return data.model_loaded ? '已加载' : '未加载'
})

/** 后端 `class_count` 就是类别数（数字） */
const classCount = computed(() => health.value?.class_count ?? 0)

/** 后端回退原因：非空说明配置的推理后端没生效 */
const fallbackReason = computed(() => health.value?.fallback_reason ?? null)

const localHealthError = ref<string | null>(null)

function openAvatarPicker(): void {
  avatarInput.value?.click()
}

/**
 * 头像校验口径。
 *
 * 只判 `type.startsWith('image/')` 太宽松：SVG 也算 image/*，而 SVG 可以内嵌脚本，
 * 一旦被当成头像再经 <img>/后端转发出去就多了个注入面；类型白名单同时保证后端
 * 只需处理它真正支持解码的三种格式。
 * 大小上限 2 MB：512px 头像远用不到，也能挡住"误选了一张 20 MB 原图"的等待。
 */
const AVATAR_MAX_MB = 2
const AVATAR_MAX_BYTES = AVATAR_MAX_MB * 1024 * 1024
const AVATAR_TYPES: ReadonlySet<string> = new Set(['image/png', 'image/jpeg', 'image/webp'])

async function onAvatarPicked(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  // 先清空：否则同一个文件再选一次不会触发 change
  input.value = ''
  const file = files[0]
  if (!file) return
  // 上传中重复选择直接忽略，避免两个请求互相覆盖进度条
  if (avatarUploading.value) return
  if (!AVATAR_TYPES.has(file.type)) {
    notifyWarning('头像仅支持 PNG / JPEG / WebP 图片')
    return
  }
  if (file.size > AVATAR_MAX_BYTES) {
    const sizeMb = (file.size / 1024 / 1024).toFixed(1)
    notifyWarning(`头像不能超过 ${AVATAR_MAX_MB} MB（当前 ${sizeMb} MB）`)
    return
  }
  avatarUploading.value = true
  avatarPercent.value = 0
  avatarError.value = null
  try {
    await user.updateAvatar(file)
    notifySuccess('头像已更新')
  } catch (err) {
    avatarError.value = notifyApiError(err, false)
  } finally {
    avatarUploading.value = false
    avatarPercent.value = 0
  }
}

function resetPasswordForm(): void {
  passwordForm.oldPassword = ''
  passwordForm.newPassword = ''
  passwordForm.confirmPassword = ''
}

async function onChangePassword(): Promise<void> {
  passwordError.value = null
  if (passwordForm.oldPassword.length === 0) {
    passwordError.value = '请输入当前密码'
    return
  }
  if (passwordForm.newPassword.length < 6) {
    passwordError.value = '新密码至少 6 位'
    return
  }
  if (passwordForm.newPassword !== passwordForm.confirmPassword) {
    passwordError.value = '两次输入的新密码不一致'
    return
  }
  passwordSubmitting.value = true
  try {
    const message = await user.updatePassword(passwordForm.oldPassword, passwordForm.newPassword)
    notifySuccess(message || '密码已更新')
    resetPasswordForm()
  } catch (err) {
    passwordError.value = notifyApiError(err, false)
  } finally {
    passwordSubmitting.value = false
  }
}

async function onLogout(): Promise<void> {
  const ok = await confirmAction({
    title: '退出登录',
    message: '确认退出当前账号？',
    confirmText: '退出',
    danger: true
  })
  if (!ok) return
  await user.logout()
  notifySuccess('已退出登录')
  await router.replace({ name: 'login' })
}

async function refreshHealth(): Promise<void> {
  localHealthError.value = null
  await models.loadHealth()
  if (models.healthError) localHealthError.value = models.healthError
  await models.loadRegistry(true)
}

onMounted(async () => {
  await refreshHealth()
  if (user.isAuthenticated) await user.fetchMe()
})
</script>

<template>
  <div class="settings-view">
    <input
      ref="avatarInput"
      class="settings-view__input"
      type="file"
      accept="image/png,image/jpeg,image/webp"
      aria-label="选择头像图片"
      @change="onAvatarPicked"
    >

    <section class="settings-view__card ip-panel" aria-label="当前用户">
      <h2 class="ip-section-title">当前用户</h2>
      <div class="settings-view__user">
        <ElAvatar :size="56" :src="user.avatarUrl || undefined">
          {{ user.initial }}
        </ElAvatar>
        <div class="settings-view__user-info">
          <p class="settings-view__username">{{ user.displayName }}</p>
          <p class="settings-view__meta">
            创建于 {{ formatDateTime(user.user?.created_at) }} · 最近登录
            {{ formatDateTime(user.user?.last_login_at) }}
          </p>
          <div class="settings-view__tags">
            <ElTag v-if="user.mustResetPassword" size="small" type="warning" effect="plain">
              后端要求重置密码
            </ElTag>
            <ElTag size="small" effect="plain">树莓派本机账号</ElTag>
          </div>
        </div>
        <div class="settings-view__user-actions">
          <ElButton size="small" :loading="avatarUploading" aria-label="上传头像" @click="openAvatarPicker">
            上传头像
          </ElButton>
          <ElButton size="small" text type="danger" aria-label="退出登录" @click="onLogout">
            退出登录
          </ElButton>
        </div>
      </div>
      <div v-if="avatarUploading" class="settings-view__upload">
        <ElProgress :percentage="avatarPercent" :stroke-width="5" :show-text="false" />
        <span class="num settings-view__upload-percent">{{ avatarPercent }}%</span>
      </div>
      <ErrorBanner :message="avatarError" title="头像更新失败" @close="avatarError = null" />

      <ElForm label-position="top" class="settings-view__form" @submit.prevent="onChangePassword">
        <ElFormItem label="当前密码">
          <ElInput
            v-model="passwordForm.oldPassword"
            type="password"
            show-password
            autocomplete="current-password"
            placeholder="请输入当前密码"
            aria-label="当前密码"
          />
        </ElFormItem>
        <ElFormItem label="新密码">
          <ElInput
            v-model="passwordForm.newPassword"
            type="password"
            show-password
            autocomplete="new-password"
            placeholder="至少 6 位"
            aria-label="新密码"
          />
        </ElFormItem>
        <ElFormItem label="确认新密码">
          <ElInput
            v-model="passwordForm.confirmPassword"
            type="password"
            show-password
            autocomplete="new-password"
            placeholder="再次输入新密码"
            aria-label="确认新密码"
            @keyup.enter="onChangePassword"
          />
        </ElFormItem>
        <div class="settings-view__form-actions">
          <ElButton
            type="primary"
            size="small"
            :loading="passwordSubmitting"
            aria-label="提交修改密码"
            @click="onChangePassword"
          >
            提交修改
          </ElButton>
          <ElButton size="small" text aria-label="清空密码表单" @click="resetPasswordForm">
            清空
          </ElButton>
        </div>
      </ElForm>
      <ErrorBanner :message="passwordError" title="修改密码失败" @close="passwordError = null" />
    </section>

    <section class="settings-view__card ip-panel" aria-label="后端与设备信息">
      <header class="settings-view__card-head">
        <h2 class="ip-section-title">后端与设备</h2>
        <div class="settings-view__card-actions">
          <span class="settings-view__status">
            <span
              class="ip-dot"
              :class="models.backendOnline ? (models.modelLoaded ? 'ip-dot--ok' : 'ip-dot--warn') : 'ip-dot--err'"
              aria-hidden="true"
            />
            {{ models.backendOnline ? '后端在线' : '后端离线' }}
          </span>
          <ElButton size="small" :loading="healthLoading" aria-label="刷新后端状态" @click="refreshHealth">
            刷新
          </ElButton>
        </div>
      </header>

      <ErrorBanner
        v-if="localHealthError"
        :message="localHealthError"
        title="无法读取 /api/health"
        @close="localHealthError = null"
      />

      <div class="settings-view__groups">
        <section class="settings-view__group" aria-label="运行状态">
          <h3 class="settings-view__group-title">运行</h3>
          <p class="settings-view__line">
            {{ health?.status ?? '—' }} · <span class="num">v{{ health?.version ?? '—' }}</span>
          </p>
          <p class="settings-view__line">
            {{ deviceText }} · <span class="num">{{ health?.backend ?? '—' }}</span>
          </p>
        </section>
        <section class="settings-view__group" aria-label="模型状态">
          <h3 class="settings-view__group-title">模型</h3>
          <p class="settings-view__line">{{ models.currentName }}</p>
          <p class="settings-view__line">
            <ElTag size="small" effect="plain" :type="models.modelLoaded ? 'success' : 'warning'">
              {{ modelStatusText }}
            </ElTag>
            <span class="settings-view__line-sep">·</span>
            <span class="num">{{ classCount }}</span> 类
          </p>
          <p class="settings-view__line num settings-view__path" :title="health?.model_path ?? ''">
            {{ health?.model_path ?? '—' }}
          </p>
        </section>
      </div>

      <p v-if="fallbackReason" class="settings-view__warn">
        推理后端发生回退：{{ fallbackReason }}
        <br />
        请检查 inference.backend 与对应依赖（例如 onnxruntime）是否已安装。
      </p>
    </section>

    <!-- 边缘盒子自己插着的摄像头：状态、手动抓拍与排障都在这一块 -->
    <LocalCameraPanel />
  </div>
</template>

<style scoped lang="scss">
.settings-view {
  display: flex;
  flex-direction: column;
  gap: var(--ip-gap);
  padding: 18px 28px 28px;
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;

  &__input {
    position: absolute;
    width: 1px;
    height: 1px;
    opacity: 0;
    pointer-events: none;
  }

  &__card {
    padding: 20px 22px;
    display: flex;
    flex-direction: column;
    gap: 14px;
    border-radius: var(--ip-radius-lg);
  }

  &__card-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }

  &__card-actions {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  &__status {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__user {
    display: flex;
    align-items: center;
    gap: 14px;
  }

  &__user-info {
    flex: 1 1 auto;
    min-width: 0;
  }

  &__username {
    font-size: var(--ip-fs-md);
    font-weight: 600;
    color: var(--ip-text);
  }

  &__meta {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
    line-height: 1.6;
  }

  &__tags {
    display: flex;
    gap: 6px;
    margin-top: 4px;
  }

  &__user-actions {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  &__upload {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__upload-percent {
    min-width: 36px;
  }

  &__form {
    max-width: 360px;
  }

  &__form-actions {
    display: flex;
    gap: 8px;
  }

  &__path {
    word-break: break-all;
    color: var(--ip-text-3);
  }

  &__groups {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 16px;
    margin-top: 12px;
    padding: 16px;
    border-radius: 12px;
    background: var(--ip-panel-2);
  }

  &__group {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }

  &__group-title {
    margin-bottom: 2px;
    font-size: var(--ip-fs-xs);
    font-weight: 600;
    letter-spacing: 0.04em;
    color: var(--ip-text-2);
  }

  &__line {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 4px;
    min-width: 0;
    font-size: var(--ip-fs-xs);
    line-height: 1.6;
    color: var(--ip-text-2);
  }

  &__line-sep {
    color: var(--ip-text-3);
  }

  &__warn {
    font-size: var(--ip-fs-xs);
    color: var(--ip-warn);
    line-height: 1.6;
  }
}
</style>
