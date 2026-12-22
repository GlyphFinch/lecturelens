<script setup lang="ts">
import { ratingNames, type Observation, type PriorCoaching } from "../../api/learningPlan";

defineProps<{ notes: Observation[]; prior?: PriorCoaching | null }>();
</script>

<template>
  <details v-if="notes.length">
    <summary>核对笔记{{ prior ? "和上轮辅导" : "" }}</summary>
    <div class="guide-notes" tabindex="0" role="region" aria-label="将用于辅导的复习笔记">
      <div v-if="prior">
        <template v-if="prior.prompt">
          <strong>上轮提问</strong><p>{{ prior.prompt }}</p>
          <strong>我的回应</strong><p>{{ prior.reply }}</p>
        </template>
        <strong>上轮最后的建议</strong><p>{{ prior.challenge }}</p>
      </div>
      <div v-for="(note, index) in notes" :key="index">
        <strong v-if="notes.length > 1">{{ index ? "最近一次" : "前一次" }} · {{ ratingNames[note.rating] }}</strong>
        <p>{{ note.reflection }}</p>
      </div>
    </div>
  </details>
</template>

<style scoped>
summary { cursor: pointer; color: var(--color-brand-strong); padding-block: 6px; }
.guide-notes { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; padding: 4px 0 6px; line-height: 1.55; }
strong { font-size: 13px; color: var(--color-brand-strong); }
p { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
/* Only the fixed desktop split view needs an inner scroller. */
@media (min-width: 1025px) {
  .guide-notes { max-height: min(30dvh, 18em); overflow: auto; scrollbar-gutter: stable; }
}
</style>
