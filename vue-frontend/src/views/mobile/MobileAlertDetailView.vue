<template>
  <MobileShell title="告警详情" :back="true" :tabs="false">
    <p v-if="loading" class="empty">加载中…</p>
    <p v-else-if="!alert" class="empty">这条告警不存在或已被清理</p>

    <template v-else>
      <article class="card">
        <div class="card__top">
          <span class="tag">{{ levelLabel(alert.level) }}</span>
          <time class="card__time">{{ fmtTime(alert.ts) }}</time>
        </div>
        <h2 class="card__title">{{ alert.rule || '告警' }}</h2>
        <p class="card__msg">{{ alert.message }}</p>
        <dl class="kv">
          <div><dt>告警编号</dt><dd>#{{ String(alert.id).padStart(6, '0') }}</dd></div>
          <div><dt>数值</dt><dd>{{ alert.value ?? '—' }}</dd></div>
          <div><dt>状态</dt><dd>{{ alert.acked ? '已确认' : '待确认' }}</dd></div>
        </dl>
      </article>

      <div class="actions">
        <button v-if="!alert.acked" class="btn btn--primary" type="button" @click="ack">确认告警</button>
        <button v-else class="btn" type="button" disabled>已确认</button>
        <button v-if="alert.task_id" class="btn btn--ghost" type="button" @click="openTask">查看识别记录</button>
      </div>
    </template>
  </MobileShell>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import MobileShell from '@/components/mobile/MobileShell.vue'
import { ackAlert, listAlerts } from '@/api/alerts'
import type { AlertOut } from '@/types'

const route = useRoute()
const router = useRouter()
const alert = ref<AlertOut | null>(null)
const loading = ref(true)

async function load(): Promise<void> {
  const id = Number(route.params.id)
  try {
    const [pending, done] = await Promise.all([
      listAlerts({ acked: false, limit: 100 }),
      listAlerts({ acked: true, limit: 100 })
    ])
    alert.value = [...pending, ...done].find((item) => item.id === id) ?? null
  } catch {
    alert.value = null
  } finally {
    loading.value = false
  }
}

async function ack(): Promise<void> {
  if (!alert.value) return
  try {
    alert.value = await ackAlert(alert.value.id)
  } catch (err) {
    window.alert(err instanceof Error ? err.message : String(err))
  }
}

function openTask(): void {
  if (!alert.value?.task_id) return
  void router.push(`/m/records/${alert.value.task_id}`)
}

function levelLabel(level: string): string {
  return level === 'critical' ? '严重告警' : level === 'warn' ? '警告' : '提示'
}

function fmtTime(ts: string | null): string {
  if (!ts) return ''
  return ts.replace('T', ' ').slice(5, 16)
}

onMounted(load)
</script>

<style scoped lang="scss">
.card {
  padding: 16px;
  border-radius: var(--mm-radius);
  background: var(--mm-card);
  border: 1px solid var(--mm-line);

  &__top {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  &__time {
    font-size: 11.5px;
    color: var(--mm-muted);
  }

  &__title {
    margin: 10px 0 0;
    font-size: 19px;
    line-height: 1.35;
  }

  &__msg {
    margin: 8px 0 0;
    font-size: 13.5px;
    line-height: 1.65;
    color: var(--mm-muted);
  }
}

.kv {
  margin: 16px 0 0;
  padding-top: 12px;
  border-top: 1px solid var(--mm-line);

  div {
    display: flex;
    justify-content: space-between;
    padding: 6px 0;
  }

  dt {
    font-size: 12.5px;
    color: var(--mm-muted);
  }

  dd {
    margin: 0;
    font-size: 12.5px;
  }
}

.tag {
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--mm-primary-soft);
  color: var(--mm-primary);
  font-size: 11.5px;
}

.actions {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 18px;
}

.btn {
  height: 48px;
  border: 1px solid var(--mm-line);
  border-radius: var(--mm-radius-btn);
  background: var(--mm-card);
  color: var(--mm-ink);
  font-size: 15px;
  cursor: pointer;

  &--primary {
    border: none;
    background: var(--mm-grad);
    color: #fff;
    font-weight: 600;
  }

  &--ghost {
    background: transparent;
    color: var(--mm-muted);
  }

  &:disabled {
    opacity: 0.55;
  }
}

.empty {
  padding: 30px 0;
  text-align: center;
  font-size: 13px;
  color: var(--mm-muted);
}
</style>
