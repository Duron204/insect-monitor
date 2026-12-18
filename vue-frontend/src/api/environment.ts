import { get } from './client'

/** 一条环境采样（与后端 EnvironmentOut 对齐，时间为 naive UTC ISO 串）。 */
export interface EnvironmentRecordOut {
  id: number
  device_id: number | null
  temperature: number
  humidity: number
  pressure: number | null
  source: string
  recorded_at: string
}

export const getSeries = (
  hours = 24,
  deviceId?: number,
  limit = 300,
): Promise<EnvironmentRecordOut[]> =>
  get<EnvironmentRecordOut[]>('/environment', {
    hours,
    limit,
    ...(deviceId ? { device_id: deviceId } : {}),
  })
