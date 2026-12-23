import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fetchScopeEvidence } from "../../api/learningScope";
import * as learningPlan from "../../api/learningPlan";
import { getEvidenceIndexStatus } from "../../api/qa";
import CourseTutorPanel from "./CourseTutorPanel.vue";
import QuestionHistory from "./QuestionHistory.vue";
import { cancelTutorTurn, continueTutorSession, createTutorSession, getTutorSession, listTutorSessions, questionHistory, submitTutorTurn } from "../../api/tutor";
import type { TutorSession, TutorTurn, TutorView } from "../../api/tutor";

vi.mock("../../api/qa", () => ({ getEvidenceIndexStatus: vi.fn() }));
vi.mock("../../api/learningScope", async importOriginal => ({
  ...await importOriginal<typeof import("../../api/learningScope")>(), fetchScopeEvidence: vi.fn(),
}));
vi.mock("../../api/tutor", () => ({ cancelTutorTurn: vi.fn(), continueTutorSession: vi.fn(), createTutorSession: vi.fn(), getTutorSession: vi.fn(), listTutorSessions: vi.fn(), questionHistory: vi.fn(), submitTutorTurn: vi.fn() }));
const session: TutorSession = { session_id: "s1", revision: 7, status: "active", model_calls: 2, max_calls: 60 };
const turn: TutorTurn = { turn_id: "t1", client_turn_id: "key", ordinal: 1, learner_text: "Explain BFS", socratic: false,
  status: "completed", outcome: "answered", answer: "BFS explores levels [e1]", evaluation: null, error_code: null,
  citations: [{ evidence_id: "e1", text: "BFS visits one level at a time.", start_ms: 1000, end_ms: 2000, source_type: "SUBTITLE" }] };
const initial: TutorView = { session, turns: [turn] };
const wrappers: ReturnType<typeof mount>[] = [];
function open(taskId = "course") { const w = mount(CourseTutorPanel, { props: { taskId } }); wrappers.push(w); return w; }
async function click(w: ReturnType<typeof open>, text: string) {
  const button = w.findAll("button").find(b => b.text().includes(text));
  expect(button, text).toBeDefined(); await button!.trigger("click"); await flushPromises();
}
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7 });
  vi.mocked(getTutorSession).mockResolvedValue(structuredClone(initial));
  vi.mocked(createTutorSession).mockResolvedValue({ session });
  vi.mocked(submitTutorTurn).mockResolvedValue(initial);
  vi.mocked(cancelTutorTurn).mockResolvedValue({ session, turns: [{ ...turn, status: "cancelled", outcome: "failed", answer: null, citations: [] }] });
});
afterEach(() => { wrappers.splice(0).forEach(w => w.unmount()); vi.useRealTimers(); });

describe("course Tutor", () => {
  it("removes the fallback timestamp on older servers without losing the question", async () => {
    const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
    wrappers.push(w);
    await flushPromises();
    w.vm.compose("关于 01:04 这段：", 64000, "Middle");
    await flushPromises();
    const input = w.get("textarea");
    expect(input.element.value).toBe("关于 01:04 这段：");
    expect(w.get('button[aria-label="发送"]').attributes("disabled")).toBeDefined();
    await w.get("form").trigger("submit");
    await input.setValue(input.element.value + "为什么？");
    await w.get('[aria-label="移除提问位置"]').trigger("click");
    expect(input.element.value).toBe("为什么？");
    expect(submitTutorTurn).not.toHaveBeenCalled();
  });
  it("restores history without creating sessions or model calls", async () => {
    const w = open(); await flushPromises();
    expect(w.text()).toContain("BFS explores levels");
    expect(createTutorSession).not.toHaveBeenCalled(); expect(submitTutorTurn).not.toHaveBeenCalled();
  });
  it("keeps the restore active when a learner starts typing before history arrives", async () => {
    let resolveHistory!: (value: TutorView) => void;
    vi.mocked(getTutorSession).mockImplementationOnce(() => new Promise(resolve => { resolveHistory = resolve; }));
    const w = open();
    await flushPromises();
    expect(w.get("header button").attributes("disabled")).toBeDefined();
    await w.get("textarea").setValue("Draft while restoring");
    await w.get("form").trigger("submit");
    expect(submitTutorTurn).not.toHaveBeenCalled();
    resolveHistory(initial);
    await flushPromises();
    expect(w.get("header button").attributes("disabled")).toBeUndefined();
    expect(w.get("textarea").element.value).toBe("Draft while restoring");
    expect(w.text()).toContain("BFS explores levels");
  });
  it("waits for a learnable course before loading conversations", async () => {
    const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true, waitingMessage: "正在准备课程" } });
    wrappers.push(w);
    await flushPromises();
    expect(listTutorSessions).not.toHaveBeenCalled();
    expect(w.text()).toContain("正在准备课程");
    await w.setProps({ waitingMessage: undefined });
    await flushPromises();
    expect(listTutorSessions).toHaveBeenCalledTimes(1);
    expect(w.text()).toContain("BFS explores levels");
  });
  it("retains verified answers but closes generation and practice after a shared trial stop", async () => {
    vi.mocked(getTutorSession).mockResolvedValue({ ...initial, provider_mode: "deepseek-flash", trial_calls_left: 1,
      trial_closed: true, turns: [turn, { ...turn, turn_id: "t2", status: "failed", outcome: "failed",
        error_code: "TUTOR_CITATION_MISMATCH", citations: [], answer: null }] });
    const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
    wrappers.push(w);
    await flushPromises();
    expect(w.text()).toContain("本次试学已结束");
    expect(w.text()).toContain("BFS explores levels");
    expect(w.text()).not.toMatch(/还可生成|重新提问|做一道练习/);
    expect(w.find("textarea").exists()).toBe(false);
  });
  it("recovers from service startup without replaying a turn", async () => {
    vi.useFakeTimers();
    vi.mocked(listTutorSessions).mockRejectedValueOnce({ response: { status: 503 } });
    const w = open();
    await flushPromises();
    await w.get("textarea").setValue("Draft");
    await vi.runAllTimersAsync();
    await flushPromises();
    expect(listTutorSessions).toHaveBeenCalledTimes(2);
    expect(w.text()).toContain("BFS explores levels");
    expect(w.get("textarea").element.value).toBe("Draft");
    expect(submitTutorTurn).not.toHaveBeenCalled();
  });
  it("discloses DeepSeek inputs before the first trial question", async () => {
    vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [], revision: 7, provider_mode: "deepseek-flash", trial_calls_left: 2 });
    const w = open(); await flushPromises();
    expect(w.text()).toContain("提问、对话上下文和检索到的课程片段将发送给 DeepSeek");
    expect(w.text()).toContain("最多还可生成 2 次");
    expect(w.text()).not.toContain("实验性 Mock 演示");
    expect(submitTutorTurn).not.toHaveBeenCalled();
  });
  it("inline citation and source actions retain authoritative id and revision", async () => {
    const w = open(); await flushPromises(); await click(w, "00:00:01 - 00:00:02");
    expect(w.emitted("seek")).toEqual([[1000, { evidenceId: "e1", revision: 7 }]]);
  });
  it("inline citation chip shows the cited time range instead of the raw evidence id", async () => {
    const w = open(); await flushPromises();
    const chip = w.find("button.citation");
    expect(chip.text()).toBe("00:00:01 - 00:00:02");
    expect(chip.attributes("aria-label")).toBe("定位出处 00:00:01 - 00:00:02");
    expect(chip.attributes("title")).toBe("Evidence e1");
    expect(w.find(".answer").text()).not.toContain("[e1]");
  });
  it("sends a follow-up with the same session and explicit Socratic toggle", async () => {
    const w = open(); await flushPromises();
    await w.find('input[type="checkbox"]').setValue(true);
    await w.find("textarea").setValue("Why is that?"); await w.find("form").trigger("submit"); await flushPromises();
    expect(submitTutorTurn).toHaveBeenCalledWith("course", "s1", expect.objectContaining({ text: "Why is that?", socratic: true }));
  });
  it("new conversation creates a session only when sending", async () => {
    const w = open(); await flushPromises(); await click(w, "新对话");
    expect(createTutorSession).not.toHaveBeenCalled();
    await w.find("textarea").setValue("Explain it"); await w.find("form").trigger("submit"); await flushPromises();
    expect(createTutorSession).toHaveBeenCalledTimes(1); expect(submitTutorTurn).toHaveBeenCalledTimes(1);
  });
  it("keeps the same question and session key while the course index is preparing", async () => {
    vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [], revision: 7 });
    vi.mocked(createTutorSession).mockRejectedValueOnce({ response: {
      status: 409, data: { code: "STUDY_INDEX_NOT_READY", message: "课程资料尚未就绪，请稍后重试" },
    } });
    const w = open(); await flushPromises();
    await w.find('input[type="checkbox"]').setValue(true);
    await w.find("textarea").setValue("Can I check this?");
    await w.find("form").trigger("submit"); await flushPromises();
    expect(w.text()).toContain("课程资料正在准备");
    expect(w.emitted("accessFailure")).toBeUndefined();
    expect(submitTutorTurn).not.toHaveBeenCalled();
    expect(createTutorSession).toHaveBeenCalledTimes(1);
    await w.find("form").trigger("submit"); await flushPromises();
    expect(vi.mocked(createTutorSession).mock.calls[0]).toEqual(vi.mocked(createTutorSession).mock.calls[1]);
    expect(submitTutorTurn).toHaveBeenCalledWith("course", expect.any(String),
      expect.objectContaining({ text: "Can I check this?", socratic: true }));
  });
  it("unknown transport result retries exact client id, text and mode", async () => {
    vi.mocked(submitTutorTurn).mockRejectedValueOnce(new Error("network"));
    const w = open(); await flushPromises(); await w.find("textarea").setValue("Why?");
    await w.find("form").trigger("submit"); await flushPromises();
    expect(w.text()).toContain("重试同一条消息"); await w.find("form").trigger("submit"); await flushPromises();
    expect(vi.mocked(submitTutorTurn).mock.calls[0]).toEqual(vi.mocked(submitTutorTurn).mock.calls[1]);
  });
  it("lost session creation uses same request key on retry", async () => {
    vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [], revision: 7 });
    vi.mocked(createTutorSession).mockRejectedValueOnce(new Error("network"));
    const w = open(); await flushPromises(); await w.find("textarea").setValue("Explain BFS");
    await w.find("form").trigger("submit"); await flushPromises();
    await w.find("form").trigger("submit"); await flushPromises();
    expect(vi.mocked(createTutorSession).mock.calls[0]).toEqual(vi.mocked(createTutorSession).mock.calls[1]);
  });
  it("insufficient evidence has explicit state without showing fabricated claims", async () => {
    vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, outcome: "insufficient_evidence", missing: [turn.learner_text], answer: "I don't know from this course.", citations: [] }] });
    const w = open(); await flushPromises(); expect(w.text()).toContain("检索到的片段不足以回答");
    expect(w.text()).not.toContain("课程证据尚不足以回答「");
    expect(w.find(".citation").exists()).toBe(false);
  });
  it("failed turns never display any rejected candidate", async () => {
    vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, status: "failed", outcome: "failed", answer: "REJECTED SECRET" }] });
    const w = open(); await flushPromises(); expect(w.text()).toContain("未发布回答"); expect(w.text()).not.toContain("REJECTED SECRET");
  });
  it("Socratic prompt and reply evaluation are visible", async () => {
    vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, outcome: "socratic_prompt", answer: "What does the next level mean? [e1]", evaluation: "Compare your reasoning [e1]" }] });
    const w = open(); await flushPromises(); expect(w.text()).toContain("引导思考"); expect(w.text()).toContain("Compare your reasoning");
  });
  it("cancels an active turn and restores cancellation state", async () => {
    vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, status: "running", outcome: null, answer: null }] });
    const w = open(); await flushPromises(); await click(w, "取消");
    expect(cancelTutorTurn).toHaveBeenCalledWith("course", "s1", "key"); expect(w.text()).toContain("已取消");
  });
  it("polls queued turns and restores completion", async () => {
    vi.useFakeTimers();
    vi.mocked(getTutorSession).mockResolvedValueOnce({ session, turns: [{ ...turn, status: "queued", answer: null }] }).mockResolvedValue(initial);
    const w = open(); await flushPromises(); expect(w.text()).toContain("正在查找");
    await vi.advanceTimersByTimeAsync(701); await flushPromises(); expect(w.text()).toContain("BFS explores levels");
  });
  it("late old-course history cannot replace new-course state", async () => {
    let resolve!: (value: TutorView) => void;
    vi.mocked(getTutorSession).mockImplementationOnce(() => new Promise(r => { resolve = r; }));
    const w = open("old"); await flushPromises(); await w.setProps({ taskId: "new" }); await flushPromises();
    resolve({ session, turns: [{ ...turn, answer: "STALE PRIVATE" }] }); await flushPromises();
    expect(w.text()).not.toContain("STALE PRIVATE"); expect(w.text()).toContain("BFS explores levels");
  });
  it("revision or permission errors remove cached history", async () => {
    const w = open(); await flushPromises();
    vi.mocked(submitTutorTurn).mockRejectedValueOnce({ response: { status: 409 } });
    await w.find("textarea").setValue("why"); await w.find("form").trigger("submit"); await flushPromises();
    expect(w.text()).not.toContain("BFS explores levels"); expect(w.emitted("accessFailure")).toHaveLength(1);
  });
  it("exhausted session budget disables sending and permits a new conversation", async () => {
    vi.mocked(getTutorSession).mockResolvedValue({ ...initial, session: { ...session, model_calls: 60 } });
    const w = open(); await flushPromises(); expect(w.text()).toContain("预算已用完");
    expect(w.find('button[type="submit"]').attributes("disabled")).toBeDefined();
    await click(w, "新对话"); expect(w.text()).not.toContain("预算已用完");
  });
  it("renders untrusted learner and evidence text without HTML", async () => {
    vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, answer: '<img src=x onerror="alert(1)"> [e1]' }] });
    const w = open(); await flushPromises(); expect(w.find("img").exists()).toBe(false); expect(w.text()).toContain("<img");
  });
  it("a late poll cannot replace a newer cancellation response", async () => {
    vi.useFakeTimers();
    const running: TutorView = { session, turns: [{ ...turn, status: "running", answer: null }] };
    let resolve!: (value: TutorView) => void;
    vi.mocked(getTutorSession).mockResolvedValueOnce(running)
      .mockImplementationOnce(() => new Promise(r => { resolve = r; }));
    const w = open(); await flushPromises();
    await vi.advanceTimersByTimeAsync(701); await flushPromises();
    await click(w, "取消"); resolve(running); await flushPromises();
    expect(w.text()).toContain("已取消"); expect(w.text()).not.toContain("正在查找");
  });
  it("a definite busy response permits refreshing the original session", async () => {
    vi.mocked(submitTutorTurn).mockRejectedValueOnce({ response: { status: 409, data: { message: "SESSION_BUSY" } } });
    const w = open(); await flushPromises();
    await w.find("textarea").setValue("why"); await w.find("form").trigger("submit"); await flushPromises();
    expect(w.text()).toContain("BFS explores levels"); expect(w.text()).not.toContain("重试同一条消息");
    expect(w.emitted("accessFailure")).toBeUndefined();
  });
});

// Lightweight candidate shares the authenticated UI and explicit stop states.
describe("light Tutor", () => {
  it("uses the server six-turn cap and shows its one-request boundary", async () => {
    vi.mocked(getTutorSession).mockResolvedValue({ session: { ...session, engine: "light", max_turns: 6, max_calls: 6 }, turns: Array.from({ length: 6 }, (_, i) => ({ ...turn, turn_id: `t${i}` })) });
    const w = open(); await flushPromises();
    expect(w.text()).toContain("每轮最多一次生成");
    expect(w.find('button[type="submit"]').attributes("disabled")).toBeDefined();
  });
  it("shows a stopped generation without displaying its rejected body", async () => {
    vi.mocked(getTutorSession).mockResolvedValue({ session: { ...session, engine: "light" }, turns: [{ ...turn, status: "failed", answer: "REJECTED", error_code: "TUTOR_SOURCE_ONLY" }] });
    const w = open(); await flushPromises();
    expect(w.text()).toContain("TUTOR_SOURCE_ONLY"); expect(w.text()).not.toContain("REJECTED");
  });
});

describe("lesson history", () => {
  it("loads only the latest non-empty active transcript of this revision and opens older turns on demand", async () => {
    vi.mocked(listTutorSessions).mockResolvedValue({ revision: 7, sessions: [
      { ...session, session_id: "stale", revision: 6, first_question: "stale question" },
      { ...session, session_id: "empty", first_question: null },
      { ...session, first_question: turn.learner_text },
      { ...session, session_id: "older", first_question: "First principles" },
    ] });
    const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
    wrappers.push(w);
    await flushPromises();
    expect(vi.mocked(getTutorSession).mock.calls).toEqual([["course", "s1"]]);
    expect(w.get("select").text()).not.toContain("stale question");
    expect(w.get("select").text()).toContain("First principles");
    await w.get("select").setValue("older");
    expect(getTutorSession).toHaveBeenLastCalledWith("course", "older");
    expect(submitTutorTurn).not.toHaveBeenCalled();
  });

  it("keeps sessions on older servers selectable without bulk-reading turns", async () => {
    vi.mocked(listTutorSessions).mockResolvedValue({ revision: 7, sessions: [session, { ...session, session_id: "older" }] });
    const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
    wrappers.push(w);
    await flushPromises();
    expect(w.get("select").text()).toContain("对话 1");
    expect(getTutorSession).toHaveBeenCalledTimes(1);
  });
});

it("keeps a chosen instant through playback and retries, including zero, without replacing a draft", async () => {
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true });
  const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true, playbackMs: 0 } });
  wrappers.push(w);
  await flushPromises();
  await w.get("textarea").setValue("这里为什么？");
  await w.get(".focus-row button").trigger("click");
  await w.setProps({ playbackMs: 65000 });
  expect(w.get(".focus-row").text()).toContain("00:00");
  vi.mocked(submitTutorTurn).mockRejectedValueOnce(new Error("offline"));
  await w.get("form").trigger("submit"); await flushPromises();
  await w.get("form").trigger("submit"); await flushPromises();
  const calls = vi.mocked(submitTutorTurn).mock.calls;
  expect(calls[0][2]).toMatchObject({ text: "这里为什么？", anchor_ms: 0 });
  expect(calls[1]).toEqual(calls[0]);
  expect(w.get(".focus-row").text()).toContain("01:05");
});

it("preserves trial history at the shared cap and prevents submitting via Enter", async () => {
  vi.mocked(getTutorSession).mockResolvedValue({ ...initial, provider_mode: "deepseek-flash", trial_calls_left: 0 });
  const w = open(); await flushPromises();
  expect(w.text()).toContain("试学次数已用完");
  expect(w.text()).toContain("BFS explores levels");
  await w.get("textarea").setValue("Test");
  await w.get("form").trigger("submit");
  expect(submitTutorTurn).not.toHaveBeenCalled();
});

it('starts from the chosen answer, excluding answer prose and other turns', async () => {
  const next = { ...turn, turn_id: "next", ordinal: 2, learner_text: "Another topic" };
  vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [
    { ...turn, anchor_ms: 1200 }, next,
    { ...next, turn_id: "missing", ordinal: 3, outcome: "insufficient_evidence", citations: [] },
  ] });
  const panel = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
  wrappers.push(panel);
  await flushPromises();
  const actions = panel.findAll(".practice-shortcut");
  expect(actions).toHaveLength(2);
  await actions[0]!.trigger("click");
  expect(panel.emitted('practice')).toEqual([[{
    taskId: "course", revision: 7, question: "Explain BFS", anchorMs: 1200,
    sources: [{ evidence_id: "e1", start_ms: 1000, end_ms: 2000, text: "BFS visits one level at a time.", source_type: "SUBTITLE" }],
  }]]);
});

describe("per-tab Tutor drafts", () => {
  const older = { ...session, session_id: "earlier" };
  function signedIn(userId = 11, taskId = "course") {
    const w = mount(CourseTutorPanel, { props: { userId, taskId, lesson: true } });
    wrappers.push(w);
    return w;
  }
  beforeEach(() => {
    sessionStorage.clear();
    vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session, older], revision: 7, supports_focus: true });
    vi.mocked(getTutorSession).mockImplementation(async (_task, id) => ({ ...initial, session: { ...session, session_id: id } }));
  });
  afterEach(() => sessionStorage.clear());

  it("offers a read-only history lookup when an earlier detail cannot be established", async () => {
    vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_history: true });
    vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, needs_dialogue: true,
      outcome: "insufficient_evidence", answer: "NEED_DIALOGUE", citations: [] }] });
    vi.mocked(questionHistory).mockResolvedValue({ revision: 7, questions: [], next_before: null });
    const w = signedIn();
    await flushPromises();
    expect(w.text()).toContain("回到原来的问答");
    expect(w.text()).not.toContain("NEED_DIALOGUE");
    expect(questionHistory).not.toHaveBeenCalled();
    const dialog = document.querySelector<HTMLDialogElement>('dialog[aria-label="本课提问记录"]')!;
    dialog.showModal = () => { dialog.open = true; };
    dialog.close = () => { dialog.open = false; };
    await click(w, "查找之前的提问");
    expect(dialog.open).toBe(true);
    expect(questionHistory).toHaveBeenCalledOnce();
    expect(submitTutorTurn).not.toHaveBeenCalled();
  });

  it("continues one old exchange, leaves the original draft intact and sends no image implicitly", async () => {
    const child = { ...session, session_id: "child", model_calls: 0, continued: true, first_question: null };
    const parent = { ...initial, turns: [turn, { ...turn, turn_id: "newer", ordinal: 2, learner_text: "Unrelated" }] };
    const result = { session: child, turns: [], continuation: {
      session_id: "s1", ordinal: 1, turn_id: turn.turn_id, learner_text: turn.learner_text, images: [2000, 5000],
    } };
    vi.mocked(listTutorSessions).mockResolvedValue({ revision: 7, sessions: [session], supports_continuation: true,
      supports_focus: true, supports_passage: true, personal: { configured: true, remaining: 2, unsettled: false, max_frames: 3 } });
    vi.mocked(getTutorSession).mockImplementation(async (_, id) => id === "child" ? result : parent);
    vi.mocked(continueTutorSession).mockRejectedValueOnce(Error("disconnected")).mockResolvedValue(result);
    const w = signedIn(); await flushPromises();
    await w.get("textarea").setValue("Keep my old draft");
    await click(w, "单独追问这一条");
    expect(w.get("textarea").element.value).toBe("Keep my old draft");
    await click(w, "单独追问这一条");
    expect(vi.mocked(continueTutorSession).mock.calls[0]).toEqual(vi.mocked(continueTutorSession).mock.calls[1]);
    expect(continueTutorSession).toHaveBeenLastCalledWith("course", 7, "t1", expect.any(String));
    expect(w.text()).toContain("从第 1 问继续");
    expect(w.text()).not.toContain("Unrelated");
    expect(w.get("textarea").element.value).toBe("");
    expect(w.get("select").element.value).toBe("child");
    await w.get("textarea").setValue("Child draft");
    await click(w, "打开原问答");
    expect(w.get("textarea").element.value).toBe("Keep my old draft");
    await w.get("select").setValue("child"); await flushPromises();
    expect(w.get("textarea").element.value).toBe("Child draft");
    expect(submitTutorTurn).not.toHaveBeenCalled();
    expect(createTutorSession).not.toHaveBeenCalled();
    await w.get("form").trigger("submit"); await flushPromises();
    expect(submitTutorTurn).toHaveBeenCalledWith("course", "child", {
      client_turn_id: expect.any(String), text: "Child draft", socratic: false,
    });
  });

  it("offers continuation after the local turn budget and requires an explicit selection to reuse images", async () => {
    const full = { ...session, max_turns: 1 };
    vi.mocked(listTutorSessions).mockResolvedValue({ revision: 7, sessions: [full], supports_continuation: true,
      supports_focus: true, supports_passage: true, personal: { configured: true, remaining: 1, unsettled: false, max_frames: 3 } });
    vi.mocked(getTutorSession).mockResolvedValue({ ...initial, session: full });
    vi.mocked(continueTutorSession).mockResolvedValue({
      session: { ...session, session_id: "fresh" }, turns: [],
      continuation: { session_id: "s1", ordinal: 1, turn_id: turn.turn_id, learner_text: turn.learner_text, images: [2000, 0] },
    });
    const w = signedIn(); await flushPromises();
    expect(w.text()).toContain("已达到上限");
    await click(w, "单独追问这一条");
    await click(w, "选用原来的 2 张画面");
    expect(submitTutorTurn).not.toHaveBeenCalled();
    await w.get("textarea").setValue("Try again");
    await w.get("form").trigger("submit"); await flushPromises();
    expect(submitTutorTurn).toHaveBeenCalledWith("course", "fresh", expect.objectContaining({ frame_ms: [2000, 0], visual_revision: 7 }));
  });

  it("opens the selected historical coaching step without composing or charging, including during restore", async () => {
    vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_history: true });
    vi.mocked(getTutorSession).mockImplementation(async (_task, id) => id === older.session_id ? {
      session: older, turns: [{ ...turn, guided: { topic_id: "item", expected_version: 1, focus: "reflection" },
        next_action: { kind: "question", text: "How many nodes?" } }],
    } : initial);
    const w = signedIn();
    const pointer = { session_id: older.session_id, turn_id: turn.turn_id, focus: "reflection" } as const;
    w.vm.prepareGuidance({ ...pointer, revision: 7 });
    await flushPromises();
    expect(w.get("select").element.value).toBe(older.session_id);
    expect(w.text()).toContain("How many nodes?");
    expect(w.find(".guide").exists()).toBe(false);
    expect(createTutorSession).not.toHaveBeenCalled();
    expect(submitTutorTurn).not.toHaveBeenCalled();
    await w.get("textarea").setValue("my draft");
    vi.mocked(getTutorSession).mockClear();
    w.vm.prepareGuidance({ ...pointer, revision: 6 });
    await flushPromises();
    expect(getTutorSession).not.toHaveBeenCalled();
    expect(w.get("textarea").element.value).toBe("my draft");
    expect(w.text()).toContain("请回到计划重新选择");
  });

  it("reopens an older question outside the recent page and reauthorizes its draft on reload", async () => {
    vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_history: true });
    const w = signedIn();
    await flushPromises();
    await w.get("textarea").setValue("new draft");
    w.getComponent(QuestionHistory).vm.$emit("choose", { session_id: older.session_id, turn_id: "t1" });
    await flushPromises();
    expect(w.get("select").element.value).toBe(older.session_id);
    expect(w.get("textarea").element.value).toBe("");
    await w.get("textarea").setValue("older draft");
    w.unmount();
    const again = signedIn();
    await flushPromises();
    expect(getTutorSession).toHaveBeenLastCalledWith("course", older.session_id);
    expect(again.get("textarea").element.value).toBe("older draft");
    await again.get("select").setValue(session.session_id);
    await flushPromises();
    expect(again.get("textarea").element.value).toBe("new draft");
    again.getComponent(QuestionHistory).vm.$emit("accessFailure");
    await flushPromises();
    expect(again.find("select").exists()).toBe(false);
    expect(again.text()).not.toContain("BFS explores levels");
    expect(again.emitted("accessFailure")).toHaveLength(1);
    expect(submitTutorTurn).not.toHaveBeenCalled();
  });

  it("isolates timestamps, guidance mode and text across history, new questions, and reloads", async () => {
    const w = signedIn(); await flushPromises();
    await w.get("select").setValue(older.session_id); await flushPromises();
    w.vm.compose("关于开头", 0, "A private transcript excerpt");
    await w.get("textarea").setValue("先找谁？");
    await w.get('input[type="checkbox"]').setValue(true);
    await click(w, "新对话");
    expect(w.get("textarea").element.value).toBe("");
    expect(w.find(".focus-context").exists()).toBe(false);
    expect(w.get('input[type="checkbox"]').element).toHaveProperty("checked", false);
    await w.get("textarea").setValue("另一个问题");
    await w.get("select").setValue(older.session_id); await flushPromises();
    expect(w.get(".focus-context").text()).toContain("A private transcript excerpt");
    expect(JSON.stringify(sessionStorage)).not.toContain("A private transcript excerpt");
    const reopened = signedIn(); await flushPromises();
    expect(reopened.get("select").element.value).toBe(older.session_id);
    expect(reopened.get("textarea").element.value).toBe("先找谁？");
    expect(reopened.get(".focus-row").text()).toContain("00:00");
    expect(reopened.get('input[type="checkbox"]').element).toHaveProperty("checked", true);
    await click(reopened, "新对话");
    expect(reopened.get("textarea").element.value).toBe("另一个问题");
    expect(createTutorSession).not.toHaveBeenCalled();
    expect(submitTutorTurn).not.toHaveBeenCalled();
  });

  it("cannot restore a draft for another account, course or evidence revision", async () => {
    const w = signedIn(); await flushPromises();
    await w.get("textarea").setValue("Private");
    const otherUser = signedIn(22);
    const otherTask = signedIn(11, "another");
    await flushPromises();
    vi.mocked(listTutorSessions).mockResolvedValue({ revision: 8, sessions: [] });
    const otherVersion = signedIn(); await flushPromises();
    for (const next of [otherUser, otherTask, otherVersion]) {
      expect(next.get("textarea").element.value).toBe("");
    }
    await w.setProps({ userId: 22 }); await flushPromises();
    expect(w.get("textarea").element.value).toBe("");
  });

  it("reconciles a lost receipt on reload without repeating the turn", async () => {
    const w = signedIn(); await flushPromises();
    vi.mocked(submitTutorTurn).mockRejectedValueOnce(new Error("lost"));
    await w.get("textarea").setValue("这一段呢？");
    await w.get("form").trigger("submit"); await flushPromises();
    const request = vi.mocked(submitTutorTurn).mock.calls[0]![2];
    vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, client_turn_id: request.client_turn_id }] });
    const fresh = signedIn(); await flushPromises();
    expect(fresh.get("textarea").element.value).toBe("");
    expect(fresh.get("textarea").element.disabled).toBe(false);
    expect(submitTutorTurn).toHaveBeenCalledTimes(1);
    expect(createTutorSession).not.toHaveBeenCalled();
  });

  it("keeps the original request key after reloading an unconfirmed new session", async () => {
    vi.mocked(listTutorSessions).mockResolvedValue({ revision: 7, sessions: [] });
    vi.mocked(createTutorSession).mockRejectedValueOnce(new Error("lost"));
    const w = signedIn(); await flushPromises();
    await w.get("textarea").setValue("第一问");
    await w.get("form").trigger("submit"); await flushPromises();
    const fresh = signedIn(); await flushPromises();
    expect(fresh.get("textarea").element.disabled).toBe(true);
    expect(fresh.get("textarea").element.value).toBe("第一问");
    expect(createTutorSession).toHaveBeenCalledTimes(1);
    await fresh.get("form").trigger("submit"); await flushPromises();
    expect(vi.mocked(createTutorSession).mock.calls[0]).toEqual(vi.mocked(createTutorSession).mock.calls[1]);
    expect(submitTutorTurn).toHaveBeenCalledTimes(1);
  });
});

it("makes an explicit subtitle local by default and keeps that choice on a lost receipt", async () => {
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true, supports_passage: true });
  const props = { taskId: "restricted", userId: 7301, lesson: true };
  const w = mount(CourseTutorPanel, { props });
  await flushPromises();
  w.vm.compose("关于 00:00 这段：", 0, "Only this line.");
  await flushPromises();
  expect((w.get(".passage-mode input").element as HTMLInputElement).checked).toBe(true);
  await w.get("textarea").setValue("这里的条件呢？");
  vi.mocked(submitTutorTurn).mockRejectedValueOnce(new Error("offline"));
  await w.get("form").trigger("submit");
  await flushPromises();
  const sent = vi.mocked(submitTutorTurn).mock.calls[0]![2];
  expect(sent).toMatchObject({ text: "这里的条件呢？", anchor_ms: 0, passage_revision: 7 });
  expect(w.get(".passage-mode input").attributes("disabled")).toBeDefined();
  w.unmount();
  const again = mount(CourseTutorPanel, { props });
  wrappers.push(again);
  await flushPromises();
  expect((again.get(".passage-mode input").element as HTMLInputElement).checked).toBe(true);
  expect(again.text()).not.toContain("Only this line.");
  expect(submitTutorTurn).toHaveBeenCalledTimes(1);
  await again.get("form").trigger("submit");
  await flushPromises();
  expect(submitTutorTurn).toHaveBeenLastCalledWith("restricted", session.session_id, sent);
});

it("never silently upgrades a stored passage to course search when capability is unavailable", async () => {
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true, supports_passage: true });
  const props = { taskId: "limited", userId: 7302, lesson: true };
  const w = mount(CourseTutorPanel, { props });
  await flushPromises();
  w.vm.compose(undefined, 1200, "Here.");
  await w.get("textarea").setValue("Why?");
  w.unmount();
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true });
  const again = mount(CourseTutorPanel, { props });
  wrappers.push(again);
  await flushPromises();
  expect(again.text()).toContain("当前无法限定范围");
  await again.get("form").trigger("submit");
  expect(submitTutorTurn).not.toHaveBeenCalled();
  await again.get(".passage-mode input").setValue(false);
  await again.get("form").trigger("submit");
  await flushPromises();
  expect(vi.mocked(submitTutorTurn).mock.calls[0]![2]).toMatchObject({ text: "Why?", anchor_ms: 1200 });
  expect(vi.mocked(submitTutorTurn).mock.calls[0]![2]).not.toHaveProperty("passage_revision");
});

it("a local refusal offers a wider draft, not an automatic second turn", async () => {
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true, supports_passage: true });
  vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, anchor_ms: 1200,
    passage_only: true, outcome: "insufficient_evidence", answer: null, citations: [] }] });
  const w = mount(CourseTutorPanel, { props: { taskId: "refused", lesson: true } });
  wrappers.push(w);
  await flushPromises();
  await click(w, "改用整课资料");
  expect(w.get("textarea").element.value).toBe(turn.learner_text);
  expect((w.get(".passage-mode input").element as HTMLInputElement).checked).toBe(false);
  expect(submitTutorTurn).not.toHaveBeenCalled();
  await w.get("form").trigger("submit");
  await flushPromises();
  expect(vi.mocked(submitTutorTurn).mock.calls[0]![2]).toMatchObject({ text: turn.learner_text, anchor_ms: 1200 });
  expect(vi.mocked(submitTutorTurn).mock.calls[0]![2]).not.toHaveProperty("passage_revision");
});

describe("learner-controlled self-check", () => {
  async function show(overrides: Partial<TutorTurn> = {}) {
    const personal = { configured: true, remaining: 3, unsettled: false, max_frames: 3 };
    vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
      supports_passage: true, provider_mode: "personal-flash", personal });
    vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, outcome: "socratic_prompt",
      answer: "Which node comes first? [e1]", socratic: true, ...overrides }] });
    const w = mount(CourseTutorPanel, { props: { taskId: "self-check", lesson: true, suggestionsVisible: true } });
    wrappers.push(w);
    await flushPromises();
    return w;
  }

  it("drafts a transfer check only on request and preserves edits", async () => {
    const w = await show(turn);
    await click(w, "换个情境考我");
    expect(w.get("textarea").element.value).toContain("刚才的原理");
    await w.get("textarea").setValue("用新地图问我一步");
    await click(w, "换个情境考我");
    expect(submitTutorTurn).not.toHaveBeenCalled();
    await w.get("form").trigger("submit");
    await flushPromises();
    expect(submitTutorTurn).toHaveBeenCalledWith("self-check", "s1", expect.objectContaining({
      text: "用新地图问我一步", socratic: true }));
  });

  it.each([{ passage_only: true }, { frames_only: true }, { observed_ms: [0] }])(
    "does not expand restricted context or reuse pictures in a transfer draft", async overrides => {
      expect((await show({ ...turn, ...overrides })).text()).not.toContain("换个情境考我");
    });

  it("offers a reply without replacing an unfinished attempt or sending it", async () => {
    const w = await show();
    expect(w.text()).not.toContain("另一个例子");
    await click(w, "我来试答");
    expect(w.get("textarea").attributes("placeholder")).toContain("你的判断");
    await w.get("textarea").setValue("先看它的邻居");
    expect(w.get(".check-actions button:last-child").attributes("disabled")).toBeDefined();
    expect(submitTutorTurn).not.toHaveBeenCalled();
    await w.get("form").trigger("submit");
    await flushPromises();
    expect(submitTutorTurn).toHaveBeenCalledWith("self-check", "s1", expect.objectContaining({
      text: "先看它的邻居", socratic: true }));
  });

  it("prepares a full explanation with the same image on explicit choice only", async () => {
    const w = await show({ observed_ms: [1000] });
    await click(w, "请讲完整思路");
    expect(w.get("textarea").element.value).toContain("完整解答");
    expect(submitTutorTurn).not.toHaveBeenCalled();
    await w.get("form").trigger("submit");
    await flushPromises();
    expect(submitTutorTurn).toHaveBeenCalledWith("self-check", "s1", expect.objectContaining({
      frame_ms: [1000], socratic: false }));
  });

  it.each([{ passage_only: true }, { frames_only: true }])("keeps restricted context explicit", async overrides => {
    expect((await show(overrides)).find(".check-actions").exists()).toBe(false);
  });
});

it("offers an editable course map with no automatic charge and respects a local anchor", async () => {
  const personal = { configured: true, remaining: 5, unsettled: false };
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [], revision: 7, supports_focus: true,
    supports_passage: true, provider_mode: "personal-flash", personal });
  const w = mount(CourseTutorPanel, { props: { taskId: "outline", lesson: true, suggestionsVisible: true } });
  wrappers.push(w);
  await flushPromises();
  await click(w, "梳理整节课");
  expect(w.get("textarea").element.value).toContain("授课顺序");
  expect(w.text()).toContain("可能用到更多原文");
  expect(createTutorSession).not.toHaveBeenCalled();
  expect(submitTutorTurn).not.toHaveBeenCalled();
  await w.get("textarea").setValue("我自己的问题");
  expect(w.get(".tutor-empty button").attributes("disabled")).toBeDefined();
  w.vm.compose("定位", 1400, "原文");
  await flushPromises();
  expect(w.get("textarea").element.value).toBe("我自己的问题");
  expect(w.text()).not.toContain("梳理整节课");
  expect(w.text()).not.toContain("核心概念是什么");
});

it("distinguishes partial transcript coverage from a complete read", async () => {
  vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, coverage: "windows",
    transcript: { available: 814, included: 135 } }] });
  const w = mount(CourseTutorPanel, { props: { taskId: "windows", lesson: true } });
  wrappers.push(w);
  await flushPromises();
  expect(w.get(".answer-byline").text()).toContain("135 / 814 条原文");
});

it("searches the displayed map without exposing evidence keys or losing the previous reading position", async () => {
  const [a, b, c] = ["a".repeat(64), "b".repeat(64), "c".repeat(64)] as const;
  const citations = [a, b, c].map((evidence_id, i) => ({
    ...turn.citations[0]!, evidence_id, start_ms: i * 10000, end_ms: i * 10000 + 3000,
  }));
  const answer = "## 开头\n对照 [" + a + "][" + c + "]\n\n## 演示\n用 `for` 循环 [" + b + "]";
  vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, lesson_map: true, answer, citations }] });
  const w = mount(CourseTutorPanel, { props: { taskId: "map", lesson: true, playbackMs: 0 } });
  wrappers.push(w);
  await flushPromises();
  const search = w.get('.reading input[type="search"]');
  const topics = w.findAll(".topic");
  expect(w.findAll(".reading-body")).toHaveLength(1);
  await search.setValue("Ｂ".repeat(16));
  expect(w.get(".reading h4").text()).toContain("0 / 2");
  await search.setValue("Ｆｏｒ循环");
  expect(w.get(".reading h4").text()).toContain("1 / 2");
  expect(topics[0]!.attributes("style")).toContain("display: none");
  await search.trigger("keydown", { key: "Enter" });
  expect(topics[1]!.attributes("open")).toBeDefined();
  await click(w, "清空");
  expect(topics[0]!.attributes("open")).toBeDefined();
  expect(topics[1]!.attributes("open")).toBeUndefined();
  await w.setProps({ playbackMs: 12000 });
  await click(w, "定位播放处");
  expect(topics[1]!.attributes("open")).toBeDefined();
  expect(topics[1]!.get("p[role=status]").text()).toContain("00:10");
  await w.setProps({ playbackMs: 33000 });
  await click(w, "定位播放处");
  expect(topics[0]!.get("p[role=status]").text()).toContain("00:20");
  expect(w.emitted("seek")).toBeUndefined();
  expect(submitTutorTurn).not.toHaveBeenCalled();
});

it("opens a source at the selected occurrence, including repeated links inside a course map", async () => {
  const id = "c".repeat(64);
  const source = { ...turn.citations[0]!, evidence_id: id, quotes: ["Rechecked", "original."], quote_groups: [[0], [1]] };
  const answer = "## 开头\n第一步 [" + id + "]\n\n## 接下来\n第二步 [" + id + "]";
  vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, lesson_map: true, answer, citations: [source] }] });
  vi.mocked(getEvidenceIndexStatus).mockResolvedValue({ status: "READY", revision: 7 } as never);
  vi.mocked(fetchScopeEvidence).mockResolvedValue({
    revision: 7, stale: false, nextCursor: null, learningScopeVersion: 1,
    items: [{ evidenceId: id, sourceType: "SUBTITLE", startMs: 1000, endMs: 2000, revision: 7,
      retrievable: true, normalizedText: "Rechecked original." }],
  });
  const w = mount(CourseTutorPanel, { props: { taskId: "map", lesson: true } });
  wrappers.push(w);
  await flushPromises();
  expect(w.findAll(".topic summary").map(s => s.text())).toEqual(["00:01开头", "00:01接下来"]);
  expect(w.get(".topic").attributes("open")).toBeDefined();
  await click(w, "全部展开");
  const triggers = w.findAll(".topic .citation");
  expect(triggers.map(t => t.attributes("aria-label"))).toEqual(["课程出处 00:01", "课程出处 00:01 · 第2处"]);
  expect(w.findAll(".topic .quick-replay").map(t => t.attributes("aria-label"))).toEqual(["直接回看 00:01", "直接回看 00:01 · 第2处"]);
  await triggers[1]!.trigger("click");
  await flushPromises();
  expect(triggers.map(t => t.attributes("aria-expanded"))).toEqual(["false", "true"]);
  expect(w.findAll(".topic")[0]!.find(".course-source").exists()).toBe(false);
  expect(w.findAll(".topic")[1]!.get(".course-source").text()).toContain("Rechecked original.");
  expect(w.findAll(".course-source mark").map(x => x.text())).toEqual(["original."]);
  await click(w, "收起出处");
  expect(w.find(".course-source").exists()).toBe(false);
  await triggers[0]!.trigger("click");
  await flushPromises();
  expect(w.findAll(".course-source mark").map(x => x.text())).toEqual(["Rechecked"]);
  await click(w, "全部收起");
  await w.get(".topic").trigger("toggle");
  expect(w.find(".course-source").exists()).toBe(false);
  expect(submitTutorTurn).not.toHaveBeenCalled();
});

it("starts a topic-specific draft or exercise without sending, overwriting or including other sections", async () => {
  const [first, second, frame] = ["a", "b", "c"].map(k => k.repeat(64)) as [string, string, string];
  const sources = [first, second, frame].map((evidence_id, i) => ({ ...turn.citations[0]!, evidence_id,
    start_ms: (i + 1) * 1000, end_ms: (i + 2) * 1000, source_type: i === 2 ? "FRAME" : "SUBTITLE" }));
  const answer = `## 开头
概念 [${first}]

## 举例
演示 [${frame}] [${second}]
补充 [${second}]`;
  vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, lesson_map: true, answer, citations: sources }] });
  const w = mount(CourseTutorPanel, { props: { taskId: "map", lesson: true } });
  wrappers.push(w);
  await flushPromises();
  await click(w, "全部展开");
  const buttons = w.findAll(".topic")[1]!.findAll(".topic-actions button");
  expect(buttons[1]!.text()).toContain("1 段原文");
  await buttons[1]!.trigger("click");
  expect(w.emitted("practice")).toEqual([[{ taskId: "map", revision: 7, question: expect.stringContaining("举例"),
    anchorMs: 2000, sources: [sources[1]] }]]);
  const draft = w.get("textarea");
  await draft.setValue("我自己的问题");
  expect(buttons[0]!.attributes("disabled")).toBeDefined();
  await buttons[0]!.trigger("click");
  expect(draft.element.value).toBe("我自己的问题");
  await draft.setValue("");
  await buttons[0]!.trigger("click");
  expect(draft.element.value).toContain("举例");
  expect(w.text()).toContain("00:02");
  expect(submitTutorTurn).not.toHaveBeenCalled();
});

it("leaves code headings inert and preserves every paragraph if a map has no verified structure", async () => {
  const answer = "Intro [e1]\n\n```python\n## comment\npass\n```\n\nConclusion [e1]";
  vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, lesson_map: true, answer }] });
  const w = mount(CourseTutorPanel, { props: { taskId: "plain", lesson: true } });
  wrappers.push(w);
  await flushPromises();
  expect(w.find(".topic").exists()).toBe(false);
  expect(w.get("pre").text()).toContain("## comment");
  await w.findAll(".citation")[0]!.trigger("click");
  await flushPromises();
  const html = w.get(".answer-block").html();
  expect(html.indexOf("course-source")).toBeLessThan(html.indexOf("Conclusion"));
  expect(w.findAll(".citation").map(t => t.attributes("aria-expanded"))).toEqual(["true", "false"]);
});

it("sends only consented positions with the pinned revision and clears them after acknowledgement", async () => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
    supports_passage: true, provider_mode: "personal-flash", personal });
  const pauseForQuestion = vi.fn().mockReturnValueOnce(0).mockReturnValueOnce(2500);
  const w = mount(CourseTutorPanel, { props: { taskId: "frames", lesson: true, playbackMs: 555, pauseForQuestion } });
  wrappers.push(w);
  await flushPromises();
  await click(w, "问画面");
  await click(w, "再选一帧");
  expect(pauseForQuestion).toHaveBeenCalledTimes(2);
  expect(w.text()).not.toContain("带上播放位置");
  await w.get("textarea").setValue("比较两张图");
  await w.get("form").trigger("submit"); await flushPromises();
  expect(submitTutorTurn).toHaveBeenCalledWith("frames","s1",expect.objectContaining({
    text: "比较两张图", frame_ms: [0,2500], find_frames: false, visual_revision: 7,
  }));
  expect(w.text()).toContain("带上播放位置");
  expect(w.text()).not.toContain("再选一帧");
  await w.get("textarea").setValue("只问文字");
  await w.get("form").trigger("submit"); await flushPromises();
  expect(vi.mocked(submitTutorTurn).mock.lastCall![2]).not.toHaveProperty("frame_ms");
});

it("explains the speech boundary of a visual-only refusal", async () => {
  vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, coverage: "frames", observed_ms: [0],
    outcome: "insufficient_evidence", citations: [], answer: null }] });
  const w = mount(CourseTutorPanel, { props: { taskId: "silent", lesson: true } });
  wrappers.push(w);
  await flushPromises();
  expect(w.text()).toContain("仅凭这些画面无法确认");
  expect(w.text()).toContain("回放原声");
  expect(w.text()).not.toContain("画面和讲解");
});

it("never passes a visual id to the exercise reader or narrows an image into a passage on reload", async () => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
    supports_passage: true, provider_mode: "personal-flash", personal });
  const frame = { evidence_id: "fp", start_ms: 800, end_ms: 800, text: "", source_type: "FRAME" };
  vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, citations: [frame,...turn.citations], observed_ms: [800] }] });
  const w = mount(CourseTutorPanel, { props: { taskId: "courseVisual", lesson: true, playbackMs: 0, userId: 32 } });
  wrappers.push(w);
  await flushPromises();
  await click(w, "做一道练习");
  expect(w.emitted("practice")![0][0]).toMatchObject({ sources: turn.citations });
  await click(w, "沿用画面追问");
  expect(w.findAll('[aria-label^="移除画面"]')).toHaveLength(1);
  w.vm.compose(undefined, 700, "an explicit passage");
  await flushPromises();
  expect(w.findAll('[aria-label^="移除画面"]')).toHaveLength(0);
  expect(w.text()).toContain("只看本段");
});

it("prepares a coaching variation with its proposed goal and course sources alone", async () => {
  const text = "用另一种情况练习";
  const guided: TutorTurn = {
    ...turn, guided: { topic_id: "item", expected_version: 3 }, method_links: true,
    observation: { text: "建议", quote: "我的笔记", field: "student_reflection", answer_version: null },
    next_action: { kind: "practice", text },
  };
  vi.mocked(getTutorSession).mockResolvedValueOnce({ session, turns: [guided] });
  const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
  wrappers.push(w);
  await flushPromises();
  await click(w, "准备变式练习");
  const draft = w.emitted("practice")![0][0];
  expect(draft).toMatchObject({ question: text, origin: "coach", sources: turn.citations });
  expect(JSON.stringify(draft)).not.toContain("我的笔记");
});

it.each([true, false])("presents the method separately from the student's work in lesson=%s", async (lesson) => {
  const answer = "You compared both queues.";
  const guided: TutorTurn = {
    ...turn, guided: { topic_id: "item", expected_version: 3 }, method_links: true,
    answer, observation: { text: answer, quote: "both", field: "selected_answer", answer_version: 2 },
    next_action: { kind: "replay", text: "Watch the first removal.", evidence_id: "e1" },
  };
  vi.mocked(getTutorSession).mockResolvedValueOnce({ session, turns: [guided] });
  const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson } });
  wrappers.push(w);
  await flushPromises();
  expect(w.text()).toContain("你的第 2 版作答");
  expect(w.text().split(answer)).toHaveLength(2);
  expect(w.text()).toContain("回看原课方法");
  expect(w.text()).not.toContain("课上的依据");
  const hint = w.get(".observed details");
  expect(hint.attributes("open")).toBeUndefined();
  expect(hint.text()).toContain(answer);
  expect(hint.text()).toContain("Watch the first removal.");
  expect(w.text().split("Watch the first removal.")).toHaveLength(2);
  expect(w.text()).toContain("先听 00:01 至 00:02 的原声");
  if (lesson) {
    vi.mocked(getEvidenceIndexStatus).mockResolvedValueOnce({ status: "READY", revision: 7 } as never);
    vi.mocked(fetchScopeEvidence).mockResolvedValueOnce({
      revision: 7, stale: false, nextCursor: null, learningScopeVersion: 1,
      items: [{ evidenceId: "e1", sourceType: "SUBTITLE", startMs: 1000, endMs: 2000, revision: 7,
        retrievable: true, normalizedText: "Original on the server." }],
    });
    await w.get(".method-links button").trigger("click");
    await flushPromises();
    expect(w.text()).toContain("Original on the server.");
    expect(w.text()).not.toContain(turn.citations[0]!.text);
    expect(w.emitted("seek")).toBeUndefined();
  }
  expect(submitTutorTurn).not.toHaveBeenCalled();
});

it.each((["reflection", "related"] as const).flatMap(focus =>
  ["current", "old-agent", "stale"].map(state => ({ focus, state }))
))("checks $focus note scope against the $state record before sending", async ({ focus, state }) => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  const guided = { topic_id: "item", expected_version: 3 };
  const first: TutorTurn = { ...turn, guided, next_action: { kind: "question", text: "Old challenge?" } };
  vi.mocked(getTutorSession).mockResolvedValueOnce({ session, turns: [first], personal, provider_mode: "personal-flash" });
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
    supports_passage: true, provider_mode: "personal-flash", personal });
  const read = vi.spyOn(learningPlan, "readTopic").mockResolvedValue({
    topic: { topic_id: "item", version: 3, revision: 7, question: "Original task", answer_version: 2,
      supports_related: state !== "old-agent", supports_reflection_focus: state !== "old-agent",
      origin: { sources: [{source_type: "SUBTITLE"}], answer_text: "Earlier guess" } },
    history: [{ reflection: "Revised thinking", version: state === "stale" ? 2 : 3 }],
  } as unknown as learningPlan.TopicHistory);
  try {
    const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
    wrappers.push(w);
    await flushPromises();
    const selection = { ...guided, revision: 7, frame_count: 0, answer_version: 2, focus };
    w.vm.prepareGuidance(selection);
    await flushPromises();
    const preview = w.get(".guide").text();
    expect(preview).not.toMatch(/Old challenge|Earlier guess/);
    expect(w.text()).not.toMatch(/Earlier guess|查看所选的第/);
    if (state === "current") expect(w.get(".guide-intro").text().includes("Original task")).toBe(focus !== "related");
    expect(createTutorSession).not.toHaveBeenCalled();
    expect(submitTutorTurn).not.toHaveBeenCalled();
    await w.get("form").trigger("submit"); await flushPromises();
    if (state === "current") {
      expect(preview).toMatch(/Revised thinking.*不发送当时的作答/);
      expect(preview.includes("从本课查到")).toBe(focus === "related");
      const submitted = vi.mocked(submitTutorTurn).mock.calls[0]![2];
      expect(submitted.guidance).toEqual(selection);
      expect(JSON.stringify(submitted)).not.toMatch(/Earlier guess|Revised thinking/);
    } else {
      expect(preview).toContain("请从计划里重新选择");
      expect(preview).not.toContain("Revised thinking");
      expect(submitTutorTurn).not.toHaveBeenCalled();
    }
  } finally { read.mockRestore(); }
});

it.each(["current", "blank", "old-agent", "wrong-order"] as const)("confirms the %s pair before comparison", async state => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [], revision: 7, supports_focus: true,
    supports_passage: true, provider_mode: "personal-flash", personal });
  const read = vi.spyOn(learningPlan, "readTopic").mockResolvedValue({
    topic: { topic_id: "item", version: 5, revision: 7, question: "Task", answer_version: 2,
      supports_comparison: state !== "old-agent", origin: { sources: [], answer_text: "Earlier guess" } },
    history: [{ reflection: "Revised thinking", version: 5, rating: "Good" },
      { reflection: state === "blank" ? " " : "First difficulty", version: state === "wrong-order" ? 6 : 2, rating: "Hard" },
      { reflection: "Not selected", version: 1, rating: "Again" }],
  } as unknown as learningPlan.TopicHistory);
  try {
    const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
    wrappers.push(w); await flushPromises();
    const selection = { topic_id: "item", expected_version: 5, revision: 7, frame_count: 0, answer_version: 2, focus: "comparison" } as const;
    w.vm.prepareGuidance(selection); await flushPromises();
    const preview = w.get(".guide").text();
    expect(w.text()).not.toMatch(/Earlier guess|查看所选的第|Not selected/);
    expect(submitTutorTurn).not.toHaveBeenCalled();
    await w.get("form").trigger("submit"); await flushPromises();
    if (state === "current") {
      expect(preview).toMatch(/First difficulty[\s\S]*Revised thinking[\s\S]*不发送当时的作答/);
      const submitted = vi.mocked(submitTutorTurn).mock.calls[0]![2];
      expect(submitted.guidance).toEqual(selection);
      expect(JSON.stringify(submitted)).not.toMatch(/Earlier guess|Revised thinking|First difficulty/);
    } else {
      expect(preview).toContain("请从计划里重新选择");
      expect(preview).not.toContain("Revised thinking");
      expect(submitTutorTurn).not.toHaveBeenCalled();
    }
  } finally { read.mockRestore(); }
});

it("continues a note-based challenge independently of a newer answer-based challenge", async () => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  const guided = { topic_id: "item", expected_version: 3 };
  const note: TutorTurn = { ...turn, guided: { ...guided, focus: "reflection" },
    next_action: { kind: "question", text: "New reasoning?" } };
  const saved: TutorTurn = { ...turn, guided, ordinal: 2, turn_id: "t2",
    next_action: { kind: "question", text: "Old reasoning?" } };
  vi.mocked(getTutorSession).mockResolvedValueOnce({ session, turns: [note, saved], personal, provider_mode: "personal-flash" });
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
    supports_passage: true, provider_mode: "personal-flash", personal });
  const read = vi.spyOn(learningPlan, "readTopic").mockResolvedValue({
    topic: { topic_id: "item", version: 3, revision: 7, question: "Original task", answer_version: 2,
      supports_reflection_focus: true, origin: { sources: [] } },
    history: [{ reflection: "Original note", version: 3 }],
  } as unknown as learningPlan.TopicHistory);
  try {
    const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
    wrappers.push(w);
    await flushPromises();
    expect(w.findAll(".next-action button")).toHaveLength(2);
    await click(w, "回应这个问题");
    expect(w.get(".guide").text()).toMatch(/New reasoning.*本项辅导对话/);
    expect(w.get(".guide").text()).not.toMatch(/Old reasoning|Original note/);
    await w.get("textarea").setValue("My updated reasoning");
    await w.get("form").trigger("submit"); await flushPromises();
    expect(vi.mocked(submitTutorTurn).mock.calls[0]![2].guidance?.focus).toBe("reflection");
  } finally { read.mockRestore(); }
});

it("continues the current challenge across a rejected turn without sending or showing an obsolete prompt", async () => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  const guided = { topic_id: "item", expected_version: 3 };
  const first: TutorTurn = { ...turn, guided, next_action: { kind: "question", text: "Which variable changed?" } };
  const second: TutorTurn = { ...first, ordinal: 2, turn_id: "t2", next_action: { kind: "question", text: "Which branch now?" } };
  const rejected: TutorTurn = { ...turn, ordinal: 3, turn_id: "t3", guided, status: "failed", outcome: "failed",
    error_code: "TUTOR_PROTOCOL_FAILURE", citations: [], answer: null };
  vi.mocked(getTutorSession).mockResolvedValueOnce({ session, turns: [first, second, rejected], personal, provider_mode: "personal-flash" });
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
    supports_passage: true, provider_mode: "personal-flash", personal });
  const read = vi.spyOn(learningPlan, "readTopic").mockResolvedValue({
    topic: { topic_id: "item", version: 3, revision: 7, question: "Original task", answer_version: 2,
      origin: { sources: [] } },
  } as unknown as learningPlan.TopicHistory);
  try {
    const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
    wrappers.push(w);
    await flushPromises();
    expect(w.get(".next-action").text()).toContain("已回应");
    expect(w.findAll(".next-action button")).toHaveLength(1);
    expect(w.text()).toContain("没有自动重发");
    expect(w.classes()).toContain("reading-guidance");
    await click(w, "回应这个问题");
    expect(w.get(".guide").text()).toContain("Which branch now?");
    expect(w.get(".guide").text()).not.toMatch(/Original task|最近笔记|第 2 版作答/);
    expect(w.get(".guide").text()).toContain("本项辅导对话");
    expect(w.classes()).not.toContain("reading-guidance");
    expect(submitTutorTurn).not.toHaveBeenCalled();
  } finally { read.mockRestore(); }
});

it("keeps the specific hint behind disclosure while replaying a visual and responding to it", async () => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  const guided = { topic_id: "item", expected_version: 3 };
  const frame = { ...turn.citations[0]!, source_type: "FRAME", start_ms: 1201 };
  const replay: TutorTurn = {
    ...turn, guided, method_links: true, citations: [frame], answer: "Specific detail",
    observation: { field: "task", text: "Specific detail", quote: "Find it", answer_version: null },
    next_action: { kind: "replay", text: "Specific task", evidence_id: frame.evidence_id, area: "left" },
  };
  vi.mocked(getTutorSession).mockResolvedValueOnce({ session, turns: [replay], personal, provider_mode: "personal-flash" });
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
    supports_passage: true, provider_mode: "personal-flash", personal });
  const read = vi.spyOn(learningPlan, "readTopic").mockResolvedValue({
    topic: { topic_id: "item", version: 3, revision: 7, question: "Original", answer_version: 1, origin: { sources: [] } },
  } as unknown as learningPlan.TopicHistory);
  try {
    const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
    wrappers.push(w);
    await flushPromises();
    expect(w.get(".observed details").text()).toMatch(/Specific detail.*Specific task/);
    expect(w.get(".next-action").text()).toContain("00:01.201，建议从画面左侧");
    expect(w.get(".next-action").text()).not.toContain("Specific");
    await click(w, "说说回看后的想法");
    expect(w.get(".guide").text()).toContain("画面左侧");
    expect(w.get(".guide").text()).not.toContain("Specific");
    expect(w.get(".observed details").attributes("open")).toBeUndefined();
    expect(submitTutorTurn).not.toHaveBeenCalled();
  } finally { read.mockRestore(); }
});

it("plays a coached speech interval with the exact reread evidence while the answer stays collapsed", async () => {
  const guided = { topic_id: "item", expected_version: 3 };
  const replay: TutorTurn = {
    ...turn, guided, method_links: true,
    observation: { field: "task", text: "Specific detail", quote: "Find it", answer_version: null },
    next_action: { kind: "replay", text: "Specific task", evidence_id: "e1", area: "middle" },
  };
  vi.mocked(getTutorSession).mockResolvedValueOnce({ session, turns: [replay] });
  const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
  wrappers.push(w);
  await flushPromises();
  expect(w.get(".next-action").text()).not.toMatch(/中间|Specific/);
  expect(w.emitted("replay")).toBeUndefined();
  vi.mocked(getEvidenceIndexStatus).mockResolvedValueOnce({ status: "READY", revision: 7 } as never);
  vi.mocked(fetchScopeEvidence).mockResolvedValueOnce({
    revision: 7, stale: false, nextCursor: null, learningScopeVersion: 1,
    items: [{ evidenceId: "e1", sourceType: "SUBTITLE", startMs: 1000, endMs: 2000, revision: 7,
      retrievable: true, normalizedText: "Fresh original." }],
  });
  await click(w, "听这段原声");
  expect(w.emitted("replay")).toEqual([[1000, { evidenceId: "e1", revision: 7, listenUntilMs: 2000 }]]);
  expect(w.get(".observed details").attributes("open")).toBeUndefined();
  expect(w.find(".course-source").exists()).toBe(false);
  expect(submitTutorTurn).not.toHaveBeenCalled();
});

it.each([3, 4])("offers a private reply to a playback step only for the selected record version (%i)", async version => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  const guided = { topic_id: "item", expected_version: 3 };
  const replay: TutorTurn = { ...turn, guided, next_action: { kind: "replay", text: "Which line changed?", evidence_id: "e1" } };
  vi.mocked(getTutorSession).mockResolvedValueOnce({ session, turns: [replay], personal, provider_mode: "personal-flash" });
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
    supports_passage: true, provider_mode: "personal-flash", personal });
  const read = vi.spyOn(learningPlan, "readTopic").mockResolvedValue({
    topic: { topic_id: "item", version, revision: 7, question: "Original", answer_version: 1,
      origin: { sources: [] } },
  } as unknown as learningPlan.TopicHistory);
  try {
    const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true, suggestionsVisible: true } });
    wrappers.push(w);
    await flushPromises();
    expect(w.text()).not.toContain("接着问");
    expect(w.text()).toContain("回看这一步");
    await click(w, "说说回看后的想法");
    if (version === 3) {
      expect(w.get(".guide").text()).toContain("Which line changed?");
      expect(w.get(".guide").text()).toContain("本项辅导对话");
      expect(w.get("textarea").element.value).toBe("");
    } else {
      expect(w.find(".guide").exists()).toBe(false);
      expect(w.text()).toContain("自评已更新");
    }
    expect(w.emitted("replay")).toBeUndefined();
    expect(submitTutorTurn).not.toHaveBeenCalled();
  } finally { read.mockRestore(); }
});

it("does not send a question on a silent video without image consent", async () => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
    supports_passage: true, provider_mode: "personal-flash", personal });
  const w = mount(CourseTutorPanel, { props: { taskId: "silent", lesson: true, playbackMs: 1200, visualOnly: true } });
  wrappers.push(w);
  await flushPromises();
  expect(w.text()).toContain("没有可用字幕");
  expect(w.text()).not.toContain("带上播放位置");
  await w.get("textarea").setValue("这个箭头是什么意思？");
  await w.get("form").trigger("submit"); await flushPromises();
  expect(submitTutorTurn).not.toHaveBeenCalled();
  await click(w, "问画面");
  await w.get("form").trigger("submit"); await flushPromises();
  expect(submitTutorTurn).toHaveBeenCalledWith("silent", "s1", expect.objectContaining({ frame_ms: [1200] }));
});

it("preserves a frames-only draft through preview, reload and submit and never widens it on older gateways", async () => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  const list = { sessions: [session], revision: 7, supports_focus: true, supports_frames_only: true, supports_frame_search: true,
    supports_passage: true, provider_mode: "personal-flash" as const, personal };
  vi.mocked(listTutorSessions).mockResolvedValue(list);
  const props = { taskId: "frame-restriction", lesson: true, userId: 414, playbackMs: 0 };
  const w = mount(CourseTutorPanel, { props });
  await flushPromises();
  await w.get("textarea").setValue("看清代码再回答");
  await w.get(".focus-row input").setValue(true);
  await w.get(".frame-selection input").setValue(true);
  const matches = w.getComponent({ name: "FrameMatches" });
  matches.vm.$emit("choose", [10, 80]);
  await flushPromises();
  expect(w.text()).toContain("不带字幕与历史对话");
  expect(w.find(".search-frames").exists()).toBe(false);
  expect(submitTutorTurn).not.toHaveBeenCalled();
  w.unmount();

  vi.mocked(listTutorSessions).mockResolvedValueOnce({ ...list, supports_frames_only: false });
  const old = mount(CourseTutorPanel, { props });
  await flushPromises();
  await old.get("form").trigger("submit"); await flushPromises();
  expect(submitTutorTurn).not.toHaveBeenCalled();
  expect(old.get('[role="alert"]').text()).toContain("画面功能不可用");
  old.unmount();

  const current = mount(CourseTutorPanel, { props });
  wrappers.push(current);
  await flushPromises();
  await current.get("form").trigger("submit"); await flushPromises();
  expect(submitTutorTurn).toHaveBeenCalledWith(props.taskId, "s1", expect.objectContaining({
    text: "看清代码再回答", frame_ms: [10, 80], find_frames: false, frames_only: true, visual_revision: 7,
  }));
  expect(current.text()).not.toContain("不带字幕与历史对话");
});

it("explains a restricted insufficiency without asserting that the course is silent", async () => {
  vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, coverage: "frames", frames_only: true,
    observed_ms: [0], outcome: "insufficient_evidence", citations: [], answer: null }] });
  const w = mount(CourseTutorPanel, { props: { taskId: "self-restricted", lesson: true } });
  wrappers.push(w);
  await flushPromises();
  expect(w.text()).toContain("取消“只看画面”");
  expect(w.text()).not.toContain("没有可用的口述字幕");
});

it("binds the crop to pins even on reload and shrinks the id list only on explicit removal", async () => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
    supports_passage: true, supports_frame_crop: true, supports_frames_only: true, personal });
  const pauseForQuestion = vi.fn().mockReturnValueOnce(0).mockReturnValueOnce(500);
  const props = { taskId: "regions", userId: 106, lesson: true, playbackMs: 0, pauseForQuestion };
  const w = mount(CourseTutorPanel, { props });
  await flushPromises();
  await click(w, "问画面"); await click(w, "再选一帧");
  const region = { width: 200, height: 100, left: 90, top: 10, right: 130, bottom: 100 };
  const ids = ["a".repeat(64), "b".repeat(64)];
  w.getComponent({ name: "FrameRegionPicker" }).vm.$emit("choose", { region, frame_ids: ids });
  await w.get("textarea").setValue("这一行的变化是什么？");
  expect(w.text()).toContain("仅发送问题和选区");
  expect(w.text()).not.toContain("自动找画面");
  w.unmount();
  const next = mount(CourseTutorPanel, { props }); wrappers.push(next);
  await flushPromises();
  expect(next.text()).toContain("40 × 90");
  await next.get('[aria-label="移除画面 00:00"]').trigger("click");
  await next.get("form").trigger("submit"); await flushPromises();
  expect(submitTutorTurn).toHaveBeenCalledWith("regions","s1",expect.objectContaining({
    frame_ms: [500], find_frames: false, frames_only: true, visual_revision: 7,
    frame_crop: { region, frame_ids: [ids[1]] },
  }));
  expect(next.text()).not.toContain("仅发送问题和选区");
});

it("keeps a self-contained task visible and its optional hint closed when replying", async () => {
  const focus = { topic_id: "item", expected_version: 2, focus: "comparison" as const };
  const next: TutorTurn = {
    ...turn, guided: focus, method_links: true, answer: "Check before and after.",
    observation: { text: "Check before and after.", quote: "new note", field: "student_reflection", answer_version: null },
    next_action: { kind: "question", text: "Which row comes first?" },
  };
  vi.mocked(getTutorSession).mockResolvedValueOnce({ session, turns: [next] });
  const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
  wrappers.push(w);
  await flushPromises();
  const hint = w.get(".observed details");
  expect(hint.attributes("open")).toBeUndefined();
  expect(hint.get("summary").text()).toContain("对照笔记");
  expect(hint.text()).toContain("Check before and after.");
  expect(w.get(".next-action").text()).toContain("Which row comes first?");
  expect(w.get(".next-action").text()).not.toContain("Check before and after.");
  expect(w.get(".observed blockquote").text()).toBe("new note");
  expect(submitTutorTurn).not.toHaveBeenCalled();
});

it("separates a reviewed reference from the course citations and narrows an explicit image-only question", async () => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
    supports_passage: true, supports_frames_only: true, provider_mode: "personal-flash", personal });
  vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn, reference_check: "c11-free-null" }] });
  const w = mount(CourseTutorPanel, { props: { taskId: "ref", lesson: true, playbackMs: 1200 } });
  wrappers.push(w);
  await flushPromises();
  expect(w.get(".standard-note a").attributes("href")).toContain("n1570.pdf#page=366");
  expect(w.get(".standard-note").text()).toContain("free(NULL)");
  await w.get("textarea").setValue("只看当前画面，哪行有箭头？");
  await click(w, "问画面");
  expect(w.get<HTMLInputElement>(".frame-selection input").element.checked).toBe(true);
  await w.get("textarea").setValue("这里呢？");
  await w.get("form").trigger("submit"); await flushPromises();
  expect(submitTutorTurn).toHaveBeenCalledWith("ref", "s1", expect.objectContaining({ frames_only: true }));
});

it("checks the active variant and drafts a challenge without sending or leaking the attempt", async () => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
  const guided = { topic_id: "item", expected_version: 3, focus: "adaptive" } as const;
  const first: TutorTurn = { ...turn, guided, next_action: { kind: "practice", text: "Compare 4 with 9" } };
  const second: TutorTurn = { ...first, ordinal: 2, turn_id: "t2", next_action: { kind: "question", text: "Take 11?" } };
  vi.mocked(getTutorSession).mockResolvedValueOnce({ session, turns: [first, second], personal, provider_mode: "personal-flash" });
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
    supports_passage: true, provider_mode: "personal-flash", personal });
  const read = vi.spyOn(learningPlan, "readTopic").mockResolvedValue({
    topic: { topic_id: "item", version: 3, revision: 7, question: "Original task", answer_version: 2,
      supports_adaptive: true, supports_comparison: true, origin: { sources: [], answer_text: "Private answer" } },
    history: [{ reflection: "Second", version: 3 }, { reflection: "First", version: 2 }],
  } as unknown as learningPlan.TopicHistory);
  try {
    const w = mount(CourseTutorPanel, { props: { taskId: "course", lesson: true } });
    wrappers.push(w);
    await flushPromises();
    expect(w.findAll(".verify-step")).toHaveLength(1);
    expect(w.get(".verify-step").text()).toContain("Compare 4 with 9");
    await click(w, "指出矛盾，起草追问");
    expect(w.get("textarea").element.value).toContain("题设有矛盾");
    expect(w.get(".guide").text()).toContain("最近一道变式");
    expect(w.text()).not.toMatch(/Private answer|Original task/);
    expect(submitTutorTurn).not.toHaveBeenCalled();
  } finally { read.mockRestore(); }
});

describe("continuous visual questions", () => {
  async function pin() {
    const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3 };
    vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true, supports_passage: true, supports_frames_only: true,
      supports_frame_search: true, provider_mode: "personal-flash", personal });
    const w = mount(CourseTutorPanel, { props: { taskId: "sticky", lesson: true, playbackMs: 4000 } });
    wrappers.push(w);
    await flushPromises();
    await click(w, "问画面");
    await w.get(".keep-pins input").setValue(true);
    vi.mocked(submitTutorTurn).mockImplementation(async (_, __, request) => ({
      session, turns: [{ ...turn, client_turn_id: request.client_turn_id, observed_ms: request.frame_ms,
        outcome: "socratic_prompt", socratic: true, answer: "Which one?" }],
    }));
    return w;
  }

  it("keeps the approved pin through a check, then stops immediately when unchecked", async () => {
    const w = await pin();
    for (const text of ["为什么", "我的推断对吗"]) {
      await w.get("textarea").setValue(text);
      await w.get("form").trigger("submit"); await flushPromises();
      expect(vi.mocked(submitTutorTurn).mock.lastCall![2]).toMatchObject({ frame_ms: [4000], visual_revision: 7 });
      expect(w.text()).toContain("每次发送都带上这些图");
      expect(w.get(".check-actions button").attributes("disabled")).toBeUndefined();
      await click(w, "我来试答");
    }
    await w.get(".keep-pins input").setValue(false);
    await w.get("textarea").setValue("另一个问题");
    await w.get("form").trigger("submit"); await flushPromises();
    expect(vi.mocked(submitTutorTurn).mock.lastCall![2]).not.toHaveProperty("frame_ms");
  });

  it("drops consent on a scope change and on a different acknowledged turn", async () => {
    const w = await pin();
    const restricted = w.get(".frame-selection label:not(.keep-pins) input");
    await restricted.setValue(true);
    expect(w.find(".keep-pins").exists()).toBe(false);
    await restricted.setValue(false);
    expect((w.get(".keep-pins input").element as HTMLInputElement).checked).toBe(false);
    await w.get(".keep-pins input").setValue(true);
    vi.mocked(submitTutorTurn).mockResolvedValueOnce(initial);
    await w.get("textarea").setValue("问题");
    await w.get("form").trigger("submit"); await flushPromises();
    expect(w.find(".keep-pins").exists()).toBe(false);
  });
});

it("keeps local arithmetic distinct from the tutor text and collapsed on reload", async () => {
  vi.mocked(getTutorSession).mockResolvedValue({ session, turns: [{ ...turn,
    calculation: { expression: "9*5", value: 45 }, answer: "I got 46 [e1]" }] });
  const w = mount(CourseTutorPanel, { props: { taskId: "math", lesson: true } });
  wrappers.push(w);
  await flushPromises();
  const card = w.get("details.calculation");
  expect(card.attributes("open")).toBeUndefined();
  expect(card.get("code").text()).toBe("9*5 = 45");
  expect(w.text()).toContain("I got 46");
  expect(submitTutorTurn).not.toHaveBeenCalled();
});

it("asks for an investigation only on a separate click and shows the tutor's computation", async () => {
  const personal = { configured: true, remaining: 5, unsettled: false, max_frames: 3, investigation_calls: 3 };
  vi.mocked(listTutorSessions).mockResolvedValue({ sessions: [session], revision: 7, supports_focus: true,
    supports_passage: true, provider_mode: "personal-flash", personal });
  const w = mount(CourseTutorPanel, { props: { taskId: "check", lesson: true } });
  wrappers.push(w);
  await flushPromises();
  vi.mocked(submitTutorTurn).mockResolvedValue({ session, personal, turns: [{ ...turn, investigate: true,
    checks: [{ tool: "compute", expression: "5+3", value: 8 }] }] });
  await w.get("textarea").setValue("Please verify");
  await w.get(".investigate").trigger("click");
  await flushPromises();
  expect(vi.mocked(submitTutorTurn).mock.lastCall![2]).toMatchObject({ investigation_revision: 7 });
  expect(w.get(".course-checks").text()).toContain("5+3 = 8");
  await w.get("textarea").setValue("What next?");
  await w.get("form").trigger("submit");
  await flushPromises();
  expect(vi.mocked(submitTutorTurn).mock.lastCall![2]).not.toHaveProperty("investigation_revision");
});
