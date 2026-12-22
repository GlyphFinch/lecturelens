import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { readAgenda, type AgendaEntry } from "../../api/learningPlan";
import LearningAgenda from "./LearningAgenda.vue";

vi.mock("../../api/learningPlan", () => ({ readAgenda: vi.fn(), dateLabel: (date: string) => date }));
const read = vi.mocked(readAgenda);
const props = { userId: 4, courses: ["a", "b"], titles: new Map([["a", "排序"], ["b", "递归"]]),
  partial: false, disabled: false, refreshEpoch: 0 };
const early: AgendaEntry = { courseId: "b", total: 2, ready: 1, needsHelp: 1, revision: 1,
  firstDue: "2026-12-15T10:00:00Z", observed: "2026-12-19T10:00:00Z", nextDue: "2026-12-19T10:01:00Z" };
const later: AgendaEntry = { ...early, courseId: "a", ready: 0, firstDue: "2026-12-19T10:01:00Z" };
beforeEach(() => { vi.resetAllMocks(); });
afterEach(() => vi.useRealTimers());

it("loads the page once and narrows counts locally when search changes", async () => {
  read.mockResolvedValueOnce([early, later, { ...early, courseId: "other" }]);
  const ui = mount(LearningAgenda, { props });
  await flushPromises();
  expect(read).toHaveBeenCalledWith(["a", "b"], expect.anything());
  expect(ui.text()).toContain("1 项可以复习");
  await ui.get(".start").trigger("click");
  expect(ui.emitted("open")).toEqual([["b"]]);
  await ui.get(".toggle").trigger("click");
  expect(ui.text()).toContain("1 项待巩固");
  expect(ui.findAll("li")).toHaveLength(2);
  await ui.setProps({ titles: new Map([["a","排序"]]), partial: true });
  expect(ui.text()).toContain("当前列表 · 下次回想");
  expect(ui.text()).not.toContain("递归");
  expect(read).toHaveBeenCalledTimes(1);
  ui.unmount();
});

it("observes service time for a just-due item even when the local clock is wrong", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2030-01-01T05:00Z"));
  read.mockResolvedValueOnce([later]).mockResolvedValueOnce([{ ...later, ready: 2, nextDue: null }]);
  const ui = mount(LearningAgenda, { props });
  await flushPromises();
  expect(ui.text()).toContain("下次回想");
  await vi.advanceTimersByTimeAsync(59999);
  expect(read).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(1);
  expect(ui.text()).toContain("2 项可以复习了");
  expect(read).toHaveBeenCalledTimes(2);
  ui.unmount();
});

it("clears counts on a user change and discards late responses after navigation", async () => {
  let release!: (counts: AgendaEntry[]) => void;
  read.mockResolvedValueOnce([early]).mockImplementationOnce(() => new Promise(r => { release = r; }))
    .mockResolvedValueOnce([]);
  const ui = mount(LearningAgenda, { props });
  await flushPromises();
  expect(ui.text()).toContain("递归");
  await ui.setProps({ userId: 8 });
  expect(ui.text()).toBe("");
  await ui.setProps({ courses: ["a"] });
  release([early, later]);
  await flushPromises();
  expect(read.mock.calls[1]![1].aborted).toBe(true);
  expect(ui.text()).toBe("");
  ui.unmount();
});

it("does not mistake a network outage for an empty schedule or retain deleted courses", async () => {
  read.mockResolvedValueOnce([early]).mockRejectedValueOnce(new Error("disconnected")).mockResolvedValueOnce([]);
  const ui = mount(LearningAgenda, { props });
  await flushPromises();
  window.dispatchEvent(new Event("focus"));
  await flushPromises();
  expect(ui.text()).not.toContain("递归");
  expect(ui.text()).toContain("重新读取");
  await ui.get("button").trigger("click");
  await flushPromises();
  expect(ui.text()).toBe("");
  ui.unmount();
  window.dispatchEvent(new Event("focus"));
  expect(read).toHaveBeenCalledTimes(3);
});
