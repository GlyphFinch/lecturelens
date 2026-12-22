import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, it, vi } from "vitest";
import CourseGuide from "./CourseGuide.vue";
import ConversationTabs from "./ConversationTabs.vue";
import { chapterLine, courseCards, guideText, prompts } from "./guide";
import { fetchCourseChapters, generateCourseChapters } from "../../api/chapters";
import { studyPassage } from "../../api/study";
import type { TaskResultResponse } from "../../types/result";
import type { CourseChapterResponse } from "../../types/chapter";
import { lessonKey, writeLesson } from "./lessonSession";

vi.mock("../../api/chapters", () => ({ fetchCourseChapters: vi.fn(), generateCourseChapters: vi.fn() }));
vi.mock("../../api/study", () => ({ studyPassage: vi.fn() }));

const chapter: CourseChapterResponse = { id: 3, title: "分组", summary: "按颜色排序", chapterIndex: 1, keywords: ["颜色"],
  startTimeMillis: 1000, endTimeMillis: 4000, evidence: [], usage: null, timeText: "" };
const row = { startMillis: 2100, endMillis: 3300, sourceText: "blue first", language: "en", segmentIndex: 2 };
const pack = { title: "颜色", targetLanguage: "zh", keyPoints: [{ index: 1, text: "先蓝后红" }], summary: "排序规则",
  glossary: [{ term: "blue", translation: "蓝色", definition: "一种颜色" }], qa: [{ question: "先放哪块？", answer: "蓝色" }] };
const result = { taskId: "task", learningPackage: pack, subtitles: [row] } as TaskResultResponse;
const props = { taskId: "task", userId: 1, title: "排序", result, position: 1100, ready: true, preparing: false };
const anchor = { evidence_id: "e", start_ms: 2100, end_ms: 3300, text: "blue first" };
beforeEach(() => {
  sessionStorage.clear();
  vi.mocked(fetchCourseChapters).mockResolvedValue([chapter]);
  vi.mocked(studyPassage).mockResolvedValue({ revision: 1, sources: [anchor] });
});

it("links chapters to draft actions, never automatically generates chapters or practice", async () => {
  const w = mount(CourseGuide, { props });
  await flushPromises();
  expect(w.text()).toContain("先蓝后红");
  await w.get(".keywords button").trigger("click");
  expect(w.emitted("search")).toEqual([["颜色"]]);
  const [ask, note, practice] = w.findAll(".chapter .actions button");
  await ask.trigger("click");
  expect(w.emitted("ask")).toEqual([[expect.stringContaining("分组"), 1000]]);
  await note.trigger("click");
  expect(w.emitted("note")).toEqual([[expect.any(String), 1000]]);
  expect(studyPassage).not.toHaveBeenCalled();
  await practice.trigger("click");
  await flushPromises();
  expect(w.emitted("practice")).toEqual([[expect.objectContaining({ origin: "subtitle", revision: 1, anchorId: "e", anchorMs: 2100 })]]);
  expect(generateCourseChapters).not.toHaveBeenCalled();
  w.unmount();
});

it.each([[{ ...anchor, text: "changed" }], [anchor, anchor]])("rejects a stale or ambiguous source %#", async (...sources) => {
  vi.mocked(studyPassage).mockResolvedValue({ revision: 1, sources });
  const w = mount(CourseGuide, { props });
  await flushPromises();
  await w.get(".chapter .actions button:last-child").trigger("click");
  await flushPromises();
  expect(w.emitted("practice")).toBeUndefined();
  expect(w.get('[role="alert"]').text()).toContain("已变化");
  w.unmount();
});

it("drops an outstanding selection after a change of course", async () => {
  let release!: () => void;
  vi.mocked(studyPassage).mockReturnValue(new Promise(resolve => {
    release = () => resolve({ revision: 1, sources: [anchor] });
  }));
  const w = mount(CourseGuide, { props });
  await flushPromises();
  await w.get(".chapter .actions button:last-child").trigger("click");
  await w.setProps({ taskId: "other" });
  release();
  await flushPromises();
  expect(w.text()).not.toContain("先蓝后红");
  expect(w.emitted("practice")).toBeUndefined();
  w.unmount();
});

it("uses an exact in-chapter reference and excludes the next chapter", () => {
  expect(chapterLine(chapter, [{ ...row, startMillis: 4000, endMillis: 5000 }])).toBeUndefined();
  expect(chapterLine({ ...chapter, evidence: [{ index: 2, startTimeMillis: 2100, endTimeMillis: 3300,
    timeText: "", text: row.sourceText }] }, [{ ...row, startMillis: 1100 }, row])).toBe(row);
});
it("keeps extracts out of recall, includes source times in the outline and grounds followups", () => {
  expect(courseCards({ ...pack, excerptOnly: true })).toHaveLength(0);
  expect(guideText("颜色", pack, [chapter])).toContain("00:01  分组");
  expect(prompts(pack, [chapter], 1000)[0]).toContain(chapter.title);
  expect(prompts(pack, [], 0, { question: "怎样排序？", answer: "蓝色优先", insufficient: false })[0]).toContain("blue");
  expect(prompts(pack, [chapter], 1000, { question: "怎样排序？", answer: "", insufficient: true })[0]).toContain("还缺");
});

it("repeats only missed cards and does not reveal an answer when changing owners", async () => {
  const w = mount(CourseGuide, { props });
  await flushPromises();
  await w.get(".modes button:last-child").trigger("click");
  const click = (text: string) => w.findAll(".recall button").find(b => b.text() === text)!.trigger("click");
  await click("看答案");
  await click("稍后再练");
  expect(w.text()).toContain("blue");
  await click("看答案");
  await click("想起来了");
  await click("只练还没想起的");
  expect(w.text()).toContain("0 / 1");
  expect(w.text()).not.toContain("蓝色");
  await click("看答案");
  await w.setProps({ userId: 2 });
  expect(w.find(".recall").exists()).toBe(false);
  await w.get(".modes button:last-child").trigger("click");
  expect(w.text()).toContain("0 / 2");
  expect(w.text()).not.toContain("蓝色");
  w.unmount();
});

it("restores only authorized conversation titles, preserving a hidden draft without selecting it", async () => {
  writeLesson(lessonKey(1, "task", "open-conversations", 3), ["a", "b", "unknown"]);
  const w = mount(ConversationTabs, { props: { taskId: "task", userId: 1, revision: 3, active: "b",
    titles: { a: "先后顺序", b: "颜色" }, drafts: new Set(["a"]), disabled: false } });
  expect(w.text()).toContain("草稿");
  expect(w.findAll("[aria-pressed]")).toHaveLength(2);
  await w.get("[aria-label^=收起]").trigger("click");
  expect(w.emitted("choose")).toBeUndefined();
  expect(w.find("nav").exists()).toBe(false);
  await w.setProps({ active: "a" });
  expect(w.text()).toContain("草稿");
  await w.setProps({ revision: 4, titles: {} });
  expect(w.find("nav").exists()).toBe(false);
  w.unmount();
});
