import { flushPromises, mount } from "@vue/test-utils";
import { defineComponent, ref } from "vue";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import FramePicker from "./FramePicker.vue";
import { provideStrip } from "./courseFilmstrip";
import { readFilmstrip, type Filmstrip } from "../../api/tutorFrame";

vi.mock("../../api/tutorFrame", () => ({ readFilmstrip: vi.fn() }));
const read = vi.mocked(readFilmstrip);
const sheet: Filmstrip = {
  revision: 3, startMs: 0, endMs: 12000, durationMs: 12000,
  items: [0, 4000, 8000].map(startMs => ({
    startMs, atMs: startMs + 2000, endMs: startMs + 4000, expandable: true, jpeg: "/9j/test",
  })),
};
const props = { taskId: "course", revision: 3, limit: 2, selected: [0], disabled: false };
function render() {
  const ui = mount(FramePicker, { props, global: { stubs: { teleport: true } } });
  const dialog = ui.get("dialog").element;
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; };
  return ui;
}
beforeEach(() => { vi.resetAllMocks(); read.mockResolvedValue(sheet); });
afterEach(() => { vi.restoreAllMocks(); });

it("returns just chosen times in the learner's order, without creating a turn", async () => {
  const ui = render();
  await ui.get(".picker-launch").trigger("click"); await flushPromises();
  expect(ui.emitted("pause")).toHaveLength(1);
  await ui.findAll(".frame")[1]!.trigger("click");
  expect(ui.get(".frame").attributes("disabled")).toBeDefined();
  expect(ui.emitted("choose")).toBeUndefined();
  await ui.get(".chosen button").trigger("click");
  await ui.get(".frame").trigger("click");
  await ui.get(".accept").trigger("click");
  expect(ui.emitted("choose")).toEqual([[[6000,2000]]]);
  expect(ui.get("dialog").element.open).toBe(false);
  ui.unmount();
});
it("keeps an earlier choice out of a new revision, even if the zoom response is late", async () => {
  const ui = render();
  await ui.get(".picker-launch").trigger("click"); await flushPromises();
  let done!: (sheet: Filmstrip) => void;
  read.mockImplementationOnce(() => new Promise(r => { done = r; }));
  await ui.findAll(".zoom")[1]!.trigger("click");
  expect(read).toHaveBeenLastCalledWith("course", 3, expect.anything(), 4000, 8000);
  await ui.setProps({ revision: 4 });
  done(sheet); await flushPromises();
  expect(read.mock.calls[1]![2].aborted).toBe(true);
  expect(ui.get("dialog").element.open).toBe(false);
  expect(ui.find(".frame").exists()).toBe(false);
  expect(ui.emitted("choose")).toBeUndefined();
  ui.unmount();
});
it("opens on one checked subtitle, enlarges the same frames and returns only ordered positions", async () => {
  const ui = render();
  ui.vm.open({ startMs: 0, endMs: 12000, normalizedText: "A command runs." });
  await flushPromises();
  expect(read).toHaveBeenCalledWith("course", 3, expect.anything(), 0, 12000);
  expect(ui.get("blockquote").text()).toContain("A command runs.");
  await ui.get(".size").trigger("click");
  expect(ui.get(".grid").classes()).toContain("large");
  expect(read).toHaveBeenCalledOnce();
  await ui.get(".frame").trigger("click");
  await ui.get(".back").trigger("click");
  await flushPromises();
  expect(ui.find("blockquote").exists()).toBe(false);
  expect(read).toHaveBeenLastCalledWith("course", 3, expect.anything(), undefined, undefined);
  await ui.get(".accept").trigger("click");
  expect(ui.emitted("choose")).toEqual([[[0, 2000]]]);
  ui.unmount();
});

it("discards a cited interval on cancellation and will not open it when disabled", async () => {
  const ui = render();
  const passage = { startMs: 0, endMs: 12000, normalizedText: "Earlier caption" };
  ui.vm.open(passage);
  await flushPromises();
  await ui.get(".exit").trigger("click");
  await ui.get(".picker-launch").trigger("click");
  await flushPromises();
  expect(ui.find("blockquote").exists()).toBe(false);
  expect(ui.find(".back").exists()).toBe(false);
  await ui.setProps({ disabled: true });
  ui.vm.open(passage);
  expect(read).toHaveBeenCalledTimes(2);
  expect(ui.emitted("choose")).toBeUndefined();
  ui.unmount();
});
it("does not reuse previews across learners and shares an overview for the current learner only", async () => {
  const owner = ref(9);
  const ui = mount(defineComponent({
    setup() { return { strip: provideStrip(ref("task"), owner, ref(3)) }; }, template: "<div/>",
  }));
  const first = ui.vm.strip.load();
  expect(ui.vm.strip.load()).toBe(first);
  await first;
  expect(read).toHaveBeenCalledTimes(1);
  owner.value = 10;
  expect(read.mock.calls[0]![2].aborted).toBe(true);
  await ui.vm.strip.load();
  expect(read).toHaveBeenCalledTimes(2);
  ui.unmount();
});
it("a permission error emits a recheck and never attaches a failed thumbnail", async () => {
  read.mockRejectedValueOnce({ response: { status: 403 } });
  const ui = render();
  await ui.get(".picker-launch").trigger("click"); await flushPromises();
  expect(ui.emitted("accessFailure")).toHaveLength(1);
  expect(ui.find(".frame").exists()).toBe(false);
  expect(ui.emitted("choose")).toBeUndefined();
  ui.unmount();
});
