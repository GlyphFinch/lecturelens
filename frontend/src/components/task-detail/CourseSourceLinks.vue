<script setup lang="ts">
import { computed, onDeactivated, ref, watch } from "vue";
import type { Citation } from "../../api/study";
import { validPosition } from "./courseLocation";
import { replayContext, type EvidenceSeekContext } from "./evidenceSeekGuard";
import CourseSourceCard from "./CourseSourceCard.vue";
import CourseSourceChip from "./CourseSourceChip.vue";

const props = withDefaults(defineProps<{ taskId: string; citations: Citation[]; revision?: number; visible?: boolean }>(), { visible: true });
const emit = defineEmits<{ seek: [milliseconds: number, context: EvidenceSeekContext]; accessFailure: [] }>();
const chosen = ref<{ citation: Citation; replay: boolean; key: symbol }>();
const usable = computed(() => props.citations.filter(c => c.evidence_id?.trim() && validPosition(c.start_ms)));
function clear() { chosen.value = undefined; }
watch([() => props.taskId, () => props.revision, () => props.visible], clear);
watch(usable, citations => {
  const selected = chosen.value?.citation;
  if (selected && !citations.some(c => c.evidence_id === selected.evidence_id && c.source_type === selected.source_type
    && c.start_ms === selected.start_ms && c.end_ms === selected.end_ms)) clear();
});
onDeactivated(clear);
function select(citation: Citation, replay: boolean) {
  chosen.value = !replay && chosen.value?.citation.evidence_id === citation.evidence_id ? undefined : { citation, replay, key: Symbol() };
}
function replay() {
  const selected = chosen.value;
  if (!selected || props.visible === false) return;
  if (selected.replay) clear();
  emit("seek", selected.citation.start_ms, replayContext(selected.citation, props.revision));
}
</script>

<template>
  <div v-if="usable.length && revision !== undefined && Number.isSafeInteger(revision) && revision >= 0" class="source-links">
    课程出处
    <CourseSourceChip v-for="citation in usable" :key="citation.evidence_id" :citation="citation"
      :expanded="chosen?.citation.evidence_id === citation.evidence_id" @preview="select(citation, false)" @replay="select(citation, true)" />
    <CourseSourceCard v-if="chosen" :key="chosen.key" :task-id="taskId"
      :citation="chosen.citation" :revision="revision" :auto-replay="chosen.replay"
      @replay="replay" @access-failure="emit('accessFailure')" />
  </div>
  <small v-else>这条记录暂无可核对的课程出处。</small>
</template>

<style scoped>
.source-links, small { color: var(--color-ink-soft); font-size: 13px; line-height: 1.6; }
.source-links :deep(.course-source) { color: var(--color-ink); }
</style>
