/**
 * 树莓派端：没有摄像头/视频舞台。
 *
 * 与 `stages.center.ts` 二选一（见 `vite.config.ts` 的 `stages.active` 别名）。
 * 两个都导出空组件，模板里原有的 `<CameraPanel>`、`<VideoStage>` 不用改，
 * 但真实实现不会被打进树莓派包。
 */
import { defineComponent } from 'vue'

const Noop = defineComponent({ name: 'NoopStage', render: () => null })

export const CameraPanel = Noop
export const VideoStage = Noop
