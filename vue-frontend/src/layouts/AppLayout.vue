<script setup lang="ts">
/**
 * 应用外壳：左侧固定导航 + 顶栏 + 内容区。
 *
 * 这里原先还有一整套手机端适配（底部导航、紧凑模式、断点监听）。
 * 按"只在电脑上使用"的要求已全部移除：窄屏适配代码不再需要，
 * 少一套并行导航也少一处会与实际界面不同步的地方。
 */
import { RouterView } from 'vue-router'
import AppHeader from '@/components/common/AppHeader.vue'
import AppSidebar from '@/components/common/AppSidebar.vue'
</script>

<template>
  <div class="app-layout">
    <AppSidebar />

    <div class="app-layout__main">
      <AppHeader />
      <main class="app-layout__content">
        <!-- 路由切换的进场/退场：淡入 + 8px 位移，out-in 避免新旧页面同时在
             flex 容器里撑高。动画令牌走 tokens.scss，reduced-motion 时由
             base.scss 的全局规则归零。 -->
        <!-- 包一层 div 是有原因的：Transition 的 out-in 要等旧页面「离开」
             结束才插入新页面，而离开钩子只在子节点是**单个元素**时才触发。
             DetectView 这类页面有多个根节点（主体 + 抽屉），直接放 <component>
             会让 Transition 认为"非元素根、无法动画"，离开永远不结束，
             于是每次点导航都只剩侧栏和顶栏、主区空白（刷新才会好，因为首次
             渲染不走过渡）。包成元素根后无论页面有几个根都能正常切换。 -->
        <RouterView v-slot="{ Component, route }">
          <Transition name="page" mode="out-in">
            <div :key="route.path" class="app-layout__page">
              <component :is="Component" />
            </div>
          </Transition>
        </RouterView>
      </main>
    </div>
  </div>
</template>

<style scoped lang="scss">
.app-layout {
  display: flex;
  height: 100vh;
  height: 100dvh;
  overflow: hidden;
  background: var(--ip-bg);

  &__main {
    display: flex;
    flex-direction: column;
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
  }

  &__content {
    flex: 1 1 auto;
    min-height: 0;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    /* 雾绿画布 + 极淡的柔光渐变：纯白卡片浮在其上更有层次 */
    background-color: var(--ip-bg);
    background-image:
      radial-gradient(60% 42% at 100% 0%, rgba(15, 149, 95, 0.07) 0%, transparent 70%),
      radial-gradient(46% 36% at 0% 100%, rgba(14, 165, 183, 0.05) 0%, transparent 70%);
    background-attachment: fixed;
  }

  /* 路由页面的元素根：撑满内容区；页面自己决定内部滚动（例如历史记录列表） */
  &__page {
    display: flex;
    flex-direction: column;
    flex: 1 1 auto;
    min-height: 0;
    overflow: hidden;
  }
}

/* 路由过渡：进入从下方 8px 淡入，离开向上 6px 淡出 —— 方向感与"前进"一致 */
.page-enter-active,
.page-leave-active {
  transition:
    opacity var(--ip-dur) var(--ip-ease),
    transform var(--ip-dur) var(--ip-ease);
}

.page-enter-from {
  opacity: 0;
  transform: translateY(8px);
}

.page-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}</style>

