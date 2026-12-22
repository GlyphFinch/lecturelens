<script setup lang="ts">
import { computed, onDeactivated, ref, watch } from "vue";
import type { Citation, StudyArtifact, PracticeQuestion } from "../../api/study";
import type { EvidenceSeekContext } from "./evidenceSeekGuard";
import { continuousSpeech } from "./speechSequence";
import CourseSourceCard from "./CourseSourceCard.vue";
import CourseSourceChip from "./CourseSourceChip.vue";
import LessonAnswer from "./LessonAnswer.vue";

const props = defineProps<{ taskId: string; sourceRevision?: number; artifact: StudyArtifact; answer: PracticeQuestion }>();
const emit = defineEmits<{ seek: [ms: number, context: EvidenceSeekContext]; accessFailure: [] }>();
const chosen = ref<{ citation: Citation; index: number; replay: boolean; key: symbol }>();
const PRINCIPLE = -1;
watch([() => props.taskId, () => props.sourceRevision, () => props.artifact, () => props.answer], () => { chosen.value = undefined; });
onDeactivated(() => { chosen.value = undefined; });

const allowed = computed(() => {
  const { answer, artifact } = props;
  const ids = new Set(answer.solution_evidence_ids);
  const result = new Map<string, Citation>();
  for (const row of artifact.citations) {
    const id = row.evidence_id;
    if (ids.has(id) && answer.evidence_ids.includes(id) && artifact.evidence_ids.includes(id) &&
        artifact.citations.filter(c => c.evidence_id === id).length === 1) result.set(id, row);
  }
  return result;
});
function resolve(ids?: string[]) {
  if (!Array.isArray(ids) || ids.some(id => !allowed.value.has(id))) return [];
  return Array.from(new Set(ids), id => allowed.value.get(id)!);
}
const method = computed(() => {
  const sources = resolve(props.answer.principle_evidence_ids);
  const cited = props.answer.method_excerpt;
  if (!cited || typeof cited.quote !== "string" || !cited.quote.trim()) return sources;
  return sources.map(row => row.evidence_id === cited.evidence_id && row.text.includes(cited.quote)
    ? { ...row, quotes: [cited.quote] } : row);
});
const byLabel = computed(() => {
  const { citations, source_labels: labels } = props.artifact;
  const result = new Map<string, Citation>();
  if (!labels) return result;
  const values = Object.values(labels);
  for (const row of citations) {
    const label = labels[row.evidence_id];
    if (label && allowed.value.has(row.evidence_id) && values.indexOf(label) === values.lastIndexOf(label)) {
      result.set(label, row);
    }
  }
  return result;
});

// A variable called s1, a function argument, or an array index is not a citation.
// Only resolve a terminal label group supported by this published solution.
function stepWithSources(text: string) {
  const plain = { text, sources: [] as Citation[] };
  if (!byLabel.value.size || text.includes("`")) return plain;
  const group = /(?:（([^（）\n]+)）|(?<![\w.])\(([^()\n]+)\)|(?<![\w.])\[([^\[\]\n]+)\])([。.!！?？]?)\s*$/u.exec(text);
  if (!group || !group.index) return plain;
  const labels = (group[1] ?? group[2] ?? group[3] ?? "").trim().split(/\s*[,，、]\s*/);
  if (!labels.every(label => /^s[1-9]\d*$/.test(label) && byLabel.value.has(label))) return plain;
  return {
    text: text.slice(0, group.index).trimEnd() + (group[4] ?? ""),
    sources: [...new Set(labels)].map(label => byLabel.value.get(label)!),
  };
}
const version = computed(() => props.sourceRevision !== undefined && Number.isSafeInteger(props.sourceRevision)
  && props.sourceRevision >= 0 ? props.sourceRevision : undefined);
const steps = computed(() => {
  const { answer_points: texts = [], step_evidence_ids: groups, step_excerpts: excerpts } = props.answer;
  if (groups === undefined) return texts.map(text => ({ ...stepWithSources(text), kind: "" }));
  // Never slide references to the next step, or reinterpret a literal
  // "(s1)" as a citation when the structured links are incomplete.
  return texts.map((text, index) => {
    const ids = Array.isArray(groups) && groups.length === texts.length ? groups[index] : undefined;
    const phrases = Array.isArray(excerpts) && excerpts.length === texts.length ? excerpts[index] : undefined;
    const sources = resolve(ids).map((row, i) => {
      const phrase = Array.isArray(phrases) && phrases.length === ids?.length ? phrases[i] : undefined;
      if (row.evidence_id !== phrase?.evidence_id || typeof phrase.quote !== "string"
        || !phrase.quote.trim() || !row.text.includes(phrase.quote)) return row;
      return { ...row, quotes: [phrase.quote] };
    });
    const kind = sources.length ? "用到的课程方法" : Array.isArray(ids) && !ids.length ? "本题推导" : "这一步的引用不完整";
    return { text, sources, kind };
  });
});
// The solver orders sources by relevance, not time. Join only the
// adjacent run containing this cue, within this principle or step.
const reading = computed(() => {
  const selected = chosen.value;
  if (!selected || selected.replay) return;
  const links = selected.index === PRINCIPLE ? method.value : steps.value[selected.index]?.sources;
  if (!links || links.length < 2) return;
  const ordered = [...links].sort((a, b) => a.start_ms - b.start_ms);
  const at = ordered.findIndex(c => c.evidence_id === selected.citation.evidence_id);
  if (at < 0) return;
  let start = at, end = at;
  while (start > 0 && continuousSpeech(ordered.slice(start - 1, start + 1))) start--;
  while (end + 1 < ordered.length && continuousSpeech(ordered.slice(end, end + 2))) end++;
  return end > start ? ordered.slice(start, end + 1) : undefined;
});
function isOpen(index: number, citation: Citation) {
  return chosen.value?.index === index && chosen.value.citation.evidence_id === citation.evidence_id;
}
function select(index: number, citation: Citation, replay: boolean) {
  chosen.value = !replay && isOpen(index, citation) ? undefined : { index, citation, replay, key: Symbol() };
}
function replay() {
  if (!chosen.value || props.sourceRevision === undefined) return;
  const { citation, replay } = chosen.value;
  if (replay) chosen.value = undefined;
  emit("seek", citation.start_ms, { evidenceId: citation.evidence_id, revision: props.sourceRevision });
}
</script>

<template>
  <header class="solution-intro">
    <strong>解题思路</strong>
    <div v-if="answer.rubric"><LessonAnswer :text="answer.rubric" /></div>
    <div v-if="method.length && version !== undefined" class="step-sources" role="group" aria-label="解题思路的课程出处">
      <span v-for="citation in method" :key="citation.evidence_id" class="method-ref">
        <small v-if="citation.quotes?.length">关键原句</small>
        <CourseSourceChip :citation="citation" :expanded="isOpen(PRINCIPLE, citation)"
          @preview="select(PRINCIPLE, citation, false)" @replay="select(PRINCIPLE, citation, true)" />
      </span>
    </div>
    <small v-else-if="method.length">课程版本缺失，暂不能回看。</small>
    <CourseSourceCard v-if="chosen?.index === PRINCIPLE && version !== undefined" :key="chosen.key"
      :task-id="taskId" :citation="chosen.citation" :revision="version" :auto-replay="chosen.replay"
      :series="reading" @select="select(PRINCIPLE, $event, false)" @replay="replay" @access-failure="emit('accessFailure')" />
  </header>
  <ol role="list">
    <li v-for="(step, index) in steps" :key="index">
      <span class="step-index" aria-hidden="true">{{ index + 1 }}</span>
      <small v-if="step.kind" class="step-kind">{{ step.kind }}</small>
      <div class="step-body"><LessonAnswer :text="step.text" /></div>
      <div v-if="step.sources.length && version !== undefined" class="step-sources" :aria-label="'第 ' + (index + 1) + ' 步的课程出处'" role="group">
        <CourseSourceChip v-for="citation in step.sources" :key="citation.evidence_id" :citation="citation"
          :expanded="isOpen(index, citation)" @preview="select(index, citation, false)" @replay="select(index, citation, true)" />
      </div>
      <small v-else-if="step.sources.length">课程版本缺失，暂不能回看。</small>
      <CourseSourceCard v-if="chosen?.index === index && version !== undefined" :key="chosen.key"
        :task-id="taskId" :citation="chosen.citation" :revision="version" :auto-replay="chosen.replay"
        :series="reading" @select="select(index, $event, false)" @replay="replay" @access-failure="emit('accessFailure')" />
    </li>
  </ol>
</template>

<style scoped>
.solution-intro { padding: 12px 14px; border-radius: var(--radius-md); background: var(--color-brand-soft); }
.solution-intro strong { color: var(--color-brand-strong); }
.solution-intro div { margin: 5px 0 0; overflow-wrap: anywhere; }
.method-ref { display: inline-flex; align-items: center; color: var(--color-brand-strong); }
.method-ref small { margin-left: 5px; font-weight: 600; }
ol { margin: 0; padding: 0; list-style: none; }
li { position: relative; padding: 11px 0 11px 35px; }
li + li { border-top: 1px solid var(--color-border); }
.step-index { position: absolute; top: 12px; left: 0; width: 24px; height: 24px; display: grid; place-items: center;
  background: var(--color-brand-soft); color: var(--color-brand-strong); border-radius: 50%; font-size: 13px; font-weight: 700; }
.step-body { white-space: pre-wrap; overflow-wrap: anywhere; }
.step-kind { display: block; margin-bottom: 3px; color: var(--color-ink-soft); font-weight: 600; line-height: 24px; }
.step-sources { display: flex; align-items: center; flex-wrap: wrap; gap: 3px 5px; margin: 6px 0 0 -3px; }
@media (max-width: 480px) {
  li .course-source { margin-left: -35px; }
}
</style>
