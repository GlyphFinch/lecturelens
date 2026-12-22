import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getEvidenceIndexStatus } from "../../api/qa";
import { fetchScopeEvidence } from "../../api/learningScope";
import CourseNotesPanel from "./CourseNotesPanel.vue";
import { courseNotesKey, readCourseNotes, type NoteAnchor } from "./courseNotes";

const citation: NoteAnchor = { kind: "evidence", evidenceId: "subtitle-r3", revision: 3, milliseconds: 12000 };
const account = { userId: 7, taskId: "course-A" };
const key = courseNotesKey(account.userId, account.taskId);
vi.mock("../../api/qa", () => ({ getEvidenceIndexStatus: vi.fn() }));
vi.mock("../../api/learningScope", () => ({ fetchScopeEvidence: vi.fn() }));
const row = { evidenceId: "subtitle-r3", revision: 3, sourceType: "SUBTITLE", retrievable: true,
  normalizedText: "The original.", startMs: 12000, endMs: 14000 };
const page = { revision: 3, learningScopeVersion: 1, stale: false, nextCursor: null, items: [row] };
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(fetchScopeEvidence).mockResolvedValue(page);
  vi.mocked(getEvidenceIndexStatus).mockResolvedValue({ status: "READY", revision: 3 } as never);
});

afterEach(() => {
  vi.restoreAllMocks();
  window.localStorage.clear();
  window.sessionStorage.clear();
});

describe("personal course notes", () => {
  it("restores an evidence note, emits its revision, and deletes after confirmation", async () => {
    const first = mount(CourseNotesPanel, { props: { ...account, citation } });
    await first.get<HTMLTextAreaElement>("#course-note-text").setValue("书写自己的理解");
    await first.get("form").trigger("submit");
    expect(readCourseNotes(localStorage, key)).toEqual([
      { id: expect.any(String), text: "书写自己的理解", anchor: citation },
    ]);
    expect(first.get("[role=status]").text()).toContain("笔记已保存");
    first.unmount();

    const reopened = mount(CourseNotesPanel, { props: account });
    expect(reopened.text()).toContain("书写自己的理解");
    await reopened.get(".quick-replay").trigger("click");
    await flushPromises();
    expect(reopened.emitted("jump")).toEqual([[citation]]);
    await reopened.get(".note-button--danger").trigger("click");
    expect(readCourseNotes(localStorage, key)).toHaveLength(1);
    await reopened.get(".note-button--danger").trigger("click");
    expect(readCourseNotes(localStorage, key)).toEqual([]);
    reopened.unmount();
  });

  it("resolves a bilingual preview without seeking, ignoring other end times at the same position", async () => {
    localStorage.setItem(key, JSON.stringify([{ id: "p", text: "已存笔记", anchor: citation }]));
    const translated = { ...row, evidenceId: "zh", sourceType: "SUBTITLE_TRANSLATION", normalizedText: "原文。" };
    vi.mocked(fetchScopeEvidence).mockResolvedValue({ ...page, items: [
      { ...translated, evidenceId: "unrelated", endMs: 18000, normalizedText: "错误译文" }, translated, row,
    ] });
    const panel = mount(CourseNotesPanel, { props: account });
    await panel.get(".citation").trigger("click");
    await flushPromises();
    expect(panel.get(".course-source__excerpt").text()).toBe("原文。");
    expect(panel.get("blockquote").text()).toBe("The original.");
    expect(panel.emitted("jump")).toBeUndefined();
    await panel.get("#course-note-text").setValue("继续写");
    expect(fetchScopeEvidence).toHaveBeenCalledTimes(1);
    await panel.get(".course-source__actions button").trigger("click");
    expect(panel.emitted("jump")).toEqual([[citation]]);
    panel.unmount();
  });

  it.each([{ ...page, stale: true }, { ...page, items: [{ ...row, startMs: 13000 }] },
    { ...page, items: [{ ...row, evidenceId: "forged" }] }])("protects the note when its source cannot be verified", async result => {
    const existing = JSON.stringify([{ id: "p", text: "我的答案", anchor: citation }]);
    localStorage.setItem(key, existing);
    vi.mocked(fetchScopeEvidence).mockResolvedValue(result);
    const panel = mount(CourseNotesPanel, { props: account });
    await panel.get(".quick-replay").trigger("click");
    await flushPromises();
    expect(panel.emitted("jump")).toBeUndefined();
    expect(panel.text()).toContain(result.stale ? "你的笔记已保留" : "出处暂不可用");
    expect(panel.text()).not.toContain(row.normalizedText);
    expect(localStorage.getItem(key)).toBe(existing);
    panel.unmount();
  });

  it("does not seek after switching tabs while the evidence is loading", async () => {
    localStorage.setItem(key, JSON.stringify([{ id: "p", text: "我的答案", anchor: citation }]));
    let resolve!: (value: typeof page) => void;
    vi.mocked(fetchScopeEvidence).mockReturnValue(new Promise(done => { resolve = done; }));
    const panel = mount(CourseNotesPanel, { props: { ...account, active: true } });
    await panel.get(".quick-replay").trigger("click");
    await panel.setProps({ active: false });
    resolve(page);
    await flushPromises();
    expect(panel.emitted("jump")).toBeUndefined();
    expect(getEvidenceIndexStatus).not.toHaveBeenCalled();
    panel.unmount();
  });

  it("scopes both saved notes and drafts and captures the playback position when typing starts", async () => {
    const panel = mount(CourseNotesPanel, { props: { ...account, playbackMs: 1500 } });
    await panel.get<HTMLTextAreaElement>("#course-note-text").setValue("仅此课程");
    await panel.setProps({ playbackMs: 4000 });
    await panel.get("form").trigger("submit");
    expect(readCourseNotes(localStorage, key)[0]?.anchor).toEqual({ kind: "playback", milliseconds: 1500 });
    await panel.get<HTMLTextAreaElement>("#course-note-text").setValue("未保存");
    await panel.setProps({ userId: 9 });
    expect(panel.text()).not.toContain("仅此课程");
    expect(panel.get<HTMLTextAreaElement>("#course-note-text").element.value).toBe("");
    await panel.setProps({ userId: account.userId, taskId: "course-B" });
    expect(panel.text()).not.toContain("仅此课程");
    await panel.setProps(account);
    expect(panel.text()).toContain("仅此课程");
    panel.unmount();
  });

  it.each([
    "invalid json",
    "{}",
    '[{"id":"broken","text":"不可显示","anchor":{"kind":"evidence","milliseconds":12,"evidenceId":"v1","revision":"1"}}]',
    '[{"id":"broken","text":"不可显示","anchor":{"kind":"playback","milliseconds":-1}}]',
  ])("keeps an invalid storage record hidden and preserves the draft", async raw => {
    localStorage.setItem(key, raw);
    const panel = mount(CourseNotesPanel, { props: account });
    expect(panel.get("[role=alert]").text()).toContain("无法读取");
    expect(panel.text()).not.toContain("不可显示");
    await panel.get<HTMLTextAreaElement>("#course-note-text").setValue("重试后保存");
    await panel.get("form").trigger("submit");
    expect(panel.get("[role=alert]").text()).toContain("无法更新");
    expect(panel.get<HTMLTextAreaElement>("#course-note-text").element.value).toBe("重试后保存");
    expect(localStorage.getItem(key)).toBe(raw);
    panel.unmount();
  });

  it("surfaces a browser write failure and leaves the draft in place", async () => {
    const panel = mount(CourseNotesPanel, { props: account });
    vi.spyOn(window.localStorage, "setItem").mockImplementationOnce(() => { throw new DOMException("Full", "QuotaExceededError"); });
    await panel.get<HTMLTextAreaElement>("#course-note-text").setValue("等待重试");
    await panel.get("form").trigger("submit");
    expect(panel.get("[role=alert]").text()).toContain("无法更新");
    expect(panel.get<HTMLTextAreaElement>("#course-note-text").element.value).toBe("等待重试");
    panel.unmount();
  });
});

describe("course self-test", () => {
  it("restores unfinished text with its source, isolated by user and course, then removes the saved draft", async () => {
    const panel = mount(CourseNotesPanel, { props: { ...account, citation, playbackMs: 500 } });
    await panel.get("#recall-question").setValue("为什么？");
    await panel.get("#course-note-text").setValue("我正写到一半");
    panel.unmount();
    const other = mount(CourseNotesPanel, { props: { ...account, userId: 9 } });
    expect(other.get<HTMLTextAreaElement>("#course-note-text").element.value).toBe("");
    await other.setProps({ ...account, taskId: "other" });
    expect(other.get<HTMLTextAreaElement>("#recall-question").element.value).toBe("");
    other.unmount();
    const restored = mount(CourseNotesPanel, { props: { ...account, playbackMs: 40000 } });
    expect(restored.get<HTMLTextAreaElement>("#recall-question").element.value).toBe("为什么？");
    expect(restored.get<HTMLTextAreaElement>("#course-note-text").element.value).toBe("我正写到一半");
    expect(restored.get("form").text()).toContain("00:00:12 · 当前证据");
    await restored.get("form").trigger("submit");
    await flushPromises();
    expect(readCourseNotes(localStorage, key)[0]?.anchor).toEqual(citation);
    expect(sessionStorage.length).toBe(0);
    restored.unmount();
  });
  it("edits the saved item in place and asks for a new self-assessment of revised content", async () => {
    const old = { id: "p", text: "旧答案", anchor: citation, question: "问题", recalled: true };
    localStorage.setItem(key, JSON.stringify([old]));
    const panel = mount(CourseNotesPanel, { props: { ...account, playbackMs: 123 } });
    await panel.get(".note-edit").trigger("click");
    await panel.get("#course-note-text").setValue("修订答案");
    await panel.get("form").trigger("submit"); await flushPromises();
    expect(readCourseNotes(localStorage, key)).toEqual([{ ...old, text: "修订答案", recalled: false }]);
    expect(panel.text()).toContain("待复习 · 1");
    panel.unmount();
  });
  it.each(["revised", "deleted"])("keeps the other tab's %s record intact and lets me save my own copy", async action => {
    const old = { id: "p", text: "原文", anchor: citation };
    localStorage.setItem(key, JSON.stringify([old]));
    const panel = mount(CourseNotesPanel, { props: account });
    await panel.get(".note-edit").trigger("click");
    await panel.get("#course-note-text").setValue("我的改动");
    const changed = action === "deleted" ? [] : [{ ...old, text: "别的窗口的改动" }];
    localStorage.setItem(key, JSON.stringify(changed));
    await panel.get("form").trigger("submit"); await flushPromises();
    expect(readCourseNotes(localStorage, key)).toEqual(changed);
    expect(panel.text()).toContain("另存为新笔记");
    expect(panel.get<HTMLTextAreaElement>("#course-note-text").element.value).toBe("我的改动");
    await panel.get(".note-copy").trigger("click"); await flushPromises();
    expect(readCourseNotes(localStorage, key)).toEqual([{ id: expect.not.stringMatching(/^p$/), text: "我的改动", anchor: citation }, ...changed]);
    panel.unmount();
  });
  it("does not let an old recall action apply to a changed question in another tab", async () => {
    const old = { id: "p", text: "答案", anchor: null, question: "旧问题" };
    localStorage.setItem(key, JSON.stringify([old]));
    const panel = mount(CourseNotesPanel, { props: account });
    const changed = [{ ...old, question: "新问题" }];
    localStorage.setItem(key, JSON.stringify(changed));
    await panel.get(".recall button:last-child").trigger("click"); await flushPromises();
    expect(readCourseNotes(localStorage, key)).toEqual(changed);
    expect(panel.text()).toContain("新问题");
    expect(panel.text()).not.toContain("已标记为想起");
    panel.unmount();
  });
  it("preserves old notes and binds the question, answer and self-rating to the verified citation", async () => {
    const old = { id: "existing", text: "以前的笔记", anchor: null };
    localStorage.setItem(key, JSON.stringify([old]));
    const panel = mount(CourseNotesPanel, { props: { ...account, citation, playbackMs: 500 } });
    expect(panel.vm.prepareCitation("为什么？")).toBe(true);
    await panel.get("#course-note-text").setValue("自己想过之后的答案");
    expect(panel.vm.prepareCitation("另一个问题")).toBe(false);
    await panel.get("form").trigger("submit");
    expect(readCourseNotes(localStorage, key)).toEqual([
      { id: expect.any(String), question: "为什么？", text: "自己想过之后的答案", anchor: citation }, old,
    ]);
    await panel.get('.recall button:last-child').trigger("click");
    expect(readCourseNotes(localStorage, key)[0]?.recalled).toBe(true);
    panel.unmount();
    const second = mount(CourseNotesPanel, { props: account });
    expect(second.text()).toContain("自评 · 已想起");
    await second.get(".recall button").trigger("click");
    expect(readCourseNotes(localStorage, key)[0]?.recalled).toBe(false);
    await second.setProps({ userId: 8 });
    expect(second.text()).not.toContain("为什么？");
    second.unmount();
  });

  it("freezes the time when drafting the question and preserves corrupt self-test data", async () => {
    const panel = mount(CourseNotesPanel, { props: { ...account, playbackMs: 1500 } });
    await panel.get("#recall-question").setValue("问题");
    await panel.setProps({ playbackMs: 3500 });
    await panel.get("#course-note-text").setValue("答案");
    await panel.get("form").trigger("submit");
    const [stored] = readCourseNotes(localStorage, key);
    expect(stored?.anchor?.milliseconds).toBe(1500);
    const corrupt = JSON.stringify([{ ...stored, recalled: "true" }]);
    localStorage.setItem(key, corrupt);
    await panel.get("#course-note-text").setValue("保留草稿");
    await panel.get("form").trigger("submit");
    expect(panel.get("[role=alert]").text()).toContain("无法更新");
    expect(localStorage.getItem(key)).toBe(corrupt);
    panel.unmount();
  });
});
