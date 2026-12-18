import type { AndroidBridgeApi } from '@/types/android'

function bridge(): AndroidBridgeApi | undefined {
  if (typeof window === 'undefined') return undefined
  return window.AndroidBridge
}

/** 在安卓壳里时把当前会话交给原生层（用于后台/锁屏告警）；浏览器里是空操作。 */
export function handSessionToApp(token: string, username: string): void {
  bridge()?.setSession(window.location.origin, token, username)
}

export function clearSessionInApp(): void {
  bridge()?.clearSession()
}

export function isAndroidApp(): boolean {
  return bridge() !== undefined
}

/** 把图片保存到手机相册/下载目录；返回 false 表示当前不在 App 里，调用方走浏览器逻辑。 */
export function saveImageToApp(url: string): boolean {
  const api = bridge()
  if (!api || typeof api.saveImage !== 'function') return false
  api.saveImage(url)
  return true
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('读取报告文件失败'))
    reader.onload = () => {
      const result = String(reader.result ?? '')
      const comma = result.indexOf(',')
      resolve(comma >= 0 ? result.slice(comma + 1) : result)
    }
    reader.readAsDataURL(blob)
  })
}

/** 把报告文件交给安卓原生层落盘；返回 false 表示当前不在 App 里。 */
export async function saveFileToApp(filename: string, mime: string, blob: Blob): Promise<boolean> {
  const api = bridge()
  if (!api || typeof api.saveFile !== 'function') return false
  const base64 = await blobToBase64(blob)
  api.saveFile(filename, mime, base64)
  return true
}
