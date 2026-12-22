<script setup lang="ts">
import { fragments } from "./sourceFragments";
import { revealLessonItem } from "./lessonScroll";
import { computed, inject, ref, watch } from "vue";
import { beginSourceReplay, listenToSource } from "./evidenceSeekGuard";
import { continuousSpeech, readSpeech } from "./speechSequence";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import { getEvidenceIndexStatus } from "../../api/qa";
import { fetchScopeEvidence, type ScopeEvidence } from "../../api/learningScope";
import { fetchTutorFrame } from "../../api/tutorFrame";
import type { Citation } from "../../api/study";
import type { TutorTurn } from "../../api/tutor";
import FrameTranscript from "./FrameTranscript.vue";
import SelectedArea from "./SelectedArea.vue";
import type { SavedNoteSource } from "./courseNotes";
import { formatMillisToClock, frameClock } from "../../utils/time";

const props = defineProps<{ taskId: string; citation: Citation | SavedNoteSource; series?: Citation[]; revision: number;
  autoReplay?: boolean | "listen"; canNote?: boolean; canBrowse?: boolean; dismissible?: boolean; speech?: TutorTurn["aligned_speech"] }>();
const emit = defineEmits<{ replay: []; note: []; accessFailure: []; select: [citation: Citation]; close: [];
  browse: [original: Pick<ScopeEvidence, "startMs" | "endMs" | "normalizedText">]; listen: [source: Citation] }>();
const image = ref<string>();
const region = computed(() => "region" in props.citation ? props.citation.region : undefined);
const zoom = ref<HTMLDialogElement>();
const original = ref<ScopeEvidence>();
const translated = ref<ScopeEvidence>();
const loading = ref(true);
const source = ref<HTMLElement>();
const readingSeries = ref(false);
const sequence = ref<ScopeEvidence[]>();
const canJoin = computed(() => props.series && !props.autoReplay && continuousSpeech(props.series)
  && props.series.some(c => c.evidence_id === props.citation.evidence_id));
watch([() => props.series, () => props.taskId, () => props.revision, () => props.autoReplay], () => {
  readingSeries.value = false;
});
function selectCue(item: Citation) {
  readingSeries.value = false;
  if (item.evidence_id !== props.citation.evidence_id) emit("select", item);
}
const startReplay = inject(beginSourceReplay, () => () => true);
const player = inject(listenToSource, undefined);
function listen() {
  const rows = sequence.value;
  if (rows && player?.available()) {
    const first = rows[0]!;
    player.play(props.taskId, first.startMs, {
      evidenceId: first.evidenceId, revision: first.revision, listenUntilMs: rows.at(-1)!.endMs,
      speechCutsMs: rows.slice(1).map(row => row.startMs),
    });
    return;
  }
  const row = original.value;
  if (!player?.available() || row?.sourceType !== "SUBTITLE" || !canReplay.value) return;
  player.play(props.taskId, row.startMs, {
    evidenceId: row.evidenceId, revision: row.revision, listenUntilMs: row.endMs,
  });
}
function revealOriginal(event: Event) {
  const details = event.currentTarget as HTMLDetailsElement;
  if (details.open && details.contains(document.activeElement)) revealLessonItem(source.value, "nearest");
}
// A later response must not move someone who has already left the citation.
watch(loading, pending => {
  const card = source.value;
  if (!pending && (card?.querySelector("nav button:focus")
    || card?.closest(".answer, .note-source, .source-links")?.querySelector(".citation[aria-expanded=true]:focus")))
    revealLessonItem(card, "nearest");
}, { flush: "post" });
const failed = ref(false);
const stale = ref(false);
const canReplay = computed(() => image.value || (original.value && original.value.startMs >= 0 && original.value.endMs > original.value.startMs));
const clock = (value: number) => image.value ? frameClock(value) : formatMillisToClock(value).replace(/^00:/, "");
const passage = computed(() => {
  if (!sequence.value) return fragments(original.value?.normalizedText ?? "",
    "quotes" in props.citation ? props.citation.quotes : undefined);
  return sequence.value.flatMap((row, i) => {
    const parts = fragments(row.normalizedText, props.series?.[i]?.quotes);
    if (i) parts.unshift({ value: " ", cited: false });
    return parts;
  });
});

watch([() => props.taskId, () => props.revision, () => props.citation.evidence_id, () => props.citation.start_ms,
  () => "kind" in props.citation ? null : props.citation.end_ms, () => "kind" in props.citation ? null : props.citation.source_type,
  () => props.autoReplay, readingSeries] as const, async ([id, revision, evidenceId, start, end, type], _before, onCleanup) => {
  let current = true;
  const shouldReplay = props.autoReplay ? startReplay() : undefined;
  const controller = new AbortController();
  let frameUrl: string | undefined;
  onCleanup(() => {
    current = false;
    controller.abort();
    if (frameUrl) URL.revokeObjectURL(frameUrl);
  });
  image.value = undefined;
  loading.value = true;
  failed.value = false;
  stale.value = false;
  original.value = undefined;
  translated.value = undefined;
  sequence.value = undefined;
  try {
    if (readingSeries.value && props.series) {
      const rows = await readSpeech(id, revision, props.series, controller.signal);
      if (!current) return;
      const latest = await getEvidenceIndexStatus(id);
      if (!current) return;
      if (latest.revision !== revision) throw Error("课程版本已更新");
      sequence.value = rows;
      return;
    }
    if (type === "FRAME") {
      const blob = await fetchTutorFrame(id, evidenceId, revision, start, controller.signal);
      if (!current) return;
      frameUrl = URL.createObjectURL(blob);
      // Know the aspect ratio before revealing the card. A late image layout
      // can otherwise move all of its controls under the sticky composer.
      const preview = new Image();
      preview.src = frameUrl;
      await preview.decode();
      if (current) image.value = frameUrl;
      return;
    }
    let cursor = "";
    const visited = new Set<string>();
    const matching = new Map<string, ScopeEvidence>();
    // A current gateway resolves a citation and its unique translation in one
    // read. Older servers page by hash and can return either language first.
    do {
      if (visited.has(cursor)) throw Error("重复的课程出处分页");
      visited.add(cursor);
      const page = cursor ? await fetchScopeEvidence(id, cursor, revision)
        : await fetchScopeEvidence(id, "", revision, [evidenceId]);
      if (!current) return;
      if (page.stale || page.revision !== revision) {
        stale.value = true;
        throw Error("课程版本已更新");
      }
      for (const item of page.items) {
        if (item.revision === revision && item.retrievable && item.normalizedText.trim()
          && item.startMs === start && (end === null || item.endMs === end)) {
          matching.set(item.evidenceId, item);
        }
      }
      if (props.autoReplay && matching.has(evidenceId)) break;
      cursor = page.nextCursor ?? "";
    } while (cursor);
    const found = matching.get(evidenceId);
    if (!found || (type !== null && found.sourceType !== type)) throw Error("课程出处缺失");
    const latest = await getEvidenceIndexStatus(id);
    if (!current) return;
    if (latest.revision !== revision) {
      stale.value = true;
      throw Error("课程版本已更新");
    }
    original.value = found;
    if (found.sourceType === "SUBTITLE" || found.sourceType === "SUBTITLE_TRANSLATION") {
      const rows = [...matching.values()].filter(row => row.endMs === found.endMs);
      const originals = rows.filter(row => row.sourceType === "SUBTITLE");
      const translations = rows.filter(row => row.sourceType === "SUBTITLE_TRANSLATION");
      if (originals.length === 1 && translations.length === 1) {
        original.value = originals[0];
        translated.value = translations[0];
      }
    }
  } catch (error) {
    if (!current) return;
    failed.value = true;
    if (mayHaveLostCourseAccess(error)) emit("accessFailure");
  } finally {
    if (current) {
      loading.value = false;
      if (canReplay.value && shouldReplay?.()) {
        if (props.autoReplay !== "listen") emit("replay");
        else if (original.value?.sourceType === "SUBTITLE" && original.value.evidenceId === evidenceId) {
          const row = original.value;
          emit("listen", { source_type: "SUBTITLE", evidence_id: row.evidenceId,
            start_ms: row.startMs, end_ms: row.endMs, text: row.normalizedText });
        }
      }
    }
  }
}, { immediate: true });
</script>

<template>
  <section ref="source" class="course-source" aria-label="课程出处" :aria-busy="loading"
    @keydown.esc="dismissible && !zoom?.open && emit('close')">
    <button v-if="dismissible" class="dismiss" type="button" aria-label="收起出处，返回回答" @click="emit('close')">收起出处</button>
    <nav v-if="series && series.length > 1" aria-label="连续原文">
      <span v-if="!canJoin">逐段核对</span>
      <button v-for="item in series" :key="item.evidence_id" type="button"
        :aria-pressed="!readingSeries && item.evidence_id === citation.evidence_id"
        @click="selectCue(item)">{{ clock(item.start_ms) }}</button>
      <button v-if="canJoin" type="button" :aria-pressed="readingSeries" @click="readingSeries = true">连起来读</button>
    </nav>
    <p v-if="loading" role="status">正在核对课程出处…</p>
    <template v-else>
      <header v-if="sequence">
        <button v-if="player?.available()" type="button" @click="listen">连听这 {{ sequence.length }} 段</button>
        <h4 v-else>连续原文</h4>
        <time>{{ clock(sequence[0]!.startMs) }}–{{ clock(sequence.at(-1)!.endMs) }}</time>
      </header>
      <header v-else><h4>{{ image ? "课程画面" : "课程出处" }}</h4><time>{{ clock(citation.start_ms) }}<template v-if="original && canReplay">–{{ clock(original.endMs) }}</template></time></header>
      <p v-if="failed" role="status">{{ stale && 'kind' in citation ? '课程已更新，旧出处暂不能定位。你的笔记已保留。' : '出处暂不可用，请重新打开课程。' }}</p>
      <template v-else-if="image">
        <template v-if="region">
          <p>本次提问的选区</p>
          <SelectedArea :src="image" :region="region" :label="clock(citation.start_ms) + ' 提问选区'" />
        </template>
        <img v-else class="course-source__frame" :src="image" :alt="`视频 ${clock(citation.start_ms)} 的课程画面`" />
        <div class="course-source__actions">
          <button type="button" @click="emit('replay')">回看 {{ clock(citation.start_ms) }}</button>
          <button type="button" @click="zoom?.showModal()">{{ region ? "查看选区与原图" : "放大画面" }}</button>
        </div>
        <FrameTranscript v-if="speech?.length" :at="citation.start_ms" :speech="speech"
          :task-id="taskId" :revision="revision" @replay="emit('listen', $event)" @access-failure="emit('accessFailure')" />
        <dialog ref="zoom" aria-label="放大课程画面" @click.self="zoom?.close()">
          <button type="button" @click="zoom?.close()">关闭</button>
          <template v-if="region">
            <p>模型看到的选区</p>
            <SelectedArea :src="image" :region="region" :label="clock(citation.start_ms) + ' 提问选区'" />
            <p>同一时刻的完整画面</p>
          </template>
          <img :src="image" :alt="`视频 ${clock(citation.start_ms)} 的课程画面`" />
        </dialog>
      </template>
      <template v-else-if="sequence || original">
        <p v-if="translated" class="course-source__excerpt">{{ translated.normalizedText }}</p>
        <p v-else class="course-source__excerpt"><template v-for="(part, i) in passage" :key="i"><mark v-if="part.cited">{{ part.value }}</mark><template v-else>{{ part.value }}</template></template></p>
        <details v-if="translated" @toggle="revealOriginal">
          <summary>核对原文</summary>
          <blockquote><template v-for="(part, i) in passage" :key="i"><mark v-if="part.cited">{{ part.value }}</mark><template v-else>{{ part.value }}</template></template></blockquote>
        </details>
        <div v-if="original" class="course-source__actions">
          <button v-if="canReplay" type="button" @click="emit('replay')">回看 {{ clock(original.startMs) }}</button>
          <button v-if="player?.available() && canReplay && original.sourceType === 'SUBTITLE'" type="button"
            @click="listen">听这段原声</button>
          <button v-if="canBrowse && canReplay && original.sourceType === 'SUBTITLE'" type="button" aria-haspopup="dialog"
            @click="emit('browse', { startMs: original.startMs, endMs: original.endMs, normalizedText: original.normalizedText })">看这段画面</button>
          <button v-if="canNote && canReplay" type="button" @click="emit('note')">用这段自测</button>
        </div>
      </template>
    </template>
  </section>
</template>

<style scoped>
.course-source__frame { display: block; width: 100%; height: auto; border-radius: 7px; }
.selected-area { max-height: 42dvh; background: #10182a; border-radius: 7px; }
dialog .selected-area { width: min(86vw, 1080px); }
nav { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 13px; }
nav span { margin-right: 4px; color: var(--color-ink-soft); }
nav button { min-height: 34px; padding: 4px 7px; font-variant-numeric: tabular-nums; }
nav button[aria-pressed=true] { color: white; background: var(--color-brand); border-color: var(--color-brand); }
dialog { max-width: 94vw; max-height: 92dvh; padding: 10px; background: var(--color-surface); border: none; border-radius: 12px; }
dialog img { display: block; max-width: 90vw; max-height: 80dvh; margin-top: 8px; }
dialog::backdrop { background: rgb(13 24 49 / .75); }
.course-source { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; margin-top: 4px; padding: 13px; border: 1px solid #cdddff; border-inline-start: 3px solid var(--color-brand); border-radius: 12px; background: #f4f8ff; font-size: 14px; overflow-wrap: anywhere; white-space: normal; }
.course-source .dismiss { justify-self: end; color: var(--color-ink-soft); font-size: 13px; border: 0; padding: 4px; background: transparent; min-height: 32px; }
header, .course-source__actions { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
h4, p { margin: 0; }
time { color: var(--color-brand); font-weight: 650; font-variant-numeric: tabular-nums; }
.course-source__excerpt { line-height: 1.65; }
mark { color: inherit; background: #ffebae; border-radius: 3px; }
summary { cursor: pointer; color: var(--color-brand-strong); line-height: 1.6; min-height: 26px; }
blockquote { margin: 7px 0 0; padding: 0 0 0 10px; border-inline-start: 2px solid var(--color-border-strong); line-height: 1.55; }
.course-source__actions { justify-content: flex-start; }
button { color: var(--color-brand); border: 1px solid var(--color-border-strong); background: var(--color-surface); padding: 6px 10px; border-radius: 7px; min-height: 40px; cursor: pointer; font: inherit; font-weight: 650; }
button:hover { border-color: currentColor; }
@media (max-width: 1024px) {
  .course-source { scroll-margin-block: var(--lesson-sticky-height) var(--source-bottom, 12px); margin-top: 0; padding: 12px; }
  summary { min-height: 36px; padding-block: 7px; }
}
@media (max-height: 670px) { .course-source { scroll-margin-bottom: 12px; } }
</style>
