import { beforeEach, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia } from "pinia";
import { createMemoryHistory, createRouter } from "vue-router";
import { createAnalysisTask } from "../api/task";
import { getPendingUploads, createUploadSession } from "../api/upload";
import { probeUploadEmbeddedSubtitles } from "../api/embeddedSubtitles";
import { requestUploadPlaybackToken } from "../api/media";
import { useUploadStore } from "../stores/upload";
import UploadView from "./UploadView.vue";

vi.mock("../api/task", () => ({ createAnalysisTask: vi.fn(), toReadableTaskError: () => "请重试" }));
vi.mock("../api/upload", () => ({ getPendingUploads: vi.fn(), createUploadSession: vi.fn() }));
vi.mock("../api/media", () => ({ requestUploadPlaybackToken: vi.fn(), toReadablePlaybackError: () => "不可用" }));
vi.mock("../api/embeddedSubtitles", () => ({
  probeUploadEmbeddedSubtitles: vi.fn(), downloadUploadEmbeddedSubtitle: vi.fn(), toReadableEmbeddedSubtitleError: () => "不可用",
}));
vi.mock("element-plus", () => ({ ElMessage: { success: vi.fn() } }));

const item = { uploadId: "draft1", filename: "实验课.webm", uploadedAt: "2026-12-01T12:09:10.000", sizeBytes: 10485760 };
const drafts = { items: [item], hasMore: false };
const stubs = {
  TermHelp: true, VideoPlaybackCard: true, UploadFilePicker: true, UploadProgress: true,
  "el-button": { template: "<button><slot /></button>" }, "el-alert": { props: ["title"], template: "<p>{{ title }}</p>" },
};

async function render() {
  const pinia = createPinia();
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: "/:pathMatch(.*)*", component: { template: "<main />" } },
  ] });
  await router.push("/upload");
  const view = mount(UploadView, { global: { plugins: [pinia, router], stubs } });
  const click = async (name: string) => {
    await view.findAll("button").find(button => button.text() === name)!.trigger("click");
    await flushPromises();
  };
  await flushPromises();
  return { view, click, router, pinia, store: useUploadStore(pinia) };
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(getPendingUploads).mockResolvedValue(drafts);
  vi.mocked(requestUploadPlaybackToken).mockResolvedValue({ playbackUrl: "/signed", expiresAt: "2027" } as never);
  vi.mocked(probeUploadEmbeddedSubtitles).mockResolvedValue({ status: "NOT_FOUND", selectedStreamIndex: null } as never);
  vi.mocked(createAnalysisTask).mockResolvedValue({ taskId: "open" } as never);
});

it("recovers a server receipt without re-uploading or starting work before language confirmation", async () => {
  const { view, click, router } = await render();
  expect(view.text()).toContain("实验课.webm");
  expect(view.text()).toContain("10.0 MB");
  expect(requestUploadPlaybackToken).not.toHaveBeenCalled();
  await click("继续确认");
  expect(view.text()).toContain("无需重新上传");
  expect(requestUploadPlaybackToken).toHaveBeenCalledWith("draft1");
  expect(probeUploadEmbeddedSubtitles).toHaveBeenCalledWith("draft1");
  expect(createAnalysisTask).not.toHaveBeenCalled();
  await view.get("select").setValue("zh");
  await click("开始处理");
  expect(createAnalysisTask).toHaveBeenCalledExactlyOnceWith({
    uploadId: "draft1", sourceLanguage: "zh", targetLanguage: "zh-CN", firstTaskOnly: true,
  });
  expect(createUploadSession).not.toHaveBeenCalled();
  expect(router.currentRoute.value.path).toBe("/tasks/open");
  view.unmount();
});

it("drops the old draft request as soon as a new local file is selected", async () => {
  let release!: (value: typeof drafts) => void;
  vi.mocked(getPendingUploads).mockReturnValueOnce(new Promise(resolve => { release = resolve; }));
  const { store, view } = await render();
  store.selectFile(new File(["ok"], "next.mov"));
  await flushPromises();
  expect(vi.mocked(getPendingUploads).mock.calls[0][1].aborted).toBe(true);
  release(drafts);
  await flushPromises();
  expect(view.text()).toContain("next.mov");
  expect(view.text()).not.toContain("继续确认");
  expect(view.text()).not.toContain(item.filename);
  expect(requestUploadPlaybackToken).not.toHaveBeenCalled();
  view.unmount();
});

it("leaves the picker available when recovery fails and allows a later explicit preview", async () => {
  vi.mocked(getPendingUploads).mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce({ items: [{ ...item, uploadId: "other" }], hasMore: true });
  const { view, click } = await render();
  expect(view.find("upload-file-picker-stub").exists()).toBe(true);
  await click("重试");
  await click("下一页");
  expect(getPendingUploads).toHaveBeenLastCalledWith(2, expect.any(AbortSignal));
  await click("继续确认");
  await click("重新选择文件");
  expect(requestUploadPlaybackToken).toHaveBeenCalledExactlyOnceWith("draft1");
  expect(view.findAll("button").map(button => button.text())).not.toContain("开始处理");
  expect(createAnalysisTask).not.toHaveBeenCalled();
  view.unmount();
});

it("reopens the preview on a return visit and releases the in-memory file after submission", async () => {
  const { view, store, router, pinia } = await render();
  store.selectFile(new File(["a"], "local.webm"));
  store.uploadId = "local";
  store.completed = { uploadId: "local", status: "STORED", sizeBytes: 1, fileMd5: "" };
  store.phase = "success";
  await flushPromises();
  view.unmount();
  const returned = mount(UploadView, { global: { plugins: [pinia, router], stubs } });
  await flushPromises();
  expect(requestUploadPlaybackToken).toHaveBeenCalledTimes(2);
  await returned.findAll(".course-start button").at(-1)!.trigger("click");
  await flushPromises();
  expect(store.selected).toBeNull();
  expect(store.phase).toBe("empty");
  expect(createAnalysisTask).toHaveBeenCalledTimes(1);
  returned.unmount();
});
