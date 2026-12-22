<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { Close } from "@element-plus/icons-vue";
import { lessonKey, readLesson, writeLesson } from "./lessonSession";

const props = defineProps<{ taskId: string; userId?: number; revision: number; active: string;
  titles: Record<string, string>; drafts: Set<string>; disabled: boolean }>();
defineEmits<{ choose: [id: string] }>();
const key = computed(() => lessonKey(props.userId, props.taskId, "open-conversations", props.revision));
const ids = ref<string[]>([]);
const strip = ref<HTMLElement>();
const tabs = computed(() => ids.value.filter(id => Object.hasOwn(props.titles, id)));
function close(id: string) {
  ids.value = ids.value.filter(value => value !== id);
  writeLesson(key.value, ids.value);
  void nextTick(() => strip.value?.querySelector<HTMLButtonElement>("[aria-pressed=true]")?.focus());
}
// Reopening a tab resolves the session normally. Local storage contains
// only IDs, and a missing or stale list entry cannot be opened from it.
watch(key, k => {
  const stored = readLesson(k);
  ids.value = Array.isArray(stored) ? [...new Set(stored.filter(id => typeof id === "string"))] : [];
}, { immediate: true });
watch([key, () => props.active, () => props.titles[props.active]], async ([k, id, title]) => {
  if (id && title && !ids.value.includes(id)) {
    ids.value.push(id);
    writeLesson(k, ids.value);
  }
  await nextTick();
  const active = strip.value?.querySelector<HTMLElement>("[aria-pressed=true]");
  if (active && strip.value) strip.value.scrollLeft = active.offsetLeft;
}, { immediate: true });
</script>

<template>
  <nav v-if="tabs.length > 1 || (tabs.length && (!active || drafts.has('')))" ref="strip" aria-label="打开的对话">
    <div v-for="id in tabs" :key="id">
      <button :title="titles[id]" :aria-pressed="id === active" :disabled="disabled" @click="$emit('choose', id)">
        {{ drafts.has(id) ? "草稿 · " : "" }}{{ titles[id] }}
      </button>
      <button v-if="id !== active" :aria-label="'收起对话标签 ' + titles[id]" title="收起标签，保留对话与草稿" @click="close(id)">
        <Close width="13" aria-hidden="true" />
      </button>
    </div>
    <button v-if="!active || drafts.has('')" :aria-pressed="!active" :disabled="disabled" @click="$emit('choose', '')">
      {{ drafts.has('') ? "新对话 · 草稿" : "新问题" }}
    </button>
  </nav>
</template>

<style scoped>
nav { position: relative; display: flex; min-width: 0; overflow-x: auto; scrollbar-width: thin; gap: 6px; }
div { flex: none; display: flex; }
button { border: 0; border-radius: 10px; padding: 8px; background: var(--color-canvas); color: var(--color-ink-soft);
  white-space: nowrap; flex: none; font: inherit; font-size: 13px; cursor: pointer; max-width: 13em; overflow: hidden; text-overflow: ellipsis; }
button[aria-pressed=true], button:hover { background: var(--color-brand-soft); color: var(--color-brand-strong); }
button:disabled { opacity: .6; cursor: default; }
@media (max-width: 1024px) { button { min-height: 42px; } }
</style>
