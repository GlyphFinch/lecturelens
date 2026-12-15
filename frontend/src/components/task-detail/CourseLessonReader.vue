<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { studyPassage, type PracticeRequest } from "../../api/study";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import CourseChaptersPanel from "../CourseChaptersPanel.vue";
import type { ResultSubtitleSegment, TaskResultResponse } from "../../types/result";
import { formatMillisToClock } from "../../utils/time";
import { createTimeIndex } from "../../utils/timeIndex";

const props = defineProps<{ taskId: string; result: TaskResultResponse | null; position: number;
  allowPractice?: boolean; demoTranslations?: boolean; loading: boolean; error: string; mobile: boolean; visible: boolean }>();
const emit = defineEmits<{ seek: [milliseconds: number]; ask: [milliseconds: number]; retry: []; practice: [request: PracticeRequest]; accessFailure: [] }>();
const preference = ref<"original" | "zh" | "both">("zh");
const chaptersOpen = ref(false);
const following = ref(true);
const list = ref<HTMLElement>();
const rows = computed(() => {
  const translations = new Map((props.result?.translations ?? []).map(row => [row.segmentIndex, row]));
  return (props.result?.subtitles ?? []).map(row => {
    const translation = translations.get(row.segmentIndex);
    const aligned = translation?.startMillis === row.startMillis && translation?.endMillis === row.endMillis;
    return { ...row, translation: aligned ? translation.translatedText : undefined };
  });
});
// The local mock returns alignment placeholders, not translations of the lecture.
const translated = computed(() => !props.demoTranslations && rows.value.some(row => row.translation));
const language = computed(() => translated.value ? preference.value : "original");
const query = ref("");
const keyword = computed(() => query.value.trim().toLowerCase());
const matches = computed(() => keyword.value ? rows.value.filter(row =>
  row.sourceText.toLowerCase().includes(keyword.value)
  || (translated.value && row.translation?.toLowerCase().includes(keyword.value))) : rows.value);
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
async function prepare(row: ResultSubtitleSegment) {
  const taskId = props.taskId, currentRequest = ++generation;
  resolving.value = row.segmentIndex;
  passageError.value = "";
  try {
    const passage = await studyPassage(taskId, row.startMillis, row.endMillis);
    if (generation !== currentRequest) return;
    const anchors = passage.sources.filter(line => line.start_ms === row.startMillis && line.end_ms === row.endMillis);
    const anchor = anchors[0];
    if (anchors.length !== 1 || !anchor || anchor.text !== row.sourceText.replace(/\s+/g, " ").trim()) {
      passageError.value = "这句原文已变化，请重新加载字幕后再选。";
      return;
    }
    emit("practice", { ...passage, taskId, origin: "subtitle", anchorMs: row.startMillis,
      anchorId: anchor.evidence_id, question: "用这段课里的方法出一道新例题，让我解释关键一步。" });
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
const clock = (time: number) => formatMillisToClock(time).replace(/^00:/, "");
async function showCurrent() {
  await nextTick();
  if (keyword.value || !following.value || !props.visible) return;
  const selected = list.value?.querySelector<HTMLElement>('[data-current="true"]');
  if (selected && list.value) list.value.scrollTop = selected.offsetTop;
}
watch(keyword, value => {
  if (list.value) list.value.scrollTop = 0;
  if (!value) void showCurrent();
});
watch([current, language, () => props.visible], showCurrent, { flush: "post" });
function seek(milliseconds: number) {
  following.value = true;
  emit("seek", milliseconds);
  void showCurrent();
}
</script>
<template>
  <div class="lesson-reader">
    <section class="lesson-transcript" aria-labelledby="lesson-transcript-title">
      <header>
        <h2 id="lesson-transcript-title">字幕</h2>
        <small v-if="demoTranslations">原文 · 演示模式不翻译</small>
        <small v-else-if="translated && keyword">搜索结果 · 双语</small>
        <div v-else-if="translated" class="language" role="group" aria-label="字幕语言">
          <button type="button" :aria-pressed="language === 'original'" @click="preference = 'original'">原文</button>
          <button type="button" :aria-pressed="language === 'zh'" @click="preference = 'zh'">中文</button>
          <button type="button" :aria-pressed="language === 'both'" @click="preference = 'both'">双语</button>
        </div>
      </header>
      <el-skeleton v-if="loading && !rows.length" :rows="3" animated aria-label="正在加载字幕" />
      <p v-else-if="error" role="alert">字幕暂时无法加载。 <button type="button" @click="emit('retry')">重试加载</button></p>
      <p v-else-if="!rows.length" role="status">{{ result ? '这节课暂时没有可用字幕。' : '正在准备字幕…' }}</p>
      <template v-if="rows.length">
        <div class="search">
          <input type="search" v-model="query" aria-label="搜索字幕" :placeholder="translated ? '搜索原文或译文' : '搜索字幕原文'" />
          <small v-if="keyword" role="status">{{ matches.length ? matches.length + ' 处匹配' : '未找到匹配字幕' }}</small>
          <button v-if="query" type="button" @click="query = ''">清除</button>
        </div>
        <p v-if="passageError" role="alert">{{ passageError }} <button type="button" @click="emit('retry')">重新加载</button></p>
        <div ref="list" class="lesson-transcript__list" tabindex="0" aria-label="课程字幕片段"
          @wheel.passive="following = false" @touchmove.passive="following = false"
          @keydown.up="following = false" @keydown.down="following = false">
          <article v-for="row in matches" :key="row.segmentIndex" :data-current="row === current">
            <button type="button" class="timestamp" :aria-label="`回看 ${clock(row.startMillis)}`"
              @click="seek(row.startMillis)">{{ clock(row.startMillis) }}</button>
            <div>
              <p v-if="translated && (language !== 'original' || keyword) && row.translation">{{ row.translation }}</p>
              <p v-if="language !== 'zh' || !row.translation || keyword" class="transcript-original" :class="{ secondary: translated && (language === 'both' || keyword) && row.translation }" :lang="row.language || undefined">{{ row.sourceText }}</p>
              <button v-if="allowPractice && row.endMillis > row.startMillis" type="button" class="ask practice"
                :aria-label="`练这一段 ${clock(row.startMillis)}`" :disabled="resolving !== undefined" @click="prepare(row)">{{ resolving === row.segmentIndex ? '核对原文…' : '练这一段' }}</button>
              <button v-if="row === current" type="button" class="ask" @click="emit('ask', row.startMillis)">✧ 问这一段</button>
            </div>
          </article>
        </div>
        <button v-if="!following && !keyword" type="button" class="resume" @click="following = true; showCurrent()">跟随播放</button>
      </template>
    </section>
    <div class="lesson-chapters">
      <button v-if="mobile" type="button" class="chapters-toggle" :aria-expanded="chaptersOpen" @click="chaptersOpen = !chaptersOpen">
        {{ chaptersOpen ? '收起章节' : '☷　查看全部章节' }} <span aria-hidden="true">{{ chaptersOpen ? '⌄' : '›' }}</span>
      </button>
      <CourseChaptersPanel compact :position="position" :task-id="taskId" v-show="!mobile || chaptersOpen" @seek="seek" />
    </div>
  </div>
</template>
<style scoped>
.lesson-reader { display: grid; grid-template-columns: minmax(0, 1.55fr) minmax(0, 1fr); gap: 20px; margin-top: 28px; }
.lesson-transcript { min-width: 0; }
header { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 9px; }
h2 { font-size: 18px; margin: 0; }
.search { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; font-size: 14px; }
.search input { flex: 1; min-width: 0; padding: 7px 10px; border-radius: 8px; border: 1px solid var(--color-border); background: var(--color-surface); color: inherit; font: inherit; }
.search input::-webkit-search-cancel-button { display: none; }
.practice { font-weight: 650; margin-right: 16px; }
.language { display: flex; padding: 2px; border-radius: 7px; background: var(--color-surface-subtle); }
button { color: var(--color-brand); font: inherit; cursor: pointer; border: 0; background: transparent; }
.language button { font-size: 13px; padding: 2px 9px; border-radius: 5px; }
.language button[aria-pressed="true"] { background: var(--color-surface); font-weight: 750; }
.lesson-transcript__list { position: relative; max-height: 176px; overflow-y: auto; overscroll-behavior: contain; scrollbar-width: thin; }
article { display: grid; grid-template-columns: 50px minmax(0, 1fr); gap: 8px; border-bottom: 1px solid var(--color-border); padding: 9px 10px; border-inline-start: 3px solid transparent; }
article[data-current="true"] { border: 0; border-inline-start: 3px solid var(--color-brand); border-radius: 10px; background: var(--color-brand-soft); }
p { margin: 0; line-height: 1.6; font-size: 14px; overflow-wrap: anywhere; }
small, .transcript-original.secondary { color: var(--color-ink-soft); }
.timestamp { align-self: start; justify-self: start; padding: 0; font-size: 13px; font-weight: 750; font-variant-numeric: tabular-nums; }
.ask, .resume { padding: 4px 0; font-size: 13px; }
.chapters-toggle { display: flex; justify-content: space-between; align-items: center; width: 100%; border: 1px solid var(--color-border); border-radius: 7px; padding: 10px 12px; min-height: 44px; font-weight: 650; }
@media (max-width: 1024px) {
  .lesson-reader { grid-template-columns: 1fr; gap: 10px; margin-top: 0; padding-top: 15px; }
  .lesson-transcript__list { max-height: 225px; }
  p { font-size: 15px; line-height: 1.55; }
  article { grid-template-columns: 46px minmax(0, 1fr); }
  .language button { min-height: 30px; }
  .search input { font-size: 16px; }
  .ask, .search button { min-height: 40px; }
}
</style>
