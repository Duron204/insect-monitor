<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ElButton,
  ElForm,
  ElFormItem,
  ElInput,
  ElTabPane,
  ElTabs,
  type InputInstance
} from 'element-plus'
import ErrorBanner from '@/components/common/ErrorBanner.vue'
import LanguageSwitcher from '@/components/common/LanguageSwitcher.vue'
import LoginHeroArt from '@/components/login/LoginHeroArt.vue'
import { locale, t } from '@/i18n'
import { useUserStore } from '@/stores/user'
import { notifySuccess } from '@/utils/notify'
import { useClassCount } from '@/composables/useClassCount'

const user = useUserStore()
const route = useRoute()
const router = useRouter()

/* 预取类别数（登录后各页面会用到） */
const { ensureCount } = useClassCount()

/** 登录后的默认落地页 */
const DEFAULT_REDIRECT = '/detect'
/** 只记住用户名：密码、令牌一律不落盘 */
const REMEMBERED_USERNAME_KEY = 'ip_remembered_username'
/** 错误文案所在区域的 id，供输入框的 aria-describedby 引用 */
const ERROR_REGION_ID = 'login-error-region'

function readRememberedUsername(): string {
  try {
    return window.localStorage.getItem(REMEMBERED_USERNAME_KEY) ?? ''
  } catch {
    return ''
  }
}

function rememberUsername(value: string): void {
  try {
    window.localStorage.setItem(REMEMBERED_USERNAME_KEY, value)
  } catch {
    /* 隐私模式下 localStorage 不可用；记不住不影响本次登录 */
  }
}

/**
 * 登录后的跳转目标只接受站内相对路径。
 *
 * `route.query.redirect` 来自 URL，任何人都能构造；直接交给 router.replace()
 * 会把用户带到 `https://…`、`//evil.com`、`javascript:` 这类站外地址或伪协议
 * （开放重定向）。非法值一律回落到默认页。
 */
const redirectTarget = computed(() => {
  const raw = route.query.redirect
  if (typeof raw !== 'string') return DEFAULT_REDIRECT
  const value = raw.trim()
  if (value.length === 0) return DEFAULT_REDIRECT
  // 站内路径必须以单个 `/` 开头；`//host`、`/\host` 都是协议相对地址
  if (!value.startsWith('/') || value.startsWith('//') || value.startsWith('/\\')) {
    return DEFAULT_REDIRECT
  }
  // 反斜杠和控制字符会被浏览器归一化成别的 URL，直接拒绝
  if (/[\\\u0000-\u001f]/.test(value)) return DEFAULT_REDIRECT
  try {
    const resolved = new URL(value, window.location.origin)
    if (resolved.origin !== window.location.origin) return DEFAULT_REDIRECT
    // 已登录还回登录页会形成循环
    if (resolved.pathname === '/login' || resolved.pathname.startsWith('/login/')) {
      return DEFAULT_REDIRECT
    }
    return `${resolved.pathname}${resolved.search}${resolved.hash}`
  } catch {
    return DEFAULT_REDIRECT
  }
})

const activeTab = ref<'login' | 'register'>('login')
const submitting = ref(false)
const errorMessage = ref<string | null>(null)
const errorDetail = ref<string | null>(null)
/** 最近一次校验/服务端判定为无效的字段，用于 aria-invalid */
const invalidFields = ref<ReadonlySet<string>>(new Set())
/** 已有会话时不渲染登录表单，直接跳走（避免表单闪一下） */
const redirectingAway = ref(user.isAuthenticated)

const loginUsernameRef = ref<InputInstance | null>(null)
const loginPasswordRef = ref<InputInstance | null>(null)
const registerUsernameRef = ref<InputInstance | null>(null)
const registerPasswordRef = ref<InputInstance | null>(null)
const registerConfirmRef = ref<InputInstance | null>(null)

const loginForm = reactive({ username: readRememberedUsername(), password: '' })
const registerForm = reactive({ username: '', password: '', confirm: '' })

const errorDescribedBy = computed(() => (errorMessage.value ? ERROR_REGION_ID : undefined))

onMounted(() => {
  if (redirectingAway.value) {
    void navigateAfterLogin()
    return
  }
  void ensureCount()
  // 用户名 autofocus：等 Element Plus 的 input 真正挂载后再聚焦
  void nextTick(() => loginUsernameRef.value?.focus())
})

/* Error text is stored already translated, so drop it when the language changes */
watch([activeTab, locale], () => {
  clearError()
})

/* 用户一开始编辑就撤掉 aria-invalid，避免读屏一直提示"无效" */
watch(
  () => [
    loginForm.username,
    loginForm.password,
    registerForm.username,
    registerForm.password,
    registerForm.confirm
  ],
  () => {
    if (invalidFields.value.size > 0) invalidFields.value = new Set()
  }
)

function clearError(): void {
  errorMessage.value = null
  errorDetail.value = null
  invalidFields.value = new Set()
}

function validateUsername(value: string): string | null {
  const trimmed = value.trim()
  if (trimmed.length < 3) return t('login.error.usernameTooShort')
  if (trimmed.length > 32) return t('login.error.usernameTooLong')
  return null
}

function validatePassword(value: string): string | null {
  if (value.length < 6) return t('login.error.passwordTooShort')
  if (value.length > 64) return t('login.error.passwordTooLong')
  return null
}

/**
 * 从 `api/client.ts` 的 normalizeError() 结果里取状态码与后端 detail。
 * status === null 表示网络不可达/超时（axios 没拿到响应）。
 */
function readApiError(err: unknown): {
  status: number | null | undefined
  detail: string | null
} {
  const shaped = (typeof err === 'object' && err !== null ? err : {}) as {
    status?: unknown
    message?: unknown
  }
  const status =
    typeof shaped.status === 'number' || shaped.status === null ? shaped.status : undefined
  const detail =
    typeof shaped.message === 'string' && shaped.message.trim().length > 0
      ? shaped.message.trim()
      : null
  return { status, detail }
}

/** 登录失败文案：401 / 网络超时 / 其余用后端 detail */
function applyLoginError(err: unknown): void {
  const { status, detail } = readApiError(err)
  if (status === 401) {
    errorMessage.value = t('login.error.badCredentials')
    errorDetail.value = t('login.error.badCredentialsDetail')
    invalidFields.value = new Set(['login-username', 'login-password'])
  } else if (status === null) {
    errorMessage.value = t('login.error.network')
  } else {
    errorMessage.value = detail ?? t('login.error.loginFailed')
  }
}

function applyRegisterError(err: unknown): void {
  const { status, detail } = readApiError(err)
  if (status === 400) {
    errorMessage.value = detail ?? t('login.error.registerFailed')
    errorDetail.value = t('login.error.registerFailedDetail')
    invalidFields.value = new Set(['register-username'])
  } else if (status === 401) {
    errorMessage.value = t('login.error.badCredentials')
    invalidFields.value = new Set(['register-username', 'register-password'])
  } else if (status === null) {
    errorMessage.value = t('login.error.network')
  } else {
    errorMessage.value = detail ?? t('login.error.registerFailed')
  }
}

/** 跳转到 redirect 目标；目标路由不存在时回落到默认页，避免停在空白页 */
async function navigateAfterLogin(): Promise<void> {
  const target = redirectTarget.value
  const failure = await router.replace(target)
  if (failure && target !== DEFAULT_REDIRECT) {
    await router.replace(DEFAULT_REDIRECT)
  }
}

async function onLogin(): Promise<void> {
  if (submitting.value) return
  clearError()
  const usernameError = validateUsername(loginForm.username)
  if (usernameError) {
    errorMessage.value = usernameError
    invalidFields.value = new Set(['login-username'])
    loginUsernameRef.value?.focus()
    return
  }
  const passwordError = validatePassword(loginForm.password)
  if (passwordError) {
    errorMessage.value = passwordError
    invalidFields.value = new Set(['login-password'])
    loginPasswordRef.value?.focus()
    return
  }
  submitting.value = true
  const username = loginForm.username.trim()
  try {
    const current = await user.login(username, loginForm.password)
    rememberUsername(username)
    notifySuccess(t('login.welcomeBackUser', { name: current.username }))
    await navigateAfterLogin()
  } catch (err) {
    applyLoginError(err)
  } finally {
    submitting.value = false
  }
}

async function onRegister(): Promise<void> {
  if (submitting.value) return
  clearError()
  const usernameError = validateUsername(registerForm.username)
  if (usernameError) {
    errorMessage.value = usernameError
    invalidFields.value = new Set(['register-username'])
    registerUsernameRef.value?.focus()
    return
  }
  const passwordError = validatePassword(registerForm.password)
  if (passwordError) {
    errorMessage.value = passwordError
    invalidFields.value = new Set(['register-password'])
    registerPasswordRef.value?.focus()
    return
  }
  if (registerForm.password !== registerForm.confirm) {
    errorMessage.value = t('login.error.passwordMismatch')
    invalidFields.value = new Set(['register-confirm'])
    registerConfirmRef.value?.focus()
    return
  }
  submitting.value = true
  const username = registerForm.username.trim()
  const password = registerForm.password
  try {
    const created = await user.register(username, password)
    notifySuccess(t('login.accountCreated', { name: created.username }))
    registerForm.username = ''
    registerForm.password = ''
    registerForm.confirm = ''
    // 注册成功后直接登录，省去用户再输一次
    loginForm.username = username
    loginForm.password = password
    const current = await user.login(username, password)
    rememberUsername(username)
    notifySuccess(t('login.welcomeUser', { name: current.username }))
    await navigateAfterLogin()
  } catch (err) {
    applyRegisterError(err)
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="login-view">
    <!-- 已有会话：不渲染表单，直接去 redirect/首页 -->
    <div v-if="!redirectingAway" class="login-view__shell">
      <!-- 左侧品牌区：手绘田间监测插画 + 一句说明；浅雾绿底铺满半个视口 -->
      <aside class="login-view__hero">
        <div class="login-view__hero-inner">
          <div class="login-view__brand">
            <span class="login-view__brand-mark" aria-hidden="true">
              <svg viewBox="0 0 32 32" width="26" height="26">
                <path
                  d="M16 29c0-7 2.2-12.6 8.4-16.8M16 29c0-7-2.2-12.6-8.4-16.8M16 29v-8.4"
                  fill="none"
                  stroke="var(--ip-primary)"
                  stroke-width="1.8"
                  stroke-linecap="round"
                />
                <path
                  d="M16 12.6c3.6 0 6.4-2.2 7.6-5.8-3.9-1.1-6.7 1.1-7.6 4.7M16 12.6c-3.6 0-6.4-2.2-7.6-5.8 3.9-1.1 6.7 1.1 7.6 4.7"
                  fill="none"
                  stroke="var(--ip-primary)"
                  stroke-width="1.6"
                  stroke-linecap="round"
                />
              </svg>
            </span>
            <div>
              <h1 class="login-view__title">{{ t('app.title') }}</h1>
              <p v-if="locale !== 'en'" class="login-view__subtitle">Pest &amp; Disease Recognition &amp; Monitoring</p>
            </div>
          </div>

          <div class="login-view__copy">
            <h2 class="login-view__hero-title">
              {{ t('login.heroTitle') }}<em>{{ t('login.heroTitleAccent') }}</em>
            </h2>
            <p class="login-view__hero-lead">{{ t('login.heroLead') }}</p>
          </div>

          <LoginHeroArt />
        </div>
      </aside>

      <div class="login-view__panel">
        <LanguageSwitcher class="login-view__lang" />
        <div class="login-view__form-card">
          <div class="login-view__form-head">
            <h2>{{ activeTab === 'login' ? t('login.welcomeBack') : t('login.createAccount') }}</h2>
            <p>{{ activeTab === 'login' ? t('login.loginLead') : t('login.registerLead') }}</p>
          </div>
        <ElTabs v-model="activeTab" class="login-view__tabs">
        <ElTabPane :label="t('login.loginTab')" name="login">
          <ElForm label-position="top" @submit.prevent="onLogin">
            <ElFormItem :label="t('login.username')" for="login-username">
              <ElInput
                id="login-username"
                ref="loginUsernameRef"
                v-model="loginForm.username"
                :placeholder="t('login.usernamePlaceholder')"
                autocomplete="username"
                clearable
                :aria-invalid="invalidFields.has('login-username') || undefined"
                :aria-describedby="errorDescribedBy"
              />
            </ElFormItem>
            <ElFormItem :label="t('login.password')" for="login-password">
              <ElInput
                id="login-password"
                ref="loginPasswordRef"
                v-model="loginForm.password"
                type="password"
                :placeholder="t('login.passwordPlaceholder')"
                autocomplete="current-password"
                show-password
                :aria-invalid="invalidFields.has('login-password') || undefined"
                :aria-describedby="errorDescribedBy"
              />
            </ElFormItem>
            <ElButton
              class="login-view__submit"
              type="primary"
              native-type="submit"
              :loading="submitting"
              :disabled="submitting"
              :aria-label="t('login.submit')"
            >
              {{ t('login.submit') }}
            </ElButton>
          </ElForm>
        </ElTabPane>

        <ElTabPane :label="t('login.registerTab')" name="register">
          <ElForm label-position="top" @submit.prevent="onRegister">
            <ElFormItem :label="t('login.username')" for="register-username">
              <ElInput
                id="register-username"
                ref="registerUsernameRef"
                v-model="registerForm.username"
                :placeholder="t('login.newUsernamePlaceholder')"
                autocomplete="username"
                clearable
                :aria-invalid="invalidFields.has('register-username') || undefined"
                :aria-describedby="errorDescribedBy"
              />
            </ElFormItem>
            <ElFormItem :label="t('login.password')" for="register-password">
              <ElInput
                id="register-password"
                ref="registerPasswordRef"
                v-model="registerForm.password"
                type="password"
                :placeholder="t('login.newPasswordPlaceholder')"
                autocomplete="new-password"
                show-password
                :aria-invalid="invalidFields.has('register-password') || undefined"
                :aria-describedby="errorDescribedBy"
              />
            </ElFormItem>
            <ElFormItem :label="t('login.confirmPassword')" for="register-confirm">
              <ElInput
                id="register-confirm"
                ref="registerConfirmRef"
                v-model="registerForm.confirm"
                type="password"
                :placeholder="t('login.confirmPasswordPlaceholder')"
                autocomplete="new-password"
                show-password
                :aria-invalid="invalidFields.has('register-confirm') || undefined"
                :aria-describedby="errorDescribedBy"
              />
            </ElFormItem>
            <ElButton
              class="login-view__submit"
              type="primary"
              native-type="submit"
              :loading="submitting"
              :disabled="submitting"
              :aria-label="t('login.submitRegister')"
            >
              {{ t('login.submitRegister') }}
            </ElButton>
          </ElForm>
        </ElTabPane>
      </ElTabs>

      <!-- ErrorBanner 自带 role="alert"；外层只负责提供 aria-describedby 的锚点 -->
      <div :id="ERROR_REGION_ID" class="login-view__error-region">
        <ErrorBanner
          :message="errorMessage"
          :detail="errorDetail"
          :title="t('login.error.title')"
          @close="clearError"
        />
      </div>

        </div>
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
.login-view {
  position: relative;
  min-height: 100vh;
  background:
    radial-gradient(52% 46% at 8% 6%, rgba(27, 189, 124, 0.14) 0%, transparent 65%),
    radial-gradient(42% 42% at 96% 96%, rgba(240, 160, 32, 0.1) 0%, transparent 68%),
    linear-gradient(135deg, #f1fbf5 0%, #e9f7f0 48%, #f7fbf9 100%);
  overflow-x: hidden;

  &__shell {
    display: grid;
    grid-template-columns: minmax(0, 1.06fr) minmax(440px, 0.94fr);
    align-items: stretch;
    width: 100%;
    min-height: 100vh;
    animation: ip-login-rise 0.42s var(--ip-ease) both;
  }

  &__hero {
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: clamp(30px, 4vw, 56px) clamp(28px, 4.5vw, 68px);
    overflow: hidden;

    &::before {
      content: '';
      position: absolute;
      inset: 0;
      background-image: radial-gradient(rgba(15, 149, 95, 0.13) 1px, transparent 1px);
      background-size: 26px 26px;
      mask-image: linear-gradient(155deg, rgba(0, 0, 0, 0.75) 0%, rgba(0, 0, 0, 0.2) 65%, transparent 100%);
      -webkit-mask-image: linear-gradient(155deg, rgba(0, 0, 0, 0.75) 0%, rgba(0, 0, 0, 0.2) 65%, transparent 100%);
      pointer-events: none;
    }

    &::after {
      content: '';
      position: absolute;
      right: -170px;
      top: -180px;
      width: 440px;
      height: 440px;
      border-radius: 50%;
      background: radial-gradient(circle, rgba(27, 189, 124, 0.16) 0%, transparent 68%);
      pointer-events: none;
    }
  }

  &__hero-inner {
    position: relative;
    z-index: 1;
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 20px;
    width: 100%;
    max-width: 620px;
    animation: ip-login-rise 0.5s var(--ip-ease) 0.04s both;
  }

  &__brand {
    display: flex;
    align-items: center;
    gap: 12px;
  }

  &__brand-mark {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 44px;
    height: 44px;
    flex: 0 0 auto;
    border-radius: 13px;
    color: #ffffff;
    background: var(--ip-primary-grad);
    box-shadow: 0 10px 22px -10px var(--ip-primary-glow);

    svg path {
      stroke: currentColor;
    }
  }

  &__title {
    font-size: 19px;
    font-weight: 750;
    letter-spacing: 0.01em;
    line-height: 1.25;
    color: var(--ip-text);
  }

  &__subtitle {
    margin-top: 3px;
    font-size: 10px;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--ip-text-3);
    line-height: 1.5;
  }

  &__copy {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  &__hero-title {
    margin: 0;
    font-size: clamp(30px, 2.9vw, 44px);
    font-weight: 800;
    line-height: 1.25;
    letter-spacing: -0.01em;
    text-wrap: balance;
    color: var(--ip-text);

    em {
      font-style: normal;
      background: linear-gradient(120deg, #12a268, #0a7c50);
      -webkit-background-clip: text;
      background-clip: text;
      color: transparent;
    }
  }

  &__hero-lead {
    margin: 0;
    font-size: 15px;
    line-height: 1.7;
    color: var(--ip-text-2);
  }

  &__lang {
    position: absolute;
    top: 20px;
    right: 24px;
  }

  &__panel {
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: clamp(28px, 4vw, 56px);
    background: rgba(255, 255, 255, 0.68);
    backdrop-filter: blur(10px);
    border-left: 1px solid rgba(15, 149, 95, 0.12);
  }

  &__form-card {
    width: 100%;
    max-width: 410px;
    padding: 38px 36px 30px;
    background: #ffffff;
    border: 1px solid var(--ip-line);
    border-radius: 24px;
    box-shadow:
      0 30px 70px -34px rgba(15, 70, 48, 0.3),
      0 8px 24px -16px rgba(15, 70, 48, 0.12);
    animation: ip-login-rise 0.5s var(--ip-ease) 0.1s both;
  }

  &__form-head {
    margin-bottom: 18px;

    h2 {
      margin: 0;
      font-size: 24px;
      font-weight: 800;
      letter-spacing: -0.01em;
      line-height: 1.25;
      color: var(--ip-text);
    }

    p {
      margin: 6px 0 0;
      font-size: 13px;
      color: var(--ip-text-3);
    }
  }

  &__tabs {
    margin-bottom: 4px;
  }

  &__tabs :deep(.el-tabs__header) {
    margin-bottom: 18px;
  }

  &__tabs :deep(.el-tabs__item) {
    height: 42px;
    font-size: 15px;
    font-weight: 600;
    color: var(--ip-text-3);
  }

  &__tabs :deep(.el-tabs__item.is-active) {
    color: var(--ip-primary);
  }

  &__tabs :deep(.el-tabs__nav-wrap::after) {
    height: 1px;
    background: var(--ip-line);
  }

  &__tabs :deep(.el-tabs__active-bar) {
    height: 3px;
    border-radius: 999px;
    background: var(--ip-primary);
  }

  :deep(.el-form-item) {
    margin-bottom: 18px;
  }

  :deep(.el-form-item__label) {
    padding-bottom: 6px;
    font-size: 13px;
    font-weight: 600;
    color: var(--ip-text-2);
  }

  :deep(.el-input__wrapper) {
    height: 46px;
    border-radius: 12px;
    background: var(--ip-panel-2);
    box-shadow: 0 0 0 1px var(--ip-line) inset;
    font-size: 14px;
    padding: 0 14px;
  }

  :deep(.el-input__wrapper:hover) {
    background: var(--ip-panel);
    box-shadow: 0 0 0 1px var(--ip-line-strong) inset;
  }

  :deep(.el-input__wrapper.is-focus) {
    background: var(--ip-panel);
    box-shadow:
      0 0 0 1px var(--ip-primary) inset,
      var(--ip-ring);
  }

  &__error-region :deep(.error-banner) {
    position: static;
    transform: none;
    max-width: 100%;
    margin-top: 10px;
  }

  &__submit {
    width: 100%;
    height: 46px;
    margin-top: 10px;
    border: 0;
    border-radius: 12px;
    background: var(--ip-primary-grad);
    font-size: 15px;
    font-weight: 700;
    letter-spacing: 0.02em;
    box-shadow: 0 12px 24px -10px var(--ip-primary-glow);
    transition:
      transform var(--ip-dur-fast) var(--ip-ease),
      box-shadow var(--ip-dur-fast) var(--ip-ease),
      filter var(--ip-dur-fast) var(--ip-ease);

    &:hover {
      filter: brightness(1.04);
      transform: translateY(-1px);
      box-shadow: 0 16px 28px -10px var(--ip-primary-glow);
    }

    &:active {
      transform: translateY(0);
      filter: brightness(0.97);
    }
  }

}

@keyframes ip-login-rise {
  from {
    opacity: 0;
    transform: translateY(12px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@media (max-width: 1024px) {
  .login-view__shell {
    grid-template-columns: minmax(0, 1fr) minmax(400px, 0.86fr);
  }

  .login-view__hero {
    padding: 28px 28px;
  }

  .login-view__hero-title {
    font-size: 30px;
  }
}

@media (max-width: 900px) {
  .login-view__shell {
    grid-template-columns: 1fr;
  }

  .login-view__hero {
    padding: 30px 24px 22px;
  }

  .login-view__hero-inner {
    align-items: center;
    text-align: center;
    gap: 14px;
  }

  .login-view__hero :deep(.login-hero-art) {
    display: none;
  }

  .login-view__panel {
    align-items: flex-start;
    padding: 8px 20px 36px;
    background: transparent;
    backdrop-filter: none;
    border-left: none;
  }

  .login-view__form-card {
    max-width: 460px;
    margin: 0 auto;
    padding: 28px 24px 24px;
  }
}
</style>
