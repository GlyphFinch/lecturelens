<script setup lang="ts">
import { ref, watch } from "vue";

const props = defineProps<{ source: string; display: boolean }>();
const target = ref<HTMLElement>();
// Keep the math engine out of the player bundle. The element is private to
// this expression. Never interpret the model's output or a parse error as HTML.
watch([target, () => props.source, () => props.display], async ([element, source, display], _, cleanup) => {
  if (!element) return;
  let current = true;
  cleanup(() => { current = false; });
  element.textContent = source;
  try {
    const { render } = await import("katex");
    if (!current) return;
    render(source, element, {
      displayMode: display, output: "mathml", trust: false, strict: "error", throwOnError: true,
      // Bound untrusted layout commands to the width of a narrow answer column.
      maxSize: 20, maxExpand: 1000,
    });
  } catch {
    if (current) element.textContent = source;
  }
}, { flush: "post" });
</script>

<template>
  <span ref="target" :class="['lesson-math', { display }]" />
</template>

<style scoped>
.lesson-math { display: inline-block; max-width: 100%; overflow: auto; vertical-align: middle; white-space: nowrap; line-height: 1.4; }
.display { display: block; padding-block: 8px; text-align: center; }
.lesson-math :deep(math) { font-size: 1.12em; }
</style>
