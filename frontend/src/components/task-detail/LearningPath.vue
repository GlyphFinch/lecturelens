<script setup lang="ts">
import { skillNames, findingNames, moveNames, type LearningSignal, type LearningSummary } from "../../api/learningPlan";

defineProps<{ path: LearningSummary[]; preview?: boolean }>();
defineEmits<{ inspect: [item: LearningSignal] }>();
</script>

<template>
  <details v-if="path.length" class="learning-path">
    <summary>{{ preview ? "将参考的辅导记录" : "我的学习变化" }} · {{ path.length }} 个环节</summary>
    <div v-for="item in path" :key="item.skill" class="signal">
      <strong>{{ skillNames[item.skill] }}</strong>
      <span>{{ findingNames[item.latest] }}</span>
      <small v-if="item.last_difficulty && item.latest === 'reasoned'">之前曾卡住，可以换个条件再验证。</small>
      <small v-else-if="item.last_reasoned && ['stuck', 'error'].includes(item.latest)">之前说清过，这次值得再核对。</small>
      <div v-for="(counts, move) in item.responses" :key="move" class="response">
        {{ moveNames[move] }}后
        <span v-for="(count, finding) in counts" :key="finding">{{ findingNames[finding] }} × {{ count }}</span>
      </div>
      <small v-if="item.try_first">上次用「{{ moveNames[item.try_first] }}」后说清了理由，再卡住时可优先试试。</small>
      <small v-if="item.change_from?.length">用「{{ item.change_from.map(m => moveNames[m]).join('、') }}」后仍有困难，可以换种方式。</small>
      <button v-if="!preview && 'turn_id' in item" type="button" @click="$emit('inspect', item as LearningSignal)">核对最近一次回应</button>
    </div>
    <small>根据本项连续辅导中的笔记与回应整理。判断可能有误，不计成绩。更正自评会更新记录，留空笔记可断开更早的辅导记录。</small>
  </details>
</template>

<style scoped>
.learning-path { margin-block: 8px; line-height: 1.6; font-size: 14px; }
summary, button { cursor: pointer; color: var(--color-brand-strong); padding: 6px 0; }
.signal { padding: 10px 12px; background: var(--color-surface); border-left: 3px solid var(--color-brand);
  margin-block: 5px; display: flex; flex-wrap: wrap; align-items: baseline; gap: 3px 12px; }
.response, small { flex-basis: 100%; color: var(--color-ink-soft); font-size: 13px; }
.response span { margin-left: 6px; }
button { border: none; background: none; font: inherit; }
</style>
