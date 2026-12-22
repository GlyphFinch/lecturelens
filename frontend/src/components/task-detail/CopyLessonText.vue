<script setup lang="ts">
import { ref, watch } from "vue";

const props = defineProps<{ text: string; kind: "题干" | "代码" | "文本" }>();
const status = ref("");
let generation = 0;

function reset() {
  generation++;
  status.value = "";
}
watch(() => props.text, reset);

async function copy() {
  const request = ++generation;
  // Read the selected source, never rendered toolbars, math accessibility text or a revealed solution.
  try {
    await navigator.clipboard.writeText(props.text);
    if (request === generation) status.value = "已复制";
  } catch {
    if (request === generation) status.value = `请选择${props.kind}后复制`;
  }
}
</script>

<template>
  <button type="button" aria-live="polite" @click="copy" @blur="reset">{{ status || "复制" + kind }}</button>
</template>
