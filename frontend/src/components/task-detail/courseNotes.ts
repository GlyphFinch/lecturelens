import { formatMillisToClock } from "../../utils/time";
import { validPosition } from "./courseLocation";

export type NoteAnchor =
  | { kind: "playback"; milliseconds: number }
  | { kind: "evidence"; milliseconds: number; evidenceId: string; revision: number };

// Local notes persist no transcript text, end time or source type. Resolve
// these afresh from the authorized revision before rendering or replaying.
export type SavedNoteSource = { kind: "saved-note"; evidence_id: string; start_ms: number };

export interface CourseNote {
  id: string;
  text: string;
  anchor: NoteAnchor | null;
  question?: string;
  recalled?: boolean;
}

export function courseNotesKey(userId: number, taskId: string) {
  return `lecturelens.courseNotes.v1:${userId}:${encodeURIComponent(taskId)}`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readAnchor(value: unknown): NoteAnchor | null {
  if (value === null) return null;
  if (isRecord(value) && typeof value.milliseconds === "number" && validPosition(value.milliseconds)) {
    const { kind, milliseconds, evidenceId, revision } = value;
    if (kind === "playback") return { kind, milliseconds };
    if (kind === "evidence" && typeof evidenceId === "string" && evidenceId.trim()
      && typeof revision === "number" && Number.isSafeInteger(revision) && revision >= 0) {
      return { kind, milliseconds, evidenceId, revision };
    }
  }
  throw new Error("Invalid note anchor");
}

function parseNote(value: unknown): CourseNote {
  if (!isRecord(value) || typeof value.id !== "string" || !value.id.trim()
    || typeof value.text !== "string" || !value.text.trim()) {
    throw new Error("Invalid course note");
  }
  if (value.question !== undefined && (typeof value.question !== "string" || !value.question.trim())
    || value.recalled !== undefined && (!value.question || typeof value.recalled !== "boolean")) {
    throw new Error("Invalid self-test");
  }
  return {
    id: value.id, text: value.text, anchor: readAnchor(value.anchor),
    ...(typeof value.question === "string" ? { question: value.question } : {}),
    ...(typeof value.recalled === "boolean" ? { recalled: value.recalled } : {}),
  };
}

export function readCourseNotes(storage: Storage, key: string): CourseNote[] {
  const raw = storage.getItem(key);
  if (raw === null) return [];
  const values: unknown = JSON.parse(raw);
  if (!Array.isArray(values)) throw new Error("Invalid course notes");
  const notes = values.map(parseNote);
  if (new Set(notes.map(note => note.id)).size !== notes.length) throw new Error("Duplicate note");
  return notes;
}

export function parseNoteDraft(raw: unknown) {
  if (!isRecord(raw) || typeof raw.text !== "string" || typeof raw.question !== "string") return;
  try {
    const editing = raw.editing === undefined ? undefined : parseNote(raw.editing);
    return { text: raw.text, question: raw.question, anchor: readAnchor(raw.anchor), editing };
  } catch { return; }
}

export class NoteConflict extends Error {}

export function hasChanged(notes: CourseNote[], original: CourseNote) {
  // The same anchor may be built by the player or read from storage in a different
  // key order. A changed self-assessment also needs the learner's attention.
  const next = notes.find(note => note.id === original.id);
  if (!next || next.text !== original.text || next.question !== original.question || next.recalled !== original.recalled) return true;
  const a = original.anchor, b = next.anchor;
  return a?.kind !== b?.kind || a?.milliseconds !== b?.milliseconds
    || (a?.kind === "evidence" && b?.kind === "evidence" && (a.evidenceId !== b.evidenceId || a.revision !== b.revision));
}

export function updateCourseNotes(storage: Storage, key: string, change: (notes: CourseNote[]) => CourseNote[], original?: CourseNote) {
  const current = readCourseNotes(storage, key);
  if (original && hasChanged(current, original)) throw new NoteConflict();
  const notes = change(current);
  storage.setItem(key, JSON.stringify(notes));
  return notes;
}

// Text only: exclude internal IDs, account data, transcript copies, URLs and unfinished drafts.
export function courseNotesText(title: string, notes: CourseNote[]) {
  const rows = notes.map(({ anchor, text, question, recalled }, index) => {
    const time = anchor ? formatMillisToClock(anchor.milliseconds) : "";
    const source = anchor?.kind === "evidence" ? "课程出处 · 版本 " + anchor.revision : anchor ? "播放位置" : "";
    const header = ["第 " + (index + 1) + " 条", time, source].filter(Boolean).join("  ");
    return question ? [header, "自测问题", question, "我的答案", text, recalled ? "自评 · 已想起" : "待复习"].join("\n")
      : [header, text].join("\n");
  });
  return [title, ...rows].join("\n\n") + "\n";
}
