import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import FrameMatches from "./FrameMatches.vue";
import { searchTutorFrames, type FrameMatch } from "../../api/tutorFrame";

vi.mock("../../api/tutorFrame", () => ({ searchTutorFrames: vi.fn() }));
const search = vi.mocked(searchTutorFrames);
const rows = [0, 3300, 1400].map(at_ms => ({ at_ms, evidence_id: String(at_ms), jpeg: "/9j/test" }));
const props = { taskId: "task", revision: 5, selected: [0], limit: 3, disabled: false, question: "What's on screen?" };
function render(question = props.question) {
  const ui = mount(FrameMatches, { props: { ...props, question }, global: { stubs: { teleport: true } } });
  const dialog = ui.get("dialog").element;
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; };
  return ui;
}
beforeEach(() => { vi.resetAllMocks(); search.mockResolvedValue(rows); });
afterEach(() => { vi.restoreAllMocks(); });

it("only looks up an explicit request and returns checked positions without storing pixels", async () => {
  const ui = render("");
  expect(ui.get(".search-frames").attributes("disabled")).toBeDefined();
  await ui.setProps({ question: props.question });
  expect(search).not.toHaveBeenCalled();
  await ui.get(".search-frames").trigger("click"); await flushPromises();
  expect(ui.emitted("pause")).toHaveLength(1);
  expect(search).toHaveBeenCalledWith("task", 5, props.question, [0], 3, expect.any(AbortSignal));
  expect(ui.get(".screen img").attributes("alt")).toContain("03.300");
  const checkboxes = ui.findAll("input");
  expect(checkboxes.every(c => c.element.checked)).toBe(true);
  for (const box of checkboxes) await box.setValue(false);
  expect(ui.get(".confirm").attributes("disabled")).toBeDefined();
  await checkboxes[2]!.setValue(true); await checkboxes[0]!.setValue(true);
  await ui.get(".confirm").trigger("click");
  expect(ui.emitted("choose")).toEqual([[[0, 1400]]]);
  expect(ui.find("img").exists()).toBe(false);
  ui.unmount();
});

it.each([{ revision: 6 }, { taskId: "other" }, { selected: [22] }, { question: "Changed" }, { disabled: true }])
("discards late results and keeps the draft unchanged for %o", async change => {
  let resolve!: (rows: FrameMatch[]) => void;
  search.mockReturnValueOnce(new Promise(done => { resolve = done; }));
  const ui = render();
  await ui.get(".search-frames").trigger("click");
  await ui.setProps(change);
  expect(search.mock.calls[0]![5].aborted).toBe(true);
  resolve(rows); await flushPromises();
  expect(ui.find("img").exists()).toBe(false);
  expect(ui.emitted("choose")).toBeUndefined();
  ui.unmount();
});

it("rechecks access when an authenticated lookup fails and never submits on dismissal", async () => {
  search.mockRejectedValueOnce({ response: { status: 403 } });
  const ui = render();
  await ui.get(".search-frames").trigger("click"); await flushPromises();
  expect(ui.emitted("accessFailure")).toHaveLength(1);
  expect(ui.find(".confirm").exists()).toBe(false);
  await ui.get("dialog").trigger("cancel");
  expect(ui.emitted("choose")).toBeUndefined();
  ui.unmount();
});
