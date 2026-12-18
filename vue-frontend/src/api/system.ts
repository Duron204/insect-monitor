import { get } from './client'
import type { HealthOut, HostStatusOut } from '@/types'

/* ---------------------------- 系统健康 ---------------------------- */

export function health(): Promise<HealthOut> {
  return get<HealthOut>('/health')
}

/**
 * 主机健康（「设备状态」页）。
 *
 * 与 `health()` 的区别：那个报的是**推理后端/模型**状态且不鉴权（登录页要用），
 * 这个报的是**运行后端的这台机器自己**（现场＝树莓派）的温度/降频/磁盘/内存，
 * 因此需要鉴权。
 */
export function hostStatus(): Promise<HostStatusOut> {
  return get<HostStatusOut>('/system/host')
}

