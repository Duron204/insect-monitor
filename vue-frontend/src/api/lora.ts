import { get } from './client'

/** LoRa 链路健康：中心侧最近一帧的状态（P1 起由 lora_detections 汇总）。 */
export interface LoraLinkOut {
  /** config.yaml 的 lora.enabled：未启用时面板只显示未启用提示，不展示历史累计 */
  enabled: boolean
  /** lora.token 是否已配置：启用但没配 token 时投递会被拒绝（503） */
  token_configured: boolean
  total: number
  last_seq: number | null
  last_at: string | null
  last_rssi: number | null
  last_snr: number | null
  server_time: string
}

export const getLink = (): Promise<LoraLinkOut> => get<LoraLinkOut>('/lora/link')
