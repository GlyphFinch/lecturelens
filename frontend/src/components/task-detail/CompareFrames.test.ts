import { DOMWrapper, flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { fetchTutorFrame } from "../../api/tutorFrame";
import CompareFrames from "./CompareFrames.vue";

vi.mock("../../api/tutorFrame", () => ({ fetchTutorFrame: vi.fn() }));
const fetch = vi.mocked(fetchTutorFrame);
const frames = [1701, 1699].map(ms => ({ start_ms: ms, end_ms: ms, source_type: "FRAME", evidence_id: "id" + ms }));
const props = { taskId: "lesson", revision: 4, frames, citations: [{ ...frames[1]!, text: "" }] };
const blob = new Blob(["media"], { type: "image/jpeg" });
function render() {
  const component = mount(CompareFrames, { props, attachTo: document.body });
  const w = new DOMWrapper(document.body);
  const dialog = w.get("dialog").element;
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; };
  return { w, component };
}
beforeEach(() => {
  vi.resetAllMocks();
  fetch.mockResolvedValue(blob);
  vi.spyOn(URL, "createObjectURL").mockReturnValueOnce("blob:first").mockReturnValueOnce("blob:second");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
  vi.stubGlobal("Image", class { decode = async () => {}; });
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it("rereads by digest only on request, keeps selection order and separately labels uncited frames", async () => {
  const { w, component } = render();
  expect(fetch).not.toHaveBeenCalled();
  await w.get(".compare").trigger("click");
  await flushPromises();
  expect(component.emitted("pause")).toHaveLength(1);
  expect(fetch.mock.calls.map(c => c.slice(0, 4))).toEqual([
    ["lesson", "id1701", 4, 1701], ["lesson", "id1699", 4, 1699],
  ]);
  const labels = w.findAll("figcaption");
  expect(labels[0]!.text()).toContain("本轮查阅");
  expect(labels[0]!.text()).toContain("00:01.701");
  expect(labels[1]!.text()).toContain("回答引用");
  expect(component.emitted("replay")).toBeUndefined();
  await w.get(".enlarge").trigger("click");
  await w.get(".tools button").trigger("click");
  expect(w.get(".viewer img").attributes("src")).toBe("blob:first");
  await w.get("dialog").trigger("keydown", { key: "ArrowRight" });
  expect(w.get(".viewer.zoomed img").attributes("src")).toBe("blob:second");
  expect(w.get("dialog").element.open).toBe(true);
  await w.get(".tools .return").trigger("click");
  expect(component.emitted("replay")).toEqual([[{ ...frames[1], text: "" }]]);
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2);
  component.unmount();
});

it("drops a partial comparison on failure and rechecks ownership on lost access", async () => {
  fetch.mockResolvedValueOnce(blob).mockRejectedValueOnce({ response: { status: 409 } });
  const { w, component } = render();
  await w.get(".compare").trigger("click"); await flushPromises();
  expect(w.find("img").exists()).toBe(false);
  expect(w.find(".return").exists()).toBe(false);
  expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:first");
  fetch.mockRejectedValueOnce({ response: { status: 403 } });
  await w.get(".status button").trigger("click"); await flushPromises();
  expect(component.emitted("accessFailure")).toHaveLength(1);
  expect(w.get("dialog").element.open).toBe(false);
  expect(component.emitted("replay")).toBeUndefined();
  component.unmount();
});

it("aborts a stale read and revokes every partial preview on revision change", async () => {
  let complete!: (blob: Blob) => void;
  fetch.mockResolvedValueOnce(blob).mockReturnValueOnce(new Promise(resolve => { complete = resolve; }));
  const { w, component } = render();
  await w.get(".compare").trigger("click"); await flushPromises();
  expect(w.find("img").exists()).toBe(false);
  await component.setProps({ revision: 5 });
  expect(fetch.mock.calls[1]![4].aborted).toBe(true);
  expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:first");
  complete(blob); await flushPromises();
  expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
  expect(w.get("dialog").element.open).toBe(false);
  expect(component.emitted("replay")).toBeUndefined();
  component.unmount();
});
