import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, it, vi } from "vitest";
import { askCourseQa } from "../../api/qa";
import type { CourseQaResponse } from "../../types/qa";
import PassageSummary from "./PassageSummary.vue";

vi.mock("../../api/qa", () => ({ askCourseQa: vi.fn() }));
const props = { userId: 41, taskId: "task", demo: false, revision: 7, anchorId: "b", sources: [
  { evidence_id: "a", start_ms: 0, end_ms: 1000, text: "Start" },
  { evidence_id: "b", start_ms: 1000, end_ms: 2000, text: "Comparison" },
] };
const response: CourseQaResponse = {
  recordId: "q", usage: null, answer: "已验证的摘要",
  learning_scope: { version: 1, kind: "segments", policy: "strict", revision: 7, evidence_ids: ["b"] },
  evidence: [{ sourceType: "SUBTITLE", sourceId: "line", startTimeMillis: 1000, endTimeMillis: 2000,
    timeText: "00:01", snippet: "Comparison", translatedSnippet: "", confidence: null, evidenceId: "b", revision: 7 }],
};
beforeEach(() => { sessionStorage.clear(); vi.resetAllMocks(); });

it("only sends after selection, checks evidence and reuses the result for this account, revision and scope", async () => {
  vi.mocked(askCourseQa).mockResolvedValue(response);
  const panel = mount(PassageSummary, { props });
  expect(askCourseQa).not.toHaveBeenCalled();
  expect(panel.get("input[value=b]").attributes("disabled")).toBeDefined();
  await panel.get(".generate").trigger("click"); await flushPromises();
  expect(askCourseQa).toHaveBeenCalledWith("task", expect.objectContaining({ learning_scope: response.learning_scope }));
  expect(panel.text()).toContain(response.answer);
  panel.unmount();
  const restored = mount(PassageSummary, { props });
  expect(restored.text()).toContain(response.answer);
  await restored.get(".edit").trigger("click");
  await restored.get("input[value=a]").setValue(true);
  expect(restored.text()).not.toContain(response.answer);
  await restored.get("input[value=a]").setValue(false);
  await restored.setProps({ userId: 42 });
  expect(restored.text()).not.toContain(response.answer);
  await restored.setProps({ userId: 41, revision: 8 });
  expect(restored.text()).not.toContain(response.answer);
  expect(askCourseQa).toHaveBeenCalledTimes(1);
  restored.unmount();
});

it("does not publish an out-of-scope citation or fall back to the whole course", async () => {
  vi.mocked(askCourseQa).mockResolvedValue({ ...response, evidence: [{ ...response.evidence[0]!, evidenceId: "a" }] });
  const panel = mount(PassageSummary, { props });
  await panel.get(".generate").trigger("click"); await flushPromises();
  expect(panel.text()).not.toContain(response.answer);
  expect(panel.text()).toContain("没有可核对的摘要");
  expect(askCourseQa).toHaveBeenCalledTimes(1);
  panel.unmount();
});

it("offers history after uncertain delivery, including across reload", async () => {
  vi.mocked(askCourseQa).mockRejectedValue(new Error("network"));
  const panel = mount(PassageSummary, { props });
  await panel.get(".generate").trigger("click"); await flushPromises();
  panel.unmount();
  const restored = mount(PassageSummary, { props });
  expect(restored.text()).toContain("查看记录");
  expect(restored.find(".generate").exists()).toBe(false);
  expect(askCourseQa).toHaveBeenCalledTimes(1);
  restored.unmount();
});
