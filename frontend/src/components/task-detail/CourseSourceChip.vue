<script setup lang="ts">
import { computed } from "vue";
import { VideoPlay } from "@element-plus/icons-vue";
import type { Citation } from "../../api/study";
import type { SavedNoteSource } from "./courseNotes";
import { formatMillisToClock, frameClock } from "../../utils/time";

const props = defineProps<{ citation: Citation | SavedNoteSource; series?: Citation[]; expanded: boolean; occurrence?: number }>();
defineEmits<{ preview: [opener: HTMLButtonElement]; replay: [] }>();
const frame = computed(() => "source_type" in props.citation && props.citation.source_type === "FRAME");
const suffix = computed(() => props.occurrence && props.occurrence > 1 ? " · 第" + props.occurrence + "处" : "");
const clock = computed(() => frame.value ? frameClock(props.citation.start_ms) : formatMillisToClock(props.citation.start_ms).replace(/^00:/, ""));
const interval = computed(() => props.series && props.series.length > 1
  ? clock.value + "–" + formatMillisToClock(props.series[props.series.length - 1]!.end_ms).replace(/^00:/, "") : clock.value);
const replayLabel = computed(() => "kind" in props.citation
  ? "定位出处 " + formatMillisToClock(props.citation.start_ms) : "直接回看 " + clock.value);
</script>

<template>
  <span class="inline-source" :class="{ frame }">
    <button type="button" class="citation" :aria-label="(frame ? '课程画面 ' : '课程出处 ') + interval + suffix" :aria-expanded="expanded"
      :title="frame ? '预览画面，不改变播放位置' : '预览原文，不改变播放位置'" @click="$emit('preview', $event.currentTarget as HTMLButtonElement)">{{ frame ? '图 ' : '' }}{{ interval }}</button>
    <button v-if="citation.start_ms >= 0 && (frame || 'kind' in citation || citation.end_ms > citation.start_ms)" type="button"
      :aria-label="replayLabel + suffix" class="quick-replay" title="直接回看"
      @click="$emit('replay')"><VideoPlay aria-hidden="true" /></button>
  </span>
</template>

<style scoped>
.inline-source { display: inline-flex; vertical-align: middle; margin: 2px 3px; border-radius: 6px; background: var(--color-brand-soft); }
button { min-height: 26px; padding: 1px 6px; border: 0; border-radius: 6px 0 0 6px; font: inherit; font-size: 13px; line-height: 1.3;
  color: var(--color-brand-strong); background: transparent; cursor: pointer; font-weight: 700; font-variant-numeric: tabular-nums; }
.frame { background: #e1f6ef; }
.frame button { color: #096252; }
.frame button:hover, .frame button[aria-expanded=true] { color: white; background: #096252; }
button:only-child { border-radius: 6px; }
button { transition-property: transform, box-shadow; }
.quick-replay { display: grid; place-items: center; border-left: 1px solid var(--color-border-strong); border-radius: 0 6px 6px 0; }
.quick-replay svg { width: 17px; height: 17px; }
button[aria-expanded=true], button:hover { color: white; background: var(--color-brand); }
@media (max-width: 1024px), (pointer: coarse) {
  button { min-height: 36px; min-width: 38px; }
  .quick-replay svg { width: 19px; height: 19px; }
}
</style>
