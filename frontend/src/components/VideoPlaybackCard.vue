<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { FullScreen, Mute, VideoPause, VideoPlay } from "@element-plus/icons-vue";
import { blankOpening, useStrip } from "./task-detail/courseFilmstrip";
import type { Thumbnail } from "../api/tutorFrame";
import { createTimeIndex } from "../utils/timeIndex";
import { captionPages } from "../utils/courseCaptions";
import type { SeekRequest } from "./task-detail/courseLocation";
import { readLesson, writeLesson } from "./task-detail/lessonSession";
import { parseVttCues } from "../utils/vtt";
import { formatApiTimestamp, formatSecondsToClock } from "../utils/time";

type SubtitleStatus = "none" | "loading" | "loaded" | "not_found" | "unsupported" | "failed";

const props = defineProps<{
  compact?: boolean;
  lesson?: boolean;
  preferenceKey?: string;
  inactive?: boolean;
  seekRequest?: SeekRequest;
  title: string;
  description?: string;
  playbackUrl: string;
  loading: boolean;
  errorMessage: string;
  expiresAt?: string;
  subtitleTrackUrl?: string;
  subtitleLabel?: string;
  subtitleText?: string;
  captionAt?: (seconds: number) => string;
  subtitleLanguage?: string;
  subtitleStatus?: SubtitleStatus;
  subtitleMessage?: string;
}>();

const emit = defineEmits<{
  position: [milliseconds: number];
  manualSeek: [];
  refresh: [];
}>();

const mediaTime = ref(0);
// Decoded seeks can land a few microseconds before a cue. Use the same
// millisecond for the reader, captions and controls, keeping raw time for reloads.
const positionMs = computed(() => Math.round(mediaTime.value * 1000));
const currentTime = computed(() => positionMs.value / 1000);
const videoErrorMessage = ref("");
const videoRef = ref<HTMLVideoElement | null>(null);
const shell = ref<HTMLElement>();
const playing = ref(false);
const muted = ref(false);
// Listening to a verified excerpt is a one-shot command. Neither a restored
// route nor a refreshed playback token may issue it again.
let excerpt: { video: HTMLVideoElement; end: number; restoreMute: boolean } | undefined;
let excerptTimer: number | undefined;
const captions = ref(false);
const speeds = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];
const speed = ref(1);
function applyPreferences() {
  if (!props.lesson || !videoRef.value) return;
  videoRef.value.playbackRate = speed.value;
  videoRef.value.muted = muted.value;
  updateCaptions();
}
watch(() => props.preferenceKey, (key, previous) => {
  if (previous && key !== previous) pausePlayback();
  const saved = key ? readLesson(key) : null;
  speed.value = speeds.includes(saved?.speed) ? saved.speed : 1;
  muted.value = saved?.muted === true;
  captions.value = saved?.captions === true;
  applyPreferences();
}, { immediate: true });
// Persist explicit control changes only. Restoring an account or renewing a
// video link must not overwrite another course's settings or start playback.
function changePreferences() {
  applyPreferences();
  if (props.preferenceKey) writeLesson(props.preferenceKey, {
    speed: speed.value, muted: excerpt?.restoreMute || muted.value, captions: captions.value,
  });
}
const duration = ref(0);
const strip = useStrip();
const blank = ref(false);
const cover = ref<Thumbnail>();
function inspectOpening() {
  const video = videoRef.value;
  blank.value = !!(strip && props.lesson && video && !props.seekRequest?.pause && blankOpening(video));
}
function dismissCover() { blank.value = false; }
if (strip) {
  watch([blank, strip.scope, () => props.inactive], async ([black, key, inactive], _, cleanup) => {
    let current = true;
    cleanup(() => {
      current = false;
      cover.value = undefined;
      strip.previewAt.value = undefined;
    });
    if (!black || !key || inactive) return;
    try {
      const overview = await strip.load();
      if (current && videoRef.value?.paused && !videoRef.value.currentTime && !videoRef.value.seeking) {
        cover.value = overview.items[0];
        strip.previewAt.value = cover.value?.atMs;
      }
    } catch { /* A missing preview must leave playback available. */ }
  }, { flush: "sync" });
}
const clock = (seconds: number) => formatSecondsToClock(seconds).replace(/^00:/, "");
const sliderProgress = computed(() => duration.value ? Math.min(100, currentTime.value * 100 / duration.value) : 0);

function togglePlay() {
  const video = videoRef.value;
  if (!video || props.inactive) return;
  if (video.paused) void video.play().catch(() => { videoErrorMessage.value = "视频暂时无法播放，请重试。"; });
  else pausePlayback();
}
function toggleMute() {
  if (excerpt) excerpt.restoreMute = false;
  muted.value = !muted.value;
  changePreferences();
}
function clearExcerpt() {
  window.clearTimeout(excerptTimer);
  if (excerpt?.restoreMute) {
    excerpt.video.muted = true;
    muted.value = true;
  }
  excerpt = undefined;
}
function trackExcerpt() {
  if (!excerpt) return;
  const { video, end } = excerpt;
  window.clearTimeout(excerptTimer);
  if (video !== videoRef.value || video.paused || video.seeking) return;
  const now = video.currentTime;
  const left = end - now;
  if (left <= 0) { pausePlayback(); return; }
  // Recalculate from media time on progress and speed changes. A stalled
  // network must not consume the remaining portion of a spoken excerpt.
  if (video.playbackRate > 0) excerptTimer = window.setTimeout(() => {
    if (excerpt?.video === video && video.currentTime > now) trackExcerpt();
  }, Math.ceil(left * 1000 / video.playbackRate));
}
function startExcerpt() {
  const video = videoRef.value;
  if (!video || !excerpt || video !== excerpt.video || props.inactive) return;
  if (excerpt.restoreMute) video.muted = muted.value = false;
  const current = excerpt;
  void video.play().catch(() => {
    if (excerpt !== current) return;
    clearExcerpt();
    videoErrorMessage.value = "已定位到原文，浏览器未能播放。请点播放继续。";
  });
}
function updatePlaybackState(event: Event) {
  const video = event.currentTarget as HTMLVideoElement;
  if (video !== videoRef.value) return;
  playing.value = !video.paused && !video.ended;
  muted.value = video.muted;
  if (video.paused && event.type === "pause") clearExcerpt();
  else trackExcerpt();
}
const nativeVideo = ref(false);
function useNativeVideo(value: boolean) {
  nativeVideo.value = value;
  updateCaptions();
}
function updateCaptions() {
  const track = videoRef.value?.textTracks[0];
  // Native captions sit behind our scrubber. Keep the track for system
  // fullscreen and PiP, where the browser owns the entire video surface.
  if (props.lesson && track) track.mode = captions.value && !inlineSubtitles.value ? "showing" : "hidden";
}
watch(() => [props.subtitleTrackUrl, props.subtitleText], () => { void nextTick(updateCaptions); });
function scrub(event: Event) {
  emit("manualSeek");
  seekTo(Number((event.target as HTMLInputElement).value));
}
async function toggleFullscreen() {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else if (shell.value?.requestFullscreen) await shell.value.requestFullscreen();
    else (videoRef.value as (HTMLVideoElement & { webkitEnterFullscreen?: () => void }) | null)?.webkitEnterFullscreen?.();
  } catch { /* The player remains available inline if fullscreen is denied. */ }
}
const pendingSeekSeconds = ref<number | null>(null);
const subtitleCues = computed(() => props.subtitleText ? parseVttCues(props.subtitleText) : []);
const subtitleIndex = computed(() => createTimeIndex(subtitleCues.value, cue => cue.start, cue => cue.end));
const inlineSubtitles = computed(() => props.lesson && !nativeVideo.value && subtitleCues.value.length > 0);
const embeddedCue = computed(() => subtitleIndex.value(currentTime.value));
const embeddedPages = computed(() => {
  const cue = embeddedCue.value;
  if (!cue) return [];
  // Decode WebVTT entities and style tags without inserting markup in the page.
  const text = typeof VTTCue === "function" ? new VTTCue(cue.start, cue.end, cue.text).getCueAsHTML().textContent : cue.text;
  return captionPages(cue.start, cue.end, [(text ?? cue.text).replace(/\s+/g, " ").trim()]);
});
const hasCaptions = computed(() => Boolean(props.subtitleTrackUrl || props.captionAt || subtitleCues.value.length));
const activeSubtitleText = computed(() => {
  if (!props.lesson) return props.subtitleTrackUrl ? "" : embeddedCue.value?.text ?? "";
  if (!captions.value || nativeVideo.value) return "";
  if (!inlineSubtitles.value) return props.captionAt?.(currentTime.value) ?? "";
  return embeddedPages.value.find(p => p.start <= currentTime.value && currentTime.value < p.end)?.text ?? "";
});
let lastReport = -Infinity;
let resumeAfterReload = false;
let hasPosition = false;
let programmedSeekTarget: number | null = null;
const resolvedSubtitleLabel = computed(() => props.subtitleLabel || "原视频自带字幕");
const resolvedSubtitleStatus = computed<SubtitleStatus>(() => props.subtitleStatus || "none");
const subtitleStatusText = computed(() => {
  if (props.subtitleMessage) {
    return props.subtitleMessage;
  }
  switch (resolvedSubtitleStatus.value) {
    case "loading":
      return `${resolvedSubtitleLabel.value}：检测中`;
    case "loaded":
      return `${resolvedSubtitleLabel.value}：已加载`;
    case "not_found":
      return `${resolvedSubtitleLabel.value}：未检测到`;
    case "unsupported":
      return `${resolvedSubtitleLabel.value}：暂不支持该字幕格式`;
    case "failed":
      return `${resolvedSubtitleLabel.value}加载失败`;
    default:
      return `${resolvedSubtitleLabel.value}：未检测到`;
  }
});

watch(() => props.playbackUrl, () => {
  dismissCover();
  if (excerpt) pausePlayback();
  // A refreshed token creates a new media element. Keep its coordinate and explicit play intent.
  if (videoRef.value) resumeAfterReload = !props.inactive && !videoRef.value.paused && !videoRef.value.ended;
  if (pendingSeekSeconds.value === null && hasPosition) pendingSeekSeconds.value = mediaTime.value;
  videoErrorMessage.value = "";
});
watch(() => props.seekRequest, request => {
  if (!request) return;
  if (request.pause) pausePlayback();
  const { listenUntilMs: end } = request;
  // The initial watch runs before mount. A previous request may restore
  // its position, never audio. Only the active, mounted player may listen.
  if (videoRef.value && !props.inactive && end !== undefined && Number.isSafeInteger(end) && end > request.milliseconds) {
    excerpt = { video: videoRef.value, end: end / 1000, restoreMute: videoRef.value.muted };
  }
  seekTo(request.milliseconds / 1000, !!excerpt && end !== undefined);
}, { immediate: true });
// v-show/CSS keep the media instance alive. Hidden controls must never leave audio running.
watch(() => props.inactive, inactive => { if (inactive) pausePlayback(); }, { flush: "sync" });
onBeforeUnmount(pausePlayback);

function pausePlayback() {
  resumeAfterReload = false;
  clearExcerpt();
  videoRef.value?.pause();
}
function stopListening() {
  if (excerpt) pausePlayback();
}
function guardPlayback() {
  // A pending play() or refreshed source can finish after the workspace became hidden.
  if (props.inactive) pausePlayback();
}

function reportPosition(force = false) {
  const now = performance.now();
  if (!force && now - lastReport < 250) return;
  lastReport = now;
  emit("position", positionMs.value);
}

function updateCurrentTime(event: Event) {
  // Ignore pre-seek events from newly loaded metadata and detached media elements.
  if (event.currentTarget !== videoRef.value || pendingSeekSeconds.value !== null) return;
  const seconds = (event.currentTarget as HTMLVideoElement).currentTime;
  if (!Number.isFinite(seconds) || seconds < 0) return;
  mediaTime.value = seconds;
  hasPosition = true;
  trackExcerpt();
  reportPosition(event.type !== "timeupdate");
}

function seekTo(seconds: number, listen = false) {
  if (!Number.isFinite(seconds) || seconds < 0) return;
  if (!listen) clearExcerpt();
  dismissCover();
  pendingSeekSeconds.value = seconds;
  if (props.playbackUrl && videoRef.value && videoRef.value.readyState > 0) applyPendingSeek();
}

function handleLoadedMetadata(event: Event) {
  const length = (event.currentTarget as HTMLVideoElement).duration;
  duration.value = Number.isFinite(length) ? length : 0;
  applyPreferences();
  videoErrorMessage.value = "";
  if (pendingSeekSeconds.value !== null) applyPendingSeek();
  else updateCurrentTime(event);
  if (resumeAfterReload && !props.inactive && videoRef.value) {
    resumeAfterReload = false;
    void videoRef.value.play().catch(() => undefined);
  }
}

function handleSeeking(event: Event) {
  if (!videoRef.value || event.currentTarget !== videoRef.value || pendingSeekSeconds.value !== null) return;
  const seconds = videoRef.value.currentTime;
  // Native controls can swallow input events. Distinguish their seeks from our own restoration/navigation.
  if (programmedSeekTarget !== null && Math.abs(seconds - programmedSeekTarget) < 0.001) return;
  clearExcerpt();
  programmedSeekTarget = null;
  emit("manualSeek");
}

function handleSeeked(event: Event) {
  if (event.currentTarget !== videoRef.value) return;
  programmedSeekTarget = null;
  updateCurrentTime(event);
}

function clearVideoError() {
  videoErrorMessage.value = "";
}

function handleVideoError(event: Event) {
  if (event.currentTarget === videoRef.value) clearExcerpt();
  const error = (event.currentTarget as HTMLVideoElement).error;
  if (!error || error.code === 1) {
    videoErrorMessage.value = "";
    return;
  }
  if (error.code === 2) {
    videoErrorMessage.value = "视频网络或播放链接异常，请刷新后重试。";
  } else if (error.code === 3) {
    videoErrorMessage.value = "浏览器无法解码该视频。";
  } else if (error.code === 4) {
    videoErrorMessage.value = "浏览器不支持该视频编码或格式。";
  } else {
    videoErrorMessage.value = "视频播放失败，请刷新后重试。";
  }
}

function applyPendingSeek() {
  if (!videoRef.value || pendingSeekSeconds.value === null) return;
  const duration = videoRef.value.duration;
  const target = Number.isFinite(duration) ? Math.min(pendingSeekSeconds.value, Math.max(0, duration)) : pendingSeekSeconds.value;
  programmedSeekTarget = target;
  try { videoRef.value.currentTime = target; }
  catch { programmedSeekTarget = null; return; } // Metadata can precede a seekable resource; canplay retries the same request.
  pendingSeekSeconds.value = null;
  mediaTime.value = target;
  hasPosition = true;
  reportPosition(true);
  if (excerpt) startExcerpt();
}

defineExpose({
  seekTo, stopListening,
});
</script>

<template>
  <section class="video-card" aria-label="视频播放">
    <div v-if="!compact || !playbackUrl" class="video-card__header">
      <div>
        <h2>{{ title }}</h2>
        <p v-if="!compact">{{ description }}</p>
      </div>
      <el-button :loading="loading" @click="$emit('refresh')">刷新播放链接</el-button>
    </div>

    <div v-if="lesson && loading && !playbackUrl" class="lesson-video-skeleton" aria-label="正在加载视频" role="status" />
    <el-skeleton v-else-if="loading && !playbackUrl" :rows="3" animated />

    <el-alert
      v-if="errorMessage"
      :closable="false"
      :title="errorMessage"
      show-icon
      type="warning"
    />

    <el-alert
      v-if="videoErrorMessage"
      :closable="false"
      :title="videoErrorMessage"
      show-icon
      type="warning"
    />

    <div v-if="playbackUrl" ref="shell" class="video-card__player-shell" :class="{
      'video-card__player-shell--lesson': lesson,
      'has-lesson-captions': lesson && captions && (inlineSubtitles || captionAt),
    }">
      <video
      :aria-label="title"
      ref="videoRef"
      class="course-video-player"
      :src="playbackUrl"
      :controls="!lesson"
      playsinline
      :preload="lesson ? 'auto' : 'metadata'"
      @loadedmetadata="handleLoadedMetadata"
      @loadeddata="inspectOpening"
      @webkitbeginfullscreen="useNativeVideo(true)"
      @webkitendfullscreen="useNativeVideo(false)"
      @enterpictureinpicture="useNativeVideo(true)"
      @leavepictureinpicture="useNativeVideo(false)"
      @play="dismissCover(); guardPlayback(); updatePlaybackState($event)"
      @playing="updatePlaybackState"
      @ratechange="trackExcerpt"
      @volumechange="updatePlaybackState"
      @click="lesson && togglePlay()"
      @canplay="clearVideoError(); applyPendingSeek()"
      @error="handleVideoError"
      @seeking="dismissCover(); handleSeeking($event)"
      @seeked="handleSeeked"
      @timeupdate="updateCurrentTime"
      @pause="updateCurrentTime($event); updatePlaybackState($event)"
      @ended="updateCurrentTime($event); updatePlaybackState($event)"
    >
        <track
          v-if="subtitleTrackUrl"
          kind="subtitles"
          :src="subtitleTrackUrl"
          :srclang="subtitleLanguage || 'und'"
          :label="resolvedSubtitleLabel"
          :default="!lesson"
        />
      </video>
      <button v-if="cover" type="button" class="opening" aria-label="从头播放课程" @click="togglePlay">
        <img :src="'data:image/jpeg;base64,' + cover.jpeg" alt="" />
        <span class="opening-time">预览 · {{ clock(cover.atMs / 1000) }}</span>
        <span class="opening-play"><VideoPlay aria-hidden="true" />从头播放</span>
      </button>
      <div v-if="!cover && activeSubtitleText" class="video-card__subtitle-overlay">
        {{ activeSubtitleText }}
      </div>
      <div v-if="lesson" class="lesson-controls">
        <input class="lesson-scrubber" type="range" min="0" :max="duration || 1" step="0.1" :value="currentTime"
          :disabled="!duration" aria-label="播放位置" :aria-valuetext="`${clock(currentTime)} / ${clock(duration)}`"
          :style="{ '--elapsed': `${sliderProgress}%` }" @input="scrub" />
        <div class="lesson-controls__row">
          <button type="button" :aria-label="playing ? '暂停' : '播放'" :disabled="!duration" @click="togglePlay">
            <component :is="playing ? VideoPause : VideoPlay" aria-hidden="true" />
          </button>
          <time>{{ clock(currentTime) }} / <span>{{ clock(duration) }}</span></time>
          <div class="lesson-controls__extra">
            <select v-model.number="speed" aria-label="播放速度" title="播放速度" @change="changePreferences">
              <option v-for="rate in speeds" :key="rate" :value="rate">{{ rate }}×</option>
            </select>
            <button type="button" :aria-label="muted ? '取消静音' : '静音'" :aria-pressed="muted" @click="toggleMute">
              <Mute v-if="muted" aria-hidden="true" />
              <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M3 9h4l5-4v14l-5-4H3zM16 8c2 2 2 6 0 8m3-11c4 4 4 10 0 14"/></svg>
            </button>
            <button type="button" aria-label="视频字幕" :aria-pressed="captions"
              :disabled="!hasCaptions"
              :title="subtitleTrackUrl ? '原视频字幕' : hasCaptions ? '课程字幕 · 跟随阅读语言' : '暂无字幕'" @click="captions = !captions; changePreferences()">CC</button>
            <button type="button" aria-label="切换全屏" @click="toggleFullscreen"><FullScreen aria-hidden="true" /></button>
          </div>
        </div>
      </div>
    </div>

    <component v-if="!lesson || errorMessage || videoErrorMessage" :is="compact ? 'details' : 'div'" class="video-card__metadata">
      <summary v-if="compact">播放与字幕信息</summary>
      <el-button v-if="compact && playbackUrl" :loading="loading" @click="$emit('refresh')">刷新播放链接</el-button>
    <p
      class="video-card__subtitle"
      :class="`video-card__subtitle--${resolvedSubtitleStatus}`"
    >
      {{ subtitleStatusText }}
    </p>

    <p v-if="expiresAt" class="video-card__expiry">
      播放链接有效期至 {{ formatApiTimestamp(expiresAt) }}
    </p>
    </component>
  </section>
</template>

<style scoped>
.lesson-video-skeleton { aspect-ratio: 16 / 9; border-radius: 16px; background: var(--color-surface-subtle); }
.video-card__metadata { font-size: 13px; color: var(--color-ink-soft); }
.video-card__metadata summary { cursor: pointer; padding-block: 4px; }
.video-card {
  display: grid;
  gap: 14px;
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
}

.video-card__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.video-card h2 {
  margin: 0;
  color: var(--color-ink);
  font-size: 18px;
  line-height: 1.25;
}

.video-card p {
  margin: 8px 0 0;
  color: var(--color-ink-soft);
  line-height: 1.6;
}

.video-card__player-shell {
  position: relative;
  overflow: hidden;
  border-radius: var(--radius-lg);
  background: var(--color-video);
}

.course-video-player {
  display: block;
  width: 100%;
  max-height: 62vh;
  background: var(--color-video);
}

.video-card__subtitle-overlay {
  position: absolute;
  right: 18px;
  bottom: 54px;
  left: 18px;
  max-width: calc(100% - 36px);
  margin: 0 auto;
  padding: 8px 12px;
  border-radius: 6px;
  background: rgb(17 24 39 / 78%);
  color: #ffffff;
  font-size: 16px;
  font-weight: 650;
  line-height: 1.5;
  text-align: center;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  pointer-events: none;
}

.video-card__subtitle {
  margin: 0;
  color: var(--color-ink-soft);
  font-size: 13px;
  line-height: 1.5;
}

.video-card__subtitle--loaded {
  color: var(--color-brand);
}

.video-card__subtitle--loading {
  color: var(--color-brand);
}

.video-card__subtitle--not_found,
.video-card__subtitle--none {
  color: var(--color-ink-muted);
}

.video-card__subtitle--unsupported,
.video-card__subtitle--failed {
  color: #b45309;
}

.video-card__expiry {
  margin: 0;
  color: var(--color-ink-muted);
  font-size: 12px;
}

@media (max-width: 720px) {
  .video-card__header {
    flex-direction: column;
  }

  .video-card__header :deep(.el-button) {
    width: 100%;
    margin-left: 0;
  }

  .video-card__subtitle-overlay {
    right: 10px;
    bottom: 48px;
    left: 10px;
    max-width: calc(100% - 20px);
    font-size: 14px;
  }
}

.video-card__player-shell--lesson { position: relative; overflow: hidden; }
.video-card__player-shell--lesson video { display: block; cursor: pointer; }
.video-card__player-shell--lesson:fullscreen { display: grid; place-items: center; background: #100d1b; }
.video-card__player-shell--lesson:fullscreen video { width: 100%; height: 100%; max-height: 100vh; object-fit: contain; }
.video-card__player-shell--lesson .video-card__subtitle-overlay {
  bottom: 68px; width: fit-content; padding: 4px 10px; line-height: 1.4; text-wrap: balance;
}
@media (max-width: 600px) {
  .video-card__player-shell--lesson .video-card__subtitle-overlay { bottom: var(--caption-clearance, 57px); font-size: 13px; }
  /* Keep slides unobscured and the controls fixed while the current cue changes. */
  .has-lesson-captions:not(:fullscreen) { padding-bottom: var(--caption-dock, 0px); }
  .has-lesson-captions:not(:fullscreen) .video-card__subtitle-overlay {
    inset-inline: 0; width: 100%; max-width: 100%; margin: 0; padding: 0 8px;
    display: grid; place-content: center; height: var(--caption-space, auto);
    line-height: 1.3; background: transparent;
  }
}
.video-card__player-shell--lesson video::cue { background: rgb(13 9 26 / 84%); color: white; }
.opening { cursor: pointer; position: absolute; inset: 0 0 var(--caption-dock, 0px); padding: 0; border: none; color: #fff; background: var(--color-video); }
.opening img { width: 100%; height: 100%; object-fit: contain; display: block; }
.opening-time, .opening-play { position: absolute; display: inline-flex; align-items: center; gap: 6px; background: rgb(9 20 42 / 78%); border-radius: 24px; padding: 6px 12px; font-weight: 600; }
.opening-time { top: 12px; left: 12px; font-size: 12px; }
.opening-play { top: 50%; left: 50%; transform: translate(-50%,-50%); font-size: 15px; padding: 11px 18px; }
.opening-play svg { width: 24px; }
.opening:hover .opening-play, .opening:focus-visible .opening-play { background: var(--color-brand-strong); }
.lesson-controls { position: absolute; inset: auto 0 0; display: grid; gap: 2px; padding: 8px 14px; background: linear-gradient(transparent, rgb(10 7 23 / 84%) 62%); color: white; }
.lesson-scrubber { appearance: none; width: 100%; height: 16px; padding: 0; margin: 0; background: transparent; cursor: pointer; accent-color: #8cc3ff; }
.lesson-scrubber::-webkit-slider-runnable-track { height: 4px; border-radius: 8px; background: linear-gradient(to right, #83baff var(--elapsed), rgb(255 255 255 / 30%) var(--elapsed)); }
.lesson-scrubber::-webkit-slider-thumb { appearance: none; width: 11px; height: 11px; margin-top: -3.5px; border-radius: 50%; background: #8cc3ff; }
.lesson-scrubber::-moz-range-track { height: 4px; border-radius: 8px; background: rgb(255 255 255 / 30%); }
.lesson-scrubber::-moz-range-progress { height: 4px; border-radius: 8px; background: #83baff; }
.lesson-scrubber::-moz-range-thumb { width: 11px; height: 11px; border: 0; border-radius: 50%; background: #8cc3ff; }
.lesson-controls__row, .lesson-controls__extra { display: flex; align-items: center; gap: 9px; }
.lesson-controls__extra { margin-inline-start: auto; gap: 7px; }
.lesson-controls select {
  appearance: none; text-align: center; color: white; padding: 5px 4px; font-size: 13px; font-weight: 650;
  cursor: pointer; background: transparent; border-radius: 6px; border: 0;
}
.lesson-controls option { color: var(--color-ink); background: white; }
.lesson-controls :is(button, select):hover { background: #ffffff24; }
.lesson-controls :focus-visible { outline-color: white; }
.lesson-controls button { display: grid; width: 30px; min-height: 27px; place-items: center; padding: 2px; background: transparent; border: 0; border-radius: 4px; color: white; font: inherit; font-size: 12px; font-weight: 750; cursor: pointer; }
.lesson-controls button[aria-pressed="true"] { color: #8cc3ff; }
.lesson-controls button:disabled { opacity: .5; cursor: default; }
.lesson-controls button svg { width: 17px; height: 17px; }
.lesson-controls time { font-size: 12px; color: white; font-weight: 750; font-variant-numeric: tabular-nums; }
.lesson-controls time span { color: #d5def2; }
@media (max-width: 520px) {
  .lesson-controls { padding: 6px 10px 4px; }
  .lesson-controls__row, .lesson-controls__extra { gap: 3px; }
  .lesson-controls time { font-size: 11px; }
  .lesson-controls select { font-size: 12px; padding-inline: 2px; }
}
</style>
