<script setup lang="ts">
import { onBeforeUnmount, ref } from "vue";
import { studyCommand, type StudyAttempt } from "../../api/study";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
const props = defineProps<{ taskId: string; sessionId: string; runId: string; attempt: StudyAttempt }>();
const emit = defineEmits<{ accessFailure: []; cards: [] }>();
const state = ref<"idle" | "saving" | "saved" | "failed">("idle");
let active = true;
onBeforeUnmount(() => { active = false; });

async function add() {
  if (state.value === "saving") return;
  if (state.value === "saved") return emit("cards");
  state.value = "saving";
  const attempt = props.attempt;
  try {
    const result = await studyCommand(props.taskId, {
      operation: "MISTAKE_CARD", session_id: props.sessionId, run_id: props.runId,
      attempt_id: attempt.attempt_id, artifact_id: attempt.artifact_id, question_index: attempt.question_index,
    });
    if (!result.card_id) throw new Error("Missing card");
    if (active) state.value = "saved";
  } catch (error) {
    if (!active) return;
    state.value = "failed";
    if (mayHaveLostCourseAccess(error)) emit("accessFailure");
  }
}
</script>
<template>
  <div class="make-card">
    <button type="button" :disabled="state === 'saving'" @click="add">
      {{ state === 'saved' ? '已加入 · 打开闪卡' : state === 'saving' ? '正在保存…' : '错题制卡' }}
    </button>
    <small role="status">{{ state === 'failed' ? '请核对最新作答后重试，同一题只保留一张卡。' : '保留题目、正确答案和出处，不消耗 AI 次数' }}</small>
  </div>
</template>
<style scoped>
.make-card { display: flex; align-items: center; gap: 6px 10px; margin-top: 8px; flex-wrap: wrap; }
.make-card button { background: var(--color-surface); border: 1px solid var(--color-border); border-radius: 8px; color: var(--color-brand-strong); min-height: 38px; font: inherit; font-weight: 650; padding: 5px 10px; cursor: pointer; }
small { font-size: 12px; color: var(--color-ink-soft); }
</style>
