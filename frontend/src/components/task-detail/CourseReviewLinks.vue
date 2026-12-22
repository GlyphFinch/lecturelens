<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { Clock, Document, EditPen, Postcard } from "@element-plus/icons-vue";
import { reviewSummary, type ReviewSummary } from "../../api/study";
import { courseNotesKey, readCourseNotes } from "./courseNotes";
import { pendingAttempt } from "./lessonSession";

const props = defineProps<{ userId: number; taskId: string; featured: boolean; disabled: boolean; refreshEpoch?: number }>();
defineEmits<{ open: [destination: "pending" | "mistakes" | "cards" | "check"] }>();
const summary = ref<ReviewSummary>();
const failed = ref(false);
const requested = ref(false);
const refresh = ref(0);
const notes = ref<number>();
const key = computed(() => courseNotesKey(props.userId, props.taskId));
const pending = computed(() => summary.value && pendingAttempt(props.userId, props.taskId, summary.value.revision));
const steps = computed(() => [
  pending.value && "先核对提交结果",
  summary.value?.wrong_count && "回看错题并订正",
  notes.value && "遮住笔记自测",
  summary.value?.due_count && "复习到期闪卡",
].filter(Boolean));
function readNotes(event?: StorageEvent) {
  if (event?.key != null && event.key !== key.value) return;
  try {
    notes.value = readCourseNotes(localStorage, key.value)
      .filter(note => note.question && !note.recalled).length;
  } catch { notes.value = undefined; }
}
function onFocus() {
  if (props.featured || requested.value) refresh.value++;
}
onMounted(() => {
  window.addEventListener("storage", readNotes);
  window.addEventListener("focus", onFocus);
});
onUnmounted(() => {
  window.removeEventListener("storage", readNotes);
  window.removeEventListener("focus", onFocus);
});
watch(key, () => { requested.value = false; });
watch([key, () => props.featured, requested, refresh, () => props.refreshEpoch], async ([id], previous, cleanup) => {
  if (id !== previous?.[0] || (!props.featured && !requested.value)) summary.value = undefined;
  failed.value = false;
  readNotes();
  // A library page can contain 100 courses. Only prefetch the featured one.
  if (!props.featured && !requested.value) return;
  const controller = new AbortController();
  cleanup(() => controller.abort());
  try {
    const counts = await reviewSummary(props.taskId, controller.signal);
    if (!controller.signal.aborted) summary.value = counts;
  } catch {
    if (!controller.signal.aborted) { failed.value = true; summary.value = undefined; }
  }
}, { immediate: true });
</script>

<template>
  <div class="review-links" :class="{ featured: featured && steps.length }" role="group" aria-label="本课复习">
    <div v-if="featured && steps.length" class="plan">
      <strong>今日复习</strong>
      <span>{{ steps.join(" → ") }}</span>
    </div>
    <button v-if="pending" type="button" class="check" :disabled="disabled" @click="$emit('open', 'check')">
      <Clock aria-hidden="true" />核对第 {{ pending.index + 1 }} 题
    </button>
    <button v-if="summary?.wrong_count" type="button" :disabled="disabled" @click="$emit('open', 'mistakes')">
      <EditPen aria-hidden="true" />错题 <b>{{ summary.wrong_count }}</b>
    </button>
    <button v-if="notes" :aria-label="'本机自测 待复习 · ' + notes" type="button" :disabled="disabled" @click="$emit('open', 'pending')">
      <Document aria-hidden="true" /><span>本机自测</span><b>待复习 · {{ notes }}</b>
    </button>
    <button v-if="summary?.due_count" type="button" :disabled="disabled" @click="$emit('open', 'cards')">
      <Postcard aria-hidden="true" />到期闪卡 <b>{{ summary.due_count }}</b>
    </button>
    <button v-if="notes === undefined" type="button" @click="readNotes()">重新读取本机自测</button>
    <button v-if="failed" type="button" @click="refresh++">重试读取复习进度</button>
    <button v-else-if="!featured && !requested" type="button" @click="requested = true">查看复习进度</button>
    <small v-else-if="!summary" role="status">正在读取复习进度…</small>
    <small v-else-if="requested && !summary.due_count && !summary.wrong_count" role="status">暂无错题或到期闪卡</small>
  </div>
</template>

<style scoped>
.review-links { display: flex; flex-wrap: wrap; gap: 7px; align-items: center; color: var(--color-ink-soft); }
.review-links.featured { width: 100%; border-top: 1px solid var(--color-border); padding-top: 16px; gap: 10px; }
.plan { margin-right: auto; display: grid; gap: 3px; font-size: 13px; line-height: 1.55; }
.plan strong { color: var(--color-ink); font-size: 16px; }
.review-links:empty { display: none; }
button { display: inline-flex; align-items: center; gap: 7px; min-height: 36px; padding: 6px 11px; border-radius: 9px; border: 1px solid var(--color-border); background: var(--color-surface); font: inherit; font-size: 13px; font-weight: 600; color: var(--color-ink); cursor: pointer; }
button svg { width: 16px; height: 16px; flex: none; }
.featured button { min-height: 44px; font-size: 14px; }
.plan + button:not(.check) { color: var(--color-brand-strong); background: var(--color-brand-soft); border-color: #ccdcff; }
button:hover, .plan + button:not(.check):hover { border-color: var(--color-brand); }
button b { color: var(--color-brand-strong); font-size: 13px; }
button.check { color: var(--color-warning); background: var(--color-evidence-surface); }
@media (max-width: 920px) { .plan { width: 100%; } }
@media (max-width: 640px) {
  .review-links.featured { gap: 8px; padding-top: 12px; }
  button { min-height: 44px; }
  .featured button { justify-content: center; flex: 1 0 auto; }
}
</style>
