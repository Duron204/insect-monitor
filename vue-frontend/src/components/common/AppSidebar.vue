<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAlertsStore } from '@/stores/alerts'
import { useUiStore } from '@/stores/ui'
import { useClassCount } from '@/composables/useClassCount'
import { t } from '@/i18n'
import { APP_ROLE } from '@/role'
import { navItemsFor } from './nav'

const ui = useUiStore()
const alerts = useAlertsStore()
const route = useRoute()
const router = useRouter()

const activeName = computed(() => (typeof route.name === 'string' ? route.name : ''))

/* 类别数从后端派生（消除硬编码"15"，扩类后此处自动更新） */
const { count: classCount, ensureCount } = useClassCount()

// 两端各自的导航项由 roles 过滤得到；页面是否打包由路由表决定，见 nav.ts
const navItems = computed(() =>
  navItemsFor(APP_ROLE).map((item) => ({
    name: item.name,
    icon: item.icon,
    title: t(item.titleKey),
    hint:
      item.name === 'species' && classCount.value !== null
        ? t('nav.species.hintCount', { count: classCount.value })
        : t(item.hintKey)
  }))
)

onMounted(() => {
  void ensureCount()
})

function go(name: string): void {
  if (activeName.value === name) return
  void router.push({ name })
}
</script>

<template>
  <!-- 左侧图标+文字导航（原先窄屏会换成底部导航，已按"只在电脑上用"移除） -->
  <nav
    class="app-sidebar"
    :class="{ 'app-sidebar--collapsed': ui.sidebarCollapsed }"
    :aria-label="t('nav.label')"
  >
    <div class="app-sidebar__brand">
      <span class="app-sidebar__brand-mark" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="17" height="17">
        <path
          d="M12 21c0-5 1.5-9 6-12M12 21c0-5-1.5-9-6-12M12 21v-6"
          fill="none"
          stroke="currentColor"
          stroke-width="1.6"
          stroke-linecap="round"
        />
        <path
          d="M12 9c2.6 0 4.6-1.6 5.4-4.2C14.6 4 12.6 5.6 12 8.2M12 9C9.4 9 7.4 7.4 6.6 4.8 9.4 4 11.4 5.6 12 8.2"
          fill="none"
          stroke="currentColor"
          stroke-width="1.4"
          stroke-linecap="round"
        />
        </svg>
      </span>
      <span v-if="!ui.sidebarCollapsed" class="app-sidebar__brand-text">
        <strong>{{ t('app.shortTitle') }}</strong>
        <small>{{ t('app.tagline') }}</small>
      </span>
    </div>

    <ul class="app-sidebar__list">
      <li v-for="item in navItems" :key="item.name">
        <button
          class="app-sidebar__item"
          :class="{ 'is-active': activeName === item.name }"
          type="button"
          :aria-label="item.title"
          :aria-current="activeName === item.name ? 'page' : undefined"
          :title="ui.sidebarCollapsed ? `${item.title} · ${item.hint}` : item.hint"
          @click="go(item.name)"
        >
          <span class="app-sidebar__icon" aria-hidden="true">
            <svg v-if="item.icon === 'Aim'" viewBox="0 0 20 20" width="17" height="17">
              <circle cx="10" cy="10" r="6.4" fill="none" stroke="currentColor" stroke-width="1.5" />
              <circle cx="10" cy="10" r="1.6" fill="currentColor" />
              <path d="M10 1.6v3M10 15.4v3M1.6 10h3M15.4 10h3" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" />
            </svg>
            <svg v-else-if="item.icon === 'Files'" viewBox="0 0 20 20" width="17" height="17">
              <path
                d="M4 3.4h6.2L15 8.2V16.6H4z"
                fill="none"
                stroke="currentColor"
                stroke-width="1.5"
                stroke-linejoin="round"
              />
              <path d="M10 3.6V8.4h4.8M6.6 11.6h6.4M6.6 14h4.2" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" />
            </svg>
            <svg v-else-if="item.icon === 'DataLine'" viewBox="0 0 20 20" width="17" height="17">
              <path d="M3 16.4h14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" />
              <path
                d="M4.6 13.2 8 8.8l3 2.6 4.4-6"
                fill="none"
                stroke="currentColor"
                stroke-width="1.5"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
            </svg>
            <svg v-else-if="item.icon === 'Cpu'" viewBox="0 0 20 20" width="17" height="17">
              <rect x="5" y="5" width="10" height="10" rx="2" fill="none" stroke="currentColor" stroke-width="1.5" />
              <rect x="8.2" y="8.2" width="3.6" height="3.6" rx="1" fill="currentColor" />
              <path
                d="M8 2.4v2.2M12 2.4v2.2M8 15.4v2.2M12 15.4v2.2M2.4 8h2.2M2.4 12h2.2M15.4 8h2.2M15.4 12h2.2"
                stroke="currentColor"
                stroke-width="1.4"
                stroke-linecap="round"
              />
            </svg>
            <svg v-else-if="item.icon === 'Spark'" viewBox="0 0 20 20" width="17" height="17">
              <path
                d="M10 2.6l1.3 3.4 3.4 1.3-3.4 1.3L10 12l-1.3-3.4L5.3 7.3l3.4-1.3z"
                fill="none"
                stroke="currentColor"
                stroke-width="1.4"
                stroke-linejoin="round"
              />
              <path d="M14.6 12.4l.7 1.7 1.7.7-1.7.7-.7 1.7-.7-1.7-1.7-.7 1.7-.7z" fill="currentColor" opacity="0.7" />
            </svg>
            <svg v-else-if="item.icon === 'Notebook'" viewBox="0 0 20 20" width="17" height="17">
              <path
                d="M5 3.4h10v13.2H5z"
                fill="none"
                stroke="currentColor"
                stroke-width="1.5"
                stroke-linejoin="round"
              />
              <path d="M7.6 3.4v13.2M3.4 6.8h1.6M3.4 10h1.6M3.4 13.2h1.6" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" />
            </svg>
            <svg v-else-if="item.icon === 'Bell'" viewBox="0 0 20 20" width="17" height="17">
              <path
                d="M10 2.8a4.6 4.6 0 0 0-4.6 4.6v3.2L4 13.4h12l-1.4-2.8V7.4A4.6 4.6 0 0 0 10 2.8Z"
                fill="none"
                stroke="currentColor"
                stroke-width="1.5"
                stroke-linejoin="round"
              />
              <path d="M8 15.6a2 2 0 0 0 4 0" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" />
            </svg>
            <!-- 显示器 + 内部折线：这一页看的是"跑后端那台机器"的健康与产出 -->
            <svg v-else-if="item.icon === 'Monitor'" viewBox="0 0 20 20" width="17" height="17">
              <rect
                x="2.6"
                y="3.6"
                width="14.8"
                height="10"
                rx="1.4"
                fill="none"
                stroke="currentColor"
                stroke-width="1.5"
              />
              <path
                d="M5.6 10.4l2-2.6 1.8 2 1.6-2.4 1.4 1.6"
                fill="none"
                stroke="currentColor"
                stroke-width="1.3"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
              <path d="M8 16.4h4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" />
            </svg>
            <!-- 带天线的板子：这一页管的是**田里那台盒子**（自己拨号连上来的），
                 与上面那条「显示器」（跑后端这台机器）要在视觉上分得开 -->
            <svg v-else-if="item.icon === 'Devices'" viewBox="0 0 20 20" width="17" height="17">
              <path d="M10 6.2V3.4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" />
              <circle cx="10" cy="2.5" r="1.1" fill="currentColor" />
              <rect
                x="3"
                y="6.2"
                width="14"
                height="11"
                rx="1.8"
                fill="none"
                stroke="currentColor"
                stroke-width="1.5"
              />
              <rect
                x="7.6"
                y="9.6"
                width="4.8"
                height="4.2"
                rx="1"
                fill="none"
                stroke="currentColor"
                stroke-width="1.3"
              />
              <path
                d="M5.2 9.8v3.6M14.8 9.8v3.6"
                stroke="currentColor"
                stroke-width="1.3"
                stroke-linecap="round"
              />
            </svg>
            <svg v-else viewBox="0 0 20 20" width="17" height="17">
              <circle cx="10" cy="10" r="2.6" fill="none" stroke="currentColor" stroke-width="1.5" />
              <path
                d="M10 2.6v2.2M10 15.2v2.2M2.6 10h2.2M15.2 10h2.2M5 5l1.6 1.6M13.4 13.4 15 15M15 5l-1.6 1.6M6.6 13.4 5 15"
                stroke="currentColor"
                stroke-width="1.4"
                stroke-linecap="round"
              />
            </svg>
          </span>
          <span v-if="!ui.sidebarCollapsed" class="app-sidebar__text">
            <span class="app-sidebar__title">{{ item.title }}</span>
            <span class="app-sidebar__hint">{{ item.hint }}</span>
          </span>

          <!-- 未确认告警数：不给红点的话，告警页很容易被忘掉 -->
          <span
            v-if="item.name === 'alerts' && alerts.unacked > 0"
            class="app-sidebar__badge"
            :aria-label="t('nav.unackedAlerts', { count: alerts.unacked })"
          >
            {{ alerts.unacked > 99 ? '99+' : alerts.unacked }}
          </span>
        </button>
      </li>
    </ul>

    <!-- 原先此处固定显示 `v0.1.0` 与 `后端 127.0.0.1:8000`：
         版本号硬编码会与真实版本漂移，真实版本在顶栏状态提示里（取自 /api/health），
         后端地址在「系统设置」页已有。这里去掉，避免每页都挂着开发者信息。 -->
  </nav>
</template>

<style scoped lang="scss">
.app-sidebar {
  display: flex;
  flex-direction: column;
  width: var(--ip-sidebar-w);
  flex: 0 0 auto;
  background: var(--ip-panel);
  color: var(--ip-text);
  border-right: 1px solid var(--ip-line);
  transition: width var(--ip-dur) var(--ip-ease);
  overflow: hidden;

  &--collapsed {
    width: var(--ip-sidebar-w-collapsed);

    .app-sidebar__brand {
      justify-content: center;
      padding: 0;
    }

    .app-sidebar__item {
      justify-content: center;
      padding: 10px 0;
    }

    .app-sidebar__list {
      padding: 14px 10px;
    }
  }

  &__brand {
    display: flex;
    align-items: center;
    gap: 11px;
    height: var(--ip-header-h);
    padding: 0 18px;
    border-bottom: 1px solid var(--ip-line-soft);
    flex: 0 0 auto;
  }

  &__brand-mark {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 38px;
    height: 38px;
    flex: 0 0 auto;
    border-radius: 12px;
    color: #ffffff;
    background: var(--ip-primary-grad);
    border: none;
    box-shadow: 0 8px 18px -8px var(--ip-primary-glow);
  }

  &__brand-text {
    display: flex;
    flex-direction: column;
    line-height: 1.25;
    min-width: 0;

    strong {
      font-size: 13.5px;
      font-weight: 750;
      letter-spacing: 0.005em;
      color: var(--ip-text);
      white-space: nowrap;
    }

    small {
      margin-top: 3px;
      font-size: 11px;
      letter-spacing: 0.04em;
      color: var(--ip-text-3);
      white-space: nowrap;
    }
  }

  &__list {
    flex: 1 1 auto;
    padding: 16px 12px;
    overflow-y: auto;
    overflow-x: hidden;
  }

  &__item {
    position: relative;
    display: flex;
    align-items: center;
    gap: 11px;
    width: 100%;
    margin: 3px 0;
    padding: 9px 10px;
    background: transparent;
    border: none;
    border-radius: 12px;
    color: var(--ip-text-2);
    text-align: left;
    cursor: pointer;
    transition:
      background var(--ip-dur-fast) var(--ip-ease),
      color var(--ip-dur-fast) var(--ip-ease),
      box-shadow var(--ip-dur-fast) var(--ip-ease);

    &:hover {
      background: var(--ip-rail-hover);
      color: var(--ip-text);

      .app-sidebar__icon {
        background: var(--ip-panel-3);
        color: var(--ip-primary-hover);
      }
    }

    &.is-active {
      background: var(--ip-primary-weak);
      color: var(--ip-primary-hover);

      .app-sidebar__title {
        font-weight: 700;
      }

      .app-sidebar__icon {
        background: var(--ip-primary-grad);
        color: #ffffff;
        box-shadow: 0 6px 14px -6px var(--ip-primary-glow);
      }

      .app-sidebar__hint {
        color: var(--ip-primary-hover);
        opacity: 0.72;
      }
    }
  }

  &__icon {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 32px;
    height: 32px;
    flex: 0 0 auto;
    border-radius: 9px;
    background: transparent;
    color: var(--ip-text-3);
    transition:
      background var(--ip-dur-fast) var(--ip-ease),
      color var(--ip-dur-fast) var(--ip-ease),
      box-shadow var(--ip-dur-fast) var(--ip-ease);
  }

  &__text {
    display: flex;
    flex-direction: column;
    min-width: 0;
    line-height: 1.25;
  }

  &__title {
    font-size: 13.5px;
    font-weight: 550;
    letter-spacing: 0.005em;
    color: inherit;
  }

  &__hint {
    margin-top: 2px;
    font-size: 11px;
    letter-spacing: 0.01em;
    color: var(--ip-text-3);
    opacity: 0.9;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
}

/** 未确认告警数角标：收起侧栏时也显示 */
.app-sidebar__badge {
  flex: 0 0 auto;
  margin-left: auto;
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: 999px;
  background: linear-gradient(135deg, #ff7a85, #ef5a6f);
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
  line-height: 20px;
  text-align: center;
  box-shadow: 0 4px 10px -3px rgba(239, 90, 111, 0.55);
}

.app-sidebar--collapsed .app-sidebar__badge {
  position: absolute;
  top: 2px;
  right: 2px;
  margin-left: 0;
  min-width: 16px;
  height: 16px;
  line-height: 16px;
  padding: 0 4px;
  font-size: 10px;
}</style>
