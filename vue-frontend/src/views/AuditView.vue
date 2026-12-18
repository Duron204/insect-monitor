<script setup lang="ts">
/**
 * 审计日志页：把"谁在什么时候对什么做了什么"摆出来，并当场验证哈希链。
 *
 * 这一页的演示价值在于：故意改一条数据库记录，刷新后这里会立刻变成
 * 「链已断（断在第 N 条）」—— 普通日志表做不到这一点。
 */
import { computed, onMounted, ref } from 'vue'
import { ElButton } from 'element-plus'
import ErrorBanner from '@/components/common/ErrorBanner.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import type { AuditLogRow, AuditVerifyOut } from '@/api/audit'
import { listAuditLogs, verifyAudit } from '@/api/audit'
import { notifyApiError } from '@/utils/notify'
import { formatDateTime } from '@/utils'

const ACTION_TEXT: Record<string, string> = {
  login: '登录',
  login_failed: '登录失败',
  task_delete: '删除任务',
  report_export: '导出报告',
  device_bind: '绑定设备',
  device_unbind: '解绑设备'
}

const logs = ref<AuditLogRow[]>([])
const state = ref<AuditVerifyOut | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)

const ok = computed(() => state.value?.ok === true)
const headShort = computed(() => (state.value?.head_hash ?? '').slice(0, 16))

function short(value?: string | null): string {
  if (!value) return '-'
  return value.length <= 18 ? value : `${value.slice(0, 10)}…${value.slice(-6)}`
}

function actionText(action: string): string {
  return ACTION_TEXT[action] ?? action
}

async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const [verify, page] = await Promise.all([
      verifyAudit(),
      listAuditLogs(80, 0)
    ])
    state.value = verify
    logs.value = page.items
  } catch (exc) {
    error.value = exc instanceof Error ? exc.message : String(exc)
    notifyApiError(exc)
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="audit">
    <header class="audit__head">
      <div>
        <h1>审计日志</h1>
        <p class="audit__sub">
          每条记录都带前一条的哈希，形成一条可验证的链；改库会立刻暴露。
        </p>
      </div>
      <ElButton :loading="loading" @click="load">重新校验</ElButton>
    </header>

    <ErrorBanner v-if="error" :message="error" />

    <section v-if="state" class="audit__status" :class="ok ? 'is-ok' : 'is-bad'">
      <div class="audit__badge">{{ ok ? '哈希链完整' : `链已断（第 ${state.broken_at} 条）` }}</div>
      <div class="audit__meta">
        <span>共 <b>{{ state.count }}</b> 条</span>
        <span v-if="state.head_hash">链头 <code>{{ headShort }}…</code></span>
      </div>
    </section>

    <section class="audit__card">
      <h2>最近的操作</h2>
      <EmptyState v-if="!logs.length && !loading" text="还没有审计记录：登录、删任务、导出报告、绑定设备都会自动记一条。" />
      <div v-else class="audit__table-wrap">
        <table class="audit__table">
          <thead>
            <tr>
              <th>#</th>
              <th>时间</th>
              <th>操作</th>
              <th>操作者</th>
              <th>对象</th>
              <th>哈希</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in logs" :key="row.id">
              <td class="mono">{{ row.id }}</td>
              <td>{{ formatDateTime(row.ts) }}</td>
              <td>
                <span class="audit__tag" :class="row.action === 'login_failed' ? 'is-warn' : ''">
                  {{ actionText(row.action) }}
                </span>
              </td>
              <td>{{ row.actor_name || '-' }}</td>
              <td class="mono">{{ row.target || '-' }}</td>
              <td class="mono" :title="row.entry_hash">{{ short(row.entry_hash) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.audit {
  padding: 20px 24px 48px;
  max-width: 1180px;
  margin: 0 auto;
}

.audit__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
}

.audit__head h1 {
  margin: 0 0 6px;
  font-size: 22px;
}

.audit__sub {
  margin: 0;
  font-size: 13px;
  opacity: 0.72;
  max-width: 720px;
}

.audit__status {
  border-radius: 12px;
  padding: 14px 16px;
  margin-bottom: 16px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 18px;
}

.audit__status.is-ok {
  background: var(--ip-primary-weak);
  color: var(--ip-primary-active);
}

.audit__status.is-bad {
  background: var(--ip-danger-weak);
  color: var(--ip-danger);
}

.audit__badge {
  font-weight: 700;
}

.audit__meta {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  font-size: 13px;
}

.audit__card {
  background: var(--ip-panel);
  border-radius: 12px;
  box-shadow: var(--ip-shadow-card);
  padding: 16px 18px 6px;
  margin-bottom: 16px;
}

.audit__card h2 {
  margin: 0 0 12px;
  font-size: 16px;
}

.audit__table-wrap {
  overflow-x: auto;
  padding-bottom: 10px;
}

.audit__table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.audit__table th,
.audit__table td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid var(--ip-line-soft);
  white-space: nowrap;
}

.audit__table th {
  font-weight: 600;
  color: var(--ip-text-2);
  background: var(--ip-panel-2);
}

.mono {
  font-family: ui-monospace, Consolas, monospace;
}

.audit__tag {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--ip-primary-weak);
  color: var(--ip-primary-active);
  font-size: 12px;
}

.audit__tag.is-warn {
  background: var(--ip-warn-weak);
  color: var(--ip-warn);
}

@media (max-width: 720px) {
  .audit {
    padding: 14px 12px 40px;
  }
}
</style>
