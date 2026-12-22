<script setup lang="ts">
import RememberTopic from "./RememberTopic.vue";
import { watch } from "vue";
import { useAttempt } from "./useAttempt";
import type { StudyAttempt } from "../../api/study";
const props = defineProps<{
  allowPlan?: boolean; userId?: number; taskId: string; sessionId: string; runId: string; artifactId: string; questionIndex: number;
  sourceRevision?: number; attempt?: StudyAttempt;
}>();
const emit = defineEmits<{ saved: [attempt: StudyAttempt]; draftChange: [dirty: boolean]; pendingChange: [pending: boolean]; accessFailure: [] }>();
const { answer: text, latest, dirty, canSubmit, saving, checking, message, pending, submit, reconcile,
  showHistory, loadingHistory, history, nextBefore } = useAttempt(props, false, row => {
    emit("saved", row);
  }, () => emit("accessFailure"), value => !!value.trim() && value.length <= 4000);
watch(() => !!pending.value, value => emit("pendingChange", value), { immediate: true });
watch(dirty, value => emit("draftChange", value), { immediate: true });
defineExpose({ showHistory });
</script>

<template>
  <div class="practice-answer">
    <el-input v-model="text" type="textarea" :rows="3" maxlength="4000" :disabled="saving" placeholder="写下你的理解，然后保存作答。" :aria-label="`第 ${questionIndex + 1} 题作答`" />
    <div class="answer-actions">
      <el-button type="primary" :disabled="!canSubmit" :loading="saving" @click="submit">{{ checking ? '正在核对…' : pending && !saving && pending.submitted === text ? '重试提交' : '保存作答' }}</el-button>
      <span role="status">{{ pending ? '提交待确认' : dirty ? '有尚未保存的修改' : latest ? `已保存第 ${latest.version} 版` : '尚未作答' }}</span>
      <el-button v-if="latest" text :loading="loadingHistory" @click="showHistory()">修改记录</el-button>
    </div>
    <details v-if="pending && pending.submitted !== text" class="submitted-answer">
      <summary>查看上次提交的内容 · 当前修改还未提交</summary><p>{{ pending.submitted }}</p>
    </details>
    <p v-if="message" role="status">{{ message }}
      <button v-if="pending && !saving" type="button" @click="reconcile">核对提交状态</button>
    </p>
    <div v-if="history" class="answer-history">
      <h4>已保存的作答</h4>
      <article v-for="entry in history" :key="entry.attempt_id"><strong>第 {{ entry.version }} 版</strong><p>{{ entry.answer_text }}</p>
        <RememberTopic v-if="allowPlan && !pending && latest?.attempt_id !== entry.attempt_id" :attempt="entry" :revision="sourceRevision" />
      </article>
      <el-button v-if="nextBefore" :loading="loadingHistory" @click="showHistory(true)">更早的修改</el-button>
    </div>
  </div>
</template>

<style scoped>
.submitted-answer { color: var(--color-ink-soft); font-size: 14px; }
.submitted-answer summary { cursor: pointer; }
.submitted-answer p { white-space: pre-wrap; overflow-wrap: anywhere; }

.practice-answer { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
.answer-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.answer-actions span { color: var(--color-ink-soft); font-size: 13px; }
.answer-history { padding: 12px; background: var(--color-canvas); border-radius: var(--radius-md); }
p { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; }
</style>
