import { http } from "./http";
import { authHeader } from "./authToken";
import type { ApiResponse } from "../types/task";
import type { Citation, StudyCommand } from "./study";

export type Rating = NonNullable<StudyCommand["rating"]>;
export const ratingNames: Record<Rating, string> = { Again: "没想起", Hard: "靠提示", Good: "能回忆", Easy: "很轻松" };
// Same space as a learner-authored Study note and the gateway reflection field.
export const REFLECTION_LIMIT = 2000;
export interface Observation { rating: Rating; reflection: string }
export interface PlanSource { attempt_id?: string; turn_id?: string; section_id?: string | null }
export interface Topic extends PlanSource {
  topic_id: string; version: number; revision: number; question: string;
  due: string; due_now: boolean; last_rating: Rating; last_reviewed_at: string;
  recommended: "recall" | "explain" | "vary";
  observations: number; again_count: number; recalled_count: number;
  scheduled_count?: number; scheduled_recalled?: number;
  recalled_after_gap?: boolean; needs_help?: boolean;
  reminder_id?: string | null;
  last_scheduled?: boolean | null; previous_rating?: Rating | null;
  choice_correct: boolean | null; answer_version: number | null;
}
export interface TopicDetail extends Topic {
  learning_path?: LearningSignal[];
  prior_path?: LearningSummary[];
  supports_reflection_focus?: boolean;
  supports_comparison?: boolean;
  supports_adaptive?: boolean;
  prior_coaching?: PriorCoaching | null;
  supports_related?: boolean;
  review_note?: { note_text: string; created_at: string };
  origin: {
    created_at: string; sources: Citation[]; answer_text?: string; explanation?: string;
    options?: { id: string; text: string }[]; selected_option_id?: string;
  };
}
export interface ReviewMark extends Pick<Citation, "evidence_id" | "start_ms" | "end_ms"> {
  topic_id: string;
  source_type: "SUBTITLE" | "FRAME";
  due_now: boolean;
}
export interface PlanList {
  total: number; ready: number; needs_help: number; topics: Topic[];
  review_marks?: ReviewMark[];
  unfinished?: { topic_id: string; version: number; assessment: "gap" | "clarify" };
  recalled_after_gap?: number;
  revision: number; now: string; more: boolean; next_due?: string | null;
}
export interface PriorCoaching {
  turn_id: string; challenge: string; activity: "replay" | "question" | "practice";
  prompt: string | null; reply: string | null;
}
export const assessmentNames = { gap: "再核对这一步", clarify: "还需说明依据", transfer: "可以试着迁移" };
type NoteFocus = "adaptive" | "reflection" | "comparison" | "related";
export interface CoachingLink { turn_id: string; session_id: string; focus: NoteFocus | null }
export interface TopicHistory {
  topic: TopicDetail;
  history: (Observation & {
    observed_at: string; version: number; scheduled_for?: string | null; guidance?: CoachingLink[];
  })[];
  more: boolean;
}
export type CoachSelection = Guidance | (CoachingLink & { revision: number });
export interface PlanRef { topic_id: string; expected_version: number }
export interface GuidedRef extends PlanRef { focus?: NoteFocus; previous_turn_id?: string }
export interface Guidance extends GuidedRef {
  revision: number; frame_count: number; answer_version: number | null;
  // Prefills an editable question only. The server resolves sources from the versioned selection.
  variation?: boolean;
}
type Change = { request_key: string } & (
  | ({ action: "REMEMBER" | "REMEMBER_SECTION" } & PlanSource & Observation)
  | ({ action: "CORRECT" | "REVIEW" } & PlanRef & Observation)
  | ({ action: "FORGET" } & PlanRef)
);
interface Receipt { topic_id: string; replayed: boolean; due?: string; version?: number }

function post<T>(task: string, plan: object, revision?: number) {
  const path = "/api/tasks/" + encodeURIComponent(task) + "/tutor/plan";
  return http.post<ApiResponse<T>>(path, { plan, revision }, { headers: authHeader() }).then(r => r.data.data);
}
export function listTopics(task: string, after = 0, revision?: number, helpOnly = false) {
  return post<PlanList>(task, { action: helpOnly ? "LIST_HELP" : "LIST", after }, revision);
}
export function readTopic(task: string, revision: number, topic_id: string, after = 0) {
  return post<TopicHistory>(task, { action: "GET", topic_id, after }, revision);
}
export function canUseRelated({ topic, history }: TopicHistory) {
  const latest = history[0];
  return topic.supports_related === true && latest?.version === topic.version &&
    !!latest.reflection.trim() && topic.origin.sources.length > 0 &&
    topic.origin.sources.every(s => s.source_type === "SUBTITLE");
}
export function canCompare({ topic, history }: TopicHistory) {
  const [latest, previous] = history;
  return topic.supports_comparison === true && latest?.version === topic.version &&
    !!latest.reflection.trim() && !!previous?.reflection.trim() && previous.version < latest.version;
}
export async function findTopic(task: string, revision: number, source: PlanSource) {
  const result = await post<{ saved: { topic_id: string; section_id: string | null } | null }>(
    task, { action: "FIND", ...source }, revision);
  if (result.saved && result.saved.section_id !== (source.section_id ?? null)) throw Error("Different topic");
  return result.saved;
}
export function changePlan(task: string, revision: number, command: Change) {
  return post<Receipt>(task, command, revision);
}
export function guidance(topic: TopicDetail): Guidance {
  return { revision: topic.revision, topic_id: topic.topic_id, expected_version: topic.version,
    frame_count: topic.origin.sources.filter(s => s.source_type === "FRAME").length, answer_version: topic.answer_version };
}
export function planNotice(error: unknown) {
  const response = (error as { response?: { data?: { message?: string }; status?: number } })?.response;
  switch (response?.data?.message) {
    case "LEARNING_ALREADY_SAVED": return "这条记录已在计划里。";
    case "LEARNING_SOURCE_UNAVAILABLE": return "这条记录已移除。请返回计划查看最新内容。";
    case "LEARNING_VERSION_CONFLICT": return "记录已经变更，请重新打开后再试。";
    case "LEARNING_DISABLED": return "当前模式未开启学习计划。";
    default: return response?.status === 409 ? "课程已更新，请重新打开。" : "暂时无法确认，请刷新计划核对。";
  }
}
export function dateLabel(value: string) {
  return new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
    ...(new Date(value).getFullYear() !== new Date().getFullYear() ? { year: "numeric" } : {}) }).format(new Date(value));
}

export interface AgendaEntry {
  courseId: string; revision: number; total: number; ready: number; needsHelp: number;
  firstDue: string; nextDue?: string | null; observed: string;
}

export async function readAgenda(taskIds: string[], signal: AbortSignal) {
  const response = await http.post<ApiResponse<AgendaEntry[]>>("/api/learning/agenda",
    { taskIds }, { signal, headers: authHeader() });
  return response.data.data;
}

export const skillNames = { meaning: "读懂表示", condition: "适用条件", order: "步骤顺序", operation: "实际操作", boundary: "边界与例外" };
export const findingNames = { stuck: "还没找到起点", error: "有一步需核对", uncertain: "依据还不明确", partial: "已说清一部分", reasoned: "这次说明了理由" };
export const moveNames = { trace: "逐步推演", contrast: "对比条件", example: "示范一步", probe: "检查前提", replay: "回看", practice: "变式" };
export type TeachingSignal = {
  skill: keyof typeof skillNames; finding: keyof typeof findingNames; move: keyof typeof moveNames;
  responded_to?: keyof typeof moveNames;
};
export interface LearningSignal extends CoachingLink, LearningSummary {}
export interface LearningSummary {
  skill: TeachingSignal["skill"]; latest: TeachingSignal["finding"]; observations: number; review: number;
  try_first?: TeachingSignal["move"]; change_from?: TeachingSignal["move"][];
  last_difficulty?: number; last_reasoned?: number;
  responses: Partial<Record<TeachingSignal["move"], Partial<Record<TeachingSignal["finding"], number>>>>;
}
