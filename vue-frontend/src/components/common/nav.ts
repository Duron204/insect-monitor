import type { AppRole } from '@/role'

export interface NavItem {
  name: string
  title: string
  /** 与 `AppSidebar.vue` 里内联 SVG 的匹配键一致 */
  icon: string
  hint: string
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
    title: '检测台',
    icon: 'Aim',
    hint: '单图 / 批量 / 视频 / 摄像头',
    roles: ['center', 'edge']
  },
  {
    name: 'history',
    title: '历史记录',
    icon: 'Files',
    hint: '任务列表与报告导出',
    roles: ['center']
  },
  {
    name: 'dashboard',
    title: '统计看板',
    icon: 'DataLine',
    hint: '类别分布与趋势',
    roles: ['center']
  },
  {
    name: 'alerts',
    title: '告警中心',
    icon: 'Bell',
    hint: '阈值告警与确认',
    roles: ['center']
  },
  {
    name: 'models',
    title: '模型管理',
    icon: 'Cpu',
    hint: '注册表与切换',
    roles: ['center', 'edge']
  },
  {
    name: 'species',
    title: '知识库',
    icon: 'Notebook',
    hint: '识别对象档案',
    roles: ['center']
  },
  // 与下面那条「设备状态」成对：一个是田里的盒子，一个是跑后端这台机器
  {
    name: 'devices',
    title: '我的设备',
    icon: 'Devices',
    hint: '绑定树莓派 · 实时画面 · 检测结果',
    roles: ['center']
  },
  {
    name: 'audit',
    title: '审计日志',
    icon: 'Document',
    hint: '操作留痕 · 哈希链校验',
    roles: ['center']
  },
  {
    name: 'device',
    title: '设备状态',
    icon: 'Monitor',
    hint: '本机温度与最近抓拍',
    roles: ['edge']
  },
  {
    name: 'settings',
    title: '设置',
    icon: 'Setting',
    hint: '账号与后端信息',
    roles: ['edge']
  }
]

export function navItemsFor(role: AppRole): NavItem[] {
  return NAV_ITEMS.filter((item) => item.roles.includes(role))
}
