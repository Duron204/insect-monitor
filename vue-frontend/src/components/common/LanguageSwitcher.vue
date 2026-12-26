<script setup lang="ts">
import { LOCALE_OPTIONS, locale, setLocale, t } from '@/i18n'
</script>

<template>
  <div class="lang-switch" role="group" :aria-label="t('common.language')">
    <button
      v-for="option in LOCALE_OPTIONS"
      :key="option.value"
      class="lang-switch__item"
      :class="{ 'is-active': locale === option.value }"
      type="button"
      :lang="option.value"
      :aria-pressed="locale === option.value"
      @click="setLocale(option.value)"
    >
      {{ option.label }}
    </button>
  </div>
</template>

<style scoped lang="scss">
.lang-switch {
  display: inline-flex;
  flex: 0 0 auto;
  gap: 2px;
  padding: 3px;
  background: var(--ip-panel);
  border: 1px solid var(--ip-line);
  border-radius: 999px;

  &__item {
    height: 26px;
    padding: 0 10px;
    border: none;
    border-radius: 999px;
    background: transparent;
    color: var(--ip-text-2);
    font-family: inherit;
    font-size: 12px;
    font-weight: 500;
    white-space: nowrap;
    cursor: pointer;

    &:hover {
      color: var(--ip-primary-hover);
    }

    &:focus-visible {
      outline: 2px solid var(--ip-primary);
      outline-offset: 1px;
    }

    &.is-active {
      background: var(--ip-primary-weak);
      color: var(--ip-primary-hover);
      font-weight: 650;
    }
  }
}
</style>
