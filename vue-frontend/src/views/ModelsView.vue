<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElButton, ElProgress, ElTag } from 'element-plus'
import ModelCard from '@/components/models/ModelCard.vue'
import ModelCompareTable from '@/components/models/ModelCompareTable.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import ErrorBanner from '@/components/common/ErrorBanner.vue'
import { IS_EDGE } from '@/role'
import { useModelsStore } from '@/stores/models'
import { confirmAction, notifyWarning } from '@/utils/notify'
import { groupModels, scenarioLabel } from '@/utils/models'
import type { ModelOut } from '@/types'

const models = useModelsStore()

const uploadInput = ref<HTMLInputElement | null>(null)
const uploading = ref(false)
const uploadPercent = ref(0)
const error = ref<string | null>(null)

const recommendation = computed(() => models.recommended)

const activeLabel = computed(() => scenarioLabel(models.activeScenario))

/** 按场景分组，当前场景排最前 */
const groups = computed(() => groupModels(models.items, models.activeScenario))

const fallbackReason = computed(() => models.health?.fallback_reason ?? null)

const showRecommendation = computed(() => {
  const recommended = models.recommended
  if (!recommended) return false
  return !models.isCurrent(recommended)
})

const currentDescription = computed(() => {
  const current = models.currentModel
  if (!current) return models.health?.model_path ?? '未加载'
  const metrics: string[] = [current.arch]
  if (current.map50 !== null) metrics.push(`mAP50 ${current.map50.toFixed(3)}`)
  if (current.map50_95 !== null) metrics.push(`mAP50-95 ${current.map50_95.toFixed(3)}`)
  return `${current.name}（${metrics.join(' · ')}）`
})

function openUpload(): void {
  if (IS_EDGE) return
  uploadInput.value?.click()
}

async function onFilePicked(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  const file = files[0]
  if (!file) return
  if (!file.name.toLowerCase().endsWith('.onnx')) {
    notifyWarning('Web 上传仅支持 .onnx；.pt 请由管理员放入 weights/ 后刷新列表')
    return
  }

  uploading.value = true
  uploadPercent.value = 0
  error.value = null
  try {
    const result = await models.uploadModel(file, (ratio) => {
      uploadPercent.value = Math.round(ratio * 100)
    })
    if (!result) error.value = models.error
  } finally {
    uploading.value = false
    uploadPercent.value = 0
  }
}

function clearError(): void {
  error.value = null
  models.error = null
}

async function onSelect(model: ModelOut): Promise<void> {
  const crossScenario =
    model.scenario != null && model.scenario !== '' && model.scenario !== models.activeScenario
  const impact =
    '切换时会重新加载推理权重，通常需要数秒；期间新的检测请求与实时通道可能短暂失败，建议先等当前任务结束。'
  const message = crossScenario
    ? `「${model.name}」属于「${scenarioLabel(model.scenario)}」场景。\n\n` +
      `切换后会把类别表与防治建议一并换成该场景（当前为「${activeLabel.value}」），` +
      '并写入 config.yaml，重启后仍生效。\n\n' +
      `${impact}\n\n确定切换？`
    : `确认把当前模型切换到「${model.name}」？\n切换后新的检测请求与实时通道都会使用该权重。\n\n${impact}`
  const ok = await confirmAction({
    title: '切换检测模型',
    message,
    confirmText: '切换'
  })
  if (!ok) return
  error.value = null
  const result = await models.selectModel(model.id)
  if (!result) error.value = models.error
}

onMounted(() => {
  void models.loadRegistry(true)
})
</script>

<template>
  <div class="models-view">
    <input
      v-if="!IS_EDGE"
      ref="uploadInput"
      class="models-view__input"
      type="file"
        accept=".onnx"
        aria-label="上传 .onnx 权重文件"
      @change="onFilePicked"
    >

    <header class="models-view__head ip-panel">
      <div class="models-view__head-left">
        <h2 class="ip-section-title">模型注册表</h2>
        <p class="models-view__desc">
          当前模型：<span class="models-view__current">{{ currentDescription }}</span>
        </p>
        <p class="models-view__desc ip-dim">
          当前场景「{{ activeLabel }}」 · 共 {{ models.items.length }} 个可用模型 · 推荐模型由后端按精度给出
        </p>
        <!-- 主机端没有设置页了，推理状态挪到这里 -->
        <p v-if="!IS_EDGE" class="models-view__status">
          <ElTag size="small" effect="plain" :type="models.backendOnline ? 'success' : 'danger'">
            {{ models.backendOnline ? '后端在线' : '后端离线' }}
          </ElTag>
          <ElTag size="small" effect="plain" :type="models.modelLoaded ? 'success' : 'warning'">
            {{ models.modelLoaded ? '模型已加载' : '未加载模型' }}
          </ElTag>
          <ElTag size="small" effect="plain">类别 {{ models.classCount }}</ElTag>
          <ElTag v-if="models.health?.backend" size="small" effect="plain">
            推理后端 {{ models.health.backend }}
          </ElTag>
          <ElTag v-if="fallbackReason" size="small" type="warning" effect="plain">
            后端已回退
          </ElTag>
        </p>
        <p v-if="fallbackReason" class="models-view__warn">{{ fallbackReason }}</p>
      </div>
      <div class="models-view__actions">
        <ElButton
          size="small"
          :loading="models.loading"
          aria-label="刷新模型注册表"
          @click="models.loadRegistry(true)"
        >
          刷新
        </ElButton>
        <ElButton
          v-if="!IS_EDGE"
          size="small"
          type="primary"
          :loading="uploading"
          aria-label="上传新的 .onnx 模型"
          @click="openUpload"
        >
          上传 .onnx
        </ElButton>
      </div>
    </header>

    <div v-if="uploading" class="models-view__upload ip-panel">
      <span class="ip-label">正在上传并注册权重…</span>
      <ElProgress :percentage="uploadPercent" :stroke-width="6" :show-text="false" />
      <span class="num models-view__upload-percent">{{ uploadPercent }}%</span>
    </div>

    <ErrorBanner
      :message="error || models.error"
      title="模型操作失败"
      @close="clearError"
    />

    <section v-if="showRecommendation && recommendation" class="models-view__banner" role="status">
      <span class="models-view__banner-icon" aria-hidden="true">!</span>
      <div class="models-view__banner-body">
        <p class="models-view__banner-title">推荐模型 · 精度更高</p>
        <p class="models-view__banner-text">
          推荐模型「{{ recommendation.name }}」
          <template v-if="recommendation.map50_95 !== null">
            （mAP50-95 {{ recommendation.map50_95.toFixed(3) }}）
          </template>
          精度高于当前模型，由后端按模型库精度指标排序给出。切换会重新加载权重（通常数秒），期间新检测请求可能短暂失败。
        </p>
      </div>
      <ElButton
        size="small"
        type="warning"
        plain
        :loading="models.switching"
        :aria-label="`切换到推荐模型 ${recommendation.name}`"
        @click="onSelect(recommendation)"
      >
        切换到推荐模型
      </ElButton>
    </section>

    <section
      v-if="models.loading && models.items.length === 0"
      class="models-view__grid models-view__skeleton"
      aria-label="正在加载模型注册表"
      aria-busy="true"
    >
      <div v-for="n in 3" :key="n" class="ip-skeleton models-view__skeleton-card" />
    </section>

    <EmptyState
      v-else-if="models.items.length === 0"
      description="注册表里还没有模型"
      :hint="
        IS_EDGE
          ? '后端会扫描 weights/edge 下的 .onnx 权重'
          : '后端会扫描 weights 与 runs 目录；也可以直接上传一个 .onnx 权重文件'
      "
      :action-text="IS_EDGE ? '' : '上传 .onnx 模型'"
      @action="openUpload"
    />

    <template v-else>
      <section v-for="group in groups" :key="group.scenario || 'unknown'" class="models-view__group">
        <header class="models-view__group-head">
          <h3 class="models-view__group-title">{{ group.label }}</h3>
          <span class="models-view__group-count">{{ group.items.length }} 个</span>
          <ElTag
            v-if="group.scenario && group.scenario === models.activeScenario"
            size="small"
            type="primary"
            effect="plain"
          >
            使用中
          </ElTag>
        </header>
        <div class="models-view__grid">
          <ModelCard
            v-for="model in group.items"
            :key="model.id"
            :model="model"
            :is-current="models.isCurrent(model)"
            :is-recommended="models.isRecommended(model)"
            :switching="models.switching"
            @select="onSelect"
          />
        </div>
      </section>

      <ModelCompareTable
        :models="models.items"
        :current-path="models.currentPath"
        :recommended-id="models.recommendedId"
        :current-model-id="models.currentModelId"
      />
    </template>
  </div>
</template>

<style scoped lang="scss">
.models-view {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 18px 28px 28px;
  > * {
    width: 100%;
    max-width: 1600px;
    margin-inline: auto;
  }

  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;

  &__input {
    position: absolute;
    width: 1px;
    height: 1px;
    opacity: 0;
    pointer-events: none;
  }

  &__head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    flex-wrap: wrap;
    padding: 20px 22px;
    border-radius: var(--ip-radius-lg);
    background:
      radial-gradient(60% 120% at 100% 0%, rgba(15, 149, 95, 0.07) 0%, transparent 70%),
      var(--ip-panel);
  }

  &__head-left .ip-section-title {
    font-size: 18px;
    font-weight: 750;
  }

  &__head-left {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }

  &__desc {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-2);
  }

  &__status {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    margin-top: 8px;
  }

  &__warn {
    margin-top: 4px;
    font-size: var(--ip-fs-xs);
    color: var(--ip-warn);
  }

  &__group {
    display: flex;
    flex-direction: column;
    gap: 12px;
    margin-top: 4px;
  }

  &__group-head {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  &__group-title {
    font-size: 17px;
    font-weight: 750;
    letter-spacing: -0.01em;
    color: var(--ip-text);
  }

  &__group-count {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__current {
    font-family: var(--ip-font-mono);
    color: var(--ip-primary-hover);
  }

  &__actions {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  &__upload {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 10px 12px;
  }

  &__upload-percent {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-2);
    flex: 0 0 auto;
  }

  &__banner {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 14px 16px;
    background: linear-gradient(180deg, rgba(240, 160, 32, 0.1), rgba(240, 160, 32, 0.04));
    border: 1px solid var(--ip-warn-line);
    border-radius: var(--ip-radius-lg);
  }

  &__banner-icon {
    flex: 0 0 auto;
    width: 20px;
    height: 20px;
    border-radius: 50%;
    background: var(--ip-warn);
    color: var(--ip-text-inv);
    font-size: var(--ip-fs-sm);
    font-weight: 700;
    text-align: center;
    line-height: 20px;
  }

  &__banner-body {
    flex: 1 1 auto;
    min-width: 0;
  }

  &__banner-title {
    font-size: var(--ip-fs-sm);
    font-weight: 600;
    color: var(--ip-warn);
  }

  &__banner-text {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-2);
  }

  &__skeleton-card {
    height: 206px;
    border-radius: var(--ip-radius-lg);
  }

  &__grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
    gap: 18px;
  }

  /* 单个模型时不让卡片无限拉宽；2 个以上时自然平分整行 */
  &__grid > * {
    max-width: 760px;
  }
}
</style>
