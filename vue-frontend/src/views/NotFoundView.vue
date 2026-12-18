<script setup lang="ts">
import { useRouter } from 'vue-router'
import { ElButton } from 'element-plus'

const router = useRouter()

function goHome(): void {
  void router.replace({ name: 'detect' })
}
</script>

<template>
  <div class="not-found">
    <div class="not-found__panel">
      <p class="not-found__code num">404</p>
      <h1 class="not-found__title">页面不存在</h1>
      <p class="not-found__hint">
        该地址没有对应的页面。可用页面见左侧导航：检测台 / 历史记录 / 统计看板 / 告警中心 /
        模型管理 / 知识库 / 系统设置。
      </p>
      <div class="not-found__actions">
        <ElButton type="primary" size="small" aria-label="返回检测台" @click="goHome">
          返回检测台
        </ElButton>
        <ElButton size="small" text aria-label="返回上一页" @click="router.back()">
          返回上一页
        </ElButton>
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
.not-found {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  padding: 24px;
  background:
    radial-gradient(52% 46% at 8% 6%, rgba(27, 189, 124, 0.14) 0%, transparent 65%),
    radial-gradient(42% 42% at 96% 96%, rgba(240, 160, 32, 0.1) 0%, transparent 68%),
    linear-gradient(135deg, #f1fbf5 0%, #e9f7f0 48%, #f7fbf9 100%);

  &__panel {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
    max-width: 440px;
    padding: 44px 36px;
    text-align: center;
    background: var(--ip-panel);
    border: 1px solid var(--ip-line);
    border-radius: 24px;
    box-shadow:
      0 30px 70px -34px rgba(15, 70, 48, 0.3),
      0 8px 24px -16px rgba(15, 70, 48, 0.12);
  }

  &__code {
    font-size: 72px;
    font-weight: 800;
    line-height: 1;
    letter-spacing: -0.04em;
    background: var(--ip-primary-grad);
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
  }

  &__title {
    font-size: 20px;
    font-weight: 750;
    color: var(--ip-text);
  }

  &__hint {
    font-size: var(--ip-fs-sm);
    line-height: 1.7;
    color: var(--ip-text-2);
  }

  &__actions {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 14px;
  }
}</style>
