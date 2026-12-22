<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onDeactivated, ref, shallowRef, watch } from "vue";
import { ArrowLeft, Close, Grid, ZoomIn } from "@element-plus/icons-vue";
import { readFilmstrip, type Filmstrip, type Thumbnail } from "../../api/tutorFrame";
import type { ScopeEvidence } from "../../api/learningScope";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import { formatMillisToClock, frameClock } from "../../utils/time";
import { useStrip } from "./courseFilmstrip";

const props = defineProps<{
  taskId: string; revision: number; selected: number[]; limit: number; disabled: boolean;
}>();
const emit = defineEmits<{ choose: [positions: number[]]; pause: []; accessFailure: [] }>();
const strip = useStrip();
const modal = ref<HTMLDialogElement>();
type Original = Pick<ScopeEvidence, "startMs" | "endMs" | "normalizedText">;
const subtitle = ref("");
const large = ref(false);
const body = ref<HTMLElement>();
const chosen = ref<number[]>([]);
const path = ref<Pick<Thumbnail, "startMs" | "endMs">[]>([]);
const sheet = shallowRef<Filmstrip>();
const error = ref(false);
const loading = ref(false);
const clock = (ms: number) => formatMillisToClock(ms).replace(/^00:/, "");
const interval = computed(() => path.value.at(-1));
let request: AbortController | undefined;
function reset() {
  request?.abort();
  path.value = [];
  subtitle.value = "";
  large.value = false;
  sheet.value = undefined;
  chosen.value = [];
}
function close() {
  if (modal.value?.open) modal.value.close();
  reset();
}
onDeactivated(close);
onBeforeUnmount(close);
watch([() => props.taskId, () => props.revision, () => props.disabled, () => strip?.scope.value], close);
async function load() {
  request?.abort();
  const ticket = request = new AbortController();
  const range = interval.value;
  loading.value = true;
  error.value = false;
  sheet.value = undefined;
  try {
    const result = !range && strip?.scope.value ? await strip.load()
      : await readFilmstrip(props.taskId, props.revision, ticket.signal, range?.startMs, range?.endMs);
    if (!ticket.signal.aborted) {
      if (result.revision !== props.revision) throw Error("课程已更新");
      sheet.value = result;
      if (body.value) body.value.scrollTop = 0;
    }
  } catch (reason) {
    if (ticket.signal.aborted) return;
    error.value = true;
    if (mayHaveLostCourseAccess(reason)) emit("accessFailure");
  } finally {
    if (!ticket.signal.aborted) loading.value = false;
  }
}
function open(original?: Original) {
  if (props.disabled || modal.value?.open) return;
  emit("pause");
  // The source card supplies the authorized, re-read interval. Only the
  // selected clocks go into the draft. The transcript never becomes input.
  path.value = original ? [{ startMs: original.startMs, endMs: original.endMs }] : [];
  subtitle.value = original?.normalizedText ?? "";
  chosen.value = [...props.selected];
  modal.value?.showModal();
  void load();
}
defineExpose({ open });
function navigate(tile?: Thumbnail) {
  if (tile) path.value.push({ startMs: tile.startMs, endMs: tile.endMs });
  else path.value.pop();
  if (!path.value.length) subtitle.value = "";
  void load();
  void nextTick(() => modal.value?.querySelector<HTMLElement>("h3")?.focus());
}
async function resize() {
  const root = body.value;
  const top = root?.getBoundingClientRect().top ?? 0;
  const visible = Array.from(root?.querySelectorAll<HTMLElement>(".tile") ?? [])
    .find(el => el.getBoundingClientRect().bottom > top);
  const atStart = root?.scrollTop === 0;
  large.value = !large.value;
  await nextTick();
  if (visible && root && !atStart) root.scrollTop += visible.getBoundingClientRect().top - top;
}
function toggle(at: number) {
  if (chosen.value.includes(at)) chosen.value = chosen.value.filter(ms => ms !== at);
  else if (chosen.value.length < props.limit) chosen.value.push(at);
}
function accept() {
  if (!props.disabled) emit("choose", [...chosen.value]);
  close();
}
</script>

<template>
  <button class="picker-launch" type="button" :disabled="disabled" @click="open()"><Grid width="15" aria-hidden="true" />浏览画面</button>
  <Teleport to="body">
    <dialog class="picker" ref="modal" aria-label="浏览课程画面" @close="reset">
      <header>
        <h3 tabindex="-1">{{ interval ? clock(interval.startMs) + " – " + clock(interval.endMs) : "整课画面" }}</h3>
        <button v-if="path.length" class="back" type="button" @click="navigate()" :disabled="loading"><ArrowLeft />{{ subtitle && path.length === 1 ? "整课画面" : "返回上层" }}</button>
        <button class="exit" type="button" aria-label="取消选择画面" @click="close"><Close /></button>
      </header>
      <div class="instructions">
        <p>点图选择，按选取顺序对比。浏览时不调用模型。</p>
        <button v-if="sheet" type="button" class="size" :aria-pressed="large" @click="resize">{{ large ? "缩略图" : "大图查看" }}</button>
      </div>
      <div ref="body" class="body" :aria-busy="loading">
        <blockquote v-if="subtitle"><strong>对照原文</strong>{{ subtitle }}</blockquote>
        <div v-if="loading" role="status" class="state">正在读取视频画面…</div>
        <div v-else-if="error" role="alert" class="state">暂时无法读取这段画面。也可以暂停视频，直接选当前帧。
          <button type="button" @click="load">重新读取</button>
        </div>
        <div v-else-if="sheet" class="grid" :class="{ large }">
          <div class="tile" v-for="tile in sheet.items" :key="tile.atMs">
            <button class="frame" type="button" :aria-label="'画面 ' + frameClock(tile.atMs)" :aria-pressed="chosen.includes(tile.atMs)"
              :disabled="!chosen.includes(tile.atMs) && chosen.length >= limit" @click="toggle(tile.atMs)">
              <img :src="'data:image/jpeg;base64,' + tile.jpeg" alt="" />
              <time>{{ frameClock(tile.atMs) }}</time>
              <b v-if="chosen.includes(tile.atMs)">{{ chosen.indexOf(tile.atMs) + 1 }}</b>
            </button>
            <button type="button" v-if="tile.expandable" class="zoom" @click="navigate(tile)" :aria-label="'细看 ' + clock(tile.startMs) + ' 至 ' + clock(tile.endMs)">
              <ZoomIn />细看这一段
            </button>
          </div>
        </div>
      </div>
      <footer>
        <div class="chosen" aria-live="polite">
          <span>已选 {{ chosen.length }} / {{ limit }}</span>
          <button v-for="at in chosen" :key="at" type="button" @click="toggle(at)" :aria-label="'取消 ' + frameClock(at)">{{ frameClock(at) }} ×</button>
        </div>
        <button type="button" class="accept" :disabled="disabled || (!chosen.length && !selected.length)" @click="accept">
          {{ chosen.length || !selected.length ? "用这些画面" : "清空选择" }}
        </button>
      </footer>
    </dialog>
  </Teleport>
</template>

<style scoped>
.picker-launch { flex: none; display: inline-flex; align-items: center; gap: 4px; padding: 5px 8px; font: inherit; color: var(--color-brand); background: var(--color-surface); border: 1px solid var(--color-border); border-radius: var(--radius-md); cursor: pointer; }
.picker-launch:not(:disabled):hover { border-color: var(--color-brand); }
.picker-launch:disabled { cursor: default; opacity: .55; }
.picker { box-sizing: border-box; width: min(920px, 96vw); max-height: 94dvh; border: none; border-radius: 18px; color: var(--color-ink); background: white; padding: 0; overflow: hidden; }
.picker[open] { display: flex; flex-direction: column; }
.picker::backdrop { background: rgb(12 24 48 / 62%); }
header, footer, .chosen, .picker button { display: flex; align-items: center; gap: 8px; }
header, footer { padding: 14px 20px; }
h3 { font-size: 18px; margin: 0; outline: none; }
.picker button { font: inherit; border: 0; padding: 0 8px; background: none; font-weight: 600; color: var(--color-brand-strong);
  cursor: pointer; font-size: 14px; min-height: 40px; justify-content: center; border-radius: 8px; }
.picker button:disabled { cursor: default; opacity: .56; }
.picker button:hover:enabled { background: var(--color-brand-soft); }
.picker svg { width: 17px; flex: none; }
.exit { margin-left: auto; }
.instructions { display: flex; align-items: center; gap: 8px; justify-content: space-between; margin: -6px 20px 8px; }
.instructions .size { flex: none; }
p { margin: 0; color: var(--color-ink-soft); line-height: 1.55; font-size: 14px; }
blockquote { margin: 0 0 12px; padding: 8px 12px; font-size: 14px; background: var(--color-brand-soft); border-radius: 8px; line-height: 1.6; overflow-wrap: anywhere; }
blockquote strong { color: var(--color-brand-strong); margin-right: 8px; }
.body { overflow-y: auto; overscroll-behavior: contain; padding: 4px 20px 16px; }
.state { display: grid; place-items: center; align-content: center; gap: 10px; min-height: 26vh; }
.grid { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 12px; }
.grid.large { grid-template-columns: minmax(0, 640px); justify-content: center; }
.tile { min-width: 0; }
.picker .frame { position: relative; overflow: hidden; background: #0c1220; aspect-ratio: 16/9; width: 100%; padding: 0; border: 1px solid var(--color-border); border-radius: 10px; }
.frame img { display: block; width: 100%; height: 100%; object-fit: contain; }
.frame[aria-pressed=true] { border-color: #078364; box-shadow: 0 0 0 2px #078364; }
.frame time, .frame b { position: absolute; color: white; font-size: 12px; }
.frame time { bottom: 6px; right: 7px; padding: 2px 5px; background: rgb(7 14 28 / 84%); border-radius: 5px; }
.frame b { top: 6px; left: 7px; width: 24px; line-height: 24px; background: #086854; border-radius: 50%; }
.picker .zoom { font-size: 13px; width: 100%; }
footer { justify-content: space-between; border-top: 1px solid var(--color-border); }
.chosen { flex-wrap: wrap; gap: 6px; font-size: 13px; }
.chosen button { background: #daf5ed; color: #075d4e; min-height: 34px; font-variant-numeric: tabular-nums; }
.picker .accept { flex: none; color: white; background: var(--color-brand); padding: 10px 16px; min-height: 44px; }
.picker .accept:hover:enabled { background: var(--color-brand-strong); }
@media(max-width: 680px) {
  .grid { grid-template-columns: repeat(2,minmax(0,1fr)); }
  .body { padding: 4px 12px 10px; }
  h3 { font-size: 16px; }
  header, footer { padding: 10px 12px; }
  .instructions { margin: 0 12px 8px; }
  p { font-size: 13px; }
  .picker .back { font-size: 13px; padding: 0 2px; gap: 2px; }
  footer { display: grid; grid-template-columns: 1fr; justify-content: stretch; }
  .chosen { min-height: 34px; }
  .chosen button { font-size: 12px; padding: 0 5px; }
}
</style>
