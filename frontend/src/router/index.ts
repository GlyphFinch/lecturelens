import { createRouter, createWebHistory } from "vue-router";
import { enterRound3, round3Enabled } from "../api/round3Demo";
import { useAuthStore } from "../stores/auth";

export const router = createRouter({
  history: createWebHistory(),
  scrollBehavior(to, from, saved) {
    if (to.name === "home" && ["#preview", "#product", "#engineering"].includes(to.hash)) {
      return { el: to.hash, top: document.querySelector("header")?.offsetHeight ?? 0 };
    }
    // Playback coordinates and learning tabs manage their own scroll and focus.
    if (to.path === from.path && to.hash === from.hash) return false;
    return saved ?? { top: 0 };
  },
  routes: [
    { path: "/admin/settings/models", name: "admin-models", component: () => import("../views/AdminModelManagementView.vue"), meta: { requiresAuth: true, requiresAdmin: true } },
    { path: "/demo", name: "recruiter-demo", component: () => import("../views/RecruiterDemoView.vue") },
    { path: "/settings/models", name: "models", component: () => import("../views/ModelManagementView.vue"), meta: { requiresAuth: true } },
    {
      path: "/",
      name: "home",
      component: () => import("../pages/Home.vue"),
    },
    {
      path: "/login",
      name: "login",
      component: () => import("../views/LoginView.vue"),
      meta: { guestOnly: true },
    },
    {
      path: "/register",
      name: "register",
      component: () => import("../views/RegisterView.vue"),
      meta: { guestOnly: true },
    },
    {
      path: "/upload",
      name: "upload",
      component: () => import("../views/UploadView.vue"),
      meta: { requiresAuth: true },
    },
    {
      path: "/tasks",
      name: "tasks",
      component: () => import("../views/TaskListView.vue"),
      meta: { requiresAuth: true },
    },
    {
      path: "/tasks/:taskId",
      name: "task-detail",
      component: () => import("../views/TaskDetailView.vue"),
      meta: { requiresAuth: true },
    },
  ],
});

router.beforeEach(async (to) => {
  const authStore = useAuthStore();
  if (round3Enabled && to.meta.requiresAuth && !authStore.isAuthenticated && /^\/tasks(?:\/|$)/.test(to.path)) {
    try { authStore.acceptSession(await enterRound3()); }
    catch { /* The login form remains available if the local fixture is still starting. */ }
  }
  const isAuthenticated = authStore.isAuthenticated;

  if (to.path === "/" && isAuthenticated) return { path: "/tasks" };

  if (to.meta.requiresAuth && !isAuthenticated) {
    return {
      path: "/login",
      query: { redirect: to.fullPath },
    };
  }

  if (to.meta.requiresAdmin) {
    try { await authStore.loadCurrentUser(true); }
    catch { return { path: "/tasks" }; }
    if (!authStore.isAdmin) return { path: "/tasks" };
  }

  if (to.meta.guestOnly && isAuthenticated) {
    const redirect = typeof to.query.redirect === "string" ? to.query.redirect : "/tasks";
    return redirect;
  }

  return true;
});
