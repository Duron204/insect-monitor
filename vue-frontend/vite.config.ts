import { fileURLToPath, URL } from 'node:url'

import { defineConfig, type PluginOption } from 'vite'
import vue from '@vitejs/plugin-vue'

/**
 * Element Plus 按需导入。
 *
 * 说明：这里用**可选加载**的方式引入 `unplugin-auto-import` / `unplugin-vue-components`。
 * - 两个依赖已写入 package.json；装好后会为模板里**未显式 import** 的组件做按需解析。
 * - 若某个依赖不可用（例如离线环境下 npm install 失败），这里会安静地跳过：
 *   本项目组件全都是在 `<script setup>` 里显式 import 的，不依赖这两个插件也能跑。
 *
 * 关于 `importStyle: 'css'`：
 * - 现有组件都是显式导入，resolver 不会介入，样式由 `src/main.ts` 按需 import；
 * - 保留 `'css'` 是给"以后在模板里裸写 `<el-xxx>` 且不 import"的场景兜底 ——
 *   那种情况下 resolver 会同时补组件与样式，不会出现"有组件没样式"。
 *
 * 图表已确认**不依赖 echarts**：`src/components/charts/*.vue` 全部是手写内联 SVG，
 * 因此 echarts / vue-echarts 缺失也不会影响看板渲染。
 */
async function elementPlusAutoImport(): Promise<PluginOption[]> {
  const plugins: PluginOption[] = []
  try {
    const { default: AutoImport } = await import('unplugin-auto-import/vite')
    const { default: Components } = await import('unplugin-vue-components/vite')
    const { ElementPlusResolver } = await import('unplugin-vue-components/resolvers')
    plugins.push(
      AutoImport({
        resolvers: [ElementPlusResolver({ importStyle: 'css' })],
        dts: false
      }),
      Components({
        // 样式按需：resolver 解析到的组件会连带注入其 style/css 依赖；
        // 显式 import 的组件不受影响，它们的样式在 src/main.ts 里统一引入。
        resolvers: [ElementPlusResolver({ importStyle: 'css' })],
        dts: false
      })
    )
  } catch {
    // 依赖未安装：本项目组件均已显式 import，功能不受影响
  }
  return plugins
}

export default defineConfig(async () => ({
  plugins: [vue(), ...(await elementPlusAutoImport())],
  // vue-i18n: Composition API only, so leave its legacy API out of the bundle
  define: {
    __VUE_I18N_LEGACY_API__: false
  },
  // 开发期把首屏与路由切换用到的重依赖一次预构建完：
  // 否则 Vite 会在"第一次打开某个页面"时才发现新依赖、重新优化并让那次
  // 动态 import 拿到 504，表现为整页白屏、刷新一下才好。
  optimizeDeps: {
    include: ['vue', 'vue-router', 'vue-i18n', 'pinia', 'axios', 'element-plus']
  },
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url))
    }
  },
  server: {
    // 显式绑定 IPv4：Vite 默认监听的 localhost 在 Windows 上可能只落在 ::1，
    // 导致按文档用 http://127.0.0.1:3000 访问时连不上（实测 curl 返回 000）。
    // 田间用手机访问时把这里改成 '0.0.0.0'。
    host: '127.0.0.1',
    port: 3000,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true
      },
      '/media': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true
      },
      '/ws': {
        target: 'ws://127.0.0.1:8000',
        changeOrigin: true,
        ws: true
      }
    }
  },
  build: {
    // 之前是 1500：那等于"永不告警"，chunk 变胖也没人知道。900 只比正常的大 chunk
    // 略高，一旦某个包意外被整包引入（典型是 element-plus / echarts）仍会提示。
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      output: {
        /**
         * 手动分包：把"很久才变一次"的第三方依赖单独成 chunk，
         * 业务代码改动只让小的业务 chunk 变 hash，长期缓存收益明显。
         * 返回 undefined 表示交给 Rollup 按默认规则处理（当前无 markdown 依赖，
         * 该分支只是预留：以后引入 marked / markdown-it 之类会自动单独成包）。
         */
        manualChunks(id: string): string | undefined {
          if (!id.includes('node_modules')) return undefined
          if (id.includes('element-plus') || id.includes('@element-plus')) {
            return 'vendor-element-plus'
          }
          if (/[\\/](vue|@vue|vue-router|pinia|vue-demi|vue-i18n|@intlify)[\\/]/.test(id)) {
            return 'vendor-vue'
          }
          if (/(marked|markdown-it|markdown|md-editor)/i.test(id)) {
            return 'vendor-markdown'
          }
          return undefined
        }
      }
    }
  }
}))
