import type { LearningScope } from "./learningScope";
import type { FrameRegion } from "./tutorFrame";
import { authHeader } from "./authToken";
import { http } from "./http";
import type { ApiResponse } from "../types/task";

export type RunStatus = "queued" | "running" | "awaiting_approval" | "succeeded" | "failed" | "cancelled" | "budget_exceeded";
export type PracticeFormat = "open" | "choice" | "single";
export interface StudyRun {
  resend_blocked?: boolean;
  practice_format?: PracticeFormat;
  learning_scope?: LearningScope | null;
  run_id: string; session_id: string; goal: string; request_key?: string; status: RunStatus;
  approval_required?: boolean;
  model_mode: "real" | "mock"; model_calls: number; tool_calls: number; error_code: string | null;
  created_at?: string;
  model_selection?: Record<string, { connection_id?: string | null; name: string; model: string; version: number;
    single_turn_evidence?: { ok: boolean; code: string | null; checked_at: number; version: number } | null }>;
}
export interface Citation {
  region?: FrameRegion;
  // Successive references to a single cue may highlight different verified phrases.
  quotes?: string[]; quote_groups?: number[][];
  evidence_id: string; text: string; start_ms: number; end_ms: number; source_type: string;
}
export interface PracticeQuestion {
  kind?: "choice"; options?: { id: string; text: string }[]; question: string; evidence_ids: string[];
  answer?: string; answer_points?: string[]; rubric?: string; solution_evidence_ids?: string[];
  principle_evidence_ids?: string[]; step_evidence_ids?: string[][];
  method_excerpt?: { evidence_id: string; quote: string };
  step_excerpts?: { evidence_id: string; quote: string }[][];
}
export interface StudyArtifact {
  kind?: "practice" | "insufficient_evidence"; artifact_id: string; title: string; explanation: string; evidence_ids: string[];
  human_edited?: boolean; edited_by?: number;
  questions: PracticeQuestion[]; citations: Citation[]; revision: number; mode: string;
  source_labels?: Record<string, string>;
}
export interface StudyApproval {
  kind: "practice" | "feedback"; decision: "approve" | "edit" | "reject" | null;
  preview?: { explanation?: string; title?: string; reason?: string; questions?: PracticeQuestion[];
    observations?: { observation: string; next_step?: string }[] };
}
export type StudyTrial = { blocked: string } | { calls_left: number; practice_calls: number; feedback_calls: number };
export interface StudyResponse {
  card_id?: string;
  card?: EvidenceCard;
  review?: { card_id: string; request_key: string; expected_version: number; rating: string };
  study_trial?: StudyTrial;
  approval?: StudyApproval | null;
  session_id?: string; revision?: number; mode?: string; events?: StudyEvent[];
  sessions?: { session_id: string; revision: number; created_at?: string }[];
  runs?: { run_id: string; goal: string; status: RunStatus; created_at: string }[];
  run?: StudyRun | null; artifact?: StudyArtifact | null; questions?: PracticeQuestion[];
  practice_results?: PracticeResult[];
  attempt?: StudyAttempt; attempt_receipt?: StudyAttempt | null; attempts?: StudyAttempt[]; next_before_version?: number | null;
  feedback_enabled?: boolean; feedback?: StudyFeedback | null; feedback_runs?: StudyFeedbackRun[];
  note?: FeedbackNote; notes?: FeedbackNote[];
}
export interface StudyAttempt {
  selected_option_id?: string; choice_result?: { is_correct: boolean; correct_option_id: string; citations: Citation[] };
  attempt_id: string; artifact_id: string; question_index: number; version: number;
  answer_text: string; created_at: string;
}
export interface FeedbackNote {
  note_id: string; version: number; disposition: "disputed" | "acknowledged" | "revisit"; note_text: string; created_at: string;
}
export interface StudyFeedback {
  feedback_id: string; attempt_id: string; answer_version: number; question_index: number; answer_text: string;
  content: { kind: "guidance" | "insufficient_evidence"; reason?: string; human_guidance?: string; human_edited?: boolean; mode: string; citations: Citation[];
    observations?: { learner_quote: string; observation: string; next_step: string; action?: "revise" | "retain" | "clarify"; evidence_id: string; evidence_ids?: string[]; anchor_evidence_ids?: string[]; evidence_quote: string; method_quote?: string }[] };
  note: FeedbackNote | null;
}
export interface StudyFeedbackRun {
  resend_blocked?: boolean;
  run_id: string; request_key?: string; status: RunStatus; error_code: string | null;
  attempt_id: string; question_index: number; answer_version: number; feedback: StudyFeedback | null;
}
export interface StudyEvent { sequence: number; event_type: string; payload: { [key: string]: unknown; tool?: string; status?: RunStatus; error_code?: string; accepted?: boolean } }
export interface StudyCommand {
  learning_scope?: LearningScope;
  approval_required?: boolean; approval_decision?: "approve" | "edit" | "reject"; approval_edit?: string;
  card_id?: string; rating?: "Again" | "Hard" | "Good" | "Easy";
  practice_format?: PracticeFormat; selected_option_id?: string;
  operation: string; after?: number; session_id?: string; run_id?: string; goal?: string; request_key?: string;
  artifact_id?: string; question_index?: number; answer_text?: string; expected_version?: number; before_version?: number;
  attempt_id?: string; feedback_id?: string; note_text?: string; disposition?: FeedbackNote["disposition"];
}

interface StudyStatus { enabled: boolean; revision: number; directPractice?: boolean }
export type PassageLine = Pick<Citation, "evidence_id" | "start_ms" | "end_ms" | "text">;
interface Passage { revision: number; sources: PassageLine[] }
interface Between extends Passage { left: string; right: string; total: number }
export type PracticeRequest = import("./tutor").TutorPractice | (Passage & {
  origin: "subtitle"; taskId: string; question: string; anchorMs: number; anchorId: string;
});

export async function studyPassage(taskId: string, startMs: number, endMs: number): Promise<Passage> {
  const result = await http.get<ApiResponse<Passage>>(`/api/tasks/${encodeURIComponent(taskId)}/study/passage`,
    { params: { startMs, endMs }, headers: authHeader() });
  return result.data.data;
}
export async function studyBetween(taskId: string, revision: number, left: string, right: string): Promise<Between> {
  const result = await http.get<ApiResponse<Between>>(`/api/tasks/${encodeURIComponent(taskId)}/study/between`,
    { params: { revision, left, right }, headers: authHeader() });
  return result.data.data;
}
export async function studyStatus(taskId: string): Promise<StudyStatus> {
  const result = await http.get<ApiResponse<StudyStatus>>(`/api/tasks/${encodeURIComponent(taskId)}/study/status`, { headers: authHeader() });
  return result.data.data;
}
export async function studyCommand(taskId: string, command: StudyCommand): Promise<StudyResponse> {
  // Capability reads and writes can reach different gateway versions during rollout.
  // Never fall back to the legacy route after a scoped request fails.
  const route = command.learning_scope ? "scoped-command" : "command";
  const result = await http.post<ApiResponse<StudyResponse>>(`/api/tasks/${encodeURIComponent(taskId)}/study/${route}`, command, { headers: authHeader() });
  return result.data.data;
}

export function drainStudyEvents(buffer: string): { events: StudyEvent[]; remaining: string } {
  const parts = buffer.replace(/\r\n/g, "\n").split("\n\n");
  const remaining = parts.pop() ?? "";
  const events = parts.flatMap(part => {
    const data = part.split("\n").filter(line => line.startsWith("data:")).map(line => line.slice(5).trimStart()).join("\n");
    if (!data) return [];
    const event = JSON.parse(data) as StudyEvent;
    return Number.isSafeInteger(event.sequence) && event.sequence > 0 ? [event] : [];
  });
  return { events, remaining };
}

export async function studyEvents(taskId: string, sessionId: string, runId: string, after: number, signal: AbortSignal, onEvent: (event: StudyEvent) => void) {
  const base = (http.defaults.baseURL ?? "").replace(/\/$/, "");
  const url = `${base}/api/tasks/${encodeURIComponent(taskId)}/study/runs/${encodeURIComponent(runId)}/events?sessionId=${encodeURIComponent(sessionId)}&after=${after}`;
  const response = await fetch(url, { headers: { ...authHeader(), Accept: "text/event-stream" }, signal });
  if (!response.ok || !response.body) throw new Error(response.status === 404 || response.status === 409 ? "课程或会话已更新，请开启新会话。" : "连接中断，正在尝试恢复。 ");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let cursor = after;
  try {
    while (!signal.aborted) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      if (buffer.length > 262144) throw new Error("事件数据过大");
      const parsed = drainStudyEvents(buffer);
      buffer = parsed.remaining;
      for (const event of parsed.events) {
        if (event.sequence > cursor) { cursor = event.sequence; onEvent(event); }
      }
    }
  } finally { reader.releaseLock(); }
}

export interface PracticeResult {
  first_correct?: boolean;
  question_index: number; attempt: StudyAttempt | null; feedback_run: StudyFeedbackRun | null;
  latest_feedback_status: RunStatus | null; latest_feedback_answer_version?: number | null;
}

export interface EvidenceCard {
  card_id: string; deck_id: string; front: string; back: string; citations: Citation[];
  revision: number; version: number; due_at: string;
}
export interface DueCards {
  cards: EvidenceCard[]; due_count: number; total_count: number; reviewed_today: number;
  next_due_at: string | null; generation: StudyRun | null; server_now: string; day_timezone: "UTC";
}
export async function dueCards(taskId: string): Promise<DueCards> {
  return await studyCommand(taskId, { operation: "DUE_CARDS" }) as unknown as DueCards;
}

export interface ChoiceReviewItem {
  session_id: string; run_id: string; artifact_id: string; question_index: number;
  question: PracticeQuestion; attempt: StudyAttempt;
}
export interface ChoiceReview {
  revision: number; correct_count: number; wrong_count: number;
  items: ChoiceReviewItem[]; next_after: number | null;
}
export async function choiceReview(taskId: string, after = 0): Promise<ChoiceReview> {
  return await studyCommand(taskId, { operation: "CHOICE_REVIEW", after }) as unknown as ChoiceReview;
}

export interface ReviewSummary { revision: number; wrong_count: number; due_count: number }
export async function reviewSummary(taskId: string, signal: AbortSignal) {
  const result = await http.get<ApiResponse<ReviewSummary>>(
    `/api/tasks/${encodeURIComponent(taskId)}/study/review-summary`, { headers: authHeader(), signal });
  const data = result.data.data;
  if (![data.revision, data.wrong_count, data.due_count].every(n => Number.isSafeInteger(n) && n >= 0)) {
    throw new Error("Invalid review counts");
  }
  return data;
}
