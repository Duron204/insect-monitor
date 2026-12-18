import { computed, ref } from 'vue'

/**
 * 图表配色：从 CSS 变量（设计令牌）读取；单一浅色主题下初始化时读一次。
 * 不引入任何 UI 库之外的依赖，也避免硬编码色值。
 */

// 与 tokens.scss 的浅色令牌一致：CSS 变量读不到时（SSR / 测试 / 首帧）的兜底值
const FALLBACK = {
  primary: '#1f6b4a',
  text: '#16201b',
  text2: '#4a5a51',
  text3: '#77857c',
  line: '#e2e8e1',
  panel: '#ffffff',
  warn: '#b9761a',
  info: '#2f6bb8',
  danger: '#c0392b',
  series: ['#1f6b4a', '#2b8fa3', '#b9761a', '#2f6bb8', '#7a4fb8', '#b24a63', '#2f8a80', '#7a8f2e']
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
