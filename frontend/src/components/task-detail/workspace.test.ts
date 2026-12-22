import { describe, expect, it } from "vitest";
import { courseLearnable, courseStageText, readableTaskError } from "./workspace";

it("distinguishes missing captions from a retryable speech service failure", () => {
  const current = readableTaskError("Pipeline step TRANSCRIBE failed: Audio transcription is disabled in embedded-only mode");
  expect(current).toContain("语音识别已关闭");
  expect(current).not.toContain("缺少");
  const failure = "Pipeline step TRANSCRIBE failed: No usable embedded subtitles and audio transcription is disabled";
  expect(readableTaskError(failure)).toContain("缺少可用的内嵌字幕");
  expect(readableTaskError(failure)).toContain("启用语音识别");
  expect(readableTaskError("Pipeline step GENERATE_LEARNING_PACKAGE failed: Source subtitle segments are required"))
    .toContain("字幕或画面文字");
});

describe("course stage text", () => {
  it("shows which part of video preparation is still running", () => {
    expect(courseStageText("OCR_KEYFRAMES", "RUNNING")).toContain("画面中的文字");
    expect(courseStageText("FUSE_VIDEO_SEGMENTS", "RUNNING")).toContain("时间轴");
    expect(courseStageText("GENERATE_LEARNING_PACKAGE", "RUNNING")).toContain("学习资料");
  });
  it("prioritizes terminal status over a stale or empty stage", () => {
    expect(courseStageText("", "CANCELED")).toBe("已取消");
    expect(courseStageText("TRANSLATING", "CANCELED")).toBe("已取消");
    expect(courseStageText("ASR", "FAILED")).toBe("处理失败");
    expect(courseStageText("TRANSLATING", "SUCCEEDED")).toBe("已完成");
  });
});

describe("course learnability", () => {
  it("opens learning when subtitles are ready on a running course, mirroring the backend rule", () => {
    expect(courseLearnable("SUCCEEDED", null)).toBe(true);
    expect(courseLearnable("RUNNING", true)).toBe(true);
    expect(courseLearnable("RUNNING", false)).toBe(false);
    expect(courseLearnable("RUNNING", undefined)).toBe(false);
    for (const status of ["CREATED", "QUEUED", "RETRYING", "FAILED", "CANCELED"]) {
      expect(courseLearnable(status, true)).toBe(false);
    }
  });
});
