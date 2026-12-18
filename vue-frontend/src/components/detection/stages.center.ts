/**
 * 主机端：摄像头与视频两个舞台组件。
 *
 * 由 `stages.active.ts` 按**运行期角色**（`IS_EDGE`，来自 /__role.js）选用。
 * 单一构建产物下两份实现都在同一个包里（并非构建期 alias 剔除了另一端）；
 * 树莓派端的路由不渲染这两个组件，所以它们的模板不会被挂载。
 */
export { default as CameraPanel } from './CameraPanel.vue'
export { default as VideoStage } from './VideoStage.vue'
