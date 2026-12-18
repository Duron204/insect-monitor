/**
 * 安卓壳注入的 JS 桥（只有装在安卓 App 里才存在；手机浏览器里是 undefined）。
 * 用可选链调用，网页端不需要关心。
 */
export interface AndroidBridgeApi {
  /** 登录成功后把服务器地址与令牌交给壳，壳据此启动后台告警轮询 */
  setSession: (baseUrl: string, token: string, username: string) => void
  /** 退出登录时通知壳停掉后台轮询 */
  clearSession: () => void
  getBaseUrl: () => string
  openSettings: () => void
  toast: (message: string) => void
  /** 保存一张图片到系统相册/下载（安卓 WebView 不处理 a[target=_blank]） */
  saveImage: (url: string) => void
  /** 保存任意文件到系统下载目录（安卓 WebView 不处理 blob 下载） */
  saveFile: (filename: string, mime: string, base64: string) => void
}

declare global {
  interface Window {
    AndroidBridge?: AndroidBridgeApi
  }
}

export {}
