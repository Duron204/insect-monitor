<template>
  <MobileShell title="" :tabs="false">
    <section class="login">
      <div class="login__brand">
        <span class="login__mark">病</span>
        <div>
          <h1 class="login__title">害虫与病虫害识别监测</h1>
          <p class="login__en">PEST &amp; DISEASE RECOGNITION &amp; MONITORING</p>
        </div>
      </div>
      <p class="login__hint">用电脑端同一个账号登录；登录后手机就能看告警和历史。</p>

      <form class="login__form" @submit.prevent="submit">
        <label class="login__label" for="m-username">用户名</label>
        <input
          id="m-username"
          v-model.trim="username"
          class="login__input"
          type="text"
          autocomplete="username"
          placeholder="请输入用户名"
          :disabled="submitting"
        />

        <label class="login__label" for="m-password">密码</label>
        <input
          id="m-password"
          v-model="password"
          class="login__input"
          type="password"
          autocomplete="current-password"
          placeholder="请输入密码"
          :disabled="submitting"
        />

        <p v-if="error" class="login__error" role="alert">{{ error }}</p>

        <button class="login__submit" type="submit" :disabled="submitting || !username || !password">
          {{ submitting ? '登录中…' : '登录' }}
        </button>
      </form>

      <p class="login__tip">打不开或提示连不上：确认手机和电脑在同一个 Wi-Fi，且电脑上已启动服务。</p>
    </section>
  </MobileShell>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import MobileShell from '@/components/mobile/MobileShell.vue'
import { useUserStore } from '@/stores/user'
import { getToken } from '@/api/client'
import { handSessionToApp } from '@/composables/useAndroidBridge'

const router = useRouter()
const route = useRoute()
const userStore = useUserStore()

const username = ref('')
const password = ref('')
const error = ref('')
const submitting = ref(false)

function safeRedirect(): string {
  const raw = route.query.redirect
  const target = typeof raw === 'string' ? raw : ''
  if (!target.startsWith('/m/') || target.startsWith('//') || target.includes(String.fromCharCode(92))) {
    return '/m/alerts'
  }
  return target
}

async function submit(): Promise<void> {
  if (submitting.value) return
  error.value = ''
  submitting.value = true
  try {
    await userStore.login(username.value, password.value)
    const token = getToken()
    if (token) handSessionToApp(token, username.value)
    await router.replace(safeRedirect())
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err)
    error.value = /401|用户名或密码/.test(message) ? '用户名或密码不正确' : message
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped lang="scss">
.login {
  padding: 8px 4px 0;

  &__brand {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 14px;
  }

  &__mark {
    width: 52px;
    height: 52px;
    flex: 0 0 auto;
    display: grid;
    place-items: center;
    border-radius: 16px;
    background: var(--mm-grad);
    color: #fff;
    font-size: 24px;
    font-weight: 700;
    box-shadow: 0 8px 20px rgba(14, 159, 110, 0.28);
  }

  &__title {
    margin: 0;
    font-size: 19px;
    font-weight: 700;
  }

  &__en {
    margin: 4px 0 0;
    font-size: 9px;
    letter-spacing: 0.14em;
    color: var(--mm-muted);
  }

  &__hint {
    margin: 0 0 18px;
    font-size: 12.5px;
    line-height: 1.6;
    color: var(--mm-muted);
  }

  &__form {
    display: flex;
    flex-direction: column;
  }

  &__label {
    margin: 12px 0 6px;
    font-size: 12.5px;
    color: var(--mm-muted);
  }

  &__input {
    height: 48px;
    padding: 0 14px;
    border: 1px solid var(--mm-line);
    border-radius: var(--mm-radius-btn);
    background: var(--mm-card);
    color: var(--mm-ink);
    font-size: 15px;
    outline: none;

    &:focus {
      border-color: var(--mm-primary);
      box-shadow: 0 0 0 3px rgba(14, 159, 110, 0.14);
    }
  }

  &__error {
    margin: 12px 0 0;
    padding: 10px 12px;
    border-radius: 12px;
    background: var(--ip-danger-weak);
    color: var(--ip-danger);
    font-size: 13px;
  }

  &__submit {
    height: 50px;
    margin-top: 18px;
    border: none;
    border-radius: var(--mm-radius-btn);
    background: var(--mm-grad);
    color: #fff;
    font-size: 16px;
    font-weight: 600;
    cursor: pointer;

    &:disabled {
      opacity: 0.55;
    }
  }

  &__tip {
    margin: 18px 0 0;
    font-size: 11.5px;
    line-height: 1.6;
    color: var(--mm-muted);
  }
}
</style>
