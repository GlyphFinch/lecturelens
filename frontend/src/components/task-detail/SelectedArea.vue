<script setup lang="ts">
import type { FrameRegion } from "../../api/tutorFrame";

defineProps<{ src: string; region: FrameRegion; label: string }>();
</script>

<template>
  <svg role="img" :aria-label="label" class="selected-area"
    :viewBox="[0, 0, region.right - region.left, region.bottom - region.top].join(' ')">
    <!-- Letterboxing a narrow crop must not reveal adjacent pixels. -->
    <svg :width="region.right - region.left" :height="region.bottom - region.top" overflow="hidden">
      <image :href="src" :x="-region.left" :y="-region.top" :width="region.width" :height="region.height" />
    </svg>
  </svg>
</template>

<style scoped>
.selected-area { display: block; width: 100%; overflow: hidden; }
</style>
