import { authHeader } from "./authToken";
import { http } from "./http";

export async function fetchTutorFrame(task: string, evidenceId: string, revision: number, at: number, signal: AbortSignal) {
  const url = `/api/tasks/${encodeURIComponent(task)}/tutor/frames/${encodeURIComponent(evidenceId)}`;
  const { data } = await http.get<Blob>(url, {
    params: { revision, at }, headers: authHeader(), responseType: "blob", signal,
  });
  if (data.type !== "image/jpeg" || !data.size) throw new Error("课程画面不可用");
  return data;
}

export interface Thumbnail {
  startMs: number; endMs: number; atMs: number; expandable: boolean; jpeg: string;
}
export interface Filmstrip {
  revision: number; durationMs: number; startMs: number; endMs: number; items: Thumbnail[];
}

export interface FrameMatch { evidence_id: string; at_ms: number; jpeg: string }
export interface FrameRegion {
  width: number; height: number; left: number; top: number; right: number; bottom: number;
}
export interface FrameCrop { region: FrameRegion; frame_ids: string[] }
const frameId = (id: unknown) => typeof id === "string" && /^[0-9a-f]{64}$/.test(id);
export function validCrop(crop: FrameCrop, frameMs?: number[]) {
  const area = crop?.region;
  const ids = crop?.frame_ids;
  return Boolean(area && Object.keys(area).length === 6 && Object.values(area).every(Number.isSafeInteger)
    && 0 <= area.left && area.left < area.right && area.right <= area.width
    && 0 <= area.top && area.top < area.bottom && area.bottom <= area.height
    && Array.isArray(ids) && ids.length && ids.length === frameMs?.length && ids.every(frameId)
    && new Set(ids).size === ids.length);
}

export async function searchTutorFrames(task: string, revision: number, text: string,
  selected: number[], limit: number, signal: AbortSignal) {
  return preview(task, revision, selected, limit, signal, text);
}

export async function previewTutorFrames(task: string, revision: number, selected: number[], signal: AbortSignal) {
  return preview(task, revision, selected, selected.length, signal);
}

async function preview(task: string, revision: number, selected: number[], limit: number, signal: AbortSignal, text?: string) {
  const url = `/api/tasks/${encodeURIComponent(task)}/tutor/${text === undefined ? "frame-preview" : "frame-search"}`;
  const response = await http.post<{ data: { revision: number; frames: FrameMatch[] } }>(url,
    { revision, ...(text === undefined ? {} : { text }), frame_ms: selected }, { headers: authHeader(), signal });
  const result = response.data.data;
  const rows = result.frames;
  if (result.revision !== revision || !Array.isArray(rows) || !rows.length || rows.length > limit ||
    selected.some((at, i) => rows[i]?.at_ms !== at) ||
    rows.some(f => !Number.isSafeInteger(f.at_ms) || f.at_ms < 0 || !frameId(f.evidence_id)
      || typeof f.jpeg !== "string" || !f.jpeg.startsWith("/9j/")) ||
    new Set(rows.map(f => f.at_ms)).size !== rows.length || new Set(rows.map(f => f.evidence_id)).size !== rows.length) {
    throw new Error("画面与当前课程或已选时间不匹配");
  }
  return rows;
}

// This response has no evidence ids. Only the timestamp can be picked.
export async function readFilmstrip(task: string, revision: number, signal: AbortSignal, from = 0, to?: number) {
  const url = `/api/tasks/${encodeURIComponent(task)}/tutor/filmstrip`;
  const response = await http.get<{ data: Filmstrip }>(url, {
    params: { revision, from, to }, headers: authHeader(), signal,
  });
  const sheet = response.data.data;
  if (!sheet.items.length || sheet.revision !== revision || sheet.startMs !== from || sheet.endMs !== (to ?? sheet.durationMs)
    || sheet.items.some(t => !Number.isSafeInteger(t.atMs) || t.startMs > t.atMs || t.atMs >= t.endMs
      || t.startMs < from || t.endMs > sheet.endMs || !t.jpeg.startsWith("/9j/"))) {
    throw new Error("预览与当前课程不匹配");
  }
  return sheet;
}
