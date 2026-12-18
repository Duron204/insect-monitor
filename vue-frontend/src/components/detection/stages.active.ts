/**
 * 运行期按角色选择舞台组件（单一构建产物）。
 *
 * 两份实现都会打进包，但树莓派端不访问主机路由，主机舞台的 chunk 不会被下载；
 * 主机端也不会用到 edge 的空组件。角色由后端 `/__role.js` 注入的
 * `window.__EDGE__` 决定，见 `src/role.ts`。
 */
import * as center from './stages.center'
import * as edge from './stages.edge'
import { IS_EDGE } from '@/role'

const active = IS_EDGE ? edge : center

export const CameraPanel = active.CameraPanel
export const VideoStage = active.VideoStage
