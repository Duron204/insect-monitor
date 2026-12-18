<template>
  <MobileShell title="告警" subtitle="现场异常会在这里提醒你">
    <section class="stats">
      <div class="stats__card stats__card--primary">
        <p class="stats__num">{{ unacked.length }}</p>
        <p class="stats__label">待确认告警</p>
        <p class="stats__hint">{{ unacked.length > 0 ? '需要处理' : '都处理完了' }}</p>
      </div>
      <div class="stats__card">
        <p class="stats__num">{{ todayCount }}</p>
        <p class="stats__label">今日新增</p>
        <p class="stats__hint">{{ latestText }}</p>
      </div>
    </section>

    <p v-if="error" class="banner">{{ error }}</p>

    <section class="block">
      <div class="block__head">
        <h2>待确认</h2>
        <span>{{ unacked.length }} 条</span>
      </div>

      <p v-if="loading" class="empty">加载中…</p>
      <p v-else-if="unacked.length === 0" class="empty">没有待确认的告警</p>

      <article
        v-for="alert in unacked"
        :key="alert.id"
        class="alert"
        :class="'is-' + levelOf(alert)"
        @click="openDetail(alert.id)"
      >
        <div class="alert__top">
          <span class="alert__dot" />
          <h3 class="alert__title">{{ alert.rule || '告警' }}</h3>
          <time class="alert__time">{{ fmtTime(alert.ts) }}</time>
        </div>
        <p class="alert__msg">{{ alert.message }}</p>
        <div class="alert__foot">
          <span class="tag">{{ levelLabel(alert.level) }}</span>
          <span class="alert__id">#{{ String(alert.id).padStart(6, '0') }}</span>
          <button class="alert__ack" type="button" @click.stop="ack(alert.id)">确认</button>
        </div>
      </article>

      <button v-if="unacked.length > 1" class="ghost-btn" type="button" :disabled="ackingAll" @click="ackAll">
        {{ ackAllArmed ? '再点一次：全部标记为已确认' : '全部标记为已确认' }}
      </button>
    </section>

    <section class="block">
      <div class="block__head">
        <h2>已确认</h2>
        <span>{{ acked.length }} 条</span>
      </div>
      <p v-if="acked.length === 0" class="empty">还没有已确认的告警</p>
      <article v-for="alert in acked" :key="alert.id" class="alert is-acked" :class="'is-' + levelOf(alert)" @click="openDetail(alert.id)">
        <div class="alert__top">
          <span class="alert__dot" />
          <h3 class="alert__title">{{ alert.rule || '告警' }}</h3>
          <time class="alert__time">{{ fmtTime(alert.ts) }}</time>
        </div>
        <p class="alert__msg">{{ alert.message }}</p>
      </article>
    </section>
  </MobileShell>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import MobileShell from '@/components/mobile/MobileShell.vue'
import { ackAlert, ackAllAlerts, listAlerts } from '@/api/alerts'
import type { AlertOut } from '@/types'

const POLL_MS = 20_000

const router = useRouter()
const unacked = ref<AlertOut[]>([])
const acked = ref<AlertOut[]>([])
const loading = ref(true)
const error = ref('')
const ackingAll = ref(false)
const ackAllArmed = ref(false)

let timer: number | null = null
let armedTimer: number | null = null

const todayCount = computed(() => {
  const today = new Date().toISOString().slice(0, 10)
  return [...unacked.value, ...acked.value].filter((a) => (a.ts ?? '').startsWith(today)).length
})

const latestText = computed(() => {
  const all = [...unacked.value, ...acked.value]
  if (all.length === 0) return '暂无记录'
  const latest = all.reduce((a, b) => ((a.ts ?? '') >= (b.ts ?? '') ? a : b))
  return `最近 ${fmtTime(latest.ts)}`
})

async function load(): Promise<void> {
  try {
    const [pending, done] = await Promise.all([
      listAlerts({ acked: false, limit: 50 }),
      listAlerts({ acked: true, limit: 20 })
    ])
    unacked.value = pending
    acked.value = done
    error.value = ''
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function ack(id: number): Promise<void> {
  try {
    await ackAlert(id)
    await load()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
}

async function ackAll(): Promise<void> {
  if (!ackAllArmed.value) {
    ackAllArmed.value = true
    armedTimer = window.setTimeout(() => {
      ackAllArmed.value = false
    }, 4000)
    return
  }
  ackAllArmed.value = false
  ackingAll.value = true
  try {
    await ackAllAlerts()
    await load()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    ackingAll.value = false
  }
}

function startPoll(): void {
  stopPoll()
  timer = window.setInterval(() => {
    if (document.visibilityState === 'visible') void load()
  }, POLL_MS)
}

function stopPoll(): void {
  if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
}

function onVisible(): void {
  if (document.visibilityState === 'visible') void load()
}

function levelOf(alert: AlertOut): string {
  return alert.level === 'critical' ? 'critical' : alert.level === 'warn' ? 'warn' : 'info'
}

function levelLabel(level: string): string {
  return level === 'critical' ? '严重' : level === 'warn' ? '警告' : '提示'
}

function fmtTime(ts: string | null): string {
  if (!ts) return ''
  return ts.replace('T', ' ').slice(5, 16)
}

function openDetail(id: number): void {
  void router.push(`/m/alerts/${id}`)
}

onMounted(() => {
  void load()
  startPoll()
  document.addEventListener('visibilitychange', onVisible)
})

onBeforeUnmount(() => {
  stopPoll()
  if (armedTimer !== null) window.clearTimeout(armedTimer)
  document.removeEventListener('visibilitychange', onVisible)
})
</script>

<style scoped lang="scss">
.stats {
  display: grid;
  grid-template-columns: 1.1fr 1fr;
  gap: 10px;
  margin-bottom: 16px;
}

.stats__card {
  padding: 14px 16px 12px;
  border-radius: var(--mm-radius);
  background: var(--mm-card);
  border: 1px solid var(--mm-line);

  &--primary {
    background: var(--mm-grad);
    border-color: transparent;
    color: #fff;

    .stats__label,
    .stats__hint {
      color: rgba(255, 255, 255, 0.86);
    }
  }
}

.stats__num {
  margin: 0;
  font-size: 30px;
  font-weight: 700;
  line-height: 1.1;
}

.stats__label {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--mm-muted);
}

.stats__hint {
  margin: 8px 0 0;
  font-size: 11px;
  color: var(--mm-muted);
}

.banner {
  margin: 0 0 12px;
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--ip-danger-weak);
  color: var(--ip-danger);
  font-size: 12.5px;
}

.block {
  margin-bottom: 20px;

  &__head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    margin-bottom: 10px;

    h2 {
      margin: 0;
      font-size: 15px;
      font-weight: 600;
    }

    span {
      font-size: 11.5px;
      color: var(--mm-muted);
    }
  }
}

.alert {
  padding: 13px 14px;
  margin-bottom: 10px;
  border-radius: 16px;
  background: var(--mm-card);
  border: 1px solid var(--mm-line);
  cursor: pointer;

  &.is-acked {
    opacity: 0.62;
  }

  &__top {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  &__dot {
    width: 8px;
    height: 8px;
    flex: 0 0 auto;
    border-radius: 50%;
    background: var(--mm-info);
  }

  &.is-warn .alert__dot {
    background: var(--mm-warn);
  }

  &.is-critical .alert__dot {
    background: var(--mm-danger);
  }

  &__title {
    margin: 0;
    flex: 1;
    font-size: 14px;
    font-weight: 600;
  }

  &__time {
    font-size: 11px;
    color: var(--mm-muted);
  }

  &__msg {
    margin: 8px 0 0;
    font-size: 12.5px;
    line-height: 1.6;
    color: var(--mm-muted);
  }

  &__foot {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 10px;
  }

  &__id {
    flex: 1;
    font-size: 11px;
    color: var(--mm-muted);
  }

  &__ack {
    padding: 6px 14px;
    border: none;
    border-radius: 999px;
    background: var(--mm-primary-soft);
    color: var(--mm-primary);
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }
}

.tag {
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--mm-primary-soft);
  color: var(--mm-primary);
  font-size: 11px;
}

.ghost-btn {
  width: 100%;
  height: 44px;
  margin-top: 4px;
  border: 1px dashed var(--mm-line);
  border-radius: 14px;
  background: transparent;
  color: var(--mm-muted);
  font-size: 13px;
  cursor: pointer;
}

.empty {
  margin: 0 0 4px;
  padding: 12px 0;
  text-align: center;
  font-size: 12.5px;
  color: var(--mm-muted);
}
</style>
