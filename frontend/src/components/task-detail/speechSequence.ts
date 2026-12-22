import { fetchScopeEvidence, MAX_SCOPE_SEGMENTS, type ScopeEvidence } from "../../api/learningScope";
import type { Citation } from "../../api/study";
import type { ResultSubtitleSegment } from "../../types/result";
import { isValidTimeRange } from "../../utils/timeIndex";

export function continuousSpeech(series: Citation[]) {
  return series.length > 1 && new Set(series.map(c => c.evidence_id)).size === series.length
    && series.every((c, i) => c.source_type === "SUBTITLE" && isValidTimeRange(c.start_ms, c.end_ms)
      && (!i || series[i - 1]!.end_ms === c.start_ms));
}

// Only the ordered original cues can authorize a continuous interval. The
// outer timestamps alone could silently play an uncited passage in a gap.
export function matchesSpeech(rows: ResultSubtitleSegment[], start: number, end: number, cuts: number[] = []) {
  let at = start;
  for (const until of [...cuts, end]) {
    if (!isValidTimeRange(at, until)
      || !rows.some(r => r.startMillis === at && r.endMillis === until)) return false;
    at = until;
  }
  return true;
}

export async function readSpeech(taskId: string, revision: number, series: Citation[], signal: AbortSignal) {
  if (!continuousSpeech(series)) throw Error("原文不连续");
  const rows: ScopeEvidence[] = [];
  // The signed scope endpoint validates a bounded set of IDs per read.
  for (let i = 0; i < series.length; i += MAX_SCOPE_SEGMENTS) {
    signal.throwIfAborted();
    const group = series.slice(i, i + MAX_SCOPE_SEGMENTS);
    const page = await fetchScopeEvidence(taskId, "", revision, group.map(c => c.evidence_id), signal);
    if (page.stale || page.revision !== revision || page.nextCursor) throw Error("原文版本不一致");
    for (const c of group) {
      const matching = page.items.filter(row => row.evidenceId === c.evidence_id);
      const row = matching[0];
      if (matching.length !== 1 || !row || !row.retrievable || row.sourceType !== "SUBTITLE"
        || row.revision !== revision || row.startMs !== c.start_ms || row.endMs !== c.end_ms
        || !row.normalizedText.trim()) throw Error("原文不完整");
      rows.push(row);
    }
  }
  return rows;
}
