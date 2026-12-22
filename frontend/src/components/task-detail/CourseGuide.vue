<script setup lang="ts">
import { computed, onDeactivated, ref, toRef, watch } from "vue";
import { ArrowRight, Download, Reading, Tickets, VideoPlay, Search, MagicStick } from "@element-plus/icons-vue";
import type { TaskResultResponse } from "../../types/result";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import { type PracticeRequest } from "../../api/study";
import type { CourseChapterResponse } from "../../types/chapter";
import { useChapters } from "./lessonChapters";
import { usePlan } from "./learningPlan";
import { lessonKey, readLesson, writeLesson } from "./lessonSession";
import { chapterLine, courseCards, guideText, lessonClock } from "./guide";
import { resolvePassage } from "./resolvePassage";
import GuideRecall from "./GuideRecall.vue";

const props = defineProps<{ taskId: string; userId?: number; title: string; result: TaskResultResponse | null;
  position: number; ready: boolean; preparing: boolean; demo?: boolean; visible?: boolean }>();
const emit = defineEmits<{
  seek: [ms: number]; search: [term: string]; ask: [question: string, ms?: number];
  note: [question: string, ms?: number]; practice: [request: PracticeRequest]; accessFailure: [];
}>();
const { chapters, generating, loading, errorMessage, loadChapters, generateChapters } = useChapters(toRef(props, "taskId"));
const plan = usePlan();
const agenda = computed(() => plan?.enabled.value && !plan.answering.value ? plan.list.value : undefined);
const upcoming = computed(() => {
  const list = agenda.value;
  if (!list) return;
  if (list.unfinished) return { topic: list.unfinished.topic_id, label: "继续上次辅导" };
  const item = list.topics.find(t => t.due_now) ?? list.topics.find(t => t.needs_help);
  if (item) return { topic: item.topic_id, label: item.due_now ? "到期回想" : "回到上次的难点" };
});
const result = computed(() => props.result?.taskId === props.taskId ? props.result : null);
const pack = computed(() => result.value?.learningPackage);
const cards = computed(() => courseCards(pack.value));
const glossary = computed(() => pack.value?.glossary ?? []);
const query = ref("");
const terms = computed(() => glossary.value.filter(t => [t.term, t.definition, t.translation]
  .some(s => s?.toLowerCase().includes(query.value.trim().toLowerCase()))));
const modes = { map: "主线", points: "要点", terms: "术语", cards: "自测" };
type Mode = keyof typeof modes;
const mode = ref<Mode>("map");
const expanded = ref<number | null>();
const current = computed(() => chapters.value.find(c => c.startTimeMillis <= props.position && props.position < c.endTimeMillis));
const selected = computed(() => expanded.value === undefined ? current.value ?? chapters.value[0]
  : chapters.value.find(c => c.startTimeMillis === expanded.value));
const chapterReview = computed(() => {
  const chapter = selected.value;
  if (!chapter || !agenda.value) return;
  return plan?.marks.value.find(mark => mark.source_type === "SUBTITLE" &&
    mark.start_ms >= chapter.startTimeMillis && mark.start_ms < chapter.endTimeMillis);
});
const line = computed(() => selected.value && chapterLine(selected.value, result.value?.subtitles ?? []));
const storage = computed(() => lessonKey(props.userId, props.taskId, "guide"));
watch(storage, key => {
  const saved = readLesson(key);
  mode.value = Object.hasOwn(modes, saved?.mode) ? saved.mode : "map";
  expanded.value = Number.isSafeInteger(saved?.chapter) ? saved.chapter : undefined;
  query.value = "";
}, { immediate: true });
watch([mode, expanded], () => writeLesson(storage.value, { mode: mode.value, chapter: expanded.value }));
const problem = ref("");
const pending = ref(false);
let ticket = 0;
function cancel() {
  ticket++;
  pending.value = false;
  problem.value = "";
}
watch([selected, result, storage, mode, () => props.visible], cancel);
onDeactivated(cancel);
async function practice(chapter: CourseChapterResponse) {
  const anchor = line.value;
  if (!anchor || pending.value || !props.ready || chapter !== selected.value) return;
  const turn = ++ticket;
  pending.value = true;
  problem.value = "";
  try {
    const scope = await resolvePassage(props.taskId, anchor);
    if (ticket !== turn) return;
    if (!scope) { problem.value = "字幕已变化，请重新打开课程再选。"; return; }
    emit("practice", { ...scope, taskId: props.taskId, anchorMs: anchor.startMillis, origin: "subtitle",
      question: `用「${chapter.title}」中的方法换一个例子，让我解释关键一步。` });
  } catch (error) {
    if (ticket !== turn) return;
    if (mayHaveLostCourseAccess(error)) emit("accessFailure");
    problem.value = "无法核对本节原文，请从字幕重新选择。";
  } finally { if (ticket === turn) pending.value = false; }
}

defineExpose({ showCards: () => { if (cards.value.length) mode.value = "cards"; } });

function download() {
  const text = guideText(props.title, pack.value, chapters.value);
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
  link.download = props.title + " · 导学提纲.txt";
  try { link.click(); } finally { setTimeout(() => URL.revokeObjectURL(link.href), 0); }
}
</script>

<template>
  <section class="guide" aria-label="课程导学">
    <button v-if="upcoming" class="next" @click="plan?.show(upcoming.topic)">
      <Reading />{{ upcoming.label }}<span>{{ agenda?.ready ? agenda.ready + ' 项待复习' : '查看学习记录' }}</span><ArrowRight />
    </button>
    <header>
      <div class="modes" role="group" aria-label="导学内容">
        <button v-for="(label, id) in modes" :key="id" :aria-pressed="mode === id" @click="mode = id">{{ label }}</button>
      </div>
      <button v-if="pack || chapters.length" class="export" aria-label="下载导学提纲" title="下载导学提纲" @click="download"><Download /></button>
    </header>
    <template v-if="mode === 'map'">
      <div class="intro">
        <small><MagicStick />{{ pack?.excerptOnly ? '原文摘录 · 自动摘要未通过校验' : 'AI 导学 · 结合原课核对' }}</small>
        <h3>{{ pack?.title || title }}</h3>
        <p v-if="pack?.keyPoints?.length">{{ pack.keyPoints[0]?.text }}</p>
        <p v-else-if="pack?.summary">{{ pack.summary }}</p>
        <p v-else-if="preparing">课程材料正在准备。{{ ready ? '现在就可以读字幕、提问或记笔记。' : '可先播放视频，随手记下问题。' }}</p>
        <p v-else>暂时没有摘要。可以在字幕里选一句，核对原文后提问。</p>
        <div class="actions">
          <button v-if="ready" class="primary" @click="emit('ask', '这节课的关键问题是什么？结合课上的例子，从第一步讲起。')">让助手带我学 <ArrowRight /></button>
          <button v-if="cards.length" @click="mode = 'cards'">自测 {{ cards.length }} 张</button>
        </div>
      </div>
      <div class="section-title"><h3>章节路线</h3><small v-if="chapters.length">{{ chapters.length }} 节</small>
        <button v-if="current && selected !== current" @click="expanded = undefined">跟随播放</button>
      </div>
      <p v-if="errorMessage" role="alert">{{ errorMessage }} <button @click="loadChapters">核对已有章节</button></p>
      <p v-else-if="loading || generating" role="status">{{ generating ? "正在整理章节，可先切换到其他工具。" : "正在读取章节…" }}</p>
      <div v-else-if="!chapters.length" class="empty">
        <template v-if="ready && result?.subtitles.length && !demo">
          <p>按时间整理章节、关键词和回看位置。生成会调用课程模型，可能产生费用。</p>
          <button @click="generateChapters">生成章节</button>
        </template>
        <p v-else>{{ preparing ? "字幕就绪后可以整理章节。" : "暂无章节。" }}</p>
      </div>
      <article v-for="c in chapters" :key="c.chapterIndex" :class="{ selected: selected === c }">
        <header>
          <button class="time" :aria-current="current === c ? 'time' : undefined" :aria-label="'定位章节 ' + lessonClock(c.startTimeMillis)"
            @click="expanded = c.startTimeMillis; emit('seek', c.startTimeMillis)"><VideoPlay />{{ lessonClock(c.startTimeMillis) }}</button>
          <button class="title" :aria-expanded="selected === c" @click="expanded = selected === c ? null : c.startTimeMillis">{{ c.title }}<ArrowRight /></button>
        </header>
        <div v-if="selected === c" class="chapter">
          <p>{{ c.summary }}</p>
          <div class="keywords">
            <button v-for="word in c.keywords" :key="word" :title="'在字幕中查找 ' + word" @click="emit('search', word)"><Search />{{ word }}</button>
          </div>
          <div class="actions">
            <button v-if="ready" @click="emit('ask', '结合本节例子，解释「' + c.title + '」的关键步骤。', c.startTimeMillis)">问本节</button>
            <button @click="emit('note', '怎样用自己的话说明「' + c.title + '」？', c.startTimeMillis)">记笔记</button>
            <button v-if="ready && line && !demo" :disabled="pending" @click="practice(c)">{{ pending ? "核对原文…" : "选段练习" }}</button>
          </div>
          <button v-if="chapterReview" class="review" @click="plan?.recall(chapterReview)">
            <Reading />{{ lessonClock(chapterReview.start_ms) }} · {{ chapterReview.due_now ? '回想本节到期问题' : '巩固本节难点' }}
          </button>
          <p v-if="problem" role="alert">{{ problem }}</p>
        </div>
      </article>
    </template>
    <div v-else-if="mode === 'points' && pack" class="outline">
      <h3>{{ pack.excerptOnly ? '原文摘录 · 未生成摘要' : '整课摘要' }}</h3>
      <p>{{ pack.summary }}</p>
      <article v-for="point in pack.keyPoints" :key="point.index">
        <p>{{ point.text }}</p>
        <div class="actions">
          <button v-if="ready" @click="emit('ask', '这条要点的依据是什么？请举例解释。' + point.text)">举例讲解</button>
          <button @click="emit('note', '我怎么理解这条要点？' + point.text)">写下理解</button>
        </div>
      </article>
    </div>
    <template v-else-if="mode === 'terms' && glossary.length">
      <input v-model="query" type="search" placeholder="搜索术语、译名或解释" aria-label="筛选术语" />
      <p v-if="!terms.length">未找到这个术语。<button @click="query = ''">显示全部</button></p>
      <article v-for="term in terms" :key="term.term">
        <h3>{{ term.term }} <small v-if="term.translation !== term.term">{{ term.translation }}</small></h3>
        <p>{{ term.definition }}</p>
        <div class="actions">
          <button @click="emit('search', term.term)"><Tickets />查字幕</button>
          <button v-if="ready" @click="emit('ask', '请用课上的例子解释「' + term.term + '」，它在哪一步起作用？')">结合课程解释</button>
        </div>
      </article>
    </template>
    <GuideRecall v-else-if="mode === 'cards' && cards.length" :cards="cards" :task-id="taskId" :user-id="userId"
      @ask="emit('ask', $event)" @note="emit('note', $event)" />
    <p v-else role="status">{{ preparing ? "课程材料仍在整理，可以先看字幕。" : "本课暂时没有这类材料。" }}</p>
  </section>
</template>

<style scoped>
.guide { container-type: inline-size; font-size: 15px; line-height: 1.7; overflow-wrap: anywhere; }
.guide > header, article header, .section-title, .actions, small, .keywords, .modes, button { display: flex; align-items: center; gap: 7px; }
.guide > header { justify-content: space-between; margin-bottom: 16px; }
button { background: none; color: var(--color-brand-strong); cursor: pointer; border: 0; border-radius: 9px; font: inherit; font-size: 14px; min-height: 36px; padding: 5px 10px; justify-content: center; }
button:hover { background: var(--color-brand-soft); }
button:disabled { cursor: wait; opacity: .65; }
svg { width: 17px; flex: none; }
h3, p { margin: 0; }
h3 { font-size: 17px; line-height: 1.5; }
h3 + p { margin-top: 6px; }
p, small { color: var(--color-ink-soft); }
small { font-size: 13px; font-weight: 500; }
.modes { gap: clamp(12px, 5cqw, 28px); }
.modes button { color: var(--color-ink-soft); font-size: 15px; padding-inline: 3px; border-radius: 0; border-bottom: 2px solid transparent; }
.modes button[aria-pressed=true] { color: var(--color-brand-strong); border-color: currentColor; font-weight: 700; }
.review { margin-top: 10px; color: #0a6552; background: #e8f7f2; }
.export { border: 1px solid var(--color-border); color: var(--color-ink-soft); }
.next { width: 100%; justify-content: start; margin-bottom: 14px; background: #e8f7f2; color: #0a6552; padding: 10px; font-weight: 650; }
.next span { margin-left: auto; font-size: 13px; font-weight: 500; }
.intro { background: linear-gradient(115deg,#edf3ff,#f2f3ff 68%,#e2f5f6); border-radius: 16px; padding: 18px 20px; }
.intro small { color: var(--color-brand-strong); margin-bottom: 6px; }
.intro h3 { font-size: 19px; text-wrap: balance; }
.section-title { margin: 20px 0 8px; }
.section-title button { margin-left: auto; }
article { border-bottom: 1px solid var(--color-border); padding: 14px 0; }
article.selected { padding: 12px 14px; background: var(--color-canvas); border-radius: 12px; border: 1px solid var(--color-border); }
.title { flex: 1; text-align: left; justify-content: space-between; color: var(--color-ink); font-size: 16px; font-weight: 650; padding-inline: 3px; }
.title svg { width: 13px; }
.selected .title svg { transform: rotate(90deg); }
.time { padding-inline: 4px; flex-shrink: 0; font-variant-numeric: tabular-nums; }
.time[aria-current] { font-weight: 700; }
.chapter p { margin-top: 8px; }
.keywords, .actions { flex-wrap: wrap; margin-top: 14px; }
.keywords button { font-size: 13px; background: #e6eefc; padding: 3px 8px; gap: 4px; min-height: 30px; }
.keywords svg { width: 12px; }
.actions button, .empty button { border: 1px solid var(--color-border); background: white; }
.actions button.primary { background: var(--color-brand); color: white; border-color: transparent; }
.actions button:hover, .empty button:hover { border-color: var(--color-brand); }
input { border: 1px solid var(--color-border); border-radius: 10px; padding: 10px; font: inherit; width: 100%; }
@container (max-width: 325px) {
  .intro, article.selected { padding: 12px; }
  .actions { gap: 4px; }
  .actions button { padding-inline: 7px; }
}
@media (max-width: 1024px) { button { min-height: 42px; } }
</style>
