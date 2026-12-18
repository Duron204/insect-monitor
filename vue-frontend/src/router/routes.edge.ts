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
    meta: { public: true, title: '登录' }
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
        meta: { title: '检测台', icon: 'Aim' }
      },
      {
        path: 'models',
        name: 'models',
        component: () => import('@/views/ModelsView.vue'),
        meta: { title: '模型切换', icon: 'Cpu' }
      },
      {
        path: 'device',
        name: 'device',
        component: () => import('@/views/DeviceStatusView.vue'),
        meta: { title: '设备状态', icon: 'Monitor' }
      },
      {
        path: 'settings',
        name: 'settings',
        component: () => import('@/views/SettingsView.vue'),
        meta: { title: '设置', icon: 'Setting' }
      }
    ]
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/detect'
  }
]

export const activeRoutes: RouteRecordRaw[] = edgeRoutes

