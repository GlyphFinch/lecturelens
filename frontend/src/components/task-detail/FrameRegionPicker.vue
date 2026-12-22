<script setup lang="ts">
import { computed, onBeforeUnmount, onDeactivated, ref, shallowRef, watch } from "vue";
import { Close } from "@element-plus/icons-vue";
import { previewTutorFrames, type FrameCrop, type FrameRegion } from "../../api/tutorFrame";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import { frameClock } from "../../utils/time";
import SelectedArea from "./SelectedArea.vue";

const props = defineProps<{
  taskId: string; revision: number; selected: number[]; crop?: FrameCrop; disabled: boolean;
}>();
const emit = defineEmits<{ choose: [choice: FrameCrop]; pause: []; accessFailure: [] }>();
const modal = ref<HTMLDialogElement>();
const board = ref<HTMLElement>();
const frames = shallowRef<{ src: string; at: number; id: string }[]>([]);
const focused = ref(0);
const main = computed(() => frames.value[focused.value]);
const failure = ref("");
const area = ref<FrameRegion>();
const wasChosen = ref(false);
const styles = computed(() => {
  const a = area.value;
  return a && { top: a.top / a.height * 100 + "%", left: a.left / a.width * 100 + "%",
    width: (a.right - a.left) / a.width * 100 + "%", height: (a.bottom - a.top) / a.height * 100 + "%" };
});
let request: AbortController | undefined;
let drag: { id: number; x: number; y: number; rect: DOMRect; initial: FrameRegion; chosen: boolean } | undefined;

function reset() {
  request?.abort();
  request = drag = undefined;
  failure.value = "";
  focused.value = 0;
  area.value = undefined;
  wasChosen.value = false;
  frames.value = [];
}
function close() {
  if (modal.value?.open) modal.value.close();
  reset();
}
watch([() => props.taskId, () => props.revision, () => props.selected, () => props.crop, () => props.disabled], close);
onDeactivated(close);
onBeforeUnmount(close);

async function open() {
  if (props.disabled || modal.value?.open) return;
  reset();
  emit("pause");
  modal.value?.showModal();
  const ticket = request = new AbortController();
  try {
    const rows = await previewTutorFrames(props.taskId, props.revision, props.selected, ticket.signal);
    if (ticket.signal.aborted) return;
    const views = await Promise.all(rows.map(async row => {
      const image = new Image();
      image.src = "data:image/jpeg;base64," + row.jpeg;
      await image.decode();
      return { src: image.src, at: row.at_ms, id: row.evidence_id, width: image.naturalWidth, height: image.naturalHeight };
    }));
    if (ticket.signal.aborted) return;
    const first = views[0];
    if (!first || !first.width || !first.height || views.some(v => v.width !== first.width || v.height !== first.height)) {
      failure.value = "画面尺寸不一致，请选择单帧再试。";
      return;
    }
    const { width, height } = first;
    const previous = props.crop;
    if (previous && (previous.region.width !== width || previous.region.height !== height ||
      views.some((v, i) => v.id !== previous.frame_ids[i]))) {
      failure.value = "之前选中的画面已变化，请重新选帧。";
      return;
    }
    frames.value = views;
    area.value = previous ? { ...previous.region } : { width, height, top: 0, left: 0, right: width, bottom: height };
    wasChosen.value = !!previous;
  } catch (error) {
    if (ticket.signal.aborted) return;
    failure.value = "暂时无法核对原图。请关闭后重新选帧。";
    if (mayHaveLostCourseAccess(error)) emit("accessFailure");
  }
}

// Coordinates always refer to the previewed raster, including on high-DPI touch screens.
function point(event: PointerEvent, rect: DOMRect) {
  const { width, height } = area.value!;
  return {
    x: Math.min(width, Math.max(0, Math.round((event.clientX - rect.left) * width / rect.width))),
    y: Math.min(height, Math.max(0, Math.round((event.clientY - rect.top) * height / rect.height))),
  };
}
function start(event: PointerEvent) {
  if (drag || !event.isPrimary || event.button !== 0 || !area.value) return;
  board.value!.setPointerCapture(event.pointerId);
  // Revealing the crop preview can resize a native dialog mid-gesture.
  const rect = board.value!.getBoundingClientRect();
  drag = { id: event.pointerId, ...point(event, rect), rect, initial: area.value, chosen: wasChosen.value };
}
function move(event: PointerEvent) {
  if (!area.value || !drag || event.pointerId !== drag.id) return;
  const { x, y } = point(event, drag.rect);
  if (x === drag.x || y === drag.y) {
    area.value = drag.initial;
    wasChosen.value = drag.chosen;
    return;
  }
  area.value = { ...area.value, left: Math.min(x, drag.x), top: Math.min(y, drag.y),
    right: Math.max(x, drag.x), bottom: Math.max(y, drag.y) };
  wasChosen.value = true;
}
function stop(event: PointerEvent) {
  if (drag?.id !== event.pointerId) return;
  if (event.type === "pointerup") move(event);
  else { area.value = drag.initial; wasChosen.value = drag.chosen; }
  drag = undefined;
}
const presets = ["上半", "下半", "左半", "右半"] as const;
function preset(name: typeof presets[number]) {
  const { width, height } = area.value!;
  const x = Math.floor(width / 2), y = Math.floor(height / 2);
  area.value = { width, height, left: name === "右半" ? x : 0, right: name === "左半" ? x : width,
    top: name === "下半" ? y : 0, bottom: name === "上半" ? y : height };
  wasChosen.value = true;
}
const edges = computed(() => {
  const a = area.value;
  return a ? [
    { key: "left", label: "左", min: 0, max: a.right - 1 },
    { key: "right", label: "右", min: a.left + 1, max: a.width },
    { key: "top", label: "上", min: 0, max: a.bottom - 1 },
    { key: "bottom", label: "下", min: a.top + 1, max: a.height },
  ] as const : [];
});
const canConfirm = computed(() => {
  const a = area.value;
  return wasChosen.value && a && (a.left > 0 || a.top > 0 || a.right < a.width || a.bottom < a.height);
});
function confirm() {
  if (!canConfirm.value || !area.value || props.disabled || drag) return;
  const choice = { region: { ...area.value }, frame_ids: frames.value.map(f => f.id) };
  close();
  emit("choose", choice);
}
</script>

<template>
  <button type="button" class="region-launch" :disabled="disabled" aria-haspopup="dialog" @click="open">
    {{ crop ? "调整选区" : "框选局部" }}
  </button>
  <Teleport to="body">
    <dialog ref="modal" class="region" aria-label="框选局部" @close="!modal?.open && reset()" @cancel.prevent="close">
      <header>
        <strong>只问画面中的一部分</strong>
        <button type="button" aria-label="关闭选区" @click="close"><Close width="18" aria-hidden="true" /></button>
      </header>
      <p>拖出矩形，或选一个范围再微调。发送时只带问题和框内画面，不带字幕或历史对话。</p>
      <p v-if="failure" role="alert">{{ failure }}</p>
      <template v-else-if="main && area">
        <div v-if="frames.length > 1" class="stamps">
          对 {{ frames.length }} 帧使用同一范围
          <button type="button" v-for="(item, i) in frames" :key="item.id" :aria-pressed="focused === i" @click="focused = i">
            {{ frameClock(item.at) }}
          </button>
        </div>
        <div class="backdrop">
          <div ref="board" class="board" @pointerdown="start" @pointermove="move"
            @pointerup="stop" @pointercancel="stop" @lostpointercapture="stop">
            <img :src="main.src" :alt="frameClock(main.at) + ' 原始画面'" draggable="false" />
            <span v-if="wasChosen" :style="styles" class="rectangle"></span>
          </div>
        </div>
        <div class="presets">
          <button type="button" v-for="name in presets" :key="name" @click="preset(name)">{{ name }}</button>
          <details>
            <summary>微调边界</summary>
            <div class="edges">
              <label v-for="edge in edges" :key="edge.key">{{ edge.label }}
                <input type="range" :aria-label="edge.label + '边界'" :min="edge.min" :max="edge.max"
                  v-model.number="area[edge.key]" @input="wasChosen = true" />
                <output>{{ area[edge.key] }}</output>
              </label>
            </div>
          </details>
        </div>
        <template v-if="canConfirm">
          <p>将发送的选区</p>
          <div class="result">
            <SelectedArea v-for="item in frames" :key="item.id" :src="item.src" :label="frameClock(item.at) + ' 选区'" :region="area" />
          </div>
        </template>
        <footer>
          <span role="status">{{ canConfirm ? (area.right - area.left) + ' × ' + (area.bottom - area.top) + ' 像素' : '请选择局部范围' }}</span>
          <button type="button" class="confirm" :disabled="!canConfirm || disabled" @click="confirm">使用选区</button>
        </footer>
      </template>
      <p v-else role="status">正在核对原图…</p>
    </dialog>
  </Teleport>
</template>

<style scoped>
.region {
  padding: 16px 20px 0; width: min(860px, 94vw); max-height: 95dvh; border: 0; border-radius: 16px;
  margin: 2.5dvh auto auto;
  font-size: 14px; color: var(--color-ink); background: white; overscroll-behavior: contain; overflow: auto;
}
.region::backdrop { background: #0e1a30b8; }
header, footer, .presets, .stamps { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
header { font-size: 17px; }
.region button, summary { display: flex; align-items: center; color: var(--color-brand); padding: 7px 10px;
  font: inherit; border-radius: 7px; border: 0; background: #edf3ff; cursor: pointer; }
.region button:hover { background: #dce7ff; }
header button, summary { background: transparent; }
.region p { line-height: 1.6; margin: 5px 0 10px; color: var(--color-ink-soft); }
.stamps { flex-wrap: wrap; justify-content: start; margin-bottom: 10px; }
.stamps button[aria-pressed="true"] { color: white; background: var(--color-brand); }
.backdrop { background: #10182a; border-radius: 8px; }
.board { position: relative; touch-action: none; cursor: crosshair; user-select: none; overflow: hidden; width: fit-content; max-width: 100%; margin: auto; }
.board img { display: block; width: auto; height: auto; max-width: 100%; max-height: 48dvh; pointer-events: none; }
.rectangle { position: absolute; pointer-events: none; outline: 2px solid #2fe0b3; box-shadow: 0 0 0 100vmax #06153094; }
.presets { flex-wrap: wrap; justify-content: start; margin-top: 10px; }
details { flex: 1; }
details[open] { flex-basis: 100%; }
summary { width: max-content; margin-left: auto; text-decoration: underline; text-underline-offset: 3px; }
.edges, .result { display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: 8px 22px; }
.edges label { display: flex; align-items: center; gap: 4px; line-height: 2; }
.edges input { flex: 1; min-width: 0; accent-color: var(--color-brand); }
.edges output { width: 4ch; font-variant-numeric: tabular-nums; }
.result { grid-template-columns: repeat(auto-fit, minmax(0,1fr)); gap: 8px; }
.result svg { max-height: 18dvh; background: #10182a; border-radius: 6px; }
footer { position: sticky; bottom: 0; padding: 12px 0; background: white; }
footer .confirm { padding: 10px 16px; font-weight: 600; color: white; background: var(--color-brand); }
footer .confirm:hover { background: #1246b2; }
footer .confirm:disabled { opacity: .5; cursor: default; }
@media (max-width: 560px) {
  .region { font-size: 13px; padding: 12px 12px 0; }
  .presets button, summary { padding: 9px 7px; }
  .result { grid-template-columns: 1fr; }
  .edges { grid-template-columns: 1fr; }
}
</style>
