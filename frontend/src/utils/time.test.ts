import { describe, expect, it } from "vitest";
import { formatDurationBetween, frameClock, parseApiTimestamp } from "./time";

it("distinguishes frame selections within a second and keeps the hour", () => {
  expect([0, 73000, 73004, 73595, 3600040].map(frameClock))
    .toEqual(["00:00", "01:13", "01:13.004", "01:13.595", "01:00:00.040"]);
});

describe("API timestamp helpers", () => {
  it("treats legacy timestamps without an offset as UTC", () => {
    expect(parseApiTimestamp("2026-07-31T03:47:20.069")?.toISOString())
      .toBe("2026-07-31T03:47:20.069Z");
  });

  it("normalizes UTC, Asia/Taipei offsets, and daylight-saving offsets", () => {
    expect(parseApiTimestamp("2026-07-31T03:47:20.069Z")?.toISOString())
      .toBe("2026-07-31T03:47:20.069Z");
    expect(parseApiTimestamp("2026-07-31T11:47:20.069+08:00")?.toISOString())
      .toBe("2026-07-31T03:47:20.069Z");
    expect(parseApiTimestamp("2026-07-30T23:47:20.069-04:00")?.toISOString())
      .toBe("2026-07-31T03:47:20.069Z");
  });

  it("does not display a negative duration", () => {
    expect(formatDurationBetween("2026-07-31T04:00:00Z", "2026-07-31T03:00:00Z"))
      .toBe("暂无");
  });
});
