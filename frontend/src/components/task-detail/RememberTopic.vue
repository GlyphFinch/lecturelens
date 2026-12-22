<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { changePlan, dateLabel, findTopic, planNotice, type Observation } from "../../api/learningPlan";
import type { StudyAttempt } from "../../api/study";
import PlanRating from "./PlanRating.vue";
import { usePlan } from "./learningPlan";
import { revealLessonItem } from "./lessonScroll";

const props = defineProps<{ revision?: number; turnId?: string; sectionId?: string; attempt?: StudyAttempt }>();
const plan = usePlan();
const selected = computed(() => props.attempt ? { attempt_id: props.attempt.attempt_id } :
  { turn_id: props.turnId, ...(props.sectionId && { section_id: props.sectionId }) });
const active = computed(() => plan?.enabled.value && plan.list.value?.revision === props.revision && !!(props.attempt || props.turnId));
const justSaved = ref<string>();
const saved = computed(() => plan?.find(selected.value)?.topic_id ?? (plan?.list.value?.more ? justSaved.value : undefined));
watch(() => plan?.list.value, () => { justSaved.value = undefined; }, { flush: "sync" });
const details = ref<HTMLElement>();
const writing = ref(false);
const message = ref("");
const busy = ref(false);
let sequence = 0;
watch([active, selected, () => plan?.owner.value], () => {
  ++sequence;
  justSaved.value = undefined;
  writing.value = busy.value = false;
  message.value = "";
}, { flush: "sync" });
async function begin() {
  if (!plan || !active.value || busy.value || props.revision === undefined) return;
  message.value = "";
  // When only part of the plan is loaded, the selected row can be on a
  // later page. Resolve it on demand, never once per section on render.
  if (plan.list.value?.more) {
    const token = ++sequence;
    busy.value = true;
    try {
      const existing = await findTopic(plan.task.value, props.revision, selected.value);
      if (sequence !== token) return;
      if (existing) { plan.show(existing.topic_id); return; }
    } catch (error) {
      if (sequence === token) message.value = planNotice(error);
      return;
    } finally { if (sequence === token) busy.value = false; }
  }
  writing.value = true;
  await nextTick();
  revealLessonItem(details.value, "nearest");
  details.value?.querySelector("input")?.focus({ preventScroll: true });
}
async function enroll(entry: Observation, key: string) {
  if (!active.value || !plan || busy.value || props.revision === undefined) return;
  const token = ++sequence;
  busy.value = true;
  try {
    const receipt = await changePlan(plan.task.value, props.revision, {
      action: props.sectionId ? "REMEMBER_SECTION" : "REMEMBER", request_key: key, ...selected.value, ...entry,
    });
    if (sequence !== token) return;
    writing.value = false;
    await plan.refresh();
    if (sequence !== token) return;
    if (receipt.due) {
      justSaved.value = receipt.topic_id;
      message.value = "下次复习 " + dateLabel(receipt.due);
    }
  } catch (error) {
    if (sequence !== token) return;
    message.value = planNotice(error);
    await plan.refresh();
  } finally { if (sequence === token) busy.value = false; }
}
</script>

<template>
  <aside v-if="active" ref="details" class="remember" :class="{ editing: writing && !saved }">
    <button v-if="saved" class="save-topic" type="button" @click="plan?.show(saved)">已加入计划 · 查看</button>
    <button v-else-if="!writing" class="save-topic" type="button" :disabled="busy" @click="begin">
      {{ busy ? "核对中…" : attempt ? "把第 " + attempt.version + " 版作答加入计划" : sectionId ? "复习这一节" : "加入复习计划" }}
    </button>
    <template v-else>
      <p v-if="attempt">只记录第 {{ attempt.version }} 版作答。如果你在这版反馈里标记了想再练的一步，计划会提醒你巩固。</p>
      <p v-else-if="sectionId">只把这一节和对应出处加入计划。</p>
      <p>自评用于安排下次复习。保存不会调用模型，你随时可以更正或移除。</p>
      <PlanRating :busy="busy" submit="加入计划" @save="enroll" @cancel="writing = false" />
    </template>
    <small v-if="message" role="status">{{ message }}</small>
  </aside>
</template>
<style scoped>
.remember { font-size: 13px; color: var(--color-ink-soft); margin-block: 4px; line-height: 1.6; }
.save-topic { border: 0; font: inherit; font-weight: 650; color: var(--color-brand-strong); padding: 6px 0;
  background: none; text-align: left; cursor: pointer; }
button.save-topic:hover { text-decoration: underline; }
.editing { width: 100%; }
p { margin: 4px 0 8px; }
small { font-size: inherit; margin-left: 10px; }
</style>
