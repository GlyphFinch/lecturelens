<script setup lang="ts">
import { ref } from "vue";
import { Right, VideoPlay, Reading, ChatDotRound, EditPen } from "@element-plus/icons-vue";
import LessonPreview from "../components/LessonPreview.vue";
import { entry } from "../entry";

const preview = ref<InstanceType<typeof LessonPreview>>();
const github = "https://github.com/a27497/lecturelens";
const steps = [
  { icon: Reading, title: "跟着双语字幕看课", text: "切换原文和译文，搜索想重听的关键词。点击字幕旁的时间，就能回到老师讲解的那一秒。" },
  { icon: ChatDotRound, title: "带着问题回看原文", text: "从没听懂的那一段提问。打开回答里的时间标记，对照老师的原话，判断解释是否有依据。" },
  { icon: EditPen, title: "把难点变成自测题", text: "在出处选择「用这段自测」，写下自己的理解。下次先试着回想，再打开笔记或回看视频。" },
];
</script>

<template>
  <main>
    <section class="hero" aria-labelledby="home-title">
      <div class="intro">
        <h1 id="home-title">边看课，<span>边问 AI<svg viewBox="0 0 240 17" preserveAspectRatio="none" aria-hidden="true">
          <path d="M1 14Q91 -8 235 8Q245 11 230 11Q113 6 5 17Z" fill="currentColor" />
        </svg></span></h1>
        <p>跟着双语字幕看课，随时提问。<span>回看课程出处，用练习检验理解。</span></p>
        <div class="actions">
          <RouterLink class="primary" :to="entry.to">{{ entry.to === "/register" ? "开始学习" : entry.label }} <Right aria-hidden="true" /></RouterLink>
          <button type="button" @click="preview?.start()"><VideoPlay aria-hidden="true" /> 播放示例</button>
        </div>
        <small v-if="entry.to === '/tasks'">合成示例课使用预设回答，无需注册或配置模型。</small>
        <small v-else-if="entry.to === '/demo'">公开课使用共享账号，请勿输入个人信息。</small>
      </div>
      <LessonPreview ref="preview" />
    </section>
    <section id="product" aria-label="学习方式">
      <article v-for="step in steps" :key="step.title">
        <component :is="step.icon" aria-hidden="true" />
        <h2>{{ step.title }}</h2>
        <p>{{ step.text }}</p>
      </article>
    </section>
    <section id="engineering" aria-labelledby="engineering-title">
      <h2 id="engineering-title">学习助手如何核对出处？</h2>
      <div>
        <p>检索服务找到候选片段后，课程服务会复查访问权、资料版本和删除状态。引用能带你找到原文，仍需你判断原文能否支持解释。</p>
        <p>互动示例使用预设内容。实际课程中的出题与反馈由实验性的 Study Agent 提供，取决于部署配置。个人笔记和自测只保存在此浏览器。</p>
        <div class="links">
          <a :href="github + '/blob/main/docs/ARCHITECTURE.md'">系统架构 ↗</a>
          <a :href="github + '/tree/main/eval/l4-benchmark'">真实模型评测 ↗</a>
          <a :href="github + '/blob/main/HUMAN_ACCEPTANCE_REPORT.md#job-search-freeze'">历史验收记录 ↗</a>
        </div>
      </div>
    </section>
    <footer>LectureLens <RouterLink to="/login">登录继续学习 →</RouterLink></footer>
  </main>
</template>

<style scoped>
main { background: var(--color-surface); }
section { scroll-margin-top: var(--header-height); }
.hero { background: linear-gradient(white 28%, #f4f7fe 72%, white); }
.intro { text-align: center; padding: clamp(44px, 4.2vw, 72px) 18px clamp(36px, 3.5vw, 62px); }
h1 { font-size: clamp(48px, 5.1vw, 82px); line-height: 1.22; font-weight: 800; letter-spacing: -.045em; margin: 0; }
h1 span { position: relative; color: var(--color-brand); }
h1 svg { position: absolute; width: 101%; height: .21em; left: 0; bottom: -.14em; color: #69abff; }
.intro p { font-size: clamp(17px, 1.3vw, 21px); margin: 26px auto 28px; color: #344665; }
.actions { display: flex; gap: 14px; justify-content: center; }
.actions > * { display: flex; align-items: center; gap: 9px; border: 1px solid #d9e2ee; border-radius: 13px; color: var(--color-ink); background: #ffffffea; min-height: 50px; padding: 0 24px; font-weight: 620; box-shadow: 0 3px 6px #153f7710; cursor: pointer; }
.actions svg { width: 20px; height: 20px; }
.actions .primary { background: var(--color-brand); color: white; border-color: var(--color-brand); box-shadow: 0 5px 14px #1d5afe30; }
.actions > :hover { transform: translateY(-2px); border-color: #a3bdfb; }
.actions .primary:hover { background: var(--color-brand-strong); }
.intro small { display: block; color: var(--color-ink-soft); margin-top: 12px; }
#product, #engineering, footer { width: min(88%, 1072px); margin: auto; display: grid; gap: 6%; padding-block: 72px; }
#product { grid-template-columns: repeat(3, 1fr); }
#product svg { color: var(--color-brand); width: 29px; }
#engineering { border-top: 1px solid var(--color-border); grid-template-columns: 1fr 2.2fr; }
h2 { margin: 14px 0 12px; font-size: 22px; }
#engineering h2 { margin: 0; }
p { color: var(--color-ink-soft); line-height: 1.8; margin: 0; }
p + p { margin-top: 10px; }
a { text-decoration: none; font-weight: 620; color: var(--color-brand); }
.links { display: flex; gap: 16px; margin-top: 20px; flex-wrap: wrap; font-size: 14px; }
.links a:hover, footer a:hover { text-decoration: underline; text-underline-offset: 4px; }
footer { display: flex; justify-content: space-between; border-top: 1px solid var(--color-border); padding-block: 25px; font-weight: 650; }
@media (max-width: 820px) {
  #product, #engineering { grid-template-columns: 1fr; gap: 26px; padding-block: 40px; }
  .intro { padding: 40px 14px 36px; }
  h1 { font-size: clamp(36px, 10vw, 52px); }
  .intro p span { display: block; }
  .intro p { max-width: 21em; text-wrap: balance; margin: 20px auto 24px; font-size: 16px; }
  .actions > * { padding: 0 15px; font-size: 15px; gap: 6px; min-height: 46px; }
}
@media (max-width: 580px) {
  .intro p { max-width: 17em; }
}
</style>
