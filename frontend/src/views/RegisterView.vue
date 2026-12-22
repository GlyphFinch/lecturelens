<script setup lang="ts">
import { reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { toReadableAuthError } from "../api/auth";
import { useAuthStore } from "../stores/auth";
import { validateRegisterForm } from "../utils/authFormValidation";

const router = useRouter();
const authStore = useAuthStore();
const errorMessage = ref("");

const form = reactive({
  email: "",
  password: "",
});

async function submitRegister() {
  const validationError = validateRegisterForm(form);
  if (validationError) {
    errorMessage.value = validationError;
    return;
  }

  errorMessage.value = "";
  try {
    await authStore.register({
      email: form.email.trim(),
      password: form.password,
    });
    ElMessage.success("注册成功，请登录");
    await router.push({
      path: "/login",
      query: { redirect: "/upload" },
    });
  } catch (error) {
    errorMessage.value = toReadableAuthError(error);
  }
}
</script>

<template>
  <main class="auth-page">
    <section class="auth-panel" aria-labelledby="register-title">
      <div class="auth-panel__header">
        <img src="/favicon.svg" width="44" height="44" alt="" />
        <h1 id="register-title">创建账号</h1>
        <p>上传你的第一堂课，边看视频边提问。</p>
      </div>

      <el-alert
        v-if="errorMessage"
        :closable="false"
        :title="errorMessage"
        show-icon
        type="error"
      />

      <el-form class="auth-form" label-position="top" @submit.prevent="submitRegister">
        <el-form-item label="邮箱">
          <el-input
            v-model="form.email"
            autocomplete="email"
            placeholder="you@example.com"
            size="large"
          />
        </el-form-item>
        <el-form-item label="密码">
          <el-input
            v-model="form.password"
            autocomplete="new-password"
            placeholder="至少 8 位，包含字母和数字"
            show-password
            size="large"
            type="password"
          />
        </el-form-item>
        <p class="auth-form__rule">密码至少 8 位，并同时包含字母和数字。</p>
        <el-button
          class="auth-form__submit"
          :loading="authStore.loading"
          native-type="submit"
          size="large"
          type="primary"
        >
          创建账号
        </el-button>
      </el-form>

      <div class="auth-panel__footer">
        <p>已有账号？<RouterLink to="/login">登录</RouterLink></p>
        <RouterLink to="/">返回首页</RouterLink>
      </div>
    </section>
  </main>
</template>

<style scoped src="../styles/auth.css"></style>
