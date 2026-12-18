/**
 * 主机端：摄像头与视频两个舞台组件。
 *
 * 这个名字带 `.active`，由 `vite.config.ts` 按构建 mode 别名到
 * `stages.center.ts`（主机）或 `stages.edge.ts`（树莓派）。树莓派构建里
 * 这个文件根本不会被解析，CameraPanel/VideoStage 的代码也就不会进包。
 */
export { default as CameraPanel } from './CameraPanel.vue'
export { default as VideoStage } from './VideoStage.vue'
