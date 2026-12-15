import { http } from "./http";
import { authHeader } from "./authToken";
import type { ApiResponse } from "../types/task";
import type { Citation } from "./study";

export interface TutorSession {
  first_question?: string | null;
  session_id: string; revision: number; status: "active" | "stale";
  model_calls: number; max_calls: number; max_turns?: number; engine?: "p8" | "light";
}
export interface TutorTurn {
  anchor_ms?: number | null;
  turn_id: string; client_turn_id: string; ordinal: number; learner_text: string; socratic: boolean;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  outcome: "answered" | "socratic_prompt" | "insufficient_evidence" | "failed" | null;
  answer: string | null; evaluation: string | null; citations: Citation[]; error_code: string | null;
}
// Carry only learner intent and references. Study reads its own authoritative evidence.
export interface TutorPractice {
  origin?: "tutor";
  taskId: string;
  revision: number;
  question: string;
  anchorMs?: number;
  sources: Pick<Citation, "evidence_id" | "start_ms" | "end_ms">[];
}

export type TutorProviderMode = "deepseek-flash" | "mock-http";
interface TrialInfo { trial_calls_left?: number; provider_mode?: TutorProviderMode }
interface TutorSessionList extends TrialInfo { supports_focus?: boolean; sessions: TutorSession[]; revision: number }
export interface TutorView extends TrialInfo { session: TutorSession; turns: TutorTurn[]; replayed?: boolean }
function base(taskId: string) { return `/api/tasks/${encodeURIComponent(taskId)}/tutor/sessions`; }
export async function listTutorSessions(taskId: string): Promise<TutorSessionList> {
  return (await http.get<ApiResponse<TutorSessionList>>(base(taskId), { headers: authHeader() })).data.data;
}
export async function createTutorSession(taskId: string, requestKey: string): Promise<{ session: TutorSession }> {
  return (await http.post<ApiResponse<{ session: TutorSession }>>(base(taskId), { request_key: requestKey }, { headers: authHeader() })).data.data;
}
export async function getTutorSession(taskId: string, sessionId: string): Promise<TutorView> {
  return (await http.get<ApiResponse<TutorView>>(`${base(taskId)}/${encodeURIComponent(sessionId)}`, { headers: authHeader() })).data.data;
}
export async function submitTutorTurn(taskId: string, sessionId: string, turn: { client_turn_id: string; text: string; socratic: boolean; anchor_ms?: number }): Promise<TutorView> {
  const path = turn.anchor_ms === undefined ? "turns" : "focused-turns";
  return (await http.post<ApiResponse<TutorView>>(`${base(taskId)}/${encodeURIComponent(sessionId)}/${path}`, turn, { headers: authHeader() })).data.data;
}
export async function cancelTutorTurn(taskId: string, sessionId: string, clientTurnId: string): Promise<TutorView> {
  return (await http.post<ApiResponse<TutorView>>(`${base(taskId)}/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(clientTurnId)}/cancel`, {}, { headers: authHeader() })).data.data;
}
