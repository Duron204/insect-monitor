/**
 * 树莓派端：没有摄像头/视频舞台。
 *
 * 与 `stages.center.ts` 由 `stages.active.ts` 按运行期角色二选一（单一构建产物，
 * 不是构建期别名）。导出空组件，模板里原有的 `<CameraPanel>`、`<VideoStage>`
 * 不用改；真实实现虽在同一包内，但树莓派端的路由不会渲染它们。
 */
import { defineComponent } from 'vue'

const Noop = defineComponent({ name: 'NoopStage', render: () => null })

export const CameraPanel = Noop
export const VideoStage = Noop
