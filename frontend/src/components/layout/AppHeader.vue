<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Back, Close, Expand, TopRight } from "@element-plus/icons-vue";
import { useRoute, useRouter } from "vue-router";
import { round3Course, round3Enabled } from "../../api/round3Demo";
import { entry } from "../../entry";
import { useAppStore } from "../../stores/app";
import { useAuthStore } from "../../stores/auth";

const route = useRoute();
const router = useRouter();
const appStore = useAppStore();
const authStore = useAuthStore();
const mobileOpen = ref(false);
const menuButton = ref<HTMLButtonElement>();
function closeMenu() {
  if (!mobileOpen.value) return;
  mobileOpen.value = false;
  menuButton.value?.focus();
}
const lessonHeader = computed(() => route.name === "task-detail" && !["classic", "continuous"].includes(String(route.query.layout)));
const github = "https://github.com/a27497/lecturelens";

const navItems = computed(() =>
  authStore.isAuthenticated
    ? [
        { label: "我的课程", to: "/tasks" },
        ...(route.path === "/tasks" ? [] : [{ label: "上传课程", to: "/upload" }]),
        ...(route.path === "/tasks" ? [] : [{ label: "模型管理", to: "/settings/models" }]),
        ...(authStore.isAdmin ? [{ label: "系统模型", to: "/admin/settings/models" }] : []),
      ]
    : [],
);

watch(() => authStore.isAuthenticated, async authenticated => {
  if (authenticated) {
    try { await authStore.loadCurrentUser(); }
    catch { /* The API session boundary handles expired authentication. */ }
  }
}, { immediate: true });

watch(
  () => route.fullPath,
  () => {
    mobileOpen.value = false;
  },
);

function leaveHeader(event: FocusEvent) {
  if (event.relatedTarget && !(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node)) {
    mobileOpen.value = false;
  }
}
function logout() {
  authStore.logout();
  void router.push("/");
}
</script>

<template>
  <header class="app-header" @keydown.esc="closeMenu" @focusout="leaveHeader" :class="{ 'app-header--lesson': lessonHeader }">
    <div class="app-header__inner">
      <RouterLink v-if="lessonHeader" class="lesson-header-back" to="/tasks" aria-label="返回课程库"><Back width="18" aria-hidden="true" /> <span>课程库</span></RouterLink>
      <RouterLink class="app-header__brand" :to="authStore.isAuthenticated ? '/tasks' : '/'" :aria-label="authStore.isAuthenticated ? 'LectureLens 我的课程' : 'LectureLens 首页'">
        <img class="lesson-logo" src="/favicon.svg" width="36" height="36" alt="" />{{ appStore.appName }}
      </RouterLink>

      <span v-if="lessonHeader && round3Course && round3Course.taskId === route.params.taskId" class="lesson-header-series">{{ round3Course.series }}</span>
      <nav v-if="!lessonHeader" class="app-header__nav" aria-label="主导航">
        <template v-if="authStore.isAuthenticated">
          <RouterLink v-for="item in navItems" :key="item.to" :to="item.to">{{ item.label }}</RouterLink>
        </template>
        <template v-else>
          <RouterLink to="/#preview">互动示例</RouterLink>
          <RouterLink to="/#product">学习方式</RouterLink>
          <RouterLink to="/#engineering">技术原理</RouterLink>
          <a :href="github" target="_blank" rel="noopener noreferrer">GitHub <TopRight width="14" aria-hidden="true" /></a>
        </template>
      </nav>

      <span v-if="round3Enabled" class="demo-badge">合成演示</span>
      <div v-if="!lessonHeader" class="app-header__account">
        <template v-if="authStore.isAuthenticated">
          <span v-if="!round3Enabled" class="app-header__email" :title="authStore.displayEmail">
            {{ authStore.displayEmail }}
          </span>
          <button class="app-header__text-button" type="button" @click="logout">退出</button>
        </template>
        <template v-else>
          <RouterLink class="app-header__login" to="/login">登录</RouterLink>
          <RouterLink class="app-header__register" :to="entry.to">{{ entry.label }}</RouterLink>
        </template>
      </div>

      <button
        v-if="!lessonHeader" ref="menuButton" class="app-header__menu-button"
        type="button"
        :aria-expanded="mobileOpen"
        aria-controls="mobile-navigation"
        :aria-label="mobileOpen ? '关闭导航' : '打开导航'"
        @click="mobileOpen = !mobileOpen"
      >
        <el-icon :size="20">
          <Close v-if="mobileOpen" />
          <Expand v-else />
        </el-icon>
      </button>
    </div>

    <div v-if="mobileOpen" class="menu-scrim" aria-hidden="true" @click="closeMenu" />
    <nav v-if="mobileOpen" @click="mobileOpen = false" id="mobile-navigation" class="app-header__mobile" aria-label="移动端导航">
      <template v-if="authStore.isAuthenticated">
        <RouterLink v-for="item in navItems" :key="item.to" :to="item.to">{{ item.label }}</RouterLink>
      </template>
      <template v-else>
        <RouterLink to="/#preview">互动示例</RouterLink>
        <RouterLink to="/#product">学习方式</RouterLink>
        <RouterLink to="/#engineering">技术原理</RouterLink>
        <a :href="github" target="_blank" rel="noopener noreferrer">GitHub ↗</a>
      </template>
      <template v-if="authStore.isAuthenticated">
        <span v-if="!round3Enabled" class="app-header__mobile-email">{{ authStore.displayEmail }}</span>
        <button type="button" @click="logout">退出登录</button>
      </template>
      <template v-else>
        <RouterLink to="/login">登录</RouterLink>
        <RouterLink class="app-header__mobile-demo" :to="entry.to">{{ entry.label }}</RouterLink>
      </template>
    </nav>
  </header>
</template>

<style scoped>
.app-header {
  position: sticky;
  z-index: 30;
  top: 0;
  border-bottom: 1px solid var(--color-border);
  background: rgb(255 255 255 / 92%);
  backdrop-filter: blur(12px);
}

.app-header__inner {
  display: grid;
  grid-template-columns: minmax(130px, 1fr) auto minmax(130px, 1fr);
  align-items: center;
  width: min(calc(100% - 9vw), var(--content-width));
  height: var(--header-height);
  margin: 0 auto;
}

.app-header__brand {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  justify-self: start;
  color: var(--color-ink);
  font-size: 21px;
  font-weight: 760;
  letter-spacing: -0.045em;
  text-decoration: none;
}

.app-header__nav,
.app-header__account {
  display: flex;
  align-items: center;
  gap: 32px;
}

.app-header__nav a,
.app-header__login,
.app-header__text-button {
  color: var(--color-ink-soft);
  font-size: 14px;
  font-weight: 600;
  text-decoration: none;
}

.app-header__nav a.router-link-active:not([href*="#"]) {
  color: var(--color-ink);
  font-weight: 720;
}

.app-header__account {
  justify-self: end;
  gap: 24px;
}

.app-header__email {
  max-width: 14vw;
  color: var(--color-ink-muted);
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.app-header__text-button {
  padding: 0;
  border: 0;
  background: transparent;
  cursor: pointer;
}

.app-header__register {
  display: inline-flex;
  align-items: center;
  min-height: 38px;
  padding: 0 18px;
  border-radius: var(--radius-sm);
  background: var(--color-brand);
  color: #ffffff;
  font-size: 14px;
  font-weight: 650;
  text-decoration: none;
  gap: 10px;
}

.app-header__menu-button,
.menu-scrim,
.app-header__mobile {
  display: none;
}

@media (max-width: 900px) {
  .app-header__inner {
    grid-template-columns: 1fr auto;
    width: min(calc(100% - 32px), 1360px);
  }

  .app-header__nav,
  .app-header__account {
    display: none;
  }

  .app-header__menu-button {
    display: inline-grid;
    width: 44px;
    height: 44px;
    padding: 0;
    place-items: center;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    color: var(--color-ink);
    cursor: pointer;
  }

  .app-header__mobile {
    display: grid;
    gap: 2px;
    padding: 8px 16px 16px;
    border-top: 1px solid var(--color-border);
    background: var(--color-surface);
  }

  .app-header__mobile a,
  .app-header__mobile button,
  .app-header__mobile-email {
    width: 100%;
    padding: 12px;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-ink-soft);
    font-size: 15px;
    text-align: left;
    text-decoration: none;
  }

  .app-header__mobile a.router-link-active:not([href*="#"]) {
    background: var(--color-brand-soft);
    color: var(--color-brand-strong);
  }

  .app-header__mobile-demo {
    margin-top: 8px;
    background: var(--color-brand-strong) !important;
    color: #fff !important;
    font-weight: 700;
  }


  .app-header__mobile button {
    cursor: pointer;
  }

  .app-header__mobile-email {
    color: var(--color-ink-muted);
    overflow-wrap: anywhere;
  }
}

.app-header--lesson .app-header__inner { display: flex; gap: 26px; width: min(var(--content-width), calc(100% - 96px)); }
.app-header--lesson .app-header__brand { order: -1; }
.lesson-header-series { border-inline-start: 1px solid var(--color-border); padding-inline-start: 18px; font-size: 14px; color: var(--color-ink-soft); }
.lesson-header-back { display: inline-flex; justify-content: center; align-items: center; gap: 6px; border-radius: 10px; min-height: 44px; font-size: 14px; color: var(--color-ink-soft); text-decoration: none; }
.demo-badge { color: var(--color-ink-soft); font-size: 12px; white-space: nowrap; }
.demo-badge::before { content: '●'; margin-inline-end: 6px; color: var(--color-brand); font-size: 9px; vertical-align: 1px; }
.app-header--lesson .demo-badge { margin-inline-start: auto; }
.app-header:not(.app-header--lesson) .app-header__inner:has(.demo-badge) { display: flex; justify-content: space-between; gap: 10px; }
@media (max-width: 1024px) {
  .app-header--lesson .app-header__inner { height: var(--lesson-mobile-header-height); width: min(720px, calc(100% - 28px)); gap: 12px; }
  .app-header--lesson .app-header__brand { order: 0; font-size: 16px; }
  .app-header--lesson .lesson-logo { width: 29px; height: 29px; }
  .lesson-header-back { flex: none; width: 44px; margin-inline: -11px -6px; }
  .lesson-header-back:active { background: var(--color-brand-soft); }
  .lesson-header-back span, .lesson-header-series { display: none; }
}
.app-header__nav a { display: inline-flex; align-items: center; gap: 3px; min-height: 40px; }
.app-header__nav a:hover, .app-header__text-button:hover, .lesson-header-back:hover, .app-header__login:hover { color: var(--color-brand); }
.app-header__register:hover { background: var(--color-brand-strong); }
.app-header__mobile { position: absolute; inset: 100% 0 auto; box-shadow: var(--shadow-float); max-height: calc(100dvh - var(--header-height)); overflow: auto; }
@media (max-width: 900px) {
  .menu-scrim { display: block; position: absolute; top: 100%; width: 100%; height: calc(100dvh - var(--header-height)); background: #11213b33; }
  .app-header__menu-button { border: 0; background: transparent; }
  .app-header__brand { font-size: 19px; }
  .lesson-logo { width: 31px; height: 31px; }
}
</style>
