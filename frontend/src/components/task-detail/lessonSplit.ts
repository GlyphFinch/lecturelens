// At the narrowest two-column breakpoint both panes need ~360px for
// playback controls, the Tutor composer, and the three navigation targets.
export const MIN_PANE_PERCENT = 38;
export const DEFAULT_VIDEO_PERCENT = 60;

export function videoPercent(value: unknown) {
  if (typeof value !== "number" || !Number.isFinite(value)) return DEFAULT_VIDEO_PERCENT;
  return Math.min(100 - MIN_PANE_PERCENT, Math.max(MIN_PANE_PERCENT, Math.round(value)));
}
