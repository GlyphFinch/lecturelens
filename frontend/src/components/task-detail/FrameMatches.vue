<script setup lang="ts">
import { computed, onBeforeUnmount, onDeactivated, ref, shallowRef, watch } from "vue";
import { Close, ZoomIn, ZoomOut } from "@element-plus/icons-vue";
import { searchTutorFrames, type FrameMatch } from "../../api/tutorFrame";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import { frameClock } from "../../utils/time";

const props = defineProps<{
  taskId: string; revision: number; selected: number[]; limit: number; disabled: boolean; question: string;
}>();
const emit = defineEmits<{ choose: [positions: number[]]; pause: []; accessFailure: [] }>();
const modal = ref<HTMLDialogElement>();
const frames = shallowRef<FrameMatch[]>([]);
const focused = shallowRef<FrameMatch>();
const zoom = ref(false);
const failed = ref(false);
const picked = ref<number[]>([]);
const disabled = computed(() => props.disabled || !props.question.trim());
let request: AbortController | undefined;

function reset() {
  request?.abort();
  request = undefined;
  frames.value = [];
  focused.value = undefined;
  zoom.value = failed.value = false;
  picked.value = [];
}
function close() {
  if (modal.value?.open) modal.value.close();
  reset();
}
onDeactivated(close);
onBeforeUnmount(close);
watch([() => props.taskId, () => props.revision, () => props.question,
  () => props.selected, () => props.limit, () => props.disabled], close);

async function open() {
  if (disabled.value || modal.value?.open) return;
  reset();
  emit("pause");
  modal.value?.showModal();
  const ticket = request = new AbortController();
  try {
    const rows = await searchTutorFrames(props.taskId, props.revision, props.question,
      props.selected, props.limit, ticket.signal);
    if (ticket.signal.aborted) return;
    frames.value = rows;
    picked.value = rows.map(f => f.at_ms);
    focused.value = rows.find(f => !props.selected.includes(f.at_ms)) ?? rows[0];
  } catch (error) {
    if (ticket.signal.aborted) return;
    failed.value = true;
    if (mayHaveLostCourseAccess(error)) emit("accessFailure");
  }
}
function check(at: number, enabled: boolean) {
  if (!enabled) picked.value = picked.value.filter(t => t !== at);
  else if (!picked.value.includes(at)) picked.value.push(at);
}
function confirm() {
  if (disabled.value || !picked.value.length) return;
  // Preserve the visible order when a frame was unchecked and rechecked.
  const times = frames.value.map(f => f.at_ms).filter(t => picked.value.includes(t));
  close();
  emit("choose", times);
}
</script>

<template>
  <button class="search-frames" type="button" :disabled="disabled" :title="!question ? '先输入问题' : '只在本课内查找，不调用模型'"
    @click="open">预览匹配画面</button>
  <Teleport to="body">
    <dialog class="matches" ref="modal" aria-label="预览匹配画面" @close="!modal?.open && reset()" @cancel.prevent="close">
      <header>
        <strong>确认要问的画面</strong>
        <button type="button" aria-label="关闭画面预览" @click="close"><Close width="18" aria-hidden="true" /></button>
      </header>
      <p class="explain">只按当前问题在本课查找，不调用模型。确认后，点发送才会提问。</p>
      <p v-if="failed" role="alert">未能找到可预览的画面。可调整问题中的时间或关键词，或从视频手动选帧。</p>
      <template v-else-if="focused">
        <div class="screen" :key="focused.at_ms" :class="{ enlarged: zoom }" :tabindex="zoom ? 0 : undefined">
          <img :src="'data:image/jpeg;base64,' + focused.jpeg" :alt="frameClock(focused.at_ms) + ' 课程画面'" />
        </div>
        <div class="readout">
          <span aria-live="polite">{{ frameClock(focused.at_ms) }} · {{ picked.includes(focused.at_ms) ? '已勾选' : '不发送' }}</span>
          <button type="button" @click="zoom = !zoom">
            <component :is="zoom ? ZoomOut : ZoomIn" width="16" aria-hidden="true" />{{ zoom ? "适应窗口" : "放大查看" }}
          </button>
        </div>
        <div class="choices">
          <div v-for="frame in frames" :key="frame.at_ms">
            <button type="button" :aria-pressed="focused.at_ms === frame.at_ms" :aria-label="'查看画面 ' + frameClock(frame.at_ms)"
              @click="focused = frame">
              <img :src="'data:image/jpeg;base64,' + frame.jpeg" alt="" />
              <span v-if="selected.includes(frame.at_ms)">手选</span>
            </button>
            <label>
              <input type="checkbox" :checked="picked.includes(frame.at_ms)" :aria-label="'选用画面 ' + frameClock(frame.at_ms)"
                @change="check(frame.at_ms, ($event.target as HTMLInputElement).checked)" />
              {{ frameClock(frame.at_ms) }}
            </label>
          </div>
        </div>
        <footer>
          <span>{{ picked.length ? "仅带入勾选的画面" : "请至少勾选一帧" }}</span>
          <button class="confirm" type="button" :disabled="!picked.length || disabled" @click="confirm">确认这 {{ picked.length }} 帧</button>
        </footer>
      </template>
      <p v-else role="status">正在匹配画面…</p>
    </dialog>
  </Teleport>
</template>

<style scoped>
.matches {
  padding: 16px 20px; border: 0; border-radius: 16px; color: var(--color-ink); background: white;
  width: min(880px, 94vw); max-height: 95dvh; overflow: auto; overscroll-behavior: contain; font-size: 14px;
}
.matches::backdrop { background: #0e1a30b8; }
header, .readout, footer { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
header { font-size: 17px; }
.matches button { display: flex; align-items: center; gap: 4px; padding: 7px; border: 0; border-radius: 7px;
  color: var(--color-brand); font: inherit; background: transparent; cursor: pointer; }
.matches button:hover { background: #edf3ff; }
.matches button:disabled { opacity: .55; cursor: default; }
.explain { line-height: 1.6; margin: 4px 0 12px; color: var(--color-ink-soft); }
.screen { overflow: auto; border-radius: 8px; background: #10182a; }
.screen img { display: block; width: 100%; max-height: 45dvh; object-fit: contain; }
.screen.enlarged { max-height: 45dvh; }
.screen.enlarged img { width: max(155%, 900px); max-width: none; max-height: none; }
.readout { font-variant-numeric: tabular-nums; padding: 4px 0; }
.choices { display: grid; grid-template-columns: repeat(auto-fit, minmax(0, 1fr)); gap: 12px; }
.choices button { position: relative; width: 100%; background: #10182a; padding: 0; overflow: hidden; }
.choices button[aria-pressed="true"] { outline: 2px solid var(--color-brand); outline-offset: 2px; }
.choices button:focus-visible { outline: 3px solid #855410; outline-offset: 2px; }
.choices button img { width: 100%; height: clamp(56px, 10vw, 98px); object-fit: contain; }
.choices button span { position: absolute; top: 0; left: 0; background: #062246de; color: white; padding: 2px 6px; font-size: 12px; }
.choices label { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; justify-content: center; padding: 8px 0;
  font-variant-numeric: tabular-nums; cursor: pointer; overflow-wrap: anywhere; }
input { margin: 0; width: 16px; height: 16px; accent-color: var(--color-brand); }
footer { margin-top: 4px; padding-top: 10px; border-top: 1px solid #e6eaf0; }
footer .confirm { padding: 10px 16px; color: white; background: var(--color-brand); font-weight: 600; }
footer .confirm:hover { background: #1246b2; }
@media (max-width: 560px) {
  .matches { padding: 12px; font-size: 13px; }
  .choices { gap: 9px; font-size: 12px; }
}
</style>
