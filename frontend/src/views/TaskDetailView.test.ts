import { beforeEach, expect, it, vi } from "vitest";
import { defineComponent, onMounted, ref } from "vue";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia } from "pinia";
import { createMemoryHistory, createRouter } from "vue-router";
import TaskDetailView from "./TaskDetailView.vue";
import { fetchTaskDetail } from "../api/task";
import { fetchTaskResult } from "../api/result";
import { connectTaskEvents } from "../api/taskEvents";
import { getEvidenceIndexStatus } from "../api/qa";
import { requestTaskPlaybackToken } from "../api/media";
import { probeTaskEmbeddedSubtitles } from "../api/embeddedSubtitles";
import { fetchPublicRuntimeConfiguration } from "../api/runtimeConfiguration";

vi.mock("../api/task", () => ({ fetchTaskDetail: vi.fn(), cancelTask: vi.fn(), retryTask: vi.fn(), toReadableTaskError: vi.fn() }));
vi.mock("../api/result", () => ({ fetchTaskResult: vi.fn(), toReadableTaskResultError: () => "结果暂不可用" }));
vi.mock("../api/taskEvents", () => ({ connectTaskEvents: vi.fn(), isTaskEventAuthError: () => false, toReadableTaskEventError: () => "事件暂不可用" }));
vi.mock("../api/qa", () => ({ getEvidenceIndexStatus: vi.fn() }));
vi.mock("../api/media", () => ({ requestTaskPlaybackToken: vi.fn(), toReadablePlaybackError: () => "视频暂不可用" }));
vi.mock("../api/embeddedSubtitles", () => ({ probeTaskEmbeddedSubtitles: vi.fn(), downloadTaskEmbeddedSubtitle: vi.fn(), toReadableEmbeddedSubtitleError: () => "字幕暂不可用" }));
vi.mock("../api/runtimeConfiguration", () => ({ fetchPublicRuntimeConfiguration: vi.fn() }));
const frozen = { version: 1, kind: "segments", policy: "strict", revision: 1, evidence_ids: ["e1"] };
const Agent = defineComponent({
  props: ["taskId", "status", "learningReady"], emits: ["seek", "accessFailure", "frozenScope"],
  setup(_props, { emit }) { const text = ref(""); onMounted(() => emit("frozenScope", frozen)); return { text }; },
  template: `<div class="mock-agent"><input v-model="text" aria-label="目标草稿" /><button @click="$emit('seek', 2000, { evidenceId: 'e1', revision: 1 })">回看来源</button><button @click="$emit('accessFailure')">核对权限</button></div>`,
});
const Reader = defineComponent({ props: ["visible", "view", "referenceMs"], emits: ["seek"], setup(props, { expose }) { expose({ currentView: () => props.view ?? "translated" }); return { text: ref("") }; }, template: `<div class="mock-reader"><input v-model="text" aria-label="原文筛选" /><button @click="$emit('seek', 4000)">普通时间轴定位</button></div>` });
const stubs = {
  CourseAgentPanel: Agent, CourseContentPanel: Reader, CourseVideoAside: { name: "CourseVideoAside", props: ["inactive", "seekRequest"], template: `<div>视频</div>` },
  CourseScopePicker: { props: ["frozenScope"], emits: ["update:modelValue"], template: `<div class="mock-scope"><span>{{ JSON.stringify(frozenScope) }}</span><button @click="$emit('update:modelValue', { version: 1, kind: 'course', policy: 'strict', revision: 2, evidence_ids: [] })">重新选择范围</button></div>` },
  CourseModelUsagePanel: true, CourseQaPanel: true, CourseStudyPanel: true, CourseFilesPanel: true, CourseTechnicalPanel: true, CourseOverviewPanel: true,
  "el-button": { template: `<button><slot /></button>` }, "el-tag": { template: `<span><slot /></span>` }, "el-alert": { props: ["title"], template: `<p role="alert">{{ title }}</p>` }, "el-skeleton": true, "el-empty": true, "el-progress": true, CourseChaptersPanel: true,
};
const result = (taskId: string) => ({ taskId, subtitles: [], translations: [], artifacts: [], keyframes: [], videoSegments: [], aiCallRecords: [] });
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(fetchTaskDetail).mockImplementation(async taskId => ({ taskId } as never));
  vi.mocked(fetchTaskResult).mockImplementation(async taskId => result(taskId) as never);
  vi.mocked(connectTaskEvents).mockImplementation(async options => { options.onMessage({ event: "completed", data: { taskId: options.taskId, status: "SUCCEEDED", progressPercent: 100, currentStage: "DONE" } } as never); });
  vi.mocked(getEvidenceIndexStatus).mockResolvedValue({ revision: 1, status: "READY" } as never);
  vi.mocked(requestTaskPlaybackToken).mockResolvedValue({ token: "synthetic", playbackUrl: "/synthetic.mp4", expiresAt: "2099-01-01T00:00:00Z" });
  vi.mocked(probeTaskEmbeddedSubtitles).mockResolvedValue({ status: "NOT_FOUND", tracks: [], selectedStreamIndex: null });
  vi.mocked(fetchPublicRuntimeConfiguration).mockResolvedValue({ demoMode: false } as never);
  HTMLElement.prototype.scrollIntoView = vi.fn(); HTMLElement.prototype.scrollTo = vi.fn(); window.scrollTo = vi.fn();
  window.matchMedia = vi.fn().mockReturnValue({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() });
});
async function open(path = "/tasks/one?view=agent&at=1000") {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: "/tasks", component: { template: "<div />" } }, { path: "/tasks/:taskId", component: { template: "<div />" } }] });
  const target = new URL(path, "http://localhost");
  if (!target.searchParams.has("layout")) target.searchParams.set("layout", "continuous");
  await router.push(target.pathname + target.search); await router.isReady();
  const wrapper = mount(TaskDetailView, { attachTo: document.body, global: { plugins: [createPinia(), router], stubs } });
  await flushPromises(); return { wrapper, router };
}
it("preserves the opening preview but honors navigation back to exactly zero", async () => {
  const { wrapper, router } = await open("/tasks/one?view=tutor");
  const player = () => wrapper.getComponent({ name: "CourseVideoAside" }).props("seekRequest");
  expect(player()).toBeUndefined();
  await router.push("/tasks/one?layout=continuous&view=tutor&at=8000");
  await flushPromises();
  expect(player()).toMatchObject({ milliseconds: 8000 });
  await router.push("/tasks/one?layout=continuous&view=tutor&at=0");
  await flushPromises();
  expect(player()).toMatchObject({ milliseconds: 0 });
  wrapper.unmount();
});
it("only plays an excerpt whose two endpoints still match one current original", async () => {
  vi.mocked(fetchTaskResult).mockResolvedValue({ ...result("one"), subtitles: [
    { segmentIndex: 0, startMillis: 4000, endMillis: 6400, language: "en", sourceText: "Original" },
  ] } as never);
  const { wrapper } = await open("/tasks/one?view=agent&layout=follow");
  const player = () => wrapper.getComponent({ name: "CourseVideoAside" }).props("seekRequest");
  const agent = wrapper.getComponent(Agent);
  const source = { evidenceId: "line", revision: 1, listenUntilMs: 6400 };
  agent.vm.$emit("seek", 4000, source);
  await flushPromises();
  const request = player();
  expect(request).toMatchObject({ milliseconds: 4000, listenUntilMs: 6400, pause: true });
  for (const change of [{ listenUntilMs: 6500 }, { frameMs: 4000 }, { revision: 2 }]) {
    agent.vm.$emit("seek", 4000, { ...source, ...change });
    await flushPromises();
    expect(player()).toBe(request);
  }
  wrapper.unmount();
});
it("rechecks every boundary of a continuous listen against current subtitles", async () => {
  const subtitles = ([[4000, 5400], [5400, 7900], [7900, 8800]] as const).map(([startMillis, endMillis], segmentIndex) => ({
    startMillis, endMillis, segmentIndex, language: "en", sourceText: "Segment " + segmentIndex,
  }));
  vi.mocked(fetchTaskResult).mockResolvedValue({ ...result("one"), subtitles } as never);
  const { wrapper } = await open("/tasks/one?view=agent&layout=follow");
  const player = () => wrapper.getComponent({ name: "CourseVideoAside" }).props("seekRequest");
  const agent = wrapper.getComponent(Agent);
  const source = { evidenceId: "first", revision: 1, listenUntilMs: 8800, speechCutsMs: [5400, 7900] };
  agent.vm.$emit("seek", 4000, source);
  await flushPromises();
  const initial = player();
  expect(initial).toMatchObject({ milliseconds: 4000, listenUntilMs: 8800, pause: true });
  for (const speechCutsMs of [undefined, [], [5400], [5400, 7899], [7900, 5400]]) {
    agent.vm.$emit("seek", 4000, { ...source, speechCutsMs });
    await flushPromises();
    expect(player()).toBe(initial);
  }
  vi.mocked(fetchTaskResult).mockResolvedValue({ ...result("one"), subtitles: [subtitles[0], subtitles[2]] } as never);
  agent.vm.$emit("seek", 4000, source);
  await flushPromises();
  expect(player()).toBe(initial);
  wrapper.unmount();
});

it("replays an exact verified image during silence and still rejects missing or stale sources", async () => {
  const { wrapper } = await open("/tasks/one?view=agent&layout=follow");
  const player = () => wrapper.getComponent({ name: "CourseVideoAside" }).props("seekRequest");
  const agent = wrapper.getComponent(Agent);
  const source = { evidenceId: "silent", revision: 1 };
  const frame = { ...source, frameMs: 61400 };
  vi.mocked(fetchTaskResult).mockClear();
  agent.vm.$emit("seek", 61400, frame);
  await flushPromises();
  expect(player()).toMatchObject({ milliseconds: 61400, pause: true });
  expect(fetchTaskResult).not.toHaveBeenCalled();
  agent.vm.$emit("seek", 61000, frame);
  await flushPromises();
  expect(wrapper.text()).toContain("暂时无法回看");
  agent.vm.$emit("seek", 61000, source);
  await flushPromises();
  expect(fetchTaskResult).toHaveBeenCalledOnce();
  expect(wrapper.text()).toContain("暂时无法回看");
  vi.mocked(getEvidenceIndexStatus).mockResolvedValue({ revision: 2 } as never);
  agent.vm.$emit("seek", 0, { ...frame, frameMs: 0 });
  await flushPromises();
  expect(wrapper.text()).toContain("课程资料已更新");
  expect(player()).toMatchObject({ milliseconds: 61400 });
  wrapper.unmount();
});
it("passes course detail readiness to Study until the first live task event", async () => {
  vi.mocked(fetchTaskDetail).mockImplementation(async taskId => ({ taskId, status: "RUNNING", learningReady: false } as never));
  let publish!: () => void;
  vi.mocked(connectTaskEvents).mockImplementation(async options => {
    publish = () => options.onMessage({ event: "progress", data: { taskId: options.taskId, status: "RUNNING", learningReady: true } } as never);
  });
  const { wrapper } = await open();
  expect(wrapper.getComponent(Agent).props()).toMatchObject({ status: "RUNNING", learningReady: false });
  publish();
  await flushPromises();
  expect(wrapper.getComponent(Agent).props()).toMatchObject({ status: "RUNNING", learningReady: true });
  wrapper.unmount();
});
it("moves the same reader between layouts and preserves the same learning instance during source review", async () => {
  const { wrapper, router } = await open();
  const goal = wrapper.get<HTMLInputElement>('.mock-agent input'); const node = goal.element;
  const filter = wrapper.get<HTMLInputElement>('.mock-reader input'); const reader = filter.element;
  await goal.setValue("PRIVATE_UNSUBMITTED_GOAL"); await filter.setValue("reading keyword");
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  expect(wrapper.get('.mock-agent input').element).toBe(node);
  expect(wrapper.get('.mock-reader input').element).toBe(reader);
  expect(wrapper.find('.evidence-reading').isVisible()).toBe(true);
  await wrapper.get('.layout-switch').trigger('click'); await flushPromises();
  expect(router.currentRoute.value.query.layout).toBe('classic');
  expect(wrapper.get('.mock-agent input').element).toBe(node); expect(goal.element.value).toBe('PRIVATE_UNSUBMITTED_GOAL');
  expect(wrapper.get('.mock-reader input').element).toBe(reader); expect(filter.element.value).toBe('reading keyword');
  expect(JSON.stringify(router.currentRoute.value.query)).not.toContain('PRIVATE_UNSUBMITTED_GOAL');
  wrapper.unmount();
});
it("the content URL keeps the current learning panel and its frozen scope independent of the next selection", async () => {
  const { wrapper, router } = await open();
  const input = wrapper.get<HTMLInputElement>('.mock-agent input'); await input.setValue('same-page draft');
  await wrapper.get('.mock-scope button').trigger('click');
  await wrapper.findAll('.workspace-nav button').find(b => b.text() === '课程材料')!.trigger('click'); await flushPromises();
  expect(router.currentRoute.value.query.view).toBe('content');
  expect(wrapper.get('.mock-agent input').element).toBe(input.element); expect(input.element.value).toBe('same-page draft');
  expect(wrapper.get('.mock-scope span').text()).toContain('e1'); expect(wrapper.get('.mock-scope span').text()).toContain('"revision":1');
  wrapper.unmount();
});
it.each([401,403,404])("clears cached panels after the owning course recheck confirms %s", async status => {
  const { wrapper } = await open(); await wrapper.get('.mock-agent input').setValue('private draft');
  vi.mocked(fetchTaskDetail).mockRejectedValue({ response: { status } });
  await wrapper.findAll('.mock-agent button')[1]!.trigger('click'); await flushPromises();
  expect(wrapper.get('.course-unavailable').text()).toContain('课程不可用或权限已变化');
  expect(wrapper.find('.mock-agent').exists()).toBe(false); expect(wrapper.find('.mock-reader').exists()).toBe(false);
  wrapper.unmount();
});
it("does not clear the course for a subordinate record error when the owning course is still accessible", async () => {
  const { wrapper } = await open(); const input = wrapper.get<HTMLInputElement>('.mock-agent input'); await input.setValue('retained draft');
  await wrapper.findAll('.mock-agent button')[1]!.trigger('click'); await flushPromises();
  expect(wrapper.find('.course-unavailable').exists()).toBe(false); expect(input.element.value).toBe('retained draft');
  wrapper.unmount();
});
it("ignores the old course's late denial and remounts drafts only for the new course", async () => {
  const { wrapper, router } = await open(); await wrapper.get('.mock-agent input').setValue('old private draft');
  let deny!: (reason: unknown) => void;
  vi.mocked(fetchTaskDetail).mockImplementationOnce(() => new Promise((_resolve, reject) => { deny=reject; }));
  await wrapper.findAll('.mock-agent button')[1]!.trigger('click'); await flushPromises();
  await router.push('/tasks/two?view=agent&layout=continuous'); await flushPromises(); deny({ response: { status: 404 } }); await flushPromises();
  expect(wrapper.find('.course-unavailable').exists()).toBe(false); expect(wrapper.get<HTMLInputElement>('.mock-agent input').element.value).toBe('');
  wrapper.unmount();
});
it("hides an unverified source while preserving the task and never applies a stale revision", async () => {
  const { wrapper } = await open(); await wrapper.get('.mock-agent input').setValue('keep task draft');
  vi.mocked(getEvidenceIndexStatus).mockResolvedValue({ revision: 2, status: 'READY' } as never);
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  expect(wrapper.find('.evidence-reading').isVisible()).toBe(false); expect(wrapper.get<HTMLInputElement>('.mock-agent input').element.value).toBe('keep task draft');
  expect(wrapper.text()).toContain('课程资料已更新');
  wrapper.unmount();
});

it("stops hidden narrow-screen following and resumes only when the reader is shown", async () => {
  let change!: () => void;
  const query = { matches: true, addEventListener: vi.fn((_event, listener) => { change = listener; }), removeEventListener: vi.fn() };
  vi.mocked(window.matchMedia).mockReturnValue(query as unknown as MediaQueryList);
  const { wrapper } = await open();
  expect(wrapper.findComponent(Reader).props("visible")).toBe(false);
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  expect(wrapper.findComponent(Reader).props("visible")).toBe(true);
  await wrapper.findAll('button').find(b => b.text() === '返回当前学习任务')!.trigger('click'); await flushPromises();
  expect(wrapper.findComponent(Reader).props("visible")).toBe(false);
  query.matches = false; change(); await flushPromises();
  expect(wrapper.findComponent(Reader).props("visible")).toBe(true);
  wrapper.unmount(); expect(query.removeEventListener).toHaveBeenCalledWith("change", change);
});

it("marks every CSS-hidden mobile player inactive across tabs, references and breakpoints", async () => {
  let change!: () => void;
  const query = { matches: true, addEventListener: vi.fn((_event, listener) => { change = listener; }), removeEventListener: vi.fn() };
  vi.mocked(window.matchMedia).mockReturnValue(query as unknown as MediaQueryList);
  const { wrapper } = await open();
  const inactive = () => wrapper.findComponent({ name: "CourseVideoAside" }).props("inactive");
  expect(inactive()).toBe(true);
  await wrapper.findAll('.workspace-nav button').find(b => b.text() === '课程材料')!.trigger('click'); await flushPromises();
  expect(inactive()).toBe(false);
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  expect(inactive()).toBe(true);
  query.matches = false; change(); await flushPromises(); expect(inactive()).toBe(false);
  query.matches = true; change(); await flushPromises(); expect(inactive()).toBe(true);
  await wrapper.get('.layout-switch').trigger('click'); await flushPromises(); expect(inactive()).toBe(false);
  wrapper.unmount();
});

it("marks the material-column player inactive after a stale mobile reference hides the column", async () => {
  vi.mocked(window.matchMedia).mockReturnValue({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() } as unknown as MediaQueryList);
  const { wrapper } = await open('/tasks/one?view=content');
  expect(wrapper.findComponent({ name: "CourseVideoAside" }).props("inactive")).toBe(false);
  vi.mocked(getEvidenceIndexStatus).mockResolvedValue({ revision: 2, status: 'READY' } as never);
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  expect(wrapper.get('.evidence-navigation-error').text()).toContain('课程资料已更新');
  expect(wrapper.findComponent({ name: "CourseVideoAside" }).props("inactive")).toBe(true);
  wrapper.unmount();
});

it.each([
  ["/tasks/one?view=content", "timeline"],
  ["/tasks/one?view=content&layout=classic", "translated"],
])("retains the resolved reader view when toggling layout from %s", async (path, view) => {
  const { wrapper, router } = await open(path);
  const reader = wrapper.get('.mock-reader input').element;
  await wrapper.get('.layout-switch').trigger('click'); await flushPromises();
  expect(router.currentRoute.value.query.text).toBe(view);
  expect(wrapper.findComponent(Reader).props('view')).toBe(view);
  expect(wrapper.get('.mock-reader input').element).toBe(reader);
  await router.back(); await flushPromises();
  expect(wrapper.get('.mock-reader input').element).toBe(reader);
  wrapper.unmount();
});
it("returns a failed source review to the narrow task without discarding its draft", async () => {
  let change!: () => void;
  const query = { matches: false, addEventListener: vi.fn((_event, listener) => { change = listener; }), removeEventListener: vi.fn() };
  vi.mocked(window.matchMedia).mockReturnValue(query as unknown as MediaQueryList);
  const { wrapper } = await open(); await wrapper.get('.mock-agent input').setValue('retained answer');
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  expect(wrapper.get('.course-layout').classes()).toContain('is-reading');
  vi.mocked(getEvidenceIndexStatus).mockResolvedValue({ revision: 2, status: 'READY' } as never);
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  query.matches = true; change(); await flushPromises();
  expect(wrapper.get('.course-layout').classes()).not.toContain('is-reading');
  expect(wrapper.get('.evidence-navigation-error').isVisible()).toBe(true);
  expect(wrapper.get('.evidence-navigation-error').element.scrollIntoView).toHaveBeenCalled();
  expect(wrapper.get<HTMLInputElement>('.mock-agent input').element.value).toBe('retained answer');
  expect(wrapper.findComponent(Reader).props('visible')).toBe(false);
  wrapper.unmount();
});

it("a rapid layout round trip supersedes its queued URL change", async () => {
  const { wrapper, router } = await open('/tasks/one?view=agent&text=timeline&at=0');
  const toggle = wrapper.get<HTMLButtonElement>('.layout-switch').element;
  toggle.click(); toggle.click(); await flushPromises();
  expect(wrapper.get('.layout-switch').text()).toBe('经典布局');
  expect(router.currentRoute.value.query.layout).toBe("continuous");
  wrapper.unmount();
});

it.each([
  ["agent", false], ["content", false], ["agent", true], ["content", true],
])("verified references from %s retain a return to learning (narrow=%s)", async (view, narrow) => {
  vi.mocked(window.matchMedia).mockReturnValue({ matches: narrow, addEventListener: vi.fn(), removeEventListener: vi.fn() } as unknown as MediaQueryList);
  const { wrapper, router } = await open(`/tasks/one?view=${view}`);
  const input = wrapper.get<HTMLInputElement>('.mock-agent input');
  await input.setValue('unsaved learning draft');
  const reader = wrapper.get('.mock-reader').element;
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  expect(wrapper.findComponent(Reader).props('referenceMs')).toBe(2000);
  expect(wrapper.findComponent(Reader).props('visible')).toBe(true);
  expect(wrapper.get('.evidence-reading__return').text()).toContain('返回当前学习任务');
  await wrapper.get('.evidence-reading__return button').trigger('click'); await flushPromises();
  expect(router.currentRoute.value.query.view).toBe('agent');
  expect(wrapper.findComponent(Reader).props('referenceMs')).toBeUndefined();
  expect(wrapper.get('.mock-reader').element).toBe(reader);
  expect(wrapper.get('.mock-agent input').element).toBe(input.element);
  expect(input.element.value).toBe('unsaved learning draft');
  wrapper.unmount();
});

it("drops an existing verified marker before a failed recheck, without discarding the draft", async () => {
  const { wrapper } = await open();
  await wrapper.get('.mock-agent input').setValue('keep draft');
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  expect(wrapper.findComponent(Reader).props('referenceMs')).toBe(2000);
  vi.mocked(getEvidenceIndexStatus).mockResolvedValue({ revision: 2, status: 'READY' } as never);
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  expect(wrapper.findComponent(Reader).props('referenceMs')).toBeUndefined();
  expect(wrapper.findComponent(Reader).props('visible')).toBe(false);
  expect(wrapper.get<HTMLInputElement>('.mock-agent input').element.value).toBe('keep draft');
  wrapper.unmount();
});

it("ordinary timeline seeks and course changes never retain a verified marker", async () => {
  const { wrapper, router } = await open();
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  expect(wrapper.findComponent(Reader).props('referenceMs')).toBe(2000);
  await wrapper.get('.mock-reader button').trigger('click'); await flushPromises();
  expect(wrapper.findComponent(Reader).props('referenceMs')).toBeUndefined();
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  expect(wrapper.findComponent(Reader).props('referenceMs')).toBe(2000);
  await router.push('/tasks/two?view=content'); await flushPromises();
  expect(wrapper.findComponent(Reader).props('referenceMs')).toBeUndefined();
  expect(wrapper.find('.evidence-reading__return').exists()).toBe(false);
  wrapper.unmount();
});

it("a narrow-screen timeline seek during source review shows the paused player instead of a hidden one", async () => {
  vi.mocked(window.matchMedia).mockReturnValue({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() } as unknown as MediaQueryList);
  const { wrapper, router } = await open('/tasks/one?view=tutor');
  const inactive = () => wrapper.findComponent({ name: "CourseVideoAside" }).props("inactive");
  await wrapper.findAll('.workspace-nav button').find(b => b.text() === '解释与练习')!.trigger('click'); await flushPromises();
  const input = wrapper.get<HTMLInputElement>('.mock-agent input'); await input.setValue('narrow draft');
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  expect(inactive()).toBe(true);
  expect(wrapper.find('.evidence-reading__return').exists()).toBe(true);
  await wrapper.get('.mock-reader button').trigger('click'); await flushPromises();
  expect(router.currentRoute.value.query).toMatchObject({ view: 'agent', at: '4000', text: 'timeline' });
  expect(inactive()).toBe(false);
  await wrapper.get('.evidence-reading__return button').trigger('click'); await flushPromises();
  expect(inactive()).toBe(true);
  expect(wrapper.find('.evidence-reading__return').exists()).toBe(false);
  expect(wrapper.get('.mock-agent input').element).toBe(input.element); expect(input.element.value).toBe('narrow draft');
  wrapper.unmount();
});

it("a wide-screen timeline seek during source review keeps the visible player and the return entry", async () => {
  const { wrapper, router } = await open();
  await wrapper.findAll('.mock-agent button')[0]!.trigger('click'); await flushPromises();
  await wrapper.get('.mock-reader button').trigger('click'); await flushPromises();
  expect(router.currentRoute.value.query.view).toBe('agent');
  expect(wrapper.findComponent({ name: "CourseVideoAside" }).props("inactive")).toBe(false);
  expect(wrapper.find('.evidence-reading__return').exists()).toBe(true);
  wrapper.unmount();
});

it.each([true, false])("reveals the source even if translation fails before learning opens (received stage event %s)", async receiveStage => {
  let failed = false;
  let publish!: (terminal: boolean) => void;
  const update = (terminal: boolean) => ({
    taskId: "one", courseName: "归并排序", learningReady: false, status: terminal ? "FAILED" : "RUNNING",
    currentStage: terminal ? "TRANSLATE" : "TRANSLATE_SUBTITLES", progressPercent: 60,
  });
  vi.mocked(fetchTaskDetail).mockImplementation(async () => ({ ...update(failed), currentStage: failed ? "TRANSLATE" : "ASR" } as never));
  vi.mocked(connectTaskEvents).mockImplementation(async options => {
    publish = terminal => {
      failed = terminal;
      options.onMessage({ event: terminal ? "failed" : "progress", data: update(terminal) } as never);
    };
  });
  vi.mocked(fetchTaskResult).mockResolvedValueOnce(result("one") as never).mockResolvedValue({
    ...result("one"), subtitles: [{ segmentIndex: 0, startMillis: 1000, endMillis: 8000, language: "en", sourceText: "Merge the two halves." }],
  } as never);
  const { wrapper } = await open("/tasks/one?view=agent&layout=lesson");
  expect(wrapper.findAll("h1")).toHaveLength(1);
  expect(wrapper.text()).toContain("正在准备字幕");
  if (receiveStage) {
    publish(false); await flushPromises();
    expect(wrapper.text()).toContain("Merge the two halves.");
    expect(wrapper.find(".line-tools").exists()).toBe(false);
    expect(wrapper.getComponent(Agent).props().learningReady).toBe(false);
  }
  publish(true); await flushPromises();
  expect(wrapper.findAll("h1")).toHaveLength(1);
  expect(wrapper.text()).toContain("原文字幕可回看");
  expect(wrapper.text()).toContain("Merge the two halves.");
  expect(wrapper.text()).toContain("重新处理");
  expect(wrapper.find(".line-tools").exists()).toBe(false);
  expect(wrapper.getComponent(Agent).props().learningReady).toBe(false);
  wrapper.unmount();
});
