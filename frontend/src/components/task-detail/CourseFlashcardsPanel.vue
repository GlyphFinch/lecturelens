<script setup lang="ts">
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, ref, watch } from "vue";
import { dueCards, studyCommand, studyStatus } from "../../api/study";
import type { DueCards, StudyCommand } from "../../api/study";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import { randomUuid } from "../../utils/randomUuid";
import { formatMillisRange } from "../../utils/time";
import type { EvidenceSeekContext } from "./evidenceSeekGuard";
import CourseSourceLinks from "./CourseSourceLinks.vue";
import { lessonKey, readLesson, writeLesson } from "./lessonSession";
import { revealLessonItem } from "./lessonScroll";

const props = withDefaults(defineProps<{ taskId: string; userId?: number; lesson?: boolean; quickCards?: number; visible?: boolean }>(), { visible: true });
const emit = defineEmits<{ quickRecall: []; seek: [milliseconds: number, context: EvidenceSeekContext]; accessFailure: [] }>();
const data = ref<DueCards | null>(null);
let active = true;
onActivated(() => { active = true; resume(); });
onDeactivated(() => { active = false; clearTimeout(timer); });
const flipped = ref(false);
const loading = ref(false);
const busy = ref(false);
const enabled = ref(false);
const demoGeneration = ref(false);
const revision = ref<number>();
const flashcard = ref<HTMLElement>();
const back = ref<HTMLElement>();
const completion = ref<HTMLElement>();
const error = ref("");
const notice = ref("");
const current = computed(() => data.value?.cards[0]);
const generating = computed(() => ["queued", "running"].includes(data.value?.generation?.status ?? ""));
let epoch = 0;
let readSequence = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
const ratingLabels = { Again: "再学一次", Hard: "比较困难", Good: "想起来了", Easy: "很轻松" } as const;
type Rating = keyof typeof ratingLabels;
type Review = Required<Pick<StudyCommand, "card_id" | "rating" | "expected_version" | "request_key">> & { operation: "REVIEW_CARD" };
const reviewKey = computed(() => lessonKey(props.userId, props.taskId, "rating", revision.value));
const pendingReview = ref<Review>();
const retryable = ref(false);
const generationKey = computed(() => lessonKey(props.userId, props.taskId, "card-generation", revision.value));
const generationKeys = ref<{ session: string; request: string }>();

function saveGeneration(keys?: { session: string; request: string }) {
  generationKeys.value = keys;
  writeLesson(generationKey.value, keys);
}

function remember(command?: Review) {
  pendingReview.value = command;
  retryable.value = false;
  writeLesson(reviewKey.value, command);
}
function restore() {
  const keys = readLesson(generationKey.value);
  if (typeof keys?.session === "string" && keys.session && typeof keys.request === "string" && keys.request) {
    generationKeys.value = { session: keys.session, request: keys.request };
  }
  const row = readLesson(reviewKey.value);
  if (row?.operation !== "REVIEW_CARD" || !Object.hasOwn(ratingLabels, row.rating)
    || typeof row.request_key !== "string" || !row.request_key || typeof row.card_id !== "string"
    || !row.card_id || !Number.isSafeInteger(row.expected_version) || row.expected_version < 0) return;
  pendingReview.value = { operation: "REVIEW_CARD", card_id: row.card_id, request_key: row.request_key,
    expected_version: row.expected_version, rating: row.rating };
}
async function flip() {
  flipped.value = true;
  await nextTick();
  back.value?.focus({ preventScroll: true });
  revealLessonItem(back.value, "nearest");
}

function fail(reason: unknown) {
  if (mayHaveLostCourseAccess(reason)) {
    data.value = null; enabled.value = false; emit("accessFailure");
    error.value = "课程已更新或不可访问，请重新打开课程。";
  } else error.value = "暂时无法读取复习进度，请检查连接后重试。";
}
async function refresh() {
  const version = epoch, id = props.taskId, sequence = ++readSequence;
  clearTimeout(timer);
  error.value = "";
  retryable.value = false;
  try {
    const result = await dueCards(id);
    if (version !== epoch || sequence !== readSequence) return;
    if (result.cards.some(card => card.revision !== revision.value)) {
      data.value = null;
      error.value = "课程已更新，请重新读取复习进度。";
      return;
    }
    if (result.cards[0]?.card_id !== current.value?.card_id || result.cards[0]?.version !== current.value?.version) flipped.value = false;
    data.value = result;
    if (generationKeys.value && result.generation?.request_key === generationKeys.value.request) {
      saveGeneration();
      notice.value = "已同步生成进度。";
    }
    if (active && ["queued", "running"].includes(result.generation?.status ?? "")) timer = setTimeout(() => void refresh(), 1000);
    const command = pendingReview.value;
    if (command) {
      // A missing card may have been rescheduled or paged out of the due queue.
      // A changed version proves progress but cannot identify who rated it.
      const card = result.cards.find(row => row.card_id === command.card_id)
        ?? (await studyCommand(id, { operation: "READ_CARD", card_id: command.card_id })).card;
      if (version !== epoch || sequence !== readSequence || command !== pendingReview.value) return;
      if (card?.card_id !== command.card_id || card.revision !== revision.value || !Number.isSafeInteger(card.version)
        || card.version < command.expected_version) throw new Error("Cannot verify review");
      if (card.version === command.expected_version) retryable.value = true;
      else {
        remember();
        notice.value = "这张卡已有新的复习记录，已同步进度。";
      }
    }
  } catch (reason) { if (version === epoch && sequence === readSequence) fail(reason); }
}
async function generate() {
  if (busy.value || generating.value || !enabled.value || !demoGeneration.value || pendingReview.value || !data.value || error.value) return;
  busy.value = true; error.value = ""; notice.value = "";
  const version = epoch, id = props.taskId;
  // Both writes are idempotent. A lost response must not start a different deck after reload.
  const keys = generationKeys.value ?? { session: randomUuid(), request: randomUuid() };
  saveGeneration(keys);
  ++readSequence;
  clearTimeout(timer);
  try {
    const session = await studyCommand(id, { operation: "CREATE_SESSION", request_key: keys.session });
    if (version !== epoch) return;
    if (!session.session_id || (session.revision !== undefined && session.revision !== revision.value)) throw new Error("Invalid session");
    const { run } = await studyCommand(id, { operation: "GENERATE_CARDS", session_id: session.session_id, request_key: keys.request });
    if (version !== epoch) return;
    if (run?.request_key === keys.request && run.session_id === session.session_id) saveGeneration();
    await refresh();
  } catch (reason) {
    if (version !== epoch) return;
    if (mayHaveLostCourseAccess(reason)) fail(reason);
    else error.value = "未能确认生成进度。重新读取后可继续查看或重试。";
  }
  finally { if (version === epoch) busy.value = false; }
}
async function cancelGeneration() {
  const run = data.value?.generation;
  if (!run || busy.value) return;
  const version = epoch;
  busy.value = true;
  try {
    await studyCommand(props.taskId, { operation: "CANCEL", session_id: run.session_id, run_id: run.run_id });
    if (version === epoch) await refresh();
  } catch (reason) { if (version === epoch) fail(reason); }
  finally { if (version === epoch) busy.value = false; }
}
async function rate(rating: Rating) {
  if (!current.value || !flipped.value || busy.value || pendingReview.value) return;
  remember({ operation: "REVIEW_CARD", card_id: current.value.card_id, rating,
    expected_version: current.value.version, request_key: randomUuid() });
  await submitReview();
}
async function submitReview() {
  const command = pendingReview.value;
  if (!command || busy.value) return;
  const version = epoch, id = props.taskId;
  busy.value = true; error.value = ""; notice.value = "";
  ++readSequence;
  clearTimeout(timer);
  try {
    const { review } = await studyCommand(id, command);
    if (version !== epoch) return;
    if (review?.card_id !== command.card_id || review.request_key !== command.request_key
      || review.expected_version !== command.expected_version || review.rating !== command.rating) throw new Error("Missing review receipt");
    remember();
    // Never offer the old card again if the read following a saved review fails.
    data.value = null;
    flipped.value = false;
    notice.value = "评分已保存，下次复习时间已安排。";
    await refresh();
    await nextTick();
    if (version === epoch && active && props.visible !== false) {
      const target = flashcard.value ?? completion.value;
      target?.focus({ preventScroll: true });
      revealLessonItem(target, "nearest");
    }
  } catch (reason) {
    if (version !== epoch) return;
    if (mayHaveLostCourseAccess(reason)) { fail(reason); return; }
    const status = (reason as { response?: { status?: number } })?.response?.status;
    if (status === 409) { remember(); flipped.value = false; data.value = null; }
    await refresh();
    if (version === epoch && status === 409 && !error.value) error.value = "评分冲突，已重新读取复习进度。";
  } finally { if (version === epoch) busy.value = false; }
}
function resume() { if (active && props.visible !== false && enabled.value && !loading.value && !busy.value) void refresh(); }
watch(() => props.visible, visible => { if (visible) resume(); });
function onVisibility() { if (document.visibilityState === "visible") resume(); }
window.addEventListener("focus", resume);
document.addEventListener("visibilitychange", onVisibility);
async function initialize(reread = false) {
  const version = ++epoch;
  ++readSequence; clearTimeout(timer);
  data.value = null; flipped.value = false; busy.value = false; enabled.value = false;
  demoGeneration.value = false; retryable.value = false;
  if (!reread) { revision.value = undefined; pendingReview.value = undefined; generationKeys.value = undefined; }
  error.value = ""; notice.value = ""; loading.value = true;
  try {
    const status = await studyStatus(props.taskId);
    if (version !== epoch) return;
    enabled.value = status.enabled;
    if (status.enabled) {
      // Keep in-memory keys on a same-scope reread, even with blocked session storage.
      if (!reread || status.revision !== revision.value) {
        pendingReview.value = undefined;
        generationKeys.value = undefined;
        revision.value = status.revision;
        restore();
      }
      // The media pipeline's demo flag does not describe the Study provider.
      void studyCommand(props.taskId, { operation: "LIST" }).then(result => {
        if (version === epoch) demoGeneration.value = result.mode === "mock";
      }).catch(() => { /* Capability unknown. Leave existing reviews usable. */ });
      await refresh();
    }
  } catch (reason) { if (version === epoch) fail(reason); }
  finally { if (version === epoch) loading.value = false; }
}
watch([() => props.taskId, () => props.userId], () => initialize(), { immediate: true });
onBeforeUnmount(() => {
  epoch++; readSequence++; clearTimeout(timer);
  window.removeEventListener("focus", resume); document.removeEventListener("visibilitychange", onVisibility);
});
</script>

<template>
  <section class="flashcards" aria-labelledby="flashcards-title">
    <header>
      <h2 id="flashcards-title">闪卡复习</h2>
      <button v-if="demoGeneration" class="generate" type="button" :disabled="!enabled || busy || generating || loading || !!pendingReview || !data || !!error"
        title="使用演示模型批量生成" @click="generate">{{ generationKeys ? '重试上次生成' : '生成一组证据闪卡' }}<span aria-hidden="true">演示</span></button>
    </header>
    <div v-if="data" class="summary">
      <strong>今日待复习 {{ data.due_count }}</strong>
      <span>今日已复习 {{ data.reviewed_today }} 张 · 共 {{ data.total_count }} 张</span>
    </div>
    <p v-if="loading" role="status">正在恢复复习进度…</p>
    <p v-else-if="!enabled && !error">学习服务未启用，暂不能读取闪卡。</p>
    <p v-if="error" role="alert">{{ error }} <button type="button" :disabled="busy" @click="initialize(true)">重新读取</button></p>
    <p v-if="pendingReview && !busy && enabled && !loading" class="pending" role="status">
      上次评分「{{ ratingLabels[pendingReview.rating] }}」尚待确认。
      <button v-if="retryable" type="button" @click="submitReview">重试上次评分</button>
      <button v-else-if="!error" type="button" @click="refresh">核对进度</button>
    </p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="generating" role="status">正在生成证据闪卡… <button type="button" :disabled="busy" @click="cancelGeneration">取消生成</button></p>
    <p v-else-if="data?.generation && data.generation.status !== 'succeeded'">上次生成{{ data.generation.status === 'cancelled' ? '已取消' : '未完成' }}。</p>
    <article v-if="current" :key="current.card_id" ref="flashcard" class="card" tabindex="-1" :aria-busy="busy">
      <div class="prompt">
        <p v-if="!flipped" class="eyebrow">先回想，再翻面</p>
        <h3>{{ current.front }}</h3>
      </div>
      <div v-if="flipped" ref="back" class="back" tabindex="-1">
        <div class="solution"><span class="eyebrow">答案</span><p>{{ current.back }}</p></div>
        <CourseSourceLinks v-if="lesson" :visible="visible" :task-id="taskId" :citations="current.citations" :revision="current.revision"
          @seek="(ms, context) => emit('seek', ms, context)" @access-failure="emit('accessFailure')" />
        <details v-else-if="current.citations.length"><summary>核对课程原文 · {{ current.citations.length }} 条证据</summary>
          <blockquote v-for="citation in current.citations" :key="citation.evidence_id"><p>{{ citation.text }}</p>
            <button type="button" @click="emit('seek', citation.start_ms, { evidenceId: citation.evidence_id, revision: current.revision })">回看视频 {{ formatMillisRange(citation.start_ms, citation.end_ms) }}</button>
          </blockquote>
        </details>
        <div class="ratings" role="group" aria-label="回忆难度自评">
          <button v-for="(label, rating) in ratingLabels" :key="rating" type="button" :class="'rating-' + rating"
            :disabled="busy || !!pendingReview" @click="rate(rating)"><small>{{ rating }}</small>{{ label }}</button>
        </div>
      </div>
      <button v-else class="flip" type="button" :disabled="busy" @click="flip">翻面 · 显示答案</button>
    </article>
    <div v-else-if="data && !generating && !error && !pendingReview" ref="completion" class="empty" tabindex="-1">
      <strong>{{ data.total_count ? '当前复习已完成。' : '还没有闪卡。' }}</strong>
      <p v-if="data.next_due_at">下次到期 {{ new Date(data.next_due_at).toLocaleString() }}</p>
      <p v-else-if="!data.total_count && !quickCards && demoGeneration">在练习中把答错的选择题加入闪卡，就能在这里复习。</p>
      <template v-if="quickCards">
        <p>也可以用本课的问答和术语自测。自测进度仅保留在当前标签页，不改变复习日期。</p>
        <button type="button" class="flip" @click="emit('quickRecall')">去导学自测 · {{ quickCards }} 张</button>
      </template>
    </div>
    <p v-if="enabled && data?.total_count" class="boundary">翻面后按回忆难度自评，系统会安排下次复习。每日张数按 UTC 统计。</p>
  </section>
</template>

<style scoped>
.flashcards {
  padding: 24px; display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; min-width: 0;
  border: 1px solid var(--color-border); border-radius: var(--radius-lg); background: var(--color-surface);
}
header, .summary, .solution, .pending { display: flex; align-items: center; gap: 6px 14px; flex-wrap: wrap; }
header, .summary { justify-content: space-between; }
h2, h3, p { margin: 0; overflow-wrap: anywhere; }
h2 { font-size: 18px; }
p, blockquote, details { line-height: 1.7; font-size: 14px; }
button {
  cursor: pointer; min-height: 38px; border: 1px solid var(--color-border); border-radius: 9px;
  padding: 8px 12px; background: var(--color-surface); color: var(--color-ink); font: inherit; font-size: 14px;
}
button:disabled { cursor: default; opacity: .55; }
button:focus-visible { outline: 2px solid var(--color-brand); outline-offset: 3px; }
.generate { display: flex; align-items: center; gap: 7px; padding: 4px; border: 0; color: var(--color-brand-strong); font-size: 13px; }
.generate span { border-radius: 4px; font-size: 12px; padding: 2px 5px; color: var(--color-ink-soft); background: var(--color-surface-subtle); }
.summary, .boundary { color: var(--color-ink-soft); font-size: 13px; }
.summary strong { color: var(--color-brand-strong); font-size: 14px; }
[role=alert], .pending { color: var(--color-warning); }
[role=status]:not(.pending) { color: var(--color-ink-soft); }
.card, .back, .empty { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; scroll-margin-block: var(--lesson-sticky-height, 70px) 16px; }
.card, .empty { padding: clamp(14px, 1.4vw, 22px); border-radius: 14px; border: 1px solid var(--color-border); }
.prompt h3, .solution p { font-size: 16px; line-height: 1.7; white-space: pre-wrap; }
.prompt h3 { font-weight: 550; }
.prompt .eyebrow { margin-bottom: 12px; }
.eyebrow { color: var(--color-brand-strong); font-size: 13px; font-weight: 650; }
.solution { border-radius: 9px; padding: 10px 14px; background: var(--color-brand-soft); }
.solution p { font-size: 15px; font-weight: 600; }
.flip { background: var(--color-brand); color: white; border-color: var(--color-brand); min-height: 44px; font-weight: 650; }
.flip:hover { background: var(--color-brand-strong); }
.ratings { display: grid; grid-template-columns: repeat(auto-fit, minmax(82px, 1fr)); gap: 8px; }
.ratings button { display: flex; flex-direction: column-reverse; align-items: center; gap: 4px; padding: 9px 3px; font-weight: 650; }
.ratings small { font-size: 12px; font-weight: 500; color: var(--color-ink-soft); }
.ratings button:hover:not(:disabled) { border-color: var(--color-brand); background: var(--color-brand-soft); }
.empty { background: var(--color-surface-subtle); }
.empty p { color: var(--color-ink-soft); }
blockquote { margin: 14px 0; padding-inline-start: 14px; border-inline-start: 3px solid var(--color-brand); }
summary { cursor: pointer; }
@media (max-width: 520px) {
  .flashcards { padding: 14px; }
  .ratings { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .ratings button { min-height: 46px; flex-direction: row-reverse; justify-content: center; flex-wrap: wrap; }
}
</style>
