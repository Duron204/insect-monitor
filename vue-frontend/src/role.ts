/**
 * 运行期角色（单一构建产物）。
 *
 * 以前用 `vite build --mode edge` 打两份包（dist / dist-edge），维护成本翻倍。
 * 现在只打一份：后端在 edge_mode 下额外提供 `/__role.js`，把 `window.__EDGE__`
 * 置为 true，前端据此选择页面集合。`index.html` 里那行 script 必须在入口之前执行。
 */
export type AppRole = 'center' | 'edge'

declare global {
  interface Window {
    __EDGE__?: boolean
  }
}

export const APP_ROLE: AppRole = window.__EDGE__ === true ? 'edge' : 'center'

export const IS_EDGE = APP_ROLE === 'edge'
