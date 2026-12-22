<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { Calendar } from "@element-plus/icons-vue";
import { dateLabel, readAgenda, type AgendaEntry } from "../../api/learningPlan";

const props = defineProps<{
  userId: number; courses: string[]; titles: Map<string, string>; partial: boolean;
  disabled: boolean; refreshEpoch: number;
}>();
defineEmits<{ open: [courseId: string] }>();
const entries = ref<AgendaEntry[]>([]);
const refresh = ref(0);
const failed = ref(false);
const expanded = ref(false);
const scope = computed(() => JSON.stringify([props.userId, props.courses]));
const visible = computed(() => entries.value.filter(e => props.titles.has(e.courseId)));
const ready = computed(() => visible.value.reduce((n, e) => n + e.ready, 0));
const first = computed(() => visible.value[0]);

function reload() { refresh.value++; }
onMounted(() => window.addEventListener("focus", reload));
onBeforeUnmount(() => window.removeEventListener("focus", reload));
watch([scope, refresh, () => props.refreshEpoch], async ([key], previous, cleanup) => {
  if (key !== previous?.[0]) {
    entries.value = [];
    failed.value = false;
    expanded.value = false;
  }
  const controller = new AbortController();
  let timer: number | undefined;
  cleanup(() => { controller.abort(); window.clearTimeout(timer); });
  try {
    const page = await readAgenda(props.courses, controller.signal);
    if (controller.signal.aborted) return;
    const owned = new Set(props.courses);
    entries.value = page.filter(e => owned.has(e.courseId));
    failed.value = false;
    // Schedule from the server's snapshot so a wrong device clock never marks
    // a topic as due. The browser accepts only signed 32-bit timer delays.
    const delays = entries.value.flatMap(e => e.nextDue ? [Date.parse(e.nextDue) - Date.parse(e.observed)] : []);
    const next = Math.min(...delays.filter(d => d > 0));
    if (Number.isFinite(next)) timer = window.setTimeout(reload, Math.min(2 ** 31 - 1, next));
  } catch {
    if (!controller.signal.aborted) {
      // The plan is optional on legacy servers. Never keep stale counts on-screen.
      failed.value ||= entries.value.length > 0;
      entries.value = [];
    }
  }
}, { immediate: true });
</script>

<template>
  <section v-if="first" class="agenda" aria-label="学习计划">
    <div class="summary">
      <div class="mark"><Calendar aria-hidden="true" /></div>
      <div class="copy">
        <strong>{{ partial ? "当前列表 · " : "" }}{{ ready ? ready + " 项可以复习了" : "下次回想 · " + dateLabel(first.firstDue) }}</strong>
        <p><b>{{ titles.get(first.courseId) }}</b>{{ first.ready ? " · 先从最早到期的开始" : " · 已加入计划 " + first.total + " 项" }}</p>
      </div>
      <button class="start" :disabled="disabled" :aria-label="(ready ? '开始回想' : '查看计划') + ' · ' + titles.get(first.courseId)"
        @click="$emit('open',first.courseId)">{{ ready ? "开始回想" : "查看计划" }} <span aria-hidden="true">→</span></button>
    </div>
    <template v-if="visible.length > 1">
      <button class="toggle" :aria-expanded="expanded" @click="expanded = !expanded">
        {{ expanded ? "收起安排" : "查看 " + visible.length + " 门课的安排" }}
      </button>
      <ul v-if="expanded">
        <li v-for="item in visible" :key="item.courseId">
          <button :disabled="disabled" @click="$emit('open', item.courseId)">
            <span>{{ titles.get(item.courseId) }}
              <small v-if="item.needsHelp">{{ item.needsHelp }} 项待巩固</small>
            </span>
            <b>{{ item.ready ? item.ready + " 项待回想" : dateLabel(item.firstDue) }}</b>
          </button>
        </li>
      </ul>
    </template>
  </section>
  <button v-else-if="failed" class="toggle" @click="reload">重新读取学习计划</button>
</template>

<style scoped>
.agenda { color: var(--color-ink); background: #f0faf6; border: 1px solid #c7e7db; border-radius: var(--radius-lg); padding: 16px 20px; min-width: 0; }
.summary { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 14px; align-items: center; }
.mark { background: #d5eee5; color: #0a6552; width: 42px; height: 42px; border-radius: 13px; display: grid; place-items: center; }
.mark svg { width: 22px; }
.copy { overflow-wrap: anywhere; }
strong { font-size: 17px; letter-spacing: -.01em; }
p { margin: 4px 0 0; font-size: 14px; color: #426257; line-height: 1.5; }
p b { font-weight: 550; }
button { cursor: pointer; background: none; border: none; color: #075b4a; font: inherit; font-size: 14px; font-weight: 600; min-height: 40px; padding: 0; }
button:disabled { cursor: default; opacity: .65; }
.start { background: #086551; color: white; padding: 10px 18px; border-radius: 10px; min-height: 44px; }
.start:hover:not(:disabled) { background: #064b3d; }
.toggle { margin: 0 0 -6px 56px; }
.toggle:hover, li button:hover { text-decoration: underline; text-underline-offset: 4px; }
ul { list-style: none; padding: 0; margin: 10px 0 0; }
li button { text-align: left; width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 0; border-top: 1px solid #c7e7db; }
li span { overflow-wrap: anywhere; }
li b { flex: none; font-size: 13px; }
small { display: block; color: #4c655b; font-weight: 400; font-size: 13px; margin-top: 2px; }
@media (max-width: 600px) {
  .agenda { padding: 14px 16px; }
  .summary { grid-template-columns: auto minmax(0, 1fr); gap: 12px; }
  .start { grid-column: 1 / -1; }
  .toggle { margin-left: 0; width: 100%; min-height: 44px; }
}
</style>
