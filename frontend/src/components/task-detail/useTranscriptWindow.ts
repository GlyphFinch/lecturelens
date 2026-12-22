import { computed, nextTick, ref, shallowRef, watch, type Ref } from "vue";

export type ReadingPosition = { index: number; offset: number };

/** Prefix heights are estimates until a line has been laid out at this width and language. */
export class TranscriptOffsets {
  private readonly tops: Float64Array;
  constructor(readonly count: number, estimate: number) {
    this.tops = new Float64Array(count + 1);
    for (let i = 1; i <= count; i++) this.tops[i] = i * estimate;
  }

  top(index: number) { return this.tops[index]; }

  lineAt(scrollTop: number): ReadingPosition {
    let low = 0, high = this.count;
    while (low + 1 < high) {
      const mid = (low + high) >> 1;
      if (this.tops[mid] <= scrollTop) low = mid;
      else high = mid;
    }
    return { index: low, offset: scrollTop - this.tops[low] };
  }

  measure(start: number, heights: number[]) {
    const end = start + heights.length;
    const previous = this.tops[end];
    for (let i = start; i < end; i++) this.tops[i + 1] = this.tops[i] + heights[i - start];
    const delta = this.tops[end] - previous;
    if (delta) for (let i = end + 1; i <= this.count; i++) this.tops[i] += delta;
  }
}

export function useTranscriptWindow<T>(
  list: Ref<HTMLElement | undefined>, items: Readonly<Ref<T[]>>, bilingual: Readonly<Ref<boolean>>,
) {
  // A narrow single-line cue is at least 44px tall. Buffer two screens in each
  // direction for page navigation and allow short transcripts to stay intact.
  const page = ref(Math.ceil(window.innerHeight / 44));
  const first = ref(0);
  const size = computed(() => page.value * 5);
  const rendered = computed(() => items.value.slice(first.value, first.value + size.value));
  const geometry = () => new TranscriptOffsets(items.value.length, bilingual.value ? 77 : 50);
  const offsets = shallowRef(geometry());
  const spacers = computed(() => {
    const layout = offsets.value;
    const after = layout.top(layout.count) - layout.top(first.value + rendered.value.length);
    return { "--lines-above": layout.top(first.value) + "px", "--lines-below": after + "px" };
  });
  let request = 0;
  let width = 0;

  function include(index: number) {
    if (index < first.value + page.value || index + 2 * page.value >= first.value + size.value) {
      first.value = Math.max(0, Math.min(index - 2 * page.value, items.value.length - size.value));
    }
  }

  function measure() {
    const element = list.value;
    if (!element?.clientHeight) return;
    // Only rows inside the window move. The two spacer heights remain unchanged.
    const heights = Array.from(element.children, el => el.getBoundingClientRect().height);
    if (heights.length === rendered.value.length && heights.every(h => h > 0)) {
      offsets.value.measure(first.value, heights);
    }
  }

  function topOf({ index, offset }: ReadingPosition) {
    const layout = offsets.value;
    return Math.ceil(Math.min(layout.top(index + 1) - 1, layout.top(index) + Math.max(0, offset)));
  }

  async function reveal(index: number, offset = 0) {
    const pending = ++request;
    include(index);
    await nextTick();
    const el = list.value;
    if (pending !== request || !el?.clientHeight || !items.value[index]) return;
    measure();
    el.scrollTop = topOf({ index, offset });
  }

  function onScroll() {
    const el = list.value;
    if (!el?.clientHeight || !items.value.length) return;
    const line = offsets.value.lineAt(el.scrollTop);
    const previous = first.value;
    include(line.index);
    // Dragging to the very bottom replaces estimated heights with measured ones.
    if (previous !== first.value && el.scrollHeight - el.clientHeight - el.scrollTop <= 1) {
      void reveal(items.value.length - 1, Infinity);
    }
    return line;
  }

  function reflow() {
    const element = list.value;
    if (!element?.clientHeight) return;
    const anchor = offsets.value.lineAt(element.scrollTop);
    const newPage = Math.ceil(Math.max(element.clientHeight, window.innerHeight) / 44);
    if (width !== element.clientWidth || page.value !== newPage) {
      width = element.clientWidth;
      page.value = newPage;
      first.value = 0;
      offsets.value = geometry();
      void reveal(anchor.index, anchor.offset);
      return;
    }
    // Loading fonts, wrapping and opening line actions can change earlier heights.
    measure();
    if (items.value.length) element.scrollTop = topOf(anchor);
  }

  watch([items, bilingual], ([next], [previous]) => {
    const keep = next === previous && list.value ? offsets.value.lineAt(list.value.scrollTop) : undefined;
    first.value = 0;
    offsets.value = geometry();
    void reveal(keep?.index ?? 0, keep?.offset);
  });
  watch([list, rendered], ([element], _, onCleanup) => {
    if (!element) return;
    const observer = new ResizeObserver(reflow);
    observer.observe(element);
    for (const row of element.children) observer.observe(row);
    onCleanup(() => observer.disconnect());
  }, { flush: "post" });
  return { first, rendered, spacers, reveal, onScroll };
}
