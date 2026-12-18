import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { ElMessage } from 'element-plus'
import { detectionSocketUrl } from '@/api/detection'
import { getToken, handleUnauthorized } from '@/api/client'
import { errorText } from '@/utils'
import type {
  CountMap,
  Detection,
  DetectionSocketState,
  WsErrorMessage,
  WsFrameResultMessage,
  WsInboundMessage,
  WsParams,
  WsReadyMessage,
  WsTaskFinishedMessage
} from '@/types'

export interface FrameResultPayload {
  detections: Detection[]
  seq: number
  frameTotal: number
  frameByClass: CountMap
  totalObjects: number
  uniqueObjects: number
  uniqueByClass: CountMap
  activeTracks: number
  inferenceMs: number
  elapsedS: number
}

export interface DetectionSocketOptions {
  onReady?: (message: WsReadyMessage) => void
  onFrameResult?: (payload: FrameResultPayload) => void
  onTaskStarted?: (sessionId: number) => void
  onTaskFinished?: (message: WsTaskFinishedMessage) => void
  onParamsUpdated?: (params: WsParams) => void
  onModelChanged?: (detector: Record<string, unknown>) => void
  onError?: (message: WsErrorMessage) => void
  onStateChange?: (state: DetectionSocketState) => void
}

const BACKOFF_BASE_MS = 1000
const BACKOFF_MAX_MS = 10000
const HEARTBEAT_MS = 20000
const MAX_RECONNECT_ATTEMPTS = 5
const CLOSE_REASON_REPLACED = 'replaced by newer connection'

function payloadText(payload: unknown): string | null {
  if (typeof payload === 'string') return payload
  if (payload && typeof payload === 'object' && 'data' in payload) {
    const data = (payload as { data?: unknown }).data
    if (typeof data === 'string') return data
  }
  return null
}

/**
 * 摄像头实时检测的 WebSocket 通道。
 * - 同源推导地址，不硬编码端口
 * - 连上后第一条消息固定为 {"type":"auth","token":...}
 * - 任意时刻最多只保留一条连接：重连/重开前先摘除旧连接，避免新旧双开
 * - 断线指数退避重连 1s → 2s → 4s → 8s → 10s，最多 5 次，之后提示并停下
 */
export function useDetectionSocket(options: DetectionSocketOptions = {}) {
  const socket = shallowRef<WebSocket | null>(null)
  const state = ref<DetectionSocketState>('idle')
  const retryCount = ref(0)
  const lastError = ref<string | null>(null)
  const nextRetryInMs = ref(0)
  const readyMessage = ref<WsReadyMessage | null>(null)
  const busy = ref(false)

  let heartbeatTimer: number | null = null
  let reconnectTimer: number | null = null
  let countdownTimer: number | null = null
  let manuallyClosed = false

  const isReady = computed(() => state.value === 'ready')
  const isActive = computed(
    () =>
      state.value === 'open' ||
      state.value === 'ready' ||
      state.value === 'connecting' ||
      state.value === 'reconnecting'
  )

  const stateLabel = computed(() => {
    switch (state.value) {
      case 'idle':
        return '未连接'
      case 'connecting':
        return '连接中'
      case 'open':
        return '握手中'
      case 'ready':
        return '已连接'
      case 'reconnecting':
        return nextRetryInMs.value > 0 ? `重连中 ${Math.ceil(nextRetryInMs.value / 1000)}s` : '重连中'
      case 'closed':
        return '已断开'
      case 'error':
        return '连接异常'
      default:
        return '未知'
    }
  })

  const stateTone = computed<'ok' | 'warn' | 'err' | 'off'>(() => {
    switch (state.value) {
      case 'ready':
        return 'ok'
      case 'connecting':
      case 'open':
      case 'reconnecting':
        return 'warn'
      case 'error':
        return 'err'
      default:
        return 'off'
    }
  })

  function setState(next: DetectionSocketState): void {
    state.value = next
    options.onStateChange?.(next)
  }

  function clearTimers(): void {
    if (heartbeatTimer !== null) {
      window.clearInterval(heartbeatTimer)
      heartbeatTimer = null
    }
    if (reconnectTimer !== null) {
      window.clearTimeout(reconnectTimer)
      reconnectTimer = null
    }
    if (countdownTimer !== null) {
      window.clearInterval(countdownTimer)
      countdownTimer = null
    }
    nextRetryInMs.value = 0
  }

  /**
   * 摘掉一条 socket 的全部回调并关掉它。
   * 关键点：旧引用的 onclose 若还挂着，会把新连接的 socket.value 置空、
   * 再排一次重连（新旧双开 → 丢帧/串帧）。所以必须先摘回调再丢弃引用。
   */
  function detachSocket(target: WebSocket | null, sendStop: boolean, reason: string): void {
    if (!target) return
    target.onopen = null
    target.onmessage = null
    target.onerror = null
    target.onclose = null
    if (sendStop && target.readyState === WebSocket.OPEN) {
      try {
        target.send(JSON.stringify({ type: 'stop' }))
      } catch {
        /* 旧链路已坏，停止指令发不出去也无所谓 */
      }
    }
    if (target.readyState === WebSocket.OPEN || target.readyState === WebSocket.CONNECTING) {
      try {
        target.close(1000, reason)
      } catch {
        /* 关闭失败不影响本地状态，引用随后会被丢弃 */
      }
    }
  }

  function rawSend(payload: Record<string, unknown>): boolean {
    const current = socket.value
    if (!current || current.readyState !== WebSocket.OPEN) return false
    try {
      current.send(JSON.stringify(payload))
      return true
    } catch (err) {
      lastError.value = errorText(err)
      return false
    }
  }

  function startHeartbeat(): void {
    if (heartbeatTimer !== null) window.clearInterval(heartbeatTimer)
    heartbeatTimer = window.setInterval(() => {
      if (!rawSend({ type: 'ping' })) {
        // 心跳发不出去说明链路已经坏了，主动关闭以触发重连
        const current = socket.value
        if (current && current.readyState === WebSocket.OPEN) {
          current.close(4000, 'heartbeat failed')
        }
      }
    }, HEARTBEAT_MS)
  }

  function scheduleReconnect(): void {
    if (manuallyClosed) return
    // 已经排了重连就不再叠加：否则多个 timer 各开一条连接
    if (reconnectTimer !== null) return
    if (retryCount.value >= MAX_RECONNECT_ATTEMPTS) {
      setState('closed')
      lastError.value = `重连 ${MAX_RECONNECT_ATTEMPTS} 次后仍未成功，请检查后端服务`
      ElMessage({ type: 'error', message: lastError.value, duration: 4200, showClose: true })
      return
    }
    const delay = Math.min(BACKOFF_MAX_MS, BACKOFF_BASE_MS * 2 ** retryCount.value)
    retryCount.value += 1
    setState('reconnecting')
    nextRetryInMs.value = delay
    if (countdownTimer !== null) window.clearInterval(countdownTimer)
    countdownTimer = window.setInterval(() => {
      nextRetryInMs.value = Math.max(0, nextRetryInMs.value - 1000)
      if (nextRetryInMs.value === 0 && countdownTimer !== null) {
        window.clearInterval(countdownTimer)
        countdownTimer = null
      }
    }, 1000)
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null
      nextRetryInMs.value = 0
      connect()
    }, delay)
  }

  function handleMessage(payload: unknown): void {
    const text = payloadText(payload)
    if (text === null) return
    let message: WsInboundMessage | null = null
    try {
      message = JSON.parse(text) as WsInboundMessage
    } catch {
      return
    }
    if (!message || typeof message.type !== 'string') return

    switch (message.type) {
      case 'ready': {
        readyMessage.value = message
        busy.value = false
        retryCount.value = 0
        lastError.value = null
        setState('ready')
        startHeartbeat()
        options.onReady?.(message)
        break
      }
      case 'task_started': {
        options.onTaskStarted?.(message.session_id)
        break
      }
      case 'frame_result': {
        const result = message as WsFrameResultMessage
        options.onFrameResult?.({
          detections: result.detections ?? [],
          seq: result.seq ?? 0,
          frameTotal: result.frame_total ?? 0,
          frameByClass: result.frame_by_class ?? {},
          totalObjects: result.total_objects ?? 0,
          uniqueObjects: result.unique_objects ?? 0,
          uniqueByClass: result.unique_by_class ?? {},
          activeTracks: result.active_tracks ?? 0,
          inferenceMs: result.inference_ms ?? 0,
          elapsedS: result.elapsed_s ?? 0
        })
        break
      }
      case 'params_updated': {
        options.onParamsUpdated?.(message.params)
        break
      }
      case 'model_changed': {
        options.onModelChanged?.(message.detector ?? {})
        break
      }
      case 'task_finished': {
        options.onTaskFinished?.(message)
        break
      }
      case 'pong':
        break
      case 'error': {
        const errorMessage = message
        lastError.value = errorMessage.message || errorMessage.code
        if (errorMessage.code === 'busy') {
          busy.value = true
          manuallyClosed = true
          ElMessage({
            type: 'warning',
            message: '后端实时通道正被占用（单实例设计：同时只允许 1 路流），请稍后重试',
            duration: 5000,
            showClose: true
          })
        } else if (errorMessage.code === 'unauthorized' || errorMessage.code === 'auth_required') {
          manuallyClosed = true
          ElMessage({
            type: 'error',
            message: '实时检测鉴权失败，请重新登录',
            duration: 4200,
            showClose: true
          })
        } else if (errorMessage.code === 'model_not_loaded') {
          ElMessage({
            type: 'warning',
            message: '后端模型尚未加载，请先在「模型管理」中选择一个模型',
            duration: 4200,
            showClose: true
          })
        } else if (errorMessage.code === 'bad_frame') {
          ElMessage({ type: 'warning', message: '有一帧图像编码异常，已跳过', duration: 2600 })
        }
        options.onError?.(errorMessage)
        break
      }
      default:
        break
    }
  }

  /** 对外入口：开一次新会话前先清掉上一轮的重连计数 */
  function open(): void {
    retryCount.value = 0
    connect()
  }

  /** 建立一条新连接；旧连接、旧定时器、旧回调先全部摘掉，保证单连接 */
  function connect(): void {
    if (typeof WebSocket === 'undefined') return
    manuallyClosed = false
    clearTimers()
    detachSocket(socket.value, true, CLOSE_REASON_REPLACED)
    socket.value = null

    const token = getToken()
    if (!token) {
      setState('error')
      lastError.value = '缺少登录凭证，无法建立实时通道'
      return
    }

    setState(retryCount.value > 0 ? 'reconnecting' : 'connecting')

    let ws: WebSocket
    try {
      ws = new WebSocket(detectionSocketUrl())
    } catch (err) {
      lastError.value = errorText(err)
      scheduleReconnect()
      return
    }

    socket.value = ws

    ws.onopen = () => {
      // 只处理「当前这条」连接：旧连接的回调已在 detachSocket 里摘除
      if (socket.value !== ws) return
      setState('open')
      // 第一条消息必须是 auth，否则服务端会直接关闭
      rawSend({ type: 'auth', token })
    }

    ws.onmessage = (event: MessageEvent) => {
      if (socket.value !== ws) return
      handleMessage(event)
    }

    ws.onerror = () => {
      if (socket.value !== ws) return
      lastError.value = '实时通道发生错误'
    }

    ws.onclose = (event: CloseEvent) => {
      if (socket.value !== ws) return
      if (heartbeatTimer !== null) {
        window.clearInterval(heartbeatTimer)
        heartbeatTimer = null
      }
      socket.value = null
      if (manuallyClosed) {
        setState('closed')
        return
      }
      if (event.code === 4401 || event.code === 4403) {
        manuallyClosed = true
        setState('error')
        lastError.value = '实时通道鉴权失败（401/403）'
        // WebSocket 的 4401 不经过 axios 拦截器，必须在这里清登录态，
        // 否则页面会停在“已登录但实时通道一直报错”的状态。
        handleUnauthorized()
        return
      }
      scheduleReconnect()
    }
  }

  function close(userInitiated = true): void {
    manuallyClosed = true
    clearTimers()
    const current = socket.value
    socket.value = null
    // 先置空引用再摘回调/关连接：即使 onclose 被同步触发，也会被引用比较挡掉
    detachSocket(current, true, userInitiated ? 'client closing' : 'unmount')
    setState('closed')
  }

  function sendFrame(base64Jpeg: string, seq: number): boolean {
    return rawSend({ type: 'frame', image: base64Jpeg, seq })
  }

  function updateParams(conf: number, iou: number): boolean {
    return rawSend({ type: 'update_params', conf, iou })
  }

  function selectModel(id: number): boolean {
    return rawSend({ type: 'select_model', id })
  }

  function stopStream(): boolean {
    return rawSend({ type: 'stop' })
  }

  onBeforeUnmount(() => {
    close(false)
  })

  return {
    state,
    stateLabel,
    stateTone,
    isReady,
    isActive,
    readyMessage,
    retryCount,
    lastError,
    nextRetryInMs,
    busy,
    open,
    close,
    sendFrame,
    updateParams,
    selectModel,
    stopStream
  }
}
