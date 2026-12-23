import { http } from "./http";
import { authHeader } from "./authToken";
import type { ApiResponse } from "../types/task";
import type { Guidance, GuidedRef } from "./learningPlan";
import type { Citation } from "./study";
import { validCrop, type FrameCrop, type FrameRegion } from "./tutorFrame";

export interface TutorSession {
  first_question?: string | null;
  continued?: boolean;
  session_id: string; revision: number; status: "active" | "stale";
  model_calls: number; max_calls: number; max_turns?: number; engine?: "p8" | "light";
}
export interface TutorTurn {
  investigate?: boolean;
  checks?: Array<{ tool: "look"; times: number[] } | { tool: "find"; added: number }
    | { tool: "compute"; expression?: string; value?: number }>;
  anchor_ms?: number | null;
  passage_only?: boolean;
  frame_ms?: number[];
  find_frames?: boolean;
  frames_only?: boolean;
  frame_crop?: FrameCrop;
  region?: FrameRegion;
  observed_ms?: number[];
  observed_frames?: Pick<Citation, "source_type" | "evidence_id" | "start_ms" | "end_ms">[];
  aligned_speech?: { evidence_id: string; start_ms: number; end_ms: number; cited: boolean }[];
  coverage?: "transcript" | "windows" | "passage" | "plan" | "frames";
  transcript?: { included: number; available: number };
  lesson_map?: boolean;
  sections?: { section_id: string; heading: string }[];
  guided?: GuidedRef;
  method_links?: boolean;
  observation?: Partial<import("./learningPlan").TeachingSignal> & {
    field: "selected_answer" | "task" | "learner_question" | "student_reflection";
    assessment?: keyof typeof import("./learningPlan").assessmentNames; prior_quote?: string;
    quote: string; text: string; answer_version: number | null;
  };
  next_action?: {
    kind: "question" | "practice" | "replay"; text: string; evidence_id?: string;
    area?: "top" | "bottom" | "left" | "right" | "center" | "beginning" | "middle" | "end";
  };
  missing?: string[];
  needs_dialogue?: boolean;
  reference_check?: "c11-free-null";
  calculation?: { expression: string; value: number };
  turn_id: string; client_turn_id: string; ordinal: number; learner_text: string; socratic: boolean;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  outcome: "answered" | "socratic_prompt" | "insufficient_evidence" | "failed" | null;
  answer: string | null; evaluation: string | null; citations: Citation[]; error_code: string | null;
}
// Citation excerpts are local previews. START carries only the learner goal and
// selected IDs, and Study re-reads those sources from the course authority.
export interface TutorPractice {
  origin?: "tutor" | "review" | "coach";
  taskId: string;
  revision: number;
  question: string;
  anchorMs?: number;
  selectedSpeech?: string[];
  sources: (Pick<Citation, "evidence_id" | "start_ms" | "end_ms"> & Partial<Pick<Citation, "text" | "source_type">>)[];
}

export type TutorProviderMode = "deepseek-flash" | "mock-http" | "personal-flash";
export interface PersonalTutor {
  max_frames?: number;
  investigation_calls?: number;
  configured: boolean;
  remaining: number;
  unsettled: boolean;
  today?: {
    utc_date: string;
    reserved: number;
    dispatched: number;
    reported: number;
    tokens: number;
    peak_nano_usd: number;
  };
}
interface TrialInfo { personal?: PersonalTutor; trial_closed?: boolean; trial_calls_left?: number; provider_mode?: TutorProviderMode }
interface TutorSessionList extends TrialInfo {
  supports_plan?: boolean;
  supports_frame_search?: boolean; supports_frames_only?: boolean; supports_frame_crop?: boolean;
  supports_focus?: boolean; supports_passage?: boolean; supports_history?: boolean; supports_continuation?: boolean;
  sessions: TutorSession[]; revision: number;
}
export type TutorQuestion = Pick<TutorTurn, "turn_id" | "ordinal" | "status" | "learner_text"> & {
  session_id: string; created_at: string;
};
interface QuestionPage { revision: number; questions: TutorQuestion[]; next_before: string | null }
export interface TutorView extends TrialInfo {
  session: TutorSession; turns: TutorTurn[]; replayed?: boolean;
  continuation?: Pick<TutorQuestion, "session_id" | "turn_id" | "ordinal" | "learner_text">
    & Pick<TutorTurn, "frames_only" | "frame_crop"> & { images: number[] | null };
}
function base(taskId: string) { return `/api/tasks/${encodeURIComponent(taskId)}/tutor/sessions`; }
export async function listTutorSessions(taskId: string): Promise<TutorSessionList> {
  return (await http.get<ApiResponse<TutorSessionList>>(base(taskId), { headers: authHeader() })).data.data;
}
export async function questionHistory(taskId: string, revision: number, query: string, before: string | null, signal: AbortSignal): Promise<QuestionPage> {
  return (await http.post<ApiResponse<QuestionPage>>(`/api/tasks/${encodeURIComponent(taskId)}/tutor/history`,
    { revision, query, before }, { headers: authHeader(), signal })).data.data;
}
export async function createTutorSession(taskId: string, requestKey: string): Promise<{ session: TutorSession }> {
  return (await http.post<ApiResponse<{ session: TutorSession }>>(base(taskId), { request_key: requestKey }, { headers: authHeader() })).data.data;
}
export async function continueTutorSession(taskId: string, revision: number, turnId: string, requestKey: string) {
  const request = { revision, prior_turn_id: turnId, request_key: requestKey };
  const result = (await http.post<ApiResponse<TutorView>>(base(taskId) + "/continuations", request, { headers: authHeader() })).data.data;
  if (result.session.revision !== revision || result.continuation?.turn_id !== turnId) throw Error("Invalid continuation");
  return result;
}
export async function getTutorSession(taskId: string, sessionId: string): Promise<TutorView> {
  return (await http.get<ApiResponse<TutorView>>(`${base(taskId)}/${encodeURIComponent(sessionId)}`, { headers: authHeader() })).data.data;
}
export async function submitTutorTurn(taskId: string, sessionId: string, turn: {
  client_turn_id: string; text: string; socratic: boolean; anchor_ms?: number; passage_revision?: number;
  frame_ms?: number[]; find_frames?: boolean; visual_revision?: number; frames_only?: boolean;
  frame_crop?: FrameCrop; guidance?: Guidance; investigation_revision?: number;
}): Promise<TutorView> {
  // An older gateway must fail closed instead of silently adding speech or history.
  if (turn.frames_only && (turn.visual_revision === undefined || turn.guidance || turn.anchor_ms !== undefined ||
    turn.passage_revision !== undefined || !(turn.frame_ms?.length || turn.find_frames))) throw Error("Invalid frame scope");
  if (turn.frame_crop !== undefined && (!turn.frames_only || turn.find_frames !== false ||
    !validCrop(turn.frame_crop, turn.frame_ms))) throw Error("Invalid region scope");
  if (turn.investigation_revision !== undefined) {
    if (turn.guidance || turn.frames_only || turn.frame_crop || turn.passage_revision !== undefined ||
        turn.anchor_ms !== undefined || (turn.visual_revision !== undefined && turn.visual_revision !== turn.investigation_revision))
      throw Error("Invalid investigation scope");
    const { client_turn_id, text, socratic, frame_ms = [], find_frames = false, investigation_revision } = turn;
    return (await http.post<ApiResponse<TutorView>>(base(taskId) + "/" + encodeURIComponent(sessionId) + "/investigation-turns",
      { client_turn_id, text, socratic, frame_ms, find_frames, visual_revision: investigation_revision }, { headers: authHeader() })).data.data;
  }
  if (turn.guidance) {
    const { client_turn_id, text, guidance: { topic_id, expected_version, revision } } = turn;
    // Older gateways cannot discard a new restriction and fall back to sending the saved answer.
    const { focus, previous_turn_id } = turn.guidance;
    const path = focus === undefined ? "/guided-turns" : focus === "comparison" ? "/comparison-turns" :
      focus === "adaptive" ? "/adaptive-turns" : focus === "reflection" ? "/reflection-turns" : focus === "related" ? "/related-turns" : undefined;
    if (!path) throw Error("Unsupported coaching selection");
    return (await http.post<ApiResponse<TutorView>>(base(taskId) + "/" + encodeURIComponent(sessionId) + path,
      { client_turn_id, text, topic_id, expected_version, revision, ...(focus === "adaptive" && previous_turn_id && { previous_turn_id }) }, { headers: authHeader() })).data.data;
  }
  const { frames_only, ...request } = turn;
  const path = turn.frame_crop ? "region-turns" : frames_only ? "frames-only-turns" : turn.visual_revision !== undefined ? "visual-turns" :
    turn.passage_revision !== undefined ? "passage-turns" : turn.anchor_ms === undefined ? "turns" : "focused-turns";
  return (await http.post<ApiResponse<TutorView>>(`${base(taskId)}/${encodeURIComponent(sessionId)}/${path}`, request, { headers: authHeader() })).data.data;
}
export async function cancelTutorTurn(taskId: string, sessionId: string, clientTurnId: string): Promise<TutorView> {
  return (await http.post<ApiResponse<TutorView>>(`${base(taskId)}/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(clientTurnId)}/cancel`, {}, { headers: authHeader() })).data.data;
}
