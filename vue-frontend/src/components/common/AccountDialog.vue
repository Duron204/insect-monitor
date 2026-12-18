<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import {
  ElAvatar,
  ElButton,
  ElDialog,
  ElForm,
  ElFormItem,
  ElInput,
  ElProgress,
  ElTag
} from 'element-plus'
import ErrorBanner from '@/components/common/ErrorBanner.vue'
import { useUserStore } from '@/stores/user'
import { formatDateTime, formatNumber } from '@/utils'
import { confirmAction, notifyApiError, notifySuccess, notifyWarning } from '@/utils/notify'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  logout: []
}>()

const user = useUserStore()

const open = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value)
})

const avatarInput = ref<HTMLInputElement | null>(null)
const avatarUploading = ref(false)
const avatarPercent = ref(0)
const avatarError = ref<string | null>(null)

const passwordForm = reactive({ oldPassword: '', newPassword: '', confirmPassword: '' })
const passwordError = ref<string | null>(null)
const passwordSubmitting = ref(false)

function openAvatarPicker(): void {
  avatarInput.value?.click()
}

async function onAvatarPicked(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  const file = files[0]
  if (!file) return
  if (!file.type.startsWith('image/')) {
    notifyWarning('头像必须是图片文件')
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
    const message = await user.updatePassword(
      passwordForm.oldPassword,
      passwordForm.newPassword
    )
    notifySuccess(message || '密码已更新')
    resetPasswordForm()
  } catch (err) {
    passwordError.value = notifyApiError(err, false)
  } finally {
    passwordSubmitting.value = false
  }
}

/** 退出登录的确认与登出在这里做，跳转由 AppHeader 负责 */
async function onLogout(): Promise<void> {
  const ok = await confirmAction({
    title: '退出登录',
    message: '确认退出当前账号？',
    confirmText: '退出',
    danger: true
  })
  if (!ok) return
  open.value = false
  emit('logout')
}
</script>

<template>
  <ElDialog v-model="open" title="账号与密码" width="440px" align-center>
    <div class="account-dialog">
      <input
        ref="avatarInput"
        class="account-dialog__input"
        type="file"
        accept="image/*"
        aria-label="选择头像图片"
        @change="onAvatarPicked"
      >

      <div class="account-dialog__user">
        <ElAvatar :size="48" :src="user.avatarUrl || undefined">{{ user.initial }}</ElAvatar>
        <div class="account-dialog__user-info">
          <p class="account-dialog__name">{{ user.displayName }}</p>
          <p class="account-dialog__meta">
            账号 ID <span class="num">{{ formatNumber(user.user?.id ?? null) }}</span>
            · 创建于 {{ formatDateTime(user.user?.created_at) }}
          </p>
          <p class="account-dialog__meta">
            最近登录 {{ formatDateTime(user.user?.last_login_at) }}
          </p>
        </div>
        <ElButton size="small" :loading="avatarUploading" @click="openAvatarPicker">
          换头像
        </ElButton>
      </div>
      <div v-if="avatarUploading" class="account-dialog__upload">
        <ElProgress :percentage="avatarPercent" :stroke-width="5" :show-text="false" />
        <span class="num">{{ avatarPercent }}%</span>
      </div>
      <ErrorBanner :message="avatarError" title="头像更新失败" @close="avatarError = null" />

      <ElTag v-if="user.mustResetPassword" size="small" type="warning" effect="plain">
        后端要求重置密码
      </ElTag>

      <ElForm label-position="top" class="account-dialog__form" @submit.prevent="onChangePassword">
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
        <div class="account-dialog__actions">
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

      <div class="account-dialog__logout">
        <ElButton size="small" text type="danger" aria-label="退出登录" @click="onLogout">
          退出登录
        </ElButton>
      </div>
    </div>
  </ElDialog>
</template>

<style scoped lang="scss">
.account-dialog {
  display: flex;
  flex-direction: column;
  gap: 12px;

  &__input {
    display: none;
  }

  &__user {
    display: flex;
    align-items: center;
    gap: 12px;
  }

  &__user-info {
    flex: 1 1 auto;
    min-width: 0;
  }

  &__name {
    font-weight: 600;
    color: var(--ip-text);
  }

  &__meta {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
    line-height: 1.5;
  }

  &__upload {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__form {
    margin-top: 4px;
  }

  &__actions {
    display: flex;
    gap: 8px;
  }

  &__logout {
    display: flex;
    justify-content: flex-end;
    border-top: 1px solid var(--ip-line);
    padding-top: 10px;
  }
}
</style>
