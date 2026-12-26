import type { MessageKey } from '@/i18n'
import type { AppRole } from '@/role'

export interface NavItem {
  name: string
  titleKey: MessageKey
  /** 与 `AppSidebar.vue` 里内联 SVG 的匹配键一致 */
  icon: string
  hintKey: MessageKey
  roles: AppRole[]
}

/**
 * 两端导航的唯一来源。
 *
 * `roles` 决定这一项出现在哪一端；页面本身是否打包由路由表决定
 * （`routes.center.ts` / `routes.edge.ts`），两者必须一起改。
 */
export const NAV_ITEMS: NavItem[] = [
  {
    name: 'detect',
    titleKey: 'nav.detect.title',
    icon: 'Aim',
    hintKey: 'nav.detect.hint',
    roles: ['center', 'edge']
  },
  {
    name: 'history',
    titleKey: 'nav.history.title',
    icon: 'Files',
    hintKey: 'nav.history.hint',
    roles: ['center']
  },
  {
    name: 'dashboard',
    titleKey: 'nav.dashboard.title',
    icon: 'DataLine',
    hintKey: 'nav.dashboard.hint',
    roles: ['center']
  },
  {
    name: 'alerts',
    titleKey: 'nav.alerts.title',
    icon: 'Bell',
    hintKey: 'nav.alerts.hint',
    roles: ['center']
  },
  {
    name: 'models',
    titleKey: 'nav.models.title',
    icon: 'Cpu',
    hintKey: 'nav.models.hint',
    roles: ['center', 'edge']
  },
  {
    name: 'species',
    titleKey: 'nav.species.title',
    icon: 'Notebook',
    hintKey: 'nav.species.hint',
    roles: ['center']
  },
  // 与下面那条「设备状态」成对：一个是田里的盒子，一个是跑后端这台机器
  {
    name: 'devices',
    titleKey: 'nav.devices.title',
    icon: 'Devices',
    hintKey: 'nav.devices.hint',
    roles: ['center']
  },
  {
    name: 'device',
    titleKey: 'nav.device.title',
    icon: 'Monitor',
    hintKey: 'nav.device.hint',
    roles: ['edge']
  },
  {
    name: 'settings',
    titleKey: 'nav.settings.title',
    icon: 'Setting',
    hintKey: 'nav.settings.hint',
    roles: ['edge']
  }
]

export function navItemsFor(role: AppRole): NavItem[] {
  return NAV_ITEMS.filter((item) => item.roles.includes(role))
}
