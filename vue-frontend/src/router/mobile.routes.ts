import type { RouteRecordRaw } from 'vue-router'

/**
 * 手机端页面组，挂在 `/m` 前缀下。
 *
 * 与桌面端共用同一套后端与登录态（JWT 存在同一个 localStorage 键里），
 * 只额外多一条：登录成功后把"服务器地址 + 令牌"交给安卓壳
 *（`window.AndroidBridge.setSession`），壳里的前台服务靠它去轮询告警。
 */
export const mobileRoutes: RouteRecordRaw[] = [
  { path: '/m', redirect: '/m/alerts' },
  {
    path: '/m/login',
    name: 'm-login',
    component: () => import('@/views/mobile/MobileLoginView.vue'),
    meta: { public: true, titleKey: 'page.login' }
  },
  {
    path: '/m/alerts',
    name: 'm-alerts',
    component: () => import('@/views/mobile/MobileAlertsView.vue'),
    meta: { titleKey: 'page.mobileAlerts' }
  },
  {
    path: '/m/alerts/:id',
    name: 'm-alert-detail',
    component: () => import('@/views/mobile/MobileAlertDetailView.vue'),
    meta: { titleKey: 'page.mobileAlertDetail' }
  },
  {
    path: '/m/records',
    name: 'm-records',
    component: () => import('@/views/mobile/MobileRecordsView.vue'),
    meta: { titleKey: 'page.mobileRecords' }
  },
  {
    path: '/m/records/:id',
    name: 'm-record-detail',
    component: () => import('@/views/mobile/MobileRecordDetailView.vue'),
    meta: { titleKey: 'page.mobileRecordDetail' }
  },
  {
    path: '/m/me',
    name: 'm-me',
    component: () => import('@/views/mobile/MobileMeView.vue'),
    meta: { titleKey: 'page.mobileMe' }
  }
]
