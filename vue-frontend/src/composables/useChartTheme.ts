import { computed, ref } from 'vue'

/**
 * 图表配色：从 CSS 变量（设计令牌）读取；单一浅色主题下初始化时读一次。
 * 不引入任何 UI 库之外的依赖，也避免硬编码色值。
 */

// 与 tokens.scss 的浅色令牌一致：CSS 变量读不到时（SSR / 测试 / 首帧）的兜底值
const FALLBACK = {
  primary: '#0f955f',
  text: '#10261b',
  text2: '#3f594b',
  text3: '#6f8779',
  line: '#e2ece6',
  panel: '#ffffff',
  warn: '#d47a0c',
  info: '#2f7cf6',
  danger: '#e5484d',
  series: ['#0f955f', '#0ea5b7', '#f0a020', '#3b82f6', '#8b5cf6', '#ef5a6f', '#65a30d', '#64748b']
}

export interface ChartPalette {
  primary: string
  text: string
  text2: string
  text3: string
  line: string
  panel: string
  warn: string
  info: string
  danger: string
  series: string[]
}

function readVar(name: string, fallback: string): string {
  if (typeof document === 'undefined') return fallback
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return value.length > 0 ? value : fallback
}

export function useChartTheme() {
  const palette = ref<ChartPalette>(buildPalette())

  function buildPalette(): ChartPalette {
    return {
      primary: readVar('--ip-primary', FALLBACK.primary),
      text: readVar('--ip-text', FALLBACK.text),
      text2: readVar('--ip-text-2', FALLBACK.text2),
      text3: readVar('--ip-text-3', FALLBACK.text3),
      line: readVar('--ip-line', FALLBACK.line),
      panel: readVar('--ip-panel', FALLBACK.panel),
      warn: readVar('--ip-warn', FALLBACK.warn),
      info: readVar('--ip-info', FALLBACK.info),
      danger: readVar('--ip-danger', FALLBACK.danger),
      // 色板全部走 --ip-chart-* 令牌
      series: [1, 2, 3, 4, 5, 6, 7, 8].map((i) =>
        readVar(`--ip-chart-${i}`, FALLBACK.series[i - 1] ?? FALLBACK.primary)
      )
    }
  }

  function refresh(): void {
    palette.value = buildPalette()
  }

  const seriesColor = computed(() => palette.value.series)

  function colorAt(index: number): string {
    const list = palette.value.series
    if (list.length === 0) return FALLBACK.primary
    const safe = ((index % list.length) + list.length) % list.length
    return list[safe] ?? FALLBACK.primary
  }

  return { palette, refresh, seriesColor, colorAt }
}
