<template>
  <MobileShell title="记录" :subtitle="rangeText">
    <div class="ranges">
      <button
        v-for="item in ranges"
        :key="item.key"
        class="ranges__btn"
        :class="{ 'is-active': range === item.key }"
        type="button"
        @click="pickRange(item.key)"
      >
        {{ item.label }}
      </button>
      <button class="ranges__btn" :class="{ 'is-active': range === 'custom' }" type="button" @click="openSheet">
        自选日期
      </button>
    </div>

    <p v-if="error" class="banner">{{ error }}</p>
    <p v-if="loading" class="empty">加载中…</p>
    <p v-else-if="groups.length === 0" class="empty">这个时间段没有记录</p>

    <section v-for="group in groups" :key="group.label" class="group">
      <h2 class="group__head">{{ group.label }}<span>{{ group.items.length }} 条</span></h2>
      <article v-for="task in group.items" :key="task.id" class="item" @click="open(task.id)">
        <img v-if="thumb(task)" class="item__thumb" :src="thumb(task)" alt="" loading="lazy" />
        <div v-else class="item__thumb item__thumb--empty">无图</div>
        <div class="item__main">
          <p class="item__title">
            {{ task.source_name || '未命名' }}
            <span class="tag">{{ modeLabel(task.mode) }}</span>
          </p>
          <p class="item__meta">{{ summary(task) }}</p>
          <p class="item__time">{{ fmtTime(task.started_at) }}</p>
        </div>
        <span class="item__arrow">›</span>
      </article>
    </section>

    <p v-if="!loading && hasMore" class="more">
      <button type="button" @click="loadMore">加载更多</button>
    </p>

    <div v-if="sheetOpen" class="sheet-mask" @click.self="sheetOpen = false">
      <div class="sheet">
        <p class="sheet__title">选择时间范围</p>
        <p class="sheet__hint">最早可查 30 天</p>
        <label class="sheet__row">
          <span>开始</span>
          <input v-model="customFrom" type="date" :max="customTo || todayStr" />
        </label>
        <label class="sheet__row">
          <span>结束</span>
          <input v-model="customTo" type="date" :min="customFrom" :max="todayStr" />
        </label>
        <div class="sheet__foot">
          <button type="button" class="sheet__reset" @click="resetCustom">重置</button>
          <button type="button" class="sheet__ok" @click="applyCustom">确定</button>
        </div>
      </div>
    </div>
  </MobileShell>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import MobileShell from '@/components/mobile/MobileShell.vue'
import { listTasks } from '@/api/tasks'
import { normalizeMediaUrl } from '@/api/auth'
import type { TaskOut } from '@/types'

type RangeKey = 'today' | '7' | '30' | 'custom'

const PAGE_SIZE = 50
const router = useRouter()

const ranges: Array<{ key: RangeKey; label: string }> = [
  { key: 'today', label: '今天' },
  { key: '7', label: '近 7 天' },
  { key: '30', label: '近 30 天' }
]

const range = ref<RangeKey>('7')
const items = ref<TaskOut[]>([])
const loading = ref(true)
const error = ref('')
const page = ref(1)
const total = ref(0)
const hasMore = computed(() => items.value.length < total.value)

const sheetOpen = ref(false)
const customFrom = ref('')
const customTo = ref('')
const todayStr = new Date().toISOString().slice(0, 10)

const rangeText = computed(() => {
  if (range.value === 'today') return '今天'
  if (range.value === '7') return '近 7 天'
  if (range.value === '30') return '近 30 天'
  return `${customFrom.value || '—'} 至 ${customTo.value || '—'}`
})

const groups = computed(() => {
  const map = new Map<string, TaskOut[]>()
  for (const task of items.value) {
    const label = dayLabel(task.started_at)
    const list = map.get(label)
    if (list) list.push(task)
    else map.set(label, [task])
  }
  return [...map.entries()].map(([label, list]) => ({ label, items: list }))
})

function toUtcIso(date: Date): string {
  return date.toISOString().slice(0, 19)
}

function rangeQuery(): { since: string; until: string } {
  const now = new Date()
  const end = new Date(now.getTime() + 60_000)
  if (range.value === 'today') {
    const start = new Date(now.getFullYear(), now.getMonth(), now.getDate())
    return { since: toUtcIso(start), until: toUtcIso(end) }
  }
  if (range.value === '7' || range.value === '30') {
    const days = range.value === '7' ? 7 : 30
    const start = new Date(now.getFullYear(), now.getMonth(), now.getDate() - days + 1)
    return { since: toUtcIso(start), until: toUtcIso(end) }
  }
  const start = customFrom.value ? new Date(`${customFrom.value}T00:00:00`) : new Date(0)
  const stop = customTo.value ? new Date(`${customTo.value}T23:59:59`) : end
  return { since: toUtcIso(start), until: toUtcIso(stop) }
}

async function load(reset = true): Promise<void> {
  if (reset) {
    page.value = 1
    items.value = []
  }
  loading.value = true
  try {
    const result = await listTasks({ page: page.value, page_size: PAGE_SIZE, ...rangeQuery() })
    const merged = reset ? result.items : [...items.value, ...result.items]
    const seen = new Set<number>()
    items.value = merged.filter((task) => (seen.has(task.id) ? false : (seen.add(task.id), true)))
    total.value = result.total
    error.value = ''
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function loadMore(): Promise<void> {
  page.value += 1
  await load(false)
}

function pickRange(key: RangeKey): void {
  range.value = key
  void load()
}

function openSheet(): void {
  if (!customFrom.value) {
    const start = new Date()
    start.setDate(start.getDate() - 6)
    customFrom.value = start.toISOString().slice(0, 10)
    customTo.value = todayStr
  }
  sheetOpen.value = true
}

function resetCustom(): void {
  customFrom.value = ''
  customTo.value = ''
}

function applyCustom(): void {
  if (!customFrom.value || !customTo.value) {
    window.alert('请选择开始和结束日期')
    return
  }
  if (customFrom.value > customTo.value) {
    window.alert('开始日期不能晚于结束日期')
    return
  }
  range.value = 'custom'
  sheetOpen.value = false
  void load()
}

function thumb(task: TaskOut): string {
  return normalizeMediaUrl(task.result_image_path)
}

function summary(task: TaskOut): string {
  const parts: string[] = []
  if (task.total_objects != null) parts.push(`检出 ${task.total_objects} 头`)
  if (task.unique_objects != null) parts.push(`去重 ${task.unique_objects}`)
  if (task.status && task.status !== 'done') parts.push(task.status === 'failed' ? '失败' : '进行中')
  return parts.join(' · ') || '已完成'
}

function modeLabel(mode: string): string {
  const map: Record<string, string> = { image: '单图', folder: '批量', video: '视频', camera: '摄像头', local: '本机抓拍', device: '树莓派' }
  return map[mode] ?? mode
}

function dayLabel(ts: string | null): string {
  if (!ts) return '未知时间'
  const date = new Date(`${ts.replace(' ', 'T')}${ts.includes('Z') || ts.includes('+') ? '' : 'Z'}`)
  if (Number.isNaN(date.getTime())) return ts.slice(0, 10)
  const today = new Date()
  const same = (a: Date, b: Date) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
  if (same(date, today)) return '今天'
  const yesterday = new Date(today.getTime() - 86_400_000)
  if (same(date, yesterday)) return '昨天'
  return `${date.getMonth() + 1} 月 ${date.getDate()} 日`
}

function fmtTime(ts: string | null): string {
  if (!ts) return ''
  const date = new Date(`${ts.replace(' ', 'T')}${ts.includes('Z') || ts.includes('+') ? '' : 'Z'}`)
  if (Number.isNaN(date.getTime())) return ts.replace('T', ' ').slice(5, 16)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function open(id: number): void {
  void router.push(`/m/records/${id}`)
}

onMounted(() => {
  void load()
})
</script>

<style scoped lang="scss">
.ranges {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  padding-bottom: 4px;
  margin-bottom: 14px;
  scrollbar-width: none;

  &::-webkit-scrollbar {
    display: none;
  }

  &__btn {
    flex: 0 0 auto;
    height: 34px;
    padding: 0 14px;
    border: 1px solid var(--mm-line);
    border-radius: 999px;
    background: var(--mm-card);
    color: var(--mm-muted);
    font-size: 12.5px;
    cursor: pointer;

    &.is-active {
      border-color: transparent;
      background: var(--mm-grad);
      color: #fff;
      font-weight: 600;
    }
  }
}

.banner {
  margin: 0 0 12px;
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--ip-danger-weak);
  color: var(--ip-danger);
  font-size: 12.5px;
}

.group {
  margin-bottom: 16px;

  &__head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    margin: 0 0 8px;
    font-size: 13.5px;
    font-weight: 600;

    span {
      font-size: 11.5px;
      font-weight: 400;
      color: var(--mm-muted);
    }
  }
}

.item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px;
  margin-bottom: 8px;
  border-radius: 16px;
  background: var(--mm-card);
  border: 1px solid var(--mm-line);
  cursor: pointer;

  &__thumb {
    width: 62px;
    height: 62px;
    flex: 0 0 auto;
    border-radius: 12px;
    object-fit: cover;
    background: var(--mm-primary-soft);

    &--empty {
      display: grid;
      place-items: center;
      font-size: 11px;
      color: var(--mm-muted);
    }
  }

  &__main {
    flex: 1;
    min-width: 0;
    overflow: hidden;
  }

  &__title {
    margin: 0;
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
    font-size: 14px;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  &__meta {
    margin: 4px 0 0;
    font-size: 12px;
    color: var(--mm-muted);
  }

  &__time {
    margin: 3px 0 0;
    font-size: 11px;
    color: var(--mm-muted);
  }

  &__arrow {
    flex: 0 0 auto;
    color: var(--mm-muted);
    font-size: 18px;
    line-height: 1;
  }
}

.tag {
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--mm-primary-soft);
  color: var(--mm-primary);
  font-size: 10.5px;
  font-weight: 500;
}

.more {
  margin: 6px 0 12px;
  text-align: center;

  button {
    height: 40px;
    padding: 0 20px;
    border: 1px solid var(--mm-line);
    border-radius: 999px;
    background: var(--mm-card);
    color: var(--mm-muted);
    font-size: 12.5px;
  }
}

.empty {
  padding: 28px 0;
  text-align: center;
  font-size: 13px;
  color: var(--mm-muted);
}

.sheet-mask {
  position: fixed;
  inset: 0;
  z-index: 60;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  background: rgba(12, 26, 18, 0.42);
}

.sheet {
  width: 100%;
  max-width: 480px;
  padding: 18px 18px 22px;
  border-radius: 24px 24px 0 0;
  background: var(--mm-card);
  box-shadow: 0 -12px 30px rgba(18, 34, 24, 0.18);

  &__title {
    margin: 0;
    font-size: 16px;
    font-weight: 600;
  }

  &__hint {
    margin: 4px 0 14px;
    font-size: 11.5px;
    color: var(--mm-muted);
  }

  &__row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 10px 0;

    span {
      font-size: 13px;
      color: var(--mm-muted);
    }

    input {
      flex: 1;
      height: 42px;
      padding: 0 10px;
      border: 1px solid var(--mm-line);
      border-radius: 12px;
      background: var(--mm-bg);
      color: var(--mm-ink);
      font-size: 14px;
    }
  }

  &__foot {
    display: flex;
    gap: 10px;
    margin-top: 14px;
  }

  &__reset,
  &__ok {
    height: 46px;
    flex: 1;
    border-radius: 14px;
    font-size: 14.5px;
    cursor: pointer;
  }

  &__reset {
    border: 1px solid var(--mm-line);
    background: transparent;
    color: var(--mm-muted);
  }

  &__ok {
    border: none;
    background: var(--mm-grad);
    color: #fff;
    font-weight: 600;
  }
}
</style>
