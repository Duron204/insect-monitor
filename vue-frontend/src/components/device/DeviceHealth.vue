<script setup lang="ts">
/**
 * 设备详情页顶部的「设备状况」：温度、磁盘、内存。
 *
 * 这三个数由盒子随 status 报文自报（约 10 秒一次），中心只转存。
 * 中心自己算不出来 —— 它看不到盒子的 /proc 和磁盘。
 *
 * `null` 一律显示「未上报」：0℃ 和"不知道多少度"在排障时是相反的结论。
 */
import { computed } from 'vue'
import { formatDateTime } from '@/utils'
import type { DeviceOut } from '@/types'

const props = defineProps<{ device: DeviceOut }>()

const temp = computed(() => props.device.agent_cpu_temp_c)
const diskUsed = computed(() => props.device.agent_disk_used_percent)
const memUsed = computed(() => props.device.agent_mem_used_percent)

function gb(mb: number | null): string | null {
  return mb === null ? null : (mb / 1024).toFixed(1)
}

const diskHint = computed(() => {
  const free = gb(props.device.agent_disk_free_mb)
  const total = gb(props.device.agent_disk_total_mb)
  if (free === null) return ''
  return total === null ? `剩余 ${free} GB` : `剩余 ${free} / 共 ${total} GB`
})

/** 75℃ 以上开始降频，先把结论摆在脸上 */
const hot = computed(() => temp.value !== null && temp.value >= 75)
/** 磁盘 90% 以上就该清理了：写满会让抓拍与上报一起失败 */
const diskTight = computed(() => diskUsed.value !== null && diskUsed.value >= 90)
const memTight = computed(() => memUsed.value !== null && memUsed.value >= 90)

const throttled = computed(() =>
  (props.device.agent_throttled ?? '')
    .split(',')
    .map((flag) => flag.trim())
    .filter(Boolean)
)

const reported = computed(
  () => temp.value !== null || diskUsed.value !== null || memUsed.value !== null
)
</script>

<template>
  <section class="health ip-panel">
    <header class="health__head">
      <h2 class="ip-section-title">设备状况</h2>
      <span v-if="device.agent_status_at" class="health__time ip-dim">
        {{ formatDateTime(device.agent_status_at) }}
      </span>
    </header>

    <p v-if="!reported" class="ip-dim">盒子还没上报硬件数据。</p>

    <div v-else class="health__grid">
      <div class="health__item" :class="{ 'health__item--warn': hot }">
        <span class="health__label">CPU 温度</span>
        <span class="health__value num">
          {{ temp === null ? '未上报' : `${temp.toFixed(1)} °C` }}
        </span>
      </div>

      <div class="health__item" :class="{ 'health__item--warn': diskTight }">
        <span class="health__label">磁盘</span>
        <span class="health__value num">
          {{ diskUsed === null ? '未上报' : `${diskUsed.toFixed(0)}%` }}
        </span>
        <span v-if="diskHint" class="health__hint">{{ diskHint }}</span>
      </div>

      <div class="health__item" :class="{ 'health__item--warn': memTight }">
        <span class="health__label">内存</span>
        <span class="health__value num">
          {{ memUsed === null ? '未上报' : `${memUsed.toFixed(0)}%` }}
        </span>
      </div>
    </div>

    <p v-if="throttled.length" class="health__warn">
      供电/散热异常：{{ throttled.join('、') }}
    </p>
  </section>
</template>

<style scoped lang="scss">
.health {
  padding: 14px 16px;

  &__head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 10px;
  }

  &__time {
    font-size: var(--ip-fs-xs);
  }

  &__grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--ip-gap);
  }

  &__item {
    display: flex;
    flex-direction: column;
    gap: 4px;
    padding: 10px 12px;
    border: 1px solid var(--ip-line);
    border-radius: var(--ip-radius);
    background: var(--ip-panel-2);

    &--warn {
      border-color: var(--ip-warn);
      background: color-mix(in srgb, var(--ip-warn) 10%, var(--ip-panel-2));
    }
  }

  &__label {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__value {
    font-size: clamp(20px, 1.2vw + 12px, 26px);
    font-weight: 650;
    color: var(--ip-text);
    line-height: 1.15;
  }

  &__hint {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__warn {
    margin-top: 10px;
    font-size: var(--ip-fs-sm);
    color: var(--ip-warn);
  }

  @media (max-width: 1023px) {
    &__grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }

  @media (max-width: 640px) {
    &__grid {
      grid-template-columns: minmax(0, 1fr);
    }
  }
}
</style>
