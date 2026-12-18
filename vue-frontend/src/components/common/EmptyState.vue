<script setup lang="ts">
withDefaults(
  defineProps<{
    description?: string
    hint?: string
    actionText?: string
    secondaryText?: string
    compact?: boolean
  }>(),
  {
    description: '暂无数据',
    hint: '',
    actionText: '',
    secondaryText: '',
    compact: false
  }
)

const emit = defineEmits<{
  (event: 'action'): void
  (event: 'secondary'): void
}>()
</script>

<template>
  <div class="empty-state" :class="{ 'empty-state--compact': compact }">
    <svg class="empty-state__mark" viewBox="0 0 48 40" aria-hidden="true">
      <path
        d="M4 30 L14 12 L24 26 L32 14 L44 30"
        fill="none"
        stroke="var(--ip-line-strong)"
        stroke-width="1.6"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
      <path d="M4 34 H44" stroke="var(--ip-line)" stroke-width="1.6" stroke-linecap="round" />
      <circle cx="34" cy="10" r="3" fill="none" stroke="var(--ip-line-strong)" stroke-width="1.4" />
    </svg>
    <p class="empty-state__title">{{ description }}</p>
    <p v-if="hint" class="empty-state__hint">{{ hint }}</p>
    <button
      v-if="actionText"
      class="empty-state__action"
      type="button"
      :aria-label="actionText"
      @click="emit('action')"
    >
      {{ actionText }}
    </button>
    <button
      v-if="secondaryText"
      class="empty-state__secondary"
      type="button"
      :aria-label="secondaryText"
      @click="emit('secondary')"
    >
      {{ secondaryText }}
    </button>
  </div>
</template>

<style scoped lang="scss">
.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 36px 18px;
  min-height: 260px;
  text-align: center;

  &--compact {
    min-height: 150px;
    padding: 16px 12px;
  }

  &__mark {
    width: 86px;
    height: 72px;
    padding: 16px 14px;
    box-sizing: content-box;
    border-radius: 28px;
    background: var(--ip-primary-weak);
    opacity: 1;
  }

  &__title {
    margin-top: 8px;
    font-size: 15px;
    font-weight: 650;
    color: var(--ip-text);
  }

  &__hint {
    margin-top: 2px;
    font-size: var(--ip-fs-sm);
    line-height: 1.6;
    color: var(--ip-text-3);
    max-width: 400px;
  }

  /* 主行动按钮用实心样式：空状态里它是唯一的下一步，弱化它等于让人停在原地 */
  &__action {
    margin-top: 14px;
    padding: 10px 24px;
    font-size: 14px;
    font-weight: 650;
    border-radius: 12px;
    border: 1px solid var(--ip-primary);
    background: var(--ip-primary-grad);
    color: var(--ip-text-inv);
    box-shadow: 0 10px 22px -10px var(--ip-primary-glow);
    cursor: pointer;
    transition: transform var(--ip-dur-fast) var(--ip-ease),
      box-shadow var(--ip-dur-fast) var(--ip-ease);

    &:hover {
      transform: translateY(-1px);
      box-shadow: 0 14px 26px -10px var(--ip-primary-glow);
    }
  }

  &__secondary {
    margin-top: 2px;
    padding: 4px 10px;
    border: 0;
    background: transparent;
    color: var(--ip-primary);
    font-size: var(--ip-fs-sm);
    font-weight: 600;
    cursor: pointer;

    &:hover {
      text-decoration: underline;
    }
  }
}</style>
