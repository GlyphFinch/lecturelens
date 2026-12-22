<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { lessonKey, readLesson, writeLesson } from "./lessonSession";
import type { QaItem } from "../../types/result";

const props = defineProps<{ userId?: number; taskId: string; cards: QaItem[] }>();
defineEmits<{ ask: [question: string]; note: [question: string] }>();
const order = ref<number[]>([]);
const again = ref<number[]>([]);
const index = ref(0);
const visible = ref(false);
const saved = ref(true);
const key = ref("");
const current = computed(() => props.cards[order.value[index.value] ?? -1]);
const all = computed(() => props.cards.map((_, i) => i));

function reset(ids: number[]) {
  order.value = ids;
  index.value = 0;
  again.value = [];
  visible.value = false;
}
function persist() {
  saved.value = writeLesson(key.value, { order: order.value, again: again.value, index: index.value });
}
function rate(repeat: boolean) {
  if (!visible.value || !current.value) return;
  if (repeat) again.value.push(order.value[index.value]!);
  visible.value = false;
  index.value++;
  persist();
}
function restart(ids: number[]) {
  reset(ids);
  persist();
}
// A regenerated package may reorder cards without changing the video.
// Persist only positions, bound to the exact set, never a revealed answer.
watch(() => [props.userId, props.taskId, props.cards] as const, async ([owner, task, cards], _, cleanup) => {
  let stale = false;
  cleanup(() => { stale = true; });
  reset(all.value);
  key.value = "";
  if (!owner || !cards.length) return;
  try {
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify(cards)));
    if (stale || index.value) return;
    key.value = lessonKey(owner, task, "quick-recall", Array.from(new Uint8Array(digest)).join("-"));
    const state = readLesson(key.value);
    const valid = (v: unknown): v is number[] => Array.isArray(v) && v.length <= cards.length &&
      new Set(v).size === v.length && v.every(i => Number.isInteger(i) && i >= 0 && i < cards.length);
    if (valid(state?.order) && state.order.length && valid(state.again) && Number.isInteger(state.index) &&
        state.index >= 0 && state.index <= state.order.length &&
        state.again.every((i: number) => state.order.slice(0, state.index).includes(i))) {
      order.value = state.order;
      again.value = state.again;
      index.value = state.index;
    }
  } catch { if (!stale) saved.value = false; }
}, { immediate: true });
</script>

<template>
  <section aria-label="随堂自测" class="recall">
    <header>随堂自测 <span>{{ index }} / {{ order.length }}</span></header>
    <progress :value="index" :max="order.length" aria-label="本轮已回想" />
    <div aria-live="polite">
      <template v-if="current">
        <h3>{{ current.question }}</h3>
        <p v-if="visible">{{ current.answer }}</p>
        <p v-else>先用自己的话说一遍，再核对 AI 整理的答案。</p>
      </template>
      <template v-else>
        <h3>本轮完成</h3>
        <p>想起来 {{ order.length - again.length }} 张 · 还想练 {{ again.length }} 张</p>
      </template>
    </div>
    <footer v-if="!current">
      <button v-if="again.length" class="primary" @click="restart(again)">只练还没想起的</button>
      <button @click="restart(all)">全部重来</button>
    </footer>
    <template v-else>
      <footer v-if="visible">
        <button @click="rate(true)">稍后再练</button>
        <button class="primary" @click="rate(false)">想起来了</button>
      </footer>
      <button v-else class="primary" @click="visible = true">看答案</button>
      <footer>
        <button @click="$emit('ask', current.question)">问助手</button>
        <button @click="$emit('note', current.question)">写下我的解释</button>
      </footer>
    </template>
    <small>{{ saved ? '本轮记录仅在此标签页保留，不改变复习计划。' : '本轮进度无法暂存。' }}</small>
  </section>
</template>

<style scoped>
.recall { display: grid; gap: 18px; padding: 20px; background: var(--color-canvas); border-radius: 16px; }
header, footer { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
header { justify-content: space-between; font-weight: 700; }
progress { width: 100%; height: 7px; accent-color: var(--color-brand); }
h3, p { margin: 0; line-height: 1.75; }
p { margin-top: 12px; color: var(--color-ink-soft); }
small { color: var(--color-ink-muted); }
button { font: inherit; padding: 10px 14px; border-radius: 10px; color: var(--color-brand-strong); background: white; border: 1px solid var(--color-border); cursor: pointer; }
.primary { background: var(--color-brand); color: white; }
button:hover { border-color: var(--color-brand); }
</style>
