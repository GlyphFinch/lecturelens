<script setup lang="ts">
import { ref } from "vue";
import { DEFAULT_VIDEO_PERCENT, MIN_PANE_PERCENT, videoPercent } from "./lessonSplit";

const share = defineModel<number>({ required: true });
const drag = ref<{ pointer: number; initial: number; x: number; width: number }>();

function start(event: PointerEvent) {
  if (drag.value || !event.isPrimary || event.button !== 0) return;
  const handle = event.currentTarget as HTMLElement;
  const width = (handle.parentElement?.clientWidth ?? 0) - handle.offsetWidth;
  if (width <= 0) return;
  event.preventDefault();
  handle.focus({ preventScroll: true });
  handle.setPointerCapture(event.pointerId);
  drag.value = { pointer: event.pointerId, initial: share.value, x: event.clientX, width };
}
function move(event: PointerEvent) {
  const d = drag.value;
  if (d?.pointer !== event.pointerId) return;
  share.value = videoPercent(d.initial + (event.clientX - d.x) * 100 / d.width);
}
function stop(event: PointerEvent) {
  if (drag.value?.pointer !== event.pointerId) return;
  if (event.type === "pointercancel") share.value = drag.value.initial;
  drag.value = undefined;
}
function key(event: KeyboardEvent) {
  if (event.altKey || event.metaKey || event.ctrlKey) return;
  switch (event.key) {
    case "ArrowLeft": share.value = videoPercent(share.value - 1); break;
    case "ArrowRight": share.value = videoPercent(share.value + 1); break;
    case "Home": share.value = MIN_PANE_PERCENT; break;
    case "End": share.value = 100 - MIN_PANE_PERCENT; break;
    case "Enter": share.value = DEFAULT_VIDEO_PERCENT; break;
    case "Escape":
      if (!drag.value) return;
      share.value = drag.value.initial;
      drag.value = undefined;
      break;
    default: return;
  }
  event.preventDefault();
}
</script>

<template>
  <div class="lesson-split" :class="{ dragging: drag }" role="separator" tabindex="0"
    aria-orientation="vertical" aria-label="调整视频与助手宽度" aria-controls="lesson-media"
    :aria-valuemin="MIN_PANE_PERCENT" :aria-valuemax="100 - MIN_PANE_PERCENT" :aria-valuenow="share"
    :aria-valuetext="`视频 ${share}%，学习助手 ${100 - share}%`"
    title="左右拖动或用方向键调整宽度，双击恢复默认"
    @pointerdown="start" @pointermove="move" @pointerup="stop" @pointercancel="stop"
    @lostpointercapture="stop" @dblclick="share = DEFAULT_VIDEO_PERCENT" @keydown="key">
    <span v-if="drag" aria-hidden="true">{{ share }}%</span>
  </div>
</template>

<style scoped>
.lesson-split {
  cursor: col-resize; touch-action: none; user-select: none;
  display: grid; place-items: center; align-self: stretch; position: relative;
}
.lesson-split::after {
  content: ""; width: 4px; height: 38px; border-radius: 6px;
  background: var(--color-border-strong); transition: background-color .15s;
}
.lesson-split:is(:hover, :focus-visible, .dragging)::after { background: var(--color-brand); }
.lesson-split:focus-visible { outline-offset: -3px; border-radius: 10px; }
.lesson-split span {
  position: absolute; top: calc(50% - 56px); z-index: 3;
  background: var(--color-brand-strong); color: white; font-size: 13px;
  padding: 4px 8px; border-radius: 8px; font-variant-numeric: tabular-nums;
}
</style>
