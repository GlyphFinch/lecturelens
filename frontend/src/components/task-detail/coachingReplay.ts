import type { TutorTurn } from "../../api/tutor";
import { frameClock } from "../../utils/time";

const areas = {
  top: "上方", bottom: "下方", left: "左侧", right: "右侧", center: "中央",
  beginning: "开头", middle: "中间", end: "结尾",
} as const;

export function speechStep(turn: TutorTurn) {
  const step = turn.next_action;
  return !!turn.method_links && step?.kind === "replay" && turn.citations.some(c =>
    c.evidence_id === step.evidence_id && c.source_type === "SUBTITLE" && c.end_ms > c.start_ms);
}

// Hint text can identify the very detail the learner wants to find.
// Keep it behind the same disclosure even while composing a response.
export function replayCue(turn: TutorTurn) {
  const step = turn.next_action;
  if (!turn.observation || !turn.method_links || step?.kind !== "replay") return;
  const link = turn.citations.find(c => c.evidence_id === step.evidence_id);
  if (!link) return "先回看选中的出处，试着自己判断。";
  const position = frameClock(link.start_ms);
  if (speechStep(turn)) return `先听 ${position} 至 ${frameClock(link.end_ms)} 的原声，试着自己判断。`;
  if (link.source_type !== "FRAME") return `先回看 ${position} 的出处，试着自己判断。`;
  const where = step.area ? areas[step.area] : "";
  return where ? `回看 ${position}，建议从画面${where}开始找。` : `先看 ${position} 的画面，试着自己判断。`;
}
