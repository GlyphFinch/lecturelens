<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import type { TutorTurn } from "../../api/tutor";
import { formatMillisToClock } from "../../utils/time";
import TutorProse from "./TutorProse.vue";
import { revealLessonItem } from "./lessonScroll";

const props = defineProps<{ turn: TutorTurn; readPlayback?: () => number | undefined }>();
const emit = defineEmits<{ collapse: [start: number, end: number] }>();
const normalize = (text: string) => text.normalize("NFKC").toLowerCase().replace(/[`\s]/g, "");

const sections = computed(() => {
  const text = props.turn.answer ?? "";
  if (!props.turn.lesson_map) return [];
  // Only the publisher can insert these links. A heading in a code
  // sample or learner quote is never a new navigation target.
  const headings = [...text.matchAll(/(?:^|(?<=\[[0-9a-f]{64}\]\n\n))##[ \t]+([^\n]+)\n/g)];
  if (headings.length < 2 || headings[0]?.index !== 0) return [];
  const byId = new Map(props.turn.citations.map(c => [c.evidence_id, c]));
  const seen = new Map<string, number>();
  const result = [];
  for (const [i, match] of headings.entries()) {
    const start = match.index + match[0].length;
    const end = headings[i + 1]?.index ?? text.length;
    const body = text.slice(start, end).trimEnd();
    // Show the first verified source time. A model-written timestamp
    // never drives playback, even when it appears in a section title.
    const mentions = Array.from(body.matchAll(/\[([0-9a-f]{64})\]/g), m => m[1]!);
    const addresses = new Set(mentions);
    // Include collapsed topics in the numbering. Searching and opening
    // sections in a different order must not change which phrase is marked.
    const quoteOffsets = new Map<string, number>();
    for (const id of mentions) {
      if (!byId.get(id)?.quote_groups) continue;
      const offset = seen.get(id) ?? 0;
      if (!quoteOffsets.has(id)) quoteOffsets.set(id, offset);
      seen.set(id, offset + 1);
    }
    const sources = [...addresses].flatMap(id => byId.get(id) ?? []);
    const source = sources[0];
    if (!source || sources.length !== addresses.size || !match[1]?.trim()) return [];
    const heading = match[1].trim();
    const entry = props.turn.sections?.[i];
    result.push({ start, end, text: body, heading, sources, quoteOffsets,
      searchable: normalize(heading + "\n" + body.replace(/\[[0-9a-f]{64}\]/g, "")),
      sectionId: entry?.heading === heading ? entry.section_id : undefined,
      speech: sources.filter(row => row.source_type === "SUBTITLE"),
      time: formatMillisToClock(source.start_ms).replace(/^00:/, "") });
  }
  return result;
});
const reading = ref<HTMLElement>();
const query = ref("");
const needle = computed(() => normalize(query.value));
const matches = computed(() => sections.value.flatMap((s, i) => s.searchable.includes(needle.value) ? [i] : []));
const visible = computed(() => new Set(matches.value));
const browsing = ref(new Set([0]));
const filtering = ref(new Set<number>());
const opened = computed(() => needle.value ? filtering.value : browsing.value);
const expanded = computed(() => matches.value.every(i => opened.value.has(i)));
const visited = ref(new Set([0]));
const location = ref<{ index: number; time: string }>();
watch(needle, () => {
  filtering.value = new Set();
  location.value = undefined;
  emit("collapse", 0, props.turn.answer?.length ?? 0);
}, { flush: "sync" });
function expandAll() {
  const collapse = expanded.value;
  for (const i of matches.value) {
    if (collapse) opened.value.delete(i);
    else opened.value.add(i);
  }
}
async function jump(index?: number) {
  if (index === undefined) return;
  opened.value.add(index);
  await nextTick();
  const target = reading.value?.querySelectorAll<HTMLElement>(".topic > summary")[index];
  target?.focus({ preventScroll: true });
  revealLessonItem(target);
}
function enter(event: KeyboardEvent) {
  if (event.isComposing) return;
  event.preventDefault();
  void jump(matches.value[0]);
}
function locate() {
  const at = props.readPlayback?.();
  if (at == null) return;
  // Use individual cited intervals. A topic can cite two ends of a
  // lecture without covering the hour between them.
  let distance = Infinity;
  let closest;
  for (const [index, section] of sections.value.entries()) {
    for (const row of section.sources) {
      const gap = Math.max(row.start_ms - at, at - row.end_ms, 0);
      if (gap < distance) {
        distance = gap;
        closest = { index, time: formatMillisToClock(row.start_ms).replace(/^00:/, "") };
      }
    }
  }
  if (!closest) return;
  query.value = "";
  location.value = closest;
  void jump(closest.index);
}
function toggle(index: number, event: Event) {
  const section = sections.value[index];
  if (!section) return;
  if ((event.currentTarget as HTMLDetailsElement).open) {
    opened.value.add(index);
    visited.value.add(index);
  }
  else {
    if (location.value?.index === index) location.value = undefined;
    opened.value.delete(index);
    emit("collapse", section.start, section.end);
  }
}
</script>

<template>
  <slot v-if="!sections.length" :text="turn.answer ?? ''" :start="0" :quote-offsets="undefined" />
  <section v-else ref="reading" class="reading" aria-label="整课学习路线">
    <header>
      <h4 aria-live="polite">课程主线 · {{ needle ? matches.length + " / " : "" }}{{ sections.length }} 个主题</h4>
      <button v-if="matches.length" type="button" @click="expandAll">
        {{ expanded ? "全部收起" : "全部展开" }}
      </button>
    </header>
    <div class="find">
      <input type="search" v-model="query" aria-label="查找本条回答中的主题或正文" placeholder="查找主题或正文"
        @keydown.enter="enter" />
      <button v-if="query" type="button" @click="query = ''">清空</button>
      <button v-else-if="readPlayback" type="button" @click="locate">定位播放处</button>
    </div>
    <p v-if="!matches.length" role="status">这条回答中没有匹配的主题。试试更短的词，或在下方直接提问。</p>
    <details v-for="(section, i) in sections" :key="section.start" v-show="visible.has(i)"
      class="topic" :open="opened.has(i)" @toggle="toggle(i, $event)">
      <summary>
        <time>{{ section.time }}</time>
        <span><TutorProse :text="section.heading" /></span>
      </summary>
      <p v-if="location?.index === i" role="status">离刚才播放位置最近的出处在 {{ location.time }}</p>
      <!-- Mount the richer content on first open. Keep it across searches
           so an in-progress reflection survives filtering. -->
      <template v-if="opened.has(i) || visited.has(i)">
        <div class="reading-body"><slot :text="section.text" :start="section.start" :quote-offsets="section.quoteOffsets" /></div>
        <slot v-if="section.speech.length || section.sectionId" name="actions" :heading="section.heading"
          :speech="section.speech" :section-id="section.sectionId" />
      </template>
    </details>
  </section>
</template>

<style scoped>
.reading { white-space: normal; min-width: 0; }
header, summary { display: flex; align-items: center; gap: 10px; }
header { justify-content: space-between; padding-bottom: 5px; }
h4 { font-size: 13px; color: var(--color-ink-soft); margin: 0; font-weight: 550; }
button { padding: 5px 8px; background: transparent; border: none; cursor: pointer; color: var(--color-brand-strong); font-size: 13px; font-weight: 600; min-height: 36px; }
.find { display: flex; align-items: center; gap: 6px; margin-bottom: 12px; }
.find input { flex: 1; min-width: 0; font: inherit; font-size: 16px; background: white; color: inherit;
  border: 1px solid var(--color-border); padding: 7px 10px; border-radius: 9px; }
.find button { flex: none; }
p { margin: 0 0 12px; color: var(--color-ink-soft); font-size: 13px; }
.topic { border-block-start: 1px solid var(--color-border); }
summary { list-style: none; padding-block: 13px; font-size: 15px; line-height: 1.55; font-weight: 650; cursor: pointer; scroll-margin-block: var(--lesson-sticky-height, 0px) var(--source-bottom, 10px); }
summary::-webkit-details-marker { display: none; }
summary:hover, .topic[open] > summary { color: var(--color-brand-strong); }
summary::after { content: ""; width: 7px; height: 7px; border-right: 1.6px solid; border-bottom: 1.6px solid; margin: 0 6px 4px auto; transform: rotate(45deg); flex: none; }
.topic[open] > summary::after { transform: rotate(225deg); margin-bottom: -4px; }
time { font-variant-numeric: tabular-nums; font-size: 12px; color: var(--color-brand-strong); font-weight: 650; white-space: nowrap; }
.reading-body { white-space: pre-wrap; padding-block: 0 16px; }
</style>
