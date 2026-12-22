import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, it, vi } from "vitest";
import { modelCommand, type ModelBinding, type ModelCatalog } from "../../api/models";
import TutorModelSetup from "./TutorModelSetup.vue";

vi.mock("../../api/models", () => ({ modelCommand: vi.fn(), modelError: (_: unknown, text: string) => text }));
const call = vi.mocked(modelCommand);
const existing = { name: "Saved", connection_id: "picked", enabled: true, version: 1,
  has_key: true, base_url: "https://api.deepseek.com", model_ids: ["deepseek-flash"], checks: {} };
const personal = { connection_id: "picked", model: "deepseek-flash" };
function catalog(saved = false, review: ModelBinding = {}): ModelCatalog {
  return { connections: saved ? [existing] : [], bindings: { review, decision: {} },
    environment: { available: false, mode: "real", model: "" } };
}
async function render() {
  const w = mount(TutorModelSetup, { global: { stubs: { teleport: true, RouterLink: true } } });
  const dialog = w.get("dialog").element;
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; };
  expect(call).not.toHaveBeenCalled();
  await w.get("button").trigger("click");
  await flushPromises();
  return w;
}
beforeEach(() => vi.resetAllMocks());

it("adds one encrypted connection and selects both roles without probing a model", async () => {
  call.mockResolvedValueOnce(catalog()).mockResolvedValueOnce({ connection_id: "picked" })
    .mockResolvedValueOnce(catalog(true)).mockResolvedValueOnce({ saved: true });
  const w = await render();
  expect(w.get("button[type=submit]").attributes("disabled")).toBeDefined();
  await w.get("input").setValue(" synthetic-only ");
  await w.get("form").trigger("submit"); await flushPromises();
  const writes = call.mock.calls.map(([req]) => req);
  expect(writes.map(v => v.operation)).toEqual(["LIST", "SAVE", "LIST", "ROUTE"]);
  expect(writes[1]!.connection).toMatchObject({ base_url: existing.base_url, model_ids: existing.model_ids, api_key: "synthetic-only" });
  expect(writes[3]!.bindings).toEqual({ decision: personal, review: personal });
  expect(w.emitted("configured")).toHaveLength(1);
  expect(w.find("input").exists()).toBe(false);
  w.unmount();
});

it("keeps the learner's prior review connection", async () => {
  const review = { connection_id: "private-review", model: "review" };
  call.mockResolvedValueOnce(catalog(true, review)).mockResolvedValueOnce(catalog(true, review)).mockResolvedValueOnce({ saved: true });
  const w = await render();
  expect(w.find("input").exists()).toBe(false);
  await w.get("form").trigger("submit"); await flushPromises();
  expect(call.mock.calls.at(-1)![0]).toEqual({ operation: "ROUTE", bindings: { decision: personal, review } });
  w.unmount();
});

it("stops before routing when another tab changed its decision", async () => {
  call.mockResolvedValueOnce(catalog(true)).mockResolvedValueOnce({ ...catalog(true), bindings: { decision: personal, review: {} } });
  const w = await render();
  await w.get("form").trigger("submit"); await flushPromises();
  expect(w.text()).toContain("已变更");
  expect(call).toHaveBeenCalledTimes(2);
  w.unmount();
});

it("clears the key and stops on an uncertain save", async () => {
  call.mockResolvedValueOnce(catalog()).mockRejectedValueOnce(new Error("simulated network loss"));
  const w = await render();
  await w.get("input").setValue("synthetic");
  await w.get("form").trigger("submit"); await flushPromises();
  await w.get("form").trigger("submit"); await flushPromises();
  expect(w.find("input").exists()).toBe(false);
  expect(w.get("[role=alert]").text()).toContain("核对");
  expect(call).toHaveBeenCalledTimes(2);
  w.unmount();
});
