import { get } from './client'

/** LoRa 链路健康：中心侧最近一帧的状态（P1 起由 lora_detections 汇总）。 */
export interface LoraLinkOut {
  total: number
  last_seq: number | null
  last_at: string | null
  last_rssi: number | null
  last_snr: number | null
  server_time: string
}

export const getLink = (): Promise<LoraLinkOut> => get<LoraLinkOut>('/lora/link')
