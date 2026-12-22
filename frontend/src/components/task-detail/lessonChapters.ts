import { inject, provide, ref, watch, type InjectionKey, type Ref } from "vue";
import { fetchCourseChapters, generateCourseChapters, toReadableCourseChapterError } from "../../api/chapters";
import type { CourseChapterResponse } from "../../types/chapter";

// The reader and guide share the same request, including generation in progress.
function chapterStore(taskId: Ref<string>) {
  const chapters = ref<CourseChapterResponse[]>([]);
  const loading = ref(false);
  const generating = ref(false);
  const errorMessage = ref("");
  const requestVersion = ref(0);

  watch(taskId, () => {
    requestVersion.value += 1;
    chapters.value = [];
    loading.value = false;
    generating.value = false;
    errorMessage.value = "";
    void loadChapters();
  }, { immediate: true });

  async function loadChapters() {
    const currentTaskId = taskId.value;
    if (!currentTaskId || loading.value || generating.value) return;
    const version = requestVersion.value + 1;
    requestVersion.value = version;
    loading.value = true;
    errorMessage.value = "";
    try {
      const nextChapters = await fetchCourseChapters(currentTaskId);
      if (version !== requestVersion.value || taskId.value !== currentTaskId) return;
      chapters.value = nextChapters;
    } catch (error) {
      if (version === requestVersion.value && taskId.value === currentTaskId) errorMessage.value = toReadableCourseChapterError(error);
    } finally {
      if (version === requestVersion.value && taskId.value === currentTaskId) loading.value = false;
    }
  }

  async function generateChapters() {
    const currentTaskId = taskId.value;
    if (!currentTaskId || generating.value || loading.value) return;
    const version = requestVersion.value + 1;
    requestVersion.value = version;
    generating.value = true;
    errorMessage.value = "";
    try {
      const nextChapters = await generateCourseChapters(currentTaskId);
      if (version !== requestVersion.value || taskId.value !== currentTaskId) return;
      chapters.value = nextChapters;
      if (nextChapters.length === 0) {
        errorMessage.value = "课程证据不足，暂时无法生成章节。";
      }
    } catch (error) {
      if (version === requestVersion.value && taskId.value === currentTaskId) errorMessage.value = toReadableCourseChapterError(error);
    } finally {
      if (version === requestVersion.value && taskId.value === currentTaskId) generating.value = false;
    }
  }

  return { chapters, loading, generating, errorMessage, loadChapters, generateChapters };
}

const key: InjectionKey<ReturnType<typeof chapterStore>> = Symbol("lesson chapters");

export function provideChapters(taskId: Ref<string>) {
  const store = chapterStore(taskId);
  provide(key, store);
  return store;
}

export function useChapters(taskId: Ref<string>, shared = true) {
  return (shared && inject(key, undefined)) || chapterStore(taskId);
}
