import type { RouteRecordRaw } from 'vue-router'

/**
 * 树莓派端路由表。
 *
 * 盒子上只有四件事可做：检测、切模型、看本机状态、改本地账号。
 * 历史/看板/告警/知识库/我的设备都在主机上 —— 这些页面**不会被打进 edge 包**，
 * 所以哪怕在地址栏手敲 `/dashboard`，拿到的也是重定向回检测台。
 */
export const edgeRoutes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: { public: true, titleKey: 'page.login' }
  },
  {
    path: '/',
    component: () => import('@/layouts/AppLayout.vue'),
    children: [
      { path: '', redirect: '/detect' },
      {
        path: 'detect',
        name: 'detect',
        component: () => import('@/views/DetectView.vue'),
        meta: { titleKey: 'nav.detect.title', icon: 'Aim' }
      },
      {
        path: 'models',
        name: 'models',
        component: () => import('@/views/ModelsView.vue'),
        meta: { titleKey: 'page.modelsEdge', icon: 'Cpu' }
      },
      {
        path: 'device',
        name: 'device',
        component: () => import('@/views/DeviceStatusView.vue'),
        meta: { titleKey: 'nav.device.title', icon: 'Monitor' }
      },
      {
        path: 'settings',
        name: 'settings',
        component: () => import('@/views/SettingsView.vue'),
        meta: { titleKey: 'nav.settings.title', icon: 'Setting' }
      }
    ]
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/detect'
  }
]

export const activeRoutes: RouteRecordRaw[] = edgeRoutes

