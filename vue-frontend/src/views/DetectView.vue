<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElAlert, ElButton, ElOption, ElProgress, ElSelect, ElTag, ElTooltip } from 'element-plus'
import { useRouter } from 'vue-router'
import DetectionCanvas from '@/components/detection/DetectionCanvas.vue'
import DetectionTable from '@/components/detection/DetectionTable.vue'
import ModeBar from '@/components/detection/ModeBar.vue'
import ParamPanel from '@/components/detection/ParamPanel.vue'
import PiCapturePanel from '@/components/detection/PiCapturePanel.vue'
import RealtimeStats from '@/components/detection/RealtimeStats.vue'
// 摄像头/视频舞台按运行期角色（__EDGE__）切换：主机是真实组件，树莓派是空组件
import { CameraPanel, VideoStage } from '@/components/detection/stages.active'
import SpeciesAdviceDrawer from '@/components/species/SpeciesAdviceDrawer.vue'
import ErrorBanner from '@/components/common/ErrorBanner.vue'
import { useCameraCapture } from '@/composables/useCameraCapture'
import { useDetectionSocket } from '@/composables/useDetectionSocket'
import { useClassCount } from '@/composables/useClassCount'
import { IS_EDGE } from '@/role'
import { listSpecies } from '@/api/species'
import { useModelsStore } from '@/stores/models'
import { useSessionStore, type DetectMode } from '@/stores/session'
import { useUiStore } from '@/stores/ui'
import { formatTaskNo } from '@/utils'
import { notifyInfo, notifyWarning } from '@/utils/notify'
import type { BatchItemOut, DetectionRow, SpeciesOut } from '@/types'

const session = useSessionStore()
const { ensureCount } = useClassCount()
const models = useModelsStore()
const ui = useUiStore()
const router = useRouter()

/* ------------------------------ 文件选择 ------------------------------ */

const imageInput = ref<HTMLInputElement | null>(null)
const folderInput = ref<HTMLInputElement | null>(null)
const batchInput = ref<HTMLInputElement | null>(null)
const videoInput = ref<HTMLInputElement | null>(null)

function openImagePicker(): void {
  imageInput.value?.click()
}

function openFolderPicker(): void {
  // 手机浏览器 / 部分内核不支持 webkitdirectory：退回多选文件，
  // 否则用户会看到按钮"点了没反应"。
  const supportsDirectory = 'webkitdirectory' in document.createElement('input')
  ;(supportsDirectory ? folderInput.value : batchInput.value)?.click()
}

function openVideoPicker(): void {
  videoInput.value?.click()
}

function isImageFile(file: File): boolean {
  if (file.type.startsWith('image/')) return true
  return /\.(jpe?g|png|bmp|webp|tif?f)$/i.test(file.name)
}

function onImagePicked(event: Event): void {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  const file = files[0]
  if (!file) return
  void handleImage(file)
}

function onFolderPicked(event: Event): void {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? []).filter((file) => isImageFile(file))
  input.value = ''
  if (files.length === 0) {
    notifyWarning('所选文件夹里没有找到图像文件')
    return
  }
  void handleFolder(files)
}

function onVideoPicked(event: Event): void {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  const file = files[0]
  if (!file) return
  void handleVideo(file)
}

/* ------------------------------ 模式派发 ------------------------------ */

const cameraRequested = ref(false)

async function handleImage(file: File): Promise<void> {
  stopCamera()
  session.switchMode('image')
  await session.runImage(file)
}

async function handleFolder(files: File[]): Promise<void> {
  stopCamera()
  session.switchMode('batch')
  await session.runBatch(files)
}

async function handleVideo(file: File): Promise<void> {
  stopCamera()
  session.switchMode('video')
  await session.runVideo(file)
}

function onModeChange(mode: DetectMode): void {
  if (mode === session.mode) return
  if (mode === 'image' || mode === 'batch' || mode === 'video') {
    stopCamera()
    session.switchMode(mode)
  }
}

function onCameraRequested(): void {
  cameraRequested.value = true
  session.switchMode('camera')
}

/* -------- 右栏抽屉（≤1439px 时生效；宽屏下始终并排显示） --------
   此前 ≤1439px 的 CSS 把右栏变成 fixed 抽屉，但模板里没有
   开合状态与浮动按钮，导致右栏在该宽度下永远覆盖在屏幕右侧
   且无法关闭（1366×768 演示场景必现）。这里补齐交互闭环：
   - 窄屏默认收起：抽屉是覆盖层，默认展开会挡住画布与"选择图像"按钮
   - 宽屏（≥1440）右栏是并排第三列，默认展开
   - 浮动按钮仅在抽屉模式下显示（>1439px 由 CSS 隐藏） */
const rightDrawerOpen = ref(
  typeof window === 'undefined' ? true : window.matchMedia('(min-width: 1440px)').matches,
)

function toggleRightDrawer(): void {
  rightDrawerOpen.value = !rightDrawerOpen.value
}

/* ------------------------------ 摄像头 + WS ------------------------------ */

/** 单帧确认超时：超过这个时间没收到 frame_result 就认为丢了一帧，允许重发 */
const FRAME_ACK_TIMEOUT_MS = 1500
/** 连续超时到多少次时提示一次（偶发丢帧不打扰用户） */
const FRAME_STALL_HINT_AT = 2

const pendingFrame = ref(false)
const sentFrames = ref(0)
const cameraBaseWidth = ref(0)
const cameraBaseHeight = ref(0)
const cameraElapsed = ref(0)

let frameWatchdog: number | null = null
let frameStalls = 0

function clearFrameWatchdog(): void {
  if (frameWatchdog !== null) {
    window.clearTimeout(frameWatchdog)
    frameWatchdog = null
  }
}

/** 复位「本帧是否在途」：清看门狗 + 允许下一帧发送（幂等） */
function resetPendingFrame(): void {
  clearFrameWatchdog()
  pendingFrame.value = false
  frameStalls = 0
}

/**
 * 看门狗：发出帧后 FRAME_ACK_TIMEOUT_MS 内没等到回包就解除阻塞。
 * 否则 WS 丢一帧就会永久 pending，表现是画面不动但连接还"正常"。
 */
function armFrameWatchdog(): void {
  clearFrameWatchdog()
  frameWatchdog = window.setTimeout(() => {
    frameWatchdog = null
    if (!pendingFrame.value) return
    pendingFrame.value = false
    frameStalls += 1
    if (frameStalls === FRAME_STALL_HINT_AT) {
      notifyWarning('实时通道响应超时，已自动恢复发送；若持续出现请检查网络或后端负载')
    }
  }, FRAME_ACK_TIMEOUT_MS)
}

/* 先声明引用，避免在自身 options 里直接引用尚未初始化的 const（TDZ） */
let socketHandle: ReturnType<typeof useDetectionSocket> | null = null

const socket = useDetectionSocket({
  onReady: () => {
    // 重连成功后通道已换新：清掉在途标记和旧看门狗，避免再次永久停发
    resetPendingFrame()
    socketHandle?.updateParams(session.conf, session.iou)
  },
  onTaskStarted: (sessionId) => {
    session.setLiveSession(sessionId)
  },
  onFrameResult: (payload) => {
    resetPendingFrame()
    session.applyLiveFrame(payload)
  },
  onParamsUpdated: (params) => {
    if (params) {
      session.setConf(params.conf)
      session.setIou(params.iou)
    }
  },
  onError: () => {
    resetPendingFrame()
  },
  onStateChange: (state) => {
    ui.setLiveSocketState(state)
    // 断线/重连/关闭时在途帧永远等不到回包，必须复位
    if (state !== 'ready') resetPendingFrame()
  }
})

socketHandle = socket

const camera = useCameraCapture({
  fps: session.targetFps,
  quality: session.jpegQuality,
  maxEdge: 960,
  // 唯一抓帧点：抓帧定时器产出后直接投递给发送逻辑，避免每帧 drawImage 两次
  onFrame: (base64) => {
    sendCapturedFrame(base64)
  },
  // 只有「通道就绪 + 上一帧已确认 + 页面在前台」才值得做缩放编码
  shouldCapture: () =>
    typeof document === 'undefined'
      ? false
      : !document.hidden && socketReady.value && !pendingFrame.value,
  onError: (message) => {
    notifyWarning(message)
  },
  onStarted: (settings) => {
    cameraBaseWidth.value = settings.width ?? 0
    cameraBaseHeight.value = settings.height ?? 0
  },
  onStopped: () => {
    session.resetLiveState()
  }
})

const {
  stateLabel: socketLabel,
  stateTone: socketTone,
  isReady: socketReady,
  retryCount: socketRetryCount,
  lastError: socketLastError,
  busy: socketBusy
} = socket

const {
  videoRef: cameraVideoRef,
  active: cameraActive,
  starting: cameraStartingRaw,
  supported: cameraSupported,
  error: cameraError,
  actualFps: cameraActualFps,
  frameSize: cameraFrameSize
} = camera

const cameraStarting = computed(() => cameraStartingRaw.value || (cameraActive.value && !socketReady.value))

const cameraHint = computed(() => {
  if (socketBusy.value) {
    return '后端实时通道已被占用（单实例设计：同时只允许 1 路流），请关闭其它检测页面后重试'
  }
  if (socketLabel.value === '重连中' || socketRetryCount.value > 0) {
    return `连接中断，正在重连（第 ${socketRetryCount.value} 次）…`
  }
  if (socketLastError.value && !socketReady.value) return socketLastError.value
  return ''
})

let elapsedTimer: number | null = null
let paramTimer: number | null = null

/**
 * 发送一帧已经编码好的 JPEG（由 useCameraCapture 的抓帧定时器产出）。
 * 这里不再调用 grabFrame：抓帧只在 composable 的 tick 里发生一次。
 */
function sendCapturedFrame(base64: string): void {
  if (!cameraActive.value || !socketReady.value) return
  if (pendingFrame.value) return
  if (typeof document !== 'undefined' && document.hidden) return
  const size = cameraFrameSize.value
  if (size) {
    cameraBaseWidth.value = size.width
    cameraBaseHeight.value = size.height
  }
  const seq = sentFrames.value + 1
  if (!socket.sendFrame(base64, seq)) return
  sentFrames.value = seq
  pendingFrame.value = true
  armFrameWatchdog()
}

/** 摄像头运行期间维护「已运行秒数」；帧发送由抓帧回调驱动，不再单独起发送循环 */
function startSendLoop(): void {
  stopSendLoop()
  if (typeof window === 'undefined') return
  elapsedTimer = window.setInterval(() => {
    cameraElapsed.value += 1
  }, 1000)
}

/** 停止运行秒数计时并复位在途帧（停摄像头/关通道/卸载时调用） */
function stopSendLoop(): void {
  if (elapsedTimer !== null) {
    window.clearInterval(elapsedTimer)
    elapsedTimer = null
  }
  resetPendingFrame()
}

async function startCamera(): Promise<void> {
  cameraRequested.value = true
  session.resetLiveState()
  sentFrames.value = 0
  cameraElapsed.value = 0
  resetPendingFrame()
  session.switchMode('camera')
  if (!socket.isActive.value) socket.open()
  const started = await camera.start()
  if (!started) {
    // 授权被拒/被取消：不要留下一条空转的实时通道。
    // 若另一次 start 正在授权中（连点），不能替它关掉刚开的通道。
    if (socket.isActive.value && !cameraActive.value && !cameraStartingRaw.value) socket.close()
    return
  }
  const size = cameraFrameSize.value
  if (size) {
    cameraBaseWidth.value = size.width
    cameraBaseHeight.value = size.height
  }
  startSendLoop()
  notifyInfo('摄像头已开启，画面正通过实时通道检测')
}

function stopCamera(): void {
  cameraRequested.value = false
  stopSendLoop()
  // 无条件调用：stop() 幂等，且能作废「授权仍在途」的那次 start()
  void camera.stop()
  if (socket.isActive.value) socket.close()
  session.resetLiveState()
}

function onCameraToggle(): void {
  if (cameraActive.value || socket.isActive.value) stopCamera()
  else void startCamera()
}

/* ------------------------------ 参数联动 ------------------------------ */

watch(
  () => [session.conf, session.iou] as const,
  ([conf, iou]) => {
    if (!socketReady.value) return
    if (paramTimer !== null) window.clearTimeout(paramTimer)
    paramTimer = window.setTimeout(() => {
      paramTimer = null
      socket.updateParams(conf, iou)
    }, 220)
  }
)

watch(
  () => session.targetFps,
  (fps) => {
    // 抓帧节奏由 composable 的定时器负责，这里只同步目标帧率
    camera.setFps(fps)
  }
)

watch(
  () => session.jpegQuality,
  (quality) => camera.setQuality(quality)
)

function resetParams(): void {
  session.setConf(0.25)
  session.setIou(0.45)
  session.setStride(2)
  session.setTargetFps(10)
}

function onQualityChange(value: number): void {
  session.jpegQuality = Math.min(0.95, Math.max(0.3, value))
}

/* ------------------------------ 选中联动 ------------------------------ */

function onCanvasSelect(key: string | null): void {
  session.selectRow(key)
}

function onCanvasHover(key: string | null): void {
  session.hoverRow(key)
}

function onTableSelect(row: DetectionRow | null): void {
  session.selectRow(row ? row.key : null)
}

function onTableHover(row: DetectionRow | null): void {
  session.hoverRow(row ? row.key : null)
}

const selectedRow = computed(() => session.rowDetectionsOf(session.selectedRowKey))

/* 防治建议：检测结果旁边直接查知识库，不依赖任何外部模型。 */
const adviceOpen = ref(false)
const speciesList = ref<SpeciesOut[]>([])
const selectedSpecies = computed(() => {
  const row = selectedRow.value
  if (!row) return null
  return speciesList.value.find((item) => item.class_id === row.classId) ?? null
})

async function loadSpeciesAdvice(): Promise<void> {
  try {
    speciesList.value = await listSpecies()
  } catch {
    speciesList.value = []
  }
}

/** 「画面最高分」—— 取**当前这一帧**，不是整个批次（批次口径在表格表头已给出）。 */
const maxScore = computed<number | null>(() => {
  const rows = session.activeFrameRows
  if (rows.length === 0) return null
  return rows.reduce((acc, row) => Math.max(acc, row.score), 0)
})

/**
 * 当前画面的输入质量（图像 / 批量逐张）。
 * 摄像头实时流没有整帧质量对象：它每帧都不同，提示会闪，
 * 所以实时流只靠表格里的单目标"目标过小/存疑"徽标。
 */
const activeQuality = computed(() => {
  if (session.mode === 'image') return session.imageResult?.quality ?? null
  if (session.mode === 'batch') return session.activeBatchItem?.quality ?? null
  return null
})

/** 检出框覆盖度（叶片场景=病斑覆盖度，虫口场景=目标占画面比例） */
const activeCoverage = computed(() => {
  if (session.mode === 'image') return session.imageResult ?? null
  if (session.mode === 'batch') return session.activeBatchItem ?? null
  return null
})

/** Pi 上门户上传也会走设备上报队列；中心机永远为 false。 */
const forwardedToCenter = computed(
  () => session.mode === 'image' && session.imageResult?.forwarded === true
)

/** 画布上方状态条：有覆盖度、上报标记或任务跳转时才显示，避免空出一行 */
const showStageMeta = computed(
  () =>
    activeCoverage.value?.coverage !== undefined ||
    forwardedToCenter.value ||
    session.currentTaskId !== null
)

/* ------------------------------ 批量导航 ------------------------------ */

const batchItems = computed<BatchItemOut[]>(() => session.batchResult?.items ?? [])
const batchFailed = computed<BatchItemOut[]>(() =>
  batchItems.value.filter((item) => item.error !== null && item.error !== undefined)
)
const batchForwarded = computed(() => batchItems.value.filter((item) => item.forwarded).length)

function stepBatch(delta: number): void {
  session.stepBatch(delta)
}

function goBatchIndex(index: number): void {
  session.selectBatchIndex(index)
}

const batchFailureHint = computed(() =>
  batchFailed.value.length === 0
    ? ''
    : `${batchFailed.value.length} 张图像处理失败，可切换查看或稍后重试`
)

function failureText(error: string | null): string {
  return error && error.length > 0 ? error : '未知错误'
}

/* ------------------------------ 结果汇总 ------------------------------ */

const currentModelName = computed(() => models.currentName)

const detectError = computed(() => ({ message: session.errorMessage }))

function clearDetectError(): void {
  session.errorMessage = null
}

async function goHistory(): Promise<void> {
  await router.push({ name: 'history', query: { task: String(session.currentTaskId ?? '') } })
}

/* ------------------------------ 生命周期 ------------------------------ */

/**
 * 页面隐藏时 useCameraCapture 已暂停抓帧；回到前台时把可能残留的「在途帧」清掉，
 * 让下一帧立刻能发出去（后台定时器会被浏览器节流，不清会白等一个确认超时）。
 */
function onVisibilityChange(): void {
  resetPendingFrame()
}

onMounted(() => {
  void models.loadRegistry()
  void ensureCount()
  void loadSpeciesAdvice()
  document.addEventListener('visibilitychange', onVisibilityChange)
  // 树莓派永远不进摄像头/视频：模式栏已经不给入口，这里再兜一次（比如旧链接带 mode）
  if (IS_EDGE || session.mode === 'camera') session.switchMode('image')
})

onBeforeUnmount(() => {
  stopCamera()
  stopSendLoop()
  if (paramTimer !== null) {
    window.clearTimeout(paramTimer)
    paramTimer = null
  }
  document.removeEventListener('visibilitychange', onVisibilityChange)
  ui.setLiveSocketState('idle')
  session.dispose()
})

watch(
  () => socketReady.value,
  (ready) => {
    // 通道就绪状态变化时，在途帧的归属已失效，统一复位（含重连成功）
    resetPendingFrame()
    if (ready) socket.updateParams(session.conf, session.iou)
  }
)

watch(
  () => session.mode,
  (mode) => {
    if (mode !== 'camera') stopCamera()
  }
)
</script>

<template>
  <div class="detect">
    <input
      ref="imageInput"
      class="detect__input"
      type="file"
      accept="image/*"
      aria-label="选择图片文件"
      @change="onImagePicked"
    >
    <input
      ref="folderInput"
      class="detect__input"
      type="file"
      accept="image/*"
      multiple
      webkitdirectory
      directory
      aria-label="选择图像文件夹"
      @change="onFolderPicked"
    >
    <input
      ref="batchInput"
      class="detect__input"
      type="file"
      accept="image/*"
      multiple
      aria-label="选择多张图像"
      @change="onFolderPicked"
    >
    <input
      ref="videoInput"
      class="detect__input"
      type="file"
      accept="video/*"
      aria-label="选择视频文件"
      @change="onVideoPicked"
    >

    <aside class="detect__left">
      <!-- 树莓派：盒子上插着的摄像头，点一下拍一张，不做实时预览 -->
      <PiCapturePanel v-if="IS_EDGE" />

      <ModeBar
        :model-value="session.mode"
        :disabled="session.isRunning"
        :camera-supported="cameraSupported"
        :edge-mode="IS_EDGE"
        @update:model-value="onModeChange"
        @pick-image="openImagePicker"
        @pick-folder="openFolderPicker"
        @pick-video="openVideoPicker"
        @camera="onCameraRequested"
      />

      <ParamPanel
        :conf="session.conf"
        :iou="session.iou"
        :stride="session.stride"
        :target-fps="session.targetFps"
        :show-stride="session.mode === 'video'"
        :show-fps="session.mode === 'camera'"
        :live-connected="socketReady"
        :disabled="session.isRunning"
        @update:conf="session.setConf"
        @update:iou="session.setIou"
        @update:stride="session.setStride"
        @update:target-fps="session.setTargetFps"
        @reset="resetParams"
      />

    </aside>

    <section class="detect__center">
      <header v-if="showStageMeta" class="detect__stage">
        <span class="detect__stage-meta">
          <span
            v-if="activeCoverage && activeCoverage.coverage !== undefined"
            class="detect__stage-coverage num"
            :class="`is-${activeCoverage.coverage_level}`"
            title="检出框面积占画面比例"
          >
            {{ ((activeCoverage.coverage ?? 0) * 100).toFixed(1) }}%
          </span>
          <ElTag v-if="forwardedToCenter" size="small" effect="plain" type="success">
            已上报
          </ElTag>
          <ElButton
            v-if="session.currentTaskId !== null"
            text
            size="small"
            aria-label="在历史记录中查看该任务"
            @click="goHistory"
          >
            {{ formatTaskNo(session.currentTaskId) }} 详情 →
          </ElButton>
        </span>
      </header>
      <ElProgress
        v-if="session.isRunning"
        class="detect__progress"
        :percentage="Math.round(session.progress * 100)"
        :stroke-width="4"
        :show-text="false"
      />
      <p v-if="session.progressLabel" class="detect__progress-label">
        {{ session.progressLabel }}
      </p>

      <ElAlert
        v-if="activeQuality?.warning"
        class="detect__alert"
        :title="activeQuality.warning"
        type="warning"
        :closable="false"
        show-icon
      />

      <DetectionCanvas
        v-if="session.mode === 'image' || session.mode === 'batch'"
        :image-url="session.previewUrl"
        :rows="session.activeFrameRows"
        :hovered-key="session.hoveredRowKey"
        :selected-key="session.selectedRowKey"
        :frame-label="session.activeFrameLabel"
        :loading="session.isRunning"
        :empty-title="session.mode === 'batch' ? '尚未选择图像文件夹' : '尚未选择检测图片'"
        :empty-hint="session.mode === 'batch' ? '选择文件夹后一次性上传，批量识别害虫与病害' : '选择一张田间图像，开始识别害虫与病害'"
        empty-action-text="选择图像"
        @select="onCanvasSelect"
        @hover="onCanvasHover"
        @empty-action="openImagePicker"
      />

      <DetectionCanvas
        v-else-if="session.mode === 'camera'"
        image-url=""
        overlay-only
        :base-width="cameraBaseWidth"
        :base-height="cameraBaseHeight"
        :rows="session.liveRows"
        :hovered-key="session.hoveredRowKey"
        :selected-key="session.selectedRowKey"
        :frame-label="session.liveFrameLabel || '摄像头实时画面'"
        empty-title="摄像头尚未开启"
        empty-hint="开启后由浏览器请求摄像头权限"
        empty-action-text="开启摄像头"
        @select="onCanvasSelect"
        @hover="onCanvasHover"
        @empty-action="onCameraToggle"
      >
        <template #base>
          <video
            ref="cameraVideoRef"
            class="detect__video"
            :class="{ 'is-hidden': !cameraActive }"
            playsinline
            muted
            aria-label="摄像头实时预览"
          />
        </template>
      </DetectionCanvas>

      <VideoStage
        v-else-if="!IS_EDGE"
        :result-video-url="session.videoTask?.result_video_path ?? ''"
        :source-video-url="session.videoSourceObjectUrl ?? ''"
        :task-id="session.videoAccepted?.task_id ?? null"
        :source-name="session.videoAccepted?.source_name ?? ''"
        :status="session.videoTask?.status ?? (session.videoAccepted ? 'running' : 'idle')"
        :progress="session.progress"
        :progress-label="session.progressLabel"
        :total-frames="session.videoAccepted?.total_frames ?? 0"
        :processed-frames="session.videoTask?.frame_count ?? 0"
        :total-objects="session.videoTask?.total_objects ?? 0"
        :unique-objects="session.videoTask?.unique_objects ?? 0"
        :duration-ms="session.videoTask?.duration_ms ?? null"
        :error="session.videoTask?.error ?? session.errorMessage"
        :task="session.videoTask"
        @pick-video="openVideoPicker"
      />

      <div
        v-if="session.mode === 'batch' && batchItems.length > 0"
        class="detect__batchbar ip-panel"
      >
        <div class="detect__batchbar-left">
          <ElButton
            size="small"
            :disabled="session.batchIndex === 0"
            aria-label="上一张图像"
            @click="stepBatch(-1)"
          >
            上一张
          </ElButton>
          <ElButton
            size="small"
            :disabled="session.batchIndex >= batchItems.length - 1"
            aria-label="下一张图像"
            @click="stepBatch(1)"
          >
            下一张
          </ElButton>
          <span class="num detect__batchbar-index">
            {{ session.batchIndex + 1 }} / {{ batchItems.length }}
          </span>
          <span
            class="detect__batchbar-name ip-truncate"
            :title="session.activeBatchItem?.filename ?? ''"
          >
            {{ session.activeBatchItem?.filename ?? '—' }}
          </span>
          <span v-if="batchForwarded > 0" class="num detect__batchbar-forwarded">
            已上报 {{ batchForwarded }} 张
          </span>
        </div>
        <ElSelect
          :model-value="session.batchIndex"
          size="small"
          class="detect__batchbar-select"
          placeholder="跳转到图像"
          aria-label="跳转到指定图像"
          @update:model-value="goBatchIndex"
        >
          <ElOption
            v-for="(item, index) in batchItems"
            :key="`${index}-${item.filename}`"
            :label="`${index + 1}. ${item.filename}${item.error ? '（失败）' : ''}`"
            :value="index"
          />
        </ElSelect>
      </div>

      <ElAlert
        v-if="batchFailureHint"
        class="detect__alert"
        :title="batchFailureHint"
        type="warning"
        :closable="false"
        show-icon
      >
        <ul class="detect__fail-list">
          <li v-for="item in batchFailed" :key="item.filename">
            <span class="ip-truncate">{{ item.filename }}</span>
            <span class="detect__fail-reason">{{ failureText(item.error) }}</span>
          </li>
        </ul>
      </ElAlert>

      <DetectionTable
        v-if="session.mode !== 'video'"
        :rows="session.activeRows"
        :selected-key="session.selectedRowKey"
        :hovered-key="session.hoveredRowKey"
        :loading="session.isRunning"
        :show-frame-column="session.mode !== 'image'"
        :height="232"
        :max-score="maxScore"
        :empty-text="session.mode === 'camera' ? '画面内没有检出目标' : '没有检测到目标'"
        @select="onTableSelect"
        @hover="onTableHover"
      />
    </section>

    <aside
      class="detect__right"
      :class="{ 'detect__right--open': rightDrawerOpen }"
    >
      <CameraPanel
        v-if="!IS_EDGE && session.mode === 'camera'"
        :capturing="cameraActive"
        :starting="cameraStarting"
        :supported="cameraSupported"
        :error="cameraError"
        :socket-label="socketLabel"
        :socket-tone="socketTone"
        :actual-fps="cameraActualFps"
        :sent-frames="sentFrames"
        :dropped-hint="cameraHint"
        :unique-objects="session.liveUniqueObjects"
        :total-objects="session.liveCumulativeObjects"
        :active-tracks="session.liveActiveTracks"
        :elapsed-seconds="cameraElapsed || session.liveElapsedSeconds"
        :target-fps="session.targetFps"
        :quality="session.jpegQuality"
        :selected-model-name="currentModelName"
        @start="startCamera"
        @stop="stopCamera"
        @update:target-fps="session.setTargetFps"
        @update:quality="onQualityChange"
      />

      <RealtimeStats
        :frame-counts="session.activeCounts"
        :total-objects="session.totalObjects"
        :unique-objects="session.uniqueObjects"
        :inference-ms="session.inferenceMs"
        :frame-total="session.frameTotal"
        :frame-index="session.liveFrameIndex"
        :active-tracks="session.liveActiveTracks"
        :elapsed-seconds="session.liveElapsedSeconds"
        :loading="session.isRunning"
        :live="session.mode === 'camera'"
        :mode="session.mode"
      />

      <section v-if="selectedRow" class="detect__picked ip-panel" aria-label="选中目标详情">
        <header class="detect__picked-head">
          <h2 class="ip-section-title">选中目标</h2>
          <div class="detect__picked-actions">
            <ElButton text size="small" aria-label="查看防治建议" @click="adviceOpen = true">
              防治建议
            </ElButton>
            <ElButton text size="small" aria-label="取消选中目标" @click="session.selectRow(null)">
              取消
            </ElButton>
          </div>
        </header>
        <dl class="detect__meta-list">
          <div>
            <dt>中文名</dt>
            <dd>{{ selectedRow.zhName }}</dd>
          </div>
          <div>
            <dt>置信度</dt>
            <dd class="num">{{ selectedRow.score.toFixed(3) }}</dd>
          </div>
          <div>
            <dt>识别可靠性</dt>
            <dd :class="{ 'is-warn': selectedRow.tooSmall || selectedRow.uncertain }">
              {{
                selectedRow.tooSmall
                  ? '目标过小，类别不可信'
                  : selectedRow.uncertain
                    ? '存疑，请人工复核'
                    : '正常'
              }}
            </dd>
          </div>
          <div>
            <dt>边界框</dt>
            <dd class="num">{{ selectedRow.bbox.map((value) => value.toFixed(0)).join(', ') }}</dd>
          </div>
          <div>
            <dt>轨迹 ID</dt>
            <dd class="num">
              {{ selectedRow.trackId === null ? '—' : `#${selectedRow.trackId}` }}
            </dd>
          </div>
          <div>
            <dt>画面</dt>
            <dd class="ip-truncate" :title="selectedRow.frameLabel">{{ selectedRow.frameLabel }}</dd>
          </div>
        </dl>
      </section>
    </aside>

    <!-- 抽屉开合按钮：>1439px 由 CSS 隐藏，不影响宽屏布局 -->
    <ElTooltip
      :content="rightDrawerOpen ? '收起统计面板' : '展开统计面板'"
      placement="left"
    >
      <ElButton
        class="detect__drawer-toggle"
        type="primary"
        :aria-label="rightDrawerOpen ? '收起统计面板' : '展开统计面板'"
        @click="toggleRightDrawer"
      >
        {{ rightDrawerOpen ? '▶' : '◀' }}
      </ElButton>
    </ElTooltip>

    <ErrorBanner
      class="detect__banner"
      :message="detectError.message"
      title="检测失败"
      @close="clearDetectError"
    />
  </div>
  <SpeciesAdviceDrawer v-model="adviceOpen" :species="selectedSpecies" />

</template>

<style scoped lang="scss">
.detect {
  display: grid;
  grid-template-columns: 236px minmax(0, 1fr) 282px;
  gap: var(--ip-gap);
  padding: 16px 20px 20px;
  flex: 1 1 auto;
  min-height: 0;
  overflow: hidden;

  &__input {
    position: absolute;
    width: 1px;
    height: 1px;
    opacity: 0;
    pointer-events: none;
  }

  &__left,
  &__right {
    display: flex;
    flex-direction: column;
    gap: 14px;
    min-height: 0;
    overflow-y: auto;
  }

  &__center {
    display: flex;
    flex-direction: column;
    gap: 14px;
    min-height: 0;
    min-width: 0;
  }

  &__progress {
    flex: 0 0 auto;
  }

  &__progress-label {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-2);
  }

  &__video {
    width: 100%;
    height: 100%;
    object-fit: contain;
    background: #000;
  }

  &__video.is-hidden {
    visibility: hidden;
  }

  &__stage {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 10px;
    min-height: 22px;
    flex: 0 0 auto;
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }


  &__stage-meta {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    flex: 0 0 auto;
  }

  &__stage-coverage {
    padding: 1px 6px;
    border-radius: 999px;
    border: 1px solid var(--ip-border);
    color: var(--ip-text-2);

    &.is-high,
    &.is-medium {
      color: var(--ip-warn);
      border-color: var(--ip-warn);
    }

    &.is-low {
      color: var(--ip-text-3);
    }
  }

  &__meta-list {
    display: flex;
    flex-direction: column;
    gap: 5px;
    margin: 0;

    div {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 10px;
    }

    dt {
      flex: 0 0 auto;
      font-size: var(--ip-fs-xs);
      color: var(--ip-text-3);
    }

    dd {
      margin: 0;
      min-width: 0;
      font-size: var(--ip-fs-xs);
      color: var(--ip-text);
      text-align: right;

      &.is-warn {
        color: var(--ip-warn);
      }

      &.is-ok {
        color: var(--ip-primary-hover);
      }
    }
  }

  &__picked-actions {
    display: flex;
    gap: 4px;
  }

  &__batchbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 6px 10px;
    flex: 0 0 auto;
  }

  &__batchbar-left {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }

  &__batchbar-index {
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-2);
  }

  &__batchbar-name {
    max-width: 260px;
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__batchbar-forwarded {
    font-size: var(--ip-fs-xs);
    color: var(--ip-primary-hover);
  }

  &__batchbar-select {
    width: 220px;
    flex: 0 0 auto;
  }

  &__alert {
    flex: 0 0 auto;
  }

  &__fail-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin-top: 4px;

    li {
      display: flex;
      gap: 8px;
      font-size: var(--ip-fs-xs);
    }
  }

  &__fail-reason {
    color: var(--ip-warn);
  }

  &__picked {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 12px;
  }

  &__picked-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  &__banner {
    grid-column: 1 / -1;
  }
}

@media (max-width: 1439px) {
  .detect {
    grid-template-columns: 220px minmax(0, 1fr);
  }

  /* 1024–1440：右栏改成抽屉（浮动按钮开合，见 toggleRightDrawer） */
  .detect__right {
    position: fixed;
    right: 0;
    top: var(--ip-header-h);
    bottom: 0;
    width: 320px;
    z-index: 1500;
    padding: 10px;
    background: var(--ip-panel);
    border-left: 1px solid var(--ip-line);
    box-shadow: var(--ip-shadow-md);
    overflow-y: auto;
    transform: translateX(100%);
    transition: transform var(--ip-dur) var(--ip-ease);
  }

  .detect__right--open {
    transform: translateX(0);
  }

  /* 抽屉开合浮动按钮：只在抽屉宽度档显示 */
  .detect__drawer-toggle {
    position: fixed;
    right: 14px;
    bottom: 18px;
    z-index: 1501;
  }
}

@media (min-width: 1440px) {
  .detect__drawer-toggle {
    display: none;
  }
}

@media (max-width: 1023px) {
  .detect {
    grid-template-columns: 1fr;
    overflow-y: auto;
    padding: 10px;
  }

  .detect__right {
    position: static;
    width: auto;
    box-shadow: none;
    border: none;
    background: transparent;
    padding: 0;
  }
}

/* 窄屏：先收右栏，再叠成单列，保证画布不被挤成一条缝 */
@media (max-width: 1180px) {
  .detect {
    grid-template-columns: 220px minmax(0, 1fr);
  }
}
@media (max-width: 900px) {
  .detect {
    grid-template-columns: minmax(0, 1fr);
    padding: 14px;
    gap: 12px;
  }
}
</style>
