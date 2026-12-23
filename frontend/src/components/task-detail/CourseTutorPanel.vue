<script setup lang="ts">
import ConversationTabs from "./ConversationTabs.vue";
import LearningPath from "./LearningPath.vue";
import { computed, onActivated, onBeforeUnmount, onDeactivated, nextTick, ref, watch } from "vue";
import { cancelTutorTurn, continueTutorSession, createTutorSession, getTutorSession, listTutorSessions, submitTutorTurn } from "../../api/tutor";
import type { PersonalTutor, TutorProviderMode, TutorPractice, TutorQuestion, TutorSession, TutorTurn, TutorView } from "../../api/tutor";
import type { Citation } from "../../api/study";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import { MAX_SCOPE_SEGMENTS } from "../../api/learningScope";
import { randomUuid } from "../../utils/randomUuid";
import { formatMillisRange, formatMillisToClock, frameClock } from "../../utils/time";
import { replayCue, speechStep } from "./coachingReplay";
import CoachingObservation from "./CoachingObservation.vue";
import { prompts } from "./guide";
import type { ResultLearningPackage } from "../../types/result";
import type { CourseChapterResponse } from "../../types/chapter";
import { MAX_TUTOR_QUESTION, tutorDrafts, type TutorRequest } from "./tutorDrafts";
import { replayContext, type EvidenceSeekContext } from "./evidenceSeekGuard";

import { canCompare, canUseRelated, guidance, planNotice, ratingNames, readTopic, type CoachSelection, type Guidance, type Observation, type TopicDetail } from "../../api/learningPlan";
import { usePlan } from "./learningPlan";
import FrameRegionPicker from "./FrameRegionPicker.vue";
import { validCrop, type FrameCrop } from "../../api/tutorFrame";
import FrameMatches from "./FrameMatches.vue";
import FramePicker from "./FramePicker.vue";
import TutorModelSetup from "./TutorModelSetup.vue";
import TutorUsage from "./TutorUsage.vue";
import QuestionHistory from "./QuestionHistory.vue";
import RememberTopic from "./RememberTopic.vue";
import CourseSourceChip from "./CourseSourceChip.vue";
import { Bottom, Camera, EditPen } from "@element-plus/icons-vue";
import SparkIcon from "../ui/SparkIcon.vue";
import GuideNotes from "./GuideNotes.vue";
import LessonAnswer from "./LessonAnswer.vue";
import LessonReading from "./LessonReading.vue";
import CompareFrames from "./CompareFrames.vue";
import CourseSourceCard from "./CourseSourceCard.vue";
import { revealLessonItem } from "./lessonScroll";

const props = defineProps<{ taskId: string; userId?: number; waitingMessage?: string; canNote?: boolean; lesson?: boolean; suggestionsVisible?: boolean; visualOnly?: boolean;
  materials?: ResultLearningPackage | null; chapters?: CourseChapterResponse[]; playbackMs?: number; pauseForQuestion?: () => number | undefined; courseTitle?: string; demoCourse?: { followups: string[]; questions: string[]; topics: Array<{ question: string; title: string }> } }>();
const emit = defineEmits<{ seek: [milliseconds: number, context: EvidenceSeekContext]; note: [milliseconds: number, context: EvidenceSeekContext, question?: string];
  replay: [milliseconds: number, context: EvidenceSeekContext]; practice: [request: TutorPractice]; lessonNote: []; courseQa: []; accessFailure: [] }>();
const view = ref<TutorView | null>(null);
const sessions = ref<TutorSession[]>([]);
const historyRevision = ref<number>();
const questionHistory = ref<InstanceType<typeof QuestionHistory>>();
const supportsContinuation = ref(false);
let continuing: { turn: string; key: string } | undefined;
const providerMode = ref<TutorProviderMode>();
const personal = ref<PersonalTutor>();
async function reloadModel() {
  const version = epoch;
  try {
    const result = await listTutorSessions(props.taskId);
    if (version === epoch) personal.value = result.personal;
  } catch {
    if (version === epoch) error.value = "模型用途已保存，暂时无法核对课程状态。请重新读取。";
  }
}
const modelBlocked = computed(() => personal.value &&
  (!personal.value.configured || personal.value.remaining === 0 || personal.value.unsettled));
const coverageText = { plan: "基于所选记录", transcript: "已查阅整课原文", windows: "已查阅相关片段", passage: "仅依据本段", frames: "仅依据画面" };
const trialLeft = ref<number>();
const trialClosed = ref(false);
const trialEnded = computed(() => trialClosed.value || (providerMode.value === "deepseek-flash" && trialLeft.value === 0));
const trialNotice = computed(() => trialClosed.value ? "本次试学已结束。仍可查看回答、回看出处和记录笔记。" :
  trialLeft.value === undefined ? "试学次数有限。" :
  trialEnded.value ? "试学次数已用完，仍可查看回答和出处。" : `本课所有对话共用试学额度，最多还可生成 ${trialLeft.value} 次。`);
function failureMessage(code: string | null) {
  if (code === "MODEL_VERSION_CONFLICT" || code === "MODEL_TUTOR_ROUTE_REQUIRED")
    return "模型连接已变更，请在模型管理里核对后再提问。";
  if (code?.startsWith("LEARNING_")) return "计划已变更或移除。请在计划里重新选择。";
  if (code === "TUTOR_DAILY_LIMIT") return "今天的问答次数已用完。可继续看课、核对出处和保存笔记。";
  if (code === "TUTOR_FRAME_UNAVAILABLE") return "没有读到清晰可用的画面。请把视频停在要问的位置，再选择画面。";
  if (code === "TUTOR_FRAME_REQUIRED") return "这节课没有可用字幕。请选择画面，或勾选自动找画面。";
  if (code === "TUTOR_FRAME_LIMIT") return "时间点过多，请只保留要对照的几个位置。";
  if (code === "TUTOR_FRAME_NOT_CITED") return "回答缺少对应的画面证据，未发布回答。";
  if (code === "TUTOR_FLASH_TRUNCATED") return "模型已用完本次输出额度，未生成完整答案。提问已保存，没有自动重发。可以单独问其中一步。";
  if (code === "TUTOR_FOCUS_UNAVAILABLE") return "这个时间没有可核对的字幕。请改选一句原文，或取消时间限制。";
  if (code === "TUTOR_FLASH_TIMEOUT" || code === "TUTOR_UNKNOWN_MODEL_OUTCOME" || code === "TUTOR_FLASH_UNRESOLVED_CHARGE")
    return "暂时无法确认模型是否已处理请求。已停止生成，请勿重复发送。";
  if (code === "TUTOR_FLASH_COST_BUDGET" || code === "TUTOR_FLASH_GRANT_EXPIRED" || code === "TUTOR_FLASH_TRIAL_STOPPED")
    return "本课试学额度已用完或授权已结束。已保存的回答仍可查看。";
  if (code === "TUTOR_CITATION_MISMATCH") return "回答的引用未通过核对，未发布回答。";
  if (code === "TUTOR_PROTOCOL_FAILURE") return "回复没有通过完整性检查，未发布回答。你的提问已保存，没有自动重发。";
  return "本轮未完成，未发布回答。";
}
const plan = usePlan();
const guide = ref<Guidance>();
const requested = ref<CoachSelection>();
const confirmed = ref<TopicDetail>();
const notePreview = ref<Observation[]>([]);
const guideError = ref("");
const invalidGuide = computed(() => !!guide.value && (!confirmed.value || guide.value.revision !== passageRevision.value));
// The Agent follows the latest completed step for this exact review version.
// A failed turn or an ordinary question does not advance that conversation.
function lastGuidance(selection?: TutorTurn["guided"]) {
  if (!selection) return;
  return view.value?.turns.filter(t => t.status === "completed" && t.guided?.topic_id === selection.topic_id &&
    t.guided.expected_version === selection.expected_version && t.guided.focus === selection.focus && t.guided.previous_turn_id === selection.previous_turn_id).at(-1);
}
function latestVariant(step: TutorTurn["guided"]) {
  if (step?.focus !== "adaptive") return;
  return view.value?.turns.filter(t => t.status === "completed" && t.guided?.topic_id === step.topic_id &&
    t.guided.expected_version === step.expected_version && t.guided.focus === "adaptive" &&
    t.guided.previous_turn_id === step.previous_turn_id && t.next_action?.kind === "practice").at(-1)?.next_action?.text;
}
const priorGuidance = computed(() => lastGuidance(guide.value));
const guidePrompt = computed(() => {
  if (!confirmed.value) return;
  const prior = priorGuidance.value;
  const step = prior?.next_action;
  return prior && step && (step.kind !== "practice" || guide.value?.focus === "adaptive") ? (replayCue(prior) ?? step.text) : confirmed.value.question;
});
const guideNotice = computed(() => {
  if (!guide.value) return "";
  const record = guide.value.answer_version ? "第 " + guide.value.answer_version + " 版作答、" : "";
  const imageKind = confirmed.value?.origin?.sources.some(s => s.region) ? " 帧画面中的选区" : " 帧画面";
  const images = guide.value.frame_count ? "和 " + guide.value.frame_count + imageKind : "";
  if (guide.value.focus === "related") return priorGuidance.value
    ? "用最新笔记和回复在本课查找原文。发送本次回复、本项辅导对话、原出处和补充原文。不带入原题。"
    : "发送问题、最新笔记、自评、原出处和从本课查到的相关原文。不发送当时的作答、原题、旧笔记或画面。";
  const history = guide.value.focus === "adaptive" && confirmed.value?.prior_path?.length
    ? "另参考本项过往的推理环节及提示后的表现。" : "";
  if (priorGuidance.value && latestVariant(guide.value)) return "发送本次回复、最近一道变式及后续对话、所选出处" + images + "。不带入原题或笔记。" + history;
  if (priorGuidance.value) return "发送本次回复、原题、本项辅导对话、所选出处" + images + history;
  if (guide.value.focus === "adaptive") return "发送问题、原题、最近两次笔记、自评和所选出处" + images +
    (guide.value.previous_turn_id ? "，以及下方列出的上轮辅导记录" : "") + "。不发送当时的作答。" + history;
  if (guide.value.focus === "comparison") return "发送问题、原题、最近两次笔记、自评和所选出处" + images + "。不发送当时的作答。";
  if (guide.value.focus === "reflection") return "发送问题、原题、最新复习笔记、自评和所选出处" + images + "。不发送当时的作答。";
  return "发送问题、原题、" + record + "自评" + (notePreview.value.length ? "和最近笔记" : "") + "、所选出处" + images;
});
async function confirmGuide(value: Guidance) {
  confirmed.value = undefined;
  notePreview.value = [];
  guideError.value = "";
  try {
    const detail = await readTopic(props.taskId, value.revision, value.topic_id);
    if (value !== guide.value) return;
    const { topic, history } = detail;
    if (topic.version !== value.expected_version || topic.revision !== value.revision ||
        (value.focus === "adaptive" && (!topic.supports_adaptive || !canCompare(detail) ||
          topic.prior_coaching?.turn_id !== value.previous_turn_id)) ||
        (value.focus === "comparison" && !canCompare(detail)) ||
        (value.focus === "related" && !canUseRelated(detail)) ||
        (value.focus === "reflection" && (!topic.supports_reflection_focus ||
          !history[0]?.reflection.trim() || history[0].version !== value.expected_version)) ||
        topic.answer_version !== value.answer_version || guidance(topic).frame_count !== value.frame_count) {
      guideError.value = "所选记录已更新，请从计划里重新选择。";
      return;
    }
    if (!priorGuidance.value) {
      notePreview.value = value.focus === "comparison" || value.focus === "adaptive" ? [history[1]!, history[0]!]
        : history[0]?.reflection.trim() ? [history[0]] : [];
    }
    confirmed.value = topic;
  } catch (error) { if (value === guide.value) guideError.value = planNotice(error); }
}
watch(guide, value => {
  confirmed.value = undefined;
  notePreview.value = [];
  if (value) void confirmGuide(value);
}, { flush: "sync" });
watch(() => plan?.list.value, list => {
  if (!guide.value || pending.value) return;
  const entry = list?.topics.find(t => t.topic_id === guide.value?.topic_id);
  if (!entry || entry.version !== guide.value.expected_version) void confirmGuide(guide.value);
});
const draft = ref("");
const supportsFocus = ref(false);
const passageRevision = ref<number>();
const limitToPassage = ref<boolean>();
const anchor = ref<number>();
// Only the timestamp goes to Tutor. The preview is local, never evidence.
const anchorPreview = ref<string>();
// Only explicit pins can survive a successful send. Keep that choice in
// this editor instance, never in a restored draft or across conversations.
const frames = ref<number[]>([]);
const keepPins = ref(false);
const carriedFrom = ref<string>();
const findFrames = ref(false);
const framesOnly = ref(false);
const supportsFrameSearch = ref(false);
const supportsFrameCrop = ref(false);
const crop = ref<FrameCrop>();
const supportsFramesOnly = ref(false);
const visual = computed(() => frames.value.length > 0 || findFrames.value);
watch(visual, enabled => {
  if (!enabled) {
    crop.value = undefined;
    framesOnly.value = false;
  }
}, { flush: "sync" });
// A textual restriction can narrow a new request, never widen one or
// modify a pending retry. The learner can still change the checkbox.
const asksForImageOnly = computed(() => visual.value && supportsFramesOnly.value &&
  /(?:^|[。！？；，,\n])\s*(?:请)?(?:只|仅)(?:看|根据|依据|按)(?:当前|这张|这幅|所选|本)?(?:画面|图中|图上|图片|截图)|\b(?:based on|using) only (?:the |this )?(?:image|frame|screenshot)\b/i.test(draft.value));
watch(asksForImageOnly, restricted => {
  if (restricted && !pending.value && !framesOnly.value) framesOnly.value = true;
});
const needsFrame = computed(() => props.visualOnly && !!personal.value && !guide.value && !visual.value);
const frameLimit = computed(() => personal.value?.max_frames ?? 0);
const framePicker = ref<InstanceType<typeof FramePicker>>();
const invalidVisual = computed(() => visual.value && ((framesOnly.value && !supportsFramesOnly.value) || !frameLimit.value || frames.value.length > frameLimit.value
  || (crop.value && (!framesOnly.value || !supportsFrameCrop.value || findFrames.value || !validCrop(crop.value, frames.value)))
  || passageRevision.value === undefined || anchor.value !== undefined));
const frameHint = ref("");
const canKeepPins = computed(() => frames.value.length && !findFrames.value && !framesOnly.value &&
  !crop.value && !invalidVisual.value && !guide.value && !props.visualOnly);
watch([frames, findFrames, framesOnly, crop], () => {
  keepPins.value = false;
  carriedFrom.value = undefined;
}, { flush: "sync" });
function togglePins() {
  if (keepPins.value && carriedFrom.value) clearFrames();
  else keepPins.value = !keepPins.value;
}
function clearFrames() {
  frames.value = [];
  findFrames.value = false;
  frameHint.value = "";
}
function chooseRegion(choice: FrameCrop) {
  if (busy.value || pending.value || findFrames.value || !validCrop(choice, frames.value)) return;
  framesOnly.value = true;
  crop.value = choice;
  frameHint.value = "";
  void nextTick(() => editor.value?.focus());
}
function removeFrame(at: number) {
  if (pending.value || busy.value) return;
  const index = frames.value.indexOf(at);
  if (index < 0) return;
  if (crop.value) crop.value = { ...crop.value, frame_ids: crop.value.frame_ids.filter((_, i) => i !== index) };
  frames.value = frames.value.filter(t => t !== at);
  frameHint.value = "";
}
function pinFrame() {
  if (crop.value) return;
  if (guide.value || anchor.value !== undefined || busy.value || pending.value || frames.value.length >= frameLimit.value) return;
  const at = props.pauseForQuestion ? props.pauseForQuestion() : props.playbackMs;
  if (at === undefined) { frameHint.value = "请等画面加载完成，再选取。"; return; }
  if (frames.value.includes(at)) { frameHint.value = "已选此刻。移动播放位置后可再选一帧。"; return; }
  frameHint.value = "";
  frames.value = [...frames.value, at];
  if (frames.value.length === frameLimit.value) findFrames.value = false;
  void nextTick(() => editor.value?.focus());
}
function chooseFrames(positions: number[]) {
  if (crop.value) return;
  if (guide.value || anchor.value !== undefined || busy.value || pending.value || positions.length > frameLimit.value) return;
  frames.value = positions;
  findFrames.value = false;
  frameHint.value = "";
  void nextTick(() => editor.value?.focus());
}
function reuseFrames(turn: Pick<TutorTurn, "observed_ms" | "frames_only" | "frame_crop">) {
  if (guide.value || anchor.value !== undefined || busy.value || pending.value || visual.value) return;
  frames.value = turn.observed_ms?.slice() ?? [];
  framesOnly.value = !!turn.frames_only && !!frames.value.length;
  crop.value = turn.frame_crop;
  void nextTick(() => editor.value?.focus());
}
const passageOnly = computed({
  get: () => anchor.value !== undefined && (limitToPassage.value ?? (passageRevision.value !== undefined && Boolean(anchorPreview.value))),
  set: (value: boolean) => { limitToPassage.value = value; },
});
const passageUnavailable = computed(() => passageOnly.value && passageRevision.value === undefined);
const anchorClock = (ms: number) => formatMillisToClock(ms).replace(/^00:/, "");
const noSupport = "检索到的片段不足以回答。试试选中相关字幕，或补充一个关键词。";
const socratic = ref(false);
const busy = ref(false);
const loading = ref(true);
const error = ref("");
const editor = ref<HTMLTextAreaElement>();
const conversation = ref<HTMLElement>();
// KeepAlive preserves the draft, but detaching the log resets its native scroll.
let readingPosition = 0;
function rememberPosition() {
  const log = conversation.value;
  if (visible && log?.clientHeight) readingPosition = log.scrollTop;
}
const lastCompleted = computed(() => view.value?.turns.filter(turn => turn.status === "completed").at(-1));
const latestTurn = computed(() => view.value?.turns.at(-1));
const relatedReview = computed(() => {
  const turn = latestTurn.value;
  if (!plan || !turn || turn.guided || guide.value || turn.outcome !== "answered" || turn.frame_crop ||
      props.taskId !== plan.task.value || props.userId !== plan.owner.value ||
      view.value?.session.revision !== plan.list.value?.revision) return;
  return plan.marks.value.find(mark => turn.citations.some(link =>
    !link.region && link.evidence_id === mark.evidence_id && link.source_type === mark.source_type &&
    link.start_ms === mark.start_ms && link.end_ms === mark.end_ms
  ) && !plan.list.value?.topics.some(t => t.topic_id === mark.topic_id && t.turn_id === turn.turn_id));
});
const followable = computed(() => {
  const turn = latestTurn.value;
  // A restricted turn must not silently become a question with conversation
  // history. Its existing source controls let the learner choose what to share.
  return personal.value && !guide.value && !exhausted.value && !trialEnded.value && !blocked.value &&
    turn?.status === "completed" && !turn.guided && !turn.passage_only && !turn.frames_only ? turn : undefined;
});
const openCheck = computed(() => followable.value?.outcome === "socratic_prompt" ? followable.value : undefined);
const transferFrom = computed(() => {
  const turn = followable.value, current = view.value;
  // Leave room to answer the check. A text follow-up never resends pixels.
  if (!current || turn?.outcome !== "answered" || turn.observed_ms?.length || props.visualOnly ||
      modelBlocked.value || !personal.value || personal.value.remaining < 2 ||
      current.session.max_calls - current.session.model_calls < 2 || turnsLeft.value < 2) return;
  return turn;
});
const checkBusy = computed(() => loading.value || busy.value || !!pending.value || !!activeTurn.value ||
  anchor.value !== undefined || (visual.value && !carriedFrom.value) || !!draft.value.trim());
function prepareTransfer(turn: TutorTurn) {
  if (turn !== transferFrom.value || checkBusy.value) return;
  socratic.value = true;
  compose("用刚才的原理换个新情境考我。给全必要条件，只问一个需要我自己判断的问题，先别说答案。");
}
function respondToCheck(turn: TutorTurn, withQuestion: boolean) {
  if (turn !== openCheck.value || checkBusy.value) return;
  if (turn.observed_ms?.length) reuseFrames(turn);
  socratic.value = withQuestion;
  if (!withQuestion) draft.value = "现在请完整解答我刚才想弄懂的问题。说明刚才让我检查的那一步为什么重要。";
  void nextTick(() => editor.value?.focus());
}
function showLatest(focus = false) {
  const log = conversation.value;
  if (!visible || !log?.clientHeight) return;
  const turn = log.querySelector<HTMLElement>(".messages > li:last-child");
  if (!turn) return;
  const guidance = turn.querySelector(".next-action")?.closest<HTMLElement>(".answer");
  revealLessonItem(guidance ?? turn);
  if (focus) turn.focus({ preventScroll: true });
  rememberPosition();
}
// A queued turn is much shorter than its answer. Follow it once on completion
// only if the waiting indicator was in view, never on unrelated poll updates.
watch([() => latestTurn.value?.turn_id, () => latestTurn.value?.status], async ([id, status], [previous, before]) => {
  if (id !== previous) readingPosition = 0;
  if (!props.lesson || !id || !visible) return;
  const log = conversation.value;
  if (previous === id) {
    if (before !== "queued" && before !== "running" || status === "queued" || status === "running") return;
    const indicator = log?.querySelector(".messages > li:last-child > [role=status]")?.getBoundingClientRect();
    if (!log || !indicator || selectedSource.value) return;
    const viewport = log.getBoundingClientRect();
    if (indicator.bottom <= Math.max(0, viewport.top) || indicator.top >= Math.min(window.innerHeight, viewport.bottom)) return;
  }
  await nextTick();
  if (!log || conversation.value !== log || id !== latestTurn.value?.turn_id) return;
  // Keep the phone's conversation header in view for a single saved question.
  if (getComputedStyle(log).overflowY === "visible" && !previous && !busy.value && view.value?.turns.length === 1) return;
  showLatest();
});
const selectedSource = ref<{ turn: string; citation: Citation; series?: Citation[]; replay?: true | "listen";
  point?: number; opener?: HTMLButtonElement; key: symbol }>();
const topicBySession = ref<Record<string, string>>({});
const namedSessions = computed(() => sessions.value.filter(session => topicBySession.value[session.session_id]));
const textSources = (turn: TutorTurn) => turn.citations.filter(c => c.source_type !== "FRAME");
function practice(turn: TutorTurn, question = turn.learner_text, sources = textSources(turn), anchorMs = turn.anchor_ms) {
  if (!view.value || !sources.length) return;
  emit("practice", {
    taskId: props.taskId, revision: view.value.session.revision, question,
    ...(turn.guided && { origin: "coach" as const }),
    anchorMs: anchorMs ?? undefined,
    sources: sources.map(({ evidence_id, start_ms, end_ms, text, source_type }) =>
      ({ evidence_id, start_ms, end_ms, text, source_type })),
  });
}
const followups = computed(() => {
  if (props.demoCourse) return props.demoCourse.followups;
  const turn = lastCompleted.value;
  const questions = prompts(props.materials, props.chapters ?? [],
    turn ? turn.citations[0]?.start_ms ?? -1 : props.playbackMs ?? 0,
    turn ? { question: turn.learner_text, answer: turn.answer ?? "", insufficient: turn.outcome === "insufficient_evidence" } : undefined);
  if (questions.length) return questions;
  return view.value?.continuation ? ["请用另一个例子解释这一步。"] : [
    `《${props.courseTitle || "这门课"}》里的核心概念是什么？`, "能带我走一遍这节课的例题吗？",
  ];
});
const outline = "按授课顺序梳理整节课。每个重要例子解决了什么问题，和前面有什么关系？请标出关键转折，方便我回看。";
const canOutline = computed(() => personal.value && !props.visualOnly && !guide.value && !visual.value &&
  anchor.value === undefined && !view.value?.turns.length && !pending.value && !blocked.value);
const fallbackPrefix = computed(() => !supportsFocus.value && anchor.value !== undefined
  ? `关于 ${anchorClock(anchor.value)} 这段：` : "");
const outgoing = computed(() => {
  const text = draft.value.trim();
  return fallbackPrefix.value && !text.startsWith(fallbackPrefix.value) ? fallbackPrefix.value + text : text;
});
const hasQuestion = computed(() => outgoing.value.length <= MAX_TUTOR_QUESTION && Boolean(draft.value.trim()) && draft.value.trim() !== fallbackPrefix.value);
function removeAnchor() {
  if (fallbackPrefix.value && draft.value.startsWith(fallbackPrefix.value)) draft.value = draft.value.slice(fallbackPrefix.value.length);
  anchor.value = undefined;
  anchorPreview.value = undefined;
  limitToPassage.value = undefined;
}
function broaden(turn: TutorTurn) {
  if (busy.value || pending.value || draft.value.trim() || anchor.value !== undefined || turn.anchor_ms == null) return;
  compose(undefined, turn.anchor_ms);
  passageOnly.value = false;
  draft.value = turn.learner_text;
}
function continuedInCourse(turn: TutorTurn) {
  return view.value?.turns.some(later => later.ordinal > turn.ordinal && !later.passage_only
    && later.status === "completed" && later.learner_text === turn.learner_text && later.anchor_ms === turn.anchor_ms);
}
function compose(text?: string, at?: number, original?: string) {
  if (busy.value || pending.value || blocked.value || guide.value) return;
  if (at !== undefined) {
    clearFrames();
    // Choosing a subtitle should not overwrite an unfinished question.
    removeAnchor();
    anchor.value = at;
    anchorPreview.value = original;
    if (!draft.value.trim() && !supportsFocus.value && !loading.value) draft.value = text ?? "";
  } else if (text !== undefined && !hasQuestion.value) {
    draft.value = text;
    anchor.value = undefined;
  } else if (text === undefined) {
    removeAnchor();
  }
  void nextTick(() => editor.value?.focus());
}
function startNew() {
  newConversation();
  void nextTick(() => editor.value?.focus());
}
function prepareGuidance(selection: CoachSelection) {
  requested.value = selection;
}
function attachGuidance(selection: Guidance, followUp = false) {
  if (activeTurn.value || busy.value || pending.value || blocked.value || loading.value) return;
  if (selection.revision !== passageRevision.value || !personal.value) {
    error.value = "课程或辅导模式已变更，请重新打开计划。";
    return;
  }
  // Starting from a note always uses the note. Only an explicit response to
  // an existing challenge continues its dialogue instead.
  if (!followUp && (selection.focus || selection.variation || exhausted.value || !lastGuidance(selection))) newConversation();
  if (draft.value.trim() || anchor.value !== undefined || visual.value || guide.value) {
    error.value = "还有一条未发送的问题。请先处理草稿，再从计划进入辅导。";
    return;
  }
  error.value = "";
  socratic.value = false;
  guide.value = selection;
  if (!followUp) {
    if (selection.focus === "adaptive") {
      draft.value = "请根据我前后两次的思路，选最适合我的下一步。还卡住就换种方式引导，想清楚了就用新情境考我。先别给答案。";
    } else if (selection.focus === "comparison") {
      draft.value = "请对照我最近两次笔记，指出思路发生了什么变化。围绕我之前卡住的一步，换个条件考考我。先别给答案。";
    } else if (selection.focus === "related") {
      draft.value = "请结合本课其他相关原文，核对我最新笔记里的思路。只问一个能帮我自己发现问题的问题。";
    } else if (selection.focus === "reflection") {
      draft.value = "请根据我最新的复习笔记，检查我现在的理解。给我一条线索，让我自己完成下一步。";
    } else {
      draft.value = selection.variation
        ? "请根据这次复习的画面，只改一个条件，问我一个需要推理的新问题。让我先作答。"
        : "请针对我的思路和卡点，帮我理清关键的一步。让我自己完成下一步。";
    }
  }
  void nextTick(() => editor.value?.focus());
}
function nextStep(turn: TutorTurn) {
  const step = turn.next_action;
  if (!step || !turn.guided || !view.value) return;
  if (step.kind === "replay") {
    const source = turn.citations.find(c => c.evidence_id === step.evidence_id);
    if (!source) return;
    if (!props.lesson) seek(source);
    else playSource(turn.turn_id, source, speechStep(turn));
  } else if (step.kind === "practice") {
    practice(turn, step.text);
  } else {
    void respond(turn);
  }
}
const responseBlocked = computed(() => busy.value || !!pending.value || exhausted.value || !!guide.value || !!activeTurn.value);
function currentProblem(turn: TutorTurn) {
  const step = turn.guided;
  return latestVariant(step) ?? (step && plan?.list.value?.topics.find(t => t.topic_id === step.topic_id &&
    t.revision === view.value?.session.revision && t.version === step.expected_version)?.question);
}
async function respond(turn: TutorTurn, intent?: "switch" | "verify") {
  if (!turn.guided || !view.value || lastGuidance(turn.guided) !== turn || responseBlocked.value) return;
  const version = epoch;
  try {
    const { topic } = await readTopic(props.taskId, view.value.session.revision, turn.guided.topic_id);
    if (!visible || version !== epoch || lastGuidance(turn.guided) !== turn || responseBlocked.value) return;
    if (topic.version !== turn.guided.expected_version) {
      error.value = "自评已更新，请从计划重新进入辅导。";
      return;
    }
    attachGuidance({ ...guidance(topic), ...turn.guided }, true);
    if (intent && guide.value && !draft.value.trim()) {
      draft.value = intent === "verify"
        ? "刚才这一步似乎和题设有矛盾。请先核对当前练习和你的假设，再给我一个符合题设的提示，先不要给出答案。"
        : "我还不知道从哪里开始。请换一种讲法，先示范一个小步骤，再让我自己试。";
    }
  } catch (reason) { if (version === epoch) error.value = planNotice(reason); }
}
const proposed = ref<{ question: string; ms?: number }>();
const proposalNotice = ref("");
function propose(question: string, ms?: number) {
  proposed.value = { question, ms };
}
defineExpose({ compose, showLatest, prepareGuidance, propose });
function title(question: string) {
  return props.demoCourse?.topics.find(topic => topic.question === question)?.title ?? question;
}
function playSource(turn: string, citation: Citation, listen = false) {
  selectedSource.value = { turn, citation, replay: listen ? "listen" : true, key: Symbol() };
}
function replaySource(citation: Citation) {
  if (!visible || !view.value) return;
  if (selectedSource.value?.replay) selectedSource.value = undefined;
  emit("replay", citation.start_ms, replayContext(citation, view.value.session.revision));
}
function listenSource(citation: Citation) {
  if (!visible || !view.value || citation.source_type !== "SUBTITLE") return;
  if (selectedSource.value?.replay === "listen") selectedSource.value = undefined;
  emit("replay", citation.start_ms, {
    ...replayContext(citation, view.value.session.revision), listenUntilMs: citation.end_ms,
  });
}
function previewing(turn: string, citation: Citation, point?: number) {
  const active = selectedSource.value;
  return active?.turn === turn && active.point === point && (active.series?.[0] ?? active.citation).evidence_id === citation.evidence_id;
}
function chooseSource(turn: string, citation: Citation, series?: Citation[], point?: number, opener?: HTMLButtonElement) {
  if (previewing(turn, citation, point)) {
    selectedSource.value = undefined;
  } else selectedSource.value = { turn, citation, series, point, opener, key: Symbol() };
}
const readPlayback = () => props.playbackMs;
function collapseReading(turn: string, start: number, end: number) {
  const active = selectedSource.value;
  if (active?.turn === turn && active.point != null && active.point >= start && active.point < end) selectedSource.value = undefined;
}
async function closePreview() {
  const opener = selectedSource.value?.opener;
  selectedSource.value = undefined;
  await nextTick();
  if (!opener?.isConnected || !visible) return;
  opener.focus({ preventScroll: true });
  revealLessonItem(opener, "nearest");
}

const blocked = ref(false);
const pending = ref<TutorRequest>();
const activeTurn = computed(() => view.value?.turns.find(t => t.status === "queued" || t.status === "running"));
const turnsLeft = computed(() => view.value ? (view.value.session.max_turns ?? 40) - view.value.turns.length : 0);
const exhausted = computed(() => !!view.value && (view.value.session.model_calls >= view.value.session.max_calls || turnsLeft.value <= 0));
const waitingSeconds = ref(0);
watch(() => activeTurn.value?.turn_id, (id, _, onCleanup) => {
  waitingSeconds.value = 0;
  if (!id) return;
  const start = performance.now();
  const ticker = setInterval(() => { waitingSeconds.value = Math.floor((performance.now() - start) / 1000); }, 1000);
  onCleanup(() => clearInterval(ticker));
});
const canBrowse = computed(() => !!framePicker.value && !pending.value && !busy.value && !blocked.value &&
  !activeTurn.value && !exhausted.value && view.value?.session.revision === passageRevision.value);
const canAskTopic = computed(() => !loading.value && !busy.value && !pending.value && !activeTurn.value && !exhausted.value &&
  !draft.value.trim() && !visual.value && anchor.value === undefined && !guide.value && !blocked.value);
function askTopic(heading: string, source: Citation) {
  if (!canAskTopic.value) return;
  const question = `关于「${heading}」，能换个例子讲清关键的一步吗？`;
  compose(undefined, source.start_ms);
  draft.value = question.length <= MAX_TUTOR_QUESTION ? question : "关于这一段，能换个例子讲清关键的一步吗？";
}
let epoch = 0;
let readSequence = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let createKey = randomUuid();
let visible = true;
const composing = ref(false);
let drafts: ReturnType<typeof tutorDrafts> | undefined;
let editorId: string | undefined;
const draftIds = ref(new Set<string>());

watch([loading, requested, busy, activeTurn], ([loading, selection, busy, running]) => {
  if (!selection || loading || busy || running || !visible) return;
  requested.value = undefined;
  if (pending.value) { error.value = "请先确认上次的发送结果，再从计划进入辅导。"; return; }
  if ("turn_id" in selection) {
    if (selection.revision !== historyRevision.value) error.value = "课程已更新或暂时无法打开历史辅导。请回到计划重新选择。";
    else void openQuestion(selection);
    return;
  }
  attachGuidance(selection);
}, { flush: "post" });

// Wait for reauthorization and draft restoration before applying a guide prompt.
watch([proposed, loading], ([suggestion, loading]) => {
  if (!suggestion || loading || !visible) return;
  proposed.value = undefined;
  if (busy.value || activeTurn.value || pending.value || guide.value || visual.value || draft.value.trim() ||
      anchor.value !== undefined || blocked.value || error.value || exhausted.value || openCheck.value) {
    proposalNotice.value = "已保留当前对话。请先处理已有内容，或新建对话后再从导学提问。";
    return;
  }
  if (suggestion.question.length > MAX_TUTOR_QUESTION) {
    proposalNotice.value = "要点超过提问长度，请用自己的话提问。";
    return;
  }
  compose(suggestion.question, suggestion.ms);
  draft.value = suggestion.question;
}, { flush: "post" });
watch([draft, view], () => { proposalNotice.value = ""; });

function saveEditor() {
  if (editorId === undefined || !drafts || blocked.value) return;
  drafts.write(editorId, {
    text: draft.value, socratic: socratic.value, anchor: anchor.value, preview: anchorPreview.value, passageOnly: passageOnly.value,
    frames: carriedFrom.value && !pending.value ? [] : frames.value, findFrames: findFrames.value, framesOnly: framesOnly.value, crop: crop.value, guidance: guide.value,
    sending: pending.value && { key: createKey, turn: pending.value },
  });
  if (drafts.read(editorId)) draftIds.value.add(editorId);
  else draftIds.value.delete(editorId);
}
watch([draft, socratic, anchor, anchorPreview, passageOnly, frames, findFrames, framesOnly, crop, pending, guide, carriedFrom], saveEditor, { flush: "sync" });

function clearEditor() {
  editorId = undefined;
  guide.value = undefined;
  clearFrames();
  pending.value = undefined;
  draft.value = "";
  anchor.value = anchorPreview.value = undefined;
  limitToPassage.value = undefined;
  socratic.value = false;
}

function bindEditor(id: string) {
  const saved = drafts?.read(id);
  const sending = saved?.sending;
  // A refresh after a lost response may already have the turn. Reading the
  // transcript never creates a second request or a second session.
  const confirmed = sending && view.value?.turns.some(turn => turn.client_turn_id === sending.turn.client_turn_id);
  if (saved && !confirmed && (sending || (!draft.value && anchor.value === undefined))) {
    draft.value = saved.text;
    guide.value = saved.guidance;
    frames.value = saved.frames ?? [];
    findFrames.value = saved.findFrames ?? false;
    framesOnly.value = saved.framesOnly ?? false;
    crop.value = saved.crop;
    socratic.value = saved.socratic;
    anchor.value = saved.anchor;
    anchorPreview.value = saved.preview;
    limitToPassage.value = saved.passageOnly ?? false;
    if (sending) {
      createKey = sending.key;
      pending.value = sending.turn;
      error.value = "上次发送尚未确认。重试会沿用同一条消息。";
    }
  }
  editorId = id;
  saveEditor();
}

function revokeAccess() {
  ++readSequence; clearTimeout(timer);
  clearEditor(); drafts = undefined; draftIds.value.clear();
  view.value = null; sessions.value = []; topicBySession.value = {}; historyRevision.value = undefined;
  selectedSource.value = undefined; blocked.value = true; emit("accessFailure");
  error.value = "课程已更新或不可访问，请重新打开课程并开启新对话。";
}
function fail(reason: unknown) {
  const response = (reason as { response?: { status?: number; data?: { code?: string; message?: string } } })?.response;
  const definiteConflict = response?.status === 409;
  // The gateway can list a course while its evidence index is still building.
  // Keep the original command and consent on an explicit retry, including
  // when the first attempt before this conflict had an unknown outcome.
  if (definiteConflict && response?.data?.code === "STUDY_INDEX_NOT_READY" && pending.value) {
    error.value = "课程资料正在准备。已保留你的问题和选项，请稍后点重试。";
    return;
  }
  const sessionConflict = ["SESSION_BUSY", "REQUEST_KEY_CONFLICT", "TUTOR_SESSION_BUDGET"].includes(response?.data?.message ?? "");
  if (pending.value) { keepPins.value = false; carriedFrom.value = undefined; }
  if (response?.data?.message?.startsWith("LEARNING_")) {
    pending.value = undefined;
    confirmed.value = undefined;
    notePreview.value = [];
    guideError.value = planNotice(reason);
    return;
  }
  if (response?.data?.message?.startsWith("MODEL_")) {
    pending.value = undefined;
    error.value = failureMessage(response.data.message);
    return;
  }
  if (definiteConflict && sessionConflict) pending.value = undefined;
  if (mayHaveLostCourseAccess(reason) || (definiteConflict && !sessionConflict)) {
    revokeAccess();
  } else if (response?.data?.message === "TUTOR_SESSION_BUDGET") error.value = "这段对话已达到上限，请开启新对话。";
  else error.value = sessionConflict ? "对话已更新，请重新读取。" : pending.value ? "还无法确认这条消息是否发送成功。" : "对话暂时无法打开。";
}
function apply(result: TutorView) {
  const current = result.turns.at(-1);
  // Never carry a selection across a different turn or a failed generation.
  if (carriedFrom.value && !pending.value && (current?.client_turn_id !== carriedFrom.value ||
      result.session.revision !== passageRevision.value || current.status === "failed" ||
      current.status === "cancelled" || current.guided || current.frames_only ||
      (current.status === "completed" && (current.observed_ms?.length !== frames.value.length ||
        current.observed_ms.some((ms, i) => ms !== frames.value[i]))))) clearFrames();
  if (current?.guided?.focus === "adaptive" && current.status === "completed" &&
      (latestTurn.value?.turn_id !== current.turn_id || latestTurn.value.status !== "completed")) void plan?.refresh();
  ++readSequence;
  if (view.value?.session.session_id !== result.session.session_id) selectedSource.value = undefined;
  view.value = result;
  if (!sessions.value.some(s => s.session_id === result.session.session_id)) sessions.value.push(result.session);
  if (result.turns[0]) topicBySession.value[result.session.session_id] = result.turns[0].learner_text;
  else if (result.continuation) topicBySession.value[result.session.session_id] = "接着问 · " + result.continuation.learner_text;
  personal.value = result.personal ?? personal.value;
  providerMode.value = result.provider_mode ?? providerMode.value;
  trialClosed.value = result.trial_closed ?? trialClosed.value;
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
// After ingestion the course can be readable while the Tutor service is still starting.
// Only re-read the session list. Never replay a learner turn or an access denial.
const startupDelays = [2000, 5000, 10000];
let waitingForStartup = false;
async function restore(attempt = 0) {
  waitingForStartup = false;
  const version = ++epoch;
  clearTimeout(timer); loading.value = true; error.value = "";
  try {
    const result = await (plan?.sessions(props.taskId, props.userId) ?? listTutorSessions(props.taskId));
    if (version !== epoch) return;
    personal.value = result.personal;
    providerMode.value = result.provider_mode;
    trialClosed.value = !!result.trial_closed;
    trialLeft.value = result.trial_calls_left;
    supportsFocus.value = result.supports_focus === true;
    supportsFrameSearch.value = result.supports_frame_search === true;
    supportsFrameCrop.value = result.supports_frame_crop === true;
    supportsFramesOnly.value = result.supports_frames_only === true;
    historyRevision.value = result.supports_history ? result.revision : undefined;
    supportsContinuation.value = result.supports_continuation === true;
    passageRevision.value = supportsFocus.value && result.supports_passage === true ? result.revision : undefined;
    if (!supportsFocus.value && anchor.value !== undefined && !draft.value.trim()) {
      draft.value = fallbackPrefix.value;
    }
    sessions.value = result.sessions.filter(s => s.status === "active" && s.revision === result.revision);
    drafts = tutorDrafts(props.userId, props.taskId, result.revision);
    draftIds.value = new Set(["", ...sessions.value.map(session => session.session_id)].filter(id => drafts?.read(id)));
    // Older servers omit first_question. Keep those sessions selectable without
    // downloading private transcripts just to populate the menu.
    const topics: Record<string, string> = {};
    sessions.value.forEach((session, index) => {
      if (session.first_question !== null) {
        topics[session.session_id] = session.first_question || `对话 ${sessions.value.length - index}`;
      } else if (session.continued) topics[session.session_id] = "接着问 · 还没提问";
    });
    topicBySession.value = topics;
    const previous = drafts.previous();
    // A draft in an older conversation can outlive the recent menu page.
    // Re-authorize its id before restoring any local text.
    const latest = previous && (result.supports_history || sessions.value.some(s => s.session_id === previous))
      ? previous : (props.lesson ? namedSessions.value[0] : sessions.value[0])?.session_id;
    if (!latest || previous === "") { bindEditor(""); return; }
    const data = await getTutorSession(props.taskId, latest);
    if (version === epoch) {
      apply(data);
      bindEditor(data.session.session_id);
    }
  } catch (reason) {
    if (version !== epoch) return;
    const status = (reason as { response?: { status?: number } })?.response?.status;
    const delay = startupDelays[attempt];
    if (!view.value && !pending.value && status === 503 && delay !== undefined) {
      waitingForStartup = true;
      if (visible) timer = setTimeout(() => void restore(attempt + 1), delay);
    } else fail(reason);
  } finally { if (version === epoch && !waitingForStartup) loading.value = false; }
}
async function openSession(sid: string) {
  if (loading.value || busy.value || pending.value || sid === editorId) return;
  if (!sid) { startNew(); return; }
  const version = ++epoch; clearTimeout(timer); view.value = null; loading.value = true;
  clearEditor();
  error.value = "";
  try {
    const result = await getTutorSession(props.taskId, sid);
    if (version === epoch) { apply(result); bindEditor(result.session.session_id); }
  }
  catch (reason) { if (version === epoch) fail(reason); }
  finally { if (version === epoch) loading.value = false; }
}
async function openQuestion(row: Pick<TutorQuestion, "turn_id" | "session_id">) {
  if (loading.value || busy.value || activeTurn.value || pending.value || blocked.value) return;
  if (view.value?.session.session_id !== row.session_id) await openSession(row.session_id);
  else if (!view.value.turns.some(t => t.turn_id === row.turn_id)) await refresh();
  await nextTick();
  if (!visible || view.value?.session.session_id !== row.session_id) return;
  const index = view.value.turns.findIndex(t => t.turn_id === row.turn_id);
  const item = conversation.value?.querySelectorAll<HTMLElement>(".messages > li")[index];
  if (!item) return;
  revealLessonItem(item);
  item.focus({ preventScroll: true });
  rememberPosition();
}
async function continueFrom(turn: TutorTurn) {
  if (!view.value || !supportsContinuation.value || busy.value || loading.value || activeTurn.value ||
      pending.value || blocked.value || turn.guided || turn.status !== "completed") return;
  const version = epoch;
  // An interrupted creation can be reattached with the same request key.
  // This only binds a context. Sending remains a separate learner action.
  if (continuing?.turn !== turn.turn_id) continuing = { turn: turn.turn_id, key: randomUuid() };
  ++readSequence;
  busy.value = true;
  error.value = "";
  try {
    const result = await continueTutorSession(props.taskId, view.value.session.revision, turn.turn_id, continuing.key);
    if (version !== epoch) return;
    continuing = undefined;
    clearEditor();
    sessions.value = [result.session, ...sessions.value.filter(s => s.session_id !== result.session.session_id)];
    apply(result);
    bindEditor(result.session.session_id);
    await nextTick();
    if (visible && version === epoch) {
      const intro = conversation.value?.querySelector<HTMLElement>(".continuation");
      revealLessonItem(intro);
      editor.value?.focus({ preventScroll: true });
    }
  } catch (reason) { if (version === epoch) fail(reason); }
  finally { if (version === epoch) busy.value = false; }
}
function newConversation() {
  if (loading.value || busy.value || activeTurn.value || pending.value) return;
  epoch++; clearTimeout(timer); view.value = null; selectedSource.value = undefined; error.value = "";
  if (editorId === "") return;
  clearEditor();
  createKey = randomUuid();
  bindEditor("");
}
const investigationLimit = computed(() => {
  if (!personal.value?.investigation_calls || passageRevision.value === undefined || guide.value ||
      anchor.value !== undefined || framesOnly.value || crop.value || props.visualOnly) return 0;
  const session = view.value?.session;
  return Math.min(personal.value.investigation_calls, personal.value.remaining,
    session ? session.max_calls - session.model_calls : Infinity);
});

async function send(investigate = false) {
  if (investigate && (pending.value || investigationLimit.value < 2)) return;
  if (loading.value || busy.value || activeTurn.value || blocked.value || exhausted.value || (trialEnded.value && !pending.value)) return;
  if (!pending.value) {
    if (!hasQuestion.value || needsFrame.value || passageUnavailable.value || invalidVisual.value || invalidGuide.value || modelBlocked.value) return;
    pending.value = { client_turn_id: randomUuid(), text: outgoing.value, socratic: socratic.value,
      ...(investigate ? { investigation_revision: passageRevision.value } : {}),
      ...(framesOnly.value ? { frames_only: true } : {}),
      ...(crop.value ? { frame_crop: crop.value } : {}),
      ...(guide.value ? { guidance: guide.value } : {}),
      ...(supportsFocus.value && anchor.value !== undefined ? { anchor_ms: anchor.value } : {}),
      ...(visual.value ? { frame_ms: frames.value, find_frames: findFrames.value, visual_revision: passageRevision.value } : {}),
      ...(passageOnly.value ? { passage_revision: passageRevision.value } : {}) };
  }
  const version = epoch, id = props.taskId, turn = pending.value;
  ++readSequence;
  busy.value = true; error.value = "";
  try {
    if (!view.value) {
      const created = await createTutorSession(id, createKey);
      if (version !== epoch) return;
      view.value = { session: created.session, turns: [] };
      editorId = created.session.session_id;
      saveEditor();
      drafts?.write("");
      draftIds.value.delete("");
      sessions.value = [created.session, ...sessions.value.filter(s => s.session_id !== created.session.session_id)];
    }
    const result = await submitTutorTurn(id, view.value.session.session_id, turn);
    if (version !== epoch) return;
    if (keepPins.value && canKeepPins.value) carriedFrom.value = turn.client_turn_id;
    else clearFrames();
    pending.value = undefined; draft.value = ""; guide.value = undefined; removeAnchor(); apply(result);
    await nextTick();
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
watch([() => props.taskId, () => props.userId, () => !!props.waitingMessage], () => {
  proposed.value = undefined; proposalNotice.value = ""; clearEditor(); requested.value = undefined; drafts = undefined; draftIds.value.clear();
  continuing = undefined; supportsContinuation.value = false;
  supportsFrameSearch.value = supportsFramesOnly.value = supportsFrameCrop.value = false;
  ++epoch; clearTimeout(timer); trialClosed.value = false; waitingForStartup = false;
  personal.value = undefined;
  supportsFocus.value = false; passageRevision.value = undefined; historyRevision.value = undefined; trialLeft.value = undefined;
  view.value = null; sessions.value = []; providerMode.value = undefined; busy.value = false;
  topicBySession.value = {}; selectedSource.value = undefined; blocked.value = false; createKey = randomUuid();
  if (!props.waitingMessage) void restore();
}, { immediate: true });
onActivated(() => {
  visible = true;
  if (waitingForStartup) void restore();
  if (conversation.value) conversation.value.scrollTop = readingPosition;
  if (activeTurn.value || ((personal.value || providerMode.value === "deepseek-flash") && !busy.value && !loading.value)) void refresh();
});
onDeactivated(() => { visible = false; proposed.value = undefined; requested.value = undefined; clearTimeout(timer); if (selectedSource.value?.replay || selectedSource.value?.citation.source_type === "FRAME") selectedSource.value = undefined; });
onBeforeUnmount(() => { epoch++; clearTimeout(timer); });
</script>

<template>
  <section v-if="waitingMessage" class="tutor" :class="{ 'tutor-wait': lesson }">
    <p role="status">{{ waitingMessage }}</p>
    <button v-if="lesson && canNote" type="button" @click="emit('lessonNote')">
      <EditPen width="16" aria-hidden="true" /> 先记笔记
    </button>
  </section>
  <section v-else-if="lesson" class="tutor tutor--lesson" aria-label="课程助手"
    :class="{ 'reading-guidance': latestTurn?.guided && !guide && !pending }">
    <header class="lesson-conversation">
      <label v-if="namedSessions.length" class="lesson-conversation__choose">
        <span class="sr-only">查看对话</span>
        <select aria-label="查看对话" :value="view?.session.session_id ?? ''"
          :disabled="loading || busy || !!activeTurn || !!pending" @change="openSession(($event.target as HTMLSelectElement).value)">
          <option v-if="draftIds.has('')" value="">新对话 · 草稿</option>
          <option v-else hidden disabled value="">查看对话</option>
          <option v-for="session in namedSessions" :key="session.session_id" :value="session.session_id">
            {{ title(topicBySession[session.session_id]) }}{{ draftIds.has(session.session_id) ? " · 草稿" : "" }}
          </option>
        </select>
      </label>
      <QuestionHistory v-if="historyRevision !== undefined" ref="questionHistory" :task-id="taskId" :revision="historyRevision"
        :disabled="loading || busy || !!activeTurn || !!pending || blocked"
        @choose="openQuestion" @access-failure="revokeAccess" />
      <button v-if="view && view.turns.length > 1" type="button" class="latest-turn"
        aria-label="跳到最新一条" title="跳到最新一条" @click="showLatest(true)"><Bottom width="16" aria-hidden="true" /></button>
      <button type="button" :disabled="loading || busy || !!activeTurn || !!pending || blocked || trialEnded" @click="startNew">新对话</button>
    </header>
    <div class="tutor-context">
    <ConversationTabs v-if="!loading && !blocked && historyRevision !== undefined" :user-id="userId" :task-id="taskId"
      :revision="historyRevision" :active="view?.session.session_id ?? ''" :titles="topicBySession" :drafts="draftIds"
      :disabled="busy || !!activeTurn || !!pending" @choose="openSession" />
    <p v-if="personal" class="boundary">
      <template v-if="!personal.configured"><TutorModelSetup :key="taskId + '-' + userId" @pause="pauseForQuestion?.()" @configured="reloadModel" /> 后可以提问，或前往 <RouterLink to="/settings/models">模型管理</RouterLink>。</template>
      <template v-else-if="personal.unsettled && !activeTurn">有一笔请求仍待核对，已暂停新提问。</template>
      <template v-else-if="!personal.remaining">今日模型调用已用完，协调世界时零点恢复。</template>
      <template v-else>个人 DeepSeek · {{ guide ? "计划辅导" : crop ? "仅发送问题和选区，不带字幕与历史对话" : framesOnly ? "仅发送问题和画面，不带字幕与历史对话" : visualOnly ? "发送问题、对话和课上画面" : passageOnly ? "仅发送问题与相邻原文" : visual ? "发送问题、对话、课程原文和画面" : "发送问题、对话与课程原文" }} · </template>
      <TutorUsage v-if="personal.configured || personal.today?.reserved" :account="personal" :unavailable="modelBlocked" />
      <span v-if="view && personal.investigation_calls && !modelBlocked"> · 本对话剩 {{ view.session.max_calls - view.session.model_calls }} 次调用</span>
      <button v-if="modelBlocked && !activeTurn" type="button" :disabled="busy || loading" @click="view ? refresh() : restore()">重新核对</button>
    </p>
    <p v-else-if="providerMode === 'deepseek-flash'" class="boundary"><template v-if="!trialEnded">{{ passageOnly ? "本次仅将问题和相邻原文发送给 DeepSeek。" : "提问、对话和相关课程片段会发送给 DeepSeek。" }}</template>{{ trialNotice }}</p>
    <p v-else-if="demoCourse || providerMode === 'mock-http'" class="boundary">演示助手使用预设回答，不调用外部模型。</p>
    </div>
    <div ref="conversation" class="conversation-log" tabindex="0" role="region" aria-label="对话内容" @scroll.passive="rememberPosition">
      <div v-if="loading" class="conversation-skeleton" role="status"><span>正在打开对话…</span><div /><div /><div /></div>
      <p v-if="error" role="alert">{{ error }}
        <template v-if="!blocked && !pending">
          <button type="button" @click="view ? refresh() : restore()">重新读取</button>
          <button v-if="!view" type="button" @click="emit('courseQa')">打开课程问答</button>
        </template>
      </p>
      <aside v-if="!loading && !error && !view?.turns.length && confirmed" class="guide-intro">
        <strong><SparkIcon /> {{ guide?.focus === "adaptive" ? "接着上次学" : guide?.focus === "related" ? "补充本课原文辅导" : guide?.focus === "comparison" ? "对照两次笔记辅导" : guide?.focus === "reflection" ? "根据最新笔记辅导" : "针对这项讲解" }}</strong>
        <p>上次自评「{{ ratingNames[confirmed.last_rating] }}」 · 共记录 {{ confirmed.observations }} 次</p>
        <p v-if="guide?.focus === 'related'">按笔记里的卡点找原文。请写清要核对的操作和条件，原题不会发给模型。</p>
        <div v-else class="guide-task">
          <LessonAnswer :text="confirmed.question" />
          <ol v-if="confirmed.origin.options">
            <li v-for="option in confirmed.origin.options" :key="option.id"><LessonAnswer :text="option.text" /></li>
          </ol>
        </div>
        <details v-if="!guide?.focus && confirmed.origin.answer_text">
          <summary>查看所选的第 {{ confirmed.answer_version }} 版作答</summary>
          <LessonAnswer :text="confirmed.origin.answer_text" />
        </details>
      </aside>
      <aside v-else-if="!loading && view?.continuation" class="continuation">
        <div class="continuation-head">
          <strong>从第 {{ view.continuation.ordinal }} 问继续</strong>
          <button type="button" :disabled="busy || !!pending || !!activeTurn" @click="openQuestion(view.continuation)">打开原问答</button>
        </div>
        <p>{{ view.continuation.learner_text }}</p>
        <small v-if="framesOnly || passageOnly">限定范围后，不带入原对话。</small>
        <small v-else>从原对话只带入这一问和文字回答，重新核对课程出处。</small>
        <template v-if="view.continuation.images?.length">
          <small>画面需要重新选择。</small>
          <button v-if="!exhausted && frameLimit && !guide" type="button"
            :disabled="busy || !!pending || visual || anchor !== undefined"
            @click="reuseFrames({ ...view.continuation, observed_ms: view.continuation.images })">选用原来的 {{ view.continuation.images.length }} 张画面</button>
        </template>
      </aside>
      <p v-else-if="!loading && !error && !view?.turns.length" class="tutor-empty">
        <SparkIcon />
        <template v-if="anchor !== undefined && !visual">
          <strong>{{ anchorClock(anchor) }} · {{ passageOnly ? '只看本段' : '从这里开始' }}</strong>
          {{ anchorPreview || (passageOnly ? '只参考相邻原文，不带入历史对话。' : '助手会结合这里的讲解和课程上下文回答。') }}
        </template>
        <template v-else-if="visualOnly">
          <strong>想弄懂哪一步？</strong>
          选中画面或自动查找后，可以问屏幕上的细节，也可以对比操作前后。
        </template>
        <template v-else>
          <strong>这节课，哪里没跟上？</strong>
          可以问一个概念，也可以请我带你走一遍例题。
          <button v-if="canOutline" type="button" :disabled="busy || !!draft.trim()" @click="compose(outline)">梳理整节课的主线</button>
          <small v-if="canOutline && draft === outline">整课梳理可能用到更多原文。可编辑后再发送。</small>
        </template>
      </p>
      <ol v-if="view?.turns.length" class="messages" aria-live="polite">
        <li v-for="turn in view.turns" :key="turn.turn_id" tabindex="-1">
          <p class="learner"><small v-if="turn.guided">计划辅导 · 不带入普通追问</small><small v-if="turn.observed_ms?.length">{{ turn.region ? "只看选区" : turn.frames_only ? "只看画面" : "画面" }} · {{ turn.observed_ms.map(frameClock).join(" / ") }}</small><small v-if="turn.anchor_ms != null">{{ turn.passage_only ? '仅看本段 · ' + anchorClock(turn.anchor_ms) : '围绕 ' + anchorClock(turn.anchor_ms) + ' 提问' }}</small>{{ turn.learner_text }}</p>
          <div v-if="turn.investigate" class="course-checks">
            <strong>查证记录</strong>
            <span v-if="!turn.checks?.length">{{ turn.status === "completed" ? "依据已有材料作答，未调用工具" : "尚无工具结果" }}</span>
            <template v-for="(check, index) in turn.checks" :key="index">
              <span v-if="check.tool === 'look'">选取画面 {{ check.times.map(frameClock).join(" / ") }}</span>
              <span v-else-if="check.tool === 'find'">补读 {{ check.added }} 条原文</span>
              <span v-else-if="check.value !== undefined">助手列式 <code>{{ check.expression }} = {{ check.value }}</code> · 仅核算数值</span>
              <span v-else>请求核算，暂无可展示结果</span>
            </template>
          </div>
          <div v-if="turn.status === 'completed'" class="answer" :class="{ insufficient: turn.outcome === 'insufficient_evidence' }">
            <strong class="answer-byline"><SparkIcon />{{ turn.outcome === 'socratic_prompt' ? '引导思考' : '学习助手' }}
              <small v-if="turn.coverage === 'windows' && turn.transcript">已查阅 {{ turn.transcript.included }} / {{ turn.transcript.available }} 条原文</small>
              <small v-else-if="turn.coverage">{{ coverageText[turn.coverage] }}</small>
            </strong>
            <CompareFrames v-if="turn.observed_frames && turn.observed_frames.length > 1"
              :task-id="taskId" :revision="view.session.revision" :frames="turn.observed_frames" :citations="turn.citations" :region="turn.region"
              :speech="turn.aligned_speech"
              @pause="pauseForQuestion?.()" @access-failure="emit('accessFailure')" @replay="replaySource" @listen="listenSource" />
            <template v-if="turn.outcome === 'insufficient_evidence'">
              <p v-if="turn.frame_crop">选区不足以确认。可沿用画面后调整选区，或移除选区查看整张画面。</p>
              <p v-else-if="turn.frames_only">所选画面不足以确认。可重选画面，或取消“只看画面”以参考{{ visualOnly ? "历史对话" : "讲解和历史对话" }}。</p>
              <template v-else-if="turn.needs_dialogue">
                <p v-if="turn.passage_only">只看本段时不带入对话内容。可以取消限定后再问，或补充当时的条件。</p>
                <p v-else>当前对话里没有足够信息确认这段经历。可以补充当时的条件，或回到原来的问答继续。</p>
                <button v-if="historyRevision !== undefined" class="broaden" type="button" aria-haspopup="dialog"
                  :disabled="loading || busy || !!activeTurn || !!pending || blocked" @click="questionHistory?.open()">查找之前的提问</button>
              </template>
              <p v-else-if="turn.coverage === 'frames'">仅凭这些画面无法确认。本课没有可用的口述字幕，可以另选清晰画面，或回放原声核对。</p>
              <p v-else-if="turn.observed_ms?.length">所选画面和讲解不足以确认。可以把视频停在文字或操作清晰可见的时刻再问。</p>
              <p v-else-if="!turn.passage_only">{{ noSupport }}</p>
              <p v-else-if="continuedInCourse(turn)">这几句字幕不足以回答。已用整课资料继续提问。</p>
              <p v-else-if="trialEnded || exhausted || blocked || turn.anchor_ms == null">这几句字幕不足以回答。</p>
              <template v-else>
                <p>这几句字幕不足以回答。可以改用整课资料，确认问题后再发送。</p>
                <button class="broaden" type="button" :disabled="busy || !!pending || !!draft.trim() || anchor !== undefined"
                  @click="broaden(turn)">改用整课资料</button>
              </template>
            </template>
            <template v-else>
              <aside v-if="turn.reference_check === 'c11-free-null'" class="standard-note">
                <strong>规范核对 · 课外资料</strong>
                <p>C 标准库允许调用 <code>free(NULL)</code>，此时不执行任何操作。访问空指针指向的成员是另一回事。</p>
                <a href="https://www.open-std.org/jtc1/sc22/wg14/www/docs/n1570.pdf#page=366"
                  target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">查看 C11 委员会草案 N1570 §7.22.3.3 第 2 段（PDF）</a>
              </aside>
              <details v-if="turn.calculation" class="standard-note calculation">
                <summary>核对我的算式</summary>
                <code>{{ turn.calculation.expression }} = {{ turn.calculation.value }}</code>
                <p>本地整数运算，% 表示取余。请另行检查列式和题意是否相符。</p>
              </details>
              <CoachingObservation v-if="turn.observation" :turn="turn" />
              <div v-if="turn.method_links" class="method-links">
                <small>回看原课方法{{ turn.observation?.answer_version ? " · 练习条件可能有所不同" : "" }}</small>
                <CourseSourceChip v-for="citation in turn.citations" :key="citation.evidence_id" :citation="citation"
                  :expanded="selectedSource?.turn === turn.turn_id && selectedSource?.citation.evidence_id === citation.evidence_id"
                  @preview="chooseSource(turn.turn_id, citation)" @replay="playSource(turn.turn_id, citation)" />
              </div>
              <div v-else class="answer-block">
                <strong v-if="turn.observation" class="premise">课上的依据</strong>
                <LessonReading :turn="turn" :read-playback="playbackMs != null ? readPlayback : undefined"
                  @collapse="(from, to) => collapseReading(turn.turn_id, from, to)">
                  <template #default="{ text, start, quoteOffsets }">
                    <LessonAnswer :text="text" :citations="turn.citations" :quote-offsets="quoteOffsets">
                      <template #source="{ citation, series, point, occurrence }">
                        <CourseSourceChip :citation="citation" :series="series" :occurrence="occurrence" :expanded="previewing(turn.turn_id, citation, start + point)"
                          @preview="chooseSource(turn.turn_id, citation, series, start + point, $event)" @replay="playSource(turn.turn_id, citation)" />
                      </template>
                      <template #preview="{ point }">
                        <CourseSourceCard v-if="selectedSource?.turn === turn.turn_id && selectedSource.point === start + point"
                          :key="selectedSource.key" :task-id="taskId" :revision="view.session.revision" dismissible
                          :citation="selectedSource.citation" :series="selectedSource.series" :can-note="canNote"
                          :can-browse="canBrowse" @browse="framePicker?.open($event)"
                          :speech="turn.aligned_speech" @listen="listenSource"
                          @close="closePreview" @select="selectedSource.citation = $event"
                          @note="seek(selectedSource.citation, 'note', turn.learner_text)"
                          @replay="replaySource(selectedSource.citation)" @access-failure="emit('accessFailure')" />
                      </template>
                    </LessonAnswer>
                  </template>
                  <template #actions="{ heading, speech, sectionId }">
                    <div v-if="!trialClosed && !turn.guided" class="lesson-actions topic-actions">
                      <button v-if="speech.length" type="button" :disabled="!canAskTopic" @click="askTopic(heading, speech[0]!)">追问这一节</button>
                      <button v-if="speech.length" type="button" class="practice-shortcut" @click="practice(turn, '换个例子考考我对「' + heading + '」的理解。', speech, speech[0]?.start_ms)">
                        练这一节 · {{ speech.length }} 段原文
                      </button>
                      <RememberTopic v-if="sectionId && personal" :turn-id="turn.turn_id" :section-id="sectionId"
                        :revision="view.session.revision" />
                    </div>
                  </template>
                </LessonReading>
              </div>
            </template>
            <p v-if="turn.outcome !== 'insufficient_evidence' && turn.missing?.length" class="insufficient">课程证据尚不足以回答「{{ turn.missing.join("」「") }}」。</p>
            <p v-if="turn.evaluation"><strong>对你的回复：</strong><template v-for="(part, i) in parts(turn.evaluation, turn.citations)" :key="i">
              <button v-if="part.citation" class="citation" :aria-label="`课程出处 ${part.text}`" @click="chooseSource(turn.turn_id, part.citation)">{{ part.text }}</button>
              <span v-else>{{ part.text }}</span>
            </template></p>
            <CourseSourceCard v-if="selectedSource?.turn === turn.turn_id && selectedSource.point === undefined" :task-id="taskId" :revision="view.session.revision"
              :key="selectedSource.key"
              :citation="selectedSource.citation" :series="selectedSource.series" :can-note="canNote" :auto-replay="selectedSource.replay"
              :can-browse="canBrowse" @browse="framePicker?.open($event)"
              :speech="turn.aligned_speech" @listen="listenSource"
              @select="selectedSource.citation = $event"
              @note="seek(selectedSource.citation, 'note', turn.learner_text)"
              @replay="replaySource(selectedSource.citation)"
              @access-failure="emit('accessFailure')" />
            <aside class="next-action" v-if="turn.next_action">
              <strong>{{ turn.next_action.kind === "question" ? "轮到你了" : turn.next_action.kind === "practice" ? "试着迁移" : "再看这一步" }}</strong>
              <p><LessonAnswer :text="replayCue(turn) ?? turn.next_action.text" /></p>
              <small v-if="turn.next_action.kind === 'question' && lastGuidance(turn.guided) !== turn">已回应</small>
              <button v-else type="button" :disabled="turn.next_action.kind === 'question' && responseBlocked" @click="nextStep(turn)">
                {{ turn.next_action.kind === "question" ? "回应这个问题" : turn.next_action.kind === "practice" ? "准备变式练习" : speechStep(turn) ? "听这段原声" : "回看这一步" }}
              </button>
              <button v-if="turn.guided?.focus === 'adaptive' && turn.next_action.kind === 'practice' && lastGuidance(turn.guided) === turn"
                type="button" :disabled="responseBlocked" @click="respond(turn)">直接回答变式</button>
              <button v-if="turn.next_action.kind === 'replay' && lastGuidance(turn.guided) === turn" type="button"
                :disabled="responseBlocked" @click="respond(turn)">说说回看后的想法</button>
              <template v-if="turn.guided?.focus === 'adaptive' && lastGuidance(turn.guided) === turn">
                <button type="button" :disabled="responseBlocked || Boolean(draft.trim())" @click="respond(turn, 'switch')">还没懂，换种讲法</button>
                <details class="verify-step">
                  <summary>核对题设与提示</summary>
                  <LessonAnswer v-if="currentProblem(turn)" :text="currentProblem(turn)!" />
                  <p v-else>请从计划查看当前题目。</p>
                  <small>AI 提示可能出错。检查每一步是否符合题设。</small>
                  <button type="button" :disabled="responseBlocked || Boolean(draft.trim())" @click="respond(turn, 'verify')">指出矛盾，起草追问</button>
                </details>
              </template>
            </aside>
            <button v-if="turn === latestTurn && relatedReview" class="related-review" type="button"
              @click="plan?.recall(relatedReview)">
              {{ relatedReview.source_type === "FRAME" ? "同一帧画面" : "同一段原文" }} · {{ anchorClock(relatedReview.start_ms) }}
              {{ relatedReview.due_now ? "有到期问题，试着回想" : "有待巩固的问题" }}
            </button>
            <div v-if="openCheck === turn" class="check-actions">
              <button type="button" :disabled="checkBusy" @click="respondToCheck(turn, true)">我来试答</button>
              <button type="button" :disabled="checkBusy" @click="respondToCheck(turn, false)">请讲完整思路</button>
              <small v-if="turn.observed_ms?.length && !carriedFrom">将选中相同画面，确认后再发送</small>
            </div>
            <div class="lesson-actions">
              <button v-if="transferFrom === turn" type="button" :disabled="checkBusy"
                @click="prepareTransfer(turn)">换个情境考我</button>
              <button v-if="supportsContinuation && !turn.guided && turn.outcome !== 'insufficient_evidence' && (turn !== latestTurn || exhausted)"
                type="button" :disabled="busy || !!pending || !!activeTurn || blocked || loading"
                @click="continueFrom(turn)">单独追问这一条</button>
              <button v-if="!trialClosed && !turn.guided && textSources(turn).length && turn.outcome !== 'insufficient_evidence'" type="button"
                class="practice-shortcut" @click="practice(turn)">{{ textSources(turn).length > MAX_SCOPE_SEGMENTS ? '选择出题段落' : '做一道练习' }}</button>
              <button v-if="turn.observed_ms?.length && !turn.guided && !guide && frameLimit && !exhausted" type="button"
                :disabled="busy || !!pending || visual || anchor !== undefined" @click="reuseFrames(turn)">沿用画面追问</button>
              <button v-if="turn.guided && plan?.enabled.value" type="button" @click="plan.show(turn.guided.topic_id)">回到计划</button>
              <button v-if="canNote && turn === lastCompleted" type="button" @click="emit('lessonNote')">写播放笔记</button>
            </div>
            <RememberTopic v-if="personal && !turn.guided && turn.outcome !== 'insufficient_evidence'"
              :revision="view.session.revision" :turn-id="turn.turn_id" />
          </div>
          <p v-else-if="turn.error_code === 'TUTOR_FOCUS_UNAVAILABLE'" role="status">这个位置没有可用原文。请选择有字幕的位置，或不绑定时间重新提问。
            <button type="button" :disabled="!!draft || busy || !!pending" @click="compose(turn.learner_text)">取回问题</button>
          </p>
          <p v-else-if="turn.status === 'failed' || turn.status === 'cancelled'" role="status">
            {{ turn.status === 'cancelled' ? '已停止生成。' : failureMessage(turn.error_code) }}
            <button v-if="turn.guided && plan?.enabled.value" type="button" @click="plan.show(turn.guided.topic_id)">回到计划</button>
          </p>
          <p v-else role="status">{{ turn.investigate ? "正在查证并整理回答…" : turn.frames_only ? "正在核对画面…" : turn.frame_ms?.length || turn.find_frames ? "正在核对画面和讲解…" : "正在查阅课程内容…" }} <span aria-live="off">{{ waitingSeconds }} 秒</span>
            <button type="button" @click="cancel">停止生成</button>
            <small v-if="personal">可以继续看课或先写下一问。</small></p>
        </li>
      </ol>
      <div v-if="(suggestionsVisible || demoCourse?.questions.length) && !loading && !blocked && !exhausted && !trialEnded && !activeTurn" class="followups">
        <template v-if="suggestionsVisible && !openCheck && !latestTurn?.passage_only && !latestTurn?.frames_only && !latestTurn?.guided && !guide && !visualOnly && !visual && anchor === undefined">
          <h3>{{ view?.continuation || view?.turns.length ? "接着问" : "试试这样问" }}</h3>
          <button v-for="question in followups" :key="question" type="button" :disabled="busy || !!pending || hasQuestion"
            @click="compose(question)">{{ question }}</button>
        </template>
        <details v-if="demoCourse?.questions.length">
          <summary>更多常见问题</summary>
          <div class="followups__questions">
            <button v-for="question in demoCourse.questions" :key="question" type="button" :disabled="busy || !!pending || hasQuestion"
              @click="compose(question)">{{ question }}</button>
          </div>
        </details>
      </div>
      <p v-if="exhausted && !trialEnded" role="status">这段对话已达到上限。<template v-if="supportsContinuation && lastCompleted && !lastCompleted.guided && lastCompleted.outcome !== 'insufficient_evidence'">可以选一条回答继续追问，或</template><button type="button" @click="startNew">开启新对话</button></p>
    </div>
    <form v-if="!trialClosed || pending" class="lesson-compose" @submit.prevent="send()">
      <small v-if="proposalNotice" role="status">{{ proposalNotice }}</small>
      <small v-if="latestTurn?.guided && !guide && !pending" class="ordinary-prompt">另问课程 · 不带入计划辅导记录</small>
      <div v-if="guide" class="guide" role="status">
        <div>
          <span v-if="guideError || !guidePrompt">{{ guideError || "正在核对所选记录…" }}</span>
          <div v-else-if="view?.turns.length" class="guide-question"><LessonAnswer :text="guidePrompt" compact /></div>
          <LearningPath v-if="guide?.focus === 'adaptive' && confirmed?.prior_path" preview
            :path="confirmed.prior_path" />
          <GuideNotes :notes="notePreview" :prior="guide?.focus === 'adaptive' ? confirmed?.prior_coaching : null" />
          <small v-if="!guideError && guidePrompt">{{ guideNotice }}</small>
        </div>
        <button type="button" :disabled="busy || !!pending" @click="guide = undefined">取消辅导</button>
      </div>
      <div v-else-if="supportsFocus || anchor !== undefined" class="focus-row">
        <button v-if="anchor === undefined && !visual && playbackMs != null && !visualOnly" type="button" :disabled="busy || !!pending"
          @click="compose(undefined, playbackMs)">带上播放位置 {{ anchorClock(playbackMs) }}</button>
        <template v-if="anchor === undefined && frameLimit && !crop">
          <button v-if="playbackMs != null && frames.length < frameLimit" class="pin-frame" type="button"
            :disabled="busy || !!pending" title="暂停视频并选中当前画面" @click="pinFrame">
            <Camera width="15" aria-hidden="true" />{{ frames.length ? '再选一帧' : '问画面' }}
          </button>
          <FramePicker v-if="passageRevision !== undefined" ref="framePicker" :task-id="taskId" :revision="passageRevision"
            :selected="frames" :limit="frameLimit" :disabled="busy || !!pending" @pause="pauseForQuestion?.()"
            @choose="chooseFrames" @access-failure="emit('accessFailure')" />
          <label v-if="frames.length < frameLimit" title="无需时间。查证时可在本地比较前后变化、重看此前引用的画面，再按需补图">
            <input type="checkbox" v-model="findFrames" :disabled="busy || !!pending" />自动找画面
          </label>
        </template>
        <template v-else-if="anchor !== undefined">
          <button type="button" :disabled="busy || !!pending" aria-label="移除提问位置" @click="removeAnchor">{{ anchorClock(anchor) }} ×</button>
          <div class="focus-context">
            <details v-if="anchorPreview" :key="anchor">
              <summary>{{ anchorPreview }}</summary>
              <p>{{ anchorPreview }}</p>
            </details>
            <div v-if="passageRevision !== undefined || passageOnly" class="passage-mode">
              <label><input type="checkbox" v-model="passageOnly" :disabled="busy || !!pending" />只看本段</label>
              <span v-if="passageUnavailable" role="alert">当前无法限定范围，请重新选段。</span>
              <span v-else>{{ passageOnly ? '仅本句和相邻字幕，不带历史' : '参考整课和对话历史' }}</span>
            </div>
            <span v-else>{{ supportsFocus ? '优先看这一段，也会参考本课其他内容' : loading ? '正在检查提问位置…' : '仅附时间，回答会参考整门课' }}</span>
            <button v-if="demoCourse && anchor === 64000 && !hasQuestion" type="button"
              @click="draft = fallbackPrefix + '为什么连中间的 21 也能排除？'; editor?.focus()">试问 · 为什么能排除 21？</button>
            <span v-if="outgoing.length > MAX_TUTOR_QUESTION">加上时间后超过 {{ MAX_TUTOR_QUESTION }} 字，请缩短问题或移除时间。</span>
          </div>
        </template>
      </div>
      <div v-if="visual || frameHint" class="frame-selection">
        <button type="button" v-for="at in frames" :key="at" :disabled="busy || !!pending"
          :aria-label="`移除画面 ${frameClock(at)}`" @click="removeFrame(at)">{{ frameClock(at) }} ×</button>
        <FrameRegionPicker v-if="frames.length && supportsFrameCrop && supportsFramesOnly && !findFrames && passageRevision !== undefined"
          :task-id="taskId" :revision="passageRevision" :selected="frames" :crop="crop"
          :disabled="loading || busy || !!pending || !!activeTurn || blocked || invalidVisual" @pause="pauseForQuestion?.()"
          @choose="chooseRegion" @access-failure="emit('accessFailure')" />
        <button v-if="crop" type="button" :disabled="busy || !!pending" @click="crop = undefined">移除选区</button>
        <label v-else-if="visual && (supportsFramesOnly || framesOnly)" title="只发送问题和画面，不带课程字幕或对话记录">
          <input type="checkbox" v-model="framesOnly" :disabled="busy || !!pending" />只看画面
        </label>
        <label v-if="canKeepPins" class="keep-pins">
          <input type="checkbox" :checked="keepPins" :disabled="busy || !!pending" @change="togglePins" />
          {{ keepPins ? '每次发送都带上这些图' : '连续带图追问' }}
        </label>
        <FrameMatches v-if="findFrames && supportsFrameSearch && passageRevision !== undefined"
          :task-id="taskId" :revision="passageRevision" :selected="frames" :limit="frameLimit" :question="outgoing"
          :disabled="loading || busy || !!pending || !!activeTurn || blocked || invalidVisual" @pause="pauseForQuestion?.()"
          @choose="chooseFrames" @access-failure="emit('accessFailure')" />
        <span v-if="invalidVisual" role="alert">画面功能不可用，请重新选择。</span>
        <span v-else-if="crop">只看选区 · {{ crop.region.right - crop.region.left }} × {{ crop.region.bottom - crop.region.top }}</span>
        <span v-else-if="frameHint" role="status">{{ frameHint }}</span>
        <span v-else-if="findFrames">{{ supportsFrameSearch && !hasQuestion ? '先输入问题，可预览。' : '按时间、画面文字或字幕匹配，' }}最多发送 {{ frameLimit }} 帧</span>
        <span v-else-if="!keepPins && frames.length < frameLimit">拖动进度条，可对比 {{ frameLimit }} 帧</span>
        <button v-if="invalidVisual || frameHint" type="button" @click="clearFrames" :disabled="!!pending">清除</button>
      </div>
      <span v-if="needsFrame && !pending" class="frame-selection" role="status">本课没有可用字幕。请选择画面，或勾选自动找画面。</span>
      <div class="lesson-compose__row">
        <textarea ref="editor" v-model="draft" aria-label="就本课提问" :placeholder="openCheck && socratic ? '写下你的判断，或说说卡在哪一步' : visual ? '这张图里，哪一步没看懂？' : '就本课提问'" :maxlength="MAX_TUTOR_QUESTION"
          rows="1" :disabled="busy || !!pending || blocked" @keydown.enter="sendOnEnter"
          @compositionstart="composing = true" @compositionend="composing = false" @blur="composing = false" />
        <button type="submit" aria-label="发送" :disabled="busy || !!activeTurn || loading || blocked || exhausted || (!pending && (needsFrame || modelBlocked || trialEnded || passageUnavailable || invalidVisual || invalidGuide || !hasQuestion))">{{ pending ? '重试' : '↑' }}</button>
      </div>
      <div v-if="!guide" class="ask-options">
        <label><input v-model="socratic" type="checkbox" :disabled="busy || !!pending" /> 用问题引导我</label>
        <button v-if="investigationLimit >= 2 && !pending" type="button" class="investigate"
          :disabled="busy || !!activeTurn || loading || blocked || exhausted || modelBlocked || invalidVisual || !hasQuestion"
          title="按需补读原文或核算。勾选自动找画面后，助手可比较演示前后、重看此前引用的画面并按需补图。每次模型调用单独计费。"
          @click="send(true)">查证后回答 · 最多 {{ investigationLimit }} 次调用</button>
        <small v-else-if="pending?.investigation_revision !== undefined">上次提交的是查证请求</small>
      </div>
    </form>
  </section>
  <section v-else class="tutor" aria-labelledby="tutor-title">
    <header><h2 id="tutor-title">Tutor</h2>
      <button :disabled="loading || busy || !!activeTurn || !!pending || blocked || trialEnded" @click="newConversation">新对话</button></header>
    <p v-if="personal" class="boundary">个人 DeepSeek · {{ guide ? guideNotice : crop ? "仅发送问题和选区，不带字幕与历史对话" : framesOnly ? "仅发送问题和画面，不带字幕与历史对话" : "发送问题、对话与课程原文" }}{{ visual && !framesOnly ? "及所选画面" : "" }} ·
      <TutorUsage :account="personal" />
      <RouterLink v-if="!personal.configured" to="/settings/models">设置个人模型</RouterLink>
    </p>
    <p v-else-if="providerMode === 'deepseek-flash'" class="boundary">DeepSeek 试学：提问、对话上下文和检索到的课程片段将发送给 DeepSeek。{{ trialNotice }}</p>
    <p v-else class="boundary">实验性 Mock 演示，仅验证对话流程；教学质量尚未经过真实模型验收。</p>
    <p v-if="view?.session.engine === 'light'" class="boundary">普通提问每轮最多一次生成，最多六轮。取消的问题不会用于后续追问，超限或失败不自动重试。</p>
    <p v-if="loading" role="status">正在恢复对话…</p>
    <label v-if="sessions.length">已保存对话 <select :value="view?.session.session_id ?? ''" :disabled="loading || busy || !!pending" @change="openSession(($event.target as HTMLSelectElement).value)"><option disabled value="">选择对话</option><option v-for="(s, i) in sessions" :key="s.session_id" :value="s.session_id">对话 {{ sessions.length - i }}</option></select></label>
    <p v-if="error" role="alert">{{ error }} <button v-if="!blocked" @click="view ? refresh() : restore()">重新读取</button></p>
    <p v-if="!loading && !error && !view?.turns.length" class="tutor-empty">可以从课程中的概念、步骤或例子问起。</p>
    <ol v-if="view?.turns.length" class="messages" aria-live="polite">
      <li v-for="turn in view?.turns ?? []" :key="turn.turn_id">
        <p class="learner"><strong>你</strong> {{ turn.learner_text }}</p>
        <div v-if="turn.status === 'completed'" class="answer" :class="{ insufficient: turn.outcome === 'insufficient_evidence' }">
          <strong>{{ turn.outcome === 'socratic_prompt' ? 'Tutor · 引导思考' : 'Tutor' }}</strong>
          <CoachingObservation v-if="turn.observation" :turn="turn" />
          <p v-if="turn.outcome === 'insufficient_evidence'">{{ noSupport }}</p>
          <p v-else-if="turn.method_links">回看原课方法
            <button v-for="c in turn.citations" :key="c.evidence_id" class="citation" @click="seek(c)">{{ formatMillisRange(c.start_ms, c.end_ms) }}</button>
          </p>
          <p v-else><template v-for="(part, i) in parts(turn.answer ?? '', turn.citations)" :key="i"><button v-if="part.citation" class="citation" :title="`Evidence ${part.citation.evidence_id}`" :aria-label="`定位出处 ${part.text}`" @click="seek(part.citation)">{{ part.text }}</button><span v-else>{{ part.text }}</span></template></p>
          <p v-if="turn.evaluation"><strong>对你的回复：</strong><template v-for="(part, i) in parts(turn.evaluation, turn.citations)" :key="i"><button v-if="part.citation" class="citation" :title="`Evidence ${part.citation.evidence_id}`" :aria-label="`定位出处 ${part.text}`" @click="seek(part.citation)">{{ part.text }}</button><span v-else>{{ part.text }}</span></template></p>
          <RememberTopic v-if="personal && !turn.guided && turn.outcome !== 'insufficient_evidence'" :revision="view.session.revision" :turn-id="turn.turn_id" />
          <p v-if="turn.next_action">{{ replayCue(turn) ?? turn.next_action.text }}
            <small v-if="turn.next_action.kind === 'question' && lastGuidance(turn.guided) !== turn">已回应</small>
            <button v-else type="button" @click="nextStep(turn)">继续这一步</button>
          </p>
          <details v-if="turn.citations.length"><summary>核对课程原文</summary><blockquote v-for="c in turn.citations" :key="c.evidence_id"><p>{{ c.text }}</p><div class="citation-actions"><button class="citation" @click="seek(c)">定位出处 {{ formatMillisRange(c.start_ms, c.end_ms) }}</button><button v-if="canNote && c.source_type !== 'FRAME'" type="button" @click="seek(c, 'note')">记下这一段</button></div></blockquote></details>
        </div>
        <p v-else-if="turn.status === 'failed' || turn.status === 'cancelled'" role="status">{{ turn.status === 'cancelled' ? '已取消。' : failureMessage(turn.error_code) }} <code v-if="turn.status === 'failed' && turn.error_code">{{ turn.error_code }}</code></p>
        <p v-else role="status">Tutor 正在查找课程证据… <button @click="cancel">取消</button></p>
      </li>
    </ol>
    <p v-if="exhausted && !trialEnded">本对话预算已用完，请开启新对话。</p>
    <form v-if="!trialClosed || pending" class="tutor-compose" @submit.prevent="send()">
      <label v-if="!guide"><input v-model="socratic" type="checkbox" :disabled="busy || !!pending" /> Socratic · 用问题引导我</label>
      <div v-if="guide" role="status" class="guide">
          <div>{{ guideError || guidePrompt || "正在核对所选记录…" }}
            <LearningPath v-if="guide?.focus === 'adaptive' && confirmed?.prior_path" preview
            :path="confirmed.prior_path" />
          <GuideNotes :notes="notePreview" :prior="guide?.focus === 'adaptive' ? confirmed?.prior_coaching : null" />
          </div>
        <button type="button" :disabled="busy || !!pending" @click="guide = undefined">取消辅导</button>
      </div>
      <div v-if="visual" class="frame-selection">将沿用画面 {{ frames.map(frameClock).join(" / ") }} {{ findFrames ? "自动找画面" : "" }}
        <button type="button" :disabled="!!pending" @click="clearFrames">移除画面</button>
      </div>
      <label for="tutor-message">向课程 Tutor 提问</label>
      <textarea id="tutor-message" v-model="draft" :maxlength="MAX_TUTOR_QUESTION" rows="3" :disabled="busy || !!pending || blocked"
        placeholder="可以继续追问：为什么？能举个例子吗？" @keydown.enter="sendOnEnter"
        @compositionstart="composing = true" @compositionend="composing = false" @blur="composing = false" />
      <button type="submit" :disabled="busy || !!activeTurn || loading || blocked || exhausted || (!pending && (modelBlocked || trialEnded || invalidVisual || invalidGuide || !hasQuestion))">{{ pending ? '重试同一条消息' : '发送' }}</button>
    </form>
  </section>
</template>

<style scoped>
.tutor { display: grid; gap: 14px; min-width: 0; padding: 20px; border: 1px solid var(--color-border); border-radius: var(--radius-lg); background: var(--color-surface); }
header { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
h2, p { margin: 0; }
.method-links { display: flex; align-items: center; flex-wrap: wrap; gap: .28rem; margin-top: .4rem; }
.method-links small { color: #53657c; flex-basis: 100%; }
.answer-block { min-width: 0; white-space: pre-wrap; }
.topic-actions { margin-block: -6px 14px; }
.topic-actions :deep(.remember) { margin-block: 0; display: grid; align-items: center; min-width: 0; white-space: normal; }
.topic-actions :deep(.remember.editing) { flex: 1 0 100%; }
.answer-block :deep(> code), .answer-block :deep(.reading-body > code) { padding: .12em .25em; color: #25457c; border-radius: 4px; background: #edf2fc; font-size: .93em; }
.answer-byline small { font-size: 12px; font-weight: 500; color: var(--color-ink-soft); }
.tutor-context { display: grid; gap: 6px; min-width: 0; }
.boundary a, .boundary button { color: var(--color-brand-strong); }
.boundary button { padding: 3px 6px; }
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

.tutor.tutor-wait {
  align-self: center; justify-items: center; gap: 16px; padding: 24px 12px;
  text-align: center; color: var(--color-ink-soft); line-height: 1.75;
}
.tutor-wait p { max-width: 23em; }
.tutor-wait button { display: inline-flex; gap: 7px; align-items: center; }
.conversation-log:focus-visible { outline: 2px solid var(--color-brand); outline-offset: 2px; }
.continuation { min-width: 0; padding: 10px 14px; border-left: 3px solid var(--color-brand); background: var(--color-brand-soft); border-radius: 8px; line-height: 1.6; }
.continuation-head { display: flex; gap: 6px; flex-wrap: wrap; justify-content: space-between; align-items: center; }
.continuation p { margin: 6px 0; overflow-wrap: anywhere; white-space: pre-wrap; }
.continuation small { color: var(--color-ink-soft); }
.continuation button { color: var(--color-brand-strong); font-weight: 600; }
.conversation-log { position: relative; display: grid; align-content: start; min-width: 0; gap: 14px; }
.tutor--lesson .tutor-empty {
  display: grid; gap: 8px; justify-items: center; text-align: center; padding: 18px 12px;
  background: linear-gradient(var(--color-brand-soft), transparent); font-size: 14px; line-height: 1.7;
}
.tutor-empty svg { font-size: 30px; color: var(--color-brand); }
.tutor-empty strong { color: var(--color-ink); font-size: 18px; }
/* A conversation title can be an entire question. Its native select must
   shrink inside the phone viewport, even before the options finish loading. */
.tutor--lesson { grid-template-columns: minmax(0, 1fr); gap: 12px; padding: 0; border: 0; background: transparent; }
.lesson-conversation { justify-content: end; min-width: 0; min-height: 32px; gap: 8px; }
.lesson-conversation label { min-width: 0; flex: 1; }
.lesson-conversation .latest-turn { display: grid; place-items: center; width: 36px; height: 36px; padding: 0; }
.messages li:focus-visible { outline: 2px solid var(--color-brand); outline-offset: 2px; border-radius: 8px; }
.insufficient .broaden { justify-self: start; color: var(--color-brand-strong); font-weight: 600; }
.lesson-conversation__choose { margin-inline-end: auto; min-width: 0; }
.lesson-conversation select { max-width: min(250px, 57vw); color: var(--color-ink-soft); font-size: 13px; text-overflow: ellipsis; }
.lesson-conversation button { flex: none; white-space: nowrap; }
.lesson-conversation button, .lesson-actions button { font-size: 13px; color: var(--color-brand); }
.tutor--lesson .messages { gap: 24px; }
.tutor--lesson :is(.messages li, .answer, .learner) { min-width: 0; }
.tutor--lesson .messages li { gap: 12px; }
.tutor--lesson .learner { padding: 10px 14px; font-weight: 550; border-radius: 13px 13px 4px 13px; }
.tutor--lesson .answer { gap: 11px; font-size: 15px; }
.tutor--lesson .answer strong { font-weight: 750; }
.answer-byline { display: flex; align-items: center; gap: 8px; margin-bottom: 3px; color: var(--color-ink-soft); font-size: 13px; }
.answer-byline svg { color: var(--color-brand); font-size: 19px; }
.tutor--lesson .citation { min-height: 25px; padding: 1px 5px; margin-inline: 2px; border: 0; border-radius: 4px; background: var(--color-brand-soft); color: var(--color-brand-strong); font-weight: 700; }
.tutor--lesson .citation[aria-expanded="true"] { color: white; background: var(--color-brand); }
.premise { font-size: 13px; color: var(--color-ink-soft); font-weight: 650; }
.guide-intro { margin: 14px 0; color: var(--color-ink-soft); font-size: 15px; line-height: 1.7; }
.guide-intro strong { display: flex; gap: 6px; align-items: center; color: var(--color-ink); font-size: 16px; }
.guide-intro summary { cursor: pointer; color: var(--color-brand); }
.guide-intro p { white-space: pre-wrap; overflow-wrap: anywhere; margin: 8px 0; }
.guide-task { margin-block: 12px; min-width: 0; color: var(--color-ink); }
.next-action, .guide { background: var(--color-brand-soft); padding: 12px; border-radius: 12px; color: var(--color-ink); font-size: 14px; }
.next-action { margin: 10px 0; }
.verify-step { border-top: 1px solid var(--color-border); padding-top: 6px; margin-top: 6px; }
.verify-step summary { cursor: pointer; font-weight: 600; padding-block: 6px; }
.verify-step small { display: block; }
.next-action button, .guide button { font-weight: 650; color: var(--color-brand-strong); min-height: 32px; }
.next-action button + button { margin-inline-start: 12px; }
.guide { padding: 6px 10px; display: flex; align-items: center; gap: 10px; justify-content: space-between; }
.guide > div { min-width: 0; }
.guide:has(details[open]) { flex-direction: column; align-items: stretch; gap: 6px; }
.guide:has(details[open]) button { align-self: flex-end; }
.guide > span, .guide-question { max-height: 5em; overflow: auto; overflow-wrap: anywhere; }
.guide small, .ordinary-prompt { display: block; margin-top: 4px; line-height: 1.5; color: var(--color-ink-soft); }
.guide button { flex: none; }
.lesson-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.standard-note { margin-block: 12px; padding: 10px 14px; border-inline-start: 3px solid currentColor;
  background: color-mix(in srgb, currentColor 5%, transparent); font-size: .93em; overflow-wrap: anywhere; }
.standard-note p { margin-block: 5px; }
.standard-note a { color: inherit; text-underline-offset: 3px; }
.lesson-conversation button.related-review { display: block; width: 100%; text-align: left; margin-block: 10px;
  color: #086353; border-color: #b4e3d5; background: #effaf7; line-height: 1.6; }
.check-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-block: 12px; }
.check-actions button:first-child { background: var(--color-brand); color: white; border-color: transparent; font-weight: 650; }
.check-actions small { color: var(--color-ink-soft); }
.lesson-actions:empty { display: none; }
.lesson-actions .practice-shortcut { background: var(--color-brand-soft); border-color: transparent; font-weight: 650; }
.followups { display: grid; gap: 8px; }
.followups h3 { font-size: 13px; color: var(--color-ink-soft); margin: 0; }
.followups button:hover { background: var(--color-brand-soft); }
.followups button { text-align: start; color: var(--color-brand-strong); font-size: 14px; padding: 10px 12px; border-radius: 10px; line-height: 1.5; overflow-wrap: anywhere; }
.followups summary { padding: 4px 0; font-size: 13px; }
.followups__questions { display: grid; gap: 5px; padding-top: 4px; }
.lesson-compose { display: grid; grid-template-columns: minmax(0, 1fr); gap: 9px; min-width: 0; }
.lesson-compose__row:focus-within { border-color: var(--color-brand); box-shadow: var(--focus-ring); }
.lesson-compose__row textarea:focus-visible { outline: none; }
.lesson-compose input { margin: 0; width: 16px; height: 16px; }
.lesson-compose label { display: flex; gap: 7px; align-items: center; justify-self: start; cursor: pointer; }
.tutor--lesson button:not(:disabled):hover { border-color: var(--color-brand); }
.tutor--lesson .followups button:enabled:hover { background: var(--color-brand-soft); }
.tutor--lesson .lesson-compose button[type=submit]:enabled:hover { background: var(--color-brand-strong); }
.lesson-compose__row { display: flex; gap: 6px; align-items: end; border: 1px solid var(--color-border); border-radius: 15px; padding: 8px; background: var(--color-surface); box-shadow: var(--shadow-low); transition: border-color .18s, box-shadow .18s; }
.learner small { display: block; font-weight: 500; color: var(--color-brand); }
.frame-selection, .pin-frame { display: flex; gap: 6px; align-items: center; }
.frame-selection { flex-wrap: wrap; font-size: 12px; color: var(--color-ink-soft); }
.ask-options, .course-checks { display: flex; flex-wrap: wrap; gap: 6px 12px; align-items: center; font-size: 12px; color: var(--color-ink-soft); }
.ask-options { justify-content: space-between; }
.ask-options .investigate, .course-checks strong { color: var(--color-brand-strong); }
.course-checks { border-inline-start: 2px solid var(--color-brand); padding-inline-start: 8px; overflow-wrap: anywhere; }
.calculation code { white-space: pre-wrap; overflow-wrap: anywhere; }
.keep-pins { display: inline-flex; align-items: center; color: var(--color-brand-strong); cursor: pointer; }
.keep-pins input { accent-color: var(--color-brand); }
.frame-selection button { padding: 4px 7px; border: 0; background: #e1f6ef; color: #096252; border-radius: 7px; font-weight: 650; }
.focus-row:has(.pin-frame), .focus-row:has(> label) { flex-wrap: wrap; }
.focus-row:empty { display: none; }
.focus-row { min-width: 0; display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--color-ink-soft); }
.focus-context { flex: 1; min-width: 0; line-height: 1.55; }
.passage-mode { display: flex; flex-wrap: wrap; align-items: center; gap: 0 8px; }
.passage-mode label { display: inline-flex; align-items: center; gap: 5px; color: var(--color-brand-strong); min-height: 30px; cursor: pointer; font-weight: 600; }
.passage-mode input { accent-color: var(--color-brand); margin: 0; width: 16px; height: 16px; }
@media (pointer: coarse) { .passage-mode label { min-height: 40px; } }
.focus-context summary { display: block; max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-weight: 600; color: var(--color-ink); }
.focus-context summary::before { content: "▸ "; color: var(--color-brand); }
.focus-context details[open] summary { font-size: 0; }
.focus-context details[open] summary::before { content: "▾ 收起原文"; font-size: 13px; }
.focus-context p { margin: 4px 0; overflow-wrap: anywhere; max-height: 12dvh; overflow: auto; }
.focus-row button { flex: none; padding: 5px 8px; color: var(--color-brand); }
.lesson-compose textarea { flex: 1; min-width: 0; min-height: calc(1.65em + 10px); max-height: 12rem; field-sizing: content; overflow: auto; box-sizing: border-box; background: transparent; border: 0; padding: 5px 8px; resize: vertical; }
.lesson-compose button[type="submit"] { border-radius: 11px; color: white; background: var(--color-brand); padding: 4px 10px; min-width: 36px; min-height: 36px; font-weight: 750; }
.lesson-compose label { color: var(--color-ink-soft); font-size: 12px; }
.conversation-skeleton { display: grid; gap: 10px; color: var(--color-ink-soft); }
.conversation-skeleton div { height: 20px; border-radius: 6px; background: var(--color-surface-subtle); }
.conversation-skeleton div:first-of-type { width: 58%; margin-inline-start: auto; }
.conversation-skeleton div:last-child { width: 85%; }
@media (min-width: 1025px) {
  .tutor--lesson { min-height: 0; grid-template-rows: minmax(0, 1fr) auto; }
  .tutor--lesson:has(.tutor-context) { grid-template-rows: auto minmax(0, 1fr) auto; }
  .conversation-log { overflow: auto; scrollbar-width: thin; padding: 3px 8px 5px 3px; margin-inline: -3px -8px; }
  .conversation-log:has(.tutor-empty) { align-content: safe center; }
  .lesson-conversation .lesson-conversation__choose select { max-width: 100%; }
  .tutor--lesson .lesson-conversation { position: absolute; inset: 17px 22px auto 72px; min-height: 44px; align-items: center; pointer-events: none; }
  .lesson-conversation__choose select { width: 100%; min-height: 36px; font-weight: 600; cursor: pointer; }
  .lesson-conversation :is(select, button) { pointer-events: auto; }
  .lesson-conversation select { border: 0; padding: 0; background: transparent; }
}
@media (max-width: 1024px) {
  .tutor--lesson { --source-bottom: 194px; gap: 8px; }
  .tutor--lesson .learner { padding-block: 8px; }
  .tutor--lesson .messages li { gap: 10px; }
  .tutor--lesson .answer { gap: 8px; }
  .tutor--lesson .answer-byline { margin-bottom: 0; }
  .lesson-conversation :is(select, button) { scroll-margin-block: var(--lesson-sticky-height) var(--source-bottom); }
  .lesson-conversation .lesson-conversation__choose select { max-width: 100%; }
  .lesson-conversation .latest-turn { width: 42px; height: 42px; }
  .tutor--lesson .lesson-compose {
    position: sticky; bottom: 0; z-index: 2; padding-block: 10px max(env(safe-area-inset-bottom), 12px);
    background: var(--color-canvas);
  }
  /* Leave room for the full quote and its actions while comparing both languages. */
  .tutor--lesson:is(.reading-guidance, :has(.guide, .course-source details[open])) { --source-bottom: 12px; }
  .tutor--lesson:is(.reading-guidance, :has(.guide, .course-source details[open])) .lesson-compose { position: static; }
  .lesson-compose textarea { max-height: 18dvh; }
  .conversation-log :is(button, summary, .messages li, .answer, .next-action) {
    scroll-margin-block: var(--lesson-sticky-height) var(--source-bottom);
  }
  .tutor--lesson .learner, .tutor--lesson .answer { font-size: 15px; }
}
@media (max-width: 1024px) and (max-height: 670px) {
  .tutor--lesson .lesson-compose { position: static; }
  .conversation-log :is(button, summary, .messages li) { scroll-margin-bottom: 12px; }
}
</style>
