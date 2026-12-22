<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { Delete, Download, EditPen } from "@element-plus/icons-vue";
import { formatMillisToClock } from "../../utils/time";
import { randomUuid } from "../../utils/randomUuid";
import { lessonKey, readLesson, writeLesson } from "./lessonSession";
import { revealLessonItem } from "./lessonScroll";
import { courseNotesKey, courseNotesText, hasChanged, NoteConflict, parseNoteDraft, readCourseNotes, updateCourseNotes,
  type CourseNote, type NoteAnchor } from "./courseNotes";
import CourseSourceChip from "./CourseSourceChip.vue";
import CourseSourceCard from "./CourseSourceCard.vue";

const props = withDefaults(defineProps<{ userId: number; taskId: string; courseTitle?: string; startInReview?: boolean; playbackMs?: number;
  citation?: NoteAnchor; jumpError?: string; active?: boolean }>(), { active: true });
const emit = defineEmits<{ jump: [anchor: NoteAnchor]; clearCitation: []; accessFailure: [] }>();
const key = computed(() => courseNotesKey(props.userId, props.taskId));
const draftKey = computed(() => lessonKey(props.userId, props.taskId, "note-draft"));
const notes = ref<CourseNote[]>([]);
const editing = ref<CourseNote>();
const writing = ref(false);
const draftStored = ref(true);
const form = ref<HTMLFormElement>();
let epoch = 0;
const draft = ref("");
const question = ref("");
const reviewOnly = ref(false);
const pending = computed(() => notes.value.filter(note => note.question && !note.recalled));
const visibleNotes = computed(() => reviewOnly.value ? pending.value : notes.value);
const opened = ref<{ id: string; replay: boolean; request: number }>();
let sourceRequest = 0;
function openSource(id: string, replay: boolean) {
  opened.value = !replay && opened.value?.id === id && !opened.value.replay
    ? undefined : { id, replay, request: ++sourceRequest };
}
// The notes panel stays mounted while the learner moves to another tab.
// A lookup completed in the background must never move the player.
watch([key, () => props.active, visibleNotes], () => { opened.value = undefined; });
function replayNote(note: CourseNote) {
  if (props.active === false || opened.value?.id !== note.id || !note.anchor) return;
  if (opened.value.replay) opened.value = undefined;
  emit("jump", note.anchor);
}
const filterButton = ref<HTMLButtonElement>();

const frozen = ref<NoteAnchor | null>(null);
const status = ref("");
const error = ref("");
const pendingDelete = ref<CourseNote>();
const editor = ref<HTMLTextAreaElement | null>(null);
let deleteRow: Element | null = null;
const hasDraft = computed(() => Boolean(draft.value || question.value || editing.value));
const changed = computed(() => !error.value && !!editing.value && hasChanged(notes.value, editing.value));
function playbackMark(): NoteAnchor | null {
  return props.playbackMs === undefined ? null : { kind: "playback", milliseconds: props.playbackMs };
}
const anchor = computed(() => props.citation ?? (hasDraft.value ? frozen.value : playbackMark()));

function usePlayback() {
  frozen.value = playbackMark();
  emit("clearCitation");
}
function prepareCitation(prompt = "") {
  if (hasDraft.value || writing.value) {
    status.value = "草稿和位置已保留。请先保存或取消，再从出处创建新笔记。";
    return false;
  }
  status.value = "";
  question.value = prompt;
  frozen.value = playbackMark();
  return true;
}

function rate(note: CourseNote, recalled: boolean) {
  void persist(current => current.map(item => item.id === note.id ? { ...item, recalled } : item),
    recalled ? "已标记为想起。" : "已加入待复习。", () => {
      if (recalled && reviewOnly.value) filterButton.value?.focus();
    }, note);
}

function refresh() {
  try {
    notes.value = readCourseNotes(window.localStorage, key.value);
    error.value = "";
  } catch {
    notes.value = [];
    error.value = "无法读取此课程的本地笔记。请检查浏览器存储后重试。";
  }
}

function sync(event: StorageEvent) {
  if (event.key === null || event.key === key.value) refresh();
}

async function persist(change: (current: CourseNote[]) => CourseNote[], message: string, done: () => void, original?: CourseNote) {
  if (writing.value) return;
  writing.value = true;
  const scope = epoch;
  const apply = () => {
    if (epoch !== scope) return;
    notes.value = updateCourseNotes(window.localStorage, key.value, change, original);
    error.value = "";
    status.value = message;
    done();
  };
  try {
    // Serialize the read/compare/write across same-origin tabs where available.
    if (navigator.locks?.request) await navigator.locks.request(key.value, apply);
    else apply();
  } catch (reason) {
    if (epoch !== scope) return;
    status.value = "";
    if (reason instanceof NoteConflict) {
      refresh();
      pendingDelete.value = undefined;
      if (!changed.value) status.value = "这条笔记已在其他窗口改动，请查看最新内容后重试。";
    } else error.value = "无法更新本地笔记。请检查浏览器存储后重试。";
  } finally {
    if (epoch === scope) writing.value = false;
  }
}

function clearDraft() {
  editing.value = undefined;
  draft.value = "";
  question.value = "";
  frozen.value = null;
  emit("clearCitation");
}
function updateDraft(event: Event, field: "answer" | "question") {
  if (!hasDraft.value) frozen.value = playbackMark();
  status.value = "";
  const input = (event.target as HTMLTextAreaElement).value;
  if (field === "answer") draft.value = input;
  else question.value = input;
}
async function edit(note: CourseNote) {
  if (writing.value) return;
  if (editing.value?.id === note.id) {
    status.value = "";
  } else if (hasDraft.value || props.citation) {
    status.value = "请先保存或取消正在编辑的内容。";
  } else {
    status.value = "";
    editing.value = note;
    draft.value = note.text;
    question.value = note.question ?? "";
    frozen.value = note.anchor;
    pendingDelete.value = undefined;
  }
  await focusEditor();
  revealLessonItem(form.value, "nearest");
}
function save(asCopy = false) {
  const text = draft.value.trim();
  if (!text || writing.value) return;
  const prompt = question.value.trim();
  const base = asCopy ? undefined : editing.value;
  const note: CourseNote = { id: base?.id ?? randomUuid(), text, anchor: anchor.value, ...(prompt ? { question: prompt } : {}) };
  if (base && prompt) {
    if (prompt !== base.question || text !== base.text) note.recalled = false;
    else if (base.recalled !== undefined) note.recalled = base.recalled;
  }
  const message = asCopy ? "已另存为新笔记。" : base ? "修改已保存。" : prompt ? "自测已保存，先回想再展开答案。" : "笔记已保存。";
  void persist(current => base ? current.map(item => item.id === base.id ? note : item) : [note, ...current], message, () => {
    reviewOnly.value = false;
    clearDraft();
  }, base);
}

function downloadNotes() {
  refresh();
  if (error.value || !notes.value.length) return;
  try {
    const content = courseNotesText(props.courseTitle || "LectureLens 学习笔记", notes.value);
    const url = URL.createObjectURL(new Blob([content], { type: "text/plain;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "LectureLens-学习笔记.txt";
    try { link.click(); }
    finally { setTimeout(() => URL.revokeObjectURL(url), 0); }
  } catch {
    error.value = "无法导出笔记，请检查浏览器下载权限后重试。";
  }
}

async function requestDelete(note: CourseNote, event: MouseEvent) {
  deleteRow = (event.currentTarget as HTMLElement).closest("li");
  pendingDelete.value = note;
  await nextTick();
  deleteRow?.querySelector<HTMLButtonElement>(".note-confirm-delete")?.focus();
}

async function cancelDelete() {
  pendingDelete.value = undefined;
  await nextTick();
  deleteRow?.querySelector<HTMLButtonElement>(".note-delete")?.focus();
}

function remove() {
  const target = pendingDelete.value;
  if (!target) return;
  void persist(current => current.filter(note => note.id !== target.id), "笔记已删除。", () => {
    pendingDelete.value = undefined;
    (reviewOnly.value ? filterButton.value : editor.value)?.focus();
  }, target);
}

watch(key, () => {
  epoch++;
  writing.value = false;
  reviewOnly.value = !!props.startInReview;
  const saved = parseNoteDraft(readLesson(draftKey.value));
  draft.value = saved?.text ?? "";
  question.value = saved?.question ?? "";
  frozen.value = saved?.anchor ?? null;
  editing.value = saved?.editing;
  draftStored.value = true;
  pendingDelete.value = undefined;
  status.value = "";
  refresh();
}, { immediate: true });
watch([draft, question, editing, frozen, () => props.citation], () => {
  draftStored.value = writeLesson(draftKey.value, hasDraft.value ? {
    text: draft.value, question: question.value, anchor: anchor.value, editing: editing.value,
  } : null);
});
onMounted(() => window.addEventListener("storage", sync));
onUnmounted(() => { epoch++; window.removeEventListener("storage", sync); });
async function focusEditor() {
  reviewOnly.value = false;
  await nextTick();
  editor.value?.focus();
}
function fromGuide(prompt: string, ms?: number) {
  if (!props.citation && prepareCitation(prompt)) {
    // A whole-course concept should not inherit an unrelated playhead.
    frozen.value = ms === undefined ? null : { kind: "playback", milliseconds: ms };
  } else status.value = "已保留原草稿和出处，请保存或取消后再从导学添加。";
  void focusEditor();
}
defineExpose({ prepareCitation, focusEditor, fromGuide });
</script>

<template>
  <section class="notes" aria-labelledby="course-notes-title">
    <header>
      <div class="note-location">
        <h2 id="course-notes-title">个人笔记</h2>
        <button v-if="notes.length && !reviewOnly" class="note-button note-export" type="button" :disabled="writing"
          title="下载本课已保存的全部笔记和自测答案" aria-label="导出本课笔记和自测答案为 TXT" @click="downloadNotes">
          <Download width="16" aria-hidden="true" /> 导出 TXT
        </button>
      </div>
      <p>仅保存在此浏览器和当前账户。</p>
    </header>

    <form v-show="!reviewOnly" ref="form" :aria-busy="writing" @submit.prevent="save()">
      <div v-if="editing" class="note-location">
        <strong>编辑笔记</strong>
        <small v-if="editing.recalled">修改自测内容后，会重新加入待复习。</small>
      </div>
      <div v-if="anchor" class="note-location">
        <span class="note-time">{{ formatMillisToClock(anchor.milliseconds) }} · {{ anchor.kind === 'evidence' ? '当前证据' : '播放位置' }}</span>
        <button v-if="anchor.kind === 'evidence'" class="note-button" type="button" :disabled="writing || playbackMs === undefined" @click="usePlayback">改用播放位置</button>
      </div>
      <p v-else class="note-muted">暂无播放位置，笔记将仅保存文字。</p>
      <label for="recall-question">自测问题 <small>选填</small></label>
      <textarea id="recall-question" rows="2" :value="question" :readonly="writing" placeholder="下次复习时，想考自己什么？"
        @input="updateDraft($event, 'question')" />
      <label for="course-note-text">记录你的理解</label>
      <textarea id="course-note-text" ref="editor" rows="3" :readonly="writing" placeholder="用自己的话记下关键一步…" :value="draft" @input="updateDraft($event, 'answer')" />
      <p v-if="changed" class="note-conflict" role="alert">原笔记已在其他窗口修改或删除。你可以另存一份，或取消编辑查看最新内容。</p>
      <div class="note-actions">
        <small v-if="hasDraft && !changed && draftStored" class="draft-saved">本页草稿</small>
        <button v-if="hasDraft || citation" class="note-button" type="button" :disabled="writing" @click="status = ''; clearDraft()">取消</button>
        <button v-if="changed" class="note-button note-button--primary note-copy" type="button" :disabled="writing || !draft.trim()" @click="save(true)">另存为新笔记</button>
        <button v-else class="note-button note-button--primary" type="submit" :disabled="writing || !draft.trim()">{{ editing ? '保存修改' : question.trim() ? '保存自测' : '保存笔记' }}</button>
      </div>
      <p v-if="hasDraft && !draftStored" class="note-conflict" role="status">此浏览器无法暂存草稿，请在离开前保存。</p>
    </form>

    <p v-if="status" class="note-status" role="status">{{ status }}</p>
    <div v-if="error" class="note-error" role="alert">{{ error }} <button class="note-button" type="button" @click="refresh">重新读取</button></div>
    <p v-if="jumpError" class="note-error" role="alert">{{ jumpError }}</p>

    <div class="note-location">
      <h3>{{ reviewOnly ? '待复习的自测' : '已保存的笔记' }}</h3>
      <button v-if="reviewOnly || notes.some(n => n.question)" class="note-button" ref="filterButton"
        :aria-pressed="reviewOnly" type="button" @click="reviewOnly = !reviewOnly">
        {{ reviewOnly ? (hasDraft ? '返回草稿' : '查看全部') : `待复习 · ${pending.length}` }}
      </button>
    </div>
    <p v-if="reviewOnly && !pending.length && notes.length" role="status">暂无待复习的问题。</p>
    <p v-if="!notes.length && !error" class="note-muted">本课程还没有个人笔记。</p>
    <ul v-if="visibleNotes.length" class="note-list">
      <li v-for="note in visibleNotes" :key="note.id">
        <strong v-if="note.question">{{ note.question }}</strong>
        <p v-else>{{ note.text }}</p>
        <div v-if="note.anchor?.kind === 'evidence'" class="note-source">
          <span>出处</span>
          <CourseSourceChip :citation="{ kind: 'saved-note', evidence_id: note.anchor.evidenceId, start_ms: note.anchor.milliseconds }"
            :expanded="opened?.id === note.id && !opened.replay"
            @preview="openSource(note.id, false)" @replay="openSource(note.id, true)" />
          <CourseSourceCard v-if="opened?.id === note.id" :key="opened.request" :task-id="taskId" :revision="note.anchor.revision"
            :citation="{ kind: 'saved-note', evidence_id: note.anchor.evidenceId, start_ms: note.anchor.milliseconds }"
            :auto-replay="opened.replay" @replay="replayNote(note)" @access-failure="emit('accessFailure')" />
        </div>
        <button v-else-if="note.anchor" class="note-time note-time--link" type="button" @click="$emit('jump', note.anchor)">
          跳到播放位置 {{ formatMillisToClock(note.anchor.milliseconds) }}
        </button>
        <details v-if="note.question" class="recall" :key="String(reviewOnly)">
          <summary>查看我的答案</summary>
          <p>{{ note.text }}</p>
          <div class="note-location" role="group" aria-label="自评">
            <button class="note-button" type="button" :disabled="writing || editing?.id === note.id" :aria-pressed="note.recalled === false" @click="rate(note, false)">还需复习</button>
            <button class="note-button" type="button" :disabled="writing || editing?.id === note.id" :aria-pressed="note.recalled === true" @click="rate(note, true)">想起来了</button>
          </div>
        </details>
        <footer class="note-actions">
          <small v-if="note.question">{{ note.recalled ? '自评 · 已想起' : '待复习' }}</small>
          <template v-if="pendingDelete?.id === note.id">
            <button class="note-button" type="button" :disabled="writing" @click="cancelDelete">保留笔记</button>
            <button class="note-button note-button--danger note-confirm-delete" type="button" :disabled="writing" @click="remove()">确认删除</button>
          </template>
          <template v-else>
            <button class="note-button note-edit" type="button" :disabled="writing" @click="edit(note)">
              <EditPen width="16" aria-hidden="true" />{{ editing?.id === note.id ? "返回编辑" : "编辑笔记" }}
            </button>
            <button class="note-button note-button--danger note-delete" type="button" title="删除笔记" :disabled="writing || editing?.id === note.id" @click="requestDelete(note, $event)">
              <Delete width="16" aria-hidden="true" />删除笔记
            </button>
          </template>
        </footer>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.notes { display: grid; gap: 12px; min-width: 0; }
.notes h2, .notes h3, .notes p { margin: 0; overflow-wrap: anywhere; }
.notes header p, .note-muted { color: var(--color-ink-soft); font-size: 14px; line-height: 1.65; }
.notes form, .note-list li { min-width: 0; padding: 16px; border: 1px solid var(--color-border); border-radius: var(--radius-lg); background: var(--color-surface); }
.notes form, .note-list li, .note-list { display: grid; gap: 12px; }
.notes h2 { font-size: 18px; }
.notes h3 { font-size: 16px; }
.notes form { border: none; background: var(--color-canvas); border-radius: var(--radius-md); }
.notes textarea:focus { outline: none; border-color: var(--color-brand); box-shadow: var(--focus-ring); }
.notes label { font-size: 14px; }
.note-button { font-size: 14px; }
.note-button:enabled:hover, .note-time--link:hover { border-color: currentColor; }
.notes small { color: var(--color-ink-soft); font-weight: 400; }
.note-list strong { overflow-wrap: anywhere; white-space: pre-wrap; line-height: 1.6; }
.note-source { min-width: 0; font-size: 13px; color: var(--color-ink-soft); }
.note-source .course-source { color: var(--color-ink); overflow-wrap: anywhere; }
.recall summary { cursor: pointer; color: var(--color-brand-strong); padding-block: 9px; }
.recall p { margin-block-end: 12px; }
.note-button[aria-pressed="true"] { color: var(--color-brand-strong); background: var(--color-brand-soft); border-color: var(--color-brand); }
.note-list footer { border-top: 1px solid var(--color-border); padding-top: 8px; }
.note-list footer small { margin-right: auto; }
.notes .note-delete, .notes .note-edit, .notes .note-export { display: inline-flex; align-items: center; gap: 5px; font-size: 13px; padding-inline: 6px; border-color: transparent; color: var(--color-ink-soft); }
.notes .note-export { margin-left: auto; color: var(--color-brand-strong); }
.draft-saved { margin-right: auto; font-size: 13px; }
.note-conflict { font-size: 14px; color: var(--color-warning); line-height: 1.65; }
.notes form { scroll-margin-top: var(--lesson-sticky-height); }
.note-list .note-delete:hover { color: var(--color-danger); }
.notes label { font-weight: 650; }
.notes textarea { width: 100%; min-width: 0; padding: 12px; border: 1px solid var(--color-border-strong); border-radius: var(--radius-md); color: var(--color-ink); background: var(--color-surface); font-size: 16px; line-height: 1.5; resize: vertical; scroll-margin-top: 40dvh; }
.note-list { list-style: none; margin: 0; padding: 0; }
.note-list li p { white-space: pre-wrap; line-height: 1.65; }
.note-location, .note-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.note-actions { justify-content: flex-end; }
.note-button, .note-time { justify-self: start; padding: 8px 12px; border: 1px solid var(--color-border); border-radius: var(--radius-md); background: var(--color-surface); color: var(--color-ink); }
.note-button, .note-time--link { cursor: pointer; }
.note-time { color: var(--color-warning); background: var(--color-evidence-surface); font-size: 13px; font-variant-numeric: tabular-nums; }
.note-button--primary { background: var(--color-brand); color: white; border-color: var(--color-brand); }
.note-button:disabled { color: var(--color-ink-muted); background: var(--color-surface-subtle); border-color: var(--color-border); cursor: default; }
.note-button--danger, .note-error { color: var(--color-danger); }
.note-status { color: var(--color-success); }
.note-error { padding: 8px 12px; background: var(--color-danger-surface); border-radius: var(--radius-md); }
@media (max-width: 1024px) { button { min-height: 44px; } }
</style>
