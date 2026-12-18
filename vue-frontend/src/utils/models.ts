import type { ModelOut } from '@/types'

export interface ModelGroup {
  scenario: string
  label: string
  items: ModelOut[]
}

const SCENARIO_LABELS: Record<string, string> = {
  insect: '害虫识别',
  corn_disease: '玉米病害识别'
}

const UNKNOWN_SCENARIO = ''
const UNKNOWN_LABEL = '未标注场景'

export function scenarioLabel(scenario: string | null | undefined): string {
  if (!scenario) return UNKNOWN_LABEL
  return SCENARIO_LABELS[scenario] ?? scenario
}

/**
 * 按场景分组：当前生效的场景排最前，其余按已知场景顺序，未标注场景垫底。
 *
 * 组内顺序保持后端 `ranked()` 给出的精度排序，不在这里重排。
 */
export function groupModels(items: ModelOut[], active: string): ModelGroup[] {
  const known = Object.keys(SCENARIO_LABELS)
  const order = [
    active,
    ...known.filter((scenario) => scenario !== active),
    UNKNOWN_SCENARIO
  ].filter((scenario, index, all) => all.indexOf(scenario) === index)

  const buckets = new Map<string, ModelOut[]>()
  for (const model of items) {
    const key = model.scenario ?? UNKNOWN_SCENARIO
    const bucket = buckets.get(key)
    if (bucket) bucket.push(model)
    else buckets.set(key, [model])
  }

  const groups: ModelGroup[] = []
  for (const scenario of order) {
    const bucket = buckets.get(scenario)
    if (!bucket || bucket.length === 0) continue
    groups.push({ scenario, label: scenarioLabel(scenario), items: bucket })
  }
  // 后端将来新增了场景但前端还没有标签：仍要展示，不能丢模型
  for (const [scenario, bucket] of buckets) {
    if (order.includes(scenario)) continue
    groups.push({ scenario, label: scenarioLabel(scenario), items: bucket })
  }
  return groups
}
