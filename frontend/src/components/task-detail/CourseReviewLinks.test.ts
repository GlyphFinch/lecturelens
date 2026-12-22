import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, it, vi } from "vitest";
import { reviewSummary } from "../../api/study";
import { courseNotesKey } from "./courseNotes";
import { lessonKey, writeLesson } from "./lessonSession";
import CourseReviewLinks from "./CourseReviewLinks.vue";

vi.mock("../../api/study", () => ({ reviewSummary: vi.fn() }));
const props = { taskId: "course", userId: 41, featured: false, disabled: false };
beforeEach(() => { vi.resetAllMocks(); sessionStorage.clear(); localStorage.clear(); });

it("reads secondary courses on demand and distinguishes unknown counts from empty ones", async () => {
  vi.mocked(reviewSummary).mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce({ revision: 7, due_count: 0, wrong_count: 0 });
  const card = mount(CourseReviewLinks, { props });
  expect(reviewSummary).not.toHaveBeenCalled();
  await card.get("button").trigger("click"); await flushPromises();
  expect(card.text()).toContain("重试读取");
  expect(card.text()).not.toContain("暂无");
  await card.get("button").trigger("click"); await flushPromises();
  expect(card.text()).toContain("暂无错题或到期闪卡");
  card.unmount();
});

it("separates local recall, a pending receipt and server facts across versions and accounts", async () => {
  localStorage.setItem(courseNotesKey(41, "course"), JSON.stringify([
    { id: "note", text: "answer", anchor: null, question: "question" },
    { id: "recalled", text: "answer", anchor: null, question: "question", recalled: true },
  ]));
  for (const [rev, index] of [[7, 2], [6, 0]] as const) {
    writeLesson(lessonKey(41, "course", "answer", rev, "s", "r", "a", index), { pending: { key: "key" } });
  }
  vi.mocked(reviewSummary).mockResolvedValue({ revision: 7, wrong_count: 2, due_count: 3 });
  const card = mount(CourseReviewLinks, { props: { ...props, featured: true } });
  await flushPromises();
  const buttons = card.findAll("button");
  expect(buttons.map(b => b.text())).toEqual(["核对第 3 题", "错题 2", "本机自测待复习 · 1", "到期闪卡 3"]);
  for (const button of buttons) await button.trigger("click");
  expect(card.emitted("open")).toEqual([["check"], ["mistakes"], ["pending"], ["cards"]]);
  await card.setProps({ userId: 42 }); await flushPromises();
  expect(card.text()).not.toContain("本机自测");
  expect(card.text()).not.toContain("核对第");
  card.unmount();
});

it("updates local recall across tabs without fetching, and refreshes only active summaries on focus", async () => {
  vi.mocked(reviewSummary).mockResolvedValueOnce({ revision: 2, wrong_count: 1, due_count: 1 })
    .mockResolvedValue({ revision: 2, wrong_count: 0, due_count: 0 });
  const card = mount(CourseReviewLinks, { props: { ...props, featured: true } });
  const secondary = mount(CourseReviewLinks, { props: { ...props, taskId: "other" } });
  await flushPromises();
  const key = courseNotesKey(41, "course");
  localStorage.setItem(key, JSON.stringify([{ id: "p", text: "answer", anchor: null, question: "question" }]));
  window.dispatchEvent(new StorageEvent("storage", { key }));
  await flushPromises();
  expect(card.text()).toContain("待复习 · 1");
  expect(secondary.text()).not.toContain("待复习");
  expect(reviewSummary).toHaveBeenCalledTimes(1);
  window.dispatchEvent(new Event("focus"));
  await flushPromises();
  expect(card.text()).not.toContain("到期闪卡");
  expect(reviewSummary).toHaveBeenCalledTimes(2);
  card.unmount(); secondary.unmount();
  window.dispatchEvent(new Event("focus"));
  await flushPromises();
  expect(reviewSummary).toHaveBeenCalledTimes(2);
});
