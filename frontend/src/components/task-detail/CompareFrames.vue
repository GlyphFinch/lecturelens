<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onDeactivated, ref, watch } from "vue";
import { Close, CopyDocument, VideoPlay, ZoomIn } from "@element-plus/icons-vue";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import type { Citation } from "../../api/study";
import type { TutorTurn } from "../../api/tutor";
import { fetchTutorFrame } from "../../api/tutorFrame";
import { frameClock } from "../../utils/time";
import SelectedArea from "./SelectedArea.vue";
import FrameTranscript from "./FrameTranscript.vue";

const props = defineProps<{
  taskId: string; revision: number; frames: NonNullable<TutorTurn["observed_frames"]>; citations: Citation[];
  region?: Citation["region"];
  speech?: TutorTurn["aligned_speech"];
}>();
const emit = defineEmits<{ pause: []; replay: [frame: Citation]; listen: [source: Citation]; accessFailure: [] }>();
const modal = ref<HTMLDialogElement>();
const images = ref<string[]>([]);
const loading = ref(false);
const failed = ref(false);
const focus = ref<number>();
const zoomed = ref(false);
const cited = computed(() => new Set(props.citations.map(c => c.evidence_id)));
const current = computed(() => focus.value == null ? undefined : props.frames[focus.value]);
let request: AbortController | undefined;

function clear() {
  request?.abort();
  for (const url of images.value) URL.revokeObjectURL(url);
  images.value = [];
  focus.value = undefined;
  zoomed.value = false;
}
function close() {
  if (modal.value?.open) modal.value.close();
  clear();
}
onBeforeUnmount(close);
onDeactivated(close);
watch([() => props.taskId, () => props.revision, () => props.frames.map(f => [f.evidence_id, f.start_ms]).join("|")], close);
async function load() {
  clear();
  const ticket = request = new AbortController();
  loading.value = true;
  failed.value = false;
  try {
    // Each image is re-read by digest. Serial decoding leaves capacity
    // for other students and prevents partial comparisons on a stale turn.
    for (const frame of props.frames) {
      const blob = await fetchTutorFrame(props.taskId, frame.evidence_id, props.revision, frame.start_ms, ticket.signal);
      if (ticket.signal.aborted) return;
      const url = URL.createObjectURL(blob);
      images.value.push(url);
      const img = new Image();
      img.src = url;
      await img.decode();
      if (ticket.signal.aborted) return;
    }
    loading.value = false;
  } catch (reason) {
    if (ticket.signal.aborted) return;
    clear();
    loading.value = false;
    failed.value = true;
    if (mayHaveLostCourseAccess(reason)) {
      close();
      emit("accessFailure");
    }
  }
}
function open() {
  emit("pause");
  modal.value?.showModal();
  void load();
}
function replay(index: number) {
  const frame = props.frames[index];
  if (!frame || !images.value[index] || loading.value || !modal.value?.open) return;
  close();
  emit("replay", { ...frame, text: "" });
}
function listen(source: Citation) {
  if (!modal.value?.open || loading.value) return;
  close();
  emit("listen", source);
}
function lostAccess() {
  close();
  emit("accessFailure");
}
async function select(index?: number) {
  const previous = focus.value;
  focus.value = index;
  if (index == null) zoomed.value = false;
  await nextTick();
  if (index == null) modal.value?.querySelectorAll<HTMLButtonElement>(".enlarge")[previous ?? 0]?.focus();
  else modal.value?.querySelector<HTMLButtonElement>(".switch [aria-pressed=true]")?.focus();
}
function step(delta: number) {
  if (focus.value == null) return;
  void select((focus.value + delta + props.frames.length) % props.frames.length);
}
</script>

<template>
  <button type="button" class="compare" aria-haspopup="dialog" @click="open">
    <CopyDocument width="16" aria-hidden="true" />对照这 {{ frames.length }} 张画面
  </button>
  <Teleport to="body">
    <dialog class="frames" ref="modal" aria-label="画面对照" @close="!modal?.open && clear()"
      @keydown.left="step(-1)" @keydown.right="step(1)">
      <header>
        <h3>画面对照</h3>
        <button type="button" class="exit" aria-label="关闭画面对照" @click="close"><Close width="20" /></button>
      </header>
      <div v-if="loading" class="status" role="status">正在核对原片…</div>
      <div v-else-if="failed" class="status" role="alert">暂时无法核对全部画面。请检查课程是否已更新。
        <button type="button" @click="load">重新读取</button>
      </div>
      <template v-else-if="images.length">
        <div v-if="current && focus != null" class="detail">
          <div class="switch" role="group" aria-label="切换对照画面">
            <button type="button" @click="select()">并排</button>
            <button v-for="(frame, i) in frames" :key="frame.evidence_id" type="button" :aria-pressed="focus === i"
              @click="select(i)">图 {{ i + 1 }}</button>
          </div>
          <div class="viewer" tabindex="0" aria-label="放大后可以滚动查看细节" :class="{ zoomed }">
            <SelectedArea v-if="region && images[focus]" :src="images[focus]!" :region="region" :label="'图 ' + (focus + 1) + ' 选区'" />
            <img v-else :src="images[focus]" :alt="'图 ' + (focus + 1) + ' · ' + frameClock(current.start_ms)" />
          </div>
          <div class="tools">
            <button type="button" @click="zoomed = !zoomed">{{ zoomed ? "适应窗口" : "放大细节" }}</button>
            <button class="return" type="button" @click="replay(focus)">
              <VideoPlay width="16" aria-hidden="true" />回看 {{ frameClock(current.start_ms) }}
            </button>
          </div>
          <FrameTranscript v-if="speech?.length" :at="current.start_ms" :speech="speech"
            :task-id="taskId" :revision="revision" @replay="listen" @access-failure="lostAccess" />
        </div>
        <template v-else>
          <p>{{ region ? '只显示提问选区。' : '' }}按本轮选图顺序排列，点图可放大对照。<template v-if="speech?.length">字幕按时间段匹配，具体措辞可听原声核对。</template></p>
          <div class="grid" :style="{ '--frames': frames.length }">
            <figure v-for="(frame, i) in frames" :key="frame.evidence_id">
              <figcaption>
                <strong>图 {{ i + 1 }}</strong>
                <span>{{ cited.has(frame.evidence_id) ? "回答引用" : "本轮查阅" }}</span>
                <button class="return" type="button" @click="replay(i)">
                  <VideoPlay width="16" aria-hidden="true" />回看 {{ frameClock(frame.start_ms) }}
                </button>
              </figcaption>
              <button class="enlarge" type="button" :aria-label="'放大图 ' + (i + 1)" @click="select(i)">
                <SelectedArea v-if="region && images[i]" :src="images[i]!" :region="region" :label="frameClock(frame.start_ms) + ' 选区'" />
                <img v-else :src="images[i]" :alt="frameClock(frame.start_ms) + ' 的原始画面'" />
                <ZoomIn width="20" aria-hidden="true" />
              </button>
              <FrameTranscript v-if="speech?.length" :at="frame.start_ms" :speech="speech"
                :task-id="taskId" :revision="revision" @replay="listen" @access-failure="lostAccess" />
            </figure>
          </div>
        </template>
      </template>
    </dialog>
  </Teleport>
</template>

<style scoped>
button { appearance: none; display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  border: 1px solid var(--color-border); border-radius: 10px; background: var(--color-surface);
  padding: 7px 10px; min-height: 38px; font: inherit; color: inherit; cursor: pointer; }
button.compare { justify-self: start; font-size: 13px; color: var(--color-brand-strong); font-weight: 600; }
button:not(.enlarge):hover { background: var(--color-brand-soft); }
button:focus-visible { outline: 2px solid var(--color-brand); outline-offset: 2px; }
.frames { box-sizing: border-box; width: min(1460px, 96vw); max-width: 96vw; max-height: 94dvh; margin: auto;
  color: var(--color-ink); border: none; border-radius: 18px; padding: 0 20px 22px; font: inherit; font-size: 14px;
  background: var(--color-surface); overscroll-behavior: contain; }
.frames::backdrop { background: rgb(13 24 49 / .68); }
header, figcaption, .switch, .tools { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
header { position: sticky; inset-block-start: 0; z-index: 1; background: var(--color-surface); justify-content: space-between; padding: 12px 0; }
h3, figure, p { margin: 0; }
figure { min-width: 0; }
h3 { font-size: 18px; }
.exit { border: none; }
p, figcaption span, .status { color: var(--color-ink-soft); }
.status { padding: 4vh 0; text-align: center; }
.grid { display: grid; grid-template-columns: repeat(var(--frames), minmax(0, 1fr)); gap: 16px; margin-top: 12px; }
figcaption { margin-bottom: 6px; }
figcaption span { font-size: 12px; }
.return { color: var(--color-brand-strong); font-weight: 600; font-size: 13px; margin-left: auto; font-variant-numeric: tabular-nums; }
.enlarge { padding: 0; display: block; overflow: hidden; position: relative; width: 100%; cursor: zoom-in; }
.enlarge svg:not(.selected-area) { position: absolute; right: 8px; bottom: 8px; padding: 5px; border-radius: 8px; color: white; background: rgb(13 24 49 / .76); box-sizing: content-box; }
.enlarge .selected-area { max-height: 50dvh; }
img { display: block; max-height: 60dvh; width: 100%; object-fit: contain; }
.detail { display: grid; gap: 12px; grid-template-columns: minmax(0, 1fr); }
.switch { justify-content: center; }
.switch [aria-pressed=true] { color: white; background: var(--color-brand-strong); }
.viewer { overflow: auto; border-radius: 10px; border: 1px solid var(--color-border); background: #161c29; height: min(65dvh, 51vw); }
.viewer img, .viewer .selected-area { height: 100%; max-height: none; }
.viewer.zoomed img, .viewer.zoomed .selected-area { width: 200%; height: 200%; max-width: none; }
@media (max-width: 860px) {
  .grid { grid-template-columns: minmax(0,1fr); gap: 20px; }
  .frames { padding: 0 12px 16px; }
  .viewer { height: min(60dvh, 60vw); }
  button { min-height: 40px; }
}
@media (max-width: 360px) {
  button { padding-inline: 7px; }
  .switch { gap: 4px; }
}
</style>
