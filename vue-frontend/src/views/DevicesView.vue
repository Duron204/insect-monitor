<script setup lang="ts">
/**
 * 我的设备 —— 挂在当前账号下的树莓派盒子。
 *
 * 与「设备状态」页的分工（两页名字像，含义完全不同，页面上都要说清楚）：
 *   * 本页 = **田里的盒子**。一台盒子在田里，中心在别处，画面与结果由盒子推过来。
 *   * 设备状态 = **跑后端这台机器**的健康。它跟当前打开网页的电脑也可能不是同一台。
 *     注意：设备状态页只在树莓派端构建里存在，主机端只保留 API（/api/system/host）。
 *
 * 盒子是**只外拨**的：它主动连中心，中心从不连它。所以这里不需要任何端口映射、
 * 内网穿透之类的设置 —— 盒子上把 `agent.center_url` 填成这里的地址就够了。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElButton } from 'element-plus'
import ErrorBanner from '@/components/common/ErrorBanner.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import DeviceCard from '@/components/device/DeviceCard.vue'
import PairingDialog from '@/components/device/PairingDialog.vue'
import { useDevicesStore } from '@/stores/devices'
import type { DeviceOut, DevicePendingOut } from '@/types'

const router = useRouter()
const store = useDevicesStore()

const pairing = ref(false)

/**
 * 在线状态变化最快也要一个心跳周期（10 秒），10 秒轮一次足够；
 * 与「设备状态」页同一节奏，别再快 —— 每次都是一次真实请求。
 */
const POLL_MS = 10_000
let pollTimer: number | null = null

const subtitle = computed(() => {
  if (!store.count) return '还没有绑定任何设备'
  return `已绑定 ${store.count} 台 · ${store.onlineCount} 台在线`
})

/** 正在敲门、且配对码还没过期的盒子。过期那条后端已经不返回了，这里再挡一层 */
const knocking = computed<DevicePendingOut[]>(() =>
  store.pending.filter((box) => new Date(box.pairing_expires_at).getTime() > now.value)
)

/** 取最快过期的那台算倒计时——人要赶的就是这一台 */
const knockDeadline = computed(() => {
  if (!knocking.value.length) return '配对码即将过期'
  const soonest = Math.min(
    ...knocking.value.map((box) => new Date(box.pairing_expires_at).getTime())
  )
  const minutes = Math.max(1, Math.round((soonest - now.value) / 60_000))
  return `配对码约 ${minutes} 分钟内有效`
})

const knockNames = computed(() =>
  knocking.value.map((box) => box.name?.trim() || `盒子 ${box.id}`).join('、')
)

/** 当前时刻（每秒刷新一次），驱动倒计时与过期剔除 */
const now = ref(Date.now())
// 倒计时与过期剔除都要跟着时间走。1 秒一次只驱动一个字符串的 computed，
// 代价可以忽略；换来的是"码什么时候失效"这件事不用刷新页面就知道。
let clockTimer: number | null = null

function openDevice(device: DeviceOut): void {
  void router.push({ name: 'device-detail', params: { id: String(device.id) } })
}

async function onBound(device: DeviceOut): Promise<void> {
  // 绑定成功直接进详情页：那里才有画面和结果，留在列表页什么也看不到
  await router.push({ name: 'device-detail', params: { id: String(device.id) } })
}

onMounted(async () => {
  await store.loadDevices(true)
  pollTimer = window.setInterval(() => void store.loadDevices(true), POLL_MS)
  clockTimer = window.setInterval(() => {
    now.value = Date.now()
  }, 1_000)
})

onBeforeUnmount(() => {
  for (const timer of [pollTimer, clockTimer]) {
    if (timer !== null) window.clearInterval(timer)
  }
  pollTimer = null
  clockTimer = null
})
</script>

<template>
  <div class="devices">
    <header class="devices__bar ip-panel">
      <div class="devices__identity">
        <span
          class="ip-dot"
          :class="store.onlineCount > 0 ? 'ip-dot--ok' : 'ip-dot--off'"
          aria-hidden="true"
        />
        <p class="devices__summary">{{ subtitle }}</p>
      </div>
      <div class="devices__actions">
        <ElButton size="small" :loading="store.loading" @click="store.loadDevices(true)">
          刷新
        </ElButton>
        <ElButton size="small" type="primary" @click="pairing = true">绑定设备</ElButton>
      </div>
    </header>

    <ErrorBanner :message="store.error" title="设备列表加载失败" @close="store.clearError()" />

    <!-- 有盒子在敲门：人不用去盒子的终端才知道配对开始了 -->
    <section v-if="knocking.length" class="devices__knock ip-panel">
      <span class="devices__knock-dot" aria-hidden="true" />
      <div class="devices__knock-text">
        <strong>有 {{ knocking.length }} 台盒子正在等待绑定</strong>
        <span v-if="knockNames">：{{ knockNames }}</span>
        <p class="devices__knock-hint">
          {{ knockDeadline }}。在<strong>盒子侧</strong>（它的终端、或它的本地网页）
          找到那 6 位配对码，填进这里即可完成绑定。
        </p>
      </div>
      <ElButton size="small" type="primary" @click="pairing = true">输入配对码</ElButton>
    </section>

    <section v-if="store.count" class="devices__grid">
      <DeviceCard
        v-for="device in store.items"
        :key="device.id"
        :device="device"
        @open="openDevice"
      />
      <button class="devices__add" type="button" aria-label="绑定新设备" @click="pairing = true">
        <span class="devices__add-icon" aria-hidden="true">+</span>
        <span class="devices__add-title">绑定新设备</span>
        <span class="devices__add-hint">输入盒子终端上的 6 位配对码</span>
      </button>
    </section>

    <section v-else-if="!store.loading" class="devices__empty ip-panel">
      <EmptyState
        description="还没有绑定设备"
        hint="在树莓派上打开 agent.enabled 并启动后端，盒子的终端会显示一个 6 位配对码；点「绑定设备」把码填进来即可。"
        action-text="绑定设备"
        @action="pairing = true"
      />
      <ul class="devices__steps">
        <li>1. 树莓派与电脑连同一个局域网，盒子启动到「后台在线」</li>
        <li>2. 盒子终端显示的 6 位配对码，输入后即完成绑定</li>
        <li>3. 绑定后即可在这里看画面、设任务、收结果</li>
      </ul>
    </section>

    <section v-else class="devices__grid" aria-label="正在加载设备列表" aria-busy="true">
      <div v-for="n in 3" :key="n" class="ip-skeleton devices__skeleton-card" />
    </section>

    <PairingDialog v-model="pairing" @bound="onBound" />
  </div>
</template>

<style scoped lang="scss">
.devices {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 18px 28px 28px;
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;

  > * {
    width: 100%;
    max-width: 1560px;
    margin-inline: auto;
  }

  &__bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    padding: 16px 20px;
    border-radius: var(--ip-radius-lg);
  }

  &__identity {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }

  &__summary {
    margin: 0;
    font-size: var(--ip-fs-sm);
    font-weight: 600;
    color: var(--ip-text-2);
  }

  &__skeleton-card {
    height: 176px;
    border-radius: var(--ip-radius-lg);
  }

  &__actions {
    display: flex;
    gap: 8px;
  }

  &__knock {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    padding: 14px 16px;
    font-size: var(--ip-fs-sm);
    line-height: 1.7;
    color: var(--ip-text);
    border-color: var(--ip-warn-line);
    border-left: 4px solid var(--ip-warn);
    border-radius: var(--ip-radius-lg);
    background: linear-gradient(180deg, rgba(240, 160, 32, 0.1), rgba(240, 160, 32, 0.04));
  }

  &__knock-dot {
    flex: 0 0 auto;
    width: 8px;
    height: 8px;
    margin-top: 8px;
    border-radius: 50%;
    background: var(--ip-warn);
  }

  &__knock-text {
    flex: 1 1 auto;
    min-width: 0;
  }

  &__knock-hint {
    margin: 4px 0 0;
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__note {
    margin: 0;
    padding: 10px 12px;
    font-size: var(--ip-fs-sm);
    line-height: 1.7;
    color: var(--ip-text-2);

    code {
      padding: 1px 5px;
      border-radius: 4px;
      background: var(--ip-panel-2);
      font-family: var(--ip-font-mono, monospace);
      color: var(--ip-text);
    }
  }

  &__grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
    gap: 18px;
  }

  &__add {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 6px;
    min-height: 196px;
    padding: 18px;
    background: var(--ip-panel-2);
    border: 1.5px dashed var(--ip-line-strong);
    border-radius: var(--ip-radius-lg);
    color: var(--ip-text-2);
    cursor: pointer;
    transition:
      border-color var(--ip-dur-fast) var(--ip-ease),
      background var(--ip-dur-fast) var(--ip-ease),
      transform var(--ip-dur-fast) var(--ip-ease);

    &:hover {
      border-color: var(--ip-primary);
      background: var(--ip-primary-weak);
      transform: translateY(-2px);
    }
  }

  &__add-icon {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 42px;
    height: 42px;
    margin-bottom: 4px;
    border-radius: 50%;
    background: var(--ip-panel);
    border: 1px solid var(--ip-line);
    color: var(--ip-primary-hover);
    font-size: 24px;
    font-weight: 500;
    line-height: 1;
    box-shadow: var(--ip-shadow-sm);
  }

  &__add-title {
    font-size: 14px;
    font-weight: 650;
    color: var(--ip-text);
  }

  &__add-hint {
    font-size: 12px;
    color: var(--ip-text-3);
  }

  &__empty {
    padding: 20px 24px 28px;
    border-radius: var(--ip-radius-lg);

    :deep(.empty-state) {
      min-height: 230px;
      padding: 28px 12px 8px;
    }
  }

  &__steps {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 12px;
    margin: 8px 0 0;
    padding: 18px 0 0;
    border-top: 1px solid var(--ip-line-soft);
    list-style: none;

    li {
      padding: 12px 14px;
      border-radius: 12px;
      background: var(--ip-panel-2);
      font-size: 12.5px;
      line-height: 1.6;
      color: var(--ip-text-2);
    }
  }

  &__loading {
    padding: var(--ip-gap);
    text-align: center;
  }
}
</style>
