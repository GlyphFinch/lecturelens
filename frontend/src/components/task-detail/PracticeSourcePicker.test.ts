import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, it, vi } from "vitest";
import { fetchScopeEvidence, MAX_SCOPE_SEGMENTS, type LearningScope } from "../../api/learningScope";
import { studyBetween, studyPassage, type PracticeRequest } from "../../api/study";
import PracticeSourcePicker from "./PracticeSourcePicker.vue";

vi.mock("../../api/study", () => ({ studyBetween: vi.fn(), studyPassage: vi.fn() }));
vi.mock("../../api/learningScope", async importOriginal => ({
  ...await importOriginal<typeof import("../../api/learningScope")>(), fetchScopeEvidence: vi.fn(),
}));

const source = { evidence_id: "a", start_ms: 1200, end_ms: 2000, text: "One original." };
const after = { evidence_id: "b", start_ms: 2100, end_ms: 3000, text: "An optional neighbor." };
const request: PracticeRequest = { taskId: "course", revision: 8, question: "Why here?", sources: [source] };
const scope: LearningScope = { version: 1, revision: 8, kind: "course", policy: "strict", evidence_ids: [] };
function open(extra = {}) {
  return mount(PracticeSourcePicker, { props: { taskId: request.taskId, revision: request.revision, scope,
    request, disabled: false, stale: false, modelValue: ["a"], ...extra } });
}
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(studyPassage).mockResolvedValue({ revision: 8, sources: [source, after] });
});

it("loads a neighbor only on request and sends no implicit selection", async () => {
  const picker = open({ request: { ...request, sources: [source, source] } });
  expect(picker.findAll(".source-line")).toHaveLength(1);
  expect(studyPassage).not.toHaveBeenCalled();
  await picker.get("button[aria-label]").trigger("click");
  await flushPromises();
  expect(studyPassage).toHaveBeenCalledExactlyOnceWith("course", 1200, 2000);
  expect(picker.emitted("update:modelValue")).toBeUndefined();
  await picker.get('input[value="b"]').setValue(true);
  expect(picker.emitted("update:modelValue")).toEqual([[["a", "b"]]]);
  await picker.get(".line-actions button").trigger("click");
  expect(picker.emitted("seek")).toEqual([[1200, { evidenceId: "a", revision: 8 }]]);
});

it.each([
  { revision: 9, sources: [source, after] },
  { revision: 8, sources: [{ ...source, evidence_id: "different" }, after] },
  { revision: 8, sources: [source, { ...source, evidence_id: "ambiguous" }, after] },
  { revision: 8, sources: [{ ...source, start_ms: 1250 }, after] },
])("rejects changed or ambiguous sources without selecting a substitute", async stale => {
  vi.mocked(studyPassage).mockResolvedValue(stale);
  const picker = open();
  await picker.get("button[aria-label]").trigger("click");
  await flushPromises();
  expect(picker.emitted("stale")).toHaveLength(1);
  expect(picker.text()).not.toContain(after.text);
  expect(picker.emitted("update:modelValue")).toBeUndefined();
});

it("does not offer a neighbor outside the shared manual selection", async () => {
  const picker = open({ scope: { ...scope, kind: "segments", evidence_ids: ["a"] } });
  await picker.get("button[aria-label]").trigger("click");
  await flushPromises();
  expect(picker.text()).not.toContain(after.text);
  expect(picker.get("[role=status]").text()).toContain("没有更多相邻原文");
});

it("discards a late response after a scope change", async () => {
  let resolve!: (value: Awaited<ReturnType<typeof studyPassage>>) => void;
  vi.mocked(studyPassage).mockImplementation(() => new Promise(done => { resolve = done; }));
  const picker = open();
  await picker.get("button[aria-label]").trigger("click");
  await picker.setProps({ scope: { ...scope, revision: 9 }, stale: true });
  resolve({ revision: 8, sources: [source, after] });
  await flushPromises();
  expect(picker.text()).not.toContain(after.text);
  expect(picker.emitted("update:modelValue")).toBeUndefined();
});

it("keeps previous choices on a failed read and limits only additions at capacity", async () => {
  const modelValue = ["a", ...Array.from({ length: MAX_SCOPE_SEGMENTS - 1 }, (_, i) => String(i))];
  vi.mocked(studyPassage).mockRejectedValueOnce(new Error("offline"));
  const picker = open({ modelValue });
  await picker.get("button[aria-label]").trigger("click");
  await flushPromises();
  expect(picker.get("[role=alert]").text()).toContain("已保留你的选择");
  await picker.get("button[aria-label]").trigger("click");
  await flushPromises();
  expect(picker.get('input[value="b"]').attributes("disabled")).toBeDefined();
  expect(picker.get('input[value="a"]').attributes("disabled")).toBeUndefined();
  expect(picker.emitted("update:modelValue")).toBeUndefined();
});

it("only fetches saved IDs on disclosure, page by page, with the same revision", async () => {
  const page = { learningScopeVersion: 1, revision: 8, stale: false };
  const item = { evidenceId: "a", revision: 8, retrievable: true, sourceType: "SUBTITLE",
    startMs: source.start_ms, endMs: source.end_ms, normalizedText: source.text };
  vi.mocked(fetchScopeEvidence)
    .mockResolvedValueOnce({ ...page, nextCursor: "next", items: [{ ...item, evidenceId: "other", normalizedText: "unselected" }] })
    .mockResolvedValueOnce({ ...page, nextCursor: null, items: [item] });
  const picker = open({ request: undefined });
  expect(fetchScopeEvidence).not.toHaveBeenCalled();
  const details = picker.get("details");
  (details.element as HTMLDetailsElement).open = true;
  await details.trigger("toggle");
  await flushPromises();
  expect(fetchScopeEvidence).toHaveBeenCalledExactlyOnceWith("course", "", 8, ["a"]);
  expect(picker.text()).not.toContain("unselected");
  await picker.get(".passage > button").trigger("click");
  await flushPromises();
  expect(fetchScopeEvidence).toHaveBeenLastCalledWith("course", "next", 8);
  expect(picker.text()).toContain(source.text);
  expect(picker.emitted("update:modelValue")).toBeUndefined();
});

const end = { evidence_id: "z", start_ms: 6000, end_ms: 7000, text: "A result." };
const omitted = { revision: 8, left: "a", right: "z", total: 1, sources: [after] };
const gapped = { request: { ...request, sources: [end,source] }, modelValue: ["z","a"] };
it("shows gaps in time and requires a separate learner choice to include any intervening speech", async () => {
  vi.mocked(studyBetween).mockResolvedValueOnce(omitted);
  const picker = open(gapped);
  expect(picker.get("summary").text()).toContain("时间不连续");
  expect(studyBetween).not.toHaveBeenCalled();
  await picker.get(".gap-row button").trigger("click");
  await flushPromises();
  expect(studyBetween).toHaveBeenCalledExactlyOnceWith("course", 8, "a", "z");
  expect(picker.findAll(".source-text").map(e => e.text())).toEqual([source.text, after.text, end.text]);
  expect(picker.find(".gap-row").exists()).toBe(false);
  expect(picker.emitted("update:modelValue")).toBeUndefined();
  await picker.get(".gap-notice button").trigger("click");
  expect(picker.emitted("update:modelValue")).toEqual([[["z", "a", "b"]]]);
});
it.each([
  { ...omitted, revision: 1 }, { ...omitted, right: "different" }, { ...omitted, left: "different" },
  { ...omitted, total: 2 }, { ...omitted, sources: [{ ...after, start_ms: 9000, end_ms: 10000 }] },
])("does not expose a mismatched interval", async data => {
  vi.mocked(studyBetween).mockResolvedValueOnce(data);
  const picker = open(gapped);
  await picker.get(".gap-row button").trigger("click");
  await flushPromises();
  expect(picker.emitted("stale")).toHaveLength(1);
  expect(picker.text()).not.toContain(after.text);
  expect(picker.emitted("update:modelValue")).toBeUndefined();
});
it("ignores a late response when the learner restricts the selection", async () => {
  let resolve!: (r: typeof omitted) => void;
  vi.mocked(studyBetween).mockReturnValueOnce(new Promise(r => { resolve = r; }));
  const picker = open(gapped);
  await picker.get(".gap-row button").trigger("click");
  await picker.setProps({ scope: { ...scope, kind: "segments", evidence_ids: ["a","z"] } });
  resolve(omitted);
  await flushPromises();
  expect(picker.find(".gap-row").exists()).toBe(false);
  expect(picker.text()).not.toContain(after.text);
  expect(picker.emitted("update:modelValue")).toBeUndefined();
});

const transcript = [source, after, end].map((r, segmentIndex) => ({
  startMillis: r.start_ms, endMillis: r.end_ms, sourceText: r.text, segmentIndex, language: "en",
}));
const searchProps = { transcript, goal: "练习 Neighbor" };
async function search(picker: ReturnType<typeof open>) {
  await picker.get(".finder button").trigger("click");
  expect(picker.get(".finder").text()).toContain(after.text);
  expect(studyPassage).not.toHaveBeenCalled();
  await picker.get(".finder > button").trigger("click");
  await flushPromises();
}
it("resolves a keyword in the reader and replaces even a full selection only on explicit action", async () => {
  vi.mocked(studyPassage).mockResolvedValueOnce({ revision: 8, sources: [source] })
    .mockResolvedValueOnce({ revision: 8, sources: [end] });
  vi.mocked(studyBetween).mockResolvedValueOnce(omitted);
  const other = Array.from({ length: MAX_SCOPE_SEGMENTS - 1 }, (_, i) => ({
    evidence_id: "extra-" + i, start_ms: 9000 + i, end_ms: 9001 + i, text: "Other",
  }));
  const sources = [source, ...other];
  const picker = open({ ...searchProps, request: { ...request, sources }, modelValue: sources.map(s => s.evidence_id) });
  await search(picker);
  expect(studyBetween).toHaveBeenCalledExactlyOnceWith("course", 8, "a", "z");
  expect(picker.emitted("update:modelValue")).toBeUndefined();
  expect(picker.get(".gap-notice button").text()).toContain("换用这 3 段");
  await picker.get(".gap-notice button").trigger("click");
  expect(picker.emitted("update:modelValue")).toEqual([[["a", "b", "z"]]]);
  await picker.setProps({ modelValue: ["a", "b", "z"] });
  const details = picker.get("details").element as HTMLDetailsElement;
  details.open = true;
  await picker.get(".gap-notice button").trigger("click");
  expect(details.open).toBe(false);
  expect(picker.emitted("update:modelValue")).toHaveLength(1);
});
it("does not substitute changed middle timestamps or expose proposed IDs", async () => {
  vi.mocked(studyPassage).mockResolvedValueOnce({ revision: 8, sources: [source] })
    .mockResolvedValueOnce({ revision: 8, sources: [end] });
  vi.mocked(studyBetween).mockResolvedValueOnce({ ...omitted, sources: [{ ...after, start_ms: 2150 }] });
  const picker = open(searchProps);
  await search(picker);
  expect(picker.emitted("stale")).toHaveLength(1);
  expect(picker.find('input[value="b"]').exists()).toBe(false);
  expect(picker.emitted("update:modelValue")).toBeUndefined();
});
it("keeps the subtitle anchor and offers no replacement", async () => {
  vi.mocked(studyPassage).mockResolvedValueOnce({ revision: 8, sources: [source] })
    .mockResolvedValueOnce({ revision: 8, sources: [end] });
  vi.mocked(studyBetween).mockResolvedValueOnce(omitted);
  const picker = open({ ...searchProps, request: { ...request, origin: "subtitle", anchorMs: 1200, anchorId: "a" } });
  await search(picker);
  expect(picker.get(".gap-notice").text()).not.toContain("换用");
  expect(picker.get('input[value="a"]').attributes("disabled")).toBeDefined();
});
it("cancels lookup when the shared selection narrows", async () => {
  let resolve!: (page: Awaited<ReturnType<typeof studyPassage>>) => void;
  vi.mocked(studyPassage).mockReturnValueOnce(new Promise(done => { resolve = done; }));
  const picker = open(searchProps);
  await search(picker);
  await picker.setProps({ scope: { ...scope, kind: "segments", evidence_ids: ["a"] } });
  resolve({ revision: 8, sources: [source] });
  await flushPromises();
  expect(studyPassage).toHaveBeenCalledTimes(1);
  expect(picker.find(".finder").exists()).toBe(false);
  expect(picker.text()).not.toContain(after.text);
  expect(studyBetween).not.toHaveBeenCalled();
});

it("jumps directly to a later occurrence without contacting the gateway or changing a selection", async () => {
  const picker = open(searchProps);
  await picker.get(".finder input").setValue("a");
  const matches = picker.findAll(".finder option");
  expect(matches.length).toBe(3);
  await picker.get(".finder select").setValue("2");
  expect(picker.get(".finder p").text()).toBe(end.text);
  await picker.get(".finder input").setValue("optional");
  expect(picker.get(".finder p").text()).toBe(after.text);
  expect(picker.find(".finder select").exists()).toBe(false);
  expect(studyPassage).not.toHaveBeenCalled();
  expect(picker.emitted("update:modelValue")).toBeUndefined();
});

it("groups only adjacent original citations and preserves explicit choices and scope", async () => {
  const extra = Array.from({ length: MAX_SCOPE_SEGMENTS }, (_, i) => ({
    ...end, evidence_id: "extra-" + i, start_ms: 9000 + i, end_ms: 9001 + i,
  }));
  const picker = open({ transcript, request: { ...request, sources: [after, source, ...extra] }, modelValue: ["extra-0"] });
  const run = () => picker.get(".source-runs button");
  expect(run().text()).toContain("2 段");
  await run().trigger("click");
  expect(picker.emitted("update:modelValue")).toEqual([[["extra-0", "a", "b"]]]);
  await picker.setProps({ modelValue: ["a", "b", "extra-0"] });
  await run().trigger("click");
  expect(picker.emitted("update:modelValue")?.at(-1)).toEqual([["extra-0"]]);
  await picker.setProps({ modelValue: extra.slice(1).map(line => line.evidence_id) });
  expect(run().attributes("disabled")).toBeDefined();
  await picker.setProps({ transcript: [transcript[0]!, transcript[2]!, transcript[1]!] });
  expect(picker.find(".source-runs").exists()).toBe(false);
  await picker.setProps({ transcript: [transcript[0]!, ...transcript] });
  expect(picker.find(".source-runs").exists()).toBe(false);
  await picker.setProps({ transcript, scope: { ...scope, kind: "segments", evidence_ids: ["a"] } });
  expect(picker.find(".source-runs").exists()).toBe(false);
  await picker.setProps({ scope, stale: true });
  expect(picker.find(".source-runs").exists()).toBe(false);
});
