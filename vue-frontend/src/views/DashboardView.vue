<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElButton } from 'element-plus'
import ClassPieChart from '@/components/charts/ClassPieChart.vue'
import HourBarChart from '@/components/charts/HourBarChart.vue'
import TrendLineChart from '@/components/charts/TrendLineChart.vue'
import ErrorBanner from '@/components/common/ErrorBanner.vue'
import StatCard from '@/components/common/StatCard.vue'
import LinkEnvPanel from '@/components/common/LinkEnvPanel.vue'
import { STATS_RANGES, statsSummary } from '@/api/stats'
import { getTaskCounts, listTasks } from '@/api/tasks'
import { formatDateTime, formatTaskNo } from '@/utils'
import { notifyApiError } from '@/utils/notify'
import type { StatsRange, StatsSummaryOut, TaskOut } from '@/types'

const router = useRouter()

const range = ref<StatsRange>('7d')
const summary = ref<StatsSummaryOut | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)

const speciesCount = computed(() => summary.value?.by_class?.length ?? 0)

const topClass = computed(() => {
  const list = summary.value?.by_class ?? []
  const first = list[0]
  if (!first) return null
  return list.reduce((acc, item) => (item.count > acc.count ? item : acc), first)
})

const avgPerTask = computed(() => {
  const data = summary.value
  if (!data || data.total_tasks === 0) return 0
  return data.unique_objects / data.total_tasks
})

const hasData = computed(() => {
  const data = summary.value
  if (!data) return false
  return data.total_tasks > 0 || data.total_objects > 0
})

/**
 * 最近检出图片墙。
 *
 * 这是看板上唯一"看得见虫子"的地方：统计数字与图表能说明趋势，
 * 但用户打开系统最想先确认的是"最近拍到了什么"。只取有标注图的任务。
 *
 * 分类计数需要逐任务取（列表接口不带 counts），因此并发请求、失败即降级
 * —— 图片仍要显示，不能因为取名失败就整体空掉。
 */
const RECENT_LIMIT = 6
const recent = ref<Array<TaskOut & { topClass: string | null }>>([])
const recentLoading = ref(false)
const recentError = ref<string | null>(null)
/** 已确认取不到图的卡片；只影响占位显示，不动数据。 */
const failedShots = ref(new Set<number>())
let recentRequest = 0

function recentSince(value: StatsRange): string | undefined {
  if (value === 'all') return undefined
  const hours = value === '24h' ? 24 : value === '7d' ? 24 * 7 : 24 * 30
  return new Date(Date.now() - hours * 3600 * 1000).toISOString()
}

function markShotFailed(id: number): void {
  // 换成新 Set 才能触发依赖追踪（原地 add 不会让模板重算）
  const next = new Set(failedShots.value)
  next.add(id)
  failedShots.value = next
}

async function loadRecent(): Promise<void> {
  const request = ++recentRequest
  const since = recentSince(range.value)
  recentLoading.value = true
  recentError.value = null
  failedShots.value = new Set<number>()
  try {
    const page = await listTasks({ page: 1, page_size: RECENT_LIMIT * 2, since })
    if (request !== recentRequest) return
    const withImage = page.items.filter((item) => item.result_image_path).slice(0, RECENT_LIMIT)
    const counts = await Promise.all(withImage.map((item) => getTaskCounts(item.id).catch(() => null)))
    if (request !== recentRequest) return
    recent.value = withImage.map((item, index) => {
      const detail = counts[index]
      const entries = detail ? Object.entries(detail.counts).sort((a, b) => b[1] - a[1]) : []
      const first = entries[0]
      return { ...item, topClass: first ? `${first[0]} ×${first[1]}` : null }
    })
  } catch (err) {
    if (request !== recentRequest) return
    recentError.value = notifyApiError(err)
    recent.value = []
  } finally {
    if (request === recentRequest) recentLoading.value = false
  }
}

async function goHistory(): Promise<void> {
  await router.push({ name: 'history' })
}

async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    summary.value = await statsSummary(range.value)
  } catch (err) {
    summary.value = null
    error.value = notifyApiError(err)
  } finally {
    loading.value = false
  }
}

async function switchRange(next: StatsRange): Promise<void> {
  if (range.value === next) return
  range.value = next
  await Promise.all([load(), loadRecent()])
}

async function refreshAll(): Promise<void> {
  await Promise.all([load(), loadRecent()])
}

async function goDetect(): Promise<void> {
  await router.push({ name: 'detect' })
}

onMounted(() => {
  void load()
  void loadRecent()
})
</script>

<template>
  <div class="dashboard">
    <header class="dashboard__bar ip-panel">
      <div class="dashboard__range" role="group" aria-label="统计时间范围">
        <button
          v-for="item in STATS_RANGES"
          :key="item.value"
          class="dashboard__range-item"
          :class="{ 'is-active': range === item.value }"
          type="button"
          :aria-label="`切换到${item.label}`"
          :aria-pressed="range === item.value"
          @click="switchRange(item.value)"
        >
          {{ item.label }}
        </button>
      </div>
      <div class="dashboard__bar-right">
        <ElButton
          size="small"
          :loading="loading || recentLoading"
          aria-label="刷新统计数据与最近检出"
          @click="refreshAll"
        >
          刷新
        </ElButton>
      </div>
    </header>


    <ErrorBanner :message="error" title="统计加载失败" @close="error = null" />

    <section class="dashboard__cards">
      <StatCard
        label="任务数"
        :value="summary?.total_tasks ?? 0"
        hint="当前时段内的检测任务"
        :loading="loading && !summary"
      />
      <StatCard
        label="去重虫数"
        :value="summary?.unique_objects ?? 0"
        hint="按轨迹去重后的独立目标"
        emphasis
        :loading="loading && !summary"
      />
      <StatCard
        label="框总数"
        :value="summary?.total_objects ?? 0"
        hint="所有检测框合计"
        :loading="loading && !summary"
      />
      <StatCard
        label="虫种数"
        :value="speciesCount"
        :loading="loading && !summary"
        :hint="topClass ? `最多：${topClass.zh_name}` : ''"
      />
      <StatCard
        label="平均每任务虫数"
        :value="Number(avgPerTask.toFixed(1))"
        :digits="1"
        hint="去重虫数 ÷ 任务数"
        :loading="loading && !summary"
      />
    </section>

    <div class="dashboard__body">
      <div class="dashboard__main">

    <section v-if="!hasData && !loading && !error" class="dashboard__empty ip-panel">
      <div class="dashboard__empty-art" aria-hidden="true">
        <svg viewBox="0 0 120 72" width="150" height="90">
          <path d="M8 58h104" stroke="var(--ip-line-strong)" stroke-width="1.5" stroke-linecap="round" />
          <path
            d="M14 52l18-16 12 9 16-20 14 12 18-14"
            fill="none"
            stroke="var(--ip-primary)"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
            opacity=".8"
          />
          <circle cx="74" cy="25" r="3.4" fill="var(--ip-panel)" stroke="var(--ip-primary)" stroke-width="2" />
        </svg>
      </div>
      <h3 class="dashboard__empty-title">还没有统计数据</h3>
      <p class="dashboard__empty-sub">先做一次检测，趋势、分类分布和最近检出会出现在这里。</p>
      <div class="dashboard__empty-actions">
        <ElButton type="primary" @click="goDetect">前往检测台</ElButton>
        <ElButton text @click="goHistory">查看历史记录</ElButton>
      </div>
    </section>

    <template v-else>
      <!-- 最近检出：看板上唯一"看得见虫子"的地方。
           统计与图表说明趋势，但用户打开系统最想先确认"最近拍到了什么"。 -->
      <section class="dashboard__recent ip-panel">
        <header class="dashboard__recent-head">
          <div>
            <h3 class="ip-section-title">最近检出</h3>
            <p class="ip-page-sub">最新带标注结果的检测，点击进入历史查看明细</p>
          </div>
          <ElButton text size="small" type="primary" @click="goHistory">查看全部历史</ElButton>
        </header>

        <div v-if="recentError && !recent.length" class="dashboard__recent-error" role="alert">
          <span>{{ recentError }}</span>
          <ElButton size="small" text type="primary" @click="loadRecent">重试</ElButton>
        </div>
        <ul v-else-if="recentLoading && !recent.length" class="dashboard__gallery" aria-hidden="true">
          <li v-for="n in RECENT_LIMIT" :key="n">
            <div class="ip-skeleton dashboard__shot-skeleton" />
          </li>
        </ul>
        <ul v-else-if="recent.length" class="dashboard__gallery">
          <li v-for="item in recent" :key="item.id">
            <button
              class="dashboard__shot ip-panel--action"
              type="button"
              :aria-label="`查看 ${formatTaskNo(item.id)} 的检测详情`"
              @click="goHistory"
            >
              <span class="ip-thumb dashboard__shot-img">
                <!-- 产物文件可能已被维护脚本清理或被人手动删除。
                     这时 <img> 会渲染成碎裂图标 + 一长串 alt 文字，比留白更难看，
                     所以失败一次就换成占位：仍然保留卡片，告诉用户"图没了但检测还在"。 -->
                <img
                  v-if="!failedShots.has(item.id)"
                  :src="item.result_image_path ?? ''"
                  :alt="`任务 ${formatTaskNo(item.id)} 的标注结果`"
                  loading="lazy"
                  decoding="async"
                  @error="markShotFailed(item.id)"
                />
                <span v-else class="dashboard__shot-fallback">
                  <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
                    <path
                      fill="none"
                      stroke="currentColor"
                      stroke-width="1.6"
                      stroke-linecap="round"
                      stroke-linejoin="round"
                      d="M4 5h16v14H4zM8 13l2.5-2.5 2 2L15 10l5 5M4 5l16 14"
                    />
                  </svg>
                  <span>标注图已清理</span>
                </span>
              </span>
              <span class="dashboard__shot-meta">
                <span class="dashboard__shot-id num">{{ formatTaskNo(item.id) }}</span>
                <span class="dashboard__shot-pest ip-truncate">{{ item.topClass ?? '未检出目标' }}</span>
                <span class="dashboard__shot-time num">{{ formatDateTime(item.started_at) }}</span>
              </span>
            </button>
          </li>
        </ul>
        <p v-else class="dashboard__recent-empty ip-dim">还没有带标注图的检测结果</p>
        <p v-if="failedShots.size > 0" class="dashboard__recent-note">
          部分标注图可能已被清理，任务数据仍可在历史记录中查看
        </p>
      </section>

      <section class="dashboard__row">
        <ClassPieChart
          class="dashboard__pie"
          :items="summary?.by_class ?? []"
          :loading="loading && !summary"
        />
        <TrendLineChart
          class="dashboard__line"
          :items="summary?.by_day ?? []"
          :loading="loading && !summary"
        />
      </section>

      <section class="dashboard__row">
        <HourBarChart
          class="dashboard__hours"
          :height="220"
          :hours="summary?.by_hour ?? []"
          :loading="loading && !summary"
        />
      </section>
    </template>
      </div>

      <aside class="dashboard__aside">
        <LinkEnvPanel />
      </aside>
    </div>
  </div>
</template>

<style scoped lang="scss">
.dashboard {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 20px 28px 32px;
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;

  /* B 骨架：报告式页面；A 结构：左主区 + 右常驻信息列 */
  &__body {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 300px;
    gap: 16px;
    align-items: start;
  }

  &__main {
    display: flex;
    flex-direction: column;
    gap: 16px;
    min-width: 0;
  }

  &__aside {
    position: sticky;
    top: 0;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  @media (max-width: 1180px) {
    &__body {
      grid-template-columns: minmax(0, 1fr);
    }

    &__aside {
      position: static;
      flex-direction: row;

      :deep(.link-env) {
        flex: 1 1 0;
      }
    }
  }

  &__bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
    padding: 0;
    background: transparent;
    border: none;
    border-radius: 0;
    box-shadow: none;
  }

  &__range {
    display: inline-flex;
    gap: 4px;
    padding: 4px;
    background: var(--ip-panel);
    border: 1px solid var(--ip-line);
    border-radius: 12px;
    box-shadow: var(--ip-shadow-card);
  }

  &__range-item {
    padding: 6px 14px;
    font-size: 13px;
    font-weight: 500;
    background: transparent;
    border: none;
    border-radius: 9px;
    color: var(--ip-text-3);
    cursor: pointer;
    transition: background var(--ip-dur-fast) var(--ip-ease),
      color var(--ip-dur-fast) var(--ip-ease);
  }

  &__range-item:hover {
    color: var(--ip-text);
    background: var(--ip-panel-2);
  }

  &__range-item.is-active {
    background: var(--ip-primary-grad);
    color: #ffffff;
    font-weight: 600;
    box-shadow: 0 4px 10px -4px var(--ip-primary-glow);
  }

  &__range-item.is-active:hover {
    color: #ffffff;
    background: var(--ip-primary-grad);
  }

  &__bar-right {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }

  /* 五张独立圆角指标卡，强调卡由主色渐变突出 */
  &__cards {
    flex: 0 0 auto;
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(168px, 1fr));
    gap: 14px;
    background: transparent;
    border: none;
    border-radius: 0;
    box-shadow: none;
    overflow: visible;

    :deep(.stat-card) {
      min-height: 116px;
    }
  }

  &__row {
    display: grid;
    grid-template-columns: minmax(0, 380px) minmax(0, 1fr);
    gap: 16px;
    align-items: start;
  }

  &__hours {
    grid-column: 1 / -1;
  }

  &__empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 6px;
    padding: 40px 20px 44px;
    flex: 0 0 auto;
    min-height: 260px;
  }

  &__empty-art {
    margin-bottom: 10px;
    opacity: 0.95;
  }

  &__empty-title {
    margin: 0;
    font-size: 16px;
    font-weight: 600;
    color: var(--ip-text);
  }

  &__empty-sub {
    margin: 0;
    font-size: 13px;
    color: var(--ip-text-3);
  }

  &__empty-actions {
    display: flex;
    align-items: center;
    gap: 4px;
    margin-top: 16px;
  }
}

@media (max-width: 1279px) {
  .dashboard__row {
    grid-template-columns: minmax(0, 1fr);
  }

  /* auto-fit 在 1024 宽度下切出 4 列、第二行只剩 2 张，卡片宽度与留白都不齐；固定 3 列正好 3+3 */
  .dashboard__cards {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .dashboard__cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
/* ---------------- 最近检出图片墙 ---------------- */
.dashboard__recent {
  padding: 20px 22px 22px;

  &-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--ip-gap);
    margin-bottom: 10px;
  }

  &-empty {
    padding: 16px 0;
    text-align: center;
    font-size: var(--ip-fs-sm);
  }

  &-error {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 12px 14px;
    border: 1px solid color-mix(in srgb, var(--ip-danger) 40%, transparent);
    border-radius: var(--ip-radius-sm);
    background: var(--ip-danger-weak);
    color: var(--ip-text);
    font-size: var(--ip-fs-sm);
  }

  &-note {
    margin-top: 10px;
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }
}

.dashboard__shot-skeleton {
  width: 100%;
  height: 196px;
  border-radius: 14px;
}

.dashboard__gallery {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: 14px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.dashboard__shot {
  display: block;
  width: 100%;
  padding: 0;
  border: 1px solid var(--ip-line);
  border-radius: 14px;
  background: var(--ip-panel);
  color: inherit;
  text-align: left;
  cursor: pointer;
  overflow: hidden;
  box-shadow: var(--ip-shadow-card);
  transition:
    border-color var(--ip-dur-fast) var(--ip-ease),
    transform var(--ip-dur-fast) var(--ip-ease),
    box-shadow var(--ip-dur-fast) var(--ip-ease);

  &:hover {
    border-color: var(--ip-primary-line);
    transform: translateY(-2px);
    box-shadow: var(--ip-shadow-md);
  }

  &-img {
    display: block;
    width: 100%;
    aspect-ratio: 4 / 3;
    border: none;
    border-radius: 0;

    img {
      width: 100%;
      height: 100%;
      object-fit: cover;
    }
  }

  &-fallback {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 6px;
    width: 100%;
    height: 100%;
    padding: 8px;
    box-sizing: border-box;
    color: var(--ip-text-3);
    background: repeating-linear-gradient(
      -45deg,
      color-mix(in srgb, var(--ip-panel-3) 70%, transparent) 0 6px,
      transparent 6px 12px
    );
    font-size: var(--ip-fs-xs);
    line-height: 1.5;
    text-align: center;

    svg {
      opacity: 0.55;
    }
  }

  &-meta {
    display: grid;
    gap: 2px;
    padding: 9px 12px 11px;
  }

  &-id {
    font-size: 11.5px;
    font-family: var(--ip-font-mono);
    color: var(--ip-text-3);
  }

  &-pest {
    font-size: var(--ip-fs-body);
    font-weight: 650;
    color: var(--ip-text);
  }

  &-time {
    font-size: 11.5px;
    color: var(--ip-text-3);
  }
}
</style>
