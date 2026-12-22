<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onDeactivated, ref, watch } from "vue";
import { Clock, Close, Search } from "@element-plus/icons-vue";
import { questionHistory, type TutorQuestion } from "../../api/tutor";
import { MAX_TUTOR_QUESTION } from "./tutorDrafts";
import { mayHaveLostCourseAccess } from "../../api/courseAccess";

const props = defineProps<{ taskId: string; revision: number; disabled: boolean }>();
const emit = defineEmits<{ choose: [row: TutorQuestion]; accessFailure: [] }>();
const dialog = ref<HTMLDialogElement>();
const list = ref<HTMLElement>();
const query = ref("");
const searched = ref("");
const changed = computed(() => query.value.trim() !== searched.value);
const questions = ref<TutorQuestion[]>([]);
const cursor = ref<string | null>(null);
const loading = ref(false);
const error = ref("");
const date = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
const status = { queued: "等待中", running: "生成中", cancelled: "已停止", failed: "未完成", completed: "" };
let request: AbortController | undefined;

function reset() {
  request?.abort();
  loading.value = false;
  error.value = query.value = searched.value = "";
  questions.value = [];
  cursor.value = null;
}
function close() {
  if (dialog.value?.open) dialog.value.close();
  reset();
}
onBeforeUnmount(close);
onDeactivated(close);
watch([() => props.taskId, () => props.revision, () => props.disabled], close);

function open() {
  if (props.disabled) return;
  dialog.value?.showModal();
  void search();
}
defineExpose({ open });

async function search(more = false) {
  if (!dialog.value?.open || props.disabled || (more && (!cursor.value || loading.value || changed.value))) return;
  request?.abort();
  const ticket = request = new AbortController();
  if (!more) {
    searched.value = query.value.trim();
    cursor.value = null;
    questions.value = [];
  }
  const prior = questions.value.length;
  loading.value = true;
  error.value = "";
  try {
    const page = await questionHistory(props.taskId, props.revision, searched.value, cursor.value, ticket.signal);
    if (ticket.signal.aborted) return;
    if (page.revision !== props.revision) {
      close();
      emit("accessFailure");
      return;
    }
    questions.value.push(...page.questions);
    cursor.value = page.next_before;
    await nextTick();
    if (ticket.signal.aborted) return;
    if (more) list.value?.querySelectorAll<HTMLButtonElement>("li button")[prior]?.focus();
    else if (list.value) list.value.scrollTop = 0;
  } catch (reason) {
    if (ticket.signal.aborted) return;
    if (mayHaveLostCourseAccess(reason) || (reason as { response?: { status?: number } })?.response?.status === 409) {
      close();
      emit("accessFailure");
    } else error.value = "暂时无法读取提问记录，请重试。";
  } finally {
    if (!ticket.signal.aborted) loading.value = false;
  }
}
function choose(row: TutorQuestion) {
  if (props.disabled || changed.value || !dialog.value?.open) return;
  close();
  emit("choose", row);
}
</script>

<template>
  <button type="button" class="history-trigger" :disabled="disabled" aria-label="提问记录"
    aria-haspopup="dialog" title="提问记录" @click="open">
    <Clock width="16" aria-hidden="true" /><span>提问记录</span>
  </button>
  <Teleport to="body">
    <dialog ref="dialog" aria-label="本课提问记录" @close="reset">
      <header>
        <h2>本课提问记录</h2>
        <button type="button" aria-label="关闭提问记录" @click="close"><Close width="19" aria-hidden="true" /></button>
      </header>
      <form role="search" @submit.prevent="search()">
        <input v-model="query" type="search" autofocus :maxlength="MAX_TUTOR_QUESTION"
          placeholder="搜索提问或追问" aria-label="搜索提问或追问" />
        <button type="submit" :disabled="loading && !changed"><Search width="16" aria-hidden="true" />搜索</button>
      </form>
      <div v-if="searched" class="result-filter">
        <button type="button" @click="query = ''; search()">返回全部提问</button>
      </div>
      <div ref="list" class="history-results">
        <p v-if="changed" role="status">按回车或点搜索查看结果。</p>
        <template v-else>
          <ol v-if="questions.length">
            <li v-for="row in questions" :key="row.turn_id">
              <button type="button" @click="choose(row)">
                <span><time :datetime="row.created_at">{{ date.format(new Date(row.created_at)) }}</time>
                  · 第 {{ row.ordinal }} 问 <small v-if="status[row.status]">{{ status[row.status] }}</small>
                </span>
                {{ row.learner_text }}
              </button>
            </li>
          </ol>
          <p v-if="loading" role="status">正在读取提问记录…</p>
          <p v-else-if="error" role="alert">{{ error }} <button type="button" @click="search(!!cursor)">重试</button></p>
          <p v-else-if="!questions.length" role="status">{{ searched ? "没有找到相关提问，试试更短的关键词。" : "还没有向助手提问。" }}</p>
          <button v-else-if="cursor" class="more" type="button" @click="search(true)">更早的提问</button>
        </template>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
button { color: var(--color-brand-strong); border: 0; background: transparent; font: inherit; cursor: pointer; }
button:disabled { cursor: default; opacity: .6; }
.history-trigger, form button, dialog header button { display: inline-flex; align-items: center; justify-content: center; gap: 5px; }
.history-trigger { flex: none; pointer-events: auto; white-space: nowrap; min-height: 40px; padding: 2px 3px; font-size: 13px; }
dialog {
  box-sizing: border-box; width: min(550px, 94vw); max-height: 85dvh; padding: 18px 20px;
  background: var(--color-surface); color: var(--color-ink); border: 1px solid var(--color-border);
  border-radius: 18px; box-shadow: 0 20px 80px #0b182d2c; font-size: 14px;
}
dialog[open] { display: flex; flex-direction: column; gap: 12px; }
dialog::backdrop { background: #08183172; }
header, form { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
dialog header button { width: 42px; height: 42px; margin: -5px -8px -5px 0; }
h2 { font-size: 19px; margin: 0; }
form input { flex: 1; min-width: 0; font: inherit; font-size: 16px; color: inherit; padding: 10px 12px; border-radius: 10px; border: 1px solid var(--color-border); background: var(--color-surface); }
form button { flex: none; background: var(--color-brand); color: #fff; border-radius: 10px; padding: 0 13px; min-height: 44px; }
.result-filter button { padding: 3px 0; }
.history-results { min-height: 0; overflow-y: auto; overscroll-behavior: contain; }
ol { list-style: none; padding: 0; margin: 0; }
li + li { border-block-start: 1px solid var(--color-border); }
li button { display: block; width: 100%; text-align: left; padding: 12px 8px; color: var(--color-ink); line-height: 1.65; overflow-wrap: anywhere; }
li button span, p { display: block; font-size: 13px; color: var(--color-ink-soft); }
li button span { margin-block-end: 4px; font-variant-numeric: tabular-nums; }
li button small { padding-inline: 5px; font-size: inherit; }
li button:hover, li button:focus-visible { background: var(--color-brand-soft); color: var(--color-brand-strong); outline-offset: -2px; }
.more { width: 100%; padding: 14px; font-weight: 600; }
@media(max-width: 500px) { dialog { padding: 14px; } }
@media(max-width: 370px) {
  .history-trigger { min-width: 42px; }
  .history-trigger span { display: none; }
}
</style>
