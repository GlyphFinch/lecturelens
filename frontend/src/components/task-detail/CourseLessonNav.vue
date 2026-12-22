<script setup lang="ts">
import { Calendar, ChatDotRound, CircleCheck, Collection, Document, Postcard } from "@element-plus/icons-vue";
import type { CourseWorkspace } from "./workspace";

import type { ExerciseStatus } from "./learningTaskPosition";

const statusLabels = { running: "出题中", ready: "练习就绪", approval: "待审批", stopped: "未出题" };
defineProps<{ plan?: boolean; due?: number; active?: CourseWorkspace; mobile?: boolean; exerciseStatus?: ExerciseStatus }>();
const emit = defineEmits<{ change: [workspace: CourseWorkspace] }>();
const tabs = [
  { value: "content", title: "课程", icon: Collection },
  { value: "tutor", title: "助手", desktop: "对话", icon: ChatDotRound },
  { value: "notes", title: "笔记", icon: Document },
  { value: "agent", title: "练习", icon: CircleCheck },
  { value: "flashcards", title: "闪卡", icon: Postcard },
  { value: "plan", title: "计划", icon: Calendar },
] as const;
</script>
<template>
  <nav class="lesson-nav" :class="{ 'lesson-nav--mobile': mobile, 'lesson-nav--plan': plan }" aria-label="课程学习导航">
    <template v-for="tab in tabs" :key="tab.value">
      <button v-if="(mobile || tab.value !== 'content') && (plan || tab.value !== 'plan')" type="button" :aria-pressed="active === tab.value"
        :aria-label="tab.value === 'agent' && active !== 'agent' && exerciseStatus ? statusLabels[exerciseStatus] : tab.value === 'plan' && due ? '计划，' + due + ' 项待复习' : undefined"
        @click="emit('change', tab.value)">
        <span v-if="tab.value === 'agent' && active !== 'agent' && exerciseStatus" aria-live="polite" class="exercise-status">{{ statusLabels[exerciseStatus] }}</span>
        <template v-else>
          <component :is="tab.icon" aria-hidden="true" />
          {{ !mobile && 'desktop' in tab ? tab.desktop : tab.title }}
          <span v-if="tab.value === 'plan' && due" class="due">{{ due }}</span>
        </template>
      </button>
    </template>
  </nav>
</template>
<style scoped>
.lesson-nav { display: flex; gap: clamp(8px, 4%, 25px); container-type: inline-size; align-items: stretch; border-bottom: 1px solid var(--color-border); }
button { display: inline-flex; align-items: center; gap: 7px; border: 0; border-bottom: 2px solid transparent; background: none; color: var(--color-ink-soft); font: inherit; padding: 10px 4px; font-size: 15px; cursor: pointer; }
button:hover { color: var(--color-brand); }
button[aria-pressed="true"] { border-color: var(--color-brand); color: var(--color-brand); font-weight: 750; }
.lesson-nav--mobile { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 0; }
.lesson-nav--mobile button { display: flex; align-items: center; justify-content: center; gap: 5px; min-height: 46px; padding-inline: 0; font-size: 14px; }
.exercise-status { color: var(--color-brand); font-weight: 700; }
svg { width: 16px; height: 16px; }
.due { font-size: 12px; background: #087560; color: white; border-radius: 14px; padding: 1px 5px; line-height: 1.4; }
.lesson-nav--plan { justify-content: space-between; gap: 2px; }
.lesson-nav--plan button { position: relative; white-space: nowrap; }
.lesson-nav--mobile.lesson-nav--plan { grid-template-columns: repeat(6, minmax(0, 1fr)); }
.lesson-nav--mobile.lesson-nav--plan:has(.exercise-status) { grid-template-columns: repeat(3, minmax(0, 1fr)) auto repeat(2, minmax(0, 1fr)); }
@container (max-width: 400px) {
  .lesson-nav--plan svg { display: none; }
  .lesson-nav--plan .due { position: absolute; top: 5px; right: -2px; width: 7px; height: 7px; font-size: 0; padding: 0; }
  .lesson-nav--plan button { font-size: 14px; }
}
@container (max-width: 250px) { .lesson-nav--plan button { font-size: 12px; } }
@media (max-width: 410px) {
  .lesson-nav--mobile svg { display: none; }
  .lesson-nav--mobile:has(.exercise-status) { grid-template-columns: repeat(3, minmax(0, 1fr)) auto minmax(0, 1fr); }
}
</style>
