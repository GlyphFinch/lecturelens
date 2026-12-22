import type { ResultSubtitleSegment, ResultTranslationSegment, TaskResultResponse } from "../types/result";
import { createTimeIndex, isValidTimeRange } from "./timeIndex";
import type { SubtitleCue } from "./vtt";

export type ReadingLanguage = "original" | "zh" | "both";
// Two short lines at phone width. A full-width glyph takes about two Latin spaces.
const lineWidth = 36;
const words = new Intl.Segmenter(undefined, { granularity: "word" });

function measure(text: string) {
  const tokens: { text: string; end: number }[] = [];
  let width = 0;
  for (const { segment } of words.segment(text)) {
    for (const char of segment) width += char.codePointAt(0)! > 255 ? 2 : 1;
    tokens.push({ text: segment, end: width });
  }
  return { tokens, width };
}

// These display pages never replace the source interval used for evidence or seeking.
export function captionPages(start: number, end: number, lines: string[]): SubtitleCue[] {
  if (!isValidTimeRange(start, end)) return [];
  const tracks = lines.filter(Boolean).map(measure);
  if (!tracks.length) return [];
  const pages = Math.ceil(Math.max(...tracks.map(t => t.width)) / (lineWidth * (tracks.length === 1 ? 2 : 1)));
  const parts = tracks.map(({ tokens, width }) => {
    let cursor = 0;
    return Array.from({ length: pages }, (_, i) => {
      const first = cursor;
      const target = width * (i + 1) / pages;
      while (cursor < tokens.length && (cursor === first || tokens[cursor]!.end <= target)) cursor++;
      return tokens.slice(first, cursor).map(t => t.text).join("").trim();
    });
  });
  const at = (i: number) => i === pages ? end : start + (end - start) * i / pages;
  return Array.from({ length: pages }, (_, i) => ({
    start: at(i), end: at(i + 1), text: parts.map(track => track[i]).filter(Boolean).join("\n"),
  })).filter(cue => cue.text);
}

// Index and paginate only on demand. A long course can have thousands of
// subtitles, but the player needs word boundaries for just the active one.
export function courseCaptions(result: TaskResultResponse | null, language: ReadingLanguage) {
  if (!result?.subtitles.some(row => isValidTimeRange(row.startMillis, row.endMillis) && row.sourceText.trim())) return;
  const { subtitles, translations } = result;
  let lookup: ((seconds: number) => ResultSubtitleSegment | null) | undefined;
  let translated: Map<number, ResultTranslationSegment> | undefined;
  let previous: ResultSubtitleSegment | undefined;
  let pages: SubtitleCue[] = [];
  return (seconds: number) => {
    lookup ??= createTimeIndex(subtitles, row => row.startMillis / 1000, row => row.endMillis / 1000);
    const row = lookup(seconds);
    if (!row) return "";
    if (row !== previous) {
      if (language !== "original") translated ??= new Map(translations.map(t => [t.segmentIndex, t]));
      const tr = translated?.get(row.segmentIndex);
      const zh = tr?.startMillis === row.startMillis && tr.endMillis === row.endMillis && tr.translatedText.trim();
      const source = row.sourceText.trim();
      const lines = !zh ? [source] : language === "both" && source !== zh ? [zh, source] : [zh];
      pages = captionPages(row.startMillis / 1000, row.endMillis / 1000, lines);
      previous = row;
    }
    return pages.find(page => page.start <= seconds && seconds < page.end)?.text ?? "";
  };
}
