import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, it, vi } from "vitest";
import { getEvidenceIndexStatus } from "../../api/qa";
import { fetchScopeEvidence, type ScopeEvidence } from "../../api/learningScope";
import CourseSourceCard from "./CourseSourceCard.vue";
import CourseSourceLinks from "./CourseSourceLinks.vue";
import { beginSourceReplay, listenToSource } from "./evidenceSeekGuard";

vi.mock("../../api/qa", () => ({ getEvidenceIndexStatus: vi.fn() }));
vi.mock("../../api/learningScope", async importOriginal => ({
  ...await importOriginal<typeof import("../../api/learningScope")>(), fetchScopeEvidence: vi.fn(),
}));
const original = { evidenceId: "line", revision: 2, retrievable: true, startMs: 1000, endMs: 2100,
  sourceType: "SUBTITLE", normalizedText: "A worked example." };
const translation = { ...original, evidenceId: "zh", sourceType: "SUBTITLE_TRANSLATION", normalizedText: "一道例题。" };
const page = (items: ScopeEvidence[], nextCursor: string | null = null) =>
  ({ items, revision: 2, stale: false, learningScopeVersion: 1, nextCursor });
const open = (cited = original, autoReplay = false) => mount(CourseSourceCard, { props: {
  taskId: "task", revision: 2, autoReplay, citation: { evidence_id: cited.evidenceId, source_type: cited.sourceType,
    start_ms: 1000, end_ms: 2100, text: "Unverified client copy." },
} });
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(getEvidenceIndexStatus).mockResolvedValue({ status: "READY", revision: 2 } as never);
});

it.each([[original, translation], [translation, original]])("finds either language across historical gateway pages", async (a, b) => {
  vi.mocked(fetchScopeEvidence).mockResolvedValueOnce(page([a], "more")).mockResolvedValueOnce(page([b]));
  const wrapper = open();
  await flushPromises();
  expect(fetchScopeEvidence).toHaveBeenNthCalledWith(1, "task", "", 2, ["line"]);
  expect(fetchScopeEvidence).toHaveBeenNthCalledWith(2, "task", "more", 2);
  expect(wrapper.get(".course-source__excerpt").text()).toBe(translation.normalizedText);
  expect(wrapper.get("blockquote").text()).toBe(original.normalizedText);
  expect(wrapper.emitted("replay")).toBeUndefined();
});
it("plays the matched original only on click, keeping a translated reference and its boundaries distinct", async () => {
  const play = vi.fn();
  vi.mocked(fetchScopeEvidence).mockResolvedValue(page([original, translation]));
  const wrapper = mount(CourseSourceCard, { props: {
    taskId: "task", revision: 2, citation: { evidence_id: "zh", source_type: "SUBTITLE_TRANSLATION",
      start_ms: 1000, end_ms: 2100, text: "Unverified copy" },
  }, global: { provide: { [listenToSource as symbol]: { available: () => true, play } } } });
  await flushPromises();
  expect(play).not.toHaveBeenCalled();
  await wrapper.findAll("button").find(b => b.text() === "听这段原声")!.trigger("click");
  expect(play).toHaveBeenCalledWith("task", 1000, { evidenceId: "line", revision: 2, listenUntilMs: 2100 });
  expect(wrapper.emitted("replay")).toBeUndefined();
});
it.each(["wrong-end", "superseded", "new-revision", "translation"])("does not start automatic audio for %s", async state => {
  const cited = state === "translation" ? translation : original;
  vi.mocked(fetchScopeEvidence).mockResolvedValue(page([{ ...cited, endMs: state === "wrong-end" ? 2300 : 2100 }]));
  if (state === "new-revision") vi.mocked(getEvidenceIndexStatus).mockResolvedValue({ status: "READY", revision: 3 } as never);
  const w = mount(CourseSourceCard, { props: {
    taskId: "task", revision: 2, autoReplay: "listen", citation: { evidence_id: cited.evidenceId, source_type: cited.sourceType,
      start_ms: 1000, end_ms: 2100, text: "Unverified client copy." },
  }, global: { provide: { [beginSourceReplay as symbol]: () => () => state !== "superseded" } } });
  await flushPromises();
  expect(w.emitted("listen")).toBeUndefined();
  expect(w.emitted("replay")).toBeUndefined();
});
it("can preview from a translation, preserving the original for comparison", async () => {
  vi.mocked(fetchScopeEvidence).mockResolvedValue(page([original, translation]));
  const wrapper = open(translation);
  await flushPromises();
  expect(fetchScopeEvidence).toHaveBeenCalledExactlyOnceWith("task", "", 2, ["zh"]);
  expect(wrapper.get(".course-source__excerpt").text()).toBe(translation.normalizedText);
  expect(wrapper.get("blockquote").text()).toBe(original.normalizedText);
});
it.each([
  [translation, { ...translation, evidenceId: "ambiguous" }],
  [{ ...translation, endMs: 2101 }],
  [{ ...translation, revision: 1 }],
  [{ ...translation, retrievable: false }],
])("shows only verified original when translation cannot be paired", async (...items) => {
  vi.mocked(fetchScopeEvidence).mockResolvedValue(page([original, ...items]));
  const wrapper = open();
  await flushPromises();
  expect(wrapper.get(".course-source__excerpt").text()).toBe(original.normalizedText);
  expect(wrapper.find("details").exists()).toBe(false);
});
it.each([{ ...page([translation]), stale: true }, page([translation], "more")])("does not show a partial source on a stale or looping response", async bad => {
  vi.mocked(fetchScopeEvidence).mockResolvedValueOnce(page([original], "more")).mockResolvedValueOnce(bad);
  const wrapper = open();
  await flushPromises();
  expect(wrapper.text()).toContain("出处暂不可用");
  expect(wrapper.text()).not.toContain(original.normalizedText);
  expect(fetchScopeEvidence).toHaveBeenCalledTimes(2);
});
it("a direct jump rechecks the current revision before seeking and skips an unneeded translated page", async () => {
  vi.mocked(fetchScopeEvidence).mockResolvedValue(page([original], "more"));
  const wrapper = open(original, true);
  await flushPromises();
  expect(getEvidenceIndexStatus).toHaveBeenCalledExactlyOnceWith("task");
  expect(fetchScopeEvidence).toHaveBeenCalledTimes(1);
  expect(wrapper.emitted("replay")).toEqual([[]]);
});

const citation = { evidence_id: "line", source_type: "SUBTITLE", start_ms: 1000, end_ms: 2100, text: "Unverified" };
const linkProps = { taskId: "task", revision: 2, citations: [citation] };
it("keeps a verified source through an equivalent queue refresh, but closes it if its time changes", async () => {
  vi.mocked(fetchScopeEvidence).mockResolvedValue(page([original]));
  const links = mount(CourseSourceLinks, { props: linkProps });
  await links.get(".citation").trigger("click"); await flushPromises();
  await links.setProps({ citations: [{ ...citation }] });
  expect(links.get(".course-source__excerpt").text()).toBe(original.normalizedText);
  expect(fetchScopeEvidence).toHaveBeenCalledTimes(1);
  await links.setProps({ citations: [{ ...citation, end_ms: 3000 }] });
  expect(links.find(".course-source").exists()).toBe(false);
});
it.each([{ revision: -1 }, { citations: [{ ...citation, evidence_id: " " }] },
  { citations: [{ ...citation, start_ms: -10 }] }])("offers no jump without usable provenance", invalid => {
  const links = mount(CourseSourceLinks, { props: { ...linkProps, ...invalid } });
  expect(links.find("button").exists()).toBe(false);
  expect(fetchScopeEvidence).not.toHaveBeenCalled();
});
it("retains the verified text after a newer seek, and accepts a fresh click on the same replay chip", async () => {
  let resolve!: (value: ReturnType<typeof page>) => void;
  vi.mocked(fetchScopeEvidence).mockReturnValueOnce(new Promise(done => { resolve = done; }));
  vi.mocked(fetchScopeEvidence).mockResolvedValue(page([original]));
  let current = 0;
  const links = mount(CourseSourceLinks, { props: linkProps, global: { provide: {
    [beginSourceReplay]: () => { const start = ++current; return () => start === current; },
  } } });
  await links.get(".quick-replay").trigger("click");
  current++;
  resolve(page([original]));
  await flushPromises();
  expect(links.emitted("seek")).toBeUndefined();
  expect(links.get(".course-source__excerpt").text()).toBe(original.normalizedText);
  await links.get(".quick-replay").trigger("click"); await flushPromises();
  expect(links.emitted("seek")).toEqual([[1000, { revision: 2, evidenceId: "line" }]]);
});
it("never replays a late response for a hidden question", async () => {
  let resolve!: (value: ReturnType<typeof page>) => void;
  vi.mocked(fetchScopeEvidence).mockReturnValueOnce(new Promise(done => { resolve = done; }));
  const links = mount(CourseSourceLinks, { props: linkProps });
  await links.get(".quick-replay").trigger("click");
  await links.setProps({ visible: false });
  resolve(page([original]));
  await flushPromises();
  expect(links.emitted("seek")).toBeUndefined();
  expect(getEvidenceIndexStatus).not.toHaveBeenCalled();
});

it("highlights only exact words in the re-authorized transcript", async () => {
  vi.mocked(fetchScopeEvidence).mockResolvedValue(page([original, translation]));
  const wrapper = mount(CourseSourceCard, { props: { taskId: "task", revision: 2,
    citation: { ...citation, quotes: ["worked", "invented detail", "worked example"] } } });
  await flushPromises();
  expect(wrapper.get("blockquote").text()).toBe(original.normalizedText);
  expect(wrapper.findAll("mark").map(part => part.text()).join("")).toBe("worked example");
  expect(wrapper.text()).not.toContain("invented detail");
});

it("verifies a frame separately from transcript paging and releases its local URL", async () => {
  const frames = await import("../../api/tutorFrame");
  const fetch = vi.spyOn(frames, "fetchTutorFrame").mockResolvedValue(new Blob(["image"], { type: "image/jpeg" }));
  const revoke = vi.spyOn(URL,"revokeObjectURL");
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:verified");
  vi.stubGlobal("Image", class { decode = async () => {}; });
  try {
    const w = mount(CourseSourceCard, { props: { taskId: "lecture", revision: 4, canNote: true,
      citation: { evidence_id:"frame", source_type:"FRAME", start_ms:0, end_ms:0, text:"untrusted" } } });
    await flushPromises();
    expect(fetch).toHaveBeenCalledWith("lecture","frame",4,0,expect.any(AbortSignal));
    expect(fetchScopeEvidence).not.toHaveBeenCalled();
    expect(w.get("img").attributes("src")).toBe("blob:verified");
    expect(w.text()).not.toContain("用这段自测");
    await w.get(".course-source__actions button").trigger("click");
    expect(w.emitted("replay")).toHaveLength(1);
    w.unmount();
    expect(revoke).toHaveBeenCalledWith("blob:verified");
  } finally { vi.unstubAllGlobals(); vi.restoreAllMocks(); }
});

it("uses the verified original's time and words for a visual comparison and hides it after a revision change", async () => {
  vi.mocked(fetchScopeEvidence).mockResolvedValue(page([original, translation]));
  const w = open(translation);
  await w.setProps({ canBrowse: true });
  await flushPromises();
  await w.get('[aria-haspopup="dialog"]').trigger("click");
  expect(w.emitted("browse")).toEqual([[{ startMs: 1000, endMs: 2100, normalizedText: original.normalizedText }]]);
  expect(w.emitted("replay")).toBeUndefined();
  await w.setProps({ revision: 3 });
  await flushPromises();
  expect(w.text()).not.toContain("看这段画面");
  w.unmount();
});

it("checks each selected member of a continuous passage before showing or replaying it", async () => {
  const next = { ...original, evidenceId: 'next', startMs: 2100, endMs: 3400, normalizedText: 'The result.' };
  const series = [original, next].map(e => ({
    evidence_id: e.evidenceId, start_ms: e.startMs, end_ms: e.endMs, source_type: "SUBTITLE", text: "unverified",
  }));
  vi.mocked(fetchScopeEvidence).mockResolvedValueOnce(page([original])).mockResolvedValueOnce(page([next]));
  const wrapper = mount(CourseSourceCard, { props: { taskId: 'task', revision: 2, citation: series[0]!, series } });
  await flushPromises();
  await wrapper.findAll('nav button')[1]!.trigger("click");
  expect(wrapper.emitted('select')).toEqual([[series[1]]]);
  await wrapper.setProps({ citation: series[1]! });
  await flushPromises();
  expect(fetchScopeEvidence).toHaveBeenLastCalledWith("task", "", 2, ["next"]);
  expect(wrapper.text()).toContain('The result.');
  expect(wrapper.text()).not.toContain('unverified');
  expect(wrapper.emitted('replay')).toBeUndefined();
});

const following = { ...original, evidenceId: "next", startMs: 2100, endMs: 3400, normalizedText: "The result." };
async function continuous() {
  const series = [original, following].map((r, i) => ({
    evidence_id: r.evidenceId, start_ms: r.startMs, end_ms: r.endMs, source_type: r.sourceType,
    text: "unverified", quotes: [i ? "result" : "worked"],
  }));
  const play = vi.fn();
  vi.mocked(fetchScopeEvidence).mockResolvedValueOnce(page([following]));
  const w = mount(CourseSourceCard, { props: { taskId: "task", revision: 2, citation: series[1]!, series },
    global: { provide: { [listenToSource as symbol]: { available: () => true, play } } } });
  await flushPromises();
  expect(fetchScopeEvidence).toHaveBeenCalledOnce();
  const click = async (name: string) => {
    await w.findAll("button").find(b => b.text() === name)!.trigger("click");
    await flushPromises();
  };
  return { w, play, click, series };
}

it("joins only re-read speech in citation order on demand and preserves each point's highlights", async () => {
  const { w, play, click } = await continuous();
  vi.mocked(fetchScopeEvidence).mockResolvedValueOnce(page([following, original]));
  await click("连起来读");
  expect(fetchScopeEvidence).toHaveBeenLastCalledWith("task", "", 2, ["line", "next"], expect.any(AbortSignal));
  expect(w.get(".course-source__excerpt").text()).toBe("A worked example. The result.");
  expect(w.findAll("mark").map(m => m.text())).toEqual(["worked", "result"]);
  expect(w.text()).not.toContain("unverified");
  expect(play).not.toHaveBeenCalled();
  await click("连听这 2 段");
  expect(play).toHaveBeenCalledWith("task", 1000, {
    evidenceId: "line", revision: 2, speechCutsMs: [2100], listenUntilMs: 3400,
  });
  vi.mocked(fetchScopeEvidence).mockResolvedValueOnce(page([following]));
  await w.findAll("nav button")[1]!.trigger("click");
  await flushPromises();
  expect(w.get(".course-source__excerpt").text()).toBe("The result.");
  expect(w.text()).not.toContain("连听");
  w.unmount();
});

it.each(["gap", "unavailable", "stale", "replaced", "wrong-end", "same-id", "wrong-type", "ambiguous"])(
  "never plays an unverifiable speech sequence (%s)", async fault => {
    const { w, series, click, play } = await continuous();
    if (fault === "gap" || fault === "same-id") {
      const change = fault === "gap" ? { end_ms: 2080 } : { evidence_id: "next" };
      await w.setProps({ series: [{ ...series[0]!, ...change }, series[1]!] });
      expect(w.text()).not.toContain("连起来读");
    } else {
      const rows = [original, { ...following }];
      if (fault === "wrong-end") rows[1]!.endMs++;
      if (fault === "ambiguous") rows.push(following);
      if (fault === "wrong-type") rows[1]!.sourceType = "SUBTITLE_TRANSLATION";
      if (fault === "unavailable") rows.pop();
      if (fault === "replaced") vi.mocked(getEvidenceIndexStatus).mockResolvedValueOnce({ revision: 3 } as never);
      vi.mocked(fetchScopeEvidence).mockResolvedValueOnce({ ...page(rows), stale: fault === "stale" });
      await click("连起来读");
      expect(w.text()).toContain("暂不可用");
      expect(w.text()).not.toContain(original.normalizedText);
    }
    expect(w.text()).not.toContain("连听");
    expect(play).not.toHaveBeenCalled();
    w.unmount();
  });

it("discards a delayed joined read when the learner returns to a single cue", async () => {
  const { w, click } = await continuous();
  let release!: () => void;
  vi.mocked(fetchScopeEvidence).mockImplementationOnce(() =>
    new Promise(resolve => { release = () => resolve(page([original, following])); }));
  await click("连起来读");
  const signal = vi.mocked(fetchScopeEvidence).mock.calls.at(-1)![4]!;
  vi.mocked(fetchScopeEvidence).mockResolvedValueOnce(page([following]));
  await w.findAll("nav button")[1]!.trigger("click");
  release();
  await flushPromises();
  expect(signal.aborted).toBe(true);
  expect(w.get(".course-source__excerpt").text()).toBe("The result.");
  expect(w.text()).not.toContain("连听");
  w.unmount();
});
