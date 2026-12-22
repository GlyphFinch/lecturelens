import { studyPassage } from "../../api/study";
import type { ResultSubtitleSegment } from "../../types/result";

export async function resolvePassage(task: string, row: ResultSubtitleSegment) {
  const passage = await studyPassage(task, row.startMillis, row.endMillis);
  const anchors = passage.sources.filter(line => line.start_ms === row.startMillis && line.end_ms === row.endMillis);
  const anchor = anchors[0];
  if (anchors.length !== 1 || !anchor || anchor.text !== row.sourceText.replace(/\s+/g, " ").trim()) return;
  return { ...passage, anchorId: anchor.evidence_id };
}
