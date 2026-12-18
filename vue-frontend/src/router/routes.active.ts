import type { RouteRecordRaw } from 'vue-router'
import { centerRoutes } from './routes.center'
import { edgeRoutes } from './routes.edge'
import { IS_EDGE } from '@/role'

/**
 * 当前运行期使用的路由表（单一构建产物）。
 *
 * 角色由后端 `/__role.js` 注入的 `window.__EDGE__` 决定（见 `@/role`），
 * 中心端与边缘端共用同一份构建产物，不再按 `--mode edge` 分别打包。
 */
export const activeRoutes: RouteRecordRaw[] = IS_EDGE ? edgeRoutes : centerRoutes
