<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import CopyLessonText from "./CopyLessonText.vue";

const props = defineProps<{ text: string; language: string }>();
const literal = computed(() => ["text", "txt", "plaintext", "output"].includes(props.language.toLowerCase()));
const pre = ref<HTMLPreElement>();
const wrapped = ref(false);
const wide = ref(false);
let observer: ResizeObserver | undefined;
function measure() {
  // While wrapped the line width is no longer measurable. Keep the
  // restore button available even when the learner rotates the phone.
  if (pre.value && !wrapped.value) wide.value = pre.value.scrollWidth > pre.value.clientWidth;
}
onMounted(() => {
  if (typeof ResizeObserver !== "undefined" && pre.value) {
    observer = new ResizeObserver(measure);
    observer.observe(pre.value);
  }
  measure();
});
watch(wrapped, measure, { flush: "post" });
onBeforeUnmount(() => observer?.disconnect());
</script>

<template>
  <div class="lesson-code">
    <div class="toolbar">
      <span>{{ literal ? "原样文本" : language || "代码" }}</span>
      <button v-if="wide || wrapped" type="button" @click="wrapped = !wrapped">{{ wrapped ? "保留原行" : "自动换行" }}</button>
      <CopyLessonText :text="text" :kind="literal ? '文本' : '代码'" />
    </div>
    <pre ref="pre" :class="{ wrapped }" tabindex="0" :aria-label="literal ? '原样文本' : (language || '') + ' 代码'"><code>{{ text }}</code></pre>
  </div>
</template>

<style scoped>
.lesson-code { contain: inline-size; margin-block: .55em; min-width: 0; border-radius: 10px; background: #142139; color: #ecf2ff; }
.toolbar { display: flex; gap: 4px; flex-wrap: wrap; align-items: center; padding: 2px 8px 0 12px; color: #c2d9fd; font-size: 13px; user-select: none; }
.toolbar span { margin-right: auto; overflow-wrap: anywhere; }
button { padding: 5px; min-height: 40px; font: inherit; color: inherit; background: transparent; border: 0; cursor: pointer; }
button:hover, button:focus-visible { color: white; text-decoration: underline; }
pre { margin: 0; padding: 9px 13px 14px; overflow-x: auto; white-space: pre; tab-size: 4; font-size: 14px; font-weight: 400; line-height: 1.65; }
pre.wrapped { white-space: pre-wrap; overflow-wrap: anywhere; }
code { font-family: ui-monospace, Consolas, monospace; }
</style>
