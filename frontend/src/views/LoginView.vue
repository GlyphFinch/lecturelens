<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { toReadableAuthError } from "../api/auth";
import { fetchPublicRuntimeConfiguration } from "../api/runtimeConfiguration";
import { useAuthStore } from "../stores/auth";
import { validateLoginForm } from "../utils/authFormValidation";
import {
  loginCredentialPolicy,
  type LoginCredentialMode,
} from "../utils/loginCredentialPolicy";

const route = useRoute();
const router = useRouter();
const authStore = useAuthStore();
const errorMessage = ref("");
const credentialMode = ref<LoginCredentialMode | "loading">("loading");
const credentialEntryEnabled = reactive({ email: false, password: false });

const form = reactive({
  email: "",
  password: "",
});

const credentialPolicy = computed(() => loginCredentialPolicy(
  credentialMode.value === "demo" ? "demo" : "real",
));

onMounted(async () => {
  let mode: LoginCredentialMode = "real";
  try {
    mode = (await fetchPublicRuntimeConfiguration()).demoMode ? "demo" : "real";
  } catch {
    // A failed mode check must not re-enable Demo credential autofill.
    mode = "real";
  }
  form.email = "";
  form.password = "";
  credentialEntryEnabled.email = false;
  credentialEntryEnabled.password = false;
  credentialMode.value = mode;
});

async function submitLogin() {
  const validationError = validateLoginForm(form);
  if (validationError) {
    errorMessage.value = validationError;
    return;
  }

  errorMessage.value = "";
  try {
    const redirect = typeof route.query.redirect === "string" ? route.query.redirect : "/tasks";
    await authStore.login({
      email: form.email.trim(),
      password: form.password,
    }, redirect);
    ElMessage.success({ message: "登录成功", customClass: "login-success-message" });
    await router.push(redirect);
  } catch (error) {
    errorMessage.value = toReadableAuthError(error);
  }
}
</script>

<style>
.el-message--success.login-success-message {
  pointer-events: none;
  --el-message-bg-color: var(--color-success-surface);
}
.el-message--success.login-success-message :is(.el-message__content, .el-message__icon) {
  color: var(--color-success);
}
</style>

<template>
  <main class="auth-page">
    <section class="auth-panel" aria-labelledby="login-title">
      <div class="auth-panel__header">
        <img src="/favicon.svg" width="44" height="44" alt="" />
        <h1 id="login-title">登录</h1>
        <p>回到课程，继续上次的学习。</p>
      </div>

      <el-alert
        v-if="errorMessage"
        :closable="false"
        :title="errorMessage"
        show-icon
        type="error"
      />

      <el-form
        v-if="credentialMode !== 'loading'"
        :key="credentialMode"
        class="auth-form"
        :autocomplete="credentialPolicy.formAutocomplete"
        label-position="top"
        @submit.prevent="submitLogin"
      >
        <el-form-item label="邮箱">
          <el-input
            v-model="form.email"
            :autocomplete="credentialPolicy.emailAutocomplete"
            :name="credentialPolicy.emailName"
            placeholder="you@example.com"
            :readonly="credentialPolicy.preventInitialAutofill && !credentialEntryEnabled.email"
            size="large"
            @focus="credentialEntryEnabled.email = true"
          />
        </el-form-item>
        <el-form-item label="密码">
          <el-input
            v-model="form.password"
            :autocomplete="credentialPolicy.passwordAutocomplete"
            :name="credentialPolicy.passwordName"
            placeholder="请输入密码"
            :readonly="credentialPolicy.preventInitialAutofill && !credentialEntryEnabled.password"
            show-password
            size="large"
            type="password"
            @focus="credentialEntryEnabled.password = true"
          />
        </el-form-item>
        <el-button
          class="auth-form__submit"
          :loading="authStore.loading"
          native-type="submit"
          size="large"
          type="primary"
        >
          登录
        </el-button>
      </el-form>

      <div class="auth-panel__footer">
        <p>没有账号？<RouterLink to="/register">创建账号</RouterLink></p>
        <RouterLink to="/">返回首页</RouterLink>
      </div>
    </section>
  </main>
</template>

<style scoped src="../styles/auth.css"></style>
