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
        path: 'history',
        name: 'history',
        component: () => import('@/views/HistoryView.vue'),
        meta: { title: '历史记录', icon: 'Files' }
      },
      {
        path: 'dashboard',
        name: 'dashboard',
        component: () => import('@/views/DashboardView.vue'),
        meta: { title: '统计看板', icon: 'DataLine' }
      },
      {
        path: 'alerts',
        name: 'alerts',
        component: () => import('@/views/AlertsView.vue'),
        meta: { title: '告警中心', icon: 'Bell' }
      },
      {
        path: 'models',
        name: 'models',
        component: () => import('@/views/ModelsView.vue'),
        meta: { title: '模型管理', icon: 'Cpu' }
      },
      {
        path: 'species',
        name: 'species',
        component: () => import('@/views/SpeciesView.vue'),
        meta: { title: '知识库', icon: 'Notebook' }
      },
      {
        // 挂在账号下的树莓派（田里的盒子）。注意 `device` 这个 path 已被
        // 「设备状态」占着，所以这里用复数 —— 两者含义完全不同。
        path: 'devices',
        name: 'devices',
        component: () => import('@/views/DevicesView.vue'),
        meta: { title: '我的设备', icon: 'Devices' }
      },
      {
        // 审计日志：登录/删任务/导出报告/绑定设备都会记一条，哈希链可当场校验。
        // 演示时故意改库里一条记录，刷新这一页会立刻显示「链已断」。
        path: 'audit',
        name: 'audit',
        component: () => import('@/views/AuditView.vue'),
        meta: { title: '审计日志', icon: 'Document' }
      },
      {
        // 从列表点进来的详情页，**不进侧栏**（侧栏高亮靠 route.name）
        path: 'devices/:id',
        name: 'device-detail',
        component: () => import('@/views/DeviceDetailView.vue'),
        meta: { title: '设备详情', icon: 'Devices' }
      }
    ]
  },
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    component: () => import('@/views/NotFoundView.vue'),
    meta: { public: true, title: '页面不存在' }
  }
]

export const activeRoutes: RouteRecordRaw[] = centerRoutes

