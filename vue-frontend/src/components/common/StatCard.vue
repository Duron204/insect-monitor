<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    label: string
    value: number | string | null | undefined
    unit?: string
    hint?: string
    /** 强调数字（去重虫数用） */
    emphasis?: boolean
    tone?: 'default' | 'primary' | 'warn' | 'info'
    loading?: boolean
    digits?: number
  }>(),
  {
    unit: '',
    hint: '',
    emphasis: false,
    tone: 'default',
    loading: false,
    digits: 0
  }
)

const displayValue = computed(() => {
  const raw = props.value
  if (raw === null || raw === undefined || raw === '') return '—'
  if (typeof raw === 'number') {
    if (!Number.isFinite(raw)) return '—'
    return raw.toLocaleString('zh-CN', {
      minimumFractionDigits: props.digits,
      maximumFractionDigits: props.digits
    })
  }
  return raw
})
</script>

<template>
  <div class="stat-card" :class="[`stat-card--${tone}`, { 'stat-card--emphasis': emphasis }]">
    <p class="stat-card__label">{{ label }}</p>
    <div class="stat-card__value-row">
      <span v-if="loading" class="stat-card__skeleton" aria-hidden="true" />
      <span v-else class="stat-card__value num">{{ displayValue }}</span>
      <span v-if="unit && !loading" class="stat-card__unit">{{ unit }}</span>
    </div>
    <p v-if="hint" class="stat-card__hint">{{ hint }}</p>
  </div>
</template>

<style scoped lang="scss">
/* 指标卡：圆角白卡 + 大号数字；强调卡用主色渐变成为视觉焦点 */
.stat-card {
  position: relative;
  display: flex;
  flex-direction: column;
  justify-content: center;
  min-height: 116px;
  padding: 18px 20px;
  background: var(--ip-panel);
  border: 1px solid var(--ip-line);
  border-radius: var(--ip-radius-lg);
  box-shadow: var(--ip-shadow-card);
  overflow: hidden;
  transition:
    transform var(--ip-dur-fast) var(--ip-ease),
    box-shadow var(--ip-dur-fast) var(--ip-ease),
    border-color var(--ip-dur-fast) var(--ip-ease);

  &:hover {
    transform: translateY(-2px);
    border-color: var(--ip-primary-line);
    box-shadow: var(--ip-shadow-md);
  }

  &__label {
    font-size: 12.5px;
    font-weight: 500;
    letter-spacing: 0.01em;
    color: var(--ip-text-3);
  }

  &__value-row {
    display: flex;
    align-items: baseline;
    gap: 6px;
    margin-top: 8px;
    min-height: 38px;
  }

  &__value {
    font-family: var(--ip-font);
    font-variant-numeric: tabular-nums;
    font-size: 34px;
    line-height: 1.05;
    font-weight: 750;
    color: var(--ip-text);
    letter-spacing: -0.03em;
  }

  &__unit {
    font-size: 12.5px;
    color: var(--ip-text-3);
  }

  &__hint {
    margin-top: 6px;
    font-size: 12px;
    color: var(--ip-text-3);
  }

  &__skeleton {
    display: inline-block;
    width: 64px;
    height: 26px;
    border-radius: 8px;
    background: var(--ip-panel-3);
  }

  &--emphasis {
    border-color: transparent;
    background:
      radial-gradient(120% 90% at 100% 0%, rgba(255, 255, 255, 0.22) 0%, transparent 55%),
      var(--ip-primary-grad);
    box-shadow: 0 14px 30px -14px var(--ip-primary-glow);

    &::after {
      content: '';
      position: absolute;
      right: -30px;
      bottom: -46px;
      width: 140px;
      height: 140px;
      border-radius: 50%;
      border: 22px solid rgba(255, 255, 255, 0.09);
      pointer-events: none;
    }

    &:hover {
      border-color: transparent;
      box-shadow: 0 18px 36px -14px var(--ip-primary-glow);
    }

    .stat-card__label,
    .stat-card__hint,
    .stat-card__unit {
      color: rgba(255, 255, 255, 0.78);
    }

    .stat-card__value {
      color: #ffffff;
    }

    .stat-card__skeleton {
      background: rgba(255, 255, 255, 0.25);
    }
  }

  &--warn .stat-card__value {
    color: var(--ip-warn);
  }

  &--info .stat-card__value {
    color: var(--ip-info);
  }

  &--primary .stat-card__value {
    color: var(--ip-primary);
  }
}
</style>
