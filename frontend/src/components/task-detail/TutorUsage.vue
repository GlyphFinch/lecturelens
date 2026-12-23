<script setup lang="ts">
import { computed, onBeforeUnmount, onDeactivated, ref } from "vue";
import { Close } from "@element-plus/icons-vue";
import type { PersonalTutor } from "../../api/tutor";

const props = defineProps<{ account: PersonalTutor; unavailable?: boolean }>();
const dialog = ref<HTMLDialogElement>();
const usage = computed(() => props.account.today);
const remainingLabel = computed(() => props.account.investigation_calls
  ? `今日还可调用 ${props.account.remaining} 次` : `今日还可问 ${props.account.remaining} 次`);
const estimated = computed(() => {
  const amount = (usage.value?.peak_nano_usd ?? 0) / 1_000_000_000;
  return amount > 0 && amount < 0.0001 ? "低于 $0.0001" : "$" + amount.toFixed(4);
});
function close() {
  if (dialog.value?.open) dialog.value.close();
}
onBeforeUnmount(close);
onDeactivated(close);
</script>

<template>
  <template v-if="usage">
    <button type="button" class="usage-link" aria-haspopup="dialog" @click="dialog?.showModal()">
      {{ unavailable ? "查看用量" : remainingLabel }}
    </button>
    <Teleport to="body">
      <dialog ref="dialog" aria-label="课程助手用量">
        <header>
          <h2>课程助手用量</h2>
          <button type="button" aria-label="关闭用量" @click="close"><Close width="19" aria-hidden="true" /></button>
        </header>
        <p>{{ usage.utc_date }} UTC · 个人 DeepSeek</p>
        <dl>
          <div><dt>已占用次数</dt><dd>{{ usage.reserved }} 次</dd></div>
          <div><dt>已发起请求</dt><dd>{{ usage.dispatched }} 次</dd></div>
          <div><dt>已收到用量</dt><dd>{{ usage.reported }} 次</dd></div>
          <template v-if="usage.reported">
            <div><dt>输入和输出合计</dt><dd>{{ usage.tokens.toLocaleString("zh-CN") }} tokens</dd></div>
            <div><dt>已回报部分的费用估算</dt><dd>{{ estimated }}</dd></div>
          </template>
        </dl>
        <p v-if="usage.dispatched > usage.reported" role="status">有 {{ usage.dispatched - usage.reported }} 次请求的用量和费用未知。请勿重复发送。</p>
        <p v-else-if="account.unsettled" role="status">有请求待核对，暂时不能发起新提问。</p>
        <p>每天 UTC 零点恢复次数。每次模型调用单独预留，取消或回复未通过检查也可能占用次数。</p>
        <p v-if="account.investigation_calls">普通提问调用一次模型。选择查证后，助手可按需补读原文或核算，最多调用 {{ account.investigation_calls }} 次。勾选自动找画面才会自行选图。</p>
        <p v-if="usage.reported">按请求记录的高峰费率估算美元费用，计入缓存命中。实际扣费以供应商账单为准。</p>
        <p>统计你在所有课程的问答和计划讲解。课程处理、生成练习等另计。</p>
      </dialog>
    </Teleport>
  </template>
  <template v-else-if="!unavailable">{{ remainingLabel }}</template>
</template>

<style scoped>
.usage-link { font: inherit; font-weight: 600; white-space: nowrap; text-decoration: underline; text-underline-offset: 3px; }
button { border: 0; background: transparent; cursor: pointer; color: var(--color-brand-strong); }
dialog { box-sizing: border-box; border: 1px solid var(--color-border); border-radius: 18px; padding: clamp(18px, 5vw, 26px); color: var(--color-ink); background: var(--color-surface); width: min(410px, 92vw); max-height: 90dvh; box-shadow: 0 20px 80px #0b182d2c; font-size: 14px; line-height: 1.6; }
dialog::backdrop { background: #08183172; }
header, dl div { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
header button { display: grid; place-items: center; width: 40px; height: 40px; margin: -4px -8px -4px 0; }
h2 { font-size: 19px; margin: 0; }
p { margin: 8px 0 0; color: var(--color-ink-soft); }
p[role=status] { color: var(--color-danger); }
dl { border-block: 1px solid var(--color-border); padding-block: 10px; }
dl div { padding-block: 5px; }
dd { margin: 0; font-weight: 650; font-variant-numeric: tabular-nums; text-align: right; }
</style>
