<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onDeactivated, ref } from "vue";
import type { ReadingTable } from "./lessonTable";

const props = defineProps<{ table: ReadingTable }>();
const dialog = ref<HTMLDialogElement>();
const heading = ref<HTMLElement>();
const current = ref<number>();
const revealed = ref(false);
const prediction = ref("");
const row = computed(() => current.value === undefined ? undefined : props.table.rows[current.value]);
const finished = computed(() => current.value === props.table.rows.length - 1);

function reset() {
  current.value = undefined;
  revealed.value = false;
  prediction.value = "";
}
function close() {
  if (dialog.value?.open) dialog.value.close();
  reset();
}
onDeactivated(close);
onBeforeUnmount(close);

async function advance() {
  if (!row.value) {
    current.value = 0;
    dialog.value?.showModal();
  } else if (!revealed.value) {
    revealed.value = true;
    return;
  } else if (finished.value) {
    close();
    return;
  } else {
    current.value = current.value! + 1;
    prediction.value = "";
    revealed.value = false;
  }
  await nextTick();
  if (dialog.value?.open) dialog.value.scrollTop = 0;
  heading.value?.focus({ preventScroll: true });
}
</script>

<template>
  <div class="lesson-table">
    <div class="controls">
      <span>共 {{ table.rows.length }} 行</span>
      <button type="button" aria-haspopup="dialog" @click="advance">逐行自测</button>
    </div>
    <div class="sheet" :class="{ wide: table.headings.length > 5 }">
      <table role="table">
        <thead role="rowgroup"><tr role="row">
          <th v-for="(heading, i) in table.headings" :key="i" scope="col" role="columnheader"><slot :value="heading" /></th>
        </tr></thead>
        <tbody role="rowgroup">
          <tr v-for="(line, i) in table.rows" :key="i" role="row">
            <td v-for="(value, j) in line" :key="j" role="cell">
              <span class="name" aria-hidden="true"><slot :value="table.headings[j]!" /></span>
              <span><slot :value="value" /></span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <!-- A separate surface also hides the explanation immediately below
         the table. This is a private prediction, never a graded attempt. -->
    <dialog ref="dialog" aria-label="逐行自测" @close="reset">
      <template v-if="row && current != null">
        <header ref="heading" tabindex="-1">
          <strong>逐行自测</strong>
          <span aria-live="polite">第 {{ current + 1 }} / {{ table.rows.length }} 行</span>
          <button type="button" @click="close">退出</button>
        </header>
        <dl>
          <template v-for="(value, i) in row.slice(0, -1)" :key="i">
            <dt><slot :value="table.headings[i]!" /></dt>
            <dd><slot :value="value" /></dd>
          </template>
        </dl>
        <div class="check">
          <label>
            <span>试着预测 · <slot :value="table.headings.at(-1)!" /></span>
            <textarea v-model="prediction" rows="2" :readonly="revealed" autocomplete="off" spellcheck="false"
              placeholder="先自己想一想，也可以写在这里" />
          </label>
          <small>不上传、不评分。进入下一行或退出时会清空。</small>
          <div aria-live="polite">
            <div v-if="revealed" class="result">
              <strong>原表结果</strong>
              <div><slot :value="row.at(-1)!" /></div>
            </div>
          </div>
          <button class="primary" type="button" @click="advance">{{ !revealed ? "核对这一行" : finished ? "完成自测" : "下一行" }}</button>
        </div>
      </template>
    </dialog>
  </div>
</template>

<style scoped>
.lesson-table { container-type: inline-size; white-space: normal; color: var(--color-ink); font-size: 14px;
  line-height: 1.55; margin: 10px 0; background: var(--color-surface); border: 1px solid var(--color-border); border-radius: 10px; overflow: hidden; }
.controls, header { display: flex; align-items: center; gap: 8px; padding: 4px 10px; }
.controls span, header span, dt, small { color: var(--color-ink-soft); font-size: 13px; }
.controls span, header span { margin-inline-end: auto; }
button { font: inherit; color: var(--color-brand-strong); font-weight: 600; padding: 6px 8px; cursor: pointer;
  border-radius: 7px; border: 0; background: transparent; min-height: 38px; }
button:hover { background: var(--color-brand-soft); }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { min-width: 4em; vertical-align: top; padding: 8px 10px; border-top: 1px solid var(--color-border);
  text-align: start; overflow-wrap: anywhere; }
th { font-weight: 600; background: var(--color-brand-soft); }
.sheet { overflow: auto; }
/* The subtitle pane and the player share the desktop width; choose by
   available column space, independent of the device's viewport. */
@container (width < 28rem) {
  .sheet { --row-display: grid; --label-display: block; --header-size: 1px; --header-position: absolute; --clip: inset(50%); }
}
.wide { --row-display: grid; --label-display: block; --header-size: 1px; --header-position: absolute; --clip: inset(50%); }
table, tbody, tr, td { display: var(--row-display, revert); }
thead { position: var(--header-position, static); clip-path: var(--clip, none); inline-size: var(--header-size, auto); overflow: hidden; }
td { grid-template-columns: minmax(0, 36%) minmax(0, 1fr); gap: 12px; }
.name { display: var(--label-display, none); color: var(--color-ink-soft); }
@container (width < 28rem) {
  td { border: 0; padding: 3px 12px; }
  tr { border-top: 1px solid var(--color-border); padding-block: 8px; }
  tbody tr:nth-child(odd) { background: #f7f9fc; }
}
.wide td { border: 0; padding: 3px 12px; }
.wide tr { border-top: 1px solid var(--color-border); padding-block: 8px; }
.wide tbody tr:nth-child(odd) { background: #f7f9fc; }
dialog { width: min(27rem, calc(100vw - 28px)); box-sizing: border-box; max-height: 88dvh; padding: 0;
  margin: auto; border: 0; border-radius: 16px; color: var(--color-ink); background: var(--color-surface);
  overflow-wrap: anywhere; overscroll-behavior: contain; box-shadow: 0 22px 65px #06172d30; }
dialog::backdrop { background: #101f39dc; backdrop-filter: blur(6px); }
header { padding: 9px 14px; border-bottom: 1px solid var(--color-border); }
header:focus { outline: none; }
header strong { font-size: 17px; }
dl { display: grid; grid-template-columns: minmax(0, 36%) minmax(0, 1fr); gap: 9px; background: #f7f9fc;
  margin: 0; padding: 16px; }
dd { margin: 0; }
.check { padding: 16px; }
label { font-weight: 600; display: grid; gap: 8px; }
textarea { display: block; box-sizing: border-box; width: 100%; min-width: 0; resize: vertical;
  color: inherit; font-family: inherit; font-size: 16px; line-height: 1.5;
  border: 1px solid var(--color-border); border-radius: 8px; padding: 8px; }
small { display: block; margin-top: 5px; }
.result { padding: 12px; background: #effaf7; border-radius: 9px; margin-top: 12px; }
.result strong { color: #086353; font-size: 13px; }
.primary { color: white; background: var(--color-brand); width: 100%; margin-top: 16px; min-height: 42px; }
.primary:hover { background: var(--color-brand-strong); }
</style>
