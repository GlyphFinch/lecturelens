<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onDeactivated, nextTick, ref, watch } from "vue";
import { cancelTutorTurn, createTutorSession, getTutorSession, listTutorSessions, submitTutorTurn } from "../../api/tutor";
import type { TutorProviderMode, TutorPractice, TutorSession, TutorTurn, TutorView } from "../../api/tutor";
import type { Citation } from "../../api/study";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import { randomUuid } from "../../utils/randomUuid";
import { formatMillisRange, formatMillisToClock } from "../../utils/time";
import type { EvidenceSeekContext } from "./evidenceSeekGuard";

import CourseSourceCard from "./CourseSourceCard.vue";

const props = defineProps<{ taskId: string; canNote?: boolean; lesson?: boolean; suggestionsVisible?: boolean;
  playbackMs?: number; courseTitle?: string; demoCourse?: { followups: string[]; questions: string[]; topics: Array<{ question: string; title: string }> } }>();
const emit = defineEmits<{ seek: [milliseconds: number, context: EvidenceSeekContext]; note: [milliseconds: number, context: EvidenceSeekContext, question?: string];
  replay: [milliseconds: number, context: EvidenceSeekContext]; practice: [request: TutorPractice]; lessonNote: []; courseQa: []; accessFailure: [] }>();
const view = ref<TutorView | null>(null);
const sessions = ref<TutorSession[]>([]);
const providerMode = ref<TutorProviderMode>();
const trialLeft = ref<number>();
const trialEnded = computed(() => providerMode.value === "deepseek-flash" && trialLeft.value === 0);
const trialNotice = computed(() => trialLeft.value === undefined ? "试学次数有限。" :
  trialEnded.value ? "试学次数已用完，仍可查看回答和出处。" : `本课所有对话共用试学额度，最多还可生成 ${trialLeft.value} 次。`);
function failureMessage(code: string | null) {
  if (code === "TUTOR_UNKNOWN_MODEL_OUTCOME" || code === "TUTOR_FLASH_UNRESOLVED_CHARGE")
    return "暂时无法确认模型是否已处理请求。已停止生成，请勿重复发送。";
  if (code === "TUTOR_FLASH_COST_BUDGET" || code === "TUTOR_FLASH_GRANT_EXPIRED" || code === "TUTOR_FLASH_TRIAL_STOPPED")
    return "本课试学额度已用完或授权已结束。已保存的回答仍可查看。";
  if (code === "TUTOR_CITATION_MISMATCH") return "回答的引用未通过核对，未发布回答。可以选择相关字幕重新提问。";
  return "本轮未完成，未发布回答。";
}
const draft = ref("");
const supportsFocus = ref(false);
const anchor = ref<number>();
const anchorClock = (ms: number) => formatMillisToClock(ms).replace(/^00:/, "");
const noSupport = "检索到的片段不足以回答。试试选中相关字幕，或补充一个关键词。";
const socratic = ref(false);
const busy = ref(false);
const loading = ref(true);
const error = ref("");
const editor = ref<HTMLTextAreaElement>();
const selectedSource = ref<{ turn: string; citation: Citation }>();
const topicBySession = ref<Record<string, string>>({});
const namedSessions = computed(() => sessions.value.filter(session => topicBySession.value[session.session_id]));
function practice(turn: TutorTurn) {
  if (!view.value || !turn.citations.length) return;
  emit("practice", {
    taskId: props.taskId, revision: view.value.session.revision, question: turn.learner_text,
    anchorMs: turn.anchor_ms ?? undefined,
    sources: turn.citations.map(({ evidence_id, start_ms, end_ms }) => ({ evidence_id, start_ms, end_ms })),
  });
}
const followups = computed(() => props.demoCourse?.followups ?? (view.value?.turns.some(turn => turn.status === "completed") ? [
  "能用课程里的另一个例子解释刚才的问题吗？",
  "刚才讲到的方法在什么情况下不适用？",
] : [
  `《${props.courseTitle || "这门课"}》里的核心概念是什么？`,
  "能带我走一遍这节课的例题吗？",
]));
function compose(text?: string, at?: number) {
  if (busy.value || pending.value || blocked.value) return;
  if (at !== undefined) {
    // Choosing a subtitle should not overwrite an unfinished question.
    anchor.value = at;
    if (!draft.value.trim() && !supportsFocus.value && !loading.value) draft.value = text ?? "";
  } else if (text !== undefined) {
    draft.value = text;
    anchor.value = undefined;
  }
  void nextTick(() => editor.value?.focus());
}
function startNew() {
  newConversation();
  compose();
}
defineExpose({ compose });
function title(question: string) {
  return props.demoCourse?.topics.find(topic => topic.question === question)?.title ?? question;
}
function chooseSource(turn: string, citation: Citation) {
  if (selectedSource.value?.turn === turn && selectedSource.value.citation.evidence_id === citation.evidence_id) {
    selectedSource.value = undefined;
  } else selectedSource.value = { turn, citation };
}

const blocked = ref(false);
const pending = ref<{ client_turn_id: string; text: string; socratic: boolean; anchor_ms?: number }>();
const activeTurn = computed(() => view.value?.turns.find(t => t.status === "queued" || t.status === "running"));
const exhausted = computed(() => !!view.value && (view.value.session.model_calls >= view.value.session.max_calls || view.value.turns.length >= (view.value.session.max_turns ?? 40)));
let epoch = 0;
let readSequence = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let createKey = randomUuid();
let visible = true;
const composing = ref(false);

function fail(reason: unknown) {
  const response = (reason as { response?: { status?: number; data?: { message?: string } } })?.response;
  const definiteConflict = response?.status === 409;
  const sessionConflict = ["SESSION_BUSY", "REQUEST_KEY_CONFLICT", "TUTOR_SESSION_BUDGET"].includes(response?.data?.message ?? "");
  if (definiteConflict && sessionConflict) pending.value = undefined;
  if (mayHaveLostCourseAccess(reason) || (definiteConflict && !sessionConflict)) {
    ++readSequence; clearTimeout(timer);
    view.value = null; sessions.value = []; selectedSource.value = undefined; blocked.value = true; emit("accessFailure");
    error.value = "课程已更新或不可访问，请重新打开课程并开启新对话。";
    } else if (response?.data?.message === "TUTOR_SESSION_BUDGET") error.value = "这段对话已达到上限，请开启新对话。";
  else error.value = sessionConflict ? "对话已更新，请重新读取。" : pending.value ? "还无法确认这条消息是否发送成功。" : "对话暂时无法打开。";
}
function apply(result: TutorView) {
  ++readSequence;
  if (view.value?.session.session_id !== result.session.session_id) selectedSource.value = undefined;
  view.value = result;
  if (result.turns[0]) topicBySession.value[result.session.session_id] = result.turns[0].learner_text;
  providerMode.value = result.provider_mode ?? providerMode.value;
  trialLeft.value = result.trial_calls_left ?? trialLeft.value;
  clearTimeout(timer);
  if (activeTurn.value && visible) timer = setTimeout(() => void refresh(), 700);
}
async function refresh() {
  const version = epoch, id = props.taskId, sid = view.value?.session.session_id;
  if (!sid || blocked.value) return;
  const sequence = ++readSequence;
  try {
    const result = await getTutorSession(id, sid);
    if (version === epoch && sequence === readSequence) apply(result);
  } catch (reason) { if (version === epoch && sequence === readSequence) fail(reason); }
}
async function restore() {
  const version = ++epoch;
  clearTimeout(timer); loading.value = true; error.value = "";
  try {
    const result = await listTutorSessions(props.taskId);
    if (version !== epoch) return;
    providerMode.value = result.provider_mode;
    trialLeft.value = result.trial_calls_left;
    supportsFocus.value = result.supports_focus === true;
    if (!supportsFocus.value && anchor.value !== undefined && !draft.value.trim()) {
      draft.value = `关于 ${anchorClock(anchor.value)} 这段：`;
    }
    sessions.value = result.sessions.filter(s => s.status === "active" && s.revision === result.revision);
    if (!sessions.value.length) return;
    // Older servers omit first_question. Keep those sessions selectable without
    // downloading private transcripts just to populate the menu.
    const topics: Record<string, string> = {};
    sessions.value.forEach((session, index) => {
      if (session.first_question !== null) {
        topics[session.session_id] = session.first_question || `对话 ${sessions.value.length - index}`;
      }
    });
    topicBySession.value = topics;
    const latest = props.lesson ? namedSessions.value[0] : sessions.value[0];
    if (!latest) return;
    const data = await getTutorSession(props.taskId, latest.session_id);
    if (version === epoch) apply(data);
  } catch (reason) { if (version === epoch) fail(reason); }
  finally { if (version === epoch) loading.value = false; }
}
async function openSession(sid: string) {
  if (loading.value || busy.value || pending.value) return;
  const version = ++epoch; clearTimeout(timer); view.value = null; loading.value = true;
  try { const result = await getTutorSession(props.taskId, sid); if (version === epoch) apply(result); }
  catch (reason) { if (version === epoch) fail(reason); }
  finally { if (version === epoch) loading.value = false; }
}
function newConversation() {
  if (loading.value || busy.value || activeTurn.value || pending.value) return;
  epoch++; clearTimeout(timer); view.value = null; selectedSource.value = undefined; anchor.value = undefined; draft.value = ""; error.value = ""; createKey = randomUuid();
}
async function send() {
  if (loading.value || busy.value || activeTurn.value || blocked.value || exhausted.value || (trialEnded.value && !pending.value)) return;
  if (!pending.value) {
    if (!draft.value.trim()) return;
    pending.value = { client_turn_id: randomUuid(), text: draft.value.trim(), socratic: socratic.value,
      ...(supportsFocus.value && anchor.value !== undefined ? { anchor_ms: anchor.value } : {}) };
  }
  const version = epoch, id = props.taskId, turn = pending.value;
  ++readSequence;
  busy.value = true; error.value = "";
  try {
    if (!view.value) {
      const created = await createTutorSession(id, createKey);
      if (version !== epoch) return;
      view.value = { session: created.session, turns: [] };
      sessions.value = [created.session, ...sessions.value.filter(s => s.session_id !== created.session.session_id)];
    }
    const result = await submitTutorTurn(id, view.value.session.session_id, turn);
    if (version !== epoch) return;
    pending.value = undefined; draft.value = ""; anchor.value = undefined; apply(result);
  } catch (reason) { if (version === epoch) fail(reason); }
  finally { if (version === epoch) busy.value = false; }
}
function sendOnEnter(event: KeyboardEvent) {
  if (event.shiftKey || composing.value || event.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  if (!event.repeat) void send();
}
async function cancel() {
  if (!view.value || !activeTurn.value) return;
  const version = epoch;
  ++readSequence;
  try {
    const result = await cancelTutorTurn(props.taskId, view.value.session.session_id, activeTurn.value.client_turn_id);
    if (version === epoch) { pending.value = undefined; apply(result); }
  } catch (reason) { if (version === epoch) fail(reason); }
}
function parts(text: string, citations: Citation[]) {
  return text.split(/(\[[^\[\]\n]+\])/g).map(part => {
    const citation = citations.find(c => `[${c.evidence_id}]` === part);
    return { text: citation ? props.lesson ? formatMillisToClock(citation.start_ms).replace(/^00:/, "") : formatMillisRange(citation.start_ms, citation.end_ms) : part, citation };
  });
}
function seek(c: Citation, action: "seek" | "note" = "seek", question?: string) {
  if (!view.value) return;
  const context = { evidenceId: c.evidence_id, revision: view.value.session.revision };
  if (action === "note") emit("note", c.start_ms, context, question);
  else emit("seek", c.start_ms, context);
}
watch(() => props.taskId, () => {
  anchor.value = undefined; supportsFocus.value = false; trialLeft.value = undefined;
  view.value = null; sessions.value = []; providerMode.value = undefined; pending.value = undefined; draft.value = ""; busy.value = false;
  topicBySession.value = {}; selectedSource.value = undefined; blocked.value = false; createKey = randomUuid(); void restore();
}, { immediate: true });
onActivated(() => { visible = true; if (activeTurn.value) void refresh(); });
onDeactivated(() => { visible = false; clearTimeout(timer); });
onBeforeUnmount(() => { epoch++; clearTimeout(timer); });
</script>

<template>
  <section v-if="lesson" class="tutor tutor--lesson" aria-label="课程助手">
    <header class="lesson-conversation">
      <label v-if="namedSessions.length" class="lesson-conversation__choose">
        <span class="sr-only">查看对话</span>
        <select aria-label="查看对话" :value="view?.session.session_id ?? ''"
          :disabled="loading || busy || !!activeTurn || !!pending" @change="openSession(($event.target as HTMLSelectElement).value)">
          <option hidden disabled value="">查看对话</option>
          <option v-for="session in namedSessions" :key="session.session_id" :value="session.session_id">
            {{ title(topicBySession[session.session_id]) }}
          </option>
        </select>
      </label>
      <button type="button" :disabled="loading || busy || !!activeTurn || !!pending || blocked" @click="startNew">新对话</button>
    </header>
    <p v-if="providerMode === 'deepseek-flash'" class="boundary">提问、对话和相关课程片段会发送给 DeepSeek。{{ trialNotice }}</p>
    <p v-else-if="demoCourse || providerMode === 'mock-http'" class="boundary">演示助手使用预设回答，不调用外部模型。</p>
    <div v-if="loading" class="conversation-skeleton" role="status"><span>正在打开对话…</span><div /><div /><div /></div>
    <p v-if="error" role="alert">{{ error }}
      <template v-if="!blocked && !pending">
        <button type="button" @click="view ? refresh() : restore()">重新读取</button>
        <button v-if="!view" type="button" @click="emit('courseQa')">打开课程问答</button>
      </template>
    </p>
    <p v-if="!loading && !error && !view?.turns.length" class="tutor-empty">可以问一个概念，也可以请我带你走一遍例题。</p>
    <ol v-if="view?.turns.length" class="messages" aria-live="polite">
      <li v-for="turn in view.turns" :key="turn.turn_id">
        <p class="learner"><small v-if="turn.anchor_ms != null">围绕 {{ anchorClock(turn.anchor_ms) }} 提问</small>{{ turn.learner_text }}</p>
        <div v-if="turn.status === 'completed'" class="answer" :class="{ insufficient: turn.outcome === 'insufficient_evidence' }">
          <strong class="answer-byline"><span aria-hidden="true">✧</span>{{ turn.outcome === 'socratic_prompt' ? '引导思考' : '学习助手' }}</strong>
          <p v-if="turn.outcome === 'insufficient_evidence'">{{ noSupport }}</p>
          <template v-else>
            <p v-for="(block, index) in (turn.answer ?? '').split(/\n\n+/)" :key="index" class="answer-block">
              <template v-for="(part, i) in parts(block, turn.citations)" :key="i">
                <button v-if="part.citation" type="button" class="citation"
                  :aria-label="`课程出处 ${part.text}`"
                  :aria-expanded="selectedSource?.turn === turn.turn_id && selectedSource?.citation.evidence_id === part.citation.evidence_id"
                  @click="chooseSource(turn.turn_id, part.citation)">{{ part.text }}</button>
                <template v-else-if="part.text.includes('\n') && i === 0"><strong>{{ part.text.split('\n')[0] }}</strong>{{ part.text.slice(part.text.indexOf('\n')) }}</template>
                <span v-else>{{ part.text }}</span>
              </template>
            </p>
          </template>
          <p v-if="turn.evaluation"><strong>对你的回复：</strong><template v-for="(part, i) in parts(turn.evaluation, turn.citations)" :key="i">
            <button v-if="part.citation" class="citation" :aria-label="`课程出处 ${part.text}`" @click="chooseSource(turn.turn_id, part.citation)">{{ part.text }}</button>
            <span v-else>{{ part.text }}</span>
          </template></p>
          <CourseSourceCard v-if="selectedSource?.turn === turn.turn_id" :task-id="taskId" :revision="view.session.revision"
            :citation="selectedSource.citation" :can-note="canNote"
            @note="seek(selectedSource.citation, 'note', turn.learner_text)"
            @replay="emit('replay', selectedSource.citation.start_ms, { evidenceId: selectedSource.citation.evidence_id, revision: view.session.revision })"
            @access-failure="emit('accessFailure')" />
          <div v-if="turn.citations.length && turn.outcome !== 'insufficient_evidence'" class="lesson-actions">
            <button type="button" class="practice-shortcut" @click="practice(turn)">做一道练习</button>
          </div>
        </div>
        <p v-else-if="turn.error_code === 'TUTOR_FOCUS_UNAVAILABLE'" role="status">这个位置没有可用原文。请选择有字幕的位置，或不绑定时间重新提问。
          <button type="button" :disabled="!!draft || busy || !!pending" @click="compose(turn.learner_text)">取回问题</button>
        </p>
        <p v-else-if="turn.status === 'failed' || turn.status === 'cancelled'" role="status">{{ turn.status === 'cancelled' ? '已停止生成。' : failureMessage(turn.error_code) }}</p>
        <p v-else role="status">正在查阅课程内容… <button type="button" @click="cancel">停止生成</button></p>
      </li>
    </ol>
    <div v-if="canNote && view?.turns.some(turn => turn.status === 'completed')" class="lesson-actions">
      <button type="button" @click="emit('lessonNote')">写播放笔记</button>
    </div>
    <div v-if="(suggestionsVisible || demoCourse?.questions.length) && !loading && !blocked && !exhausted && !trialEnded && !activeTurn" class="followups">
      <template v-if="suggestionsVisible">
        <h3>接着问</h3>
        <button v-for="question in followups" :key="question" type="button" :disabled="busy || !!pending"
          @click="compose(question)">{{ question }}</button>
      </template>
      <details v-if="demoCourse?.questions.length">
        <summary>更多常见问题</summary>
        <div class="followups__questions">
          <button v-for="question in demoCourse.questions" :key="question" type="button" :disabled="busy || !!pending"
            @click="compose(question)">{{ question }}</button>
        </div>
      </details>
    </div>
    <p v-if="exhausted && !trialEnded" role="status">这段对话已达到上限。<button type="button" @click="startNew">开启新对话</button></p>
    <form class="lesson-compose" @submit.prevent="send">
      <div v-if="supportsFocus" class="focus-row">
        <button v-if="anchor === undefined && playbackMs != null" type="button" :disabled="busy || !!pending"
          @click="compose(undefined, playbackMs)">带上播放位置 {{ anchorClock(playbackMs) }}</button>
        <template v-else-if="anchor !== undefined">
          <button type="button" :disabled="busy || !!pending" aria-label="移除提问位置" @click="anchor = undefined">{{ anchorClock(anchor) }} ×</button>
          <span>优先看这一段，也会参考本课其他内容</span>
        </template>
      </div>
      <div class="lesson-compose__row">
        <textarea ref="editor" v-model="draft" aria-label="就本课提问" placeholder="就本课提问" maxlength="2000"
          rows="1" :disabled="busy || !!pending || blocked" @keydown.enter="sendOnEnter"
          @compositionstart="composing = true" @compositionend="composing = false" @blur="composing = false" />
        <button type="submit" aria-label="发送" :disabled="busy || !!activeTurn || loading || blocked || exhausted || (!pending && (trialEnded || !draft.trim()))">{{ pending ? '重试' : '↑' }}</button>
      </div>
      <label><input v-model="socratic" type="checkbox" :disabled="busy || !!pending" /> 用问题引导我</label>
    </form>
  </section>
  <section v-else class="tutor" aria-labelledby="tutor-title">
    <header><h2 id="tutor-title">Tutor</h2>
      <button :disabled="loading || busy || !!activeTurn || !!pending || blocked" @click="newConversation">新对话</button></header>
    <p v-if="providerMode === 'deepseek-flash'" class="boundary">DeepSeek 试学：提问、对话上下文和检索到的课程片段将发送给 DeepSeek。{{ trialNotice }}</p>
    <p v-else class="boundary">实验性 Mock 演示，仅验证对话流程；教学质量尚未经过真实模型验收。</p>
    <p v-if="view?.session.engine === 'light'" class="boundary">轻量 Tutor：每轮最多一次生成，最多六轮；取消的问题不会用于后续追问，超限或失败不自动重试。复杂问题请拆分提问。</p>
    <p v-if="loading" role="status">正在恢复对话…</p>
    <label v-if="sessions.length">已保存对话 <select :value="view?.session.session_id ?? ''" :disabled="loading || busy || !!pending" @change="openSession(($event.target as HTMLSelectElement).value)"><option disabled value="">选择对话</option><option v-for="(s, i) in sessions" :key="s.session_id" :value="s.session_id">对话 {{ sessions.length - i }}</option></select></label>
    <p v-if="error" role="alert">{{ error }} <button v-if="!blocked" @click="view ? refresh() : restore()">重新读取</button></p>
    <p v-if="!loading && !error && !view?.turns.length" class="tutor-empty">可以从课程中的概念、步骤或例子问起。</p>
    <ol v-if="view?.turns.length" class="messages" aria-live="polite">
      <li v-for="turn in view?.turns ?? []" :key="turn.turn_id">
        <p class="learner"><strong>你</strong> {{ turn.learner_text }}</p>
        <div v-if="turn.status === 'completed'" class="answer" :class="{ insufficient: turn.outcome === 'insufficient_evidence' }">
          <strong>{{ turn.outcome === 'socratic_prompt' ? 'Tutor · 引导思考' : 'Tutor' }}</strong>
          <p v-if="turn.outcome === 'insufficient_evidence'">{{ noSupport }}</p>
          <p v-else><template v-for="(part, i) in parts(turn.answer ?? '', turn.citations)" :key="i"><button v-if="part.citation" class="citation" :title="`Evidence ${part.citation.evidence_id}`" :aria-label="`定位出处 ${part.text}`" @click="seek(part.citation)">{{ part.text }}</button><span v-else>{{ part.text }}</span></template></p>
          <p v-if="turn.evaluation"><strong>对你的回复：</strong><template v-for="(part, i) in parts(turn.evaluation, turn.citations)" :key="i"><button v-if="part.citation" class="citation" :title="`Evidence ${part.citation.evidence_id}`" :aria-label="`定位出处 ${part.text}`" @click="seek(part.citation)">{{ part.text }}</button><span v-else>{{ part.text }}</span></template></p>
          <details v-if="turn.citations.length"><summary>核对课程原文</summary><blockquote v-for="c in turn.citations" :key="c.evidence_id"><p>{{ c.text }}</p><div class="citation-actions"><button class="citation" @click="seek(c)">定位出处 {{ formatMillisRange(c.start_ms, c.end_ms) }}</button><button v-if="canNote" type="button" @click="seek(c, 'note')">记下这一段</button></div></blockquote></details>
        </div>
        <p v-else-if="turn.status === 'failed' || turn.status === 'cancelled'" role="status">{{ turn.status === 'cancelled' ? '已取消。' : failureMessage(turn.error_code) }} <code v-if="turn.status === 'failed' && turn.error_code">{{ turn.error_code }}</code></p>
        <p v-else role="status">Tutor 正在查找课程证据… <button @click="cancel">取消</button></p>
      </li>
    </ol>
    <p v-if="exhausted && !trialEnded">本对话预算已用完，请开启新对话。</p>
    <form class="tutor-compose" @submit.prevent="send">
      <label><input v-model="socratic" type="checkbox" :disabled="busy || !!pending" /> Socratic · 用问题引导我</label>
      <label for="tutor-message">向课程 Tutor 提问</label>
      <textarea id="tutor-message" v-model="draft" maxlength="2000" rows="3" :disabled="busy || !!pending || blocked"
        placeholder="可以继续追问：为什么？能举个例子吗？" @keydown.enter="sendOnEnter"
        @compositionstart="composing = true" @compositionend="composing = false" @blur="composing = false" />
      <button type="submit" :disabled="busy || !!activeTurn || loading || blocked || exhausted || (!pending && (trialEnded || !draft.trim()))">{{ pending ? '重试同一条消息' : '发送' }}</button>
    </form>
  </section>
</template>

<style scoped>
.tutor { display: grid; gap: 14px; min-width: 0; padding: 20px; border: 1px solid var(--color-border); border-radius: var(--radius-lg); background: var(--color-surface); }
header { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
h2, p { margin: 0; }
.boundary { color: var(--color-ink-soft); font-size: 13px; line-height: 1.6; }
.tutor-empty { padding: 16px; border-radius: var(--radius-md); background: var(--color-canvas); color: var(--color-ink-soft); }
button, select, textarea { font: inherit; color: var(--color-ink); background: var(--color-surface); border: 1px solid var(--color-border); border-radius: var(--radius-md); padding: 8px 12px; }
button { cursor: pointer; }
button:disabled { opacity: .55; cursor: default; }
.tutor-compose { display: grid; gap: 10px; padding-top: 16px; border-top: 1px solid var(--color-border); }
.tutor-compose label[for] { font-weight: 650; }
textarea { min-width: 0; resize: vertical; line-height: 1.65; font-size: 16px; }
.tutor-compose button[type="submit"] { justify-self: end; color: white; background: var(--color-brand); border-color: var(--color-brand); }
.messages { list-style: none; padding: 0; margin: 0; display: grid; gap: 20px; }
.messages li { display: grid; gap: 12px; }
.learner, .answer { line-height: 1.65; white-space: pre-wrap; overflow-wrap: anywhere; }
.learner { justify-self: end; max-width: min(94%, 40ch); padding: 12px 16px; border-radius: var(--radius-lg); background: var(--color-brand-soft); }
.answer { display: grid; gap: 8px; }
.insufficient { padding-inline-start: 12px; border-inline-start: 3px solid var(--color-ink-soft); }
.citation { padding: 3px 7px; margin-inline: 2px; color: var(--color-warning); background: var(--color-evidence-surface); font-size: 13px; font-variant-numeric: tabular-nums; }
.citation-actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
blockquote { margin: 10px 0; padding: 10px 12px; border-inline-start: 2px solid var(--color-warning); }
summary { width: fit-content; cursor: pointer; color: var(--color-brand-strong); }
@media (max-width: 1024px) { button { min-height: 44px; } }

.tutor--lesson { gap: 12px; padding: 0; border: 0; background: transparent; }
.lesson-conversation { justify-content: end; min-height: 32px; }
.lesson-conversation__choose { margin-inline-end: auto; min-width: 0; }
.lesson-conversation select { max-width: min(250px, 57vw); color: var(--color-ink-soft); font-size: 13px; text-overflow: ellipsis; }
.lesson-conversation button, .lesson-actions button { font-size: 13px; color: var(--color-brand); }
.tutor--lesson .messages { gap: 16px; }
.tutor--lesson .messages li { gap: 14px; }
.tutor--lesson .learner { padding: 10px 14px; font-weight: 750; border-radius: 13px 13px 4px 13px; }
.tutor--lesson .answer { gap: 11px; font-size: 15px; }
.tutor--lesson .answer strong { font-weight: 750; }
.answer-byline { display: flex; align-items: center; gap: 8px; margin-bottom: 3px; color: var(--color-ink-soft); font-size: 13px; }
.answer-byline span { color: var(--color-brand); background: var(--color-brand-soft); border-radius: 7px; padding: 1px 5px; font-size: 16px; }
.tutor--lesson .citation { min-height: 25px; padding: 1px 5px; margin-inline: 2px; border: 0; border-radius: 4px; background: var(--color-brand-soft); color: var(--color-brand-strong); font-weight: 700; }
.tutor--lesson .citation[aria-expanded="true"] { color: white; background: var(--color-brand); }
.lesson-actions { display: flex; gap: 8px; flex-wrap: wrap; padding-top: 12px; margin-top: 4px; border-top: 1px solid var(--color-border); }
.lesson-actions .practice-shortcut { color: white; background: var(--color-brand); border-color: var(--color-brand); font-weight: 750; }
.followups { display: grid; gap: 5px; }
.followups h3 { font-size: 13px; color: var(--color-ink-soft); margin: 0; }
.followups button { text-align: start; color: var(--color-brand-strong); font-size: 13px; padding: 4px 8px; border-radius: 6px; }
.followups summary { padding: 4px 0; font-size: 13px; }
.followups__questions { display: grid; gap: 5px; padding-top: 4px; }
.lesson-compose { display: grid; gap: 5px; }
.lesson-compose__row { display: flex; gap: 6px; align-items: end; border: 1px solid var(--color-border); border-radius: 12px; padding: 5px; background: var(--color-canvas); }
.learner small { display: block; font-weight: 500; color: var(--color-brand); }
.focus-row { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--color-ink-soft); }
.focus-row button { flex: none; padding: 5px 8px; color: var(--color-brand); }
.lesson-compose textarea { flex: 1; min-width: 0; min-height: calc(1.65em + 10px); max-height: 12rem; field-sizing: content; overflow: auto; box-sizing: border-box; background: transparent; border: 0; padding: 5px 8px; resize: vertical; }
.lesson-compose button { color: white; background: var(--color-brand); padding: 4px 10px; min-width: 36px; min-height: 36px; font-weight: 750; }
.lesson-compose label { color: var(--color-ink-soft); font-size: 12px; }
.conversation-skeleton { display: grid; gap: 10px; color: var(--color-ink-soft); }
.conversation-skeleton div { height: 20px; border-radius: 6px; background: var(--color-surface-subtle); }
.conversation-skeleton div:first-of-type { width: 58%; margin-inline-start: auto; }
.conversation-skeleton div:last-child { width: 85%; }
@media (min-width: 1025px) {
  .tutor--lesson .lesson-conversation { position: absolute; inset: 17px 22px auto 72px; align-items: start; pointer-events: none; }
  .lesson-conversation__choose { margin-top: 24px; }
  .lesson-conversation :is(select, button) { pointer-events: auto; }
  .lesson-conversation select { border: 0; padding: 0; background: transparent; }
}
@media (max-width: 1024px) {
  .tutor--lesson .learner, .tutor--lesson .answer { font-size: 15px; }
}
</style>
