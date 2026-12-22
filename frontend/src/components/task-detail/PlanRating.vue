<script setup lang="ts">
import { ref, watch } from "vue";
import { REFLECTION_LIMIT, ratingNames, type Observation } from "../../api/learningPlan";
import { randomUuid } from "../../utils/randomUuid";

const props = defineProps<{ initial?: Observation; draft?: string; submit: string; busy: boolean }>();
const emit = defineEmits<{ save: [record: Observation, key: string]; cancel: [] }>();
const rating = ref(props.initial?.rating);
const note = ref(props.initial?.reflection ?? "");
let key = randomUuid();
watch([rating, note], () => { key = randomUuid(); }, { flush: "sync" });
function save() {
  if (rating.value && !props.busy) emit("save", { rating: rating.value, reflection: note.value.trim() }, key);
}
</script>

<template>
  <form class="rating" @submit.prevent="save">
    <fieldset :disabled="busy">
      <legend>{{ initial ? "更正上次的自评" : "不看提示，能自己讲清楚吗？" }}</legend>
      <div class="ratings">
        <label v-for="(label, name) in ratingNames" :key="name" :class="{ selected: rating === name }">
          <input type="radio" :value="name" v-model="rating" name="recall" />{{ label }}
        </label>
      </div>
      <label class="reflection">卡在哪里，或这次想通了什么？
        <textarea v-model="note" :maxlength="REFLECTION_LIMIT" rows="2" placeholder="选填，留给下次复习" />
      </label>
      <button type="button" class="insert" v-if="draft?.trim() && !note" @click="note = draft">带入这次的回想草稿</button>
      <div class="controls">
        <button class="commit" type="submit" :disabled="busy || !rating">{{ busy ? "保存中…" : submit }}</button>
        <button type="button" @click="emit('cancel')">取消</button>
      </div>
    </fieldset>
  </form>
</template>
<style scoped>
.rating { padding: 15px; background: var(--color-brand-soft); border-radius: 14px; color: var(--color-ink); font-size: 14px; }
fieldset { min-width: 0; padding: 0; border: none; margin: 0; }
legend { font-weight: 700; padding: 0; }
.ratings { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin: 10px 0 14px; }
.ratings label, button { display: flex; align-items: center; justify-content: center; position: relative; cursor: pointer;
  font: inherit; min-height: 40px; padding: 4px; color: inherit; background: white; border: 1px solid var(--color-border); border-radius: 9px; }
.ratings input { position: absolute; inset: 0; opacity: 0; cursor: pointer; margin: 0; }
.ratings label:focus-within { outline: 2px solid var(--color-brand); outline-offset: 1px; }
.ratings .selected, .ratings label:hover { border-color: var(--color-brand); color: var(--color-brand-strong); font-weight: 700; }
.reflection { display: grid; gap: 5px; color: var(--color-ink-soft); }
textarea { resize: vertical; border: 1px solid var(--color-border); padding: 9px; border-radius: 8px; font: inherit; color: var(--color-ink); width: 100%; box-sizing: border-box; }
.controls { display: flex; gap: 10px; margin-top: 10px; }
button { padding: 6px 15px; }
button.insert { padding: 6px 10px; margin: 8px 0; }
button.commit { background: var(--color-brand); color: white; border-color: var(--color-brand); font-weight: 700; }
button:disabled { opacity: .6; cursor: default; }
@media (max-width: 380px) { .ratings { grid-template-columns: repeat(2, 1fr); } }
</style>
