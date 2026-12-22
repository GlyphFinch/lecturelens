import { expect, it, vi } from "vitest";
import type { TaskResultResponse } from "../types/result";
import { captionPages, courseCaptions } from "./courseCaptions";

const sample = (sourceText: string, translatedText: string) => ({
  subtitles: [{ segmentIndex: 3, startMillis: 9000, endMillis: 17000, sourceText }],
  translations: [{ segmentIndex: 3, startMillis: 9000, endMillis: 17000, translatedText }],
} as TaskResultResponse);

it("switches caption language and rejects mismatched translations", () => {
  const result = sample("Merge", "归并");
  expect(courseCaptions(result, "original")?.(9)).toBe("Merge");
  expect(courseCaptions(result, "zh")?.(9)).toBe("归并");
  expect(courseCaptions(result, "both")?.(9)).toBe("归并\nMerge");
  result.translations[0]!.endMillis++;
  expect(courseCaptions(result, "zh")?.(9)).toBe("Merge");
});

it("pages full paragraphs without dropping words or changing the interval", () => {
  const source = "Two sorted arrays become one. ".repeat(15);
  const cues = captionPages(9, 17, [source]);
  expect(cues.length).toBeGreaterThan(1);
  expect(cues[0]?.start).toBe(9);
  expect(cues.at(-1)?.end).toBe(17);
  expect(cues.map(c => c.text).join(" ")).toBe(source.trim());
  cues.slice(1).forEach((cue, i) => expect(cue.start).toBe(cues[i]?.end));
});

it("does not segment a course up front or repeat work on each time update", () => {
  const result = sample("First", "第一");
  result.subtitles.push({ ...result.subtitles[0]!, segmentIndex: 4, startMillis: 18001, endMillis: 19500, sourceText: "Next" });
  const measure = vi.spyOn(Intl.Segmenter.prototype, "segment");
  try {
    const at = courseCaptions(result, "original")!;
    expect(at(8)).toBe("");
    expect(measure).not.toHaveBeenCalled();
    expect(at(9)).toBe("First");
    expect(at(16.95)).toBe("First");
    expect(at(17)).toBe("");
    expect(measure).toHaveBeenCalledTimes(1);
    expect(at(18.001)).toBe("Next");
    expect(measure).toHaveBeenCalledTimes(2);
  } finally { measure.mockRestore(); }
});

it("keeps overlap priority tied to source times even when a long line changes display pages", () => {
  const result = sample("First sentence. ".repeat(30), "");
  result.subtitles.push({ ...result.subtitles[0]!, segmentIndex: 4, startMillis: 10000, endMillis: 15000, sourceText: "Nested" });
  const at = courseCaptions(result, "original")!;
  expect(at(13.5)).toBe("Nested");
  expect(at(15)).toContain("sentence");
  expect(at(17)).toBe("");
  expect(courseCaptions(null, "zh")).toBeUndefined();
  expect(courseCaptions(sample("", ""), "zh")).toBeUndefined();
});
