<script setup lang="ts">
import { computed } from "vue";
const props = defineProps<{ position: number; duration: number }>();
const percent = computed(() => Math.min(100, Math.round(props.position * 100 / props.duration)));
</script>

<template>
  <div v-if="duration > 0" class="position">
    <span>播放位置 {{ percent }}%</span>
    <progress :value="percent" max="100" aria-hidden="true" />
  </div>
</template>

<style scoped>
.position { display: flex; align-items: center; gap: 10px; font-size: 13px; white-space: nowrap; color: var(--color-ink-soft); font-variant-numeric: tabular-nums; }
progress { accent-color: var(--color-brand); height: 8px; width: 80px; }
@media (max-width: 640px) {
  .position { font-size: 12px; }
  progress { display: none; }
}
</style>
