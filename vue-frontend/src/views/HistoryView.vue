<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElButton } from 'element-plus'
import ErrorBanner from '@/components/common/ErrorBanner.vue'
import TaskDetailDrawer from '@/components/history/TaskDetailDrawer.vue'
import TaskFilters from '@/components/history/TaskFilters.vue'
import TaskList from '@/components/history/TaskList.vue'
import { downloadReport } from '@/api/tasks'
import type { ReportFormat } from '@/api/tasks'
import { useHistoryStore } from '@/stores/history'
import { formatTaskNo } from '@/utils'
import {
  confirmAction,
  notifyApiError,
  notifyInfo,
  notifySuccess,
  notifyUndoable
} from '@/utils/notify'
import type { TaskOut } from '@/types'

const history = useHistoryStore()
const route = useRoute()
const router = useRouter()

const drawerVisible = ref(false)
const activeTask = ref<TaskOut | null>(null)
const exportingId = ref<number | null>(null)
/** 等待“撤销窗口”结束的删除：先从列表中隐藏，到期后才真正调用后端删除 */
const pendingDeletes = ref(new Set<number>())

const activeTaskId = computed(() => activeTask.value?.id ?? null)
const visibleItems = computed(() =>
  history.items.filter((item) => !pendingDeletes.value.has(item.id))
)
const visibleTotal = computed(() => Math.max(0, history.total - pendingDeletes.value.size))
const hasFilters = computed(
  () => Boolean(history.filters.mode || history.filters.status || history.filters.dateRange)
)

function setPendingDelete(id: number, pending: boolean): void {
  const next = new Set(pendingDeletes.value)
  if (pending) next.add(id)
  else next.delete(id)
  pendingDeletes.value = next
}

async function commitDelete(id: number): Promise<void> {
  try {
    const removed = await history.remove(id, true)
    if (!removed) setPendingDelete(id, false)
  } finally {
    setPendingDelete(id, false)
  }
}

function openTask(task: TaskOut): void {
  activeTask.value = task
  drawerVisible.value = true
  void router.replace({ query: { ...route.query, task: String(task.id) } })
}

function closeDrawer(): void {
  drawerVisible.value = false
  const query = { ...route.query }
  delete query.task
  void router.replace({ query })
}

async function handleDelete(task: TaskOut): Promise<void> {
  const ok = await confirmAction({
    title: '删除任务',
    message: `确认删除任务 ${formatTaskNo(task.id)}？\n删除后 5 秒内可撤销，超时后标注图与检测明细会一并移除。`,
    confirmText: '删除',
    danger: true
  })
  if (!ok) return
  if (activeTask.value?.id === task.id) closeDrawer()
  setPendingDelete(task.id, true)
  notifyUndoable(
    `任务 ${formatTaskNo(task.id)} 已删除`,
    () => {
      setPendingDelete(task.id, false)
      notifyInfo(`已撤销删除 ${formatTaskNo(task.id)}`)
    },
    () => {
      void commitDelete(task.id)
    },
    5000
  )
}

async function handleDrawerDeleted(id: number): Promise<void> {
  const target = history.items.find((item) => item.id === id) ?? activeTask.value
  if (!target) return
  drawerVisible.value = false
  await handleDelete(target)
}

async function handleExport(payload: { task: TaskOut; format: ReportFormat }): Promise<void> {
  exportingId.value = payload.task.id
  try {
    const filename = await downloadReport(payload.task.id, payload.format)
    notifySuccess(`已导出 ${filename}`)
  } catch (err) {
    notifyApiError(err, false)
  } finally {
    exportingId.value = null
  }
}

async function handleEmptyAction(): Promise<void> {
  await router.push({ name: 'detect' })
}

/** 从 URL 的 ?task= 打开详情（检测台跳转过来时带） */
async function syncFromQuery(): Promise<void> {
  const value = route.query.task
  const id = typeof value === 'string' ? Number.parseInt(value, 10) : Number.NaN
  if (!Number.isFinite(id)) return
  const existing = history.items.find((item) => item.id === id)
  if (existing) {
    activeTask.value = existing
    drawerVisible.value = true
    return
  }
  if (history.total > 0) {
    notifyInfo(`任务 ${formatTaskNo(id)} 不在当前筛选页，请调整筛选后重试`)
  }
}

/* ------------------------------ 筛选条件 URL 持久化 ------------------------------ */

interface UrlFilterState {
  mode: string
  status: string
  dateRange: [string, string] | null
  page: number
  pageSize: number
}

function queryString(value: unknown): string {
  if (typeof value === 'string') return value
  if (Array.isArray(value) && typeof value[0] === 'string') return value[0]
  return ''
}

function readFilterState(): UrlFilterState {
  const from = queryString(route.query.from)
  const to = queryString(route.query.to)
  const pageRaw = Number.parseInt(queryString(route.query.page), 10)
  const sizeRaw = Number.parseInt(queryString(route.query.page_size), 10)
  const allowedSizes = [10, 20, 50, 100]
  return {
    mode: queryString(route.query.mode),
    status: queryString(route.query.status),
    dateRange: from && to ? [from, to] : null,
    page: Number.isFinite(pageRaw) && pageRaw > 0 ? pageRaw : 1,
    pageSize: allowedSizes.includes(sizeRaw) ? sizeRaw : 20
  }
}

function storeMatches(state: UrlFilterState): boolean {
  const range = history.filters.dateRange
  return (
    history.filters.mode === state.mode &&
    history.filters.status === state.status &&
    (range?.[0] ?? '') === (state.dateRange?.[0] ?? '') &&
    (range?.[1] ?? '') === (state.dateRange?.[1] ?? '') &&
    history.page === state.page &&
    history.pageSize === state.pageSize
  )
}

function applyFilterState(state: UrlFilterState): void {
  history.filters.mode = state.mode
  history.filters.status = state.status
  history.filters.dateRange = state.dateRange
  history.page = state.page
  history.pageSize = state.pageSize
}

function syncQueryToUrl(): void {
  const query: Record<string, string> = {}
  const filters = history.filters
  if (filters.mode) query.mode = filters.mode
  if (filters.status) query.status = filters.status
  if (filters.dateRange) {
    query.from = filters.dateRange[0]
    query.to = filters.dateRange[1]
  }
  if (history.page > 1) query.page = String(history.page)
  if (history.pageSize !== 20) query.page_size = String(history.pageSize)
  const task = queryString(route.query.task)
  if (task) query.task = task
  void router.replace({ query })
}

async function handleApply(payload: {
  mode: string
  status: string
  dateRange: [string, string] | null
}): Promise<void> {
  await history.applyFilters(payload)
  syncQueryToUrl()
}

async function handleReset(): Promise<void> {
  await history.resetFilters()
  syncQueryToUrl()
}

async function handlePage(next: number): Promise<void> {
  await history.setPage(next)
  syncQueryToUrl()
}

async function handlePageSize(size: number): Promise<void> {
  await history.setPageSize(size)
  syncQueryToUrl()
}

onMounted(async () => {
  const state = readFilterState()
  applyFilterState(state)
  await history.fetch()
  await syncFromQuery()
})

watch(
  () => route.query.task,
  () => {
    void syncFromQuery()
  }
)

watch(
  () => [
    queryString(route.query.mode),
    queryString(route.query.status),
    queryString(route.query.from),
    queryString(route.query.to),
    queryString(route.query.page),
    queryString(route.query.page_size)
  ],
  async () => {
    const next = readFilterState()
    if (storeMatches(next)) return
    applyFilterState(next)
    await history.fetch()
    await syncFromQuery()
  }
)

const exporting = computed(() => exportingId.value !== null)
</script>

<template>
  <div class="history-view">
    <TaskFilters
      :mode="history.filters.mode"
      :status="history.filters.status"
      :date-range="history.filters.dateRange"
      :loading="history.loading"
      :total="history.total"
      @apply="handleApply"
      @reset="handleReset"
    />

    <ErrorBanner
      :message="history.error"
      title="任务列表加载失败"
      @close="history.error = null"
    />

    <div class="history-view__bar">
      <div class="history-view__bar-left">
        <ElButton
          size="small"
          :loading="history.loading"
          aria-label="刷新任务列表"
          @click="history.fetch()"
        >
          刷新
        </ElButton>
        <span class="history-view__hint">
          单击行查看详情与报告导出；删除后 5 秒内可撤销；缩略图占位表示标注图已清理
        </span>
      </div>
      <span v-if="exporting" class="history-view__exporting">正在生成报告…</span>
    </div>

    <TaskList
      :items="visibleItems"
      :total="visibleTotal"
      :page="history.page"
      :page-size="history.pageSize"
      :loading="history.loading"
      :active-task-id="activeTaskId"
      :has-filters="hasFilters"
      @open="openTask"
      @delete="handleDelete"
      @export="handleExport"
      @page="handlePage"
      @page-size="handlePageSize"
      @empty-action="handleEmptyAction"
    />

    <TaskDetailDrawer
      v-model="drawerVisible"
      :task-id="activeTaskId"
      :summary="activeTask"
      @deleted="handleDrawerDeleted"
    />
  </div>
</template>

<style scoped lang="scss">
.history-view {
  display: flex;
  flex-direction: column;
  gap: var(--ip-gap);
  padding: 18px 28px 28px;
  > * {
    width: 100%;
    max-width: 1600px;
    margin-inline: auto;
  }

  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;

  &__bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 0 2px;
  }

  &__bar-left {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }

  &__hint {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__exporting {
    font-size: var(--ip-fs-xs);
    color: var(--ip-primary-hover);
  }
}
</style>
