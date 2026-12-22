<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { askCourseQa } from "../../api/qa";
import type { PassageLine } from "../../api/study";
import { formatMillisToClock } from "../../utils/time";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import { lessonKey, readLesson, writeLesson } from "./lessonSession";

const props = defineProps<{ userId?: number; taskId: string; revision: number; sources: PassageLine[]; anchorId: string; demo: boolean }>();
const emit = defineEmits<{ close: []; accessFailure: []; history: []; seek: [ms: number] }>();
const selected = ref([props.anchorId]);
const lines = computed(() => props.sources.filter(line => selected.value.includes(line.evidence_id)));
const ids = computed(() => lines.value.map(line => line.evidence_id));
const key = computed(() => lessonKey(props.userId, props.taskId, "summary", props.revision, ...ids.value));
const clock = (ms: number) => formatMillisToClock(ms).replace(/^00:/, "");
const container = ref<HTMLElement>();
const selecting = ref(true);
function reveal() {
  void nextTick(() => container.value?.scrollIntoView?.({ block: "nearest" }));
}
onMounted(reveal);
const busy = ref(false);
const result = ref("");
const uncertain = ref(false);
const error = ref("");
let active = true;
onBeforeUnmount(() => { active = false; });
watch(key, () => {
  const saved = readLesson(key.value);
  uncertain.value = !!saved?.pending;
  result.value = typeof saved?.text === "string" ? saved.text : "";
  error.value = typeof saved?.error === "string" ? saved.error : "";
  selecting.value = !result.value;
}, { immediate: true });

async function summarize() {
  if (!key.value || busy.value || result.value || uncertain.value) return;
  const location = key.value;
  const evidence = ids.value;
  const revision = props.revision;
  const task = props.taskId;
  const linesAtSend = lines.value;
  busy.value = true;
  error.value = "";
  writeLesson(location, { pending: true });
  try {
    const response = await askCourseQa(task, {
      question: "只依据勾选的字幕，用简洁中文总结这一段的主要内容和推理依据。保留必要的数字或术语，资料不足时明确说明。",
      learning_scope: { version: 1, kind: "segments", revision, policy: "strict", evidence_ids: evidence },
    });
    if (!active || location !== key.value) return;
    const scope = response.learning_scope;
    if (scope?.kind !== "segments" || scope.policy !== "strict" || scope.revision !== revision ||
        scope.evidence_ids.length !== evidence.length || !evidence.every(id => scope.evidence_ids.includes(id)) ||
        !response.evidence.length || !response.evidence.every(item => item.revision === revision &&
          linesAtSend.some(line => line.evidence_id === item.evidenceId && line.start_ms === item.startTimeMillis && line.end_ms === item.endTimeMillis))) {
      error.value = "所选范围内没有可核对的摘要。请查看原文或调整选段。";
      writeLesson(location, { error: error.value });
      return;
    }
    result.value = response.answer;
    selecting.value = false;
    reveal();
    writeLesson(location, { text: response.answer });
  } catch (failure) {
    if (!active || location !== key.value) return;
    if (mayHaveLostCourseAccess(failure)) emit("accessFailure");
    uncertain.value = true;
  } finally { busy.value = false; }
}
</script>
<template>
  <section ref="container" class="summary" aria-label="本段摘要">
    <header><strong>本段摘要 · {{ clock(lines[0]!.start_ms) }}–{{ clock(lines[lines.length - 1]!.end_ms) }}</strong><button type="button" :disabled="busy" @click="emit('close')">关闭</button></header>
    <button v-if="result" type="button" class="edit" @click="selecting = !selecting">{{ selecting ? '收起原文' : '查看或调整选段' }}</button>
    <label v-show="selecting" v-for="line in sources" :key="line.evidence_id">
      <input v-model="selected" type="checkbox" :value="line.evidence_id" :disabled="busy || line.evidence_id === anchorId">
      <span><b>{{ clock(line.start_ms) }}</b> {{ line.text }}</span>
    </label>
    <p v-if="result" role="status">{{ result }}</p>
    <p v-else-if="error" role="status">{{ error }}</p>
    <p v-else-if="uncertain" role="status">未确认生成结果，请先核对课程问答记录。<button type="button" @click="emit('history')">查看记录</button></p>
    <template v-else>
      <small>{{ demo ? '本地合成演示，不扣费' : '勾选的原文将发给课程问答模型。预计 1 次问答，费用依模型而定。' }}</small>
      <button class="generate" type="button" :disabled="busy || !key" @click="summarize">{{ busy ? '正在整理…' : '只总结选中的 ' + ids.length + ' 句' }}</button>
    </template>
    <button v-if="result && lines[0]" type="button" @click="emit('seek', lines[0].start_ms)">回看选段 {{ clock(lines[0].start_ms) }}</button>
  </section>
</template>
<style scoped>
.summary { scroll-margin-top: calc(var(--lesson-sticky-height, var(--header-height)) + 10px); display: grid; gap: 10px; margin: 10px 0; padding: 15px; background: var(--color-surface); border: 1px solid var(--color-border); border-radius: 12px; font-size: 14px; line-height: 1.6; overflow-wrap: anywhere; }
header { display: flex; justify-content: space-between; align-items: center; }
label { display: flex; align-items: baseline; gap: 8px; cursor: pointer; }
small { color: var(--color-ink-soft); }
input { accent-color: var(--color-brand); }
button { cursor: pointer; font: inherit; font-weight: 650; color: var(--color-brand); padding: 6px; border: 0; border-radius: 8px; background: none; }
.edit { justify-self: start; padding: 0; font-size: 13px; }
button:disabled { opacity: .65; }
.generate { background: var(--color-brand); color: white; min-height: 42px; }
p { white-space: pre-wrap; margin: 0; padding: 12px; border-radius: 8px; background: var(--color-brand-soft); }
</style>
