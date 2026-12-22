<script setup lang="ts">
import { Compass, Calendar, ChatDotRound, CircleCheck, Collection, Document, Postcard } from "@element-plus/icons-vue";
import type { CourseWorkspace } from "./workspace";

import type { ExerciseStatus } from "./learningTaskPosition";

const statusLabels = { running: "出题中", ready: "练习就绪", approval: "待审批", stopped: "未出题" };
defineProps<{ plan?: boolean; due?: number; active?: CourseWorkspace; mobile?: boolean; exerciseStatus?: ExerciseStatus }>();
const emit = defineEmits<{ change: [workspace: CourseWorkspace] }>();
const tabs = [
  { value: "content", title: "课程", icon: Collection },
  { value: "guide", title: "导学", icon: Compass },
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
.lesson-nav { display: flex; container-type: inline-size; align-items: stretch; gap: 3px; background: var(--color-surface-subtle); padding: 4px; border-radius: 12px; }
button { position: relative; display: inline-flex; flex: 1; justify-content: center; align-items: center; gap: 5px; border: 0; border-radius: 9px; background: none; color: var(--color-ink-soft); font: inherit; padding: 8px 0; font-size: 14px; white-space: nowrap; cursor: pointer; min-height: 39px; }
button:hover { color: var(--color-brand); }
button[aria-pressed="true"] { background: white; box-shadow: 0 1px 4px #152d5b18; color: var(--color-brand-strong); font-weight: 700; }
.exercise-status { color: var(--color-brand); font-weight: 700; }
svg { width: 16px; height: 16px; }
.due { font-size: 12px; background: #087560; color: white; border-radius: 14px; padding: 1px 5px; line-height: 1.4; }
.lesson-nav--mobile { background: var(--color-canvas); padding: 4px 0; gap: 1px; }
.lesson-nav--mobile button { min-height: 45px; }
@container (max-width: 460px) {
  svg { display: none; }
  .due { position: absolute; top: 4px; right: 3px; width: 7px; height: 7px; font-size: 0; padding: 0; }
}
@container (max-width: 335px) { button { font-size: 13px; } }
@container (max-width: 270px) { button { font-size: 12px; } }
</style>
