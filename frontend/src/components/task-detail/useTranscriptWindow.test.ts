import { expect, it } from "vitest";
import { TranscriptOffsets } from "./useTranscriptWindow";

it("keeps fractional line heights and chooses the next line exactly at a boundary", () => {
  const offsets = new TranscriptOffsets(5, 50);
  offsets.measure(1, [72.5, 108.25]);
  expect(offsets.lineAt(122.25)).toEqual({ index: 1, offset: 72.25 });
  expect(offsets.lineAt(122.5)).toEqual({ index: 2, offset: 0 });
  expect(offsets.top(3)).toBe(230.75);
  expect(offsets.top(5)).toBe(330.75);
});

it("measures an overlapping window without losing earlier measurements or double counting", () => {
  const offsets = new TranscriptOffsets(10_000, 50);
  const oracle = Array(10_000).fill(50);
  for (const start of [9800, 0, 9850, 520, 521, 520, 9900]) {
    const heights = Array.from({ length: 100 }, (_, i) => 46 + (start + i * 17) % 95 + 0.75);
    offsets.measure(start, heights);
    oracle.splice(start, heights.length, ...heights);
  }
  let total = 0;
  for (let index = 0; index < oracle.length; index++) {
    if (offsets.top(index) !== total || offsets.lineAt(total + 1).index !== index) {
      throw new Error("Incorrect anchor at " + index);
    }
    total += oracle[index];
  }
  expect(offsets.top(oracle.length)).toBe(total);
});
