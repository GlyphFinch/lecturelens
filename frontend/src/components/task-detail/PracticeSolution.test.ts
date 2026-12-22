import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, it, vi } from "vitest";
import { fetchScopeEvidence } from "../../api/learningScope";
import { getEvidenceIndexStatus } from "../../api/qa";
import type { StudyArtifact } from "../../api/study";
import PracticeSolution from "./PracticeSolution.vue";

vi.mock("../../api/qa", () => ({ getEvidenceIndexStatus: vi.fn() }));
vi.mock("../../api/learningScope", async importOriginal => ({
  ...await importOriginal<typeof import("../../api/learningScope")>(), fetchScopeEvidence: vi.fn(),
}));

const first = { evidence_id: "a", source_type: "SUBTITLE", start_ms: 2400, end_ms: 3500, text: "First." };
const second = { ...first, evidence_id: "b", start_ms: 5300, end_ms: 8500, text: "Second." };
const artifact: StudyArtifact = {
  artifact_id: "artifact", title: "Test", explanation: "", evidence_ids: ["a", "b"], revision: 8,
  mode: "mock", questions: [], source_labels: { b: "s3", a: "s1" }, citations: [second, first],
};
function open(steps: string[], data = artifact) {
  return mount(PracticeSolution, { props: { taskId: "course", sourceRevision: 8, artifact: data,
    answer: { question: "Why?", evidence_ids: ["a", "b"], solution_evidence_ids: ["a", "b"], answer_points: steps } } });
}
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(fetchScopeEvidence).mockResolvedValue({ learningScopeVersion: 1, revision: 8, stale: false, nextCursor: null,
    items: [{ evidenceId: "a", sourceType: "SUBTITLE", startMs: 2400, endMs: 3500,
      normalizedText: "Verified original.", revision: 8, retrievable: true }] });
  vi.mocked(getEvidenceIndexStatus).mockResolvedValue({ revision: 8, status: "READY" } as never);
});
it("uses the session course version even when the published solution has a different revision", async () => {
  const panel = open(["Check (s1)."], { ...artifact, revision: 23 });
  await panel.get(".quick-replay").trigger("click");
  await flushPromises();
  expect(fetchScopeEvidence).toHaveBeenCalledWith("course", "", 8, ["a"]);
  expect(panel.emitted("seek")).toEqual([[2400, { evidenceId: "a", revision: 8 }]]);
});

it("maps terminal references by the published labels, preserving punctuation and deduplicating times", async () => {
  const panel = open(["先比较两侧（s1、s3、s1）。", "Then stop [s3]."]);
  expect(panel.findAll(".step-body").map(el => el.text())).toEqual(["先比较两侧。", "Then stop."]);
  expect(panel.findAll(".citation").map(el => el.text())).toEqual(["00:02", "00:05", "00:05"]);
  expect(fetchScopeEvidence).not.toHaveBeenCalled();
  await panel.get(".citation").trigger("click");
  await flushPromises();
  expect(panel.get(".course-source").text()).toContain("Verified original.");
  expect(panel.emitted("seek")).toBeUndefined();
  await panel.get(".quick-replay").trigger("click");
  await flushPromises();
  expect(panel.emitted("seek")).toEqual([[2400, { evidenceId: "a", revision: 8 }]]);
});
it("leaves code, unknown and ambiguous references as ordinary text", () => {
  const text = ["Consider f(s1)", "return x[s3]", "Look up s1", "Check（s1、s2）。", "Same (s1) as before.", "Print [s1+x]."];
  const panel = open(text);
  expect(panel.findAll(".step-body").map(el => el.text())).toEqual(text);
  expect(panel.find(".citation").exists()).toBe(false);
  expect(open(["Sample (s1)"], { ...artifact, source_labels: { a: "s1", b: "s1" } })
    .find(".citation").exists()).toBe(false);
});
it("does not turn unsupported labels into citations or replay an older revision", async () => {
  const panel = open(["Check (s1, s3)."]);
  await panel.setProps({ answer: { question: "Why?", evidence_ids: ["a", "b"], solution_evidence_ids: ["a"],
    answer_points: ["Check (s1, s3).", "Here (s1)."] } });
  expect(panel.findAll(".citation")).toHaveLength(1);
  vi.mocked(getEvidenceIndexStatus).mockResolvedValue({ revision: 9, status: "READY" } as never);
  await panel.get(".quick-replay").trigger("click");
  await flushPromises();
  expect(panel.get(".course-source").text()).toContain("出处暂不可用");
  expect(panel.emitted("seek")).toBeUndefined();
});

const worked = {
  question: "Why?", evidence_ids: ["a", "b"], solution_evidence_ids: ["a", "b"],
  rubric: "Original method", principle_evidence_ids: ["a"],
  answer_points: ["Second rule", "New conclusion (s1)."], step_evidence_ids: [["b"], []],
};

it("keeps principle, step and deductions distinct, with no request before disclosure", async () => {
  const panel = open([]);
  await panel.setProps({ answer: worked });
  expect(panel.findAll(".step-kind").map(n => n.text())).toEqual(["用到的课程方法", "本题推导"]);
  expect(panel.findAll(".step-body").map(n => n.text())).toEqual(worked.answer_points);
  expect(panel.get(".solution-intro .citation").text()).toBe("00:02");
  expect(panel.get("li .citation").text()).toBe("00:05");
  expect(panel.find("li:last-child .citation").exists()).toBe(false);
  expect(fetchScopeEvidence).not.toHaveBeenCalled();
  await panel.get(".solution-intro .citation").trigger("click");
  await flushPromises();
  expect(panel.get(".solution-intro .course-source").text()).toContain("Verified original.");
  expect(panel.emitted("seek")).toBeUndefined();
  await panel.get(".solution-intro .quick-replay").trigger("click");
  await flushPromises();
  expect(panel.emitted("seek")).toEqual([[2400, { evidenceId: "a", revision: 8 }]]);
  await panel.get("li .quick-replay").trigger("click");
  await flushPromises();
  expect(fetchScopeEvidence).toHaveBeenLastCalledWith("course", "", 8, ["b"]);
  expect(panel.emitted("seek")).toHaveLength(1);
});

it("highlights the verified rule in the fresh source only, leaving the step citation unmodified", async () => {
  const panel = open([], { ...artifact, citations: [{ ...first, text: "Verified original." }, second] });
  await panel.setProps({ answer: { ...worked, step_evidence_ids: [["a"], []],
    method_excerpt: { evidence_id: "a", quote: "original" } } });
  expect(panel.get(".method-ref").text()).toContain("关键原句");
  expect(panel.text()).not.toContain("Verified original.");
  await panel.get(".solution-intro .citation").trigger("click");
  await flushPromises();
  expect(panel.get(".course-source mark").text()).toBe("original");
  await panel.get("li .citation").trigger("click");
  await flushPromises();
  expect(panel.get("li .course-source").text()).toContain("Verified original.");
  expect(panel.find("mark").exists()).toBe(false);
  await panel.setProps({ answer: { ...worked, method_excerpt: { evidence_id: "a", quote: "invented" } } });
  expect(panel.text()).not.toContain("关键原句");
  expect(panel.text()).not.toContain("invented");
});

it("rechecks the phrase for this step against the original without reusing it on another step", async () => {
  const panel = open([], { ...artifact, citations: [{ ...first, text: "Verified original." }, second] });
  const answer = { ...worked, step_evidence_ids: [["a"], []] };
  const phrase = { evidence_id: "a", quote: "Verified" };
  for (const [step_excerpts, expected] of [
    [[[phrase], []], "Verified"],
    [[[{ ...phrase, evidence_id: "b" }], []], null],
    [[[phrase]], null],
    [[[{ ...phrase, quote: "invented" }], []], null],
  ] as [{ evidence_id: string; quote: string }[][], string | null][]) {
    await panel.setProps({ answer: { ...answer, step_excerpts } });
    await panel.get("li .citation").trigger("click");
    await flushPromises();
    expect(panel.get("li .course-source").text()).toContain("Verified original.");
    expect(panel.findAll("li .course-source mark").map(el => el.text())).toEqual(expected ? [expected] : []);
    expect(panel.text()).not.toContain("invented");
    expect(panel.find("li:last-child .citation").exists()).toBe(false);
  }
});

it("keeps malformed or out-of-scope step references inert without interpreting prose", async () => {
  const panel = open([]);
  for (const answer of [
    { ...worked, step_evidence_ids: [["a"]] },
    { ...worked, step_evidence_ids: [["a", "unknown"], []] },
    { ...worked, solution_evidence_ids: ["a"] },
    { ...worked, evidence_ids: ["a"] },
  ]) {
    await panel.setProps({ answer });
    expect(panel.get("li .step-kind").text()).toMatch(/引用不完整/);
    expect(panel.find("li .citation").exists()).toBe(false);
    expect(panel.get("li:last-child .step-body").text()).toBe("New conclusion (s1).");
  }
  expect(fetchScopeEvidence).not.toHaveBeenCalled();
});

it("reads only adjacent verified cues within the chosen solution step in video order", async () => {
  const bridge = { ...first, evidence_id: "middle", start_ms: first.end_ms, end_ms: second.start_ms };
  const far = { ...second, evidence_id: "far", start_ms: 9900, end_ms: 10000 };
  const citations = [second, bridge, first, far];
  const ids = citations.map(row => row.evidence_id);
  const panel = open([], { ...artifact, citations, evidence_ids: ids });
  await panel.setProps({ answer: {
    ...worked, principle_evidence_ids: ids, evidence_ids: ids, solution_evidence_ids: ids,
    step_evidence_ids: [["a", "b"], ["b", "middle"]],
  } });
  vi.mocked(fetchScopeEvidence).mockImplementation(async (_id, _cursor, _revision, keys) => ({
    revision: 8, learningScopeVersion: 1, stale: false, nextCursor: null,
    items: citations.filter(c => keys?.includes(c.evidence_id)).map(c => ({
      evidenceId: c.evidence_id, sourceType: "SUBTITLE" as const, startMs: c.start_ms,
      endMs: c.end_ms, normalizedText: c.evidence_id, revision: 8, retrievable: true,
    })),
  }));
  await panel.get(".solution-intro .citation").trigger("click");
  await flushPromises();
  await panel.get("nav button:last-child").trigger("click");
  await flushPromises();
  expect(fetchScopeEvidence).toHaveBeenLastCalledWith("course", "", 8, ["a", "middle", "b"], expect.any(AbortSignal));
  expect(panel.get(".course-source__excerpt").text()).toContain("middle");
  await panel.get("li .citation").trigger("click");
  await flushPromises();
  expect(panel.find("nav").exists()).toBe(false);
  await panel.get("li:last-child .citation").trigger("click");
  await flushPromises();
  await panel.get("nav button").trigger("click");
  await flushPromises();
  expect(panel.get(".course-source__excerpt").text()).toBe("middle");
  expect(panel.emitted("seek")).toBeUndefined();
});
