// Native scrollIntoView moves every scrollable ancestor, including the window.
// A feedback jump must leave the player, tab bar and the other pane in place.
export function revealLessonItem(
  item: HTMLElement | null | undefined,
  block: "start" | "nearest" = "start",
) {
  if (!item) return;
  const pane = item.closest<HTMLElement>(".lesson-pages--scroll, .tutor--lesson .conversation-log");
  if (!pane || getComputedStyle(pane).overflowY !== "auto") {
    item.scrollIntoView?.({ block });
    return;
  }
  const target = item.getBoundingClientRect();
  const box = pane.getBoundingClientRect();
  const top = target.top - box.top;
  const bottom = target.bottom - box.bottom;
  if (block === "start" || (top < 0 && bottom < 0) || (top > 0 && target.height >= box.height)) {
    pane.scrollTop += top;
  } else if (bottom > 0 && top >= 0) {
    pane.scrollTop += bottom;
  }
}
