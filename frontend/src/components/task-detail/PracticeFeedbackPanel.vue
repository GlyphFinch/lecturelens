<script setup lang="ts">
import { revealLessonItem } from "./lessonScroll";
import { fragments } from "./sourceFragments";
import { usePlan } from "./learningPlan";
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { modelError } from "../../api/models";
import { studyCommand } from "../../api/study";
import type { FeedbackNote, StudyAttempt, StudyCommand, StudyFeedbackRun, StudyResponse } from "../../api/study";
import StudyApprovalPanel from "./StudyApprovalPanel.vue";
import LessonAnswer from "./LessonAnswer.vue";
import { randomUuid } from "../../utils/randomUuid";
import { formatMillisToClock, formatMillisRange } from "../../utils/time";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";

import type { EvidenceSeekContext } from "./evidenceSeekGuard";

const props = defineProps<{
  readOnly?: boolean; single?: boolean; studyMode?: string;
  sourceRevision?: number;
  taskId: string; sessionId: string; runId: string; artifactId: string; questionIndex: number;
  answerDirty?: boolean; approvalRequired?: boolean; enabled: boolean; attempt?: StudyAttempt; initial?: StudyFeedbackRun; history?: StudyFeedbackRun[];
}>();
const emit = defineEmits<{ seek: [startMillis: number, context: EvidenceSeekContext]; revise: []; draftChange: [dirty: boolean]; accessFailure: []; progressChange: [] }>();
const currentRun = ref<StudyFeedbackRun>();
const feedbackElement = ref<HTMLElement>();
const previewRun = ref<StudyFeedbackRun>();
const observedRuns = ref<StudyFeedbackRun[]>([]);
const approval = ref<StudyResponse["approval"]>(null);
const starting = ref(false);
const savingNote = ref(false);
const message = ref("");
const noteText = ref("");
const plan = usePlan();
const disposition = ref<FeedbackNote["disposition"]>("disputed");
const noteLabel = { disputed: "反馈不准确", acknowledged: "已核对", revisit: "这一步想再练" };
const notes = ref<FeedbackNote[] | null>(null);
const nextBefore = ref<number | null>(null);
const loadingNotes = ref(false);
let generation = 0;
let readSequence = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let pendingStart: StudyCommand | null = null;
const checkingReceipt = ref(false);
let pendingNote: StudyCommand | null = null;
const active = computed(() => currentRun.value && ["queued", "running", "awaiting_approval"].includes(currentRun.value.status));
const feedback = computed(() => currentRun.value?.feedback);
const canRevisit = computed(() => plan?.enabled.value && plan.list.value?.revision === props.sourceRevision
  && feedback.value?.content.mode === "real" && feedback.value.content.kind === "guidance"
  && !!feedback.value.content.observations?.length);
watch(() => feedback.value?.note?.note_id, (id, before) => {
  // A lost write receipt can also be reconciled by READ. Do not rely on a
  // successful POST, or modify a cached rating or due date in the browser.
  if (id && id !== before && !props.readOnly && plan?.enabled.value &&
      plan.list.value?.revision === props.sourceRevision) void plan.refresh();
});
// Focus stays on the feedback region while its submit button is replaced.
// A late result must not take someone away from their next edit or another tab.
watch(() => feedback.value?.feedback_id, id => {
  disposition.value = "disputed";
  const region = feedbackElement.value;
  if (id && props.single && region && document.activeElement === region &&
      feedback.value?.attempt_id === props.attempt?.attempt_id) {
    revealLessonItem(region);
  }
}, { flush: "post" });
const replaySource = computed(() => {
  const content = feedback.value?.content;
  const first = content?.observations?.[0];
  const id = first?.evidence_ids?.[0] ?? first?.evidence_id;
  return id && content?.citations.find(citation => citation.evidence_id === id && citation.start_ms >= 0);
});
const noteDirty = computed(() => Boolean(noteText.value.trim()) && (noteText.value !== feedback.value?.note?.note_text
  || disposition.value !== feedback.value?.note?.disposition));
watch(noteDirty, value => emit("draftChange", value), { immediate: true });
const historyRuns = computed(() => {
  const rows = new Map((props.history ?? []).map(row => [row.run_id, row]));
  for (const row of observedRuns.value) rows.set(row.run_id, row);
  if (currentRun.value) rows.set(currentRun.value.run_id, currentRun.value);
  return [...rows.values()].filter(row => row.question_index === props.questionIndex);
});
const assessed = computed(() => props.single && historyRuns.value.some(row =>
  row.attempt_id === props.attempt?.attempt_id && (row.status === "succeeded" || row.resend_blocked)));
const offerFeedback = computed(() => !checkingReceipt.value && props.enabled && !props.readOnly && (!props.single || (!assessed.value && !active.value)));
const historyStatus = { awaiting_approval: "等待发布审批", queued: "等待开始", running: "进行中", succeeded: "已完成", cancelled: "已取消", failed: "未完成", budget_exceeded: "达到执行上限" };
const scope = () => ({ session_id: props.sessionId, run_id: props.runId, artifact_id: props.artifactId, question_index: props.questionIndex });

watch(() => [props.taskId, props.sessionId, props.runId, props.artifactId, props.questionIndex], () => {
  previewRun.value = undefined;
  generation++; clearTimeout(timer); checkingReceipt.value = false; pendingStart = null; pendingNote = null;
  observedRuns.value = []; currentRun.value = props.initial; starting.value = false; savingNote.value = false;
  message.value = ""; noteText.value = ""; notes.value = null; nextBefore.value = null;
  if (active.value || currentRun.value?.status === "awaiting_approval") schedule();
  else if (props.readOnly && currentRun.value) void refresh();
}, { immediate: true });
watch(() => props.initial, value => {
  // A parent progress refresh must not switch back to the newest assessment while reading an earlier version.
  if (props.single && currentRun.value && currentRun.value.run_id !== value?.run_id) return;
  if (value && !starting.value && !active.value && !noteDirty.value) currentRun.value = value;
  if (props.readOnly && value) void refresh();
  if (active.value) schedule();
});
watch(() => [currentRun.value?.run_id, currentRun.value?.status, feedback.value?.feedback_id, feedback.value?.note?.version].join(":"), () => { if (!props.readOnly) emit("progressChange"); });
onBeforeUnmount(() => { generation++; clearTimeout(timer); });

function rememberRun() {
  if (currentRun.value) observedRuns.value = [...observedRuns.value.filter(row => row.run_id !== currentRun.value!.run_id), currentRun.value].slice(-20);
}
async function changeFeedback(event: Event) {
  const select = event.target as HTMLSelectElement;
  const selected = select.value;
  select.value = currentRun.value?.run_id ?? "";
  await selectRun(selected);
}
async function selectRun(id: string) {
  if (checkingReceipt.value) return;
  if (starting.value || savingNote.value || loadingNotes.value) { message.value = "正在保存或读取记录，请完成后再打开反馈。"; return; }
  const selected = historyRuns.value.find(row => row.run_id === id);
  if (!selected) return;
  if (selected.run_id === currentRun.value?.run_id) { await refresh(); return; }
  if (active.value) {
    if (selected.status === "succeeded" && selected.feedback) previewRun.value = { ...selected };
    else message.value = "新版反馈仍在执行，仅可只读打开已完成反馈。";
    return;
  }
  if (noteDirty.value && !window.confirm("切换反馈会放弃本页未保存的核对文字。确定继续吗？")) return;
  rememberRun(); generation++; clearTimeout(timer);
  currentRun.value = selected; pendingStart = null; pendingNote = null;
  noteText.value = ""; notes.value = null; nextBefore.value = null; message.value = "";
  await refresh();
}

function schedule() {
  clearTimeout(timer);
  timer = setTimeout(() => { void refresh(); }, 1500);
}
async function refresh() {
  if (!currentRun.value) return;
  const current = generation; const id = currentRun.value.run_id; const request = ++readSequence;
  try {
    const result = await studyCommand(props.taskId, { operation: "READ", session_id: props.sessionId, run_id: id });
    if (current !== generation || request !== readSequence || currentRun.value?.run_id !== id) return;
    const hadDraft = noteDirty.value;
    const priorNoteVersion = feedback.value?.note?.version ?? 0;
    if (result.run) currentRun.value = { ...currentRun.value, status: result.run.status, error_code: result.run.error_code, resend_blocked: result.run.resend_blocked, feedback: result.feedback ?? null };
    approval.value = result.approval ?? null;
    const changedNote = priorNoteVersion !== (feedback.value?.note?.version ?? 0);
    if (changedNote) { notes.value = null; pendingNote = null; }
    message.value = hadDraft && changedNote ? "服务器核对记录已更新；本页未保存文字已保留，请核对后再保存。" : "";
  } catch (error) {
    if (current === generation && request === readSequence) {
      const status = (error as { response?: { status?: number } })?.response?.status;
      if (status && [401, 403, 404, 409].includes(status) && currentRun.value) {
        currentRun.value = { ...currentRun.value, status: "failed", error_code: "COURSE_UNAVAILABLE_OR_CHANGED", feedback: null };
        notes.value = null; approval.value = null;
        if (mayHaveLostCourseAccess(error)) emit("accessFailure");
        message.value = "课程、会话或登录状态已变化，请重新打开课程。";
      } else message.value = "反馈连接暂时中断，正在恢复。";
    }
  }
  finally { if (current === generation && request === readSequence && active.value) schedule(); }
}
// A missing response does not tell us whether the model was called. Match
// both the request and saved attempt before displaying any recovered advice.
async function checkReceipt() {
  const command = pendingStart;
  if (!command || !checkingReceipt.value || starting.value) return;
  const current = generation;
  starting.value = true;
  try {
    const result = await studyCommand(props.taskId, { ...scope(), operation: "READ" });
    if (current !== generation) return;
    const recovered = result.feedback_runs?.find(row => row.request_key === command.request_key
      && row.attempt_id === command.attempt_id && row.question_index === props.questionIndex);
    if (!recovered) return;
    rememberRun();
    currentRun.value = recovered;
    previewRun.value = undefined;
    pendingNote = null;
    noteText.value = "";
    notes.value = null;
    pendingStart = null;
    checkingReceipt.value = false;
    message.value = "";
    if (active.value) schedule();
  } catch (failure) {
    if (current === generation && mayHaveLostCourseAccess(failure)) emit("accessFailure");
  } finally { if (current === generation) starting.value = false; }
}
async function start() {
  if (!offerFeedback.value || props.answerDirty || noteDirty.value) return;
  if (!props.enabled || !props.attempt || active.value || currentRun.value?.status === "awaiting_approval" || starting.value || savingNote.value) return;
  const current = generation;
  const answer = props.attempt;
  if (!pendingStart || pendingStart.attempt_id !== answer.attempt_id) pendingStart = {
    ...scope(), operation: "START_FEEDBACK", attempt_id: answer.attempt_id, request_key: randomUuid(), approval_required: props.approvalRequired ?? false,
  };
  const command = pendingStart;
  if (props.single) feedbackElement.value?.focus({ preventScroll: true });
  starting.value = true; message.value = "";
  try {
    const result = await studyCommand(props.taskId, command);
    if (current !== generation) return;
    if (result.run) {
      rememberRun();
      previewRun.value = undefined;
      currentRun.value = { run_id: result.run.run_id, status: result.run.status, error_code: result.run.error_code, resend_blocked: result.run.resend_blocked,
        attempt_id: answer.attempt_id, answer_version: answer.version, question_index: props.questionIndex, feedback: result.feedback ?? null };
      pendingStart = null; pendingNote = null; noteText.value = ""; notes.value = null;
      if (active.value) schedule();
    }
  } catch (failure) {
    if (current !== generation) return;
    if (mayHaveLostCourseAccess(failure)) emit("accessFailure");
    const status = (failure as { response?: { status?: number } })?.response?.status;
    if (status && status < 500 && status !== 408) {
      message.value = modelError(failure, "检查未完成，已保存作答仍可查看。");
      return;
    }
    message.value = "反馈请求尚未确认。核对记录不会再次发送作答。";
    checkingReceipt.value = true;
    starting.value = false;
    await checkReceipt();
  } finally { if (current === generation) starting.value = false; }
}
async function cancel() {
  readSequence++;
  if (!currentRun.value || !active.value) return;
  const current = generation;
  try {
    const result = await studyCommand(props.taskId, { operation: "CANCEL", session_id: props.sessionId, run_id: currentRun.value.run_id });
    if (current === generation && result.run && currentRun.value) {
      currentRun.value = { ...currentRun.value, status: result.run.status, error_code: result.run.error_code, resend_blocked: result.run.resend_blocked, feedback: result.feedback ?? null }; clearTimeout(timer);
    }
  } catch (failure) { if (current === generation) { message.value = "取消未确认，请重试。"; if (mayHaveLostCourseAccess(failure)) emit("accessFailure"); if (active.value) schedule(); } }
}
async function saveNote() {
  if (disposition.value === "revisit" && !canRevisit.value) return;
  if (props.readOnly || !feedback.value || !currentRun.value || !noteText.value.trim() || noteText.value.length > 2000 || savingNote.value) return;
  const current = generation;
  if (!pendingNote || pendingNote.note_text !== noteText.value || pendingNote.disposition !== disposition.value) pendingNote = {
    operation: "SAVE_FEEDBACK_NOTE", session_id: props.sessionId, run_id: currentRun.value.run_id,
    feedback_id: feedback.value.feedback_id, request_key: randomUuid(), expected_version: feedback.value.note?.version ?? 0,
    note_text: noteText.value, disposition: disposition.value,
  };
  const command = pendingNote;
  readSequence++; savingNote.value = true;
  try {
    const result = await studyCommand(props.taskId, command);
    if (current !== generation || feedback.value?.feedback_id !== command.feedback_id) return;
    if (result.note) { feedback.value.note = result.note; pendingNote = null; notes.value = null; message.value = "你的核对意见已保存，原反馈和作答保持可查看。"; }
  } catch (failure) {
    if (current !== generation) return;
    if (mayHaveLostCourseAccess(failure)) emit("accessFailure");
    await refresh();
    if (current !== generation || feedback.value?.feedback_id !== command.feedback_id) return;
    const saved = feedback.value?.note;
    if (saved?.note_text === command.note_text && saved?.disposition === command.disposition && saved?.version === (command.expected_version ?? 0) + 1) {
      pendingNote = null; message.value = "核对意见已保存。";
    } else {
      if (saved && saved.version !== command.expected_version) pendingNote = null;
      message.value = "核对意见保存未确认，请查看最新记录后重试；你的文字仍在本页。";
    }
  } finally { if (current === generation) savingNote.value = false; }
}
async function showNotes(more = false) {
  if (!feedback.value || !currentRun.value || loadingNotes.value) return;
  const current = generation; const feedbackId = feedback.value.feedback_id; loadingNotes.value = true;
  try {
    const result = await studyCommand(props.taskId, { operation: "FEEDBACK_NOTES", session_id: props.sessionId,
      run_id: currentRun.value.run_id, feedback_id: feedback.value.feedback_id, ...(more && nextBefore.value ? { before_version: nextBefore.value } : {}) });
    if (current === generation && feedback.value?.feedback_id === feedbackId) { notes.value = [...(more ? notes.value ?? [] : []), ...result.notes ?? []]; nextBefore.value = result.next_before_version ?? null; }
  } catch (failure) { if (current === generation) { message.value = "核对记录暂不可用，请重试。"; if (mayHaveLostCourseAccess(failure)) emit("accessFailure"); } }
  finally { if (current === generation) loadingNotes.value = false; }
}
async function showFeedback(row: StudyFeedbackRun) {
  if (row.question_index !== props.questionIndex) return;
  observedRuns.value = [...observedRuns.value.filter(item => item.run_id !== row.run_id), row];
  await selectRun(row.run_id);
  await nextTick();
  // Another navigation may hide this question while its feedback READ is pending.
  if (feedbackElement.value?.closest('.practice-question')?.classList.contains('is-current') === false) return;
  revealLessonItem(feedbackElement.value);
  feedbackElement.value?.focus({ preventScroll: true });
}
defineExpose({ showFeedback });
</script>

<template>
  <section ref="feedbackElement" class="practice-feedback" :class="{ 'single-feedback': single }" tabindex="-1" :aria-label="`第 ${questionIndex + 1} 题证据反馈`">
    <label v-if="historyRuns.length > 1" class="feedback-history">最近反馈
      <select :value="currentRun?.run_id" :aria-label="`第 ${questionIndex + 1} 题反馈记录`" :disabled="checkingReceipt || Boolean(active) || starting || savingNote || loadingNotes" @change="changeFeedback">
        <option v-for="(previous, index) in historyRuns" :key="previous.run_id" :value="previous.run_id">{{ index + 1 }} · 第 {{ previous.answer_version }} 版作答 · {{ historyStatus[previous.status] }}</option>
      </select>
    </label>
    <el-button v-if="checkingReceipt" :loading="starting" @click="checkReceipt">核对反馈记录</el-button>
    <div v-if="offerFeedback || active || answerDirty || !single" class="feedback-actions">
      <div v-if="single && offerFeedback && attempt && !answerDirty" class="saved-version">
        <strong>检查第 {{ attempt.version }} 版</strong>
        <span>仅使用这次保存的作答</span>
      </div>
      <el-button v-if="offerFeedback" :type="single || !feedback ? 'primary' : 'default'" :disabled="noteDirty || answerDirty || !attempt || Boolean(active) || currentRun?.status === 'awaiting_approval' || starting || savingNote" :loading="starting" @click="start">{{ single ? '检查我的思路' : currentRun ? '重新获取证据反馈' : '获取证据反馈' }}</el-button>
      <span v-if="noteDirty && offerFeedback" role="status">请先保存或清空核对意见。</span>
      <span v-else-if="single && answerDirty" role="status">保存修改后可以检查新版本。</span>
      <span v-else-if="answerDirty" role="status">请先保存本页修改，再获取新版反馈；下方已有反馈仍对应其已保存版本。</span>
      <span v-else-if="!single && attempt && offerFeedback" class="feedback-version">将使用已保存第 {{ attempt.version }} 版作答</span>
      <span v-if="!attempt">先保存作答，再结合课程证据获取建议。</span>
      <span v-if="active" role="status">{{ currentRun?.status === 'awaiting_approval' ? '等待发布审批' : single ? '正在对照课程原文检查第 ' + currentRun?.answer_version + ' 版作答…' : '正在阅读证据并复核反馈…' }}</span>
      <el-button v-if="active" @click="cancel">取消反馈</el-button>
    </div>
    <small v-if="single && offerFeedback && studyMode !== 'mock'">检查会将本版作答、题目和引用原文发送给练习模型。</small>
    <StudyApprovalPanel v-if="currentRun?.status === 'awaiting_approval' && approval" :task-id="taskId" :session-id="sessionId" :run-id="currentRun.run_id" :approval="approval" @decided="refresh" />
    <p v-if="currentRun?.error_code?.startsWith('MODEL_TRIAL_')" role="status">{{ modelError(new Error(currentRun.error_code)) }}已保存作答不受影响。</p>
    <p v-else-if="!enabled && currentRun?.status === 'failed' && !currentRun.resend_blocked" role="status">本次检查未完成，仍可查看已保存的作答。</p>
    <p v-else-if="currentRun && ['failed', 'cancelled', 'budget_exceeded'].includes(currentRun.status)" role="status">{{ single && currentRun.resend_blocked ? '本次检查已停止。为避免重复调用，本版作答不会再次发送。' : currentRun.status === 'cancelled' ? '反馈已取消。' : '本次未完成可靠反馈，可以重试。' }}已保存作答不受影响。</p>
    <article v-if="feedback" :key="feedback.feedback_id" aria-live="polite">
      <h4>第 {{ feedback.answer_version }} 版作答的证据反馈</h4>
      <p v-if="feedback.content.mode === 'mock'">演示反馈，不代表模型判断。</p>
      <p v-else-if="!single">实验阶段的学习建议，可核对和更正，不作为成绩或掌握程度记录。</p>
      <p v-if="attempt && feedback.attempt_id !== attempt.attempt_id" role="status">你已保存新版作答，下面反馈仅对应旧版。</p>
      <el-button v-if="!single" @click="$emit('revise')">修订本题作答</el-button>
      <details><summary>查看本次反馈对应的作答</summary><p>{{ feedback.answer_text }}</p></details>
      <p v-if="feedback.content.kind === 'insufficient_evidence'">{{ feedback.content.reason }}</p>
      <p v-if="feedback.content.human_guidance">人工修改建议：{{ feedback.content.human_guidance }}</p>
      <div v-for="(item, index) in feedback.content.observations" :key="index" class="feedback-observation">
        <p v-if="single && feedback.content.mode === 'real' && item.action === 'revise'">先复查这一步。后面的结论也可能受它影响。</p>
        <p v-else-if="single && feedback.content.mode === 'real' && item.action === 'clarify'">这里还缺少推理依据。试着补上中间一步。</p>
        <blockquote v-if="single" class="learner-quote">{{ item.learner_quote }}</blockquote>
        <p v-else>你的表述：“{{ item.learner_quote }}”</p>
        <div class="observation-text"><LessonAnswer :text="item.observation" /></div>
        <div class="next-step"><strong>{{ single ? (item.action === 'retain' ? '试着自检' : '想一想') : '下一步' }}</strong>　<LessonAnswer :text="item.next_step" /></div>
        <details :open="!single && (item.evidence_ids?.length ?? 1) === 1">
          <summary>查看课程证据（{{ item.evidence_ids?.length ?? 1 }} 段）</summary>
          <blockquote><template v-for="(part, i) in fragments(item.evidence_quote, item.method_quote ? [item.method_quote] : [])" :key="i"><mark v-if="part.cited">{{ part.value }}</mark><template v-else>{{ part.value }}</template></template></blockquote>
          <template v-for="(id, citationIndex) in item.evidence_ids ?? [item.evidence_id]" :key="id">
            <el-button v-for="citation in feedback.content.citations.filter(c => c.evidence_id === id)" :key="citation.evidence_id" text @click="$emit('seek', citation.start_ms, { evidenceId: id, revision: sourceRevision })">
              {{ (item.evidence_ids?.length ?? 1) > 1 ? `回看课程证据 ${citationIndex + 1}` : '回看这段课程证据' }} · {{ formatMillisRange(citation.start_ms, citation.end_ms) }} · 片段起点
            </el-button>
          </template>
        </details>
      </div>
      <details v-if="!feedback.content.observations?.length && feedback.content.citations.length" class="feedback-sources" open>
        <summary>反馈使用的课程材料（不代表已判断作答）</summary>
        <div v-for="citation in feedback.content.citations" :key="citation.evidence_id">
          <blockquote>{{ citation.text }}</blockquote>
          <el-button text @click="$emit('seek', citation.start_ms, { evidenceId: citation.evidence_id, revision: sourceRevision })">回看这段课程证据</el-button>
        </div>
      </details>
      <div v-if="single && !readOnly" class="coach-actions">
        <el-button v-if="replaySource" @click="$emit('seek', replaySource.start_ms, { evidenceId: replaySource.evidence_id, revision: sourceRevision })">
          回看原句 {{ formatMillisToClock(replaySource.start_ms).replace(/^00:/, '') }}
        </el-button>
        <el-button type="primary" @click="$emit('revise')">回到我的作答</el-button>
        <small v-if="feedback.content.mode !== 'mock'">AI 建议，仅供自查</small>
      </div>
      <div v-if="feedback.note" class="feedback-note">
        <strong>{{ feedback.note.disposition === "disputed" ? "你已标记反馈不准确" : feedback.note.disposition === "revisit" ? "你标记了「这一步想再练」" : "你已核对反馈" }}</strong>
        <p>{{ feedback.note.note_text }}</p>
      </div>
      <details v-if="!readOnly && !checkingReceipt && !starting"><summary>核对或更正反馈</summary>
        <label>核对结果 <select v-model="disposition" :disabled="savingNote">
          <option value="disputed">反馈不准确</option><option value="acknowledged">已核对</option>
          <option v-if="canRevisit || disposition === 'revisit'" value="revisit" :disabled="!canRevisit">这一步想再练</option>
        </select></label>
        <p v-if="disposition === 'revisit' && !canRevisit" role="alert">请先刷新复习计划再保存。</p>
        <p v-else-if="disposition === 'revisit'">把第 {{ feedback.answer_version }} 版作答加入计划后，你的备注会提醒你下次巩固这一步。复习日期不变，备注不会发给模型。</p>
        <p v-else-if="feedback.note?.disposition === 'revisit'">保存新的核对意见会撤回这条提醒，保留原记录。</p>
        <el-input v-model="noteText" type="textarea" :rows="2" maxlength="2000" :disabled="savingNote"
          :placeholder="disposition === 'revisit' ? '下次想自己推到哪一步？' : '说明你核对到的问题或更正依据。'" aria-label="反馈核对意见" />
        <el-button :disabled="!noteText.trim() || savingNote || (disposition === 'revisit' && !canRevisit)" :loading="savingNote" @click="saveNote">保存核对意见</el-button>
        <el-button v-if="feedback.note" :loading="loadingNotes" @click="showNotes()">核对记录</el-button>
        <div v-if="notes"><p v-for="note in notes" :key="note.note_id">第 {{ note.version }} 版 · {{ noteLabel[note.disposition] }}　{{ note.note_text }}</p><el-button v-if="nextBefore" @click="showNotes(true)">更早的核对记录</el-button></div>
      </details>
    </article>
    <aside v-if="previewRun" class="feedback-preview" aria-label="旧版反馈只读预览">
      <p>正在只读查看旧版反馈；新版反馈继续执行，本页核对草稿保留。</p>
      <el-button @click="previewRun = undefined">关闭旧版反馈</el-button>
      <PracticeFeedbackPanel :key="previewRun.run_id" :read-only="true" :single="single" :enabled="false" :task-id="taskId" :session-id="sessionId" :run-id="runId" :artifact-id="artifactId" :question-index="questionIndex" :source-revision="sourceRevision" :initial="previewRun" :attempt="attempt" @seek="(milliseconds, context) => $emit('seek', milliseconds, context)" @revise="$emit('revise')" @access-failure="$emit('accessFailure')" />
    </aside>
    <p v-if="message" role="status">{{ message }}</p>
  </section>
</template>

<style scoped>
.practice-feedback { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; border-top: 1px solid var(--color-border); padding-top: 12px; scroll-margin-top: calc(var(--header-height) + 92px); }
.single-feedback, .single-feedback > *, .single-feedback select { min-width: 0; max-width: 100%; }
.single-feedback .feedback-observation { border: 0; padding: 0; margin: 10px 0; }
.single-feedback .feedback-actions { justify-content: space-between; }
.saved-version { display: grid; gap: 3px; font-size: 14px; }
.saved-version span { font-size: 12px; color: var(--color-ink-soft); }
.single-feedback .coach-actions :deep(.el-button) { margin: 0; padding-inline: 11px; }
.single-feedback .learner-quote { color: var(--color-ink-soft); border-color: var(--color-brand); }
.single-feedback .next-step { margin-block: 10px; }
.single-feedback .next-step strong { color: var(--color-brand); }
.single-feedback .coach-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin: 12px 0; color: var(--color-ink-soft); }
.practice-feedback :deep(.el-button.is-text) { margin: 0; max-width: 100%; white-space: normal; height: auto; text-align: left; line-height: 1.5; }
.practice-feedback :deep(.el-button.is-text > span) { min-width: 0; overflow-wrap: anywhere; }
.feedback-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
p, blockquote, .observation-text, .next-step { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; }
blockquote { margin: 8px 0; border-left: 3px solid var(--color-border); padding-left: 12px; }
.feedback-note { background: var(--color-canvas); padding: 12px; }
summary { cursor: pointer; color: var(--color-brand-strong); padding-block: 6px; }
select {
  max-width: 100%; margin-block: 8px; padding: 9px 10px; font-size: 14px; background: white;
  border: 1px solid var(--color-border-strong); border-radius: var(--radius-sm); color: var(--color-ink);
}
.feedback-history { display: grid; font-size: 14px; }
.single-feedback .next-step { padding: 10px 12px; background: var(--color-brand-soft); border-radius: var(--radius-sm); }
.single-feedback article p { margin-block: 8px; }
.single-feedback article > [role=status] { color: var(--color-warning); background: var(--color-evidence-surface); padding: 8px; }
.feedback-note { border-radius: var(--radius-sm); }


.practice-feedback article { padding: 14px; border: 1px solid var(--color-border); border-radius: var(--radius-md); background: var(--color-surface-subtle); }
.practice-feedback h4 { color: var(--color-ink); margin-block: 0 8px; }
mark { color: inherit; background: #ffebae; border-radius: 3px; }
.feedback-version { font-size: 12px; color: var(--color-ink-soft); }
.feedback-observation { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--color-border); }
</style>
