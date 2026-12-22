<script setup lang="ts">
import RememberTopic from "./RememberTopic.vue";
import CourseSourceLinks from "./CourseSourceLinks.vue";
import MistakeCardButton from "./MistakeCardButton.vue";
import { useAttempt } from "./useAttempt";
import type { StudyAttempt, PracticeQuestion } from "../../api/study";
import { nextTick, onBeforeUnmount, ref, watch } from "vue";
import { revealLessonItem } from "./lessonScroll";
import { formatMillisRange } from '../../utils/time';
import { readDemoPracticeExplanation } from '../../api/round3Demo';
import type { EvidenceSeekContext } from './evidenceSeekGuard';
const props = defineProps<{ allowPlan?: boolean; userId?: number; taskId: string; sessionId: string; runId: string; artifactId: string; questionIndex: number; question: PracticeQuestion; attempt?: StudyAttempt; sourceRevision?: number; lesson?: boolean; visible?: boolean; demoPractice?: boolean }>();
const emit = defineEmits<{ cards: []; saved: [attempt: StudyAttempt]; draftChange: [dirty: boolean]; pendingChange: [pending: boolean]; accessFailure: []; seek: [milliseconds: number, context: EvidenceSeekContext] }>();
const explanation = ref("");
const explanationLoading = ref(false);
const explanationError = ref("");
let explanationRequest: AbortController | undefined;
async function explain() {
  if (!props.demoPractice || !latest.value?.choice_result || explanationLoading.value) return;
  explanationRequest?.abort();
  const request = new AbortController();
  explanationRequest = request;
  explanationLoading.value = true;
  explanationError.value = "";
  try { explanation.value = await readDemoPracticeExplanation(props.artifactId, props.questionIndex, request.signal); }
  catch { if (!request.signal.aborted) explanationError.value = "解析暂时无法打开，请重试。"; }
  finally { if (!request.signal.aborted) explanationLoading.value = false; }
}
function optionLetter(value: string) {
  const order = props.question.options?.findIndex(option => option.id === value) ?? -1;
  return order < 0 ? value : String.fromCharCode(65 + order);
}
const optionText = (id: string) => props.question.options?.find(o => o.id === id)?.text ?? id;
const { answer: selected, latest, dirty, canSubmit, saving, checking, message, pending, submit, reconcile,
  showHistory, loadingHistory, history, nextBefore } = useAttempt(props, true, row => {
    emit("saved", row);
    if (props.demoPractice && !explanation.value) void explain();
  }, () => emit("accessFailure"), value => !!props.question.options?.some(option => option.id === value));
watch(() => !!pending.value, value => emit("pendingChange", value), { immediate: true });
watch(dirty, value => emit("draftChange", value), { immediate: true });
const submission = ref<HTMLElement>();
const verdict = ref<HTMLElement>();
const status = ref<HTMLElement>();
async function submitChoice() {
  if (!canSubmit.value) return;
  const origin = submission.value;
  const previous = latest.value?.attempt_id;
  // A disabled submit button loses focus. Keep it inside the form until the
  // learner goes elsewhere. Restoring a receipt on page load never scrolls.
  origin?.focus({ preventScroll: true });
  await submit();
  await nextTick();
  if (!origin?.isConnected || document.activeElement !== origin || props.visible === false) return;
  const target = latest.value?.attempt_id !== previous && !dirty.value ? verdict.value : status.value;
  target?.focus({ preventScroll: true });
  revealLessonItem(target);
}
watch(() => [props.userId, props.taskId, props.artifactId, props.questionIndex], () => {
  explanationRequest?.abort(); explanation.value = ""; explanationError.value = ""; explanationLoading.value = false;
});
onBeforeUnmount(() => explanationRequest?.abort());
defineExpose({ showHistory });
</script>
<template>
  <div v-if="lesson" ref="submission" class="practice-choice choice-lesson" tabindex="-1">
    <fieldset :disabled="saving"><legend class="sr-only">第 {{ questionIndex + 1 }} 题选项 · 单选</legend>
      <label v-for="(option, index) in question.options" :key="option.id" class="choice-option" :class="{ selected: selected === option.id }">
        <strong aria-hidden="true">{{ String.fromCharCode(65 + index) }}</strong><span>{{ option.text }}</span>
        <input v-model="selected" type="radio" :name="`${artifactId}:${questionIndex}`" :value="option.id" />
      </label>
    </fieldset>
    <button class="choice-submit" type="button" :disabled="!canSubmit" @click="submitChoice">
      {{ checking ? '正在核对…' : saving ? '正在保存…' : pending && pending.submitted === selected ? '重试提交'
        : latest && !dirty ? '已保存第 ' + latest.version + ' 版' : '提交答案' }}
      <span v-if="canSubmit" aria-hidden="true">→</span>
    </button>
    <article v-if="latest?.choice_result" ref="verdict" tabindex="-1" class="choice-result" :class="{ correct: latest.choice_result.is_correct }"
      aria-label="选择题判分结果" aria-live="polite">
      <h4>{{ latest.choice_result.is_correct ? '答对了' : '再想一想' }}</h4>
      <p v-if="pending">以下解析对应已保存第 {{ latest.version }} 版。</p>
      <p v-else-if="dirty">当前选项尚未提交。以下是上次答案的解析。</p>
      <p>你的选择　{{ optionLetter(latest.selected_option_id!) }}. {{ optionText(latest.selected_option_id!) }}</p>
      <p v-if="!latest.choice_result.is_correct">正确选项　{{ optionLetter(latest.choice_result.correct_option_id) }}. {{ optionText(latest.choice_result.correct_option_id) }}</p>
      <p v-if="explanation">{{ explanation }}</p>
      <p v-if="explanationError" role="status">{{ explanationError }}</p>
      <button v-if="demoPractice && !explanation" type="button" :disabled="explanationLoading" @click="explain">
        {{ explanationLoading ? '正在加载解析…' : '查看解析' }}
      </button>
      <MistakeCardButton v-if="!dirty && !latest.choice_result.is_correct" :key="latest.attempt_id"
        :task-id="taskId" :run-id="runId" :session-id="sessionId" :attempt="latest" @cards="emit('cards')" @access-failure="emit('accessFailure')" />
      <CourseSourceLinks :key="latest.attempt_id" :visible="visible" :task-id="taskId"
        :revision="sourceRevision" :citations="latest.choice_result.citations"
        @seek="(ms, context) => emit('seek', ms, context)" @access-failure="emit('accessFailure')" />
      <button type="button" :disabled="loadingHistory" @click="showHistory()">作答记录</button>
    </article>
    <p v-if="message" ref="status" tabindex="-1" role="status" class="submission-status">
      <strong v-if="pending">已提交 {{ optionLetter(pending.submitted) }}。<template v-if="pending.submitted !== selected">当前选择 {{ optionLetter(selected) }} 尚未提交。</template></strong>
      {{ message }}
      <button v-if="pending && !saving" type="button" @click="reconcile">核对提交状态</button>
    </p>
    <div v-if="history" class="answer-history">
      <h4>作答记录</h4>
      <article v-for="entry in history" :key="entry.attempt_id"><p>第 {{ entry.version }} 次 · {{ entry.choice_result?.is_correct ? "正确" : "错误" }} · {{ entry.answer_text }}</p>
        <RememberTopic v-if="allowPlan && !pending && latest?.attempt_id !== entry.attempt_id" :attempt="entry" :revision="sourceRevision" />
      </article>
      <button v-if="nextBefore" type="button" :disabled="loadingHistory" @click="showHistory(true)">更早的作答</button>
    </div>
  </div>
  <div v-else class="practice-choice">
    <fieldset :disabled="saving"><legend>第 {{ questionIndex + 1 }} 题选项 · 单选</legend>
      <label v-for="option in question.options" :key="option.id" class="choice-option"><input v-model="selected" type="radio" :name="`${artifactId}:${questionIndex}`" :value="option.id" /> <strong>{{ option.id }}.</strong> {{ option.text }}</label>
    </fieldset>
    <div class="answer-actions"><el-button type="primary" :disabled="!canSubmit" :loading="saving" @click="submit">提交并判分</el-button><span role="status">{{ pending ? '提交待确认' : dirty ? '有未提交的选择' : latest ? `已保存第 ${latest.version} 版` : '尚未选择，未判分' }}</span><el-button v-if="latest" :loading="loadingHistory" @click="showHistory()">修改记录</el-button></div>
    <article v-if="latest?.choice_result" class="choice-result" aria-label="选择题判分结果" aria-live="polite">
      <h4>第 {{ latest.version }} 版 · {{ latest.choice_result.is_correct ? '正确' : '错误' }}</h4>
      <p>结果按本题答案判定。</p><p>本版选择：{{ latest.selected_option_id }}. {{ optionText(latest.selected_option_id!) }}</p>
      <p v-if="pending">以下结果对应已保存第 {{ latest.version }} 版。</p>
      <p v-else-if="dirty">以下结果仅对应已保存第 {{ latest.version }} 版；当前选择尚未提交。</p>
      <p class="correct-option">正确选项：{{ latest.choice_result.correct_option_id }}. {{ optionText(latest.choice_result.correct_option_id) }}</p>
      <div v-for="citation in latest.choice_result.citations" :key="citation.evidence_id" class="choice-source"><blockquote>{{ citation.text }}</blockquote><el-button @click="emit('seek', citation.start_ms, { evidenceId: citation.evidence_id, revision: sourceRevision })">{{ formatMillisRange(citation.start_ms, citation.end_ms) }} · 回看判分依据</el-button></div>
    </article>
    <p v-if="message" role="status" class="submission-status">
      <strong v-if="pending">已提交 {{ optionLetter(pending.submitted) }}。<template v-if="pending.submitted !== selected">当前选择 {{ optionLetter(selected) }} 尚未提交。</template></strong>
      {{ message }}
      <button v-if="pending && !saving" type="button" @click="reconcile">核对提交状态</button>
    </p>
    <div v-if="history" class="answer-history"><h4>已保存的选择</h4><article v-for="entry in history" :key="entry.attempt_id"><strong>第 {{ entry.version }} 版 · {{ entry.selected_option_id }} · {{ entry.choice_result ? (entry.choice_result.is_correct ? '正确' : '错误') : '未判分' }}</strong><p>{{ entry.answer_text }}</p>
        <RememberTopic v-if="allowPlan && !pending && latest?.attempt_id !== entry.attempt_id" :attempt="entry" :revision="sourceRevision" />
      </article><el-button v-if="nextBefore" :loading="loadingHistory" @click="showHistory(true)">更早的修改</el-button></div>
  </div>
</template>
<style scoped>
.submission-status { font-size: 14px; }
.submission-status strong { display: block; }
.submission-status button { display: block; padding: 8px 0; color: var(--color-brand-strong); background: none; border: 0; cursor: pointer; font-weight: 650; }

.practice-choice { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; } fieldset { display: grid; gap: 10px; border: 1px solid var(--color-border); border-radius: var(--radius-sm); padding: 12px; min-width: 0; } legend { font-size: 13px; } .choice-option { display: flex; gap: 8px; padding: 10px; border-radius: var(--radius-sm); background: var(--color-canvas); line-height: 1.7; overflow-wrap: anywhere; } .choice-option strong { flex-shrink: 0; white-space: nowrap; } .choice-option input { flex-shrink: 0; margin-top: 6px; } .answer-actions { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; } .choice-result,.answer-history { padding: 14px; border: 1px solid var(--color-border); border-radius: var(--radius-sm); } p,blockquote { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; } blockquote { border-left: 3px solid var(--color-border); padding-left: 12px; margin: 10px 0; }

.choice-lesson fieldset { padding: 0; margin: 0; border: 0; gap: 8px; }
.choice-lesson .choice-option { align-items: center; gap: 11px; padding: 10px 12px; min-height: 46px; border: 1px solid var(--color-border); border-radius: 9px; background: var(--color-canvas); cursor: pointer; }
.choice-lesson .choice-option.selected { background: var(--color-brand-soft); border-color: var(--color-brand); }
.choice-lesson .choice-option strong { width: 24px; height: 24px; display: inline-grid; place-items: center; border-radius: 6px; font-size: 13px; color: var(--color-brand); }
.choice-lesson .selected strong { color: white; background: var(--color-brand); }
.choice-lesson .choice-option input { margin: 0 0 0 auto; accent-color: var(--color-brand); }
.choice-lesson button { border: 0; border-radius: 7px; background: transparent; color: var(--color-brand); padding: 7px 9px; font: inherit; font-weight: 650; cursor: pointer; }
.choice-lesson .choice-submit { display: flex; justify-content: space-between; align-items: center; padding: 12px; background: var(--color-brand); color: white; min-height: 46px; }
.choice-lesson .choice-submit:disabled { background: var(--color-surface-subtle); color: var(--color-ink-soft); cursor: default; }
.choice-lesson .choice-result { background: var(--color-evidence-surface); }
.choice-lesson .choice-result.correct { background: var(--color-success-surface); border-color: var(--color-success); }
.choice-lesson .choice-result h4 { margin: 0; }
.choice-lesson .choice-result p { margin: 5px 0; }
.choice-lesson .choice-result, .choice-lesson .submission-status { scroll-margin-top: var(--lesson-sticky-height, 72px); }
.choice-lesson .choice-result :deep(.source-links) { margin-block: 10px 4px; }
.choice-lesson .choice-result :deep(.course-source) { background: var(--color-surface); }
.choice-lesson summary { cursor: pointer; color: var(--color-brand); }
</style>
