<script setup lang="ts">
import { computed } from "vue";
import type { Citation } from "../../api/study";
import { formatMillisToClock, frameClock } from "../../utils/time";
import TutorProse from "./TutorProse.vue";
import LessonMath from "./LessonMath.vue";
import LessonCode from "./LessonCode.vue";
import LessonTable from "./LessonTable.vue";
import { readTable, type ReadingTable } from "./lessonTable";

const props = defineProps<{ text: string; citations?: Citation[]; quoteOffsets?: Map<string, number>; compact?: boolean }>();

type Part = { kind: "text"; text: string } | { kind: "math"; text: string; display: boolean }
  | { kind: "code"; text: string; language: string }
  | { kind: "table"; table: ReadingTable; raw: string }
  | { kind: "source"; citation: Citation; series: Citation[]; point: number; occurrence: number };

// Keep code and equations atomic. A bracket in a formula or array subscript
// cannot trigger navigation; only an exact, verified source outside code can.
const parts = computed(() => {
  const byId = new Map(props.citations?.map(c => [c.evidence_id, c]));
  const positions = new Map(props.quoteOffsets);
  const occurrences = new Map<string, number>();
  const result: Part[] = [];
  const tokens = /```([^\n`]*)\n([\s\S]*?)```|`[^`\n]+`|\\\[([\s\S]*?)\\\]|\\\(([^\n]*?)\\\)|\$\$([\s\S]*?)\$\$|(?<!\\)\$([^$\n]+?)\$|\[([A-Za-z0-9-]+)\]|^([ \t]*\|)/gm;
  let at = 0;
  let match;
  while ((match = tokens.exec(props.text)) !== null) {
    const [raw, language, code, block, inline, dollars, short, id, pipe] = match;
    if (pipe) {
      if (props.compact) continue;
      const table = readTable(props.text, match.index, key => byId.has(key));
      if (!table) continue;
      if (at < match.index) result.push({ kind: "text", text: props.text.slice(at, match.index) });
      result.push({ kind: "table", table, raw: props.text.slice(match.index, table.end) });
      at = tokens.lastIndex = table.end;
      continue;
    }
    let citation = id && byId.get(id);
    if (id && !citation) continue;
    if (citation && citation.quote_groups) {
      const key = citation.evidence_id;
      const index = positions.get(key) ?? 0;
      positions.set(key, index + 1);
      const group = citation.quote_groups[index] ?? [];
      const quotes = citation.quotes ?? [];
      // Missing metadata must never borrow the highlighted words of another point.
      citation = { ...citation, quotes: group.flatMap(i => quotes[i] ?? []) };
    }
    if (at < match.index) result.push({ kind: "text", text: props.text.slice(at, match.index) });
    if (citation) {
      // Group only touching speech at the same point in the answer. Repeated
      // examples, gaps and frames must keep their independent replay buttons.
      const last = result.at(-1);
      if (last?.kind === "source" && last.citation.source_type === "SUBTITLE"
          && citation.source_type === "SUBTITLE" && citation.start_ms === last.series.at(-1)?.end_ms
          && citation.end_ms > citation.start_ms) {
        last.series.push(citation);
      } else {
        // A different sentence may point back to the same instant. A screen
        // reader should still distinguish each preview and its replay control.
        const key = citation.source_type === "FRAME" ? "frame-" + frameClock(citation.start_ms)
          : formatMillisToClock(citation.start_ms);
        const occurrence = (occurrences.get(key) ?? props.quoteOffsets?.get(citation.evidence_id) ?? 0) + 1;
        occurrences.set(key, occurrence);
        result.push({ kind: "source", citation, series: [citation], occurrence,
          point: last?.kind === "source" ? last.point : match.index });
      }
    }
    else if (code !== undefined) result.push({ kind: "code", language: language.trim(), text: code.replace(/\n$/, "") });
    else if (raw.startsWith("`")) result.push({ kind: "text", text: raw });
    else result.push({ kind: "math", text: block ?? inline ?? dollars ?? short, display: block != null || dollars != null });
    at = match.index + raw.length;
  }
  if (at < props.text.length) result.push({ kind: "text", text: props.text.slice(at) });
  // Block margins supply the paragraph break. In a pre-wrapped answer the
  // Markdown separators would add empty lines on both sides of every block.
  for (const [i, part] of result.entries()) {
    if (part.kind !== "text") continue;
    const previous = result[i - 1]?.kind, next = result[i + 1]?.kind;
    if (previous === "code" || previous === "table") part.text = part.text.replace(/^(?:[ \t]*\r?\n)+/, "");
    if (next === "code" || next === "table") part.text = part.text.replace(/(?:\r?\n[ \t]*)+$/, "");
  }
  return result;
});
// A teaching point can cite disjoint speech alongside a frame. Only the
// verified, rendered speech links may enter a practice selection.
const speechByPoint = computed(() => {
  const groups = new Map<number, Set<string>>();
  for (const part of parts.value) {
    if (part.kind !== "source" || part.citation.source_type !== "SUBTITLE") continue;
    const ids = groups.get(part.point) ?? new Set<string>();
    for (const line of part.series) ids.add(line.evidence_id);
    groups.set(part.point, ids);
  }
  return new Map([...groups].map(([point, ids]) => [point, [...ids]]));
});
</script>

<template>
  <template v-for="(part, i) of parts" :key="i">
    <template v-if="part.kind === 'source'">
      <slot name="source" :citation="part.citation" :series="part.series" :point="part.point" :occurrence="part.occurrence" />
      <slot v-if="parts[i + 1]?.kind !== 'source'" name="preview" :point="part.point"
        :speech-ids="speechByPoint.get(part.point) ?? []" />
    </template>
    <LessonTable v-else-if="part.kind === 'table'" :key="part.raw" :table="part.table" v-slot="{ value }">
      <LessonAnswer :text="value" compact />
    </LessonTable>
    <code v-else-if="compact && part.kind === 'code'" class="excerpt">{{ part.text }}</code>
    <LessonCode v-else-if="part.kind === 'code'" :key="part.text" :text="part.text" :language="part.language" />
    <LessonMath v-else-if="part.kind === 'math'" :source="part.text" :display="part.display" />
    <TutorProse v-else :text="part.text" />
  </template>
</template>

<style scoped>
.excerpt { display: block; white-space: pre-wrap; font-size: .92em; }
</style>
