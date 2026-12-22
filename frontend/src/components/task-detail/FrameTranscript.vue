<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { VideoPlay } from "@element-plus/icons-vue";
import { fetchScopeEvidence, MAX_SCOPE_SEGMENTS } from "../../api/learningScope";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import type { Citation } from "../../api/study";
import type { TutorTurn } from "../../api/tutor";
import { frameClock } from "../../utils/time";

const props = defineProps<{
  taskId: string; revision: number; at: number; speech: NonNullable<TutorTurn["aligned_speech"]>;
}>();
const emit = defineEmits<{ replay: [source: Citation]; accessFailure: [] }>();
const matches = computed(() => props.speech.filter(row => row.start_ms <= props.at && props.at < row.end_ms));
const passages = ref<{ original: Citation; cited: boolean; translation?: string }[]>([]);
const unavailable = ref(false);

watch([() => props.taskId, () => props.revision, matches], async ([task, revision, rows], _, cleanup) => {
  const controller = new AbortController();
  const { signal } = controller;
  cleanup(() => controller.abort());
  passages.value = [];
  unavailable.value = false;
  try {
    const checked: typeof passages.value = [];
    for (let i = 0; i < rows.length; i += MAX_SCOPE_SEGMENTS) {
      const part = rows.slice(i, i + MAX_SCOPE_SEGMENTS);
      const page = await fetchScopeEvidence(task, "", revision, part.map(r => r.evidence_id), signal);
      if (signal.aborted) return;
      if (page.stale || page.revision !== revision) {
        unavailable.value = true;
        emit("accessFailure");
        return;
      }
      for (const row of part) {
        const same = page.items.filter(item => item.revision === revision && item.retrievable &&
          item.startMs === row.start_ms && item.endMs === row.end_ms && item.normalizedText.trim());
        const originals = same.filter(item => item.sourceType === "SUBTITLE" && item.evidenceId === row.evidence_id);
        if (originals.length !== 1) throw Error("同期原文不可用");
        // Only the single-reference gateway proves a unique translation.
        // Sharing timestamps alone is not proof that a translation belongs here.
        const translations = same.filter(item => item.sourceType === "SUBTITLE_TRANSLATION");
        const original = { evidence_id: row.evidence_id, start_ms: row.start_ms, end_ms: row.end_ms,
          text: originals[0]!.normalizedText, source_type: "SUBTITLE" };
        checked.push({ original, cited: row.cited, translation: rows.length === 1 && same.length === 2 &&
          translations.length === 1 ? translations[0]!.normalizedText : undefined });
      }
    }
    passages.value = checked;
  } catch (error) {
    if (signal.aborted) return;
    unavailable.value = true;
    if (mayHaveLostCourseAccess(error)) emit("accessFailure");
  }
}, { immediate: true });
</script>

<template>
  <div v-if="matches.length" class="frame-transcript">
    <div role="status" v-if="unavailable">暂时无法核对同期原文。</div>
    <div role="status" v-else-if="!passages.length">正在核对同期原文…</div>
    <section v-for="line in passages" :key="line.original.evidence_id">
      <div class="title">
        <span>同期原文 · {{ line.cited ? "回答引用" : "仅供对照" }}</span>
        <button type="button" @click="emit('replay', line.original)">
          <VideoPlay width="16" aria-hidden="true" />听原声 {{ frameClock(line.original.start_ms) }}
        </button>
      </div>
      <blockquote>{{ line.original.text }}</blockquote>
      <details v-if="line.translation"><summary>查看译文</summary>{{ line.translation }}</details>
    </section>
  </div>
</template>

<style scoped>
.frame-transcript { min-width: 0; padding: 4px 0; line-height: 1.55; font-size: 14px; white-space: normal; overflow-wrap: anywhere; }
.title, button { display: flex; align-items: center; gap: 5px; }
.title { justify-content: space-between; flex-wrap: wrap; font-size: 13px; color: var(--color-ink-soft); }
button, summary { color: var(--color-brand-strong); cursor: pointer; font-weight: 600; }
button { padding: 4px; min-height: 38px; background: transparent; border: 0; font-size: 13px; font-variant-numeric: tabular-nums; }
button:hover, summary:hover { text-decoration: underline; }
blockquote { margin: 0; padding: 0 0 0 10px; border-left: 2px solid var(--color-border-strong); white-space: pre-wrap; }
summary { padding: 8px 0; width: fit-content; }
</style>
