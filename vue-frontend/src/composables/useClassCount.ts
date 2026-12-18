import { ref } from 'vue'
import { health } from '@/api/system'

/**
 * 类别数共享状态（消除硬编码"15"）。
 *
 * 此前「15 类害虫档案 / 15 类虫害知识库」散落在三个组件里硬编码 ——
 * 一旦扩到 20 类，这三处会静默说谎。现在统一从后端 /api/health 的
 * supported_classes 派生；请求失败时返回 null，组件自行给出不带数字的兜底文案。
 *
 * 模块级单例：多个组件共用同一次请求与同一个 ref。
 *
 * 注意：端的差异由 `@/role` 的 `IS_EDGE`（运行期 /__role.js 注入的 `window.__EDGE__`）
 * 决定，不再从 `health.edge_mode` 推断 —— 同一份构建产物跑两端，启动时注入角色。
 */
const count = ref<number | null>(null)
let pending: Promise<void> | null = null

export function useClassCount() {
  async function ensureCount(): Promise<void> {
    if (count.value !== null || pending) return pending ?? Promise.resolve()
    pending = health()
      .then((data) => {
        const classes = data.supported_classes ?? []
        count.value = classes.length > 0 ? classes.length : data.class_count ?? null
      })
      .catch(() => {
        // 健康接口失败不致命：界面用兜底文案，不显示错误的数字
        count.value = null
      })
      .finally(() => {
        pending = null
      })
    return pending
  }

  return { count, ensureCount }
}
