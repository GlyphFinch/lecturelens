<script setup lang="ts">
import { computed, onBeforeUnmount, onDeactivated, ref, shallowRef } from "vue";
import { Close, Lock } from "@element-plus/icons-vue";
import { modelCommand, modelError, type ModelCatalog, type ModelConnection } from "../../api/models";
import SparkIcon from "../ui/SparkIcon.vue";

const emit = defineEmits<{ configured: []; pause: [] }>();
const model = "deepseek-flash";
const base = "https://api.deepseek.com";
const dialog = ref<HTMLDialogElement>();
const catalog = shallowRef<ModelCatalog>();
const connection = ref("");
const credential = ref("");
const busy = ref(false);
const error = ref("");
let epoch = 0;

function compatible(c: ModelConnection) {
  return c.enabled && c.has_key && c.model_ids.includes(model) && [base, base + "/v1"].includes(c.base_url);
}
const existing = computed(() => catalog.value?.connections.filter(compatible) ?? []);
const keepReview = computed(() => catalog.value?.bindings.review.connection_id || catalog.value?.environment.available);

function reset() {
  ++epoch;
  catalog.value = undefined;
  credential.value = "";
  connection.value = "";
  busy.value = false;
  error.value = "";
}
function close() {
  reset();
  if (dialog.value?.open) dialog.value.close();
}
onBeforeUnmount(close);
onDeactivated(close);
async function open() {
  reset();
  emit("pause");
  dialog.value?.showModal();
  const ticket = epoch;
  busy.value = true;
  try {
    const data = await modelCommand({ operation: "LIST" });
    if (ticket !== epoch) return;
    catalog.value = data;
    connection.value = existing.value[0]?.connection_id ?? "";
  } catch {
    if (ticket === epoch) error.value = "无法读取个人连接。请关闭后重新打开。";
  } finally {
    if (ticket === epoch) busy.value = false;
  }
}

async function save() {
  if (busy.value || !catalog.value || (!connection.value && !credential.value.trim())) return;
  const ticket = epoch;
  const before = catalog.value;
  busy.value = true;
  error.value = "";
  try {
    let id = connection.value;
    if (!id) {
      const result = await modelCommand<{ connection_id: string }>({ operation: "SAVE", connection: {
        name: "课程助手 · DeepSeek", base_url: base, enabled: true, model_ids: [model], api_key: credential.value.trim(),
      } });
      if (ticket !== epoch) return;
      credential.value = "";
      id = result.connection_id;
    }
    // A learner may also have the model settings page open. Re-read before
    // changing routes and never repeat a write after an uncertain response.
    const now = await modelCommand({ operation: "LIST" });
    if (ticket !== epoch) return;
    if (JSON.stringify(before.bindings) !== JSON.stringify(now.bindings) ||
        !now.connections.some(c => c.connection_id === id && compatible(c))) {
      error.value = "连接或用途已变更。请重新打开，核对后再选择。";
      catalog.value = undefined;
      return;
    }
    const decision = { connection_id: id, model };
    const review = keepReview.value ? now.bindings.review : decision;
    const result = await modelCommand<{ saved: boolean }>({ operation: "ROUTE", bindings: { decision, review } });
    if (ticket !== epoch) return;
    if (!result.saved) throw new Error("MODEL_BINDING_INVALID");
    close();
    emit("configured");
  } catch (reason) {
    if (ticket !== epoch) return;
    catalog.value = undefined;
    credential.value = "";
    error.value = modelError(reason, "还无法确认设置结果。请重新打开核对已有连接，或前往模型管理查看。");
  } finally {
    if (ticket === epoch) busy.value = false;
  }
}
</script>

<template>
  <button type="button" class="launch" @click="open">连接个人 DeepSeek</button>
  <Teleport to="body">
    <dialog ref="dialog" aria-labelledby="connect-title" @cancel.prevent="close">
      <form @submit.prevent="save">
        <header>
          <SparkIcon />
          <h2 id="connect-title">连接个人 DeepSeek</h2>
          <button type="button" aria-label="关闭模型设置" @click="close"><Close width="18" /></button>
        </header>
        <p v-if="error" role="alert">{{ error }}</p>
        <p v-else-if="!catalog" role="status">正在核对已保存的连接…</p>
        <template v-else>
          <p>使用 <strong>{{ model }}</strong> 回答课程问题。提问时，问题、相关课程内容和你同意发送的画面会交给 DeepSeek，费用由你的账户承担。</p>
          <label v-if="existing.length">选择连接
            <select v-model="connection" :disabled="busy">
              <option v-for="item in existing" :key="item.connection_id" :value="item.connection_id">{{ item.name }} · {{ item.base_url }}</option>
              <option value="">添加新连接</option>
            </select>
          </label>
          <template v-if="!connection">
            <label>DeepSeek API Key
              <input v-model="credential" required type="password" autocomplete="new-password"
                autocapitalize="none" spellcheck="false" :disabled="busy" placeholder="粘贴个人密钥" />
            </label>
            <small><Lock width="15" aria-hidden="true" />服务端加密保存 · api.deepseek.com</small>
          </template>
          <p class="impact">将{{ catalog.bindings.decision.connection_id ? "更换" : "设置" }}新任务的决策模型{{ keepReview ? "，保留原复核设置" : "和练习复核模型" }}。保存时不会调用模型。</p>
        </template>
        <footer>
          <RouterLink to="/settings/models" @click="close">模型管理</RouterLink>
          <button v-if="catalog" type="submit" :disabled="busy || (!connection && !credential.trim())">
            {{ busy ? "正在保存…" : "保存并返回课程" }}
          </button>
          <button v-else-if="error" type="button" @click="close">返回课程</button>
        </footer>
      </form>
    </dialog>
  </Teleport>
</template>

<style scoped>
.launch { font: inherit; font-weight: 650; cursor: pointer; border: 0; border-bottom: 1px solid; color: var(--color-brand-strong); padding: 2px 0; background: none; }
dialog { border: 1px solid var(--color-border); border-radius: 18px; padding: 0; color: var(--color-ink); background: var(--color-surface); width: min(430px, 92vw); max-height: 90dvh; box-shadow: 0 20px 80px #0b182d2c; }
dialog::backdrop { background: #08183172; }
form { padding: clamp(18px, 5vw, 26px); display: grid; gap: 16px; font-size: 14px; line-height: 1.6; }
header, footer, small { display: flex; align-items: center; gap: 9px; }
header { color: var(--color-brand-strong); }
h2 { font-size: 19px; color: var(--color-ink); }
p, h2 { margin: 0; }
p, small { color: var(--color-ink-soft); }
p[role=alert] { color: var(--color-danger); }
label { font-weight: 650; display: grid; gap: 6px; min-width: 0; }
input, select, button { font: inherit; color: inherit; border-radius: var(--radius-md); }
input, select { box-sizing: border-box; width: 100%; font-size: 16px; background: transparent; border: 1px solid var(--color-border); padding: 9px 12px; font-weight: 400; }
small { margin-top: -9px; font-size: 12px; }
button { display: inline-flex; justify-content: center; align-items: center; background: transparent; border: 0; margin-left: auto; padding: 10px; cursor: pointer; }
.impact { font-size: 13px; padding: 12px; background: var(--color-brand-soft); border-radius: var(--radius-md); }
footer a { color: var(--color-brand-strong); }
footer button { background: var(--color-brand); color: white; font-weight: 650; padding: 10px 16px; }
button:disabled { cursor: default; opacity: .55; }
</style>
