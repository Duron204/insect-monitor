<script setup lang="ts">
/**
 * 树莓派检测台的「立即拍照」。
 *
 * 盒子上插着 CSI/USB 摄像头，前端跑在同一台机器上，点一下就让后端抓一帧
 * （`POST /api/local-camera/capture`）并走正常检测流程；不做实时预览 ——
 * 3 fps 的推流在浏览器里意义不大，反而把 Pi 的 CPU 吃满。
 */
import { computed, ref } from 'vue'
import { ElButton, ElTag } from 'element-plus'
import { captureNow } from '@/api/localCamera'
import { notifySuccess } from '@/utils/notify'
import type { LocalCameraCaptureOut } from '@/types'

const busy = ref(false)
const result = ref<LocalCameraCaptureOut | null>(null)
const error = ref<string | null>(null)

/** 按数量降序，界面上先看最多的那一类 */
const counts = computed(() => {
  const data = result.value?.counts ?? {}
  return Object.entries(data).sort((left, right) => right[1] - left[1])
})

async function capture(): Promise<void> {
  if (busy.value) return
  busy.value = true
  error.value = null
  try {
    result.value = await captureNow()
    notifySuccess(`已拍摄并完成检测（任务 #${result.value.task_id}）`)
  } catch (err) {
    const message = (err as { message?: string })?.message ?? '抓拍失败'
    error.value = message
    result.value = null
  } finally {
    busy.value = false
  }
}

defineExpose({ capture })
</script>

<template>
  <section class="pi-capture ip-panel" aria-label="本机摄像头立即拍照">
    <header class="pi-capture__head">
      <h2 class="ip-section-title">立即拍照</h2>
      <ElTag v-if="result" size="small" effect="plain" type="success">
        任务 #{{ result.task_id }}
      </ElTag>
    </header>

    <p class="pi-capture__hint">用盒子上插着的摄像头拍一张，走同一套检测流程。</p>

    <ElButton type="primary" :loading="busy" aria-label="立即拍照" @click="capture">
      立即拍照（本机摄像头）
    </ElButton>

    <p v-if="error" class="pi-capture__error">{{ error }}</p>

    <template v-if="result">
      <dl class="pi-capture__meta">
        <div>
          <dt>目标数</dt>
          <dd class="num">{{ result.total_objects }}</dd>
        </div>
        <div>
          <dt>类别数</dt>
          <dd class="num">{{ result.unique_objects }}</dd>
        </div>
        <div>
          <dt>推理耗时</dt>
          <dd class="num">{{ result.inference_ms.toFixed(1) }} ms</dd>
        </div>
      </dl>

      <div v-if="counts.length" class="pi-capture__counts">
        <ElTag v-for="[name, count] in counts" :key="name" size="small" effect="plain">
          {{ name }} × {{ count }}
        </ElTag>
      </div>
      <p v-else class="pi-capture__empty">这一张没有检出目标</p>
    </template>
  </section>
</template>

<style scoped lang="scss">
.pi-capture {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px;
  border-radius: var(--ip-radius-lg);

  &__head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }

  &__hint {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__error {
    font-size: var(--ip-fs-xs);
    color: var(--ip-danger);
  }

  &__meta {
    display: flex;
    gap: 16px;

    dt {
      font-size: var(--ip-fs-xs);
      color: var(--ip-text-3);
    }

    dd {
      font-size: var(--ip-fs-md);
      color: var(--ip-text);
    }
  }

  &__counts {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  &__empty {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }
}
</style>
