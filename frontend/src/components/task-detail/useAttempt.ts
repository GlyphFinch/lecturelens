import { computed, onBeforeUnmount, ref, watch } from "vue";
import { studyCommand, type StudyAttempt } from "../../api/study";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import { randomUuid } from "../../utils/randomUuid";
import { lessonKey, readLesson, writeLesson } from "./lessonSession";

interface Scope {
  userId?: number; taskId: string; sourceRevision?: number; sessionId: string;
  runId: string; artifactId: string; questionIndex: number; attempt?: StudyAttempt;
}
interface Pending { key: string; version: number; submitted: string }
export function useAttempt(props: Scope, choice: boolean, saved: (row: StudyAttempt) => void,
  accessFailure: () => void, valid: (answer: string) => boolean) {
  const scope = () => ({ session_id: props.sessionId, run_id: props.runId, artifact_id: props.artifactId, question_index: props.questionIndex });
  const identity = computed(() => [props.userId, props.taskId, props.sourceRevision, ...Object.values(scope())]);
  const key = computed(() => lessonKey(props.userId, props.taskId, "answer", props.sourceRevision, ...Object.values(scope())));
  const latest = ref<StudyAttempt>();
  const answer = ref("");
  const saving = ref(false), loadingHistory = ref(false);
  const pending = ref<Pending>();
  const retryable = ref(false);
  const checking = ref(false);
  const history = ref<StudyAttempt[] | null>(null);
  const nextBefore = ref<number | null>(null);
  const message = ref("");
  const valueOf = (row?: StudyAttempt) => (choice ? row?.selected_option_id : row?.answer_text) ?? "";
  const dirty = computed(() => !!pending.value || answer.value !== valueOf(latest.value));
  const canSubmit = computed(() => !saving.value && (!pending.value || (retryable.value && pending.value.submitted === answer.value))
    && dirty.value && valid(answer.value));
  let generation = 0;
  function persist() {
    writeLesson(key.value, dirty.value ? { answer: answer.value, pending: pending.value } : null);
  }
  watch(identity, () => {
    generation++;
    latest.value = props.attempt;
    history.value = null; nextBefore.value = null; message.value = "";
    saving.value = true; checking.value = false; retryable.value = false; loadingHistory.value = false;
    const draft = readLesson(key.value);
    const restore = typeof draft?.answer === "string" && (valid(draft.answer) || (!choice && draft.answer.length <= 4000));
    answer.value = restore ? draft.answer : valueOf(latest.value);
    const prior = restore && draft.pending;
    // Older tabs stored only the submitted answer as the draft.
    const submitted = prior?.submitted ?? answer.value;
    pending.value = typeof prior?.key === "string" && prior.key && Number.isSafeInteger(prior.version)
      && prior.version >= 0 && typeof submitted === "string" && valid(submitted)
      ? { key: prior.key, version: prior.version, submitted } : undefined;
    saving.value = false;
    if (pending.value) void reconcile();
    else if (dirty.value) message.value = "已恢复未提交的草稿。";
  }, { immediate: true });
  watch(answer, () => {
    if (saving.value) return;
    // Editing while offline must not discard the earlier write's receipt. Only a
    // confirmed absence can free the next edit to use a different request key.
    if (retryable.value) pending.value = undefined;
    if (!pending.value) message.value = "";
    persist();
  }, { flush: "sync" });
  watch(() => props.attempt, row => {
    if (!row || row.version <= (latest.value?.version ?? 0)) return;
    const edited = dirty.value;
    latest.value = row;
    history.value = null;
    if (!edited) answer.value = valueOf(row);
    else if (!pending.value) message.value = `服务器已保存第 ${row.version} 版作答，当前草稿仍保留，请核对修改记录。`;
  });
  onBeforeUnmount(() => { generation++; });
  function observe(row: StudyAttempt) {
    if (row.version < (latest.value?.version ?? 0)) return;
    latest.value = row;
    history.value = null;
    saved(row);
  }
  function accept(row: StudyAttempt, newest?: StudyAttempt) {
    const revised = pending.value?.submitted !== answer.value;
    pending.value = undefined;
    observe(row);
    if (newest && newest.version > row.version) observe(newest);
    if (revised && answer.value !== valueOf(latest.value)) {
      message.value = `已核对第 ${row.version} 版，当前修改还未提交。`;
      return;
    }
    answer.value = valueOf(latest.value);
    message.value = latest.value && latest.value.version > row.version
      ? "本次提交已保存，另有更新的作答，已显示最新版。" : "答案已保存。";
  }
  const belongs = (row: StudyAttempt) => row.artifact_id === props.artifactId && row.question_index === props.questionIndex;
  async function reconcile() {
    const request = pending.value, current = generation;
    if (!request || checking.value) return;
    checking.value = true;
    saving.value = true;
    retryable.value = false;
    message.value = "正在核对保存结果…";
    try {
      const result = await studyCommand(props.taskId, { ...scope(), operation: "ATTEMPT_HISTORY", request_key: request.key });
      if (current !== generation) return;
      const receipt = result.attempt_receipt;
      const newest = result.attempts?.find(belongs);
      // Another tab may have submitted exactly the same answer and version.
      if (receipt && belongs(receipt) && receipt.version === request.version + 1 && valueOf(receipt) === request.submitted) {
        accept(receipt, newest);
      } else if (newest && newest.version > request.version && result.attempt_receipt === null) {
        pending.value = undefined;
        observe(newest);
        message.value = "发现另一份已保存作答。请核对修改记录后再保存。";
      } else if (result.attempt_receipt === null && request.submitted !== answer.value) {
        pending.value = undefined;
        message.value = "未查到上次提交，当前修改还未提交。";
      } else {
        retryable.value = result.attempt_receipt === null;
        message.value = result.attempt_receipt === null ? "暂未查到这次提交，草稿仍保留。可再次核对或重试提交。" : "暂时无法核对提交，请稍后再查。";
      }
    } catch (error) {
      if (current !== generation) return;
      if (mayHaveLostCourseAccess(error)) accessFailure();
      message.value = "无法确认是否保存，草稿仍保留。请恢复连接后核对。";
    } finally {
      if (current === generation) { checking.value = false; saving.value = false; persist(); }
    }
  }
  async function submit() {
    if (!canSubmit.value) return;
    const current = generation;
    const request = pending.value ?? { key: randomUuid(), version: latest.value?.version ?? 0, submitted: answer.value };
    pending.value = request; retryable.value = false; saving.value = true; message.value = "";
    persist();
    try {
      const result = await studyCommand(props.taskId, { ...scope(), operation: "SAVE_ATTEMPT",
        request_key: request.key, expected_version: request.version,
        ...(choice ? { selected_option_id: request.submitted } : { answer_text: request.submitted }) });
      if (current !== generation) return;
      if (result.attempt && belongs(result.attempt) && result.attempt.version === request.version + 1 && valueOf(result.attempt) === request.submitted) accept(result.attempt);
      else await reconcile();
    } catch (error) {
      if (current !== generation) return;
      const status = (error as { response?: { status?: number } })?.response?.status;
      if (mayHaveLostCourseAccess(error)) {
        pending.value = undefined;
        message.value = "课程权限或版本可能已变化，已保留草稿，请重新打开课程核对。";
        accessFailure();
      } else if (status === 400 || status === 422) {
        pending.value = undefined;
        message.value = choice ? "未保存，已保留选择。请核对题目后再提交。" : "未保存，已保留文字。请检查内容后再提交。";
      } else await reconcile();
    } finally {
      if (current === generation) { saving.value = false; persist(); }
    }
  }
  async function showHistory(more = false) {
    if (loadingHistory.value) return;
    const current = generation;
    loadingHistory.value = true;
    try {
      const result = await studyCommand(props.taskId, { ...scope(), operation: "ATTEMPT_HISTORY",
        ...(more && nextBefore.value ? { before_version: nextBefore.value } : {}) });
      if (current !== generation) return;
      history.value = [...(more ? history.value ?? [] : []), ...result.attempts ?? []];
      nextBefore.value = result.next_before_version ?? null;
    } catch (failure) {
      if (current !== generation) return;
      message.value = "修改记录暂不可用，请重试。";
      if (mayHaveLostCourseAccess(failure)) accessFailure();
    } finally { if (current === generation) loadingHistory.value = false; }
  }
  return { answer, latest, dirty, canSubmit, saving, checking, message, pending, submit, reconcile, showHistory, loadingHistory, history, nextBefore };
}
