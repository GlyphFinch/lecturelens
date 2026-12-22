import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, expect, it, vi } from "vitest";
import { fetchScopeEvidence, type ScopePage } from "../../api/learningScope";
import FrameTranscript from "./FrameTranscript.vue";

vi.mock("../../api/learningScope", async importOriginal => ({
  ...await importOriginal<typeof import("../../api/learningScope")>(), fetchScopeEvidence: vi.fn(),
}));
const read = vi.mocked(fetchScopeEvidence);
const caption = { evidence_id: "a", start_ms: 100, end_ms: 200, cited: false };
const props = { taskId: "task", revision: 5, at: 100, speech: [caption] };
const original = { evidenceId: "a", startMs: 100, endMs: 200, sourceType: "SUBTITLE",
  retrievable: true, revision: 5, normalizedText: "Original phrase." };
const pair: ScopePage = { learningScopeVersion: 1, revision: 5, stale: false, nextCursor: null,
  items: [original, { ...original, evidenceId: "b", sourceType: "SUBTITLE_TRANSLATION", normalizedText: "译文内容" }] };
beforeEach(() => { vi.resetAllMocks(); read.mockResolvedValue(pair); });

it("only matches inside the cue and plays from the verified original, independently of citation status", async () => {
  const w = mount(FrameTranscript, { props: { ...props, at: 99 } });
  expect(read).not.toHaveBeenCalled();
  await w.setProps({ at: 199 });
  await flushPromises();
  expect(read).toHaveBeenCalledWith("task", "", 5, ["a"], expect.any(AbortSignal));
  expect(w.get("blockquote").text()).toBe("Original phrase.");
  expect(w.get("details").text()).toContain("译文内容");
  expect(w.text()).toContain("仅供对照");
  await w.get("button").trigger("click");
  expect(w.emitted("replay")).toEqual([[{ evidence_id: "a", start_ms: 100, end_ms: 200,
    source_type: "SUBTITLE", text: "Original phrase." }]]);
  await w.setProps({ at: 200 });
  expect(w.find("button").exists()).toBe(false);
  expect(read).toHaveBeenCalledOnce();
  w.unmount();
});
it("never pairs a translation by timestamp alone when two originals overlap", async () => {
  read.mockResolvedValueOnce({ ...pair, items: [...pair.items, { ...original, evidenceId: "c", normalizedText: "Other." }] });
  const w = mount(FrameTranscript, { props: { ...props, speech: [caption, { ...caption, evidence_id: "c", cited: true }] } });
  await flushPromises();
  expect(w.findAll("blockquote").map(a => a.text())).toEqual(["Original phrase.", "Other."]);
  expect(w.text()).toContain("回答引用");
  expect(w.find("details").exists()).toBe(false);
  w.unmount();
});
it.each([{ sourceType: "OCR" }, { startMs: 101 }, { revision: 4 }, { retrievable: false }, { evidenceId: "x" }])(
  "blocks a mismatched or withdrawn original %o", async change => {
    read.mockResolvedValueOnce({ ...pair, items: [{ ...original, ...change }] });
    const w = mount(FrameTranscript, { props });
    await flushPromises();
    expect(w.text()).toContain("暂时无法核对");
    expect(w.find("button").exists()).toBe(false);
    w.unmount();
  });
it("cannot show a late response from the previous course", async () => {
  let finish!: (page: ScopePage) => void;
  read.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  read.mockResolvedValueOnce({ ...pair, stale: true });
  const w = mount(FrameTranscript, { props });
  await w.setProps({ taskId: "other" });
  finish(pair);
  await flushPromises();
  expect(read.mock.calls[0]![4]?.aborted).toBe(true);
  expect(w.emitted("accessFailure")).toHaveLength(1);
  expect(w.find("blockquote").exists()).toBe(false);
  w.unmount();
});
