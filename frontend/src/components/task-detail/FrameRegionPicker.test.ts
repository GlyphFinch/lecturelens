import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { previewTutorFrames, type FrameCrop } from "../../api/tutorFrame";
import FrameRegionPicker from "./FrameRegionPicker.vue";

vi.mock("../../api/tutorFrame", () => ({ previewTutorFrames: vi.fn() }));
const preview = vi.mocked(previewTutorFrames);
const rows = [500, 0].map((at_ms, i) => ({ evidence_id: String(i).repeat(64), at_ms, jpeg: "/9j/test" }));
const previous: FrameCrop = {
  frame_ids: rows.map(r => r.evidence_id),
  region: { width: 640, height: 360, left: 0, top: 180, right: 640, bottom: 360 },
};
function setup(crop?: FrameCrop) {
  const props = { taskId: "t", revision: 6, selected: [500, 0], disabled: false, crop };
  const ui = mount(FrameRegionPicker, { props, global: { stubs: { teleport: true } } });
  const dialog = ui.get("dialog").element;
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; };
  return ui;
}
beforeEach(() => {
  vi.resetAllMocks();
  vi.stubGlobal("Image", class {
    naturalWidth = 640;
    naturalHeight = 360;
    async decode() {}
  });
  preview.mockResolvedValue(rows);
});
afterEach(() => vi.unstubAllGlobals());

it("takes a keyboard-adjusted pixel range, with the exact ordered preview identities", async () => {
  const ui = setup();
  await ui.get(".region-launch").trigger("click"); await flushPromises();
  expect(preview).toHaveBeenCalledWith("t", 6, [500, 0], expect.any(AbortSignal));
  expect(ui.get(".confirm").attributes("disabled")).toBeDefined();
  await ui.findAll(".presets button")[1]!.trigger("click");
  expect(ui.findAll(".result .selected-area")).toHaveLength(2);
  await ui.get('[aria-label="上边界"]').setValue("250");
  expect(ui.get(".result .selected-area").attributes("viewBox")).toBe("0 0 640 110");
  await ui.get(".confirm").trigger("click");
  expect(ui.emitted("choose")).toEqual([[{ ...previous, region: { ...previous.region, top: 250 } }]]);
  expect(ui.find("image").exists()).toBe(false);
  ui.unmount();
});

it("does not silently rebind the old selection to changed pixels", async () => {
  const ui = setup(previous);
  preview.mockResolvedValueOnce(rows.slice().reverse());
  await ui.get(".region-launch").trigger("click"); await flushPromises();
  expect(ui.get('[role="alert"]').text()).toContain("已变化");
  expect(ui.find(".confirm").exists()).toBe(false);
  ui.unmount();
});

it("discards detached previews even if a late image is valid", async () => {
  let resolve!: (value: typeof rows) => void;
  preview.mockReturnValueOnce(new Promise(callback => { resolve = callback; }));
  const ui = setup();
  await ui.get(".region-launch").trigger("click");
  await ui.setProps({ selected: [400] });
  expect(preview.mock.calls[0]![3].aborted).toBe(true);
  resolve(rows); await flushPromises();
  expect(ui.find("img").exists()).toBe(false);
  expect(ui.emitted("choose")).toBeUndefined();
  ui.unmount();
});

it("uses the pointer-down geometry if a mobile dialog shifts when the preview appears", async () => {
  const ui = setup();
  await ui.get(".region-launch").trigger("click"); await flushPromises();
  const board = ui.get<HTMLElement>(".board");
  board.element.setPointerCapture = vi.fn();
  const rect = (top: number) => ({ width: 320, height: 180, top, left: 4 }) as DOMRect;
  vi.spyOn(board.element, "getBoundingClientRect").mockReturnValueOnce(rect(120)).mockReturnValue(rect(60));
  const pointer = { pointerId: 1, isPrimary: true, button: 0 };
  await board.trigger("pointerdown", { ...pointer, clientX: 125, clientY: 167 });
  await board.trigger("pointermove", { ...pointer, clientX: 314, clientY: 218 });
  await board.trigger("pointerup", { ...pointer, clientX: 314, clientY: 218 });
  expect(ui.get(".result .selected-area").attributes("viewBox")).toBe("0 0 378 102");
  await ui.get(".confirm").trigger("click");
  expect(ui.emitted("choose")![0]![0]).toMatchObject({ region: { left: 242, top: 94, right: 620, bottom: 196 } });
  ui.unmount();
});
