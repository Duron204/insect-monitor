<script setup lang="ts">
import { ElDrawer } from 'element-plus'
import type { SpeciesOut } from '@/types'

defineProps<{
  modelValue: boolean
  species: SpeciesOut | null
}>()

const emit = defineEmits<{
  (event: 'update:modelValue', value: boolean): void
}>()
</script>

<template>
  <ElDrawer
    :model-value="modelValue"
    title="防治建议"
    size="420px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <article v-if="species" class="advice">
      <header class="advice__head">
        <h3 class="advice__title">{{ species.zh_name }}</h3>
        <p class="advice__meta">{{ species.en_name }}</p>
      </header>

      <section class="advice__section">
        <h4>寄主</h4>
        <p>{{ species.host_crops || '—' }}</p>
      </section>

      <section class="advice__section">
        <h4>症状与危害</h4>
        <p>{{ species.damage || '—' }}</p>
      </section>

      <section class="advice__section">
        <h4>防治要点</h4>
        <p>{{ species.control || '—' }}</p>
      </section>

      <section v-if="species.threshold_desc" class="advice__section">
        <h4>发生提示</h4>
        <p>{{ species.threshold_desc }}</p>
      </section>

      <p class="advice__note">
        以上为通用植保建议，具体用药以当地植保部门指导与农药标签为准。
      </p>
    </article>
    <p v-else class="advice__empty">暂无该类别的防治档案。</p>
  </ElDrawer>
</template>

<style scoped lang="scss">
.advice {
  display: flex;
  flex-direction: column;
  gap: 16px;

  &__title {
    margin: 0;
    font-size: var(--ip-fs-title);
  }

  &__meta {
    margin: 2px 0 0;
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__section {
    h4 {
      margin: 0 0 4px;
      font-size: var(--ip-fs-sm);
      color: var(--ip-text-2);
    }

    p {
      margin: 0;
      font-size: var(--ip-fs-body);
      line-height: 1.7;
      color: var(--ip-text);
    }
  }

  &__note {
    margin: 0;
    padding-top: 12px;
    border-top: 1px solid var(--ip-line);
    font-size: var(--ip-fs-xs);
    color: var(--ip-text-3);
  }

  &__empty {
    font-size: var(--ip-fs-body);
    color: var(--ip-text-3);
  }
}
</style>
