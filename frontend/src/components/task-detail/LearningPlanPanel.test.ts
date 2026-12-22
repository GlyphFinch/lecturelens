import { flushPromises, mount } from "@vue/test-utils";
import { defineComponent, ref } from "vue";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { changePlan, findTopic, listTopics, readTopic, type PlanList, type TopicHistory } from "../../api/learningPlan";
import { providePlan } from "./learningPlan";
import LearningPlanPanel from "./LearningPlanPanel.vue";
import RememberTopic from "./RememberTopic.vue";
import PracticeFeedbackPanel from "./PracticeFeedbackPanel.vue";
import { studyCommand, type StudyFeedbackRun } from "../../api/study";
import { MAX_SCOPE_SEGMENTS } from "../../api/learningScope";

vi.mock("../../api/study", () => ({ studyCommand: vi.fn() }));

vi.mock("../../api/learningPlan", async importOriginal => ({
  ...await importOriginal<typeof import("../../api/learningPlan")>(),
  listTopics: vi.fn(), readTopic: vi.fn(), changePlan: vi.fn(), findTopic: vi.fn(),
}));
const now = "2026-12-01T01:00:00Z";
const summary = {
  topic_id: "topic-1", turn_id: "turn-1", version: 4, revision: 4, question: "Which case?",
  due: now, due_now: true, last_rating: "Again", last_reviewed_at: now, recommended: "recall",
  observations: 3, again_count: 1, recalled_count: 1, choice_correct: null, answer_version: null,
} as const;
const list: PlanList = { topics: [summary], now, total: 1, ready: 1, needs_help: 1, more: false, revision: 4 };
const detail: TopicHistory = {
  topic: { ...summary, origin: { created_at: now, explanation: "Private explanation",
    sources: ["FRAME", "SUBTITLE"].map((type, i) => ({
      evidence_id: "ev" + i, source_type: type, start_ms: 1000, end_ms: 1200, text: "evidence",
    })) } },
  history: [{ version: 4, observed_at: now, rating: "Again", reflection: "Private note" }],
  more: false,
};
const owner = ref<number>();
const task = ref("t");
const opened = vi.fn();
const requested = vi.fn();
const practice = vi.fn();
const host = defineComponent({
  components: { LearningPlanPanel, RememberTopic },
  setup() {
    const plan = providePlan(task, owner, opened);
    return { plan, requested, practice };
  },
  template: '<LearningPlanPanel task-id="t" @coach="requested" @practice="practice" /><RememberTopic :revision="4" turn-id="new" />',
});
function render() { const wrapper = mount(host); cleanups.push(() => wrapper.unmount()); return wrapper; }
const cleanups: Array<() => void> = [];
beforeEach(() => {
  vi.resetAllMocks();
  owner.value = 10;
  vi.mocked(listTopics).mockResolvedValue(structuredClone(list));
  vi.mocked(readTopic).mockResolvedValue(structuredClone(detail));
  vi.mocked(changePlan).mockResolvedValue({ topic_id: "topic-1", replayed: false });
});
afterEach(() => { cleanups.splice(0).forEach(fn => fn()); vi.useRealTimers(); });

it("shares discovery only with this course and owner and never posts to an unsupported tutor", async () => {
  const discover = vi.fn(async (_task: string) => ({ revision: 4, sessions: [], supports_plan: true }))
    .mockResolvedValueOnce({ revision: 4, sessions: [], supports_plan: true })
    .mockResolvedValueOnce({ revision: 4, sessions: [], supports_plan: false });
  const wrapper = mount(defineComponent({
    setup() {
      const plan = providePlan(task, owner, opened, discover);
      expect(plan.sessions("other", 10)).toBeUndefined();
      expect(plan.sessions(task.value, 11)).toBeUndefined();
      expect(plan.sessions(task.value, 10)).toBeDefined();
      return { plan };
    },
    template: "<div />",
  }));
  cleanups.push(() => wrapper.unmount());
  expect(discover).toHaveBeenCalledTimes(1);
  owner.value = 11;
  await flushPromises();
  expect(discover).toHaveBeenCalledTimes(2);
  expect(listTopics).not.toHaveBeenCalled();
  owner.value = 12;
  await flushPromises();
  expect(listTopics).toHaveBeenCalledWith(task.value, 0, 4);
  expect(listTopics).toHaveBeenCalledTimes(1);
  await wrapper.vm.plan.refresh();
  expect(discover).toHaveBeenCalledTimes(3);
  expect(listTopics).toHaveBeenCalledTimes(2);
});

it("requests a reminder only by explicit choice and refreshes after a lost write response", async () => {
  const initial: StudyFeedbackRun = {
    run_id: "r", attempt_id: "a", status: "succeeded", error_code: null, question_index: 0, answer_version: 2,
    feedback: {
      feedback_id: "f", attempt_id: "a", question_index: 0, answer_version: 2, answer_text: "learner text", note: null,
      content: { kind: "guidance", mode: "real", citations: [],
        observations: [{ learner_quote: "learner", observation: "Check the sign", next_step: "Why?", evidence_id: "e", evidence_quote: "q" }] },
    },
  };
  const example = defineComponent({
    components: { PracticeFeedbackPanel },
    setup() {
      providePlan(task, owner, opened);
      return { initial: structuredClone(initial) };
    },
    template: `<PracticeFeedbackPanel task-id="t" session-id="s" run-id="r" artifact-id="art" :question-index="0"
      :initial="initial" :enabled="true" :source-revision="4" />`,
  });
  const w = mount(example, { global: { stubs: {
    "el-input": { props: ["modelValue"], emits: ["update:modelValue"], template: '<textarea @input="$emit(\'update:modelValue\', $event.target.value)" />' },
    "el-button": { template: "<button><slot /></button>" },
  } } });
  cleanups.push(() => w.unmount());
  await flushPromises();
  expect(w.get("select").element.value).toBe("disputed");
  expect(studyCommand).not.toHaveBeenCalled();
  await w.get("select").setValue("revisit");
  expect(w.text()).toContain("备注不会发给模型");
  await w.get("textarea").setValue("my next step");
  const next = structuredClone(initial.feedback!);
  next.note = { note_id: "n", disposition: "revisit", note_text: "my next step", version: 1, created_at: now };
  vi.mocked(studyCommand).mockRejectedValueOnce(Error("lost")).mockResolvedValueOnce({
    feedback: next, run: { run_id: "r", session_id: "s", goal: "g", model_mode: "real", status: "succeeded", model_calls: 1, tool_calls: 1, error_code: null },
  });
  await w.findAll("button").find(b => b.text() === "保存核对意见")!.trigger("click");
  await flushPromises();
  expect(studyCommand).toHaveBeenNthCalledWith(1, "t", expect.objectContaining({
    operation: "SAVE_FEEDBACK_NOTE", expected_version: 0, disposition: "revisit", feedback_id: "f", note_text: "my next step",
  }));
  expect(studyCommand).toHaveBeenNthCalledWith(2, "t", expect.objectContaining({ operation: "READ" }));
  expect(listTopics).toHaveBeenCalledTimes(2);
  expect(w.text()).toContain("你标记了「这一步想再练」");
  expect(changePlan).not.toHaveBeenCalled();
  await w.get("select").setValue("acknowledged");
  expect(w.text()).toContain("撤回这条提醒");
});

it("keeps the learner's reminder hidden until reveal and removes it on withdrawal without a rating change", async () => {
  const remembered = { ...summary, answer_version: 2, attempt_id: "a", reminder_id: "n", needs_help: true, last_rating: "Easy" as const };
  vi.mocked(listTopics).mockResolvedValueOnce({ ...list, topics: [remembered] });
  vi.mocked(readTopic).mockResolvedValueOnce({ ...detail, topic: { ...detail.topic, ...remembered,
    review_note: { note_text: "trace the first step", created_at: now } } });
  const w = render(); await flushPromises();
  expect(w.text()).toContain("核对第 2 版反馈");
  await press(w, "开始回忆");
  expect(w.text()).not.toContain("trace the first step");
  await press(w, "核对上次记录和出处");
  expect(w.text()).toContain("trace the first step");
  await press(w, "针对这项讲解");
  expect(JSON.stringify(requested.mock.calls)).not.toContain("trace the first step");
  await w.vm.plan.refresh();
  await flushPromises();
  expect(readTopic).toHaveBeenCalledTimes(2);
  expect(w.text()).not.toContain("trace the first step");
  expect(changePlan).not.toHaveBeenCalled();
});

it("enrolls one lesson section independently of the complete answer with no client-authored sources", async () => {
  const key = "a".repeat(64);
  const sectionHost = defineComponent({
    components: { RememberTopic },
    setup() { providePlan(task, owner, opened); return { key }; },
    template: '<RememberTopic :revision="4" turn-id="turn-1" :section-id="key" />',
  });
  const w = mount(sectionHost);
  cleanups.push(() => w.unmount());
  await flushPromises();
  expect(w.get("button").text()).toContain("复习这一节");
  await w.get("button").trigger("click");
  expect(w.text()).toContain("只把这一节");
  await w.get('input[value=Hard]').setValue();
  await w.get("form").trigger("submit");
  await flushPromises();
  expect(changePlan).toHaveBeenCalledWith("t", 4, { action: "REMEMBER_SECTION", turn_id: "turn-1",
    section_id: key, rating: "Hard", reflection: "", request_key: expect.any(String) });
  expect(findTopic).not.toHaveBeenCalled();
});

it("looks up a later plan page only when the student asks for that item", async () => {
  vi.mocked(listTopics).mockResolvedValue({ ...list, more: true, total: 22 });
  vi.mocked(findTopic).mockResolvedValue({ topic_id: "later", section_id: null });
  const w = render();
  await flushPromises();
  expect(findTopic).not.toHaveBeenCalled();
  await press(w, "加入复习计划");
  expect(findTopic).toHaveBeenCalledWith("t", 4, { turn_id: "new" });
  expect(opened).toHaveBeenCalledOnce();
  expect(changePlan).not.toHaveBeenCalled();
});
async function press(w: ReturnType<typeof render>, title: string) {
  const button = w.findAll("button").find(b => b.text().includes(title));
  expect(button, title).toBeDefined();
  await button!.trigger("click"); await flushPromises();
}
it("opens a current reminder for unaided recall, preserving drafts and rejecting stale clicks", async () => {
  const mark = { topic_id: summary.topic_id, source_type: "SUBTITLE", start_ms: 1000,
    end_ms: 1200, evidence_id: "ev1", due_now: true } as const;
  vi.mocked(listTopics).mockResolvedValue({ ...list, review_marks: [mark] });
  const w = render(); await flushPromises();
  w.vm.plan.recall(mark); await flushPromises();
  expect(opened).toHaveBeenCalledTimes(1);
  expect(readTopic).toHaveBeenCalledOnce();
  expect(w.get(".recall-tip").text()).toContain("靠提示");
  await press(w, "核对上次");
  expect(w.text()).toContain("Private note");
  w.vm.plan.recall(mark); await flushPromises();
  expect(w.text()).not.toContain("Private note");
  expect(w.text()).not.toContain("Private explanation");
  await w.get(".scratch textarea").setValue("My working");
  expect(w.vm.plan.marks.value).toHaveLength(0);
  w.vm.plan.recall(mark); await flushPromises();
  expect(w.get<HTMLTextAreaElement>(".scratch textarea").element.value).toBe("My working");
  await w.get(".scratch textarea").setValue("");
  vi.mocked(listTopics).mockResolvedValue({ ...list, review_marks: [] });
  await w.vm.plan.refresh();
  w.vm.plan.recall(mark);
  expect(opened).toHaveBeenCalledTimes(2);
  expect(changePlan).not.toHaveBeenCalled();
  expect(requested).not.toHaveBeenCalled();
});
it("prepares a complete teaching point from a long explanation without frames, code or private notes", async () => {
  const entry = structuredClone(detail);
  entry.topic.origin.sources.push(...Array.from({ length: MAX_SCOPE_SEGMENTS }, (_, i) => ({
    evidence_id: `s${i}`, source_type: "SUBTITLE", text: "Example", start_ms: 1200 + i * 500, end_ms: 1700 + i * 500,
  })));
  entry.topic.origin.explanation = "Private `[s4]` [ev1][s0][ev0][s3] Other point [s2]";
  vi.mocked(readTopic).mockResolvedValue(entry);
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  expect(w.text()).not.toContain("练这一步");
  await press(w, "核对上次");
  await press(w, "练这一步 · 3 段原文");
  const request = practice.mock.calls[0][0];
  expect(request.selectedSpeech).toEqual(["ev1", "s0", "s3"]);
  expect(request.sources).toHaveLength(MAX_SCOPE_SEGMENTS + 1);
  expect(JSON.stringify(request)).not.toContain("Private");
  expect(studyCommand).not.toHaveBeenCalled();
});

it("hides the old explanation until recall, offers bounded transfer, and prepares but never sends guidance", async () => {
  const w = render(); await flushPromises();
  expect(readTopic).not.toHaveBeenCalled();
  await press(w, "开始回忆");
  expect(w.text()).not.toContain("Private explanation");
  await press(w, "核对上次");
  expect(w.text()).toContain("Private explanation");
  expect(w.text()).toContain("Private note");
  await press(w, "针对这项讲解");
  expect(requested.mock.calls[0][0]).toEqual({ topic_id: "topic-1", expected_version: 4, revision: 4, frame_count: 1, answer_version: null });
  await press(w, "换个条件练习");
  const request = practice.mock.calls[0][0];
  expect(request.origin).toBe("review");
  expect(request.question).toContain("只改变一个输入");
  expect(request.sources.map((e: {evidence_id: string}) => e.evidence_id)).toEqual(["ev1"]);
  expect(JSON.stringify(request)).not.toContain("Private");
  expect(changePlan).not.toHaveBeenCalled();
});
it.each(["speech", "mixed", "unsupported"])("offers related material only for eligible notes: %s", async mode => {
  const saved = structuredClone(detail);
  saved.topic.supports_related = mode !== "unsupported";
  if (mode !== "mixed") saved.topic.origin.sources = saved.topic.origin.sources.filter(s => s.source_type === "SUBTITLE");
  vi.mocked(readTopic).mockResolvedValue(saved);
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  expect(w.text()).not.toContain("补充本课原文辅导");
  await press(w, "核对上次");
  if (mode === "speech") {
    await press(w, "补充本课原文辅导");
    expect(requested.mock.calls[0][0]).toEqual({ topic_id: "topic-1", expected_version: 4,
      revision: 4, frame_count: 0, answer_version: null, focus: "related" });
  } else {
    expect(w.text()).not.toContain("补充本课原文辅导");
    expect(requested).not.toHaveBeenCalled();
  }
  expect(changePlan).not.toHaveBeenCalled();
});
it("lets a learner select a newer note separately from their saved answer only after recall", async () => {
  const saved = structuredClone(detail);
  Object.assign(saved.topic, { turn_id: undefined, attempt_id: "private-id", answer_version: 2, supports_reflection_focus: true });
  saved.topic.origin.answer_text = "Private answer";
  vi.mocked(readTopic).mockResolvedValue(saved);
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  expect(w.text()).not.toMatch(/根据这条笔记辅导|Private/);
  await press(w, "核对上次");
  expect(w.text()).toContain("Private answer");
  await press(w, "根据这条笔记辅导");
  expect(requested.mock.calls[0][0]).toEqual({ topic_id: "topic-1", expected_version: 4,
    revision: 4, frame_count: 1, answer_version: 2, focus: "reflection" });
  expect(changePlan).not.toHaveBeenCalled();
});
it("lets the learner compare just the newest consecutive pair after recall", async () => {
  const saved = structuredClone(detail);
  saved.topic.supports_comparison = true;
  saved.history.push({ version: 2, observed_at: now, rating: "Good", reflection: "Previous note" });
  vi.mocked(readTopic).mockResolvedValue(saved);
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  expect(w.text()).not.toContain("对照两次笔记辅导");
  await press(w, "核对上次");
  await press(w, "对照两次笔记辅导");
  expect(requested.mock.calls[0][0]).toEqual({ topic_id: "topic-1", expected_version: 4,
    revision: 4, frame_count: 1, answer_version: null, focus: "comparison" });
  expect(changePlan).not.toHaveBeenCalled();
});
it("reveals links to both kinds of earlier coaching on the matching review only", async () => {
  const saved = structuredClone(detail);
  const note = { session_id: "a", turn_id: "x", focus: "reflection" } as const;
  Object.assign(saved.topic, { turn_id: undefined, attempt_id: "attempt", answer_version: 1 });
  saved.history.push({ version: 1, observed_at: now, rating: "Hard", reflection: "Previous note",
    guidance: [note, { session_id: "b", turn_id: "y", focus: null }] });
  vi.mocked(readTopic).mockResolvedValue(saved);
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  expect(w.text()).not.toMatch(/回看笔记辅导|回看作答辅导|Previous note/);
  await press(w, "核对上次");
  const items = w.findAll(".history li");
  expect(items[0]!.text()).not.toContain("辅导");
  expect(items[1]!.text()).toMatch(/Previous note.*回看笔记辅导.*回看作答辅导/);
  await press(w, "回看笔记辅导");
  expect(requested.mock.calls[0]![0]).toEqual({ ...note, revision: 4 });
  expect(changePlan).not.toHaveBeenCalled();
});
it.each([
  [false, false, "用一组新数据"],
  [true, false, "不同的应用场景"],
  [true, true, "只改变一个输入"],
] as const)("adapts a variation to spaced recall %s and a newer difficulty %s", async (spaced, difficulty, prompt) => {
  const memory = structuredClone(detail);
  Object.assign(memory.topic, { last_rating: "Good", recalled_after_gap: spaced, needs_help: difficulty,
    attempt_id: "private-id", review_note: { note_text: "Private reminder", created_at: now } });
  memory.topic.origin.answer_text = "Private answer";
  vi.mocked(readTopic).mockResolvedValue(memory);
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  await press(w, "换个条件练习");
  expect(practice).toHaveBeenCalledWith(expect.objectContaining({ question: expect.stringContaining(prompt) }));
  expect(practice.mock.calls[0][0].question).toContain("Which case?");
  expect(JSON.stringify(practice.mock.calls)).not.toMatch(/private|rating|review_note|recalled/i);
});
it("saves the exact selected identifier only with an explicit self-rating", async () => {
  const w = render(); await flushPromises();
  await press(w, "加入复习计划");
  expect(changePlan).not.toHaveBeenCalled();
  const form = w.get("form.rating");
  await form.get('input[value="Hard"]').setValue();
  await form.get("textarea").setValue("  a missed step  ");
  await form.trigger("submit");
  await flushPromises();
  expect(changePlan).toHaveBeenCalledWith("t", 4, {
    request_key: expect.any(String), action: "REMEMBER", turn_id: "new", rating: "Hard", reflection: "a missed step",
  });
});
it("preserves the edit as a correction, never counts it as another review", async () => {
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  await press(w, "更正上次");
  const form = w.get("form.rating");
  expect(form.get("textarea").element.value).toBe("Private note");
  await form.get('input[value="Good"]').setValue();
  await form.trigger("submit");
  await flushPromises();
  expect(changePlan).toHaveBeenCalledWith("t", 4, expect.objectContaining({
    action: "CORRECT", topic_id: "topic-1", expected_version: 4, rating: "Good", reflection: "Private note",
  }));
});
it("forgets only after confirmation and clears the detailed record", async () => {
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  await press(w, "移出计划");
  expect(changePlan).not.toHaveBeenCalled();
  vi.mocked(listTopics).mockResolvedValue({ ...list, total: 0, topics: [] });
  await press(w, "确认移除");
  expect(changePlan).toHaveBeenCalledOnce();
  expect(w.text()).not.toContain("Which case");
  expect(w.text()).not.toContain("Private");
});
it("ignores late reads across account switches", async () => {
  let resolve!: (d: TopicHistory) => void;
  vi.mocked(readTopic).mockImplementationOnce(() => new Promise(done => { resolve = done; }));
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  owner.value = undefined;
  resolve(detail);
  await flushPromises();
  expect(w.text()).not.toContain("Which case");
  expect(w.text()).not.toContain("Private");
  expect(w.text()).not.toContain("加入复习计划");
});
it("uses the server clock to surface a newly due item with read-only activity", async () => {
  vi.useFakeTimers();
  const due = "2026-12-01T01:01:00Z";
  vi.mocked(listTopics).mockResolvedValueOnce({ ...list, ready: 0, topics: [{ ...summary, due_now: false, due }] });
  const w = render(); await flushPromises();
  expect(w.text()).toContain("打开这项");
  await vi.advanceTimersByTimeAsync(60001);
  await flushPromises();
  expect(w.text()).toContain("开始回忆");
  expect(listTopics).toHaveBeenCalledTimes(2);
  expect(changePlan).not.toHaveBeenCalled();
});

it("keeps previous notes out of recall and a draft out of storage until explicitly included", async () => {
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  expect(w.text()).not.toContain("Private note");
  expect(w.find(".clue .citation").exists()).toBe(true);
  expect(w.text()).not.toContain("Private explanation");
  await w.get<HTMLTextAreaElement>(".scratch textarea").setValue("My reasoning today");
  await press(w, "记录这次回忆");
  expect(w.get<HTMLTextAreaElement>("form.rating textarea").element.value).toBe("");
  await press(w, "带入这次的回想草稿");
  expect(w.get<HTMLTextAreaElement>("form.rating textarea").element.value).toBe("My reasoning today");
  expect(changePlan).not.toHaveBeenCalled();
  await w.get('form.rating input[value="Hard"]').setValue();
  await w.get("form.rating").trigger("submit");
  await flushPromises();
  expect(changePlan).toHaveBeenCalledWith("t", 4, expect.objectContaining({
    action: "REVIEW", rating: "Hard", reflection: "My reasoning today", expected_version: 4,
  }));
  await press(w, "全部计划");
  await press(w, "开始回忆");
  expect(w.get<HTMLTextAreaElement>(".scratch textarea").element.value).toBe("");
});
it("compares only the last two self reports and keeps older notes hidden until disclosure", async () => {
  const memory = structuredClone(detail);
  memory.history.unshift({ version: 5, observed_at: now, rating: "Good", reflection: "Secret step" });
  vi.mocked(readTopic).mockResolvedValue(memory);
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  expect(w.text()).toContain("上次已能独立想起");
  expect(w.text()).not.toContain("Secret step");
  expect(w.text()).not.toContain("Private note");
  await press(w, "核对上次记录");
  expect(w.text()).toContain("Secret step");
  await press(w, "收起记录");
  expect(w.text()).not.toContain("Secret step");
});
it("renders secondary math without nesting a copy button in a topic button", async () => {
  vi.mocked(listTopics).mockResolvedValueOnce({ ...list, total: 2, topics: [summary,
    { ...summary, topic_id: "next", question: "$x^2$\n\x60\x60\x60python\nprint(1)\n\x60\x60\x60" }] });
  const w = render(); await flushPromises();
  expect(w.find(".entry .lesson-math").exists()).toBe(true);
  expect(w.get(".entry code").text()).toBe("print(1)");
  expect(w.find(".entry button").exists()).toBe(false);
});

it("distinguishes first, early and scheduled recalls and keeps visual variations in the tutor", async () => {
  const memory = structuredClone(detail);
  memory.topic.origin.sources = memory.topic.origin.sources.filter(c => c.source_type === "FRAME");
  Object.assign(memory.topic, { scheduled_count: 1, scheduled_recalled: 1 });
  memory.history[0]!.scheduled_for = now;
  memory.history.push(
    { observed_at: now, scheduled_for: "2027-01-01T01:00:00Z", version: 2, rating: "Good", reflection: "" },
    { observed_at: now, scheduled_for: null, version: 1, rating: "Hard", reflection: "" },
  );
  vi.mocked(readTopic).mockResolvedValue(memory);
  const w = render(); await flushPromises(); await press(w, "开始回忆");
  expect(w.text()).toContain("到期后复习 1 次，其中 1 次能独立想起");
  expect(w.get(".history").text()).toContain("首次自评");
  expect(w.get(".history").text()).toContain("提前练习");
  expect(w.get(".history").text()).toContain("到期复习");
  expect(w.text()).not.toContain("换个条件练习");
  await press(w, "用画面出个追问");
  expect(practice).not.toHaveBeenCalled();
  expect(requested).toHaveBeenCalledWith(expect.objectContaining({ variation: true, frame_count: 1, expected_version: 4 }));
  expect(JSON.stringify(requested.mock.calls)).not.toContain("Private");
});

it("can focus on later difficulties without leaking an old response across account changes", async () => {
  let finish!: (value: PlanList) => void;
  vi.mocked(listTopics)
    .mockResolvedValueOnce({ ...list, total: 3, more: true })
    .mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  const w = render(); await flushPromises(); await press(w, "只看卡点");
  expect(listTopics).toHaveBeenLastCalledWith("t", 0, 4, true);
  expect(w.text()).toContain("正在读取卡点");
  owner.value = undefined;
  finish({ ...list, topics: [{ ...summary, question: "Hidden material" }] });
  await flushPromises();
  expect(w.text()).not.toContain("Hidden material");
  expect(w.text()).not.toContain("Which case");
});

it("filters a complete plan in memory without changing course-wide counts", async () => {
  vi.mocked(listTopics).mockResolvedValueOnce({ ...list, total: 2, topics: [
    { ...summary, topic_id: "other", last_rating: "Good", question: "Already recalled" }, summary,
  ] });
  const w = render(); await flushPromises();
  await press(w, "只看卡点");
  expect(w.get(".focus-topic").text()).toContain("Which case");
  expect(w.text()).not.toContain("Already recalled");
  expect(w.text()).toContain("共 2 项");
  await press(w, "全部");
  expect(w.get(".focus-topic").text()).toContain("Already recalled");
  expect(listTopics).toHaveBeenCalledOnce();
});

it("uses course-wide recall counts and keeps a confidently missed choice in the local focus list", async () => {
  vi.mocked(listTopics).mockResolvedValueOnce({ ...list, total: 3, recalled_after_gap: 1, topics: [
    { ...summary, topic_id: "other", last_rating: "Easy", recalled_after_gap: true, needs_help: false },
    { ...summary, topic_id: "choice", last_rating: "Easy", needs_help: true, choice_correct: false, question: "Original choice" },
    { ...summary, topic_id: "early", last_rating: "Good", needs_help: false, recalled_after_gap: false },
  ] });
  const w = render(); await flushPromises();
  expect(w.get(".recall-summary summary").text()).toBe("到期能独立想起 1 项 · 待验证 1 项");
  await press(w, "只看卡点");
  expect(w.get(".focus-topic").text()).toContain("Original choice");
  expect(w.get(".focus-topic").text()).not.toContain("选错");
  expect(w.findAll(".entry")).toHaveLength(0);
  expect(w.get(".totals").text()).toContain("共 3 项");
  expect(listTopics).toHaveBeenCalledOnce();
});

it("does not turn a quick success into evidence of a delayed recall", async () => {
  const memory = structuredClone(detail);
  memory.history.unshift({ version: 5, observed_at: now, rating: "Good", reflection: "Hidden step" });
  Object.assign(memory.topic, { recalled_after_gap: false, needs_help: false, last_rating: "Good" });
  vi.mocked(readTopic).mockResolvedValue(memory);
  const w = render(); await flushPromises(); await press(w, "开始回忆");
  expect(w.text()).toContain("上次提前练习时能想起");
  expect(w.text()).not.toMatch(/Hidden step|试着换个条件/);
});

it("offers a pinned return without revealing notes, then reopens paid coaching", async () => {
  const saved = structuredClone(detail);
  saved.topic.supports_comparison = saved.topic.supports_adaptive = true;
  saved.topic.prior_coaching = { turn_id: "prior", challenge: "Old challenge", activity: "question", prompt: null, reply: null };
  saved.history.push({ version: 2, observed_at: now, rating: "Hard", reflection: "Previous note" });
  vi.mocked(readTopic).mockResolvedValue(saved);
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  expect(w.text()).not.toMatch(/Private note|Previous note|Old challenge/);
  await press(w, "帮我选下一步");
  expect(requested.mock.calls[0][0]).toMatchObject({ focus: "adaptive", expected_version: 4, previous_turn_id: "prior" });
  const link = { session_id: "s", turn_id: "next", focus: "adaptive" } as const;
  saved.history[0]!.guidance = [link];
  const again = render(); await flushPromises();
  await press(again, "开始回忆");
  expect(again.text()).not.toContain("帮我选下一步");
  await press(again, "回到上次辅导");
  expect(requested.mock.calls[1][0]).toEqual({ ...link, revision: 4 });
});

it("links a skill trend to its own evidence without sending the summary or exposing notebook text", async () => {
  const saved = structuredClone(detail);
  saved.topic.supports_comparison = saved.topic.supports_adaptive = true;
  saved.history.push({ version: 2, observed_at: now, rating: "Hard", reflection: "Private before" });
  saved.topic.learning_path = [{
    skill: "order", latest: "reasoned", last_difficulty: 2, observations: 3, review: 4,
    responses: { example: { reasoned: 1 } }, turn_id: "basis", session_id: "old", focus: "adaptive",
  }];
  vi.mocked(readTopic).mockResolvedValue(saved);
  const w = render(); await flushPromises();
  await press(w, "开始回忆");
  expect(w.text()).toContain("之前曾卡住");
  expect(w.text()).toContain("示范一步后");
  expect(w.text()).not.toContain("Private before");
  await press(w, "核对最近一次回应");
  expect(requested.mock.calls[0][0]).toEqual({ session_id: "old", turn_id: "basis", focus: "adaptive", revision: 4 });
});
