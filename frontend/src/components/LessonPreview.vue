<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from "vue";
import { ArrowRight, ChatDotRound, CircleCheck, Document, VideoCamera } from "@element-plus/icons-vue";
import SparkIcon from "./ui/SparkIcon.vue";

const tabs = [
  { name: "对话", icon: ChatDotRound },
  { name: "笔记", icon: Document },
  { name: "练习", icon: CircleCheck },
];
const numbers = [3, 8, 15, 21, 34, 42, 57];
const frames = [
  { mid: 3, low: 0, high: 6, caption: "先在这个升序数组中找到中间的位置。", original: "Find the middle of the sorted array." },
  { mid: 3, low: 0, high: 6, caption: "21 小于 34，排除它和左边的所有数。", original: "We can rule out 21 and everything to its left." },
  { mid: 5, low: 4, high: 6, caption: "42 大于 34，接下来只看它的左侧。", original: "42 is too large. Search to its left." },
  { mid: 4, low: 4, high: 4, caption: "只剩一个候选，比较后确认找到了 34。", original: "One last comparison and we have found 34." },
];
const frameSeconds = 6;
const end = frameSeconds * frames.length;
const time = ref(frameSeconds);
const frameIndex = computed(() => Math.min(Math.floor(time.value / frameSeconds), frames.length - 1));
const frame = computed(() => frames[frameIndex.value]!);
const playing = ref(false);
const panel = ref(0);
const chinese = ref(true);
const note = ref("数组已按升序排列。每比较一次，就能排除约一半的候选。");
const choice = ref<number>();
const questions = [
  { title: "为什么数组必须有序？", body: "只有排好序，才能通过中间的数判断整段的大小。比如 21 左边如果还可能有 34，就不能直接排除左半边。", at: 0 },
  { title: "为什么可以排除左半边？", body: "数组已经按升序排列。中间的 21 小于目标值 34，左边的数只会更小，所以接下来只需要在右半边查找。", at: 1 },
  { title: "为什么下一次要比较 42？", body: "排除 21 和左边的数后，还剩下 34、42 和 57。新的中间值是 42，比 34 大，所以下一步往左找。", at: 2 },
  { title: "只剩一个数，还要比较吗？", body: "需要。搜索范围里还剩一个候选，并不代表它就是答案。最后一次比较才能确定它是不是 34。", at: 3 },
];
const topic = ref(frameIndex.value);
const current = computed(() => questions[topic.value]!);
const clock = (s: number) => "00:" + String(s).padStart(2, "0");
const player = ref<HTMLElement>();
let timer: number | undefined;
function pause() {
  window.clearInterval(timer);
  playing.value = false;
}
function play() {
  if (time.value >= end) time.value = 0;
  if (playing.value) return;
  playing.value = true;
  timer = window.setInterval(() => {
    time.value++;
    if (time.value >= end) pause();
  }, 1000);
}
function replay(index: number) {
  time.value = index * frameSeconds;
  player.value?.scrollIntoView({ block: "nearest" });
  play();
}
const assistant = ref<HTMLElement>();
async function askCurrent() {
  pause();
  topic.value = frameIndex.value;
  panel.value = 0;
  await nextTick();
  assistant.value?.scrollIntoView({ block: "nearest" });
  assistant.value?.querySelector<HTMLButtonElement>(".source")?.focus({ preventScroll: true });
}
async function practice() {
  pause();
  panel.value = 2;
  await nextTick();
  assistant.value?.querySelector<HTMLButtonElement>(".example button")?.focus();
}
onBeforeUnmount(pause);
defineExpose({ start: () => replay(0) });
</script>

<template>
  <section id="preview" aria-label="二分查找互动示例">
    <div class="lecture">
      <h2><VideoCamera aria-hidden="true" /> 算法入门 <span>/</span> 二分查找 <button type="button" class="ask" @click="askCurrent"><SparkIcon />问这句</button></h2>
      <div ref="player" class="slide" role="group" aria-label="二分查找动画">
        <div class="slide-title">Binary Search <span>Target = 34</span></div>
        <div class="array">
          <div v-for="(n, index) in numbers" :key="n" :class="{ excluded: index < frame.low || index > frame.high, mid: index === frame.mid }">
            <strong>{{ n }}</strong>
            <span v-if="index === frame.mid">↑ mid</span>
          </div>
        </div>
        <p>{{ chinese ? frame.caption : frame.original }}</p>
        <div class="controls">
          <button type="button" :aria-label="playing ? '暂停动画' : '播放动画'" @click="playing ? pause() : play()">
            <svg width="18" height="18" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
              <path v-if="playing" d="M4 3h4v14H4zm8 0h4v14h-4z" />
              <path v-else d="M4 2 18 10 4 18z" />
            </svg>
          </button>
          <time>{{ clock(time) }} / {{ clock(end) }}</time>
          <input v-model.number="time" type="range" aria-label="示例进度" min="0" :max="end" @input="pause" />
          <button class="lang" type="button" :aria-label="chinese ? '切换到英文字幕' : '切换到中文字幕'" @click="chinese = !chinese">{{ chinese ? '中' : 'EN' }}</button>
        </div>
      </div>
    </div>
    <div ref="assistant" class="assistant">
      <nav aria-label="示例学习工具">
        <button v-for="(tab, i) in tabs" :key="tab.name" type="button" :aria-pressed="panel === i" @click="panel = i">
          <component :is="tab.icon" aria-hidden="true" />{{ tab.name }}
        </button>
      </nav>
      <div v-if="panel === 0" class="conversation" aria-live="polite">
        <p class="question">{{ current.title }}</p>
        <strong><SparkIcon /> 学习助手 <small>预设回答</small></strong>
        <p>{{ current.body }}</p>
        <div class="follow-up">
          <button type="button" class="source" @click="replay(current.at)">▶ {{ clock(current.at * frameSeconds) }} 回看出处</button>
          <button type="button" class="quiz" @click="practice">做一道自测<ArrowRight aria-hidden="true" /></button>
        </div>
        <button type="button" class="next" @click="topic = (topic + 1) % questions.length">
          {{ questions[(topic + 1) % questions.length]!.title }}<ArrowRight aria-hidden="true" />
        </button>
      </div>
      <div v-else-if="panel === 1" class="example">
        <label for="sample-note">用自己的话总结这一段</label>
        <textarea id="sample-note" v-model="note" rows="5" />
        <small>示例笔记仅供体验，离开页面后清空。</small>
      </div>
      <div v-else class="example">
        <strong>如果要找的是 15，第一次比较 21 后应该保留哪些数？</strong>
        <button v-for="(answer, i) in ['3、8、15', '3、8、15、21', '34、42、57']" :key="answer" type="button"
          class="next" :aria-pressed="choice === i" @click="choice = i">{{ answer }}</button>
        <p v-if="choice !== undefined" role="status">{{ ['答对了！21 和右侧的数都比目标大。', '再想想，已经比较过的 21 还需要保留吗？', '试着比较一下 15 和右侧最小的 34。'][choice] }}</p>
      </div>
    </div>
  </section>
</template>

<style scoped>
#preview {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(0, 1fr);
  width: min(78%, 1072px);
  margin: auto;
  text-align: left;
  background: white;
  border-radius: 22px;
  box-shadow: 0 0 0 7px #ffffff7a, 0 0 0 8px #829ac32b, var(--shadow-float);
  scroll-margin-top: calc(var(--header-height) + 26px);
}
button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; border: 0; background: transparent; cursor: pointer; padding: 0; color: inherit; }
button svg, h2 svg { width: 18px; height: 18px; }
.lecture { padding: 0 21px 21px; display: flex; flex-direction: column; }
h2, nav { display: flex; align-items: center; margin: 0; min-height: 62px; }
h2 { gap: 11px; font-size: 16px; font-weight: 650; }
h2 svg { color: var(--color-brand); width: 21px; height: 21px; }
h2 span { color: var(--color-border-strong); }
h2 .ask { margin-left: auto; padding: 7px 9px; border-radius: 8px; font-size: 13px; color: var(--color-brand-strong); background: var(--color-brand-soft); }
.ask:hover { box-shadow: inset 0 0 0 1px currentColor; }
.follow-up { display: flex; align-items: center; gap: 6px 14px; flex-wrap: wrap; margin-bottom: 6px; }
.quiz { font-size: 13px; min-height: 34px; color: var(--color-brand-strong); }
.quiz svg { width: 13px; }
.quiz:hover { text-decoration: underline; }
.conversation small { font-size: 12px; font-weight: 400; color: var(--color-ink-muted); }
.slide {
  scroll-margin-top: calc(var(--header-height) + 12px);
  container-type: inline-size; display: flex; flex-direction: column; justify-content: space-between;
  aspect-ratio: 16 / 9; flex: auto; padding: 5% 5% 2%; border-radius: 13px;
  color: white;
  background: radial-gradient(#95aeff25 1px, transparent 1px) 0 0 / 19px 19px, radial-gradient(ellipse at 70% 20%, #203d6c, transparent 75%), #0e1932;
}
.slide-title { display: flex; justify-content: space-between; align-items: center; font-size: 5cqw; letter-spacing: -.03em; font-weight: 650; }
.slide-title span { color: #89caff; font: 550 3cqw ui-monospace, monospace; letter-spacing: 0; }
.array { display: flex; gap: 2%; margin: auto 0; padding-bottom: 7%; }
.array div { position: relative; flex: 1; transition: opacity .25s; }
.array strong { display: grid; place-items: center; aspect-ratio: 1.05; background: #ffffff0c; border: 1px solid #bbd3ff70; border-radius: 1.5cqw; font-size: 4.4cqw; font-weight: 550; }
.mid strong { background: var(--color-brand); box-shadow: 0 0 24px #2b67fd88; }
.mid span { position: absolute; width: 100%; text-align: center; top: 110%; font: 3cqw monospace; color: #96caff; }
.excluded { opacity: .35; }
.slide p { text-align: center; line-height: 1.5; font-size: max(12px, 2.85cqw); margin: 0; }
.controls { display: flex; gap: 10px; align-items: center; margin: 3% -2% 0; font-size: 12px; font-variant-numeric: tabular-nums; }
.controls button { width: 30px; height: 32px; }
.controls button:hover { color: #9fcdff; }
.controls input { flex: 1; min-width: 0; accent-color: #80b6ff; cursor: pointer; }
.lang { border: 1px solid #ffffff80; border-radius: 5px; max-height: 23px; }
.assistant { display: flex; flex-direction: column; border-left: 1px solid var(--color-border); font-size: 15px; line-height: 1.75; }
nav { gap: 10%; padding: 0 6%; border-bottom: 1px solid var(--color-border); }
nav button { align-self: stretch; border-bottom: 2px solid transparent; color: var(--color-ink-muted); }
nav button:hover, nav button[aria-pressed=true] { color: var(--color-brand); }
nav button[aria-pressed=true] { font-weight: 650; border-color: currentColor; }
.conversation, .example { flex: 1; display: flex; flex-direction: column; align-items: start; padding: 5% 6%; gap: 10px; }
p { margin: 0; }
.conversation strong { display: flex; align-items: center; gap: 7px; font-size: 14px; }
.conversation strong svg { color: var(--color-brand); font-size: 20px; }
.question { align-self: end; background: var(--color-brand-soft); padding: 8px 14px; border-radius: 14px 14px 3px; margin-bottom: 5px; }
.source { font-size: 13px; background: var(--color-brand-soft); border-radius: 7px; color: var(--color-brand-strong); padding: 4px 10px; font-variant-numeric: tabular-nums; }
.next, textarea { width: 100%; padding: 9px 13px; border-radius: 10px; border: 1px solid var(--color-border); color: var(--color-ink-soft); font-size: 14px; text-align: start; justify-content: space-between; }
.conversation .next { margin-top: auto; }
.next svg { width: 15px; }
.next:hover, .next[aria-pressed=true], .source:hover { background: var(--color-brand-soft); color: var(--color-brand-strong); border-color: var(--color-brand); }
textarea { resize: vertical; font-size: 16px; }
.example small { color: var(--color-ink-muted); }
@media (max-width: 1160px) {
  #preview { width: 90%; grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr); }
  .assistant { font-size: 14px; }
}
@media (max-width: 820px) {
  #preview { width: min(92%, 580px); display: block; border-radius: 15px; }
  .lecture { padding: 0 10px; }
  h2 { min-height: 50px; padding: 0 4px; gap: 7px; font-size: 14px; }
  .ask { gap: 3px; }
  .slide { flex: none; min-height: 207px; padding-top: 6%; }
  .assistant { border: 0; }
  nav { min-height: 52px; justify-content: space-around; gap: 0; }
  .controls { gap: 4px; }
  .controls button { min-width: 32px; min-height: 32px; }
  .source { min-height: 38px; }
  .conversation, .example { padding: 16px; }
}
</style>
