import { computed, inject, onBeforeUnmount, provide, ref, shallowRef, watch, type InjectionKey, type Ref } from "vue";
import { listTopics, planNotice, type PlanList, type PlanSource, type ReviewMark } from "../../api/learningPlan";
import type { listTutorSessions } from "../../api/tutor";

// One course-scoped cache for all three workspaces. Never put questions,
// attempts or reflection text in the URL, analytics or local storage.
function createPlan(task: Ref<string>, owner: Ref<number | undefined>, open: () => void, discover?: typeof listTutorSessions) {
  const list = shallowRef<PlanList>();
  const loading = ref(false);
  const message = ref("");
  const selection = ref<string>();
  const answering = ref(false);
  const recallRequest = shallowRef<{ topic: string }>();
  watch(selection, () => { recallRequest.value = undefined; }, { flush: "sync" });
  const enabled = computed(() => !!list.value && owner.value !== undefined);
  const marks = computed(() => enabled.value && !answering.value ? list.value?.review_marks ?? [] : []);
  let sequence = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let pending: ReturnType<typeof listTutorSessions> | undefined;
  let revision: number | undefined;

  // Share only an in-flight discovery with the chat for this account and
  // course. A later chat open must reload its session menu and allowance.
  function sessions(course: string, user: number | undefined) {
    if (!discover || course !== task.value || user === undefined || user !== owner.value) return;
    if (pending) return pending;
    const request = discover(course).finally(() => { if (pending === request) pending = undefined; });
    return pending = request;
  }

  async function refresh(append = false) {
    const previous = list.value;
    if (!task.value || owner.value === undefined || (append && (!previous?.more || loading.value))) return;
    const current = ++sequence;
    clearTimeout(timer);
    loading.value = true;
    message.value = "";
    try {
      if (discover && revision === undefined) {
        const result = await sessions(task.value, owner.value);
        if (current !== sequence || result?.supports_plan !== true) return;
        revision = result.revision;
      }
      const page = await listTopics(task.value, append ? previous!.topics.length : 0, append ? previous!.revision : revision);
      if (current !== sequence) return;
      if (revision !== undefined && page.revision !== revision) throw Error("Course revision changed");
      const topics = append ? [...new Map([...previous!.topics, ...page.topics].map(t => [t.topic_id, t])).values()] : page.topics;
      list.value = { ...page, topics, unfinished: append ? previous?.unfinished : page.unfinished };
      // Use the server clock. A late tab resumes on visibility change,
      // without polling, notifications or any model activity.
      const next = page.next_due ?? topics.find(t => !t.due_now)?.due;
      if (next && !document.hidden) {
        const delay = Date.parse(next) - Date.parse(page.now);
        // FSRS can schedule beyond the maximum signed timer interval.
        if (delay >= 0) timer = setTimeout(() => void refresh(), Math.min(delay + 1, 2 ** 31 - 1));
      }
    } catch (error) {
      if (current !== sequence) return;
      revision = undefined;
      message.value = planNotice(error);
      list.value = undefined;
    } finally {
      if (current === sequence) loading.value = false;
    }
  }
  function reset() {
    ++sequence;
    pending = undefined;
    revision = undefined;
    clearTimeout(timer);
    loading.value = false;
    message.value = "";
    list.value = undefined;
    selection.value = undefined;
    recallRequest.value = undefined;
    answering.value = false;
  }
  function resume() {
    if (!document.hidden && list.value) void refresh();
  }
  watch([task, owner], () => { reset(); void refresh(); }, { immediate: true, flush: "sync" });
  document.addEventListener("visibilitychange", resume);
  onBeforeUnmount(() => { reset(); document.removeEventListener("visibilitychange", resume); });
  function show(topic: string) { recallRequest.value = undefined; selection.value = topic; open(); }
  function recall(mark: ReviewMark) {
    // A stale click cannot cross a list refresh, account switch, or draft.
    if (!marks.value.includes(mark)) return;
    show(mark.topic_id);
    recallRequest.value = { topic: mark.topic_id };
  }
  function find(source: PlanSource) {
    return list.value?.topics.find(t => source.attempt_id ? t.attempt_id === source.attempt_id :
      t.turn_id === source.turn_id && (t.section_id ?? null) === (source.section_id ?? null));
  }
  return { task, owner, selection, enabled, list, message, loading, refresh, show, find, sessions,
    marks, recall, answering, recallRequest };
}

const planKey: InjectionKey<ReturnType<typeof createPlan>> = Symbol("learningPlan");
export function providePlan(...args: Parameters<typeof createPlan>) {
  const plan = createPlan(...args);
  provide(planKey, plan);
  return plan;
}
export function usePlan() { return inject(planKey, undefined); }
