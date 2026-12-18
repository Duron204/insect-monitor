<template>
  <MobileShell title="记录详情" :back="true" :tabs="false">
    <p v-if="loading" class="empty">加载中…</p>
    <p v-else-if="!task" class="empty">这条记录不存在或已被清理</p>

    <template v-else>
      <section class="hero">
        <div class="hero__head">
          <h2>任务 #{{ String(task.id).padStart(6, '0') }}</h2>
          <span class="tag">{{ modeLabel(task.mode) }}</span>
        </div>
        <img v-if="mediaUrl" class="hero__img" :src="mediaUrl" alt="识别结果" @click="preview" />
        <div v-else class="hero__img hero__img--empty">这张图已经被清理</div>
        <div class="hero__switch">
          <button type="button" :class="{ 'is-active': view === 'annotated' }" @click="view = 'annotated'">标注图</button>
          <button type="button" :class="{ 'is-active': view === 'original' }" :disabled="!task.original_image_path" @click="view = 'original'">原图</button>
        </div>
      </section>

      <section class="metrics">
        <div><p class="metrics__num">{{ task.total_objects ?? 0 }}</p><p class="metrics__label">检出（头）</p></div>
        <div><p class="metrics__num">{{ task.duration_ms ?? '—' }}<small v-if="task.duration_ms"> ms</small></p><p class="metrics__label">推理耗时</p></div>
        <div><p class="metrics__num">{{ classRows.length }}</p><p class="metrics__label">类别数</p></div>
      </section>

      <section class="card">
        <h3 class="card__title">检出明细</h3>
        <p v-if="classRows.length === 0" class="empty">没有检出目标</p>
        <div v-for="row in classRows" :key="row.name" class="row">
          <span class="row__dot" />
          <span class="row__name">{{ row.name }}</span>
          <span class="row__bar"><i :style="{ width: row.ratio + '%' }" /></span>
          <span class="row__num">{{ row.count }}</span>
        </div>
      </section>

      <div class="actions">
        <button class="btn btn--ghost" type="button" :disabled="!mediaUrl" @click="saveImage">保存图片</button>
        <button class="btn btn--primary" type="button" :disabled="exporting" @click="exportReport('xlsx')">
          {{ exporting ? '导出中…' : '导出报告' }}
        </button>
      </div>
      <div class="formats">
        <button type="button" :disabled="exporting" @click="exportReport('xlsx')">Excel</button>
        <button type="button" :disabled="exporting" @click="exportReport('docx')">Word</button>
        <button type="button" :disabled="exporting" @click="exportReport('html')">HTML</button>
        <button type="button" :disabled="exporting" @click="exportReport('pdf')">PDF</button>
      </div>
    </template>
  </MobileShell>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import MobileShell from '@/components/mobile/MobileShell.vue'
import { fetchReport, getTask, listTaskDetections, reportFilename } from '@/api/tasks'
import { isAndroidApp, saveFileToApp, saveImageToApp } from '@/composables/useAndroidBridge'
import { listSpecies } from '@/api/species'
import { normalizeMediaUrl } from '@/api/auth'
import type { Detection, TaskDetailOut } from '@/types'

const route = useRoute()
const task = ref<TaskDetailOut | null>(null)
const detections = ref<Detection[]>([])
// class_id → 中文名：检测明细里偶尔只存了英文类名（历史数据），用知识库补上
const speciesNames = ref<Map<number, string>>(new Map())
const loading = ref(true)
const view = ref<'annotated' | 'original'>('annotated')
const exporting = ref(false)

const mediaUrl = computed(() => {
  if (!task.value) return ''
  const raw = view.value === 'original' ? task.value.original_image_path : task.value.result_image_path
  return normalizeMediaUrl(raw)
})

const classRows = computed(() => {
  const counts = new Map<string, number>()
  for (const item of detections.value) {
    if (item.uncertain) continue
    const name = displayName(item)
    counts.set(name, (counts.get(name) ?? 0) + 1)
  }
  const rows = [...counts.entries()].map(([name, count]) => ({ name, count, ratio: 0 }))
  const max = Math.max(1, ...rows.map((row) => row.count))
  return rows
    .sort((a, b) => b.count - a.count)
    .map((row) => ({ ...row, ratio: Math.max(8, Math.round((row.count / max) * 100)) }))
    .slice(0, 6)
})

async function load(): Promise<void> {
  const id = Number(route.params.id)
  try {
    const detail = await getTask(id)
    task.value = detail
    const [page, species] = await Promise.all([
      listTaskDetections(id, { page: 1, page_size: 100 }),
      listSpecies().catch(() => [])
    ])
    detections.value = page.items
    speciesNames.value = new Map(species.map((item) => [item.class_id, item.zh_name]))
  } catch {
    task.value = null
  } finally {
    loading.value = false
  }
}

function displayName(item: Detection): string {
  const fromSpecies = speciesNames.value.get(item.class_id)
  if (fromSpecies) return fromSpecies
  if (item.zh_name && item.zh_name !== item.class_name) return item.zh_name
  return item.class_name
}

function preview(): void {
  if (mediaUrl.value) window.open(mediaUrl.value, '_blank')
}

function saveImage(): void {
  if (!mediaUrl.value) return
  // 安卓 App 里 WebView 不会打开 a[target=_blank]，交给原生层下载到相册。
  if (isAndroidApp()) {
    const absolute = mediaUrl.value.startsWith('http')
      ? mediaUrl.value
      : window.location.origin + mediaUrl.value
    if (saveImageToApp(absolute)) return
  }
  const link = document.createElement('a')
  link.href = mediaUrl.value
  link.target = '_blank'
  link.rel = 'noopener'
  link.click()
}

const REPORT_MIME: Record<'xlsx' | 'docx' | 'html' | 'pdf', string> = {
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  html: 'text/html',
  pdf: 'application/pdf',
}

async function exportReport(format: 'xlsx' | 'docx' | 'html' | 'pdf'): Promise<void> {
  if (!task.value || exporting.value) return
  exporting.value = true
  try {
    const file = await fetchReport(task.value.id, format)
    if (isAndroidApp()) {
      const filename = file.filename || reportFilename(task.value.id, format)
      if (await saveFileToApp(filename, REPORT_MIME[format], file.blob)) return
    }
    const url = URL.createObjectURL(file.blob)
    const link = document.createElement('a')
    link.href = url
    link.download = file.filename || reportFilename(task.value.id, format)
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 10_000)
  } catch (err) {
    window.alert(err instanceof Error ? err.message : String(err))
  } finally {
    exporting.value = false
  }
}

function modeLabel(mode: string): string {
  const map: Record<string, string> = { image: '单图', folder: '批量', video: '视频', camera: '摄像头', local: '本机抓拍', device: '树莓派' }
  return map[mode] ?? mode
}

onMounted(load)
</script>

<style scoped lang="scss">
.hero {
  padding: 12px;
  border-radius: var(--mm-radius);
  background: var(--mm-card);
  border: 1px solid var(--mm-line);

  &__head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 10px;

    h2 {
      margin: 0;
      font-size: 15px;
      font-weight: 600;
    }
  }

  &__img {
    width: 100%;
    aspect-ratio: 4 / 3;
    object-fit: contain;
    border-radius: 14px;
    background: var(--ip-panel-2);

    &--empty {
      display: grid;
      place-items: center;
      color: var(--ip-text-3);
      font-size: 12.5px;
    }
  }

  &__switch {
    display: flex;
    gap: 6px;
    margin-top: 10px;

    button {
      flex: 1;
      height: 36px;
      border: 1px solid var(--mm-line);
      border-radius: 999px;
      background: transparent;
      color: var(--mm-muted);
      font-size: 12.5px;
      cursor: pointer;

      &.is-active {
        border-color: transparent;
        background: var(--mm-primary-soft);
        color: var(--mm-primary);
        font-weight: 600;
      }

      &:disabled {
        opacity: 0.45;
      }
    }
  }
}

.metrics {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
  margin: 12px 0;

  div {
    padding: 12px 10px;
    border-radius: 14px;
    background: var(--mm-card);
    border: 1px solid var(--mm-line);
    text-align: center;
  }

  &__num {
    margin: 0;
    font-size: 19px;
    font-weight: 700;

    small {
      font-size: 10px;
      font-weight: 400;
      color: var(--mm-muted);
    }
  }

  &__label {
    margin: 4px 0 0;
    font-size: 11px;
    color: var(--mm-muted);
  }
}

.card {
  padding: 14px;
  border-radius: var(--mm-radius);
  background: var(--mm-card);
  border: 1px solid var(--mm-line);

  &__title {
    margin: 0 0 10px;
    font-size: 14px;
    font-weight: 600;
  }
}

.row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 0;

  &__dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--mm-primary);
  }

  &__name {
    width: 96px;
    flex: 0 0 auto;
    font-size: 12px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  &__bar {
    flex: 1;
    height: 6px;
    border-radius: 999px;
    background: var(--mm-primary-soft);
    overflow: hidden;

    i {
      display: block;
      height: 100%;
      border-radius: 999px;
      background: var(--mm-grad);
    }
  }

  &__num {
    width: 28px;
    text-align: right;
    font-size: 12.5px;
    font-weight: 600;
  }
}

.actions {
  display: flex;
  gap: 10px;
  margin-top: 14px;
}

.btn {
  flex: 1;
  height: 48px;
  border-radius: var(--mm-radius-btn);
  font-size: 15px;
  cursor: pointer;

  &--ghost {
    border: 1px solid var(--mm-line);
    background: var(--mm-card);
    color: var(--mm-ink);
  }

  &--primary {
    border: none;
    background: var(--mm-grad);
    color: #fff;
    font-weight: 600;
  }

  &:disabled {
    opacity: 0.6;
  }
}

.formats {
  display: flex;
  justify-content: center;
  gap: 8px;
  margin: 10px 0 4px;

  button {
    height: 34px;
    padding: 0 14px;
    border: 1px solid var(--mm-line);
    border-radius: 999px;
    background: transparent;
    color: var(--mm-muted);
    font-size: 12px;
  }
}

.tag {
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--mm-primary-soft);
  color: var(--mm-primary);
  font-size: 11px;
}

.empty {
  padding: 22px 0;
  text-align: center;
  font-size: 13px;
  color: var(--mm-muted);
}
</style>
