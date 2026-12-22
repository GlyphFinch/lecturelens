<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { fetchScopeEvidence, MAX_SCOPE_SEGMENTS, type LearningScope } from "../../api/learningScope";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";
import { studyBetween, studyPassage, type PassageLine, type PracticeRequest } from "../../api/study";
import { formatMillisToClock } from "../../utils/time";
import type { EvidenceSeekContext } from "./evidenceSeekGuard";
import PracticePassageSearch from "./PracticePassageSearch.vue";
import type { ResultSubtitleSegment } from "../../types/result";
import { revealLessonItem } from "./lessonScroll";

type Line = Omit<PassageLine, "text"> & { text?: string; source_type?: string };
const props = defineProps<{
  taskId: string; revision: number; request?: PracticeRequest; scope?: LearningScope | null;
  disabled: boolean; stale: boolean; transcript?: ResultSubtitleSegment[]; goal?: string;
}>();
const ids = defineModel<string[]>({ required: true });
const emit = defineEmits<{
  seek: [milliseconds: number, context: EvidenceSeekContext]; stale: []; accessFailure: [];
}>();
const disclosure = ref<HTMLDetailsElement>();
const isSubtitle = computed(() => props.request?.origin === "subtitle");
const anchor = computed(() => props.request?.origin === "subtitle" ? props.request.anchorId : undefined);
const clock = (ms: number) => formatMillisToClock(ms).replace(/^00:/, "");
const proposed = new Set(props.request?.sources.map(source => source.evidence_id) ?? ids.value);
const chooseSubset = Boolean(props.request && !isSubtitle.value && proposed.size > MAX_SCOPE_SEGMENTS);
const unchanged = computed(() => ids.value.length === proposed.size && ids.value.every(id => proposed.has(id)));
const rows = ref(new Map<string, Line>(props.request?.sources.map(line => [line.evidence_id, line])));
const visible = computed(() => [...rows.value.values()].sort((a,b) => a.start_ms - b.start_ms || a.end_ms - b.end_ms));
const missing = computed(() => ids.value.filter(id => !rows.value.has(id)));
const pending = ref("");
const error = ref("");
const status = ref("");
const checked = ref(new Set<string>());
const inspected = ref(new Set<string>());
const between = ref(new Set<string>());
const found = ref(new Set<string>());
const searchPage = ref(false);
const selectedText = computed(() => ids.value.map(id => rows.value.get(id)?.text).join(" "));
const pageIds = ref<string[]>([]);
const gapKey = (left: Line, right: Line) => JSON.stringify([left.evidence_id, right.evidence_id]);
const gaps = computed(() => {
  const result = new Map<string, Line>();
  if (props.stale || props.scope?.kind !== "course" || props.scope.revision !== props.revision) return result;
  const speech = visible.value.filter(line => !line.source_type || line.source_type === "SUBTITLE");
  for (const [i, right] of speech.entries()) {
    const left = speech[i-1];
    // These clocks display whole seconds. Shorter breaks remain reachable
    // from the existing adjacent-cue action, without a zero-second warning.
    if (left && right.start_ms - left.end_ms >= 1000 && !inspected.value.has(gapKey(left, right))) {
      result.set(left.evidence_id, right);
    }
  }
  return result;
});
const canAddPage = computed(() => pageIds.value.some(id => !ids.value.includes(id)) &&
  new Set([...ids.value, ...pageIds.value]).size <= MAX_SCOPE_SEGMENTS);
const cursor = ref<string | null>("");
let generation = 0;
onBeforeUnmount(() => generation++);
watch([() => props.scope, () => props.stale, () => props.taskId, () => props.revision, () => props.transcript], () => {
  generation++;
  pending.value = status.value = error.value = "";
  checked.value.clear();
  inspected.value.clear();
  pageIds.value = [];
  searchPage.value = false;
  // A narrower shared selection must also remove any unselected suggestions.
  for (const id of rows.value.keys()) {
    if (!allowed(id) && !proposed.has(id) && !ids.value.includes(id)) rows.value.delete(id);
  }
});

function allowed(id: string) {
  return props.scope?.revision === props.revision
    && (props.scope.kind === "course" || props.scope.evidence_ids.includes(id));
}
// Only group citations already offered for this question. Silence is fine,
// but a missing cue, duplicate timestamp or different text breaks the run.
const runs = computed(() => {
  if (!chooseSubset || !props.transcript?.length || props.stale) return [];
  const byTime = new Map<string, Line | null>();
  for (const line of visible.value) {
    if (!proposed.has(line.evidence_id) || (line.source_type && line.source_type !== "SUBTITLE")) continue;
    const key = JSON.stringify([line.start_ms, line.end_ms]);
    byTime.set(key, byTime.has(key) ? null : line);
  }
  const times = props.transcript.map(row => JSON.stringify([row.startMillis, row.endMillis]));
  const unique = new Map<string, boolean>();
  for (const key of times) unique.set(key, !unique.has(key));
  const groups: Line[][] = [];
  let group: Line[] = [];
  for (const [index, row] of props.transcript.entries()) {
    const key = times[index]!;
    const line = unique.get(key) && byTime.get(key);
    if (!line || !allowed(line.evidence_id) || line.text !== row.sourceText.replace(/\s+/g, " ").trim()) {
      group = [];
      continue;
    }
    if (!group.length) groups.push(group);
    group.push(line);
  }
  return groups.filter(lines => lines.length > 1 && lines.length <= MAX_SCOPE_SEGMENTS).map(lines => {
    const keys = lines.map(line => line.evidence_id);
    const selected = keys.every(id => ids.value.includes(id));
    const selection = selected ? ids.value.filter(id => !keys.includes(id)) : [...new Set([...ids.value, ...keys])];
    return { start: lines[0]!, end: lines.at(-1)!, count: lines.length, selected, selection };
  });
});
function locked(line: Line) {
  return props.disabled || props.stale || line.evidence_id === anchor.value
    || (!ids.value.includes(line.evidence_id) && (!allowed(line.evidence_id) || ids.value.length >= MAX_SCOPE_SEGMENTS));
}
async function read(key: string, load: (current: number) => Promise<void>) {
  if (pending.value || props.disabled || props.stale) return;
  const current = ++generation;
  pending.value = key;
  pageIds.value = [];
  searchPage.value = false;
  status.value = error.value = "";
  try { await load(current); }
  catch (failure) {
    if (generation !== current) return;
    error.value = "暂时无法核对原文。已保留你的选择，请稍后再试。";
    if (mayHaveLostCourseAccess(failure)) emit("accessFailure");
    else if ((failure as { response?: { status?: number } })?.response?.status === 409) emit("stale");
  } finally {
    if (generation === current) pending.value = "";
  }
}

// Saved runs contain IDs only. Older gateways still return a paginated list.
// Never show an unselected row or a nearest-time substitute.
async function restore() {
  if (!missing.value.length || cursor.value === null) return;
  await read("saved", async current => {
    const page = cursor.value
      ? await fetchScopeEvidence(props.taskId, cursor.value, props.revision)
      : await fetchScopeEvidence(props.taskId, "", props.revision, missing.value);
    if (generation !== current) return;
    if (page.stale || page.revision !== props.revision) return emit("stale");
    for (const item of page.items) {
      if (item.revision !== page.revision || !item.retrievable || !missing.value.includes(item.evidenceId)) continue;
      rows.value.set(item.evidenceId, { evidence_id: item.evidenceId, start_ms: item.startMs,
        end_ms: item.endMs, text: item.normalizedText, source_type: item.sourceType });
    }
    cursor.value = page.nextCursor;
    if (cursor.value === null && missing.value.length) emit("stale");
  });
}

async function neighbors(line: Line) {
  if (!allowed(line.evidence_id)) return;
  await read(line.evidence_id, async current => {
    const result = await studyPassage(props.taskId, line.start_ms, line.end_ms);
    if (generation !== current) return;
    const matches = result.sources.filter(row => row.start_ms === line.start_ms && row.end_ms === line.end_ms);
    if (result.revision !== props.revision || matches.length !== 1 || matches[0]?.evidence_id !== line.evidence_id) {
      return emit("stale");
    }
    const additions = result.sources.filter(row => allowed(row.evidence_id) && !rows.value.has(row.evidence_id));
    for (const row of additions) rows.value.set(row.evidence_id, { ...row, source_type: "SUBTITLE" });
    checked.value.add(line.evidence_id);
    status.value = additions.length
      ? "可补充 " + additions.map(row => clock(row.start_ms)).join("、") + " 的原文，勾选后才会用于出题。"
      : "当前范围内没有更多相邻原文。";
    if (additions.length) {
      await nextTick();
      const first = Array.from(disclosure.value?.querySelectorAll<HTMLInputElement>("input") ?? [])
        .find(el => el.value === additions[0]?.evidence_id);
      if (generation === current) {
        first?.focus({ preventScroll: true });
        revealLessonItem(first?.closest<HTMLElement>(".source-line"), "nearest");
      }
    }
  });
}

// Timestamps from the local reader are lookup hints only. Resolve both ends
// and verify every cue against the same authorized revision before showing IDs.
async function inspectMatch(window: ResultSubtitleSegment[]) {
  if (!window.length || window.length > MAX_SCOPE_SEGMENTS || props.scope?.kind !== "course") return;
  await read("search", async current => {
    const resolve = async (item: ResultSubtitleSegment) => {
      const page = await studyPassage(props.taskId, item.startMillis, item.endMillis);
      const matches = page.sources.filter(row => row.start_ms === item.startMillis && row.end_ms === item.endMillis);
      return page.revision === props.revision && matches.length === 1 ? matches[0] : undefined;
    };
    const first = await resolve(window[0]!);
    if (generation !== current) return;
    if (!first) return emit("stale");
    const lines = [first];
    if (window.length > 1) {
      const last = await resolve(window.at(-1)!);
      if (generation !== current) return;
      if (!last || first.evidence_id === last.evidence_id) return emit("stale");
      const page = await studyBetween(props.taskId, props.revision, first.evidence_id, last.evidence_id);
      if (generation !== current) return;
      if (page.revision !== props.revision || page.left !== first.evidence_id || page.right !== last.evidence_id ||
          page.total !== window.length - 2 || page.sources.length !== page.total) return emit("stale");
      lines.push(...page.sources, last);
    }
    const keys = lines.map(row => row.evidence_id);
    if (new Set(keys).size !== keys.length || lines.some((row, i) =>
      !row.evidence_id || !allowed(row.evidence_id) || row.start_ms !== window[i]!.startMillis ||
      row.end_ms !== window[i]!.endMillis || !row.text.trim())) return emit("stale");
    for (const [i, row] of lines.entries()) {
      rows.value.set(row.evidence_id, { ...row, source_type: "SUBTITLE" });
      found.value.add(row.evidence_id);
      if (i) inspected.value.add(gapKey(lines[i-1]!, row));
    }
    pageIds.value = keys;
    searchPage.value = true;
    status.value = "已核对 " + keys.length + " 段原文。可逐段勾选。";
    await focusNotice(current);
  });
}

async function inspectGap(left: Line) {
  const right = gaps.value.get(left.evidence_id);
  if (!right) return;
  const key = gapKey(left, right);
  await read(key, async current => {
    const result = await studyBetween(props.taskId, props.revision, left.evidence_id, right.evidence_id);
    if (generation !== current) return;
    const additions = result.sources;
    if (result.revision !== props.revision || result.left !== left.evidence_id || result.right !== right.evidence_id ||
        !Number.isSafeInteger(result.total) || result.total < 0 ||
        additions.length !== Math.min(result.total, MAX_SCOPE_SEGMENTS) ||
        new Set(additions.map(row => row.evidence_id)).size !== additions.length ||
        additions.some((row, i) => !allowed(row.evidence_id) || rows.value.has(row.evidence_id) ||
          row.start_ms < (additions[i-1] ?? left).start_ms || row.start_ms > right.start_ms ||
          row.end_ms <= row.start_ms)) return emit("stale");
    let last = left;
    for (const row of additions) {
      rows.value.set(row.evidence_id, { ...row, source_type: "SUBTITLE" });
      inspected.value.add(gapKey(last, row));
      between.value.add(row.evidence_id);
      last = row;
    }
    if (result.total === additions.length) inspected.value.add(gapKey(last, right));
    pageIds.value = additions.map(row => row.evidence_id);
    status.value = !additions.length ? "这段时间没有其他可用字幕。" :
      `中间共 ${result.total} 段，已显示 ${additions.length} 段。勾选后才会用于出题。`;
    await focusNotice(current);
  });
}

async function focusNotice(current: number) {
  await nextTick();
  if (generation !== current) return;
  const notice = disclosure.value?.querySelector<HTMLElement>(".gap-notice");
  notice?.focus({ preventScroll: true });
  revealLessonItem(notice, searchPage.value ? "start" : "nearest");
}

function replacePage() {
  if (!searchPage.value || anchor.value || props.disabled || props.stale || !pageIds.value.every(allowed)) return;
  ids.value = [...pageIds.value];
  status.value = "已换用这组原文，可继续调整。";
  searchPage.value = false;
}

function addPage() {
  if (!canAddPage.value || props.disabled || props.stale || !pageIds.value.every(allowed)) return;
  ids.value = [...new Set([...ids.value, ...pageIds.value])];
  status.value = "已加入这组原文，可继续调整。";
  searchPage.value = false;
}

function finishSelection() {
  if (!disclosure.value) return;
  disclosure.value.open = false;
  const summary = disclosure.value.querySelector("summary");
  summary?.focus({ preventScroll: true });
  revealLessonItem(summary);
}

async function expand() {
  if (!disclosure.value) return;
  disclosure.value.open = true;
  disclosure.value.querySelector("summary")?.focus({ preventScroll: true });
  revealLessonItem(disclosure.value);
}
defineExpose({ expand });
</script>

<template>
  <details ref="disclosure" class="practice-sources" :open="isSubtitle || chooseSubset"
    @toggle="($event.target as HTMLDetailsElement).open && restore()">
    <summary>
      <span v-if="isSubtitle">所选字幕和前后文</span>
      <span v-else-if="chooseSubset">从 {{ proposed.size }} 段出处中选择 · 已选 {{ ids.length }} 段</span>
      <span v-else-if="request">仅用这 {{ ids.length }} 段原文出题</span>
      <span v-else-if="unchanged">仅用已保存的 {{ ids.length }} 段原文出题</span>
      <span v-else>已调整范围 · 选中 {{ ids.length }} 段原文</span>
      <span v-if="gaps.size && !chooseSubset" class="gap-label">时间不连续</span>
      <span class="edit-label">查看与调整</span>
    </summary>
    <fieldset class="passage">
      <legend v-if="chooseSubset">只勾选想练的内容，最多 {{ MAX_SCOPE_SEGMENTS }} 段。</legend>
      <legend v-else-if="isSubtitle || !request">仅用勾选的 {{ ids.length }} 段原文出题</legend>
      <legend v-else>不相关的原文可以取消勾选。</legend>
      <div v-if="runs.length" class="source-runs" role="group" aria-label="按相邻字幕选择">
        <button v-for="run in runs" type="button" :key="run.start.evidence_id"
          :aria-pressed="run.selected" :disabled="disabled || stale || Boolean(pending) || run.selection.length > MAX_SCOPE_SEGMENTS"
          @click="ids = run.selection">
          {{ run.selected ? '移除' : '加入' }} {{ clock(run.start.start_ms) }}–{{ clock(run.end.end_ms) }} · {{ run.count }} 段
        </button>
        <button v-if="ids.length" type="button" @click="finishSelection">选好了，返回目标</button>
      </div>
      <PracticePassageSearch v-if="scope?.kind === 'course' && scope.revision === revision && !stale && transcript?.length && !missing.length"
        :goal="goal ?? ''" :selected-text="selectedText" :transcript="transcript" :disabled="disabled || Boolean(pending)" @inspect="inspectMatch" />
      <p v-if="pending === 'search'" role="status">正在核对原文和课程版本…</p>
      <p v-if="ids.length >= MAX_SCOPE_SEGMENTS" role="status">一次最多选 {{ MAX_SCOPE_SEGMENTS }} 段。取消勾选后可替换。</p>
      <p v-if="status && !pageIds.length" class="gap-notice" role="status" tabindex="-1">{{ status }}</p>
      <template v-for="line in visible" :key="line.evidence_id">
        <div v-if="pageIds[0] === line.evidence_id" class="gap-notice" tabindex="-1">
          <span role="status">{{ status }}</span>
          <button v-if="searchPage && !anchor" type="button" :disabled="disabled || stale || Boolean(pending)" @click="replacePage">
            换用这 {{ pageIds.length }} 段
          </button>
          <button v-if="canAddPage" type="button" :disabled="disabled || stale || Boolean(pending)" @click="addPage">
            全选这 {{ pageIds.length }} 段
          </button>
          <button v-if="!searchPage" type="button" @click="finishSelection">收起原文，返回目标</button>
        </div>
        <div class="source-line" :class="{ selected: ids.includes(line.evidence_id) }">
          <label>
            <input v-model="ids" type="checkbox" :value="line.evidence_id" :disabled="locked(line)" />
            <span>
              <b>{{ clock(line.start_ms) }}</b>
              <strong v-if="line.evidence_id === anchor">所选字幕</strong>
              <strong v-else-if="found.has(line.evidence_id)">查找结果</strong>
              <strong v-else-if="between.has(line.evidence_id)">中间原文</strong>
              <strong v-else-if="!proposed.has(line.evidence_id)">相邻原文</strong>
              <span v-if="line.text" class="source-text">{{ line.text }}</span>
            </span>
          </label>
          <div class="line-actions">
            <button type="button" :disabled="stale || !allowed(line.evidence_id)"
              @click="$emit('seek', line.start_ms, { evidenceId: line.evidence_id, revision })">回看 {{ clock(line.start_ms) }}</button>
            <button v-if="(!line.source_type || line.source_type === 'SUBTITLE') && allowed(line.evidence_id)"
              type="button" :aria-label="'查看 ' + clock(line.start_ms) + ' 的相邻原文'"
              :disabled="disabled || stale || Boolean(pending) || checked.has(line.evidence_id)" @click="neighbors(line)">
              {{ pending === line.evidence_id ? '正在核对…' : checked.has(line.evidence_id) ? '已查看前后文' : '查看相邻原文' }}
            </button>
          </div>
        </div>
        <div v-if="gaps.has(line.evidence_id)" class="gap-row">
          <span>{{ clock(line.end_ms) }} – {{ clock(gaps.get(line.evidence_id)!.start_ms) }}</span>
          <button type="button" :disabled="disabled || stale || Boolean(pending)" @click="inspectGap(line)">
            {{ pending === gapKey(line, gaps.get(line.evidence_id)!) ? '正在核对…' : '查看中间的原文' }}
          </button>
        </div>
      </template>
      <button v-if="missing.length && cursor !== null" type="button" :disabled="disabled || stale || Boolean(pending)"
        @click="restore">{{ pending === 'saved' ? '正在读取…' : '继续加载所选原文（还有 ' + missing.length + ' 段）' }}</button>
      <p v-if="error" role="alert">{{ error }}</p>
    </fieldset>
  </details>
</template>

<style scoped>
.source-runs { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 8px; }
.source-runs button { background: var(--color-surface, white); padding: 4px 9px; border-radius: 8px; }
.source-runs button[aria-pressed=true] { box-shadow: inset 0 0 0 1px currentColor; }
.practice-sources { margin-block: 3px; }
.practice-sources summary { cursor: pointer; line-height: 1.8; padding-block: 5px; font-weight: 600; }
.edit-label { color: var(--color-brand); font-size: 13px; margin-left: 8px; white-space: nowrap; }
.practice-sources[open] .edit-label { display: none; }
.gap-label { display: inline-block; margin-inline: 6px; font-size: 13px; color: var(--color-ink-soft); }
.gap-row, .gap-notice { display: flex; gap: 4px 12px; flex-wrap: wrap; align-items: center;
  font-size: 13px; color: var(--color-ink-soft); margin-top: 8px; }
.gap-row { justify-content: center; font-variant-numeric: tabular-nums; }
.gap-notice { border-left: 3px solid var(--color-brand); padding: 6px 10px; line-height: 1.6; }
.passage { padding: 0; min-width: 0; margin: 0; border: none; }
.passage legend { padding: 0; font-size: 13px; color: var(--color-ink-soft); }
.source-line { background: var(--color-surface); margin-top: 8px; border: 1px solid var(--color-border); border-radius: var(--radius-sm); }
.source-line.selected { border-color: color-mix(in srgb, var(--color-brand) 35%, var(--color-border)); }
.source-line label { display: flex; cursor: pointer; align-items: flex-start; padding: 10px 10px 2px; gap: 9px; }
.source-line input { flex: none; height: 17px; width: 17px; margin: 3px 0 0; accent-color: var(--color-brand); }
.source-line b { font-variant-numeric: tabular-nums; color: var(--color-brand); }
.source-line strong { margin-left: 8px; font-weight: 550; font-size: 13px; }
.source-text { display: block; overflow-wrap: anywhere; margin-block: 3px; line-height: 1.55; }
.line-actions { display: flex; gap: 4px 12px; flex-wrap: wrap; margin: 0 8px 1px 36px; }
button { background: none; border: 0; padding: 4px 0; color: var(--color-brand); font: inherit; font-size: 13px; min-height: 32px; cursor: pointer; }
button:disabled { color: var(--color-ink-soft); cursor: default; }
button:enabled:hover { text-decoration: underline; }
@media (max-width: 1024px) {
  button, summary { min-height: 44px; }
  .line-actions { margin-left: 12px; gap: 0 16px; }
}
</style>
