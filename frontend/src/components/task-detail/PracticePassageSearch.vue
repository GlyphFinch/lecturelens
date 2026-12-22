<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { MAX_SCOPE_SEGMENTS } from "../../api/learningScope";
import type { ResultSubtitleSegment } from "../../types/result";
import { formatMillisToClock } from "../../utils/time";

const props = defineProps<{
  transcript: ResultSubtitleSegment[]; goal: string; selectedText: string; disabled: boolean;
}>();
const emit = defineEmits<{ inspect: [rows: ResultSubtitleSegment[]] }>();
const query = ref("");
const index = ref(0);
const speech = computed(() => props.transcript.filter(r => r.startMillis >= 0 && r.endMillis > r.startMillis && r.sourceText.trim()));
const normalized = computed(() => speech.value.map(r => r.sourceText.toLowerCase()));
// A literal in a goal can be a fresh input. Offer a shortcut only for terms
// actually present elsewhere in this transcript. This never blocks generation.
const elsewhere = computed(() => {
  const terms = new Set(props.goal.toLowerCase().match(/[a-z_][a-z_0-9]*|[0-9]+/g));
  const here = props.selectedText.toLowerCase();
  return [...terms].filter(term => !here.includes(term) && normalized.value.some(text => text.includes(term)));
});
const matches = computed(() => {
  const word = query.value.trim().toLowerCase();
  return word ? normalized.value.flatMap((text, i) => text.includes(word) ? [i] : []) : [];
});
watch(matches, () => index.value = 0);
const current = computed(() => matches.value[index.value]);
const windowRows = computed(() => {
  if (current.value === undefined) return [];
  // One selectable window, centered where possible. Shift at course boundaries.
  const start = Math.max(0, Math.min(current.value - Math.floor(MAX_SCOPE_SEGMENTS / 2),
    speech.value.length - MAX_SCOPE_SEGMENTS));
  return speech.value.slice(start, start + MAX_SCOPE_SEGMENTS);
});
const clock = (ms: number) => formatMillisToClock(ms).replace(/^00:/, "");
</script>

<template>
  <div class="finder">
    <label>在本课原文中查找
      <input v-model="query" type="search" :disabled="disabled" placeholder="输入原文关键词或代码" @keydown.enter.prevent />
    </label>
    <div v-if="elsewhere.length && !query" class="tools">
      <span>目标中出现在其他段落的词</span>
      <button v-for="word in elsewhere" :key="word" type="button" :disabled="disabled" @click="query = word">{{ word }}</button>
    </div>
    <template v-if="current !== undefined">
      <div class="tools">
        <span aria-live="polite">{{ index + 1 }} / {{ matches.length }} · {{ clock(speech[current]!.startMillis) }}</span>
        <button type="button" :disabled="disabled || !index" @click="index--">上一处</button>
        <button type="button" :disabled="disabled || index + 1 >= matches.length" @click="index++">下一处</button>
      </div>
      <select v-if="matches.length > 1" v-model="index" :disabled="disabled" aria-label="按时间和原句跳到匹配位置">
        <option v-for="(match, position) in matches" :key="match" :value="position">
          {{ clock(speech[match]!.startMillis) }} · {{ speech[match]!.sourceText }}
        </option>
      </select>
      <p>{{ speech[current]!.sourceText }}</p>
      <button type="button" :disabled="disabled" @click="emit('inspect', windowRows)">
        核对 {{ clock(windowRows[0]!.startMillis) }} – {{ clock(windowRows.at(-1)!.endMillis) }} 的 {{ windowRows.length }} 段原文
      </button>
    </template>
    <p v-else-if="query.trim()" role="status">没有匹配的原文，试试课程里的其他说法。</p>
  </div>
</template>

<style scoped>
.finder { margin-block: 10px; padding: 12px; border-radius: var(--radius-sm); background: var(--color-surface);
  font-size: 14px; line-height: 1.6; overflow-wrap: anywhere; }
input, select { display: block; box-sizing: border-box; min-width: 0; width: 100%; min-height: 40px; padding: 6px 10px; color: inherit; font-size: 16px;
  background: transparent; border: 1px solid var(--color-border); border-radius: var(--radius-sm); margin-block: 6px; }
.tools { display: flex; flex-wrap: wrap; align-items: center; gap: 0 12px; color: var(--color-ink-soft); font-size: 13px; }
button { background: none; color: var(--color-brand); border: 0; font: inherit; cursor: pointer; padding: 4px 0;
  min-height: 36px; max-width: 100%; overflow-wrap: anywhere; }
button:disabled { color: var(--color-ink-soft); cursor: default; }
p { margin: 4px 0; }
@media (max-width: 1024px) { button { min-height: 44px; } }
</style>
