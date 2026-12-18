<script setup lang="ts">
/**
 * 环境曲线 + LoRa 链路两张卡（看板侧栏 / 设备状态页）。
 *
 * 数据来源都是真实接口；没有数据时给出「未启用/未采样」的原因提示，
 * 不画假曲线 —— 田里接不到传感器时，空态本身就是信息。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { environmentApi, loraApi } from '@/api'
import { normalizeError } from '@/api/client'
import type { EnvironmentRecordOut } from '@/api/environment'
import type { LoraLinkOut } from '@/api/lora'

const POLL_MS = 20_000
const link = ref<LoraLinkOut | null>(null)
const series = ref<EnvironmentRecordOut[]>([])
const loading = ref(true)
const failed = ref(false)
const forbidden = ref(false)
let timer: number | undefined

const latest = computed(() => series.value[series.value.length - 1] ?? null)

async function load(): Promise<void> {
  forbidden.value = false
  const onError = (err: unknown): null => {
    if (normalizeError(err).status === 403) forbidden.value = true
    return null
  }
  try {
    const [l, e] = await Promise.all([
      loraApi.getLink().catch(onError),
      environmentApi.getSeries(24).catch(onError),
    ])
    if (l) link.value = l
    if (e) series.value = e
    failed.value = !l && !e
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void load()
  timer = window.setInterval(() => void load(), POLL_MS)
})
onBeforeUnmount(() => window.clearInterval(timer))

/** 折线点位：只按序列顺序取温度，不做时间轴对齐（采样间隔固定）。 */
const linePoints = computed(() => {
  const values = series.value.map((r) => r.temperature)
  if (values.length < 2) return ''
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  return values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * 200
      const y = 44 - ((v - min) / span) * 40
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
})

function fmtTime(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { hour12: false })
}

const loraEnabled = computed(() => link.value?.enabled === true)

const linkSub = computed(() => {
  if (forbidden.value) return '—'
  if (link.value && !link.value.enabled) return '未启用'
  return '470MHz · SF7'
})

const linkHint = computed(() => {
  if (forbidden.value) return '树莓派端不提供 LoRa 链路'
  if (!link.value) return loading.value ? '读取中…' : 'LoRa 状态不可用'
  if (!link.value.enabled) return '未启用（config.yaml 的 lora.enabled=false）'
  if (!link.value.token_configured) return '已启用，但尚未配置 lora.token，帧投递会被拒绝'
  if (link.value.total === 0) return '还没有收到过 LoRa 帧'
  return `最近一帧 ${fmtTime(link.value.last_at)}`
})
</script>

<template>
  <section class="link-env">
    <article class="link-env__card ip-panel">
      <header class="link-env__head">
        <h3>环境</h3>
        <span class="link-env__sub">{{ latest ? `SHT31 · ${latest.source}` : '未采样' }}</span>
      </header>
      <div v-if="latest" class="link-env__values">
        <div>
          <strong>{{ latest.temperature.toFixed(1) }}</strong><span>℃</span>
        </div>
        <div>
          <strong>{{ latest.humidity.toFixed(0) }}</strong><span>%RH</span>
        </div>
      </div>
      <svg
        v-if="linePoints"
        class="link-env__spark"
        viewBox="0 0 200 48"
        preserveAspectRatio="none"
        aria-label="近 24 小时温度曲线"
      >
        <polyline :points="linePoints" fill="none" stroke="currentColor" stroke-width="1.5" />
      </svg>
      <p v-else class="link-env__hint">
        {{ loading ? '读取中…' : forbidden ? '树莓派端不提供该面板' : failed ? '环境数据不可用' : '近 24 小时还没有采样（environment.enabled 未开启）' }}
      </p>
    </article>

    <article class="link-env__card ip-panel">
      <header class="link-env__head">
        <h3>LoRa 链路</h3>
        <span class="link-env__sub">{{ linkSub }}</span>
      </header>
      <!-- 未启用（或无权查看）时不展示历史累计读数：库里可能残留早期联调的测试帧 -->
      <div v-if="loraEnabled" class="link-env__values">
        <div>
          <strong>{{ link?.last_rssi ?? '—' }}</strong><span>dBm</span>
        </div>
        <div>
          <strong>{{ link?.last_snr ?? '—' }}</strong><span>dB</span>
        </div>
        <div>
          <strong>{{ link?.total ?? 0 }}</strong><span>帧</span>
        </div>
      </div>
      <p class="link-env__hint">{{ linkHint }}</p>
    </article>
  </section>
</template>

<style scoped>
.link-env {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 14px;
  margin-top: 0;
}
.link-env__card {
  padding: 16px 18px;
  border-radius: var(--ip-radius-lg);
  background: var(--ip-panel);
  border: 1px solid var(--ip-line);
  box-shadow: var(--ip-shadow-card);
}
.link-env__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.link-env__head h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 650;
  color: var(--ip-text);
}
.link-env__sub {
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--ip-panel-2);
  font-size: 11px;
  color: var(--ip-text-3);
}
.link-env__values {
  display: flex;
  gap: 20px;
  margin-top: 12px;
  align-items: baseline;
}
.link-env__values strong {
  font-size: 26px;
  font-weight: 750;
  letter-spacing: -0.02em;
  color: var(--ip-text);
  font-variant-numeric: tabular-nums;
}
.link-env__values span {
  margin-left: 3px;
  font-size: 11.5px;
  color: var(--ip-text-3);
}
.link-env__spark {
  width: 100%;
  height: 48px;
  margin-top: 10px;
  color: var(--ip-primary);
}
.link-env__hint {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--ip-text-3);
}
</style>
