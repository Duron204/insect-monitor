import type { RouteRecordRaw } from 'vue-router'

/**
 * 主机端路由表。
 *
 * 主机是"看数据的地方"：检测台、历史、看板、告警、知识库、模型、我的设备。
 * 没有「设备状态」（那是盒子本机的运行状态，`/device`）也没有「系统设置」——
 * 账号/主题从顶栏用户菜单进，推理状态在模型管理页顶部。
 */
export const centerRoutes: RouteRecordRaw[] = [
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
        path: 'history',
        name: 'history',
        component: () => import('@/views/HistoryView.vue'),
        meta: { titleKey: 'nav.history.title', icon: 'Files' }
      },
      {
        path: 'dashboard',
        name: 'dashboard',
        component: () => import('@/views/DashboardView.vue'),
        meta: { titleKey: 'nav.dashboard.title', icon: 'DataLine' }
      },
      {
        path: 'alerts',
        name: 'alerts',
        component: () => import('@/views/AlertsView.vue'),
        meta: { titleKey: 'nav.alerts.title', icon: 'Bell' }
      },
      {
        path: 'models',
        name: 'models',
        component: () => import('@/views/ModelsView.vue'),
        meta: { titleKey: 'nav.models.title', icon: 'Cpu' }
      },
      {
        path: 'species',
        name: 'species',
        component: () => import('@/views/SpeciesView.vue'),
        meta: { titleKey: 'nav.species.title', icon: 'Notebook' }
      },
      {
        // 挂在账号下的树莓派（田里的盒子）。注意 `device` 这个 path 已被
        // 「设备状态」占着，所以这里用复数 —— 两者含义完全不同。
        path: 'devices',
        name: 'devices',
        component: () => import('@/views/DevicesView.vue'),
        meta: { titleKey: 'nav.devices.title', icon: 'Devices' }
      },
      {
        // 从列表点进来的详情页，**不进侧栏**（侧栏高亮靠 route.name）
        path: 'devices/:id',
        name: 'device-detail',
        component: () => import('@/views/DeviceDetailView.vue'),
        meta: { titleKey: 'page.deviceDetail', icon: 'Devices' }
      }
    ]
  },
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    component: () => import('@/views/NotFoundView.vue'),
    meta: { public: true, titleKey: 'page.notFound' }
  }
]

export const activeRoutes: RouteRecordRaw[] = centerRoutes

