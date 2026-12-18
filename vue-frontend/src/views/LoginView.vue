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
import LoginHeroArt from '@/components/login/LoginHeroArt.vue'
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
const NETWORK_ERROR_MESSAGE = '无法连接服务器，请确认后端已启动'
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

watch(activeTab, () => {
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
  if (trimmed.length < 3) return '用户名至少 3 个字符'
  if (trimmed.length > 32) return '用户名最多 32 个字符'
  return null
}

function validatePassword(value: string): string | null {
  if (value.length < 6) return '密码至少 6 位'
  if (value.length > 64) return '密码最多 64 位'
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
    errorMessage.value = '用户名或密码不正确'
    errorDetail.value = '若为首次使用请先切换到「注册」创建账号'
    invalidFields.value = new Set(['login-username', 'login-password'])
  } else if (status === null) {
    errorMessage.value = NETWORK_ERROR_MESSAGE
  } else {
    errorMessage.value = detail ?? '登录失败'
  }
}

function applyRegisterError(err: unknown): void {
  const { status, detail } = readApiError(err)
  if (status === 400) {
    errorMessage.value = detail ?? '注册失败'
    errorDetail.value = '用户名可能已被占用，请更换后重试'
    invalidFields.value = new Set(['register-username'])
  } else if (status === 401) {
    errorMessage.value = '用户名或密码不正确'
    invalidFields.value = new Set(['register-username', 'register-password'])
  } else if (status === null) {
    errorMessage.value = NETWORK_ERROR_MESSAGE
  } else {
    errorMessage.value = detail ?? '注册失败'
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
    notifySuccess(`欢迎回来，${current.username}`)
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
    errorMessage.value = '两次输入的密码不一致'
    invalidFields.value = new Set(['register-confirm'])
    registerConfirmRef.value?.focus()
    return
  }
  submitting.value = true
  const username = registerForm.username.trim()
  const password = registerForm.password
  try {
    const created = await user.register(username, password)
    notifySuccess(`账号「${created.username}」创建成功，正在登录…`)
    registerForm.username = ''
    registerForm.password = ''
    registerForm.confirm = ''
    // 注册成功后直接登录，省去用户再输一次
    loginForm.username = username
    loginForm.password = password
    const current = await user.login(username, password)
    rememberUsername(username)
    notifySuccess(`欢迎，${current.username}`)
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
      <!-- 左侧品牌区：把原先"卡片悬在大片空黑里"的观感补上内容与信息，
           让首屏就说清"这是什么、能做什么"（窄窗口会自然换行到表单上方） -->
      <aside class="login-view__hero">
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
            <h1 class="login-view__title">害虫与病虫害识别监测系统</h1>
            <p class="login-view__subtitle">Pest &amp; Disease Recognition &amp; Monitoring</p>
          </div>
        </div>

        <ul class="login-view__chips" aria-label="系统能力">
          <li>15 类害虫</li>
          <li>11 类玉米病害</li>
          <li>本地 ONNX 推理</li>
        </ul>

        <LoginHeroArt />

        <h2 class="login-view__hero-title">一台树莓派，<em>看住一片田</em></h2>
        <ul class="login-view__hero-points">
          <li>本机摄像头按间隔自动抓拍，<b>断网也能跑</b></li>
          <li>ONNX 推理跑在树莓派 CPU 上，不需要额外显卡</li>
          <li>历史记录 · 统计看板 · 报告导出（xlsx / docx / html / pdf）</li>
          <li><b>防治建议</b>：检测后直接关联知识库中的症状与防治要点</li>
        </ul>
        <p class="login-view__hero-foot">采集 → 推理 → 看板，全部在同一台设备上完成</p>
      </aside>

      <div class="login-view__panel">
        <ElTabs v-model="activeTab" class="login-view__tabs">
        <ElTabPane label="登录" name="login">
          <ElForm label-position="top" @submit.prevent="onLogin">
            <ElFormItem label="用户名" for="login-username">
              <ElInput
                id="login-username"
                ref="loginUsernameRef"
                v-model="loginForm.username"
                placeholder="请输入用户名"
                autocomplete="username"
                clearable
                :aria-invalid="invalidFields.has('login-username') || undefined"
                :aria-describedby="errorDescribedBy"
              />
            </ElFormItem>
            <ElFormItem label="密码" for="login-password">
              <ElInput
                id="login-password"
                ref="loginPasswordRef"
                v-model="loginForm.password"
                type="password"
                placeholder="请输入密码"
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
              aria-label="登录"
            >
              登录
            </ElButton>
          </ElForm>
        </ElTabPane>

        <ElTabPane label="注册" name="register">
          <ElForm label-position="top" @submit.prevent="onRegister">
            <ElFormItem label="用户名" for="register-username">
              <ElInput
                id="register-username"
                ref="registerUsernameRef"
                v-model="registerForm.username"
                placeholder="3 - 32 个字符"
                autocomplete="username"
                clearable
                :aria-invalid="invalidFields.has('register-username') || undefined"
                :aria-describedby="errorDescribedBy"
              />
            </ElFormItem>
            <ElFormItem label="密码" for="register-password">
              <ElInput
                id="register-password"
                ref="registerPasswordRef"
                v-model="registerForm.password"
                type="password"
                placeholder="至少 6 位"
                autocomplete="new-password"
                show-password
                :aria-invalid="invalidFields.has('register-password') || undefined"
                :aria-describedby="errorDescribedBy"
              />
            </ElFormItem>
            <ElFormItem label="确认密码" for="register-confirm">
              <ElInput
                id="register-confirm"
                ref="registerConfirmRef"
                v-model="registerForm.confirm"
                type="password"
                placeholder="再次输入密码"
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
              aria-label="注册并登录"
            >
              注册并登录
            </ElButton>
          </ElForm>
        </ElTabPane>
      </ElTabs>

      <!-- ErrorBanner 自带 role="alert"；外层只负责提供 aria-describedby 的锚点 -->
      <div :id="ERROR_REGION_ID" class="login-view__error-region">
        <ErrorBanner
          :message="errorMessage"
          :detail="errorDetail"
          title="操作未成功"
          @close="clearError"
        />
      </div>

      <p class="login-view__foot">
        旧桌面端账号可直接用原用户名登录。
      </p>
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
.login-view {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  padding: 24px;
  /* 左上主色光晕之外，右下补一记对称的更淡光斑：让大面积底色有呼吸感，
     但两处都只用 6-8% 透明度，仍然是"安静的数据台"而不是营销页 */
  background:
    radial-gradient(46% 38% at 88% 94%, var(--ip-primary-weak) 0%, transparent 100%),
    radial-gradient(120% 80% at 12% 8%, var(--ip-primary-weak) 0%, transparent 62%),
    var(--ip-bg);

  &__theme {
    position: absolute;
    right: 20px;
    top: 18px;
    display: flex;
    align-items: center;
    justify-content: center;
    width: 34px;
    height: 34px;
    padding: 0;
    border: 1px solid var(--ip-line);
    border-radius: 50%;
    background: var(--ip-panel);
    color: var(--ip-text-2);
    cursor: pointer;
    transition:
      color var(--ip-dur-fast) var(--ip-ease),
      border-color var(--ip-dur-fast) var(--ip-ease),
      transform var(--ip-dur-fast) var(--ip-ease);

    &:hover {
      color: var(--ip-primary-hover);
      border-color: var(--ip-primary-line);
      transform: translateY(-1px);
    }

    &:active {
      transform: translateY(0);
    }

    /* 日月切换时图标转半圈，给"模式切换"一个物理隐喻 */
    svg {
      transition: transform var(--ip-dur) var(--ip-ease);
    }

    &:hover svg {
      transform: rotate(90deg);
    }
  }

  &__shell {
    display: flex;
    align-items: stretch;
    flex-wrap: wrap;
    justify-content: center;
    gap: 22px;
    width: 100%;
    max-width: 908px;
    animation: ip-login-rise 0.42s var(--ip-ease) both;
  }

  /* 进场：整体从下方 14px 淡入；表单卡片再晚 80ms，形成轻微的错峰层次 */
  &__hero {
    animation: ip-login-rise 0.5s var(--ip-ease) 0.05s both;
  }

  &__panel {
    animation: ip-login-rise 0.5s var(--ip-ease) 0.13s both;
  }

  @keyframes ip-login-rise {
    from {
      opacity: 0;
      transform: translateY(14px);
    }
    to {
      opacity: 1;
      transform: translateY(0);
    }
  }

  /* 品牌/说明区：给首屏内容，避免一张小卡片悬在大片空黑里 */
  &__hero {
    flex: 1 1 380px;
    min-width: 0;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 14px;
    padding: 8px 4px;
    /* 光晕已上移到整页背景（见 .login-view），这里不再重复叠加 */
    border-radius: var(--ip-radius-lg);
  }

  &__hero-title {
    font-size: 30px;
    font-weight: 700;
    line-height: 1.28;
    letter-spacing: 0.005em;
    color: var(--ip-text);

    /* 关键词主色渐变：标题不再是整段同色的"说明文字" */
    em {
      font-style: normal;
      background: var(--ip-primary-grad);
      -webkit-background-clip: text;
      background-clip: text;
      color: transparent;
    }
  }

  &__hero-points {
    display: grid;
    gap: 8px;
    margin: 0;
    padding: 0;
    list-style: none;

    li {
      position: relative;
      padding-left: 18px;
      font-size: var(--ip-fs-sm);
      line-height: 1.6;
      color: var(--ip-text-2);

      &::before {
        content: '';
        position: absolute;
        left: 1px;
        top: 0.56em;
        width: 7px;
        height: 7px;
        border-radius: 2px;
        background: var(--ip-primary-grad);
      }

      b {
        color: var(--ip-text);
      }
    }
  }

  &__hero-foot {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__panel {
    flex: 0 1 396px;
    width: 100%;
    max-width: 396px;
    align-self: center;
    padding: 24px 26px 20px;
    background-color: var(--ip-panel);
    background-image: var(--ip-glass);
    border: 1px solid var(--ip-line);
    border-radius: var(--ip-radius-lg);
    box-shadow:
      inset 0 1px 0 rgba(255, 255, 255, 0.05),
      0 26px 60px -28px rgba(0, 0, 0, 0.55),
      0 8px 20px -16px rgba(0, 0, 0, 0.4);
    backdrop-filter: blur(6px);
  }

  &__brand {
    display: flex;
    align-items: center;
    gap: 13px;
  }

  /* 品牌图标放进渐变方块：比裸线条图标更像一个"产品标识" */
  &__brand-mark {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 46px;
    height: 46px;
    flex: 0 0 auto;
    border-radius: var(--ip-radius-lg);
    background: var(--ip-brand-tile);
    border: 1px solid var(--ip-primary-line);
    box-shadow:
      inset 0 1px 0 rgba(255, 255, 255, 0.16),
      0 10px 24px -14px var(--ip-primary-glow);
  }

  &__title {
    font-size: 20px;
    font-weight: 700;
    letter-spacing: 0.015em;
    line-height: 1.25;
  }

  &__subtitle {
    margin-top: 4px;
    font-size: 10px;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--ip-text-3);
    line-height: 1.5;
  }

  /* 能力胶囊：首屏三秒说清"能识别多少类"，也把品牌区撑满宽度 */
  &__chips {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin: 0;
    padding: 0;
    list-style: none;

    li {
      padding: 4px 11px;
      border: 1px solid var(--ip-line);
      border-radius: 999px;
      background: var(--ip-panel-2);
      font-size: var(--ip-fs-xs);
      line-height: 1.55;
      color: var(--ip-text-2);
      letter-spacing: 0.02em;
    }
  }

  &__tabs {
    margin-bottom: 4px;
  }

  /* ErrorBanner 默认是"页面底部固定提示"；登录卡片里有 transform/动画时，
     fixed 会以卡片为包含块，结果正好压在"登录"按钮上，错误出现后按钮点不到。
     登录页让它回到文档流：错误信息紧跟表单显示，不遮挡任何可点区域。 */
  &__error-region :deep(.error-banner) {
    position: static;
    transform: none;
    max-width: 100%;
    margin-top: 10px;
  }

  &__submit {
    width: 100%;
    height: 42px;
    margin-top: 6px;
    border: 0;
    border-radius: var(--ip-radius);
    background-image: var(--ip-primary-grad);
    font-weight: 600;
    letter-spacing: 0.02em;
    box-shadow: 0 14px 28px -16px var(--ip-primary-glow);
    transition:
      box-shadow var(--ip-dur-fast) var(--ip-ease),
      transform var(--ip-dur-fast) var(--ip-ease);

    &:hover {
      box-shadow: 0 18px 34px -14px var(--ip-primary-glow);
      transform: translateY(-1px);
    }

    &:active {
      transform: translateY(0);
    }
  }

  /* Element Plus 细节：输入框 / 标签页 / 表单标签统一到 42px 触控与主色 */
  :deep(.el-tabs__header) {
    margin-bottom: 18px;
  }

  :deep(.el-tabs__nav-wrap::after) {
    height: 1px;
    background: var(--ip-line-soft);
  }

  :deep(.el-tabs__item) {
    height: 42px;
    font-size: var(--ip-fs-body);
    font-weight: 600;
    color: var(--ip-text-2);
  }

  :deep(.el-tabs__item.is-active) {
    color: var(--ip-text);
  }

  :deep(.el-tabs__active-bar) {
    height: 2px;
    border-radius: 2px;
    background: var(--ip-primary-grad);
  }

  :deep(.el-form-item__label) {
    padding-bottom: 6px;
    font-size: var(--ip-fs-sm);
    color: var(--ip-text-2);
  }

  :deep(.el-input__wrapper) {
    height: 42px;
    border-radius: var(--ip-radius);
    background: var(--ip-panel-2);
    box-shadow: 0 0 0 1px var(--ip-line) inset;
    transition: box-shadow var(--ip-dur-fast) var(--ip-ease);
  }

  :deep(.el-input__wrapper:hover) {
    box-shadow: 0 0 0 1px var(--ip-line-strong) inset;
  }

  :deep(.el-input__wrapper.is-focus) {
    box-shadow:
      0 0 0 1px var(--ip-primary-line) inset,
      var(--ip-ring);
  }

  &__foot {
    margin-top: 14px;
    padding-top: 12px;
    border-top: 1px solid var(--ip-line-soft);
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
    line-height: 1.6;
  }
}
</style>
