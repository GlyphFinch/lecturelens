import type { submitTutorTurn } from "../../api/tutor";
import { validCrop, type FrameCrop } from "../../api/tutorFrame";
import { validPosition } from "./courseLocation";
import { lessonKey, readLesson, writeLesson } from "./lessonSession";

// Matches the server's learner question limit. A timestamp prefix counts too.
export const MAX_TUTOR_QUESTION = 2000;
export type TutorRequest = Parameters<typeof submitTutorTurn>[2];
type Editor = {
  text: string;
  anchor?: number;
  guidance?: TutorRequest["guidance"];
  passageOnly?: boolean;
  frames?: number[];
  findFrames?: boolean;
  framesOnly?: boolean;
  crop?: FrameCrop;
  preview?: string;
  socratic: boolean;
  sending?: { key: string; turn: TutorRequest };
};

function validEditor(value: Editor | null, revision: number): value is Editor {
  if (!value || typeof value.text !== "string" || value.text.length > MAX_TUTOR_QUESTION ||
      (value.passageOnly !== undefined && typeof value.passageOnly !== "boolean") ||
      (value.passageOnly && value.anchor === undefined) ||
      typeof value.socratic !== "boolean" || (value.anchor !== undefined && !validPosition(value.anchor))) return false;
  if (value.frames !== undefined && (!Array.isArray(value.frames) || !value.frames.every(validPosition)
    || new Set(value.frames).size !== value.frames.length)) return false;
  if (value.findFrames !== undefined && typeof value.findFrames !== "boolean") return false;
  const visual = Boolean(value.frames?.length || value.findFrames);
  if (value.crop !== undefined && (!value.framesOnly || value.findFrames !== false || !validCrop(value.crop, value.frames))) return false;
  if ((visual && value.anchor !== undefined) || (value.framesOnly && !visual) ||
      (value.framesOnly !== undefined && typeof value.framesOnly !== "boolean")) return false;
  if (value.guidance !== undefined && (!value.guidance || value.guidance.revision !== revision ||
      (value.guidance.focus !== undefined && !["reflection", "comparison", "related", "adaptive"].includes(value.guidance.focus)) ||
      typeof value.guidance.topic_id !== "string" || !value.guidance.topic_id ||
      !Number.isSafeInteger(value.guidance.expected_version) || value.guidance.expected_version < 1 ||
      visual || value.anchor !== undefined || value.socratic)) return false;
  if (value.sending === undefined) return true;
  const { key, turn } = value.sending ?? {};
  return Boolean(typeof key === "string" && key && turn && typeof turn.client_turn_id === "string" && turn.client_turn_id &&
    typeof turn.text === "string" && turn.text.length <= MAX_TUTOR_QUESTION && turn.socratic === value.socratic &&
    (turn.investigation_revision === undefined || (turn.investigation_revision === revision &&
      !value.framesOnly && !value.guidance && value.anchor === undefined)) &&
    JSON.stringify(turn.guidance) === JSON.stringify(value.guidance) &&
    (turn.frames_only ?? false) === (value.framesOnly ?? false) &&
    JSON.stringify(turn.frame_crop) === JSON.stringify(value.crop) &&
    (visual ? turn.visual_revision === revision && value.findFrames === turn.find_frames
        && JSON.stringify(turn.frame_ms) === JSON.stringify(value.frames)
      : turn.visual_revision === undefined && turn.frame_ms === undefined && turn.find_frames === undefined) &&
    (value.passageOnly ? turn.passage_revision === revision && turn.anchor_ms !== undefined : turn.passage_revision === undefined) &&
    (turn.anchor_ms === undefined || (validPosition(turn.anchor_ms) && turn.anchor_ms === value.anchor)));
}

// An empty id is the single composer that has not created a session yet.
// Scope is established only after reading the authorised course revision.
export function tutorDrafts(account: number | undefined, task: string, revision: number) {
  const memory = new Map<string, Editor | undefined>();
  const last = lessonKey(account, task, "tutor-last", revision);
  const key = (id: string) => lessonKey(account, task, "tutor", revision, ...(id ? [id] : []));
  function read(id: string) {
    if (memory.has(id)) return memory.get(id);
    const value = readLesson(key(id));
    if (!validEditor(value, revision)) return;
    return { ...value, preview: undefined };
  }
  return {
    read,
    previous() {
      const id = readLesson(last);
      return typeof id === "string" && read(id) ? id : undefined;
    },
    write(id: string, value?: Editor) {
      const saved = value && (value.text || value.anchor !== undefined || value.frames?.length || value.findFrames || value.guidance || value.sending) ? value : undefined;
      memory.set(id, saved);
      // The preview is course material. Keep only the learner's text and locator on reload.
      writeLesson(key(id), saved && { ...saved, preview: undefined });
      if (saved) writeLesson(last, id);
      else if (readLesson(last) === id) writeLesson(last, null);
    },
  };
}
