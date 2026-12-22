<script setup lang="ts">
import LessonAnswer from "./LessonAnswer.vue";
import CopyLessonText from "./CopyLessonText.vue";
import RememberTopic from "./RememberTopic.vue";
import { revealLessonItem } from "./lessonScroll";
import { computed, nextTick, onActivated, onBeforeUnmount, ref, watch } from "vue";
import { pendingAttempt, lessonKey, readLesson, writeLesson } from "./lessonSession";
import { getEvidenceIndexStatus } from "../../api/qa";
import { evidenceIndexServable } from "./indexReadiness";
import { courseLearnable } from "./workspace";
import { studyCommand as sendStudyCommand, studyEvents, studyStatus } from "../../api/study";
import type { StudyArtifact, StudyEvent, StudyRun, PracticeQuestion, StudyAttempt, StudyResponse, StudyFeedbackRun, StudyCommand, PracticeResult } from "../../api/study";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import type { ExerciseStatus, LearningTaskPosition } from "./learningTaskPosition";
import StudyApprovalPanel from "./StudyApprovalPanel.vue";
import RunTracePanel from "./RunTracePanel.vue";
import { recruiterDemo, recruiterDemoEnabled, demoGoals } from "../../recruiterDemo";
import { practiceContinuationPlan } from "./practiceContinuation";
import PracticeSolution from "./PracticeSolution.vue";
import PracticeSourcePicker from "./PracticeSourcePicker.vue";
import PracticeResultsPanel from "./PracticeResultsPanel.vue";
import PracticeChoiceForm from "./PracticeChoiceForm.vue";
import ChoiceReviewPanel from "./ChoiceReviewPanel.vue";
import type { ChoiceReviewItem, PracticeFormat, PracticeRequest } from "../../api/study";
import PracticeAnswerForm from "./PracticeAnswerForm.vue";
import PracticeFeedbackPanel from "./PracticeFeedbackPanel.vue";
import { toUserFriendlyError } from "../../utils/errorMessage";
import { modelError } from "../../api/models";
import { formatMillisRange, formatMillisToClock } from "../../utils/time";
import { randomUuid } from "../../utils/randomUuid";

import type { ResultSubtitleSegment } from "../../types/result";
import type { EvidenceSeekContext } from "./evidenceSeekGuard";

import { MAX_SCOPE_SEGMENTS, scopeLabel, type LearningScope } from "../../api/learningScope";
const props = defineProps<{ transcript?: ResultSubtitleSegment[]; review?: string; userId?: number; taskId: string; status?: string; learningReady?: boolean | null; compact?: boolean; lesson?: boolean; demoPractice?: boolean; examplePosition?: number; learningScope?: LearningScope | null }>();
const emit = defineEmits<{ exerciseStatus: [status: ExerciseStatus]; frozenScope: [scope: LearningScope | null | undefined]; seek: [startTimeMillis: number, context: EvidenceSeekContext]; navigate: [workspace: "overview" | "content" | "flashcards"]; position: [position: LearningTaskPosition | null]; accessFailure: [] }>();
const enabled = ref<boolean | null>(null);
const readinessText = ref("课程资料正在准备，完成后即可开始学习。");
const ready = ref(false);
const directPractice = ref(false);
const loading = ref(true);
const submitting = ref(false);
const error = ref("");
const goal = ref("");
const sessionId = ref("");
const sourceRevision = ref<number>();
const courseRevision = ref<number>();
const choiceReviewVersion = ref(0);
const run = ref<StudyRun | null>(null);
const artifact = ref<StudyArtifact | null>(null);
const events = ref<StudyEvent[]>([]);
const answers = ref<PracticeQuestion[] | null>(null);
const revealing = ref(false);
const attempts = ref<StudyAttempt[]>([]);
const sessions = ref<NonNullable<StudyResponse['sessions']>>([]);
const recentRuns = ref<NonNullable<StudyResponse['runs']>>([]);
const approvalRequired = ref(false);
const practiceFormat = ref<PracticeFormat>(props.lesson && !props.demoPractice ? "single" : "open");
const single = computed(() => run.value?.practice_format === "single");
const maxGoalLength = 1000;
const pendingRequest = ref<PracticeRequest>();
let selection = 0;
const sourcePicker = ref<InstanceType<typeof PracticeSourcePicker>>();
const basis = ref<{ key: number; taskId: string; revision: number; ids: string[]; request?: PracticeRequest; stale?: boolean }>();
const studyMode = ref<string>();
const trial = ref<StudyResponse["study_trial"]>();
const trialLoading = ref(false);
const noPractice = computed(() => trial.value && ("blocked" in trial.value || trial.value.calls_left < trial.value.practice_calls));
const noFeedback = computed(() => trial.value && ("blocked" in trial.value || trial.value.calls_left < trial.value.feedback_calls));

// A cached practice panel can outlive a stop in the paired Tutor session.
onActivated(() => { if (trial.value) void refreshTrial(); });
async function refreshTrial() {
  if (trialLoading.value) return;
  const current = version;
  const previous = trial.value;
  trialLoading.value = true;
  try {
    const list = await studyCommand(props.taskId, { operation: "LIST" });
    if (current === version && previous === trial.value && list.study_trial) trial.value = list.study_trial;
  } catch {
    if (current === version) error.value = "试学次数暂时无法刷新，已保存记录不受影响。";
  } finally { if (current === version) trialLoading.value = false; }
}
function preparePractice(request: PracticeRequest) {
  if (!props.demoPractice && props.taskId === request.taskId) pendingRequest.value = request;
}
function acceptRequest(request: PracticeRequest) {
  if (props.taskId !== request.taskId) return;
  goal.value = request.question.length <= maxGoalLength ? request.question : "";
  const sources = [...new Set(request.sources.map(row => row.evidence_id))];
  // A lecture map can cite far more than one exercise permits. Offer
  // every passage and let the learner make the narrower selection.
  let ids = sources.length > MAX_SCOPE_SEGMENTS && request.origin !== "subtitle" ? [] : sources;
  if (request.origin === "review" && request.selectedSpeech) {
    const selected = [...new Set(request.selectedSpeech)];
    const allowed = new Set(request.sources.filter(line => line.source_type === "SUBTITLE").map(line => line.evidence_id));
    ids = selected.length <= MAX_SCOPE_SEGMENTS && selected.every(id => allowed.has(id)) ? selected : [];
  }
  basis.value = { key: ++selection, taskId: request.taskId, revision: request.revision, ids, request };
  pendingRequest.value = undefined;
  practiceFormat.value = "single";
}
function detachRequest() {
  basis.value = undefined;
  pendingRequest.value = undefined;
}
// This override applies to Study only. Never overwrite the shared QA selection,
// widen a restricted scope or fall back to whole-course retrieval after a reload.
function restorePracticeScope(saved: StudyRun | null) {
  const scope = saved?.learning_scope;
  if (basis.value || pendingRequest.value || props.demoPractice || saved?.practice_format !== "single"
      || scope?.kind !== "segments" || scope.policy !== "strict" || goal.value !== saved.goal) return;
  practiceFormat.value = "single";
  basis.value = { key: ++selection, taskId: props.taskId, revision: scope.revision, ids: [...scope.evidence_ids] };
}
const sourceIds = computed(() => [...new Set(basis.value?.ids)].sort());
const staleBasis = computed(() => {
  const request = basis.value;
  return Boolean(request && (request.stale || request.taskId !== props.taskId
    || request.revision !== props.learningScope?.revision || request.revision !== courseRevision.value));
});
const basisError = computed(() => {
  const request = basis.value;
  if (!request) return "";
  const scope = props.learningScope;
  if (!scope) return "请先确认课程范围。";
  if (staleBasis.value) return "课程已更新，请重新选择练习出处。";
  if (!sourceIds.value.length) return "请至少勾选一段出题原文。";
  if (sourceIds.value.length > MAX_SCOPE_SEGMENTS) return `一次最多选 ${MAX_SCOPE_SEGMENTS} 段，请取消勾选部分原文。`;
  if (scope.kind === "segments" && sourceIds.value.some(id => !scope.evidence_ids.includes(id))) {
    return "出题范围包含手动选段以外的内容。请调整默认范围，或改用原来的选段。";
  }
  return "";
});
const effectiveScope = computed<LearningScope | null | undefined>(() => {
  if (!basis.value) return props.learningScope;
  if (basisError.value) return null;
  return { version: 1, kind: "segments", policy: "strict", revision: basis.value.revision, evidence_ids: sourceIds.value };
});
defineExpose({ preparePractice });
watch(practiceFormat, value => { if (value === "choice") approvalRequired.value = false; });
const approval = ref<StudyResponse["approval"]>(null);
const feedbackEnabled = ref(false);
const feedbackRuns = ref<StudyFeedbackRun[]>([]);
const questionIndex = ref(0);
const exampleSource = computed(() => artifact.value?.citations.find(citation => citation.start_ms === props.examplePosition));
const exampleTime = computed(() => props.examplePosition === undefined ? "" : formatMillisToClock(props.examplePosition).replace(/^00:/, ""));
const resultsOpen = ref(false);
const progressRows = ref<PracticeResult[] | null>(null);
const progressLoading = ref(false);
const progressError = ref("");
let progressSequence = 0;
const continuationPlan = computed(() => practiceContinuationPlan(progressRows.value ?? [], feedbackRuns.value));
const continuation = computed(() => continuationPlan.value.continuation);
function acceptProgress(response: StudyResponse) {
  const rows = response.practice_results;
  const count = artifact.value?.questions.length ?? 0;
  const validRows = rows && rows.length === count && new Set(rows.map(row => row.question_index)).size === count
    && rows.every(row => Number.isInteger(row.question_index) && row.question_index >= 0 && row.question_index < count);
  if (!artifact.value || response.run?.run_id !== run.value?.run_id || response.artifact?.artifact_id !== artifact.value.artifact_id || !validRows) {
    progressRows.value = null;
    // Feedback and progress belong to one validated READ snapshot.
    feedbackRuns.value = [];
    progressError.value = "学习进度暂时无法读取，请刷新重试；已保存记录不受影响。";
    return false;
  }
  if (response.study_trial) trial.value = response.study_trial;
  progressRows.value = rows!; progressError.value = "";
  feedbackRuns.value = response.feedback_runs ?? [];
  observeAttempts(response.attempts ?? rows!.flatMap(row => row.attempt ? [row.attempt] : []));
  return true;
}
async function refreshProgress() {
  if (!run.value || !artifact.value) return false;
  const current = version; const request = ++progressSequence;
  const task = props.taskId; const id = run.value.run_id; const artifactId = artifact.value.artifact_id;
  progressLoading.value = true; progressError.value = "";
  try {
    const response = await studyCommand(task, { operation: "READ", session_id: sessionId.value, run_id: id });
    if (current !== version || request !== progressSequence || run.value?.run_id !== id || artifact.value?.artifact_id !== artifactId) return false;
    return acceptProgress(response);
  } catch (failure) {
    if (current === version && request === progressSequence) {
      progressRows.value = null;
      feedbackRuns.value = [];
      progressError.value = (failure as { response?: { status?: number } })?.response?.status === 409 ? "课程版本或学习记录已变化，请重新打开课程核对；已保存记录不受影响。" : "学习进度暂时无法读取，请刷新重试；已保存记录不受影响。";
      if (mayHaveLostCourseAccess(failure)) emit("accessFailure");
    }
    return false;
  } finally { if (current === version && request === progressSequence) progressLoading.value = false; }
}
async function continuePractice() {
  const expected = continuation.value; const current = version;
  if (!expected || progressLoading.value || !await refreshProgress()) return;
  if (current !== version) return;
  const next = continuation.value;
  // Recheck before navigating: another tab may have saved a different answer or note.
  if (!next || next.index !== expected.index || next.label !== expected.label || next.feedback?.run_id !== expected.feedback?.run_id) {
    progressError.value = "学习进度已更新，请按最新提示继续。";
    return;
  }
  await openResult(next.index, next.feedback ? "feedback" : "question", next.feedback);
}
function savedAttempt(value: StudyAttempt) {
  observeAttempts([value]);
  if (resultsOpen.value) void resultPanel.value?.reload();
  if (value.choice_result) choiceReviewVersion.value++;
  if (!props.lesson || !value.choice_result) void refreshProgress();
}
const resultPanel = ref<{ reload: () => Promise<void> }>();
const resultsElement = ref<HTMLElement>();
async function toggleResults() {
  if (resultsOpen.value) { await chooseQuestion(questionIndex.value); return; }
  resultsOpen.value = true;
  await nextTick();
  revealLessonItem(resultsElement.value);
  resultsElement.value?.focus({ preventScroll: true });
}
const answerForms = new Map<number, { showHistory: () => Promise<void> }>();
function observeAttempts(rows: StudyAttempt[]) {
  const latest = new Map(attempts.value.map(row => [row.question_index, row]));
  for (const row of rows) if (row.artifact_id === artifact.value?.artifact_id && row.version > (latest.get(row.question_index)?.version ?? 0)) latest.set(row.question_index, row);
  attempts.value = [...latest.values()];
}
const feedbackPanels = new Map<number, { showFeedback: (row: StudyFeedbackRun) => Promise<void> }>();
async function openResult(index: number, kind: "question" | "history" | "feedback", feedback?: StudyFeedbackRun) {
  const current = version;
  await chooseQuestion(index);
  if (current !== version) return;
  if (kind === "history") await answerForms.get(index)?.showHistory();
  if (kind === "feedback" && feedback) {
    // An older persisted result may be outside the recent-feedback window, including when generation is disabled.
    if (!feedbackPanels.has(index)) { feedbackRuns.value = [...feedbackRuns.value, feedback]; await nextTick(); }
    await feedbackPanels.get(index)?.showFeedback(feedback);
  }
}

async function seekResult(milliseconds: number, context: EvidenceSeekContext, index: number) {
  await chooseQuestion(index);
  emit("seek", milliseconds, context);
}
const newGoalOpen = ref(false);
const goalEditor = ref<HTMLDetailsElement>();
async function editGoal() {
  newGoalOpen.value = true;
  await nextTick();
  goalEditor.value?.querySelector("textarea")?.focus();
}
async function adjustSources() {
  newGoalOpen.value = true;
  await nextTick();
  await sourcePicker.value?.expand();
}
const historyElement = ref<HTMLDetailsElement>();
const historyLoaded = ref(false);
async function loadRunHistory() {
  if (historyLoaded.value || !sessionId.value) return;
  historyLoaded.value = true;
  const current = version, task = props.taskId;
  try {
    const history = await studyCommand(task, { operation: "RUNS", session_id: sessionId.value });
    if (current === version) recentRuns.value = history.runs ?? [];
  } catch {
    if (current === version) { historyLoaded.value = false; error.value = "最近的练习暂时无法打开。"; }
  }
}
function showHistory() {
  if (!historyElement.value) return;
  historyElement.value.open = true;
  revealLessonItem(historyElement.value, "nearest");
  historyElement.value.querySelector<HTMLElement>("summary")?.focus();
}
const hasDrafts = computed(() => [...Object.values(questionDrafts.value), ...Object.values(feedbackDrafts.value)].some(Boolean));
const questionPending = ref<Record<number, boolean>>({});
const pendingCount = computed(() => Object.values(questionPending.value).filter(Boolean).length);
const questionDrafts = ref<Record<number, boolean>>({});
const feedbackDrafts = ref<Record<number, boolean>>({});
const questionElements = new Map<number, HTMLElement>();
// Learning opens once subtitles are stored (RUNNING + learningReady), not only when everything finished.
const learnable = computed(() => courseLearnable(props.status, props.learningReady));
const preparing = computed(() => Boolean(props.status && !learnable.value));
let version = 0;
let controller: AbortController | null = null;
let timer: ReturnType<typeof setTimeout> | undefined;
let requestKey = "";
const unconfirmedStart = ref(false);
let requestGoal = "";
let sessionKey = "";
let cursor = 0;
watch(() => run.value?.run_id, () => { newGoalOpen.value = false; });
watch(run, value => emit("frozenScope", value ? value.learning_scope ?? null : undefined), { immediate: true });
const positionKey = computed(() => lessonKey(props.userId, props.taskId, "question", sourceRevision.value,
  sessionId.value, run.value?.run_id, artifact.value?.artifact_id));
watch([positionKey, () => artifact.value?.artifact_id], () => {
  const position = readLesson(positionKey.value);
  questionIndex.value = Number.isInteger(position) && artifact.value?.questions[position] ? position : 0;
  resultsOpen.value = false;
  questionPending.value = {}; questionDrafts.value = {}; feedbackDrafts.value = {};
});
watch(questionIndex, index => writeLesson(positionKey.value, index));
watch(() => ({ run: run.value, artifact: artifact.value, index: questionIndex.value, saved: attempts.value.length }), ({ run, artifact, index, saved }) => {
  emit("position", run ? { goal: run.goal, question: artifact?.questions[index]?.question ?? "", questionIndex: index, totalQuestions: artifact?.questions.length ?? 0, savedQuestions: saved } : null);
}, { immediate: true });

async function chooseQuestion(index: number) {
  if (!artifact.value?.questions[index]) return;
  resultsOpen.value = false;
  questionIndex.value = index;
  await nextTick();
  const question = questionElements.get(index);
  const input = question?.querySelector<HTMLElement>('textarea,input[type="radio"]');
  if (single.value) revealLessonItem(input);
  else revealLessonItem(question, props.lesson ? "nearest" : "start");
  input?.focus({ preventScroll: true });
}

async function studyCommand(task: string, command: StudyCommand) {
  const current = version;
  try { return await sendStudyCommand(task, command); }
  catch (failure) {
    if (current === version && task === props.taskId && mayHaveLostCourseAccess(failure)) emit("accessFailure");
    throw failure;
  }
}
const active = computed(() => run.value !== null && ["queued", "running", "awaiting_approval"].includes(run.value.status));
// A cached panel can contain a draft or still be restoring the last run.
watch([pendingRequest, loading, active, submitting], ([request, restoring, running, sending]) => {
  if (!request || restoring || running || sending) return;
  if (!goal.value.trim() || goal.value === run.value?.goal || goal.value === request.question) acceptRequest(request);
  if (props.lesson || request.origin === "subtitle") {
    // Verify the proposed scope before bringing up the keyboard.
    newGoalOpen.value = true;
    void nextTick(() => {
      const preview = goalEditor.value?.querySelector<HTMLElement>(".tutor-basis");
      preview?.focus({ preventScroll: true });
      // The previous exercise may still be visible. Show the draft with
      // its source selection so the learner sees what they are about to start.
      revealLessonItem(goalEditor.value);
    });
  } else void editGoal();
}, { flush: "post" });
watch(() => props.taskId, () => { detachRequest(); goal.value = ""; studyMode.value = undefined; trial.value = undefined; });
const directReady = computed(() => {
  const scope = effectiveScope.value;
  return directPractice.value && practiceFormat.value === "single" && scope?.kind === "segments"
    && scope.policy === "strict" && scope.revision === courseRevision.value && scope.evidence_ids.length > 0;
});
const canStart = computed(() => !unconfirmedStart.value && !noPractice.value && !pendingRequest.value && effectiveScope.value !== null && enabled.value && (ready.value || directReady.value) && !active.value && !submitting.value && goal.value.trim().length > 0);
const progressText = computed(() => {
  if (!single.value || !active.value || run.value?.status === "awaiting_approval") return "";
  const stage = [...events.value].reverse().find(event => event.event_type === "model_started")?.payload.exercise_stage;
  if (stage === "solve_problem") return "正在独立求解，核对题目条件";
  if (stage === "set_problem") return "正在用课程原文设计练习";
  return run.value?.status === "queued" ? "正在等待出题" : "正在核对课程原文";
});
watch(() => run.value?.status, (status, previous) => {
  if (!single.value || !status) { emit("exerciseStatus", ""); return; }
  if (status === "queued" || status === "running") emit("exerciseStatus", "running");
  else if (status === "awaiting_approval") emit("exerciseStatus", "approval");
  else if (previous && ["queued", "running", "awaiting_approval"].includes(previous)) {
    emit("exerciseStatus", artifact.value?.questions.length ? "ready" : status === "cancelled" ? "" : "stopped");
  }
});
const insufficient = computed(() => artifact.value?.kind === "insufficient_evidence");
const stateText = computed(() => insufficient.value ? "课程证据不足，暂未出题" : ({ awaiting_approval: "等待发布审批", queued: "等待开始", running: "正在学习课程内容", succeeded: single.value ? "单题练习已生成" : "解释与练习已完成", failed: "本次执行未完成", cancelled: "已取消", budget_exceeded: "本次执行已达到时间或调用上限" })[run.value?.status ?? "queued"]);
const toolText: Record<string, string> = { create_single_exercise: "设计题目并独立求解", search_course_evidence: "查找课程证据", read_evidence_window: "补读片段上下文", check_python_example: "核算例题", create_practice_set: "生成解释与练习", create_python_practice: "生成代码练习", create_interval_practice: "生成区间练习", create_sequence_practice: "生成排序步骤练习", report_insufficient_evidence: "确认课程证据不足" };

// Reload on learnability changes only: a learnable course finishing in the background keeps the open session.
watch([() => props.taskId, () => Boolean(props.status), learnable], () => { void load(); }, { immediate: true });
onBeforeUnmount(() => { version++; controller?.abort(); clearTimeout(timer); });

async function openHistory(fresh = false, selectedSession?: string, selectedRun?: string) {
  if (submitting.value || unconfirmedStart.value) return false;
  const goalDraft = goal.value.trim() && goal.value.trim() !== (run.value?.goal ?? "");
  if ((hasDrafts.value || goalDraft) && !window.confirm("切换学习记录会离开本次未保存输入（目标、作答或核对文字）。请先保存，或确认放弃这些修改。")) return false;
  detachRequest();
  await load(fresh, selectedSession, selectedRun);
  return true;
}

async function openReviewQuestion(item: ChoiceReviewItem) {
  if (!await openHistory(false, item.session_id, item.run_id)) return;
  if (run.value?.run_id === item.run_id && artifact.value?.artifact_id === item.artifact_id) {
    await chooseQuestion(item.question_index);
  }
}

async function changeSession(event: Event) {
  const select = event.target as HTMLSelectElement;
  const selected = select.value;
  select.value = sessionId.value;
  await openHistory(false, selected);
}

async function load(fresh = false, selectedSession?: string, selectedRun?: string) {
  const current = ++version;
  const task = props.taskId;
  controller?.abort(); clearTimeout(timer);
  controller = null; cursor = 0;
  enabled.value = null; ready.value = false; directPractice.value = false; loading.value = true; error.value = "";
  progressSequence++; progressRows.value = null; progressLoading.value = false; progressError.value = "";
  trialLoading.value = false; submitting.value = false; revealing.value = false;
  sessionId.value = ""; sourceRevision.value = undefined; run.value = null; artifact.value = null; events.value = []; answers.value = null; attempts.value = [];
  unconfirmedStart.value = false; requestKey = ""; requestGoal = ""; sessionKey = randomUuid();
  recentRuns.value = []; historyLoaded.value = false;
  sessions.value = []; feedbackRuns.value = []; feedbackEnabled.value = false;
  if (selectedSession || fresh) goal.value = "";
  try {
    if (preparing.value) return;
    const [config, concurrentIndex] = props.lesson
      ? await Promise.all([studyStatus(task), getEvidenceIndexStatus(task).catch(() => undefined)])
      : [await studyStatus(task), undefined];
    if (current !== version) return;
    enabled.value = config.enabled;
    courseRevision.value = config.revision;
    if (!config.enabled) return;
    const index = concurrentIndex ?? await getEvidenceIndexStatus(task);
    if (current !== version) return;
    ready.value = evidenceIndexServable(index);
    directPractice.value = config.directPractice === true && index.revision === config.revision;
    readinessText.value = index.status === "FAILED" ? "课程资料准备失败，请查看处理进度并重试。" : index.status === "DISABLED" ? "课程检索尚未启用，请联系维护者完成配置。" : "课程资料正在准备，完成后即可开始学习。";
    if (config.enabled && !fresh) {
      const list = await studyCommand(task, { operation: "LIST" });
      if (current !== version) return;
      studyMode.value = list.mode;
      trial.value = list.study_trial;
      if (trial.value) practiceFormat.value = "single";
      sessions.value = list.sessions ?? [];
      const check = !selectedSession && props.review === "check" && props.userId
        ? pendingAttempt(props.userId, task, config.revision) : undefined;
      if (check) { selectedSession = check.session; selectedRun = check.run; }
      const candidates = selectedSession ? [selectedSession] : sessions.value.slice(0, 20).map(session => session.session_id);
      for (const candidate of candidates) {
        sessionId.value = candidate;
        sourceRevision.value = sessions.value.find(session => session.session_id === candidate)?.revision ?? config.revision;
        await refresh(current, task, undefined, selectedRun);
        if (current !== version) return;
        // Flashcard generation creates Sessions too. Automatic restore uses the bounded LIST
        // to find practice; an explicit session selection never falls back to another session.
        if (selectedSession || run.value) break;
      }
      if (check) {
        await nextTick();
        if (current !== version) return;
        if ((artifact.value as StudyArtifact | null)?.artifact_id === check.artifact) await chooseQuestion(check.index);
      }
      if (!run.value && !selectedSession) {
        sessionId.value = candidates[0] ?? "";
        sourceRevision.value = sessions.value.find(session => session.session_id === sessionId.value)?.revision;
      }
      if (sessionId.value && !props.lesson) {
        const history = await studyCommand(task, { operation: "RUNS", session_id: sessionId.value });
        if (current !== version) return;
        recentRuns.value = history.runs ?? [];
      }
    }
    if (current !== version) return;
    restorePracticeScope(run.value);
    if (active.value) connect(current, task);
  } catch (failure) {
    if (current === version) {
      error.value = toUserFriendlyError(failure, "学习助手暂不可用");
      if (mayHaveLostCourseAccess(failure)) emit("accessFailure");
    }
  }
  finally { if (current === version) loading.value = false; }
}

async function refresh(current: number, task: string, expectedKey?: string, selectedRun?: string) {
  const progressAtRead = progressSequence;
  const id = selectedRun ?? run.value?.run_id;
  const response = await studyCommand(task, { operation: "READ", session_id: sessionId.value, ...(id ? { run_id: id } : {}) });
  if (current !== version || (expectedKey && response.run?.request_key !== expectedKey)) return;
  run.value = response.run ?? null; artifact.value = response.artifact ?? null;
  approvalRequired.value = response.run?.approval_required ?? approvalRequired.value;
  approval.value = response.approval ?? null;
  observeAttempts(response.attempts ?? []);
  feedbackEnabled.value = response.feedback_enabled ?? false;
  // A completion snapshot can predate a save followed by a newer progress read,
  // including its feedback status and persisted check note.
  if (progressAtRead === progressSequence) {
    if (response.study_trial) trial.value = response.study_trial;
    if (artifact.value?.questions.length) acceptProgress(response);
  }
  if (!goal.value && run.value) goal.value = run.value.goal;
}

async function reconcileStart() {
  if (!unconfirmedStart.value || submitting.value) return;
  const current = version;
  submitting.value = true;
  try {
    await refresh(current, props.taskId, requestKey);
    if (current !== version || run.value?.request_key !== requestKey) return;
    unconfirmedStart.value = false;
    requestKey = "";
    error.value = "";
    if (active.value) connect(current, props.taskId);
  } catch { /* Keep the original unknown outcome visible. */ }
  finally { if (current === version) submitting.value = false; }
}
async function start() {
  if (!canStart.value) return;
  if (hasDrafts.value && !window.confirm("开始新的练习会离开本次未保存作答或核对文字。请先保存，或确认放弃这些修改。")) return;
  const current = ++version; const task = props.taskId; const text = goal.value.trim();
  controller?.abort(); clearTimeout(timer); revealing.value = false;
  trialLoading.value = false; submitting.value = true; error.value = ""; progressSequence++;
  function clearPrevious() {
    progressRows.value = null; progressLoading.value = false; progressError.value = "";
    artifact.value = null; answers.value = null; events.value = []; attempts.value = []; cursor = 0;
  }
  // A different tab can consume the allowance between LIST and START.
  if (!trial.value) clearPrevious();
  const selectedScope = effectiveScope.value ? JSON.parse(JSON.stringify(effectiveScope.value)) as LearningScope : undefined;
  const fingerprint=JSON.stringify([text, selectedScope, approvalRequired.value, practiceFormat.value]);
  if (requestGoal !== fingerprint || !requestKey) { requestKey = randomUuid(); requestGoal = fingerprint; }
  try {
    if (!sessionId.value) {
      const response = await studyCommand(task, { operation: "CREATE_SESSION", request_key: sessionKey });
      if (current !== version) return;
      studyMode.value = response.mode;
      sessionId.value = response.session_id!;
      sourceRevision.value = response.revision;
    }
    const response = await studyCommand(task, {
      operation: "START", session_id: sessionId.value, request_key: requestKey, goal: text,
      ...(approvalRequired.value ? { approval_required: true } : {}),
      ...(practiceFormat.value === "open" ? {} : { practice_format: practiceFormat.value }),
      ...(selectedScope ? { learning_scope: selectedScope } : {}),
    });
    if (current !== version) return;
    if (trial.value) clearPrevious();
    run.value = response.run ?? null; artifact.value = response.artifact ?? null;
    approval.value = response.approval ?? null;
    attempts.value = response.attempts ?? [];
    feedbackEnabled.value = response.feedback_enabled ?? false;
    feedbackRuns.value = response.feedback_runs ?? [];
    requestKey = "";
    if (active.value) connect(current, task);
  } catch (failure) {
    if (current === version) {
      error.value = modelError(failure, toUserFriendlyError(failure, "执行未能确认，可重试同一请求。"));
      if (trial.value) {
        const code = (failure as { response?: { data?: { message?: string } } })?.response?.data?.message;
        if (code?.startsWith("MODEL_TRIAL_")) {
          await refreshTrial();
          return;
        }
        clearPrevious();
      }
      // A lost START response may already have created a run. Recover it before allowing another start.
      if (sessionId.value) {
        const status = (failure as { response?: { status?: number } })?.response?.status;
        run.value = null;
        if (!status || status >= 500 || status === 408) {
          error.value = "出题请求尚未确认。请核对记录，避免重复出题。";
          unconfirmedStart.value = true;
          submitting.value = false;
          await reconcileStart();
        }
      }
    }
  } finally { if (current === version) submitting.value = false; }
}

function connect(current: number, task: string) {
  if (run.value?.status === "awaiting_approval") return;
  controller?.abort();
  const connection = new AbortController(); controller = connection;
  const session = sessionId.value; const id = run.value!.run_id;
  // A terminal event and EOF usually arrive together. Read one snapshot so a
  // slower duplicate cannot overwrite a later save or a newer approval state.
  let settling = false;
  async function settle() {
    if (settling || current !== version || connection.signal.aborted) return;
    settling = true;
    try {
      await refresh(current, task);
      if (current === version && !connection.signal.aborted) error.value = "";
    } catch (failure) {
      if (current === version && !connection.signal.aborted) {
        error.value = toUserFriendlyError(failure, "正在重新读取练习进度…");
      }
    }
    if (current === version && !connection.signal.aborted && active.value && run.value?.status !== "awaiting_approval") {
      timer = setTimeout(() => connect(current, task), 1500);
    }
  }
  void studyEvents(task, session, id, cursor, connection.signal, event => {
    if (settling || current !== version || connection.signal.aborted) return;
    cursor = Math.max(cursor, event.sequence);
    if (!events.value.some(e => e.sequence === event.sequence)) events.value.push(event);
    if (event.event_type === "run_started" || event.event_type === "run_resumed") run.value!.status = "running";
    if (["run_finished", "approval_waiting"].includes(event.event_type)) void settle();
  }).catch(failure => {
    if (!settling && current === version && !connection.signal.aborted) error.value = failure instanceof Error ? failure.message : "正在重新连接…";
  }).finally(settle);
}

async function cancel() {
  if (!run.value || submitting.value) return;
  const current = version; submitting.value = true;
  try {
    const response = await studyCommand(props.taskId, { operation: "CANCEL", session_id: sessionId.value, run_id: run.value.run_id });
    if (current !== version) return;
    if (response.study_trial) trial.value = response.study_trial;
    run.value = response.run ?? null; controller?.abort();
  } catch (failure) { if (current === version) error.value = toUserFriendlyError(failure, "取消未确认，请重试"); }
  finally { if (current === version) submitting.value = false; }
}

const solutionRegion = ref<HTMLElement>();
async function reveal() {
  if (!run.value || revealing.value) return;
  const current = version; revealing.value = true;
  try {
    const response = await studyCommand(props.taskId, { operation: "ANSWERS", session_id: sessionId.value, run_id: run.value.run_id });
    if (current !== version) return;
    answers.value = response.questions ?? [];
    if (single.value) {
      await nextTick();
      solutionRegion.value?.focus({ preventScroll: true });
      revealLessonItem(solutionRegion.value);
    }
  } catch (failure) { if (current === version) error.value = toUserFriendlyError(failure, "答案暂不可用"); }
  finally { if (current === version) revealing.value = false; }
}
</script>

<template>
  <section class="agent-panel workspace-panel" :class="{ 'agent-panel--compact': compact, 'has-practice': Boolean(artifact?.questions.length), 'agent-panel--lesson': lesson }" aria-labelledby="agent-title">
    <header v-if="!lesson || !artifact?.questions.length"><div class="agent-heading"><h2 id="agent-title">{{ compact && artifact?.questions.length ? artifact.title : practiceFormat === 'single' ? '随堂练习' : '解释与练习' }}</h2><button v-if="sessions.length || recentRuns.length" type="button" @click="showHistory">学习记录</button></div><p v-if="!lesson && !run && !loading">继续已保存的任务，或明确开始一次新练习。单次提问请使用课程问答。</p></header>
    <div v-if="loading" role="status">正在打开练习… <el-skeleton v-if="lesson" :rows="4" animated /></div>
    <div v-else-if="preparing" role="status"><p>课程内容尚未处理完成。请先查看处理进度，完成后即可开始学习。</p><el-button @click="$emit('navigate', 'overview')">查看处理进度</el-button></div>
    <div v-else-if="enabled === false" role="status">
      <p>学习助手尚未启用。你可以先阅读课程内容，或联系维护者启用。</p>
      <el-button @click="$emit('navigate', 'content')">阅读课程内容</el-button>
      <el-button @click="load()">重新检查</el-button>
    </div>
    <div v-else-if="enabled">
      <div v-if="!ready" role="status">
        <p v-if="directReady">整课检索暂不可用，仍可用选中的片段出单题。</p>
        <p v-else-if="directPractice">整课检索暂不可用。{{ lesson ? '在字幕中点“练这一段”，或' : '请' }}在默认范围中选择片段，限定范围后出单题。</p>
        <p v-else>{{ readinessText }}</p>
        <el-button v-if="!directReady" text @click="$emit('navigate', 'overview')">查看处理进度</el-button>
        <el-button text :disabled="submitting || unconfirmedStart" @click="load()">刷新状态</el-button>
      </div>
      <p v-if="!lesson && run?.model_mode === 'mock' && !artifact" class="mode-label">演示模式：固定测试模型，用于验证流程。</p>
      <div v-if="trial && !active" class="model-notice" role="status">
        <span v-if="'blocked' in trial">{{ modelError(new Error(trial.blocked), "试学暂不可用，请联系维护者核对。") }}</span>
        <template v-else>
          练习模型还可调用 {{ trial.calls_left }} 次。出题需 {{ trial.practice_calls }} 次，检查思路需 {{ trial.feedback_calls }} 次。
          <span v-if="noFeedback">可继续保存作答和订正。</span>
          <span v-else-if="noPractice">剩余次数可用于检查思路。</span>
        </template>
        <el-button text :disabled="trialLoading" @click="refreshTrial">刷新次数</el-button>
      </div>
      <div v-if="run && (!lesson || !artifact?.questions.length || active)" class="run-progress" :class="{ 'run-progress--ready': artifact && !insufficient, 'run-progress--insufficient': insufficient }" aria-live="polite">
        <strong>{{ compact && artifact?.questions.length && run.status === 'succeeded' ? '练习已生成' : progressText || stateText }}</strong><small v-if="!lesson && artifact && run.model_mode === 'mock'">Mock 流程测试</small>
        <template v-if="insufficient && artifact">
          <p>{{ artifact.explanation }}</p>
          <div v-if="!demoPractice" class="actions recovery-actions">
            <el-button v-if="basis && !pendingRequest" type="primary" @click="adjustSources">调整练习范围</el-button>
            <el-button @click="editGoal">编辑学习目标</el-button>
          </div>
        </template>
        <p v-if="!artifact" class="run-goal">{{ run.goal }}</p>
        <button v-if="lesson && !artifact && run.status === 'cancelled'" type="button" class="resume-goal" @click="editGoal">
          继续编辑上次目标
        </button>
        <p v-if="lesson && progressText" class="mode-label">可以继续看课或记笔记，完成后「练习」标签会提示你。</p>
        <el-button v-if="active" :disabled="submitting" @click="cancel">取消本次执行</el-button>
        <details v-if="events.length"><summary>执行进度详情</summary><ol>
          <li v-for="event in events.filter(e => ['tool_started', 'run_resumed', 'quality_checked', 'protocol_retry_scheduled'].includes(e.event_type))" :key="event.sequence">
            {{ event.event_type === 'quality_checked' ? (event.payload.accepted ? '模型复核已完成' : '草稿需要修订') : event.event_type === 'protocol_retry_scheduled' ? '模型返回格式有误，正在尝试纠正（最多一次）' : event.event_type === 'run_resumed' ? '已从保存的进度继续' : toolText[event.payload.tool ?? ''] ?? '处理学习任务' }}
          </li>
        </ol></details>
        <p v-if="run.error_code === 'COURSE_UNAVAILABLE_OR_CHANGED'">课程已更新或不可用，请检查课程后开启新会话。</p>
        <p v-else-if="trial && 'blocked' in trial && run.status === 'failed'">本次练习未完成，未发布新题。</p>
        <div v-else-if="['SINGLE_EXERCISE_OFF_GOAL', 'SINGLE_EXERCISE_REJECTED', 'MODEL_OUTPUT_TRUNCATED', 'MODEL_TOOL_CONTRACT', 'QUALITY_REPAIR_EXHAUSTED', 'EVIDENCE_SCOPE_MISMATCH'].includes(run.error_code ?? '')">
          <p v-if="run.error_code === 'SINGLE_EXERCISE_OFF_GOAL'">复核发现草稿偏离目标或提前给出了答案，已停止出题。可以写明想自己判断的那一步，保留原文重新设计。</p>
          <p v-else-if="run.error_code === 'SINGLE_EXERCISE_REJECTED'">根据引用片段无法确认题目有可靠解答，已停止出题。请选中讲解方法和条件的片段，或调整学习目标。</p>
          <p v-else-if="run.error_code === 'MODEL_OUTPUT_TRUNCATED'">模型达到输出上限，草稿不完整，没有发布练习。可把目标改成只练一个判断。编辑不会重新调用模型。</p>
          <p v-else-if="run.error_code === 'EVIDENCE_SCOPE_MISMATCH'">无法在本次课程材料中核实引用，没有发布练习。请回到课程内容，核对讲解这一步的完整原文。</p>
          <p v-else-if="run.error_code === 'QUALITY_REPAIR_EXHAUSTED'">修改后的草稿仍未通过复核，没有发布练习。可以把目标缩小到一个具体步骤。</p>
          <p v-else>模型返回的操作无法执行，已停止本次任务，没有发布练习。</p>
          <div class="actions recovery-actions">
            <el-button v-if="!demoPractice" type="primary" @click="editGoal">编辑学习目标</el-button>
            <el-button v-if="!demoPractice && basis && !pendingRequest" @click="adjustSources">调整练习范围</el-button>
            <el-button @click="$emit('navigate', 'content')">阅读课程内容</el-button>
          </div>
        </div>
        <div v-else-if="run.practice_format === 'single' && (['MODEL_TIMEOUT', 'MODEL_UNAVAILABLE', 'MODEL_OUTCOME_UNKNOWN'].includes(run.error_code ?? '') || (run.model_calls > 0 && ['cancelled', 'budget_exceeded'].includes(run.status)))">
          <p>练习已停止，已发出的模型请求可能计费。若结果未确认，系统会阻止重复发送。可以核对学习记录，或换个目标继续。</p>
          <div class="actions recovery-actions">
            <el-button @click="showHistory">核对学习记录</el-button>
            <el-button v-if="!demoPractice" @click="editGoal">编辑学习目标</el-button>
            <el-button v-if="basis && !pendingRequest" @click="adjustSources">调整练习范围</el-button>
          </div>
        </div>
        <p v-else-if="run.error_code === 'INVALID_TOOL_ARGUMENTS'">模型返回的工具或复核参数不符合要求，本次未保存产物。可检查模型兼容性后重试。</p>
        <p v-else-if="run.error_code?.startsWith('MODEL_')">{{ modelError(new Error(run.error_code), '模型调用未完成，请检查模型管理中的配置后重试。') }}</p>
        <p v-else-if="run.status === 'failed'">本次没有完成学习产物，可开启新会话重试。</p>
      </div>
      <StudyApprovalPanel v-if="run?.status === 'awaiting_approval' && approval" :task-id="taskId" :session-id="sessionId" :run-id="run.run_id" :approval="approval" @decided="async () => { await refresh(version, taskId); if (active) connect(version, taskId); }" />
      <article v-if="artifact && (!insufficient || artifact.citations.length)" class="study-artifact">
        <h3 v-if="!insufficient && (!compact || !artifact.questions.length)">{{ artifact.title }}</h3><p v-if="artifact.human_edited">说明经课程所有者人工修改。</p>
        <details v-if="!demoPractice && (!single || !artifact.questions.length)" class="artifact-explanation" :open="!artifact.questions.length"><summary>{{ insufficient ? '查看相关出处' : '阅读课程解释' }}</summary><p v-if="!insufficient" class="explanation">{{ artifact.explanation }}</p>
        <details v-if="artifact.citations.length"><summary>查看课程证据</summary>
          <div v-for="citation in artifact.citations" :key="citation.evidence_id" class="citation">
            <el-button text @click="$emit('seek', citation.start_ms, { evidenceId: citation.evidence_id, revision: sourceRevision })">{{ formatMillisRange(citation.start_ms, citation.end_ms) }} · 回看片段起点</el-button>
            <code class="evidence-id">{{ citation.evidence_id }}</code><p>{{ citation.text }}</p>
          </div>
        </details></details>
        <template v-if="artifact.questions.length">
          <section v-if="run && !demoPractice && !single" class="practice-continuation" aria-label="继续本次练习" :aria-busy="progressLoading">
            <div><strong>继续本次练习</strong><p v-if="progressLoading" role="status">正在核对已保存进度…</p><template v-else-if="progressRows"><p v-if="continuation">{{ continuation.reason }}</p><p v-else>{{ artifact.questions.some(q => q.kind === 'choice') ? '已保存作答已有判分或核对记录，可回看练习结果。' : '本次作答均已保存并有核对记录，可回看练习结果。' }}</p></template><p class="continuation-boundary">{{ artifact.questions.some(q => q.kind === 'choice') ? '继续入口依据已保存进度提示；选择题判分不代表掌握程度。' : '依据已保存记录提示，不代表答案正确。未保存文字仍保留在本页。' }}</p><p v-if="progressError" role="status">{{ progressError }}</p></div>
            <div class="continuation-actions"><el-button v-if="continuation" class="continue-practice" type="primary" :disabled="progressLoading" @click="continuePractice">{{ continuation.label }}</el-button><el-button v-else-if="progressRows && !progressLoading" @click="toggleResults">回看练习结果</el-button><button v-if="continuationPlan.revisionHintIndex !== null" class="practice-revision-hint" type="button" :disabled="progressLoading" @click="chooseQuestion(continuationPlan.revisionHintIndex)">另有 {{ continuationPlan.revisionHintCount }} 道题有订正建议</button><button class="refresh-practice-progress" type="button" :disabled="progressLoading" @click="refreshProgress">刷新学习进度</button></div>
          </section>
          <div v-if="!single && (!demoPractice || resultsOpen)" class="practice-toolbar"><el-button @click="toggleResults">{{ resultsOpen ? '返回当前题' : '练习结果' }}</el-button><p class="practice-guidance" title="仅统计已保存的作答记录，不代表掌握程度">已保存 {{ attempts.length }}/{{ artifact.questions.length }} 题<span v-if="pendingCount"> · {{ pendingCount }} 次提交待确认</span></p>
          <nav v-if="!resultsOpen || !lesson" class="question-nav" aria-label="练习题目">
            <button v-for="(_question, index) in artifact.questions" :key="index" type="button" :aria-current="questionIndex === index ? 'step' : undefined" @click="chooseQuestion(index)">第 {{ index + 1 }} 题<span v-if="questionPending[index]"> · 待确认</span><span v-else-if="questionDrafts[index]"> · 有未保存修改</span><span v-else-if="attempts.find(a => a.question_index === index)"> · 已保存</span></button>
          </nav></div>
        </template>
        <div v-if="resultsOpen && run && artifact" class="result-view" ref="resultsElement" tabindex="-1"><PracticeResultsPanel ref="resultPanel" :source-revision="sourceRevision" :lesson="lesson" :pending="questionPending" :drafts="questionDrafts" :task-id="taskId" :session-id="sessionId" :run-id="run.run_id" :artifact="artifact" @open="openResult" @observed-attempts="observeAttempts" @access-failure="$emit('accessFailure')" @seek="seekResult" /></div>
        <div v-for="(question, index) in artifact.questions" v-show="!resultsOpen && questionIndex === index" :key="index" :ref="el => { if (el) questionElements.set(index, el as HTMLElement); else questionElements.delete(index); }" class="practice-question" :class="{ 'is-current': questionIndex === index }">
          <section v-if="single" class="single-task" aria-label="随堂练习">
            <div class="question-heading">
              <h3 :id="lesson ? 'agent-title' : undefined">随堂练习
                <small v-if="lesson">{{ questionPending[index] ? '提交待确认' : !attempts.length ? '独立作答' : questionDrafts[index] ? '正在修改' : '回看与订正' }}</small>
              </h3>
              <CopyLessonText kind="题干" :text="question.question" />
            </div>
            <p v-if="artifact.human_edited">{{ artifact.explanation }}</p>
            <div class="question-text"><LessonAnswer :text="question.question" /></div>
          </section>
          <header v-else-if="lesson" class="practice-lesson-question">
            <div><span>第 {{ index + 1 }} 题</span><span>{{ index + 1 }} / {{ artifact.questions.length }} 题</span></div>
            <h3>{{ question.question }}</h3>
          </header>
          <p v-else class="question-text"><strong>{{ index + 1 }}.</strong> {{ question.question }}</p>
          <component :allow-plan="run?.model_mode === 'real'" :is="question.kind === 'choice' ? PracticeChoiceForm : PracticeAnswerForm" v-bind="question.kind === 'choice' ? { question, lesson, demoPractice, visible: questionIndex === index && !resultsOpen } : {}" :user-id="userId" :source-revision="sourceRevision" :ref="el => { if (el) answerForms.set(index, el as unknown as { showHistory: () => Promise<void> }); else answerForms.delete(index); }" v-if="run" :key="`${artifact.artifact_id}:${index}`" :task-id="taskId" :session-id="sessionId" :run-id="run.run_id" :artifact-id="artifact.artifact_id" :question-index="index" :attempt="attempts.find(a => a.question_index === index)" @pending-change="questionPending[index] = $event" @draft-change="questionDrafts[index] = $event" @access-failure="$emit('accessFailure')" @cards="emit('navigate', 'flashcards')" @saved="savedAttempt" @seek="(milliseconds: number, context: EvidenceSeekContext) => $emit('seek', milliseconds, context)" />
          <RememberTopic v-if="run?.model_mode === 'real' && !questionPending[index] && !questionDrafts[index]"
            :revision="sourceRevision" :attempt="attempts.find(a => a.question_index === index)" />
          <PracticeFeedbackPanel :study-mode="studyMode" :single="single" :ref="el => { if (el) feedbackPanels.set(index, el as unknown as { showFeedback: (row: StudyFeedbackRun) => Promise<void> }); else feedbackPanels.delete(index); }" v-if="question.kind !== 'choice' && run && (!single || attempts.length) && (feedbackEnabled || feedbackRuns.some(f => f.question_index === index))" :key="`feedback:${artifact.artifact_id}:${index}`" :task-id="taskId" :session-id="sessionId" :run-id="run.run_id" :artifact-id="artifact.artifact_id" :question-index="index" :source-revision="sourceRevision" :enabled="feedbackEnabled && !noFeedback" :answer-dirty="questionDrafts[index]" @draft-change="feedbackDrafts[index] = $event" :approval-required="approvalRequired" :attempt="attempts.find(a => a.question_index === index)" :initial="feedbackRuns.find(f => f.question_index === index)" :history="feedbackRuns.filter(f => f.question_index === index)" @progress-change="refreshProgress" @revise="single && (answers = null); chooseQuestion(index)" @access-failure="$emit('accessFailure')" @seek="(milliseconds, context) => $emit('seek', milliseconds, context)" />
          <p v-else-if="!single && question.kind !== 'choice' && !feedbackEnabled">证据反馈尚未启用，已保存作答和修改记录仍可查看。</p>
          <template v-if="single">
            <div v-if="answers?.[index]" class="answer single-key" :ref="el => { solutionRegion = el as HTMLElement | undefined }" tabindex="-1" role="region" aria-label="解题步骤">
              <PracticeSolution :task-id="taskId" :source-revision="sourceRevision" :artifact="artifact" :answer="answers[index]!"
                @seek="(ms, context) => $emit('seek', ms, context)" @access-failure="$emit('accessFailure')" />
              <button type="button" @click="answers = null; chooseQuestion(index)">收起步骤，重新作答</button>
            </div>
            <el-button v-else :loading="revealing" @click="reveal">{{ attempts.length ? '对照解题步骤' : '先看参考解答' }}</el-button>
            <details class="single-evidence" :open="Boolean(answers)">
              <summary>回看课程原文 · {{ artifact.citations.length }} 个片段</summary>
              <div v-for="citation in artifact.citations" :key="citation.evidence_id" class="citation">
                <button type="button" @click="$emit('seek', citation.start_ms, { evidenceId: citation.evidence_id, revision: sourceRevision })">
                  {{ formatMillisRange(citation.start_ms, citation.end_ms) }} · 回放
                </button>
                <p>{{ citation.text }}</p>
              </div>
            </details>
          </template>
          <div v-else-if="question.kind !== 'choice' && answers?.[index]" class="answer"><p>参考答案：{{ answers[index]?.answer }}</p><p>自查要点：{{ answers[index]?.rubric }}</p></div>
        </div>
        <button v-if="exampleSource && !resultsOpen" class="practice-example" type="button" @click="$emit('seek', exampleSource.start_ms, { evidenceId: exampleSource.evidence_id, revision: sourceRevision })">回看例题 {{ exampleTime }}</button>
        <div v-if="artifact.questions.length > 1 && !resultsOpen" class="actions">
          <el-button :disabled="questionIndex === 0" @click="chooseQuestion(questionIndex - 1)">上一题</el-button>
          <el-button :disabled="questionIndex === artifact.questions.length - 1" @click="chooseQuestion(questionIndex + 1)">下一题</el-button>
          <el-button v-if="questionPending[questionIndex] || questionIndex === artifact.questions.length - 1" @click="toggleResults">查看练习结果</el-button>
        </div>
        <el-button v-if="!single && artifact.questions.some(question => question.kind !== 'choice') && !answers" :loading="revealing" @click="reveal">查看参考答案与自查要点</el-button>
      </article>
      <details v-if="!demoPractice" ref="goalEditor" class="new-study-goal" :open="!run || newGoalOpen" @toggle="newGoalOpen = ($event.target as HTMLDetailsElement).open">
        <summary>{{ practiceFormat === 'single' ? (insufficient ? '调整后出题' : run ? '再做一道练习' : '设置练习') : (run ? '开始新的解释与练习' : '开始一次解释与练习') }}</summary>
        <div v-if="pendingRequest" class="tutor-basis" tabindex="-1" role="status">
          <strong>保留了你正在编辑的目标</strong>
          <p v-if="pendingRequest.origin === 'subtitle'">新选字幕 · {{ formatMillisToClock(pendingRequest.anchorMs) }}</p>
          <p v-else-if="pendingRequest.origin === 'review'">复习计划里的变式 · {{ pendingRequest.question }}</p>
          <p v-else>来自助手的问题 · {{ pendingRequest.question }}</p>
          <button type="button" :disabled="Boolean(active || submitting)" @click="acceptRequest(pendingRequest)">{{ pendingRequest.origin === 'subtitle' ? '改用这段字幕和新目标' : '换成这个问题和出处' }}</button>
          <button type="button" @click="pendingRequest = undefined">继续原来的目标</button>
        </div>
        <div v-else-if="basis" class="tutor-basis" tabindex="-1">
          <template v-if="basis.request?.origin === 'review'">
            <strong>来自复习计划 · 变式练习</strong>
            <p>出题时使用下方的目标和所选原文。不会附带你的作答、笔记和自评。</p>
          </template>
          <template v-else-if="basis.request?.origin === 'coach'">
            <strong>来自这次辅导 · 变式练习</strong>
            <p>还没出题。先核对下方目标和原文，可修改目标或删去不想发送的内容。</p>
          </template>
          <strong v-else-if="basis.request && basis.request.origin !== 'subtitle'">来自这次回答<span v-if="basis.request.anchorMs != null"> · {{ formatMillisToClock(basis.request.anchorMs).replace(/^00:/, "") }}</span></strong>
          <PracticeSourcePicker :transcript="transcript" :goal="goal" ref="sourcePicker" :key="basis.key" v-model="basis.ids" :task-id="basis.taskId"
            :revision="basis.revision" :request="basis.request" :scope="learningScope" :stale="staleBasis"
            :disabled="Boolean(active || submitting || unconfirmedStart)" @stale="basis.stale = true"
            @access-failure="$emit('accessFailure')" @seek="(ms, context) => $emit('seek', ms, context)" />
          <p v-if="basisError" role="alert">{{ basisError }}</p>
          <p v-if="basis.request && basis.request.question.length > maxGoalLength">原问题超过目标字数，请用自己的话写下想练习的部分。</p>
          <button type="button" :disabled="Boolean(active || submitting || unconfirmedStart || !learningScope)" @click="detachRequest">改用默认范围 · {{ learningScope ? scopeLabel(learningScope) : '待确认' }}</button>
        </div>
        <p v-else-if="practiceFormat === 'single'">先独立作答，再选择检查思路或查看解法。</p>
        <p v-else-if="practiceFormat === 'open'">每组包含一道概念题和一道应用题。点击“解释并出题”才会开始生成，未保存的输入只保留在本页。</p>
      <div v-if="recruiterDemoEnabled && taskId === recruiterDemo.taskId" class="sample-goals"><p>Sample Course · 无需上传。先选一个目标，再执行；完成后可作答、查看反馈和 Trace。</p><el-button v-for="sample in demoGoals" :key="sample.label" :disabled="Boolean(active || submitting || basis || pendingRequest)" @click="goal = sample.goal">{{ sample.label }}</el-button><RouterLink to="/demo">演示说明与课程来源</RouterLink></div>
      <div v-if="lesson && !pendingRequest" class="goal-context">
        <strong>学习目标</strong>
        <span v-if="basis">{{ basisError ? '需要重新确认范围' : '仅限所选 ' + sourceIds.length + ' 段原文' }}</span>
        <span v-else>{{ learningScope ? scopeLabel(learningScope) : '请先确认范围' }}</span>
      </div>
      <el-input v-model="goal" type="textarea" :rows="3" :maxlength="maxGoalLength" :placeholder="practiceFormat === 'single' ? '例如，给我一个新例子，练习判断下一步该怎么做。' : '例如，解释算法为什么需要停止条件，并结合课程给我两道题。'" aria-label="学习目标" />
      <label v-if="!basis && !trial" class="practice-format">练习形式 <select v-model="practiceFormat" aria-label="练习形式" :disabled="Boolean(active || submitting || basis || pendingRequest)"><option value="single">单题 · 分步解答</option><option value="open">两题 · 概念与应用（实验）</option><option v-if="run?.model_mode !== 'real'" value="choice">原文辨认与开放题（仅演示）</option></select></label>
      <p v-if="practiceFormat === 'choice'">选择题提交后显示结果；开放题提供反馈。</p>
      <label class="practice-approval"><input v-model="approvalRequired" type="checkbox" :disabled="Boolean(active) || practiceFormat === 'choice'" />发布前由我审批</label>

      <p class="model-notice" v-if="studyMode === 'mock'">演示练习使用预设内容。</p>
      <p class="model-notice" v-else>出题会将目标和课程片段发送给练习模型，可能单独计费。保存作答不调用模型。</p>
      <div class="actions">
        <el-button type="primary" :disabled="!canStart" :loading="submitting" @click="start">{{ practiceFormat === 'single' ? '出一道题' : '解释并出题' }}</el-button>
        <el-button v-if="!active" :disabled="submitting || unconfirmedStart" @click="openHistory(true)">新会话</el-button>
      </div>
      </details>
      <details v-if="!demoPractice && (sessions.length || recentRuns.length)" ref="historyElement" class="learning-history" @toggle="lesson && ($event.target as HTMLDetailsElement).open && loadRunHistory()">
        <summary>最近学习记录</summary>
        <label v-if="sessions.length > 1">学习会话
          <select :value="sessionId" :disabled="submitting || unconfirmedStart" @change="changeSession">
            <option v-for="(session, index) in sessions" :key="session.session_id" :value="session.session_id">{{ session.created_at ? new Date(session.created_at).toLocaleString() : `会话 ${index + 1}` }}</option>
          </select>
        </label>
        <p>显示最近 20 次执行，选择后可继续查看练习和已保存作答。</p>
        <ol><li v-for="previous in recentRuns" :key="previous.run_id"><el-button text :disabled="submitting || unconfirmedStart" @click="openHistory(false, sessionId, previous.run_id)">{{ previous.goal }}</el-button></li></ol>
      </details>
      <ChoiceReviewPanel @cards="emit('navigate', 'flashcards')" v-if="courseRevision !== undefined && (!demoPractice || review === 'mistakes')" :start-open="review === 'mistakes'" :task-id="taskId" :revision="courseRevision" :refresh-key="choiceReviewVersion" @open="openReviewQuestion" @seek="(milliseconds, context) => $emit('seek', milliseconds, context)" @access-failure="$emit('accessFailure')" />
      <details v-if="!demoPractice" class="execution-details" :open="!compact"><summary>执行与模型详情</summary>
      <RunTracePanel v-if="run" :task-id="taskId" :session-id="sessionId" :run="run" :artifact="artifact" />
      <details class="agent-settings"><summary>模型设置与执行说明</summary><p>Trace 和模型记录展示已保存的执行事实；打开不会创建学习任务。</p><RouterLink to="/settings/models">管理模型</RouterLink></details>
      </details>
    </div>
    <div v-if="error" role="alert"><el-alert :title="error" type="error" :closable="false" /><el-button v-if="unconfirmedStart" :loading="submitting" @click="reconcileStart">核对出题记录</el-button><el-button v-else-if="!run && !loading" @click="load()">重新连接</el-button><RouterLink to="/settings/models">检查模型配置</RouterLink></div>
  </section>
</template>

<style scoped>
.recovery-actions .el-button { min-height: 44px; margin: 0; }
.run-progress--ready { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; padding: 8px 10px !important; font-size: 13px; }
.run-progress--ready small { color: var(--color-ink-soft); font-size: 12px; }
.mode-label { font-size: 12px; margin: 8px 0; line-height: 1.5; }
.practice-guidance { font-size: 13px; }
.agent-heading { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.agent-heading button { font: inherit; background: transparent; color: var(--color-brand); border: 0; padding: 8px; cursor: pointer; }
.new-study-goal { scroll-margin-top: calc(var(--lesson-sticky-height, var(--header-height)) + 64px); }
.new-study-goal, .learning-history { margin-top: 18px; padding: 14px; border: 1px solid var(--color-border); border-radius: var(--radius-md); }
.new-study-goal > summary, .learning-history > summary { font-weight: 650; color: var(--color-brand); }
.tutor-basis { scroll-margin-top: calc(var(--header-height) + 12px); margin: 12px 0; padding: 12px; border-radius: var(--radius-md); background: var(--color-brand-soft); overflow-wrap: anywhere; font-size: 14px; line-height: 1.6; }
.run-progress--insufficient { background: var(--color-surface); color: var(--color-ink); }
.run-progress--insufficient p { line-height: 1.65; margin: 4px 0; }
.run-progress--insufficient .recovery-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.run-progress--insufficient .el-button { margin: 0; }
.tutor-basis button { color: var(--color-brand); background: transparent; padding: 4px 8px 4px 0; border: 0; font: inherit; cursor: pointer; text-align: left; }
.tutor-basis [role="alert"] { color: var(--color-ink); font-weight: 650; }
.model-notice { font-size: 13px; margin: 10px 0; }
.new-study-goal > p { line-height: 1.6; color: var(--color-ink-soft); }
.practice-format, .practice-approval { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
.practice-format { flex-wrap: wrap; }
.practice-format select { min-height: 44px; max-width: 100%; }
.practice-approval { width: fit-content; min-height: 44px; }
.practice-approval input { width: 24px; height: 24px; margin: 0; }
.artifact-explanation > summary { color: var(--color-brand); }

.sample-goals { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; align-items: center; }.sample-goals p { width: 100%; }.sample-goals .el-button + .el-button { margin-left: 0; }.evidence-id { display: block; overflow-wrap: anywhere; font-size: 12px; }
.agent-panel, .study-artifact, .practice-question, .practice-continuation, .practice-lesson-question, .answer, .single-task {
  grid-template-columns: minmax(0, 1fr);
}
.agent-panel { display: grid; gap: 12px; padding: 24px; border: 1px solid var(--color-border); border-radius: var(--radius-lg); background: var(--color-surface); }
header h2, header p { margin: 0; } header { display: grid; gap: 8px; } header p, .run-goal, .mode-label { color: var(--color-ink-soft); }
.actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 12px; }.run-progress { margin-top: 12px; padding: 12px; background: var(--color-canvas); border-radius: var(--radius-md); }.run-progress ol { line-height: 1.9; }
.study-artifact { display: grid; gap: 16px; margin-top: 14px; border-top: 1px solid var(--color-border); padding-top: 18px; }.study-artifact h3,.study-artifact p { margin: 0; }.explanation { white-space: pre-wrap; line-height: 1.8; }.practice-question { display: grid; gap: 10px; padding: 14px 0; }.citation { margin-top: 14px; line-height: 1.7; }.answer { display: grid; gap: 8px; padding: 12px; background: var(--color-canvas); line-height: 1.7; }summary { cursor: pointer; }
@media (max-width: 520px) { .agent-panel { padding: 16px; } }
.question-text, .answer p { white-space: pre-wrap; overflow-wrap: anywhere; }
.learning-history .el-button { max-width: 100%; height: auto; min-height: 32px; white-space: normal; text-align: left; line-height: 1.6; }
.learning-history .el-button :deep(span) { min-width: 0; overflow-wrap: anywhere; }
.question-nav { display: flex; flex-wrap: wrap; gap: 8px; }.question-nav button { font: inherit; padding: 8px 12px; border: 1px solid var(--color-border); border-radius: var(--radius-sm); background: var(--color-surface); color: var(--color-brand); cursor: pointer; }
.question-nav [aria-current] { background: var(--color-brand-soft); border-color: var(--color-brand); }.practice-guidance { color: var(--color-ink-soft); line-height: 1.6; }.practice-question { scroll-margin-top: calc(var(--header-height) + 92px); }
.agent-settings { margin-top: 16px; color: var(--color-ink-soft); }


.agent-panel--compact { gap: 10px; }
.agent-panel--compact header h2 { font-size: 18px; line-height: 1.5; }
.agent-panel--compact .agent-heading { align-items: flex-start; }
.agent-panel--compact .agent-heading button { flex-shrink: 0; font-size: 12px; }
.agent-panel--compact .run-progress--ready { margin-top: 2px; padding: 0 !important; border-radius: 0; background: transparent; color: var(--color-ink-soft); }
.agent-panel--compact .run-progress--ready strong { font-weight: 500; font-size: 12px; }
.agent-panel--compact .study-artifact { margin-top: 10px; padding-top: 12px; gap: 10px; }
.practice-continuation { display: grid; gap: 10px; padding: 12px 14px; border: 1px solid var(--color-border); border-left: 3px solid var(--color-brand); border-radius: var(--radius-sm); background: var(--color-canvas); }
.practice-continuation strong { font-size: 14px; }.practice-continuation p { font-size: 13px; line-height: 1.65; margin-top: 5px; }.practice-continuation .continuation-boundary { color: var(--color-ink-soft); font-size: 12px; }.continuation-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }.refresh-practice-progress, .practice-revision-hint { border: 0; background: transparent; color: var(--color-brand); font: inherit; font-size: 12px; padding: 6px 0; cursor: pointer; }.refresh-practice-progress:disabled, .practice-revision-hint:disabled { cursor: wait; opacity: .65; }
.practice-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.practice-toolbar .practice-guidance { order: 2; font-size: 12px; }
.agent-panel--compact .question-nav button { font-size: 13px; padding: 7px 12px; }
.agent-panel--compact .question-nav { gap: 6px; }
.agent-panel--compact .practice-question { padding-top: 6px; }
.agent-panel--compact .artifact-explanation > summary { font-size: 13px; }
.execution-details { margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--color-border); font-size: 13px; color: var(--color-ink-soft); }
.execution-details > summary { padding-block: 4px; }
@media (max-width: 520px) {
  .agent-panel--compact header h2 { font-size: 16px; }
  .agent-panel--compact .study-artifact { margin-top: 6px; padding-top: 10px; }
  .agent-panel--compact .question-nav button { min-height: 38px; }
}

.single-task {
  display: grid; gap: 10px; line-height: 1.75; min-width: 0; padding: 16px;
  background: var(--color-brand-soft); border-radius: var(--radius-md);
}
.single-task h3, .goal-context { display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 15px; }
.single-task h3 { color: var(--color-brand-strong); }
.question-heading { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 4px; user-select: none; }
.question-heading button { min-height: 40px; padding: 4px; font: inherit; font-size: 14px; cursor: pointer; color: var(--color-brand-strong); border: none; background: transparent; }
.question-heading button:is(:hover, :focus-visible) { text-decoration: underline; }
.goal-context { margin: 14px 0 8px; }
.single-task small, .goal-context span { font-size: 13px; font-weight: 500; color: var(--color-ink-soft); }
.resume-goal { background: white; padding: 9px 12px; margin-top: 10px; border-radius: 9px; border: 1px solid var(--color-border); color: var(--color-brand); cursor: pointer; }
.agent-panel--lesson .run-progress:has(.mode-label) { border-inline-start: 3px solid var(--color-brand); background: var(--color-brand-soft); }
.agent-panel--lesson .passage label { gap: 10px; line-height: 1.65; font-size: 14px; padding: 8px 0; }
.agent-panel--lesson .passage label + label { border-top: 1px solid #d3dff7; }
.agent-panel--lesson .passage b { display: block; }
.agent-panel--lesson .tutor-basis { margin-inline: 0; overflow-wrap: anywhere; }
.single-task .question-text { font-size: 17px; font-weight: 560; }
.agent-panel--lesson .practice-question :deep(.el-button) { min-height: 40px; }
.single-key { padding: 0; background: var(--color-surface); font-size: 16px; }
.agent-panel--lesson :is(.new-study-goal, .learning-history) { margin-top: 12px; background: var(--color-surface); }
.agent-panel--lesson .practice-format select, .agent-panel--lesson .learning-history select {
  border: 1px solid var(--color-border-strong); border-radius: var(--radius-sm); background: var(--color-surface);
  padding: 8px; font-size: 14px; color: var(--color-ink);
}
.agent-panel--lesson .question-nav button:hover { border-color: var(--color-brand); }
.single-key, .single-task ~ .practice-answer :deep(textarea) { scroll-margin-top: calc(var(--header-height) + 20px); }
.single-key > button, .single-evidence button { justify-self: start; padding: 6px 0; border: 0; background: transparent; font: inherit; color: var(--color-brand); cursor: pointer; }
.single-key > button { min-height: 42px; font-weight: 600; }
.single-evidence { padding: 10px 0; line-height: 1.6; overflow-wrap: anywhere; }
.agent-panel--lesson { background: transparent; }
.agent-panel--lesson.has-practice .study-artifact { border: 0; margin-top: 0; padding-top: 0; }
.agent-panel--lesson .practice-question.is-current { border: 0; padding: 0; background: transparent; }
.practice-example { justify-self: center; padding: 8px 12px; border: 0; color: var(--color-brand-strong); background: transparent; font: inherit; font-weight: 650; cursor: pointer; }
.practice-lesson-question { display: grid; gap: 13px; }
.practice-lesson-question div { display: flex; justify-content: space-between; padding: 0 0 8px; border-bottom: 1px solid var(--color-border); color: var(--color-ink-soft); font-size: 13px; font-weight: 650; }
.practice-lesson-question h3 { font-weight: 750; font-size: clamp(18px, 3vw, 23px); line-height: 1.45; }
.agent-panel--lesson .result-view { scroll-margin-top: calc(var(--lesson-sticky-height, var(--header-height)) + 64px); }
.agent-panel--lesson .actions :deep(.el-button) { margin: 0; }
</style>
