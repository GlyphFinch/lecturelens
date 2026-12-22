import { DOMWrapper, flushPromises, mount } from "@vue/test-utils";
import { afterEach, expect, it, vi } from "vitest";
import { questionHistory, type TutorQuestion } from "../../api/tutor";
import QuestionHistory from "./QuestionHistory.vue";

vi.mock("../../api/tutor", () => ({ questionHistory: vi.fn() }));
const recent: TutorQuestion = { session_id: "s", turn_id: "b", ordinal: 2, status: "completed",
  learner_text: "Which variable?", created_at: "2026-01-02T13:44:10Z" };
const older = { ...recent, turn_id: "a", ordinal: 1, learner_text: "<img src=x>" };
const empty = { revision: 0, questions: [], next_before: null };

function create() {
  const component = mount(QuestionHistory, { attachTo: document.body, props: { taskId: "a", revision: 0, disabled: false } });
  const w = new DOMWrapper(document.body);
  const node = w.get("dialog").element;
  node.showModal = () => { node.open = true; };
  node.close = () => { node.open = false; };
  return { w, component };
}
afterEach(() => vi.resetAllMocks());

it("keeps the old page on a transient error and returns the exact selected follow-up", async () => {
  const read = vi.mocked(questionHistory)
    .mockResolvedValueOnce({ ...empty, questions: [recent], next_before: "b" })
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce({ ...empty, questions: [older] });
  const { w, component } = create();
  expect(read).not.toHaveBeenCalled();
  await w.get(".history-trigger").trigger("click");
  await flushPromises();
  await w.get(".more").trigger("click");
  await flushPromises();
  expect(w.get("li").text()).toContain("第 2 问");
  await w.get("[role=alert] button").trigger("click");
  await flushPromises();
  expect(read.mock.calls.map(call => call[3])).toEqual([null, "b", "b"]);
  expect(w.findAll("li")).toHaveLength(2);
  expect(w.find("img").exists()).toBe(false);
  await w.get("li button").trigger("click");
  expect(component.emitted("choose")).toEqual([[recent]]);
  expect(w.text()).not.toContain(recent.learner_text);
  component.unmount();
});

it("ignores delayed results on a new search, close or course switch", async () => {
  const read = vi.mocked(questionHistory);
  let resolve!: (page: Awaited<ReturnType<typeof questionHistory>>) => void;
  read.mockImplementationOnce(() => new Promise(done => { resolve = done; }))
    .mockResolvedValueOnce({ ...empty, questions: [older] });
  const { w, component } = create();
  await w.get(".history-trigger").trigger("click");
  await w.get("input").setValue("  img  ");
  await w.get("form").trigger("submit");
  resolve({ ...empty, questions: [recent] });
  await flushPromises();
  expect(read.mock.calls[0]![4].aborted).toBe(true);
  expect(read.mock.calls[1]![2]).toBe("img");
  expect(w.findAll("li")).toHaveLength(1);
  expect(w.get("li").text()).toContain(older.learner_text);
  await component.setProps({ taskId: "b" });
  expect(w.get("dialog").element.open).toBe(false);
  expect(w.text()).not.toContain(older.learner_text);
  expect(w.get("input").element.value).toBe("");
  component.unmount();
});

it.each([401, 403, 404, 409, 200])("clears the entire list across lost access or revision drift (%i)", async code => {
  const read = vi.mocked(questionHistory).mockResolvedValueOnce({ ...empty, questions: [recent], next_before: "b" });
  if (code === 200) read.mockResolvedValueOnce({ ...empty, questions: [older], revision: 1 });
  else read.mockRejectedValueOnce({ response: { status: code } });
  const { w, component } = create();
  await w.get(".history-trigger").trigger("click");
  await flushPromises();
  await w.get(".more").trigger("click");
  await flushPromises();
  expect(w.findAll("li")).toHaveLength(0);
  expect(w.get("dialog").element.open).toBe(false);
  expect(component.emitted("accessFailure")).toHaveLength(1);
  component.unmount();
});
