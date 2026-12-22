<script setup lang="ts">
import LearningPath from "./LearningPath.vue";
import { computed, nextTick, onActivated, onBeforeUnmount, ref, watch } from "vue";
import { ArrowLeft, ArrowRight, Calendar, RefreshRight } from "@element-plus/icons-vue";
import { REFLECTION_LIMIT, canCompare, canUseRelated, changePlan, dateLabel, guidance, listTopics, planNotice, ratingNames, readTopic,
  type CoachSelection, type Observation, type Topic, type TopicHistory, type PlanList } from "../../api/learningPlan";
import type { TutorPractice } from "../../api/tutor";
import { MAX_SCOPE_SEGMENTS } from "../../api/learningScope";
import { replayContext, type EvidenceSeekContext } from "./evidenceSeekGuard";
import { randomUuid } from "../../utils/randomUuid";
import { usePlan } from "./learningPlan";
import { revealLessonItem } from "./lessonScroll";
import PlanRating from "./PlanRating.vue";
import LessonAnswer from "./LessonAnswer.vue";
import CourseSourceLinks from "./CourseSourceLinks.vue";
import CourseSourceChip from "./CourseSourceChip.vue";
import CourseSourceCard from "./CourseSourceCard.vue";
import type { Citation } from "../../api/study";

const props = defineProps<{ taskId: string }>();
const emit = defineEmits<{ coach: [selection: CoachSelection]; practice: [request: TutorPractice]; accessFailure: [];
  seek: [ms: number, context: EvidenceSeekContext]; navigate: [to: "tutor" | "agent"] }>();
const plan = usePlan()!;
const { list, selection, owner } = plan;
const card = ref<HTMLElement>();
const record = ref<TopicHistory>();
const topic = computed(() => record.value?.topic);
const helpOnly = ref(false);
const difficult = ref<PlanList>();
const helpLoading = ref(false);
const helpError = ref("");
const entries = computed(() => helpOnly.value ? difficult.value : list.value);
const first = computed(() => entries.value?.topics[0]);
const awaitingRecall = computed(() => {
  const page = list.value;
  if (page?.recalled_after_gap === undefined) return;
  return page.total - page.recalled_after_gap - page.needs_help;
});
const lastAdaptive = computed(() => record.value?.history[0]?.guidance?.find(link => link.focus === "adaptive"));
const revealed = ref(false);
const draft = ref("");
const frames = computed(() => topic.value?.origin.sources.filter(e => e.source_type === "FRAME") ?? []);
const progress = computed(() => {
  if (topic.value?.reminder_id) return why(topic.value);
  const [last, before] = record.value?.history ?? [];
  if (!last || !before) return "";
  const independent = (r: string) => r === "Good" || r === "Easy";
  if (independent(last.rating) && topic.value?.recalled_after_gap === false)
    return topic.value.due_now
      ? "上次提前练习时能想起。现在到期了，先合上记录，看看能否自己讲清。"
      : "上次提前练习时能想起。等到下次复习时，再试一次不看提示的回忆。";
  if (independent(last.rating) && !independent(before.rating)) return "上次已能独立想起。试着换个条件，看看方法还适用吗。";
  if (!independent(last.rating) && independent(before.rating)) return "前一次能独立想起，上次需要帮助。先找出从哪一步开始不确定。";
  if (!independent(last.rating)) return "最近两次都需要帮助。先只回忆第一步，再对照出处。";
  return "最近两次都能独立想起。试着解释为什么这样做。";
});
const choice = ref<"review" | "correct" | "forget">();
watch(choice, value => {
  if (!value) return;
  // The correction form appears above the review history. Move keyboard
  // focus with it, without letting the pinned video cover the selected row.
  const dialog = card.value?.querySelector<HTMLElement>(value === "forget" ? ".danger" : "form.rating");
  if (!dialog) return;
  revealLessonItem(dialog, "nearest");
  const focus = dialog.querySelector<HTMLInputElement>("input:checked") ??
    dialog.querySelector<HTMLElement>(value === "forget" ? "button:last-child" : "input");
  focus?.focus({ preventScroll: true });
}, { flush: "post" });
async function cancelChoice() {
  const from = choice.value;
  choice.value = undefined;
  await nextTick();
  const button = card.value?.querySelector<HTMLButtonElement>(
    from === "correct" ? ".history button" : from === "forget" ? ".remove" : ".rate");
  revealLessonItem(button, "nearest");
  button?.focus({ preventScroll: true });
}
const message = ref("");
const reading = ref(false);
const saving = ref(false);
const preview = ref<{ citation: Citation; series?: Citation[]; replay: boolean; point: number; key: symbol }>();
// Opening a marker starts independent recall, including when KeepAlive has
// kept this same record open. Never replace an in-progress answer or rating.
watch([draft, choice, saving], () => {
  plan.answering.value = !!draft.value.trim() || !!choice.value || saving.value;
}, { flush: "sync" });
watch(plan.recallRequest, request => {
  if (!request) return;
  revealed.value = false;
  preview.value = undefined;
  if (selection.value && selection.value === topic.value?.topic_id) void focusCard();
});
const originalSpeech = computed(() => topic.value?.origin.sources.filter(c => c.source_type !== "FRAME") ?? []);
// Only the editable task and selected course sources go to Study. Avoid
// transmitting old attempts, ratings or feedback notes as variation context.
const variation = computed(() => {
  const current = topic.value;
  if (current?.needs_help || current?.last_rating === "Again" || current?.last_rating === "Hard") {
    return { label: "保留原情境，只换一个输入", goal: "保留原问题的情境，只改变一个输入，让我独立推断关键一步。" };
  }
  if (current?.recalled_after_gap) {
    return { label: "换个场景，试试能否迁移", goal: "换一个不同的应用场景和具体条件，让我自己判断如何使用同一原理。" };
  }
  return { label: "换一组数据，重做相同推理", goal: "用一组新数据，让我独立完成相同的推理。" };
});
const next = computed(() => entries.value?.topics.find(t => t.topic_id !== selection.value && t.due_now));
let token = 0;
let browseToken = 0;

async function showDifficult(more = false) {
  const page = list.value;
  if (!page || !helpOnly.value || !owner.value) return;
  if (!page.more) {
    difficult.value = { ...page, topics: page.topics.filter(t => t.needs_help ?? (t.last_rating === "Hard" || t.last_rating === "Again")) };
    return;
  }
  const request = ++browseToken;
  const previous = more ? difficult.value?.topics ?? [] : [];
  helpLoading.value = true;
  helpError.value = "";
  try {
    const result = await listTopics(props.taskId, previous.length, page.revision, true);
    if (request !== browseToken) return;
    const topics = [...new Map([...previous, ...result.topics].map(t => [t.topic_id, t])).values()];
    difficult.value = { ...result, topics };
  } catch (error) {
    if (request === browseToken) helpError.value = planNotice(error);
  } finally {
    if (request === browseToken) helpLoading.value = false;
  }
}
// Keep the filter local. Other workspaces still need unfiltered due counts and saved-item links.
watch([list, helpOnly, owner], () => {
  ++browseToken;
  difficult.value = undefined;
  helpLoading.value = false;
  helpError.value = "";
  if (!list.value?.needs_help) helpOnly.value = false;
  else if (helpOnly.value) void showDifficult();
}, { flush: "sync" });

function why(t: Topic) {
  if (t.reminder_id) return "核对第 " + t.answer_version + " 版反馈时，你标记了想再练的一步。先独立推一遍，再看自己的备注。";
  if (t.due_now && !t.needs_help && t.recalled_after_gap === false)
    return "这次到期了。先不看上次的记录，试着讲出关键一步。";
  if (t.due_now) return "已到复习时间，先试着回忆。";
  if (t.last_scheduled && (t.last_rating === "Easy" || t.last_rating === "Good"))
    return "到期复习时，你记得这一步。可以试试换个条件还能不能用。";
  if (t.previous_rating === "Easy" || t.previous_rating === "Good") {
    if (t.last_rating === "Again" || t.last_rating === "Hard")
      return "前一次能独立想起，上次却卡住了。试着说出从哪一步开始不确定。";
  }
  if (t.last_rating === "Again") return "上次没想起，先找回关键的一步。";
  if (t.last_rating === "Hard") return "上次需要提示，再试一次，看看能否独立讲清。";
  if (t.recommended === "explain") return "试着说明自己的选择，再对照原课方法。";
  if (t.recalled_after_gap === false) return t.observations === 1
    ? "目前只有首次自评。等到下次复习，看看还能不能自己想起来。"
    : "上次提前练习时能想起，等到复习时间再自己试一次。";
  return "上次能自己想起，试试看换个条件还能不能用。";
}
function previewing(citation: Citation, point: number) {
  return preview.value?.point === point && (preview.value.series?.[0] ?? preview.value.citation).evidence_id === citation.evidence_id;
}
function reveal(citation: Citation, point: number, replay: boolean, series?: Citation[]) {
  preview.value = !replay && previewing(citation, point) ? undefined : { citation, replay, series, point, key: Symbol() };
}
function replay() {
  if (preview.value && topic.value) emit("seek", preview.value.citation.start_ms,
    replayContext(preview.value.citation, topic.value.revision));
}
async function focusCard() {
  await nextTick();
  revealLessonItem(card.value);
  card.value?.focus({ preventScroll: true });
}
function clear() {
  token++;
  reading.value = saving.value = revealed.value = false;
  draft.value = "";
  choice.value = record.value = preview.value = undefined;
  message.value = "";
}
async function read(more = false) {
  const id = selection.value, revision = list.value?.revision;
  if (!id || revision === undefined || !owner.value) return;
  reading.value = true;
  const ticket = ++token;
  try {
    const result = await readTopic(props.taskId, revision, id, more ? record.value?.history.length : 0);
    if (token !== ticket) return;
    if (record.value && record.value.topic.version !== result.topic.version) {
      choice.value = undefined;
      draft.value = "";
      preview.value = undefined;
      revealed.value = false;
      if (more) { await read(); return; }
    }
    if (record.value && more) {
      result.history.unshift(...record.value.history);
      result.topic = { ...record.value.topic, ...result.topic };
    }
    record.value = result;
  } catch (error) {
    if (token !== ticket) return;
    record.value = undefined;
    message.value = planNotice(error);
  } finally { if (token === ticket) reading.value = false; }
}
watch([selection, owner, () => list.value?.revision], async () => {
  clear();
  if (selection.value) await read();
  if (selection.value && !reading.value) void focusCard();
}, { immediate: true });
watch(list, current => {
  if (!current || !topic.value || saving.value) return;
  const cached = current.topics.find(t => t.topic_id === selection.value);
  if (!cached || cached.version !== topic.value.version || cached.reminder_id !== topic.value.reminder_id) {
    if (cached?.reminder_id !== topic.value.reminder_id) delete topic.value.review_note;
    void read();
  }
  else Object.assign(topic.value, cached);
});
onBeforeUnmount(() => { ++browseToken; clear(); plan.answering.value = false; });
onActivated(() => { if (selection.value && !reading.value && !saving.value) void read(); });
function back() {
  if (saving.value) return;
  selection.value = undefined;
  void focusCard();
}
function practice(selectedSpeech?: string[]) {
  const entry = topic.value;
  if (!entry || !originalSpeech.value.length) return;
  emit("practice", { taskId: props.taskId, origin: "review", revision: entry.revision, sources: originalSpeech.value,
    ...(selectedSpeech && { selectedSpeech }),
    question: "请根据这些出处出一道变式题。" + variation.value.goal
      + (selectedSpeech ? "只练所选原文讲解的这一步。" : "") + "\n原问题供参考\n" + entry.question });
}
async function save(observation?: Observation, key = randomUuid()) {
  const current = topic.value;
  const action = choice.value;
  if (!current || saving.value || reading.value || !action) return;
  const ticket = ++token;
  const target = { topic_id: current.topic_id, expected_version: current.version, request_key: key };
  saving.value = true;
  message.value = "";
  try {
    const receipt = await changePlan(props.taskId, current.revision, action === "forget" ?
      { ...target, action: "FORGET" } : { ...target, action: action === "review" ? "REVIEW" : "CORRECT", ...observation! });
    if (ticket !== token) return;
    choice.value = undefined;
    plan.recallRequest.value = undefined;
    if (action === "forget") {
      selection.value = undefined;
      await nextTick();
      void plan.refresh();
      message.value = "已移除这项计划和自评记录。";
    } else {
      await plan.refresh();
      if (ticket !== token) return;
      saving.value = false;
      await read();
      if (record.value?.topic.topic_id === target.topic_id && record.value.topic.version === receipt.version) {
        message.value = (action === "review" ? "复习已记录" : "已更正，次数不变") + " · 下次 " + dateLabel(record.value.topic.due);
      }
    }
    void focusCard();
  } catch (error) {
    if (ticket !== token) return;
    message.value = planNotice(error);
    saving.value = false;
    await plan.refresh();
  } finally { if (ticket === token) saving.value = false; }
}
</script>

<template>
  <section ref="card" class="plan" aria-label="本课学习计划" tabindex="-1">
    <div class="top">
      <button type="button" v-if="selection" :disabled="saving" @click="back"><ArrowLeft />全部计划</button>
      <h3 v-else>本课复习</h3>
      <button v-if="!selection" type="button" aria-label="刷新计划" title="刷新计划" :disabled="plan.loading.value" @click="plan.refresh()"><RefreshRight /></button>
    </div>
    <p role="status" v-if="message" class="notice">{{ message }}</p>
    <p v-if="plan.message.value" role="alert">{{ plan.message.value }}</p>
    <p v-else-if="(!list && plan.loading.value) || (!topic && reading)" role="status">正在读取计划…</p>
    <template v-else-if="list && !selection">
      <div v-if="!list.total" class="empty">
        <div class="symbol"><Calendar /></div>
        <h4>把想记住的内容带到下一次</h4>
        <p>把课程主线中的一节、一个问题或一版已保存的作答加入计划。下次打开课程时，你会看到哪些内容该复习了。</p>
        <div class="actions">
          <button type="button" class="primary" @click="emit('navigate', 'tutor')">去提问</button>
          <button type="button" @click="emit('navigate', 'agent')">做练习</button>
        </div>
      </div>
      <template v-else>
        <div class="totals">
          <span><strong>{{ list.ready }}</strong> 待复习</span>
          <span><strong>{{ list.needs_help }}</strong> 待巩固</span>
          <span>共 {{ list.total }} 项</span>
        </div>
        <button v-if="list.unfinished && !helpOnly" type="button" class="entry"
          @click="selection = list.unfinished.topic_id">
          <span>继续上次辅导 · {{ list.unfinished.assessment === "gap" ? "有一步值得再核对" : "试着补上判断依据" }}</span>
          <ArrowRight />
        </button>
        <details v-if="awaitingRecall !== undefined" class="recall-summary">
          <summary>到期能独立想起 {{ list.recalled_after_gap }} 项 · 待验证 {{ awaitingRecall }} 项</summary>
          <p>按自评统计。到期后能独立想起，且之后没有再卡住，才计入第一项。首次或提前想起的，留到到期再验证。</p>
          <p>上次没想起、靠提示、选错后还没复习，或在反馈里标记了想再练的题目，归入待巩固。点开记录可以核对和更正。</p>
        </details>
        <div v-if="list.needs_help" class="filters" role="group" aria-label="筛选复习计划">
          <button type="button" :aria-pressed="!helpOnly" @click="helpOnly = false">全部</button>
          <button type="button" :aria-pressed="helpOnly" @click="helpOnly = true">只看卡点</button>
        </div>
        <p v-if="helpLoading" role="status">正在读取卡点…</p>
        <p v-if="helpError" role="alert">{{ helpError }} <button type="button" @click="showDifficult()">重新读取</button></p>
        <p v-else-if="helpOnly && !first && !helpLoading" class="fine">没有符合条件的记录。</p>
        <article v-if="first" class="focus-topic">
          <span class="eyebrow">{{ first.due_now ? "现在开始" : "下次复习" }} · {{ dateLabel(first.due) }}</span>
          <div class="question"><LessonAnswer :text="first.question" /></div>
          <p>{{ why(first) }}</p>
          <button type="button" class="primary" @click="selection = first.topic_id">{{ first.due_now ? "开始回忆" : "打开这项" }}<ArrowRight /></button>
        </article>
        <header v-if="entries && entries.topics.length > 1">按下次复习时间排列</header>
        <button v-for="item in entries?.topics.slice(1)" :key="item.topic_id" type="button" class="entry" @click="selection = item.topic_id">
          <span><small :class="{ ready: item.due_now }">{{ item.due_now ? "待复习" : dateLabel(item.due) }} · {{ item.needs_help ? "待巩固" : item.recalled_after_gap ? "到期曾独立想起" : ratingNames[item.last_rating] }} · {{ item.observations }} 次自评</small>
            <span class="item-question"><LessonAnswer :text="item.question" compact /></span></span><ArrowRight />
        </button>
        <button type="button" v-if="entries?.more" :disabled="plan.loading.value || helpLoading"
          @click="helpOnly ? showDifficult(true) : plan.refresh(true)">更多计划</button>
        <p class="fine">间隔复习按你的自评安排。每项独立计算，到期会在课程库和本课提醒。自评不会转成成绩。</p>
      </template>
    </template>
    <template v-else-if="topic && record">
      <article class="review">
        <span class="eyebrow">{{ topic.due_now ? "到期复习" : "下次 " + dateLabel(topic.due) }} · {{ topic.attempt_id ? "练习" : topic.section_id ? "课程主题" : "课程提问" }}</span>
        <div class="question"><LessonAnswer :text="topic.question" /></div>
        <ol v-if="topic.origin.options"><li v-for="o in topic.origin.options" :key="o.id"><LessonAnswer :text="o.text" /></li></ol>
        <p v-if="plan.recallRequest.value?.topic === topic.topic_id && choice !== 'correct'" class="recall-tip">
          先移开视线，试着自己回答。如果刚才的课程内容帮你想起了答案，自评时可以选「靠提示」。
        </p>
        <p v-else-if="!revealed">{{ progress || "先试着自己讲清楚，再核对记录。" }}</p>
        <div v-if="frames.length && !revealed" class="clue">
          <small>需要题目中的画面时，点时间预览</small>
          <CourseSourceLinks :task-id="taskId" :revision="topic.revision" :citations="frames"
            @seek="(ms, context) => emit('seek', ms, context)" @access-failure="emit('accessFailure')" />
        </div>
        <label class="scratch">
          回想草稿
          <textarea rows="2" placeholder="试着写下关键一步，或在心里回答。" :maxlength="REFLECTION_LIMIT" v-model="draft" />
          <small>离开这条记录就会清空。想保留的话，可以在自评时带入。</small>
        </label>
        <div class="actions">
          <button type="button" :class="{ primary: !revealed }" :aria-expanded="revealed" @click="revealed = !revealed">{{ revealed ? "收起记录" : "核对上次记录和出处" }}</button>
          <button v-if="next && message" type="button" @click="selection = next.topic_id">下一项<ArrowRight /></button>
        </div>
        <section v-if="topic.supports_adaptive && canCompare(record) && !choice" class="resume">
          <strong>接着上次学</strong>
          <LearningPath v-if="topic.learning_path" :path="topic.learning_path"
            @inspect="link => emit('coach', { session_id: link.session_id, turn_id: link.turn_id, focus: 'adaptive', revision: topic!.revision })" />
          <button v-if="lastAdaptive" type="button" class="primary"
            @click="emit('coach', { ...lastAdaptive, revision: topic.revision })">回到上次辅导，继续回应</button>
          <p v-else>{{ ratingNames[record.history[1]!.rating] }} → {{ ratingNames[record.history[0]!.rating] }} · 对照两次思路，看看下一步适合回看、追问还是练习。</p>
          <small v-if="!lastAdaptive && topic.prior_coaching">可以带上上轮的建议和相关回应，发送前可核对。</small>
          <button v-if="!lastAdaptive" type="button" class="primary" :disabled="reading || saving"
            @click="emit('coach', { ...guidance(topic), focus: 'adaptive', previous_turn_id: topic.prior_coaching?.turn_id })">帮我选下一步</button>
        </section>
        <div v-if="revealed" class="original">
          <p v-if="topic.review_note"><strong>我想再练的一步</strong>
            <span class="learner">{{ topic.review_note.note_text }}</span>
            <small>来自 {{ dateLabel(topic.review_note.created_at) }} 的反馈备注。记录本次复习后撤下提醒。</small>
          </p>
          <p v-if="topic.attempt_id"><strong>我的第 {{ topic.answer_version }} 版作答</strong>
            <span v-if="topic.choice_correct !== null"> · 当时{{ topic.choice_correct ? "选对" : "选错" }}</span>
            <span class="learner"><LessonAnswer :text="topic.origin.answer_text ?? ''" /></span>
          </p>
          <div v-if="topic.origin.explanation" class="answer">
            <strong>当时的讲解</strong>
            <small v-if="originalSpeech.length > MAX_SCOPE_SEGMENTS">
              共 {{ originalSpeech.length }} 段原文，一次最多选 {{ MAX_SCOPE_SEGMENTS }} 段。可从讲解中选一步，再调整范围。
            </small>
            <div><LessonAnswer :text="topic.origin.explanation" :citations="topic.origin.sources">
              <template #source="{ citation, series, point, occurrence }">
                <CourseSourceChip :citation="citation" :series="series" :occurrence="occurrence" :expanded="previewing(citation, point)"
                  @preview="reveal(citation, point, false, series)" @replay="reveal(citation, point, true)" />
              </template>
              <template #preview="{ speechIds }">
                <button v-if="originalSpeech.length > MAX_SCOPE_SEGMENTS && speechIds.length && speechIds.length <= MAX_SCOPE_SEGMENTS"
                  class="practice-point" type="button" :disabled="!!choice || reading || saving" @click="practice(speechIds)">
                  练这一步 · {{ speechIds.length }} 段原文
                </button>
              </template>
            </LessonAnswer></div>
            <CourseSourceCard v-if="preview" :key="preview.key" :task-id="taskId" :revision="topic.revision"
              :citation="preview.citation" :series="preview.series" :auto-replay="preview.replay" @select="preview.citation = $event"
              @replay="replay" @access-failure="emit('accessFailure')" />
          </div>
          <CourseSourceLinks v-else :task-id="taskId" :revision="topic.revision" :citations="topic.origin.sources"
            @seek="(ms, context) => emit('seek', ms, context)" @access-failure="emit('accessFailure')" />
          <div v-if="record.history[0]?.reflection.trim()" class="reflection">
            <strong>上次的笔记</strong>
            <span class="learner">{{ record.history[0].reflection }}</span>
            <template v-if="topic.supports_reflection_focus && topic.attempt_id">
              <button type="button" :disabled="!!choice || reading || saving"
                @click="emit('coach', { ...guidance(topic), focus: 'reflection' })">根据这条笔记辅导</button>
              <small>参考原题、自评和课程出处，不带上当时的作答。</small>
            </template>
            <template v-if="canUseRelated(record)">
              <button type="button" :disabled="!!choice || reading || saving"
                @click="emit('coach', { ...guidance(topic), focus: 'related' })">补充本课原文辅导</button>
              <small>按最新笔记在本课查找相关原文，不带原题和作答。发送前可核对笔记。</small>
            </template>
            <template v-if="canCompare(record)">
              <button type="button" :disabled="!!choice || reading || saving"
                @click="emit('coach', { ...guidance(topic), focus: 'comparison' })">对照两次笔记辅导</button>
              <small>带上最近两次笔记、自评、原题和出处，不带上当时的作答。发送前可核对。</small>
            </template>
          </div>
        </div>
        <div class="suggestion">
          <p v-if="revealed && topic.review_note">对照出处，检查这次的推理和上次哪里不同。想再试一次，可以换个条件。</p>
          <p v-else>{{ progress && !revealed ? "需要帮助时，可以对照课程继续。" : progress || why(topic) }}</p>
          <div class="actions">
            <button type="button" :class="{ primary: topic.recommended === 'explain' }" @click="emit('coach', guidance(topic))">针对这项讲解</button>
            <button v-if="originalSpeech.length" type="button" :class="{ primary: topic.recommended === 'vary' }" @click="practice()">换个条件练习</button>
            <button v-else-if="frames.length" type="button" :class="{ primary: topic.recommended === 'vary' }"
              @click="emit('coach', { ...guidance(topic), variation: true })">用画面出个追问</button>
          </div>
          <small v-if="originalSpeech.length">变式建议 · {{ variation.label }}。你可以先改目标，确认后才会调用模型。</small>
          <small v-else>可以先编辑问题，确认后才会调用模型。</small>
        </div>
        <PlanRating v-if="choice === 'review' || choice === 'correct'" :key="choice" :busy="saving || reading"
          :draft="choice === 'review' ? draft : undefined"
          :initial="choice === 'correct' ? record.history[0] : undefined" :submit="choice === 'review' ? '记录复习' : '更正记录'"
          @save="save" @cancel="cancelChoice" />
        <button v-if="!choice" type="button" class="rate" @click="choice = 'review'">记录这次回忆</button>
      </article>
      <header>我的自评 · {{ topic.observations }} 次</header>
      <p v-if="topic.scheduled_count" class="spaced">到期后复习 {{ topic.scheduled_count }} 次，其中 {{ topic.scheduled_recalled }} 次能独立想起。</p>
      <p v-else-if="topic.scheduled_count === 0" class="fine">还没有到期后的复习记录。首次自评和提前练习会单独标记。</p>
      <p class="fine">独立想起 {{ topic.recalled_count }} 次 · 靠提示 {{ topic.observations - topic.recalled_count - topic.again_count }} 次 · 没想起 {{ topic.again_count }} 次</p>
      <ol class="history">
        <li v-for="(item, index) in record.history" :key="item.version">
          <time :datetime="item.observed_at">{{ dateLabel(item.observed_at) }}</time>
          <small v-if="item.scheduled_for !== undefined">{{ !item.scheduled_for ? "首次自评" :
            Date.parse(item.observed_at) >= Date.parse(item.scheduled_for) ? "到期复习" : "提前练习" }}</small>
          <strong>{{ ratingNames[item.rating] }}</strong>
          <button v-if="index === 0 && !choice" type="button" @click="choice = 'correct'">更正上次自评</button>
          <p v-if="revealed && item.reflection" class="learner">{{ item.reflection }}</p>
          <div v-if="revealed && item.guidance?.length" class="history-links">
            <button v-for="link in item.guidance" :key="link.turn_id" type="button" :disabled="!!choice || reading || saving"
              @click="emit('coach', { ...link, revision: topic.revision })">
              {{ link.focus === "adaptive" ? "回看连续辅导" : link.focus === "related" ? "回看补充原文辅导" : link.focus === "comparison" ? "回看对照辅导" : link.focus === "reflection" ? "回看笔记辅导" : topic.attempt_id ? "回看作答辅导" : "回看辅导" }}
              <ArrowRight />
            </button>
          </div>
        </li>
      </ol>
      <button v-if="record.more" type="button" :disabled="reading" @click="read(true)">更早的记录</button>
      <button v-if="!choice" type="button" class="remove" @click="choice = 'forget'">移出计划</button>
      <div v-if="choice === 'forget'" class="danger" role="alert">
        <p>移除这项计划及全部自评和复习笔记？原来的对话、已生成的讲解、作答及反馈核对意见会保留。</p>
        <div class="actions">
          <button class="remove" :disabled="saving" type="button" @click="save()">确认移除</button>
          <button :disabled="saving" type="button" @click="cancelChoice">取消</button>
        </div>
      </div>
    </template>
    <p v-else-if="!message">这个课程当前未开启学习计划。</p>
  </section>
</template>
<style scoped>
.plan { display: flex; flex-direction: column; gap: 14px; padding: 16px 0 32px; color: var(--color-ink);
  font-size: 15px; line-height: 1.65; overflow-wrap: anywhere; outline: none; }
.plan, .plan :is(button, textarea, .rating, .danger) {
  scroll-margin-block: var(--lesson-sticky-height, var(--header-height, 0px)) 12px;
}
h3, h4, p, ol { margin: 0; }
h3 { font-size: 18px; }
h4 { font-size: 18px; line-height: 1.55; }
small, time, .fine { font-size: 13px; color: var(--color-ink-soft); }
button { cursor: pointer; background: none; border: none; color: var(--color-brand-strong); font: inherit; font-size: 14px; font-weight: 650;
  padding: 5px 0; display: inline-flex; align-items: center; gap: 4px; justify-content: center; min-height: 36px; }
button:hover { text-decoration: underline; }
button:disabled { opacity: .55; cursor: default; }
svg { width: 16px; flex: 0 0 16px; }
.top, .entry, .totals { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.top button { padding: 0 6px; }
.actions, .totals, .history li { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; }
.totals { color: var(--color-ink-soft); justify-content: start; font-size: 13px; }
.totals strong { color: var(--color-ink); font-size: 20px; }
.recall-summary { font-size: 13px; color: var(--color-ink-soft); }
.recall-summary summary { color: var(--color-brand-strong); cursor: pointer; width: fit-content; padding-block: 4px; }
.recall-summary p { margin-top: 6px; }
.filters { display: flex; gap: 4px; background: var(--color-surface-subtle); padding: 3px; border-radius: 12px; align-self: start; }
.filters button { border-radius: 9px; padding-inline: 16px; color: var(--color-ink-soft); }
.filters button[aria-pressed="true"] { color: var(--color-brand-strong); background: var(--color-surface); box-shadow: var(--shadow-low); }
.spaced { border-inline-start: 3px solid var(--color-brand); padding-inline-start: 10px; }
header { font-weight: 700; margin-top: 8px; }
.symbol { display: grid; place-items: center; width: 46px; height: 46px; border-radius: 14px; color: var(--color-brand-strong); background: var(--color-brand-soft); }
.symbol svg { width: 26px; }
.empty, article, .original, .answer, .suggestion { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; justify-items: start; }
.empty { max-width: 34em; margin: 28px auto; gap: 16px; }
article, .suggestion, .danger { padding: 18px; background: var(--color-brand-soft); border-radius: 16px; }
.review { padding: 0; background: none; }
.eyebrow, .ready { color: var(--color-brand-strong); font-weight: 700; font-size: 13px; }
.primary, .actions button, .reflection button, .rate { border-radius: 10px; padding: 8px 14px; min-height: 42px; background: white; border: 1px solid var(--color-border-strong); text-decoration: none; }
.reflection { margin-block: 12px; }
.practice-point { display: flex; width: fit-content; border-radius: 8px; border: 1px solid var(--color-border);
  padding: 6px 12px; margin-block: 6px 16px; background: var(--color-surface); }
.reflection button { margin-block: 8px 4px; color: var(--color-brand-strong); }
.reflection small { display: block; color: var(--color-ink-soft); }
button.primary, button.rate { background: var(--color-brand); color: white; border-color: var(--color-brand); }
.actions button:hover, button.primary:hover, .rate:hover { filter: brightness(.96); }
.original, .suggestion, .review > form { width: 100%; box-sizing: border-box; }
.learner { display: block; white-space: pre-wrap; margin-top: 4px; }
.entry { width: 100%; text-align: left; justify-content: space-between; gap: 12px; padding: 12px 0; border-bottom: 1px solid var(--color-border); font-size: 15px; color: inherit; }
.entry > span { flex: 1; min-width: 0; }
.entry .item-question { display: block; margin-top: 5px; font-weight: 500; line-height: 1.65; }
.question { font-size: 16px; line-height: 1.7; font-weight: 600; max-width: 100%; white-space: pre-wrap; }
.clue, .scratch { width: 100%; display: grid; grid-template-columns: minmax(0, 1fr); gap: 5px; }
.scratch { color: var(--color-ink); font-weight: 600; font-size: 14px; }
.scratch small, .clue small { font-weight: 400; font-size: 13px; color: var(--color-ink-soft); }
.scratch textarea { box-sizing: border-box; font: inherit; font-size: 16px; font-weight: 400; border: 1px solid var(--color-border-strong); background: var(--color-surface); border-radius: 10px; padding: 10px; max-width: 100%; resize: vertical; }
.resume { display: grid; gap: 8px; padding: 14px; background: #effaf7; border-radius: 12px; }
.resume p { margin: 0; line-height: 1.55; }
.resume button { justify-self: start; }
.scratch textarea:focus-visible { outline: 2px solid var(--color-brand); outline-offset: 1px; }
.recall-tip { padding: 8px 12px; border-radius: 8px; background: #effaf7; color: #086353; font-size: 14px; }
.history { padding: 0; list-style: none; }
.history li { border-left: 2px solid var(--color-border-strong); padding: 8px 14px; }
.history .learner { width: 100%; }
.history-links { display: flex; flex-wrap: wrap; gap: 4px 16px; width: 100%; }
.history-links button { display: inline-flex; align-items: center; gap: 2px; min-height: 40px; color: var(--color-brand-strong); }
.notice { color: #086657; }
.remove { color: #a5322c; justify-content: flex-start; }
.danger { background: #fff2ed; }
@media (max-width: 520px) { .plan { padding: 12px 2px 40px; } .suggestion { padding: 12px; } }
</style>
