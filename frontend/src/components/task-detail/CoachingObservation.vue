<script setup lang="ts">
import { assessmentNames, skillNames, findingNames, moveNames } from "../../api/learningPlan";
import { computed } from "vue";
import type { TutorTurn } from "../../api/tutor";
import { replayCue } from "./coachingReplay";
import LessonAnswer from "./LessonAnswer.vue";

const props = defineProps<{ turn: TutorTurn }>();
const focus = computed(() => props.turn.observation);
const title = computed(() => focus.value && ({
  selected_answer: "你的第 " + focus.value.answer_version + " 版作答",
  task: "所选问题", learner_question: "你刚才的思路", student_reflection: "你的复习笔记",
})[focus.value.field]);
</script>

<template>
  <aside v-if="focus" class="observed">
    <template v-if="focus.assessment">
      <strong>{{ assessmentNames[focus.assessment] }}</strong> <small>辅导建议 · 不计成绩</small>
      <div v-if="focus.finding && focus.skill"><small>{{ skillNames[focus.skill] }} · {{ focus.responded_to ? moveNames[focus.responded_to] + "后" : "" }}{{ findingNames[focus.finding] }}</small></div>
      <template v-if="focus.prior_quote"><div><small>前一次笔记</small></div><blockquote>{{ focus.prior_quote }}</blockquote></template>
    </template>
    <small>{{ title }}</small>
    <blockquote>{{ focus.quote }}</blockquote>
    <LessonAnswer v-if="focus.finding === 'stuck'" :text="focus.text" />
    <details v-else-if="turn.next_action && replayCue(turn)">
      <summary>查看辅导提示</summary>
      <LessonAnswer :text="focus.text" />
      <LessonAnswer :text="turn.next_action.text" />
    </details>
    <details v-else-if="turn.method_links && turn.next_action?.kind === 'question'">
      <summary>{{ turn.guided?.focus === "comparison" ? "对照笔记，查看提示" : "需要一点提示" }}</summary>
      <LessonAnswer :text="focus.text" />
    </details>
    <LessonAnswer v-else :text="focus.text" />
  </aside>
</template>

<style scoped>
.observed { overflow-wrap: anywhere; white-space: pre-wrap; margin: 12px 0; }
small { font-size: 13px; color: var(--color-ink-soft); font-weight: 650; }
blockquote { margin: 4px 0 8px; border-left: 3px solid #77bbb2; padding: 6px 12px; background: #effaf7; }
summary { color: var(--color-brand-strong); font-weight: 600; cursor: pointer; padding: 8px 0; }
</style>
