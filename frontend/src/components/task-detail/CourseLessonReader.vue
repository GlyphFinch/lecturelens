<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { Search, Tickets, List, Aim } from "@element-plus/icons-vue";
import SparkIcon from "../ui/SparkIcon.vue";
import { lessonKey, readLesson, writeLesson } from "./lessonSession";
import { useTranscriptWindow } from "./useTranscriptWindow";
import { usePlan } from "./learningPlan";
import type { ReviewMark } from "../../api/learningPlan";
import PassageSummary from "./PassageSummary.vue";
import { resolvePassage } from "./resolvePassage";
import type { PassageLine, PracticeRequest } from "../../api/study";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import CourseChaptersPanel from "../CourseChaptersPanel.vue";
import type { ResultSubtitleSegment, TaskResultResponse } from "../../types/result";
import { formatMillisToClock } from "../../utils/time";
import { validPosition } from "./courseLocation";
import { createTimeIndex, isValidTimeRange } from "../../utils/timeIndex";

const props = defineProps<{ demo?: boolean; userId?: number; taskId: string; result: TaskResultResponse | null; position: number;
  split?: boolean; preparing?: boolean; readOnly?: boolean; allowPractice?: boolean; demoTranslations?: boolean; loading: boolean; error: string; mobile: boolean; visible: boolean }>();
const emit = defineEmits<{ language: [value: "original" | "zh" | "both"]; history: []; seek: [milliseconds: number]; ask: [milliseconds?: number, source?: string]; retry: []; practice: [request: PracticeRequest]; accessFailure: [] }>();
const preference = ref<"original" | "zh" | "both">("zh");
const readerView = ref<"transcript" | "chapters" | "materials">("transcript");
const chaptersOpen = computed(() => readerView.value === "chapters");
const reading = computed(() => readerView.value === "transcript");
const learning = computed(() => props.result?.learningPackage);
const following = ref(true);
const selected = ref<number>();
const transcriptTab = ref<HTMLButtonElement>();
function canFocus(row: ResultSubtitleSegment) {
  return validPosition(row.startMillis) && isValidTimeRange(row.startMillis, row.endMillis) && !!row.sourceText.trim();
}
function selectLine(row: ResultSubtitleSegment) {
  if (window.getSelection()?.type === "Range") return;
  selected.value = selected.value === row.segmentIndex ? undefined : row.segmentIndex;
  following.value = false;
}
function ask(row: ResultSubtitleSegment) {
  selected.value = row.segmentIndex;
  if (row !== current.value) following.value = false;
  if (canFocus(row)) emit("ask", row.startMillis, row.sourceText);
  else emit("ask");
}
const list = ref<HTMLElement>();
const rows = computed(() => {
  const translations = new Map((props.result?.translations ?? []).map(row => [row.segmentIndex, row]));
  return (props.result?.subtitles ?? []).map((row, order) => {
    const translation = translations.get(row.segmentIndex);
    const aligned = translation?.startMillis === row.startMillis && translation?.endMillis === row.endMillis;
    return { ...row, order, translation: aligned ? translation.translatedText : undefined };
  });
});
const plan = usePlan();
const reviewAt = computed(() => {
  const result = new Map<number, ReviewMark>();
  // Personal review is available even when translation is a local demo.
  if (!plan?.enabled.value || props.readOnly || props.result?.taskId !== props.taskId ||
    plan.owner.value !== props.userId || plan.task.value !== props.taskId || !plan.marks.value.length) return result;
  // The transcript has intervals but no evidence ids. Never approximate a
  // missing address with a neighbouring line or choose between tied rows.
  const key = (start: number, end: number) => start + "/" + end;
  const index = new Map<string, number | undefined>();
  for (const row of rows.value) {
    if (!canFocus(row)) continue;
    const time = key(row.startMillis, row.endMillis);
    index.set(time, index.has(time) ? undefined : row.segmentIndex);
  }
  for (const mark of plan.marks.value) {
    if (mark.source_type !== "SUBTITLE") continue;
    const id = index.get(key(mark.start_ms, mark.end_ms));
    if (id !== undefined && !result.has(id)) result.set(id, mark);
  }
  return result;
});
function recallLine(row: ResultSubtitleSegment) {
  const mark = reviewAt.value.get(row.segmentIndex);
  if (mark) plan?.recall(mark);
}
// The local mock returns alignment placeholders, not translations of the lecture.
const translated = computed(() => !props.demoTranslations && rows.value.some(row => row.translation));
const language = computed(() => translated.value ? preference.value : "original");
const query = ref("");
const searchBox = ref<HTMLInputElement>();
async function findTerm(term: string) {
  readerView.value = "transcript";
  query.value = term;
  await nextTick();
  searchBox.value?.focus();
  await reveal(0);
}
function showTranscript() {
  readerView.value = "transcript";
  resume();
}
defineExpose({ findTerm, showTranscript });
watch(language, value => emit("language", value), { immediate: true });
const keyword = computed(() => query.value.trim().toLowerCase());
const matches = computed(() => keyword.value ? rows.value.filter(row =>
  row.sourceText.toLowerCase().includes(keyword.value)
  || (translated.value && row.translation?.toLowerCase().includes(keyword.value))) : rows.value);
const estimated = computed(() => rows.value.some(row => row.estimatedTiming));
const { first, rendered, spacers, reveal, onScroll } = useTranscriptWindow(list, matches,
  computed(() => translated.value && (language.value === "both" || !!keyword.value)));
const searchPattern = computed(() => new RegExp("(" + query.value.trim().replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "i"));
const resolving = ref<number>();
const passageError = ref("");
let generation = 0;
function resetPassage() {
  generation++;
  resolving.value = undefined;
  passageError.value = "";
}
onBeforeUnmount(resetPassage);
watch([() => props.taskId, () => props.visible, rows, keyword], resetPassage);
const summary = ref<{ revision: number; sources: PassageLine[]; anchorId: string }>();
watch([rows, () => props.userId], () => { summary.value = undefined; });
async function prepare(row: ResultSubtitleSegment, summarize = false) {
  const taskId = props.taskId, currentRequest = ++generation;
  resolving.value = row.segmentIndex;
  passageError.value = "";
  try {
    const passage = await resolvePassage(taskId, row);
    if (generation !== currentRequest) return;
    if (!passage) {
      passageError.value = "这句原文已变化，请重新加载字幕后再选。";
      return;
    }
    if (summarize) {
      summary.value = passage;
      return;
    }
    emit("practice", { ...passage, taskId, origin: "subtitle", anchorMs: row.startMillis,
      question: "用这段课里的方法出一道新例题，让我解释关键一步。" });
  } catch (failure) {
    if (generation !== currentRequest) return;
    passageError.value = (failure as { response?: { status?: number } })?.response?.status === 503
      ? "练习服务暂不可用，请稍后再试。" : "暂时无法核对这段原文，请重新加载字幕后再试。";
    if (mayHaveLostCourseAccess(failure)) emit("accessFailure");
  } finally {
    if (generation === currentRequest) resolving.value = undefined;
  }
}
const index = computed(() => createTimeIndex(rows.value, row => row.startMillis, row => row.endMillis));
const current = computed(() => index.value(props.position));
const filteredOut = computed(() => keyword.value && current.value && !matches.value.includes(current.value));
const readerKey = computed(() => lessonKey(props.userId, props.taskId, "reader"));
type SavedLine = { index: number; start: number; end: number; text: string; offset: number };
let manual: SavedLine | undefined;
function rememberLine() {
  const position = onScroll();
  if (keyword.value || !props.visible || !reading.value || !position) return;
  const line = rows.value[position.index];
  manual = !following.value && line ? {
    ...position, start: line.startMillis, end: line.endMillis, text: line.sourceText,
  } : undefined;
  writeLesson(readerKey.value, { language: preference.value, line: manual });
}
function restoreLine(anchor?: SavedLine) {
  if (!anchor || !Number.isSafeInteger(anchor.index) || !Number.isFinite(anchor.offset)) return;
  const row = rows.value[anchor.index];
  // A changed transcript must never restore a pixel offset on an unrelated line.
  if (!row || row.startMillis !== anchor.start || row.endMillis !== anchor.end || row.sourceText !== anchor.text) return;
  following.value = false;
  void reveal(anchor.index, anchor.offset);
}
watch([readerKey, rows, () => props.visible], async () => {
  const saved = readLesson(readerKey.value);
  if (["original", "zh", "both"].includes(saved?.language)) preference.value = saved.language;
  await nextTick();
  if (props.visible && !keyword.value && reading.value) restoreLine(saved?.line);
}, { immediate: true });
const panelKey = computed(() => lessonKey(props.userId, props.taskId, "reader-view"));
watch(panelKey, key => {
  const panel = readLesson(key);
  readerView.value = panel === "chapters" || (panel === "materials" && learning.value) ? panel : "transcript";
}, { immediate: true });
watch(readerView, value => writeLesson(panelKey.value, value));
watch([following, preference], () => nextTick(rememberLine), { flush: "post" });
const clock = (time: number) => formatMillisToClock(time).replace(/^00:/, "");
function showCurrent() {
  if (!reading.value || keyword.value || !following.value || !props.visible || !current.value) return;
  void reveal(current.value.order);
}
watch(keyword, value => {
  selected.value = undefined;
  if (!value) {
    if (following.value) showCurrent();
    else restoreLine(manual);
  }
});
watch([current, language, reading, () => props.visible], showCurrent, { flush: "post" });
watch(list, (element, _, onCleanup) => {
  if (!element) return;
  const observer = new ResizeObserver(showCurrent);
  observer.observe(element);
  onCleanup(() => observer.disconnect());
}, { flush: "post" });
function pauseForKey(event: KeyboardEvent) {
  if (event.altKey || event.ctrlKey || event.metaKey) return;
  if (["ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"].includes(event.key)) following.value = false;
  if (event.key === "Home" || event.key === "End") {
    // Native End targets the old estimated height before the final lines are rendered.
    event.preventDefault();
    list.value?.focus({ preventScroll: true });
    if (event.key === "Home") void reveal(0);
    else if (matches.value.length) void reveal(matches.value.length - 1, Infinity);
  }
}
function resume() {
  query.value = "";
  selected.value = undefined;
  following.value = true;
  void showCurrent();
}
function seek(milliseconds: number) {
  if (chaptersOpen.value) {
    readerView.value = "transcript";
    transcriptTab.value?.focus({ preventScroll: true });
  }
  selected.value = undefined;
  following.value = true;
  emit("seek", milliseconds);
  void showCurrent();
}
</script>
<template>
  <div class="lesson-reader" :class="{ 'is-split': split }">
    <section class="lesson-transcript" aria-label="字幕与章节">
      <header>
        <div class="views">
          <button ref="transcriptTab" type="button" :aria-pressed="reading" @click="readerView = 'transcript'"><Tickets />字幕</button>
          <button type="button" aria-label="查看全部章节" :aria-pressed="chaptersOpen" @click="readerView = 'chapters'"><List />章节</button>
          <button v-if="learning" type="button" :aria-pressed="readerView === 'materials'" @click="readerView = 'materials'">摘要与术语</button>
        </div>
        <template v-if="reading">
          <small v-if="demoTranslations">原文 · 演示模式不翻译</small>
          <small v-else-if="translated && keyword">搜索结果 · 双语</small>
          <div v-else-if="translated" class="language" role="group" aria-label="字幕语言">
            <button v-for="(label, key) in { original: '原文', zh: '中文', both: '双语' }" :key="key" type="button"
              :aria-pressed="language === key" @click="preference = key">{{ label }}</button>
          </div>
        </template>
      </header>
      <CourseChaptersPanel compact :position="position" :task-id="taskId" v-show="chaptersOpen" @seek="seek" />
      <div v-if="readerView === 'materials' && learning" class="materials" tabindex="0">
        <h3>{{ learning.excerptOnly ? '课程摘录' : '本课摘要' }}</h3>
        <p v-if="learning.excerptOnly" role="status">自动摘要未通过校验。以下是课程片段，建议结合字幕阅读。</p>
        <p v-if="!learning.excerptOnly || !learning.keyPoints?.length">{{ learning.summary || "尚无摘要" }}</p>
        <ol v-if="learning.keyPoints?.length"><li v-for="point in learning.keyPoints" :key="point.index">{{ point.text }}</li></ol>
        <details v-for="item in learning.glossary" :key="item.term">
          <summary>{{ item.term }} {{ item.translation }}</summary><p>{{ item.definition }}</p>
        </details>
        <details v-for="pair in learning.qa" :key="pair.question"><summary>{{ pair.question }}</summary><p>{{ pair.answer }}</p></details>
      </div>
      <div v-show="reading" class="transcript-column">
      <el-skeleton v-if="loading && !rows.length" :rows="3" animated aria-label="正在加载字幕" />
      <p v-else-if="error" role="alert">字幕暂时无法加载。 <button type="button" @click="emit('retry')">重试加载</button></p>
      <p v-else-if="!rows.length" role="status">
        {{ preparing || !result ? '正在准备字幕，可以先看视频。' : '这节课暂时没有可用字幕。' }}
        <button v-if="result && !preparing && !readOnly && !demo" type="button" @click="emit('ask')">打开助手</button>
      </p>
      <template v-if="rows.length">
        <div class="search">
          <Search aria-hidden="true" />
          <input ref="searchBox" type="search" v-model="query" aria-label="搜索字幕" :placeholder="translated ? '搜索原文或译文' : '搜索字幕原文'" />
          <small v-if="!keyword && estimated" title="部分字幕按音频区间或语速定位，回看时可能存在偏差。">含估算时间</small>
          <small v-if="keyword" role="status">{{ matches.length ? matches.length + ' 处匹配' : '未找到匹配字幕' }}</small>
          <button v-if="query" type="button" @click="query = ''">清除</button>
        </div>
        <div v-if="filteredOut || (!following && !keyword)" class="follow">
          <button type="button" @click="resume"><Aim />{{ filteredOut ? '清除筛选并定位' : '回到当前句' }}</button>
        </div>
        <PassageSummary v-if="summary" :key="summary.anchorId" v-bind="summary" :task-id="taskId"
          :demo="!!demo" :user-id="userId" @close="summary = undefined" @history="emit('history')"
          @seek="seek" @access-failure="emit('accessFailure')" />
        <p v-if="passageError" role="alert">{{ passageError }} <button type="button" @click="emit('retry')">重新加载</button></p>
        <div ref="list" :style="spacers" @scroll.passive="rememberLine" class="lesson-transcript__list" tabindex="0" aria-label="课程字幕片段"
          @wheel.passive="following = false" @touchmove.passive="following = false"
          @pointerdown.self="following = false" @keydown="pauseForKey">
          <article v-for="(row, i) in rendered" :key="row.segmentIndex" :aria-posinset="first + i + 1"
            :aria-setsize="matches.length" :data-current="row === current" :data-selected="row.segmentIndex === selected">
            <div v-if="validPosition(row.startMillis)" class="line-position">
              <button type="button" class="timestamp" :aria-label="`回看 ${clock(row.startMillis)}`"
                @click="seek(row.startMillis)">{{ clock(row.startMillis) }}</button>
              <button v-if="reviewAt.has(row.segmentIndex)" type="button" class="recall-mark"
                :aria-label="(reviewAt.get(row.segmentIndex)?.due_now ? '复习到期问题 ' : '巩固这一段 ') + clock(row.startMillis)"
                @click="recallLine(row)">{{ reviewAt.get(row.segmentIndex)?.due_now ? "复习" : "巩固" }}</button>
            </div>
            <span v-else>—</span>
            <div>
              <div class="sentence" role="button" tabindex="0" :aria-pressed="selected === row.segmentIndex"
                @click="selectLine(row)" @keydown.enter.prevent="selectLine(row)" @keydown.space.prevent="selectLine(row)">
              <p v-if="translated && (language !== 'original' || keyword) && row.translation">
                <template v-if="keyword">
                  <template v-for="(part, i) in row.translation.split(searchPattern)" :key="i">
                    <mark v-if="i % 2">{{ part }}</mark><template v-else>{{ part }}</template>
                  </template>
                </template>
                <template v-else>{{ row.translation }}</template>
              </p>
              <p v-if="language !== 'zh' || !row.translation || keyword" class="transcript-original" :class="{ secondary: translated && (language === 'both' || keyword) && row.translation }" :lang="row.language || undefined">
                <template v-if="keyword">
                  <template v-for="(part, i) in row.sourceText.split(searchPattern)" :key="i">
                    <mark v-if="i % 2">{{ part }}</mark><template v-else>{{ part }}</template>
                  </template>
                </template>
                <template v-else>{{ row.sourceText }}</template>
              </p>
              </div>
              <div v-if="!readOnly" class="line-tools" :class="{ revealed: keyword || row === current || selected === row.segmentIndex }">
                <button type="button" class="ask" :aria-label="canFocus(row) ? '问这一段 ' + clock(row.startMillis) : '就本课提问'"
                  @click="ask(row)"><SparkIcon /> {{ canFocus(row) ? '问这句' : '就本课提问' }}</button>
                <button v-if="allowPractice && canFocus(row)" type="button" class="ask practice"
                  :aria-label="'练这一段 ' + clock(row.startMillis)" :disabled="resolving !== undefined" @click="prepare(row)">{{ resolving === row.segmentIndex ? '核对原文…' : '练这一段' }}</button>
                <button v-if="userId && canFocus(row)" class="ask" type="button" :disabled="resolving !== undefined"
                  :aria-label="'总结这一段 ' + clock(row.startMillis)" @click="prepare(row, true)">总结本段</button>
                <small v-if="!canFocus(row)">缺少有效时间或原文，无法绑定这句。</small>
              </div>
            </div>
          </article>
        </div>
      </template>
      </div>
    </section>
  </div>
</template>
<style scoped>
.lesson-reader { min-width: 0; margin-top: 14px; }
header, .views, .language, .search, .line-tools, button { display: flex; align-items: center; }
header { justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
button { gap: 6px; background: transparent; border: none; padding: 0; font: inherit; cursor: pointer; color: var(--color-brand-strong); }
button:disabled { opacity: .6; cursor: wait; }
svg { width: 16px; height: 16px; }
.views, .language { border-radius: 10px; border: 1px solid var(--color-border); background: var(--color-surface); padding: 3px; }
.views button, .language button { color: var(--color-ink-soft); border-radius: 7px; font-size: 14px; padding: 6px 11px; }
button[aria-pressed=true] { color: var(--color-brand-strong); background: var(--color-brand-soft); font-weight: 650; }
.search { position: relative; gap: 8px; margin-bottom: 8px; font-size: 14px; }
.search svg { position: absolute; left: 11px; color: var(--color-ink-muted); pointer-events: none; }
.search input { flex: 1; min-width: 0; padding: 9px 8px 9px 34px; border-radius: 10px; border: 1px solid var(--color-border); background: var(--color-surface); color: inherit; font: inherit; }
.search input::-webkit-search-cancel-button { display: none; }
.follow { display: flex; justify-content: end; font-size: 13px; margin-bottom: 6px; }
.follow button { padding: 5px; }
.materials, .lesson-transcript__list, .lesson-reader :deep(.chapter-rail) {
  position: relative; max-height: clamp(210px, 30dvh, 400px); overflow-y: auto; overflow-anchor: none;
  overscroll-behavior: contain; scrollbar-width: thin; background: var(--color-surface); border-radius: 12px;
}
.materials { padding: 14px 18px; line-height: 1.75; overflow-wrap: anywhere; }
.materials h3 { font-size: 16px; margin: 0 0 6px; }
.materials ol { padding-inline-start: 20px; }
.materials details { border-top: 1px solid var(--color-border); padding: 9px 0; }
.materials summary { cursor: pointer; font-weight: 600; color: var(--color-brand-strong); }
article { display: grid; grid-template-columns: 48px minmax(0, 1fr); gap: 8px; border-inline-start: 3px solid transparent; padding: 12px; }
.lesson-transcript__list::before, .lesson-transcript__list::after { content: ""; display: block; }
.lesson-transcript__list::before { height: var(--lines-above); }
.lesson-transcript__list::after { height: var(--lines-below); }
article:not([aria-posinset="1"]) { border-top: 1px solid var(--color-border); }
article[data-current=true] { border-inline-start-color: var(--color-brand); background: var(--color-brand-soft); }
article[data-selected=true] { box-shadow: inset 0 0 0 1px #85aeff; border-radius: 9px; }
article[data-selected=true]:not([data-current=true]) { background: #f5f9ff; }
.sentence { cursor: pointer; border-radius: 4px; }
.sentence:hover { color: var(--color-brand-strong); }
mark { color: #653600; background: #ffe49b; border-radius: 3px; }
p { margin: 0; line-height: 1.65; font-size: 15px; overflow-wrap: anywhere; }
small, .transcript-original.secondary { color: var(--color-ink-soft); }
.transcript-original.secondary { margin-top: 4px; font-size: 14px; }
.timestamp { align-self: start; font-size: 13px; min-height: 25px; font-weight: 650; font-variant-numeric: tabular-nums; }
.recall-mark { color: #086353; background: #dff5ee; font-size: 13px; font-weight: 650; border-radius: 6px;
  min-height: 32px; margin-top: 4px; padding-inline: 9px; }
.recall-mark:hover { background: #c9eee4; }
.line-tools { display: none; gap: 18px; flex-wrap: wrap; margin-top: 4px; }
.line-tools.revealed, article:focus-within .line-tools { display: flex; }
.ask { font-size: 13px; font-weight: 600; padding-block: 5px; }
.ask:hover, .timestamp:hover, .follow button:hover { text-decoration: underline; text-underline-offset: 3px; }
@media (max-width: 1024px) {
  .lesson-reader { margin: 0; padding-top: 12px; }
  .materials, .lesson-transcript__list, .lesson-reader :deep(.chapter-rail) { max-height: max(220px, 100dvh - var(--lesson-sticky-height) - 132px); }
  .language button, .views button { min-height: 34px; font-size: 13px; padding-inline: 8px; }
  .search input { font-size: 16px; }
  .ask, .search button { min-height: 40px; }
  article { padding: 10px 7px; }
  .line-tools { gap: 8px 16px; }
}
@media (max-width: 360px) {
  .views svg { display: none; }
}
@media (min-width: 1025px) {
  .lesson-reader.is-split,
  .lesson-reader.is-split .lesson-transcript,
  .lesson-reader.is-split .transcript-column {
    display: flex; flex-direction: column; flex: 1 0 auto;
  }
  .lesson-reader.is-split .lesson-transcript__list {
    min-height: 122px; flex: 1 1 0; max-height: none;
  }
}
</style>
