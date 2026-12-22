import { computed, inject, onBeforeUnmount, provide, ref, watch, type InjectionKey, type Ref } from "vue";
import { readFilmstrip, type Filmstrip } from "../../api/tutorFrame";

// The paused opening and picker share one in-memory overview. Images never
// enter a route, persistent draft, transcript or model request from the browser.
function createStrip(task: Ref<string>, owner: Ref<number | undefined>, revision: Ref<number | undefined>) {
  const scope = computed(() => owner.value && revision.value !== undefined && task.value
    ? JSON.stringify([owner.value, task.value, revision.value]) : "");
  const previewAt = ref<number>();
  let overview: Promise<Filmstrip> | undefined;
  let controller: AbortController | undefined;

  function clear() {
    previewAt.value = undefined;
    controller?.abort();
    controller = undefined;
    overview = undefined;
  }
  function load(): Promise<Filmstrip> {
    if (!scope.value || revision.value === undefined) return Promise.reject(new Error("课程已更新"));
    if (!overview) {
      const request = controller = new AbortController();
      overview = readFilmstrip(task.value, revision.value, request.signal).catch(error => {
        if (controller === request) overview = undefined;
        throw error;
      });
    }
    return overview;
  }
  watch(scope, clear, { flush: "sync" });
  onBeforeUnmount(clear);
  return { load, scope, previewAt };
}

const key: InjectionKey<ReturnType<typeof createStrip>> = Symbol("course-filmstrip");
export function provideStrip(...args: Parameters<typeof createStrip>) {
  const strip = createStrip(...args);
  provide(key, strip);
  return strip;
}
export function useStrip() { return inject(key, undefined); }

export function blankOpening(video: HTMLVideoElement) {
  if (video.currentTime || !video.paused || !video.videoWidth || !video.videoHeight) return false;
  try {
    // Test the first decoded frame on a tiny grid. Near-black fade-ins need
    // a cover. A nonblank opening or an inaccessible canvas keeps native video.
    const canvas = document.createElement("canvas");
    canvas.width = 16;
    canvas.height = 9;
    const ctx = canvas.getContext("2d");
    if (!ctx) return false;
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    return pixels.every((channel, i) => i % 4 === 3 || channel < 24);
  } catch { return false; }
}
